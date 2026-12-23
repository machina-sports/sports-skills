"""Probe the installed canonical package without importing unrelated dependencies."""

import ast
import csv
import hashlib
import importlib
import importlib.metadata
import importlib.resources
import inspect
import io
import json
import os
import re
import sys
import tempfile
import types
import unicodedata
import urllib.parse
from contextvars import ContextVar
from pathlib import Path

VERSION = "0.45.26"
SCOREBOARD_SPORTS = ("nba", "nfl", "mlb", "nhl", "wnba", "cfb", "cbb")
POLYMARKET_TODAYS_PARAMS = ("offset", "date", "timezone", "sports_market_types", "compact")
GLEAGUE_SOURCES = ("__init__.py", "_cdn.py", "_connector.py", "_stats.py")
GLEAGUE_COMMANDS = [
    "get_teams",
    "get_scoreboard",
    "get_schedule",
    "get_standings",
    "get_team_roster",
    "get_team_schedule",
    "get_game_summary",
    "get_play_by_play",
    "get_news",
    "get_live_boxscore",
    "get_live_playbyplay",
    "find_nba_player",
    "get_nbastats_game_log",
    "get_nbastats_player_career",
    "get_nbastats_team_stats",
    "get_nbastats_shot_chart",
    "get_nbastats_play_by_play",
    "get_nbastats_advanced_boxscore",
    "get_nbastats_leaders",
]

distribution = importlib.metadata.distribution("sports-skills")
if distribution.version != VERSION:
    raise SystemExit(f"installed {distribution.version}, expected {VERSION}")
root = Path(distribution.locate_file("")).resolve()

# sports_skills eagerly imports its feedparser-backed news module. The release
# contract probes the stdlib-only canonical subtree after a --no-deps install.
package = types.ModuleType("sports_skills")
package.__path__ = [str(root / "sports_skills")]
package.__package__ = "sports_skills"
sys.modules["sports_skills"] = package

canonical = importlib.import_module("sports_skills.canonical")
football = importlib.import_module("sports_skills.canonical.adapters.football")
nba = importlib.import_module("sports_skills.canonical.adapters.nba")
for module in (canonical, football, nba):
    if root not in Path(module.__file__).resolve().parents:
        raise SystemExit(f"worktree import detected: {module.__file__}")

# gleague and cli import requests (via _storefront), absent after --no-deps, so
# their installed bytes are parsed instead of imported.
for name in GLEAGUE_SOURCES:
    if not (root / "sports_skills/gleague" / name).is_file():
        raise SystemExit(f"gleague source missing: {name}")
cli_source = (root / "sports_skills/cli.py").read_text(encoding="utf-8")
registry = next(
    node.value
    for node in ast.parse(cli_source).body
    if isinstance(node, ast.Assign) and [getattr(target, "id", None) for target in node.targets] == ["_REGISTRY"]
)
modules = {key.value: value for key, value in zip(registry.keys, registry.values)}
for sport in SCOREBOARD_SPORTS:
    commands = {key.value for key in modules[sport].keys if isinstance(key, ast.Constant)}
    if "get_player_game_log" not in commands:
        raise SystemExit(f"missing player game log: {sport}")

if [key.value for key in modules["gleague"].keys] != GLEAGUE_COMMANDS:
    raise SystemExit("gleague CLI registry drift")
gleague_source = (root / "sports_skills/gleague/__init__.py").read_text(encoding="utf-8")
gleague_functions = {node.name for node in ast.parse(gleague_source).body if isinstance(node, ast.FunctionDef)}
if set(GLEAGUE_COMMANDS) - gleague_functions:
    raise SystemExit("gleague CLI command without a function")
if not (root / "sports_skills/_storefront.py").is_file() or 'args.module == "storefront"' not in cli_source:
    raise SystemExit("storefront command missing")

# polymarket imports requests too: compare installed wrapper keywords with the CLI registry.
polymarket_source = (root / "sports_skills/polymarket/__init__.py").read_text(encoding="utf-8")
polymarket_params = {
    node.name: [arg.arg for arg in node.args.kwonlyargs]
    for node in ast.parse(polymarket_source).body
    if isinstance(node, ast.FunctionDef)
}
polymarket_cli = ast.literal_eval(modules["polymarket"])
todays_cli = polymarket_cli["get_todays_events"]
if todays_cli.get("required") != ["sport"] or set(POLYMARKET_TODAYS_PARAMS) - set(todays_cli.get("optional", [])):
    raise SystemExit("polymarket get_todays_events CLI params drift")
if {"sport", *POLYMARKET_TODAYS_PARAMS} - set(polymarket_params["get_todays_events"]):
    raise SystemExit("polymarket get_todays_events wrapper params drift")
if (
    "sport" not in polymarket_cli["get_sports_events"].get("optional", [])
    or "sport" not in polymarket_params["get_sports_events"]
):
    raise SystemExit("polymarket get_sports_events sport param missing")

# markets._connector is stdlib-only at module load; its sport modules are imported
# lazily, so the installed schedule normalizer runs on a synthetic scoreboard.
connector = importlib.import_module("sports_skills.markets._connector")
if Path(connector.__file__).resolve() != root / "sports_skills/markets/_connector.py":
    raise SystemExit(f"markets connector not installed: {connector.__file__}")
if set(connector.SCOREBOARD_SPORTS) != set(SCOREBOARD_SPORTS):
    raise SystemExit("markets scoreboard sports drift")
scoreboard = {
    "status": True,
    "data": {
        "events": [
            {
                "id": "synthetic-1",
                "competitors": [
                    {"home_away": "home", "team": {"id": "1", "name": "Home"}, "score": 0},
                    {"home_away": "away", "team": {"id": "2", "name": "Away"}, "score": "0"},
                ],
            },
            {
                "id": "synthetic-2",
                "competitors": [
                    {"home_away": "home", "team": {"id": "3", "name": "Home"}},
                    {"home_away": "away", "team": {"id": "4", "name": "Away"}, "score": None},
                ],
            },
        ]
    },
}
for sport in SCOREBOARD_SPORTS:
    games = connector._extract_games(sport, scoreboard)
    observed = [(game["sport"], game["event_id"], game["home"]["score"], game["away"]["score"]) for game in games]
    if observed != [(sport, "synthetic-1", 0, "0"), (sport, "synthetic-2", None, None)]:
        raise SystemExit(f"markets score preservation drift: {sport}: {observed!r}")
    if type(games[0]["home"]["score"]) is not int:
        raise SystemExit(f"markets zero score lost its type: {sport}")
if connector._extract_games("nba", {"status": False, "data": scoreboard["data"]}) != []:
    raise SystemExit("markets failed scoreboard produced games")

# nba._connector is stdlib-only at module load (its package __init__ is not: it
# wraps responses through the storefront), so it loads under a bare package. The
# installed bytes date games on the league's US Eastern calendar and name the
# teams in play-by-play.
nba_package = types.ModuleType("sports_skills.nba")
nba_package.__path__ = [str(root / "sports_skills/nba")]
nba_package.__package__ = "sports_skills.nba"
sys.modules["sports_skills.nba"] = nba_package
nba = importlib.import_module("sports_skills.nba._connector")
# 0.45.17: the players' recent form is refused before any request when the window is unknown.
form = importlib.import_module("sports_skills.nba._form")
if form.get_hot_players({"params": {"days": 5}})["message"] != "days must be 7, 15 or 30, got 5.":
    raise SystemExit("hot players window drift")
# 0.45.18: a season market nobody offers is refused before any request.
season_odds = importlib.import_module("sports_skills.markets._connector").get_season_odds
if not season_odds({"params": {"sport": "curling"}})["message"].startswith("Season odds are read for: nba, nfl"):
    raise SystemExit("season odds drift")
# 0.45.19: the upsets ranking and the short schedule refuse bad input before any request.
connector = importlib.import_module("sports_skills.markets._connector")
if not connector.get_upsets({"params": {"sport": "curling"}})["message"].startswith("Unknown sport 'curling'"):
    raise SystemExit("upsets drift")
if "Use HH:MM" not in connector.get_sport_schedule({"params": {"sport": "all", "view": "board", "after": "4pm"}})["message"]:
    raise SystemExit("schedule board drift")
if Path(nba.__file__).resolve() != root / "sports_skills/nba/_connector.py":
    raise SystemExit(f"nba connector not installed: {nba.__file__}")
if (nba._league_date("2026-11-03T00:30Z"), nba._league_date("2026-11-03T17:00Z"), nba._league_date("")) != (
    "2026-11-02",
    "2026-11-03",
    "",
):
    raise SystemExit("nba league-calendar game date drift")
plays = nba._normalize_plays(
    {
        "header": {
            "competitions": [
                {
                    "competitors": [
                        {"id": "13", "homeAway": "home", "team": {"abbreviation": "LAL", "displayName": "Lakers"}},
                        {"id": "14", "homeAway": "away", "team": {"abbreviation": "MIA", "displayName": "Heat"}},
                    ]
                }
            ]
        },
        "plays": [{"id": "1", "text": "three", "awayScore": 3, "homeScore": 0, "team": {"id": "14"}}],
    }
)
if plays.get("teams", {}).get("away", {}).get("abbreviation") != "MIA" or plays["plays"][0]["team"] != "MIA":
    raise SystemExit(f"nba play-by-play team names drift: {plays!r}")
# 0.45.8: use a real installed validator and dashboard filter without network access.
_nba_commands = {key.value for key in modules["nba"].keys if isinstance(key, ast.Constant)}
_invalid_window = nba.get_team_scoring({"params": {"team_id": "7", "limit": 11}})
if "get_team_scoring" not in _nba_commands or not _invalid_window.get("error"):
    raise SystemExit("NBA scoring validation drift")
_fixture = {
    "sport": "nhl",
    "away": {"abbreviation": "SEA"},
    "home": {"abbreviation": "EDM"},
    "start_time": "2026-11-28T01:00Z",
}
_identity = connector._scheduled_game_identity(_fixture)
_identity.update(sport="nhl", ambiguous_start=False, repeat_matchup=False)
_tonight = {"event_ticker": "KXNHLGAME-26NOV27SEAEDM"}
_rematch = {"event_ticker": "KXNHLGAME-26NOV28EDMSEA"}
if connector._on_the_venue_day([_rematch], _identity) or connector._on_the_venue_day([_tonight], _identity) != [_tonight]:
    raise SystemExit("dashboard winner identity drift")
# 0.45.10: each moneyline board row names the Kalshi market behind each price.
_board_game = {
    "sport": "nba",
    "event_id": "401900000",
    "name": "Miami Heat at Philadelphia 76ers",
    "short_name": "MIA @ PHI",
    "start_time": "2026-11-25T22:00Z",
    "status": "scheduled",
    "status_detail": "",
    "home": {"name": "Philadelphia 76ers", "abbreviation": "PHI", "id": "1"},
    "away": {"name": "Miami Heat", "abbreviation": "MIA", "id": "2"},
    "espn_odds": {},
}
_board_event = {
    "source": "kalshi",
    "event_ticker": "KXNBAGAME-26NOV25MIAPHI",
    "title": "Miami vs Philadelphia",
    "status": "active",
    "markets": [
        {"ticker": f"KXNBAGAME-26NOV25MIAPHI-{side}", "title": "Winner?", "yes_price": price}
        for side, price in (("MIA", 30), ("PHI", 71))
    ],
}
_board_stubs = {
    "_fetch_all_schedules": lambda *args, **kwargs: ([_board_game], []),
    "_search_kalshi": lambda *args, **kwargs: [_board_event],
    # The board view reads Kalshi only; the other venues stay offline if that changes.
    **{
        name: lambda *args, **kwargs: []
        for name in ("_search_polymarket", "_search_prophetx", "_search_novig", "_search_gemini")
    },
}
_board_saved = {name: getattr(connector, name) for name in _board_stubs}
# A cache of 0 seconds neither serves another process's live slate nor stores this fixture.
_board_cache = os.environ.get(connector.ODDS_CACHE_ENV)
os.environ[connector.ODDS_CACHE_ENV] = "0"
try:
    for _name, _stub in _board_stubs.items():
        setattr(connector, _name, _stub)
    _board = connector.get_todays_markets({"params": {"sport": "nba", "date": "2026-11-25", "view": "board"}})
finally:
    for _name, _original in _board_saved.items():
        setattr(connector, _name, _original)
    if _board_cache is None:
        os.environ.pop(connector.ODDS_CACHE_ENV, None)
    else:
        os.environ[connector.ODDS_CACHE_ENV] = _board_cache
_board_rows = (_board.get("data") or {}).get("moneyline_board") or []
if [(row.get("home_ticker"), row.get("away_ticker")) for row in _board_rows] != [
    ("KXNBAGAME-26NOV25MIAPHI-PHI", "KXNBAGAME-26NOV25MIAPHI-MIA")
]:
    raise SystemExit(f"moneyline board ticker drift: {_board!r}")
# 0.45.11-0.45.12: only a valid, tight Polymarket order book gives a midpoint. A spread of
# exactly 10 cents is tight; a book outside (0, 1), wide or empty gives no price.
_book = {"best_bid": 0, "best_ask": 0}
_book_module = types.ModuleType("sports_skills.polymarket")
_book_module.get_order_book = lambda token_id: {"status": True, "data": dict(_book)}
_book_saved = sys.modules.get("sports_skills.polymarket")
_book_game = {
    "game_info": {"id": "401872947", "status": "STATUS_SCHEDULED", "start_time": "2026-09-22T00:15Z"},
    "competitors": [
        {"team": {"id": "14", "name": "Los Angeles Rams", "abbreviation": "LAR"}, "home_away": "home"},
        {"team": {"id": "19", "name": "New York Giants", "abbreviation": "NYG"}, "home_away": "away"},
    ],
    "odds": None,
}
_book_listing = {
    "source": "polymarket",
    "market_id": "5320",
    "title": "Giants vs. Rams",
    "slug": "nfl-nyg-la-2026-09-22",
    "end_date": "2026-09-22T00:15:00Z",
    "sports_market_type": "moneyline",
    "outcomes": [
        {"token_id": "111", "outcome": "Giants", "price": 0.265},
        {"token_id": "222", "outcome": "Rams", "price": 0.735},
    ],
}
_book_sport = types.SimpleNamespace(get_game_summary=lambda *args, **kwargs: {"status": True, "data": _book_game})
_book_stubs = {
    "_load_sport_module": lambda sport: _book_sport,
    "_lookup_poly_us_event": lambda slug: (None, "empty", "No confirmed Polymarket US market for this game"),
    "_search_polymarket": lambda *args, **kwargs: [_book_listing],
    **{
        name: lambda *args, **kwargs: []
        for name in ("_search_kalshi", "_search_prophetx", "_search_novig", "_search_gemini")
    },
}
_book_saved_attrs = {name: getattr(connector, name) for name in _book_stubs}
_book_cache = os.environ.get(connector.ODDS_CACHE_ENV)
os.environ[connector.ODDS_CACHE_ENV] = "0"
sys.modules["sports_skills.polymarket"] = _book_module
try:
    for _name, _stub in _book_stubs.items():
        setattr(connector, _name, _stub)
    _book_prices, _book_quotes = [], []
    for _bid, _ask in ((0.30, 0.40), (0.40, 0.41), (0.99, 1.08), (0.30, 0.4001), (0.05, 0.95), (0, 0)):
        _book.update(best_bid=_bid, best_ask=_ask)
        _book_prices.append(connector._poly_buy_prices("111"))
        _compared = connector.compare_odds({"params": {"sport": "nfl", "event_id": "401872947"}})
        _sides = (_compared.get("data") or {}).get("side_prices") or {}
        _book_quotes.append(
            [
                (quote.get("implied_probability"), quote.get("price_kind"))
                for side in ("away", "home")
                for quote in (_sides.get(side) or {}).get("quotes") or []
                if quote.get("venue") == "polymarket"
            ]
        )
finally:
    for _name, _original in _book_saved_attrs.items():
        setattr(connector, _name, _original)
    if _book_saved is None:
        del sys.modules["sports_skills.polymarket"]
    else:
        sys.modules["sports_skills.polymarket"] = _book_saved
    if _book_cache is None:
        os.environ.pop(connector.ODDS_CACHE_ENV, None)
    else:
        os.environ[connector.ODDS_CACHE_ENV] = _book_cache
_listed = [(0.265, "outcome_price"), (0.735, "outcome_price")]
if _book_prices != [(0.4, 0.7), (0.41, 0.6), None, None, None, None] or _book_quotes != [
    [(0.4, "book_ask"), (0.7, "book_ask")],
    [(0.41, "book_ask"), (0.6, "book_ask")],
    _listed,
    _listed,
    _listed,
    _listed,
]:
    raise SystemExit(f"polymarket book price drift: {_book_prices!r} {_book_quotes!r}")
if [outcome["price"] for outcome in _book_listing["outcomes"]] != [0.265, 0.735]:
    raise SystemExit(f"polymarket listing price overwritten: {_book_listing!r}")

# 0.45.14: seven seeds of a conference are playoff places, and a standings row says so.
nfl_package = types.ModuleType("sports_skills.nfl")
nfl_package.__path__ = [str(root / "sports_skills/nfl")]
nfl_package.__package__ = "sports_skills.nfl"
sys.modules["sports_skills.nfl"] = nfl_package
nfl_connector = importlib.import_module("sports_skills.nfl._connector")
nfl_connector.espn_web_request = lambda *args, **kwargs: {
    "season": {"year": 2026},
    "children": [
        {
            "name": "American Football Conference",
            "standings": {
                "season": 2026,
                "entries": [
                    {"team": {"id": str(seed)}, "stats": [{"name": "playoffSeed", "displayValue": str(seed)}]}
                    for seed in range(1, 17)
                ],
            },
        }
    ],
}
_seeds = [
    entry["playoff_seed"]
    for group in nfl_connector.get_standings({"params": {"season": 2026}}).get("groups", [])
    for entry in group["entries"]
    if entry.get("in_playoff_position")
]
if sorted(_seeds) != ["1", "2", "3", "4", "5", "6", "7"]:
    raise SystemExit(f"nfl playoff place drift: {_seeds!r}")
for name in [name for name in sys.modules if name == "sports_skills.nfl" or name.startswith("sports_skills.nfl.")]:
    del sys.modules[name]

# 0.45.13: college bowls and the playoff are asked for by name, and leaders name their season.
cfb_package = types.ModuleType("sports_skills.cfb")
cfb_package.__path__ = [str(root / "sports_skills/cfb")]
cfb_package.__package__ = "sports_skills.cfb"
sys.modules["sports_skills.cfb"] = cfb_package
cfb_connector = importlib.import_module("sports_skills.cfb._connector")
_asked = []
cfb_connector.espn_request = lambda path, resource, params=None: _asked.append(params) or {"events": []}
cfb_connector.get_schedule({"params": {"season_type": "playoff"}})
_postseason_errors = [
    cfb_connector.get_schedule({"params": params}).get("message", "")
    for params in ({"season_type": "finals"}, {"season": 2026, "week": 19})
]
if _asked[0] != {"seasontype": 3, "week": 999} or not all("'playoff'" in message for message in _postseason_errors):
    raise SystemExit(f"college postseason drift: {_asked!r} {_postseason_errors!r}")
if [importlib.import_module("sports_skills._espn_base").season_span(year) for year in (2026, 2000)] != ["2025-26", "1999-00"]:
    raise SystemExit("season name drift")
for name in [name for name in sys.modules if name == "sports_skills.cfb" or name.startswith("sports_skills.cfb.")]:
    del sys.modules[name]

for name in [name for name in sys.modules if name == "sports_skills.nba" or name.startswith("sports_skills.nba.")]:
    del sys.modules[name]

# cbb._connector is stdlib-only at module load too, so it loads under a bare
# package. The installed BPI reads follow ESPN's `pagination.pages` past the
# first page, served here by a synthetic three-page power index.
cbb_package = types.ModuleType("sports_skills.cbb")
cbb_package.__path__ = [str(root / "sports_skills/cbb")]
cbb_package.__package__ = "sports_skills.cbb"
sys.modules["sports_skills.cbb"] = cbb_package
cbb = importlib.import_module("sports_skills.cbb._connector")
if Path(cbb.__file__).resolve() != root / "sports_skills/cbb/_connector.py":
    raise SystemExit(f"cbb connector not installed: {cbb.__file__}")
bpi_pages = []


def _bpi_page(sport_path, resource, params=None):
    page, limit = params["page"], params["limit"]
    bpi_pages.append(page)
    return {
        "teams": [
            {"team": {"id": str(1000 + rank), "displayName": f"Team {rank}", "abbreviation": f"T{rank}"}}
            for rank in range((page - 1) * limit + 1, min(page * limit, 120) + 1)
        ],
        "pagination": {"count": 120, "limit": limit, "page": page, "pages": -(-120 // limit)},
    }


cbb.espn_fitt_request = _bpi_page
found = cbb.get_power_index({"params": {"team_id": "1110"}})
if [team["team"]["id"] for team in found.get("teams", [])] != ["1110"] or bpi_pages != [1, 2, 3]:
    raise SystemExit(f"cbb BPI pagination drift: {bpi_pages!r} {found!r}")
if cbb.get_power_index({"params": {"limit": 50, "page": 1}}).get("page_count") != 3:
    raise SystemExit("cbb BPI page count drift")
for name in [name for name in sys.modules if name == "sports_skills.cbb" or name.startswith("sports_skills.cbb.")]:
    del sys.modules[name]

# football._connector imports requests (through _premium and the storefront),
# absent after --no-deps, so the installed Liga MX season slicer is compiled
# from the installed bytes and run on a synthetic all-seasons MEX.csv.
football_path = root / "sports_skills/football/_connector.py"
football_tree = ast.parse(football_path.read_text(encoding="utf-8"))
leagues = next(
    node.value
    for node in football_tree.body
    if isinstance(node, ast.Assign) and [getattr(target, "id", None) for target in node.targets] == ["LEAGUES"]
)
liga_mx_league = next(value for key, value in zip(leagues.keys, leagues.values) if key.value == "liga-mx")
fduk = next((value for key, value in zip(liga_mx_league.keys, liga_mx_league.values) if key.value == "fduk"), None)
if not isinstance(fduk, ast.Constant) or fduk.value != "MEX":
    raise SystemExit("football Liga MX fduk division drift")
liga_mx = {"csv": csv, "io": io, "re": re}
slicer = [
    node
    for node in football_tree.body
    if (isinstance(node, ast.FunctionDef) and node.name in ("_fduk_extra_season_code", "_fduk_extra_season_csv"))
    or (
        isinstance(node, ast.Assign)
        and [getattr(target, "id", None) for target in node.targets] in (["_FDUK_EXTRA_DIVS"], ["_FDUK_EXTRA_COLUMNS"])
    )
]
exec(compile(ast.Module(body=slicer, type_ignores=[]), str(football_path), "exec"), liga_mx)
if liga_mx["_FDUK_EXTRA_DIVS"] != {"MEX": {"season_start_month": 7}}:
    raise SystemExit("football Liga MX season turnover drift")
if (liga_mx["_fduk_extra_season_code"]("2026/2027"), liga_mx["_fduk_extra_season_code"]("2026")) != ("2627", None):
    raise SystemExit("football extra-league season code drift")
extra = (
    "Country,League,Season,Date,Time,Home,Away,HG,AG,Res\r\n"
    "Mexico,Liga MX,2025/2026,10/07/2025,02:00,Club America,UNAM Pumas,4,1,H\r\n"
    "Mexico,Liga MX,2026/2027,19/07/2026,02:00,UNAM Pumas,Club America,1,0,H\r\n"
)
if liga_mx["_fduk_extra_season_csv"](extra, "2627").splitlines() != [
    "Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR",
    "19/07/2026,UNAM Pumas,Club America,1,0,H",
]:
    raise SystemExit("football Liga MX season slice drift")

# _espn_base is stdlib-only and already loaded through the cbb connector. Its
# installed helpers read team news from the league feed, take injury ids only
# from player links, and read the team-schedule shape of broadcasts and records.
espn_base = importlib.import_module("sports_skills._espn_base")
if Path(espn_base.__file__).resolve() != root / "sports_skills/_espn_base.py":
    raise SystemExit(f"espn base not installed: {espn_base.__file__}")
tagged = {
    "categories": [{"type": "team", "sportId": 46, "teamId": 13}, {"type": "team", "sportId": 3170, "teamId": 99}]
}
if espn_base.article_team_ids(tagged, 46) != {"13"}:
    raise SystemExit("team news tag drift")
news_calls = []


def _news_feed(sport_path, resource="scoreboard", params=None, **kwargs):
    news_calls.append((resource, params))
    other = {"categories": [{"type": "team", "sportId": 46, "teamId": 2}]}
    return {"articles": [{"headline": "ours", **tagged}, {"headline": "other", **other}]}


espn_request = espn_base.espn_request
espn_base.espn_request = _news_feed
news = espn_base.espn_news("basketball/nba", 46, "13", lambda data: [a["headline"] for a in data["articles"]])
espn_base.espn_request = espn_request
if news_calls != [("news", {"team": "13"})] or news.get("articles") != ["ours"]:
    raise SystemExit(f"team news feed drift: {news_calls!r} {news!r}")
team_link = {"href": "https://www.espn.com/nhl/team/_/id/25/dallas-stars"}
player_link = {"href": "https://www.espn.com/nhl/player/_/id/4024854"}
if (
    espn_base._injured_athlete_id({"links": [team_link, player_link]}),
    espn_base._injured_athlete_id({"id": "", "links": [team_link]}),
) != ("4024854", None):
    raise SystemExit("injury athlete id drift")
schedule_competition = {"broadcasts": [{"media": {"shortName": "ESPN"}}, {"names": ["TNT"]}]}
if espn_base.broadcast_names(schedule_competition) != ["ESPN", "TNT"]:
    raise SystemExit("schedule broadcast drift")
if (
    espn_base.competitor_record({"record": [{"type": "total", "displayValue": "1-0"}]}),
    espn_base.competitor_record({"records": [{"type": "total", "summary": "9-3"}]}),
) != ("1-0", "9-3"):
    raise SystemExit("schedule record drift")

# mlb._connector is stdlib-only at module load too: roster rows build bats/throws
# from ESPN's separate `bats` and `throws`.
mlb_package = types.ModuleType("sports_skills.mlb")
mlb_package.__path__ = [str(root / "sports_skills/mlb")]
mlb_package.__package__ = "sports_skills.mlb"
sys.modules["sports_skills.mlb"] = mlb_package
mlb = importlib.import_module("sports_skills.mlb._connector")
if Path(mlb.__file__).resolve() != root / "sports_skills/mlb/_connector.py":
    raise SystemExit(f"mlb connector not installed: {mlb.__file__}")
hands = {"bats": {"abbreviation": "B"}, "throws": {"abbreviation": "R"}}
if (mlb._parse_athlete(hands)["bats_throws"], mlb._parse_athlete({})["bats_throws"]) != ("B/R", ""):
    raise SystemExit("mlb bats/throws drift")
for name in [name for name in sys.modules if name == "sports_skills.mlb" or name.startswith("sports_skills.mlb.")]:
    del sys.modules[name]

# nba get_event_summary ships in the installed connector and the CLI registry.
nba_tree = ast.parse((root / "sports_skills/nba/_connector.py").read_text(encoding="utf-8"))
if "get_event_summary" not in {node.name for node in nba_tree.body if isinstance(node, ast.FunctionDef)}:
    raise SystemExit("nba get_event_summary missing from the connector")
# The nba registry spreads shared entries (`**_SHAPING`), so only this command's
# entry is evaluated.
nba_cli = {key.value: value for key, value in zip(modules["nba"].keys, modules["nba"].values) if key is not None}
event_summary_cli = nba_cli.get("get_event_summary")
if event_summary_cli is None or ast.literal_eval(event_summary_cli) != {"required": ["event_id"]}:
    raise SystemExit("nba get_event_summary CLI registry drift")

# The installed ESPN helpers read logos from `logos[].href`, the season of a
# dated scoreboard from `leagues[0].season`, and keep `limit` leaders per category.
if (espn_base.team_logo({"logos": [{"href": "https://a.espncdn.com/x.png"}]}), espn_base.team_logo({})) != (
    "https://a.espncdn.com/x.png",
    "",
):
    raise SystemExit("team logo drift")
if espn_base.scoreboard_season({"leagues": [{"season": {"year": 2026, "type": {"type": 2}}}]}) != {
    "year": 2026,
    "type": 2,
}:
    raise SystemExit("scoreboard season drift")
if (espn_base.leaders_limit({}), espn_base.leaders_limit({"limit": "3"})[0], espn_base.leaders_limit({"limit": "0"})[0]) != (
    (10, None),
    3,
    None,
):
    raise SystemExit("leaders limit drift")
category = {"name": "points", "leaders": [{"athlete": {"id": i, "displayName": f"P{i}"}, "value": i} for i in range(5)]}
if [leader["rank"] for leader in espn_base._resolve_leaders([category], limit=3)[0]["leaders"]] != [1, 2, 3]:
    raise SystemExit("leaders rank/limit drift")

# The installed game-log helper reads ESPN's athlete gamelog in one request,
# reports the score from the player's side and names the player.
gamelog = {
    "names": ["points"],
    "events": {"1": {"id": "1", "gameDate": "2025-05-17", "homeTeamId": "9", "homeTeamScore": "70",
                     "awayTeamScore": "80", "gameResult": "L", "opponent": {"id": "9", "abbreviation": "LV"}}},
    "seasonTypes": [{"displayName": "2025 Regular Season", "categories": [{"events": [{"eventId": "1", "stats": ["21"]}]}]}],
}
gamelog_calls = []


def _gamelog_fetch(url, **kwargs):
    gamelog_calls.append(url)
    return json.dumps(gamelog if "/gamelog" in url else {"displayName": "Paige Bueckers"}).encode(), None


http_fetch = espn_base._http_fetch
espn_base._http_fetch = _gamelog_fetch
game_log = espn_base.espn_player_game_log("basketball/wnba", {"player_id": "2999101", "season": 2025})
espn_base._http_fetch = http_fetch
row = game_log.get("games", [{}])[0]
if (
    gamelog_calls
    != [
        "https://site.web.api.espn.com/apis/common/v3/sports/basketball/wnba/athletes/2999101/gamelog?season=2025",
        "https://sports.core.api.espn.com/v2/sports/basketball/leagues/wnba/athletes/2999101",
    ]
    or game_log.get("player") != {"id": "2999101", "name": "Paige Bueckers"}
    or (row.get("home_away"), row.get("team_score"), row.get("opponent_score"), row.get("stats")) != ("away", "80", "70", {"points": "21"})
):
    raise SystemExit(f"player game log drift: {gamelog_calls!r} {game_log!r}")
# ESPN files the NBA play-in under "... Play In Regular Season"; it is its own season type.
if espn_base._game_log_season_type("2024-25 Play In Regular Season") != "playin" or espn_base._game_log_season_type(
    "Eastern Conference Playoffs - Round One"
) != "postseason":
    raise SystemExit("player game log season-type drift")

expected_signatures = {
    "to_successor_envelope": "(*, operation, request_bytes, operation_arguments_bytes, output_mode, consumer_tier) -> bytes",
    "to_longitudinal_envelope": "(*, operation, request_bytes, operation_arguments_bytes, consumer_tier) -> bytes",
}
for name, expected in expected_signatures.items():
    if str(inspect.signature(getattr(canonical, name))) != expected:
        raise SystemExit(f"signature drift: {name}")

vendored = importlib.resources.files("sports_skills.canonical._vendored")
receipt = json.loads(vendored.joinpath("VENDORED.json").read_text(encoding="utf-8"))
runtime = json.loads(vendored.joinpath("data/trusted_loader_manifest_v1.json").read_text(encoding="utf-8"))
for key in ("runtime_files", "required_data_files", "private_symbols"):
    if receipt[key] != runtime[key]:
        raise SystemExit(f"owner inventory mismatch: {key}")
for item in runtime["runtime_files"] + runtime["required_data_files"]:
    payload = vendored.joinpath(item["relative_path"]).read_bytes()
    if len(payload) != item["byte_length"] or "sha256:" + hashlib.sha256(payload).hexdigest() != item["sha256"]:
        raise SystemExit(f"owner byte mismatch: {item['relative_path']}")
successor = importlib.import_module("sports_skills.canonical._vendored.successor")
for item in runtime["private_symbols"]:
    if not hasattr(successor, item["symbol"]):
        raise SystemExit(f"private symbol missing: {item['symbol']}")

operations = importlib.resources.files("sports_skills.canonical._operations")
operation_package = json.loads(operations.joinpath("package.json").read_text(encoding="utf-8"))
if len(operation_package["operations"]) != 9:
    raise SystemExit("provider-attested operation inventory is not nine")
for relative, expected in operation_package["resource_digests"].items():
    payload = operations.joinpath(relative).read_bytes()
    if "sha256:" + hashlib.sha256(payload).hexdigest() != expected:
        raise SystemExit(f"operation resource byte mismatch: {relative}")

# 0.40.9: Kalshi tickers use Kalshi's team codes, which differ from ESPN's for some teams.
knicks = {"away": {"abbreviation": "NY"}, "home": {"abbreviation": "TOR"}, "dates": {"2026-11-17"}}
if (
    connector._kalshi_ticker_identity("KXNBAGAME-26NOV17NYKTOR-NYK", "nba", knicks, "away") != ""
    or connector._kalshi_ticker_identity("KXNBAGAME-26NOV17NYKTOR-TOR", "nba", knicks, "away") == ""
    or connector._kalshi_team_code("nfl", {"abbreviation": "JAX"}) != "JAC"
):
    raise SystemExit("kalshi team code drift")

# 0.44.0: closing-line value and bet-log scoring, checked against exact fractions.
betting_calcs = importlib.import_module("sports_skills.betting._calcs")
clv_result = betting_calcs.clv({"params": {"bet_odds": -110, "close_odds": "-130,+110"}})
# Fair close 273/503 against 11/21 taken: CLV = 200/5533.
if not clv_result["status"] or abs(clv_result["data"]["clv"] - 200 / 5533) > 1e-6:
    raise SystemExit("betting clv drift")
scored = betting_calcs.score_bets(
    {"params": {"bets": [{"prob": 0.6, "result": "win"}, {"prob": 0.25, "result": "loss"}]}}
)
# Brier = ((0.6 - 1)^2 + 0.25^2) / 2 = 0.11125.
if not scored["status"] or abs(scored["data"]["brier"] - 0.11125) > 1e-9:
    raise SystemExit("betting score_bets drift")

# 0.45.0: devig methods, checked against closed forms on a 0.6/0.3/0.2 book.
additive = betting_calcs.devig({"params": {"odds": "0.6,0.3,0.2", "format": "probability", "method": "additive"}})
# Additive removes the 0.1 overround evenly: 0.6 - 0.1/3 = 17/30.
if not additive["status"] or abs(additive["data"]["outcomes"][0]["fair_prob"] - 17 / 30) > 1e-6:
    raise SystemExit("betting devig additive drift")
shin = betting_calcs.devig({"params": {"odds": "0.6,0.3,0.2", "format": "probability", "method": "shin"}})
if not shin["status"] or abs(shin["data"]["shin_z"] - 0.050670960845) > 1e-9:
    raise SystemExit("betting devig shin drift")

# 0.45.1: blank shaping params mean "not given"; game logs keep the competition column.
shaping = importlib.import_module("sports_skills._shaping")
blank_rows, blank_meta = shaping.shape_rows([{"a": 1}], {"fields": "", "sort_by": " ", "limit": ""})
if blank_rows != [{"a": 1}] or blank_meta != {}:
    raise SystemExit("blank shaping params drift")
if "competition" not in espn_base.GAME_LOG_IDENTITY:
    raise SystemExit("game log competition identity drift")

# 0.45.2: soccer season totals and merged league game logs (football needs its
# dependencies to import, so its installed source is checked), and ESPN's numeric season types.
football_source = (Path(espn_base.__file__).parent / "football" / "_connector.py").read_text(encoding="utf-8")
if "def _season_totals(statistics):" not in football_source or "league=league" not in football_source:
    raise SystemExit("football season totals drift")
if espn_base._GAME_LOG_SEASON_TYPE_ALIASES.get("3") != "postseason" or espn_base._event_league_code(
    {"links": [{"href": "sportscenter://x/showGame?gameId=1&leagueAbbrev=bra.1"}]}
) != "bra.1":
    raise SystemExit("game log league and season type drift")

# 0.45.3: the shared cross-process cache round-trips (and is skipped when off).
shared_cache = importlib.import_module("sports_skills._shared_cache")
with tempfile.TemporaryDirectory() as _cache_dir:
    os.environ[shared_cache.DIR_ENV] = _cache_dir
    shared_cache.put("probe:key", {"v": 1}, 60)
    if shared_cache.get("probe:key") != {"v": 1}:
        raise SystemExit("shared cache drift")
    os.environ[shared_cache.ENABLE_ENV] = "off"
    if shared_cache.get("probe:key") is not None:
        raise SystemExit("shared cache off switch drift")
    del os.environ[shared_cache.ENABLE_ENV], os.environ[shared_cache.DIR_ENV]

# 0.45.4: schedule bookends, and game log season spans per league.
_bookends = espn_base.schedule_bookends(
    [
        {"status": "closed", "start_time": "2026-10-20T00:00Z"},
        {"status": "closed", "start_time": "2026-12-01T00:00Z"},
        {"status": "not_started", "start_time": "2026-12-20T00:00Z"},
    ]
)
if (_bookends["last_game"] or {}).get("start_time") != "2026-12-01T00:00Z" or (
    _bookends["next_game"] or {}
).get("start_time") != "2026-12-20T00:00Z":
    raise SystemExit("schedule bookends drift")
if (
    espn_base._game_log_season("2024-25", "basketball/nba") != 2025
    or espn_base._game_log_season("2024-25", "football/nfl") != 2024
    or espn_base._game_log_season("2025-27", "basketball/nba") is not None
):
    raise SystemExit("game log season span drift")
# 0.45.5: season_type is published as a string, so agents can send its documented words.
if '_STRING_SCHEMA_PARAMS = {"season_type"}' not in cli_source or "if name in _STRING_SCHEMA_PARAMS:" not in cli_source:
    raise SystemExit("season_type schema drift")

# 0.45.6: a shared city is insufficient to identify the teams on another venue.
if not connector._listing_titles_match("Mets vs Padres", "San Diego Padres @ New York Mets", "mlb") or (
    connector._listing_titles_match("New York Mets vs Padres", "New York Yankees @ San Diego Padres", "mlb")
):
    raise SystemExit("listing identity drift")

# 0.45.7: season-winner words find Kalshi's "<year> Pro Basketball Champion" event.
kalshi = importlib.import_module("sports_skills.kalshi._connector")
_champion = {"event_ticker": "KXNBA-27", "title": "2027 Pro Basketball Champion", "markets": [{"ticker": "KXNBA-27-SAS"}]}
_game = {"event_ticker": "KXNBAGAME-26DEC18LALMIN", "title": "Los Angeles L vs Minnesota", "markets": [{"ticker": "G"}]}
kalshi._fetch_events_paged = lambda *_args, **_kwargs: ([_champion, _game], None)
for _query in ("NBA champion", "NBA championship", "NBA title", "2027 winner"):
    _found = kalshi.search_markets({"params": {"sport": "nba", "query": _query}})
    if [m["event_ticker"] for m in _found["data"]["markets"]] != ["KXNBA-27"]:
        raise SystemExit("kalshi champion search drift")
# 0.45.15: a player is found with or without the accents in the name.
if kalshi._plain("Luka Dončić") != "luka doncic":
    raise SystemExit("kalshi accent drift")
# 0.45.16: a schedule names the days between a team's last and next game.
if (
    espn_base.schedule_bookends(
        [
            {"start_time": "2026-12-21T01:00Z", "status": "closed"},
            {"start_time": "2026-12-24T00:30Z", "status": "not_started"},
        ]
    )["days_off"]
    != "No game on Mon, Dec 21 or Tue, Dec 22. Last game: Sun, Dec 20. Next game: Wed, Dec 23."
):
    raise SystemExit("schedule days off drift")

# 0.45.10: football season schedules are read by calendar year, and only a
# complete, non-empty read of both years replaces the per-team path. The
# installed readers are compiled from the installed bytes (requests is absent).
_football_readers = {
    "incomplete_page": espn_base.incomplete_page,
    "_normalize_espn_event": lambda event, slug: {"id": event["id"], "start_time": event["date"]},
}
exec(
    compile(
        ast.Module(
            body=[
                node
                for node in football_tree.body
                if (isinstance(node, ast.FunctionDef) and node.name in ("_espn_scoreboard_all", "_espn_season_by_year"))
                or (
                    isinstance(node, ast.Assign)
                    and [getattr(target, "id", None) for target in node.targets] == ["_ESPN_SCOREBOARD_LIMIT"]
                )
            ],
            type_ignores=[],
        ),
        str(football_path),
        "exec",
    ),
    _football_readers,
)


def _season_year_rows(year, date, season=2026):
    return {"id": f"{year}-{date}", "date": f"{year}-{date}T15:00Z", "season": {"year": season}}


for _second_year, _expected in (
    ({"events": [_season_year_rows(2027, "03-01")]}, ["2026-09-01", "2027-03-01"]),
    ({"events": []}, []),
    ({"events": [_season_year_rows(2027, "03-01")], "hasMore": True}, []),
    ({"error": True}, []),
):
    _football_readers["_espn_request"] = lambda slug, resource, params, second=_second_year, **_options: (
        second if params["dates"] == "2027" else {"events": [_season_year_rows(2026, "09-01")]}
    )
    _season = _football_readers["_espn_season_by_year"]("eng.1", "premier-league", 2026)
    if [event["id"] for event in _season] != _expected:
        raise SystemExit(f"football season schedule read drift: {_second_year!r} {_season!r}")


def _football_function(name, namespace):
    """Compile one installed football function into ``namespace`` and return it."""
    (node,) = [node for node in football_tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    # Decorators (replay guards) need the full import graph; the body is what is checked.
    bare = ast.FunctionDef(**{**{field: getattr(node, field) for field in node._fields}, "decorator_list": []})
    node = ast.copy_location(bare, node)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(football_path), "exec"), namespace)
    return namespace[name]


# The daily read files every combined row under its league; one row without a
# league uid makes it read each league instead of dropping that game.
def _daily_row(event_id, uid):
    return {"id": event_id, **({"uid": uid} if uid else {})}


for _combined, _expected_reads in (
    ([_daily_row("1", "s:600~l:700~e:1"), _daily_row("2", "s:600~l:700~e:2")], 0),
    ([_daily_row("1", "s:600~l:700~e:1"), _daily_row("2", None)], 1),
):
    _daily_reads = []
    _daily = _football_function(
        "get_daily_schedule",
        {
            "re": re,
            "datetime": None,
            "daily_schedule_notes": ContextVar("daily_schedule_notes", default=None),
            "incomplete_page": lambda page: False,
            "_complete_espn_match": lambda event: True,
            "_espn_match_id": lambda event: event["id"],
            "_espn_match_teams": lambda event: event["id"],
            "_espn_match_note": lambda event: None,
            "LEAGUES": {"premier-league": {"espn": "eng.1", "espn_id": "700"}},
            "_espn_scoreboard_all": lambda slug, date_key, rows=_combined: rows,
            "_espn_request": lambda slug, resource, params, rows=_combined, **_options: (
                _daily_reads.append(slug) or {"events": rows}
            ),
            "_normalize_espn_event": lambda event, slug: {"id": event["id"]},
        },
    )
    try:
        _day = _daily({"params": {"date": "2026-09-01"}})
    except Exception as exc:
        raise SystemExit(f"football daily schedule read drift: {exc!r}") from None
    if [event["id"] for event in _day.get("events", [])] != ["1", "2"] or len(_daily_reads) != _expected_reads:
        raise SystemExit(f"football daily schedule read drift: {_day!r} {_daily_reads!r}")

# 0.45.10: football team schedules keep a penalty shootout through the shared
# schedule checks, and a named season refuses rows filed under another year.
_cup_side = {"id": "819", "homeAway": "home", "team": {"id": "819"}}
_cup_tie = {
    "id": "2",
    "date": "2026-10-23T00:30Z",
    "competitions": [
        {
            "id": "2",
            "date": "2026-10-23T00:30Z",
            "status": {"type": {"name": "STATUS_FINAL_PEN", "state": "post", "completed": True}},
            "competitors": [
                {**_cup_side, "score": {"value": 1.0, "displayValue": "1", "shootoutScore": 4.0}},
                {
                    "id": "7",
                    "homeAway": "away",
                    "team": {"id": "7"},
                    "score": {"value": 1.0, "displayValue": "1", "shootoutScore": 3.0},
                },
            ],
        }
    ],
}
_kept = []


def _keep_shootout(row):
    _kept.append([side.get("shootoutScore") for side in row["competitions"][0]["competitors"]])
    return {"status": "closed", "start_time": row["date"]}


_checked = espn_base.normalize_team_schedule({"events": [_cup_tie]}, "819", "soccer", _keep_shootout)
if _checked.get("error") or _kept != [[4.0, 3.0]]:
    raise SystemExit(f"football shootout drift: {_checked!r} {_kept!r}")
_other_season = espn_base.merge_schedule_pages(
    [{"events": [{"id": "20", "date": "2026-08-15T19:00Z", "season": {"year": 2026}}]}], "819", 2024
)
if not _other_season.get("error"):
    raise SystemExit("football named season drift")


# The installed team schedule keeps only the named league's games, and a named
# season on the all-competitions feed refuses a row filed under another year.
def _team_game(event_id, competition, season):
    return {
        "id": event_id,
        "date": f"2026-0{event_id}-01T15:00Z",
        "season": {"year": season},
        "competition": competition,
        "competitions": [
            {
                "id": event_id,
                "status": {"type": {"name": "STATUS_FINAL", "state": "post", "completed": True}},
                "competitors": [
                    {"id": "819", "homeAway": "home", "team": {"id": "819"}, "score": {"value": 2.0}},
                    {"id": "7", "homeAway": "away", "team": {"id": "7"}, "score": {"value": 1.0}},
                ],
            }
        ],
    }


_competitions = {"premier-league": ({"espn": "eng.1"}, "premier-league"), "fa-cup": ({"espn": "eng.fa"}, "fa-cup")}
for _team_params, _team_rows, _expected in (
    (
        {"team_id": "819", "league_slug": "premier-league"},
        [_team_game("1", "premier-league", 2026), _team_game("2", "fa-cup", 2026)],
        ["1"],
    ),
    ({"team_id": "819", "season_year": "2024"}, [_team_game("1", "premier-league", 2026)], None),
):
    _team_schedule = _football_function(
        "get_team_schedule",
        {
            "_resolve_team_id": lambda team_id, params=None: team_id,
            "_resolve_competition": lambda wanted: _competitions.get(wanted, (None, wanted)),
            "_espn_request": lambda slug, resource, query, rows=_team_rows, **_options: {
                "events": [] if query.get("fixture") else rows
            },
            "_as_dict": lambda value: value if isinstance(value, dict) else {},
            "merge_schedule_pages": espn_base.merge_schedule_pages,
            "normalize_team_schedule": espn_base.normalize_team_schedule,
            "schedule_bookends": espn_base.schedule_bookends,
            "_normalize_espn_schedule_row": lambda row, slug: {
                "id": row["id"],
                "status": "closed",
                "start_time": row["date"],
                "competition": {"id": row["competition"]},
                "competitors": [],
            },
        },
    )
    _team = _team_schedule({"params": _team_params})
    _found = None if _team.get("error") else [event["id"] for event in _team.get("events", [])]
    if _found != _expected:
        raise SystemExit(f"football team schedule filter drift: {_team_params!r} {_team!r}")

# 0.45.10: one team search, and a reply that cannot be read falls back to the leagues.
_search_reader = {
    "json": json,
    "unicodedata": unicodedata,
    "urllib": urllib,
    "_USER_AGENT": "probe",
    "_espn_rate_limiter": None,
    "_resolve_competition": lambda slug: (None, slug),
    "_detect_current_season": lambda slug, espn_slug: None,
    "_normalize_espn_team": lambda item: {"id": str(item["id"]), "name": item["displayName"]},
    "_teams_match": lambda query, name: False,
    "_is_womens_league": lambda slug: False,
}
exec(
    compile(
        ast.Module(
            body=[
                node
                for node in football_tree.body
                if isinstance(node, ast.FunctionDef) and node.name == "_espn_search_teams"
            ],
            type_ignores=[],
        ),
        str(football_path),
        "exec",
    ),
    _search_reader,
)
for _reply, _expected in (
    ({"items": []}, []),
    ({"items": [{"id": "819", "displayName": "Flamengo", "defaultLeagueSlug": "bra.1"}]}, ["819"]),
    ({"error": True}, None),
    ({"items": [{}]}, None),
    ({"items": [{"id": "819", "displayName": "Flamengo", "logos": [None]}]}, None),
):
    _search_reader["_http_fetch"] = lambda url, reply=_reply, **kwargs: (json.dumps(reply).encode(), None)
    _found = _search_reader["_espn_search_teams"]("Flamengo")
    if (None if _found is None else [r["team"]["id"] for r in _found]) != _expected:
        raise SystemExit(f"football team search reply drift: {_reply!r} {_found!r}")

# 0.45.10: F1 standings, season stats and comparisons total full-season results
# (fastf1 and pandas are absent after --no-deps, so the installed source is read).
f1_source = (root / "sports_skills/f1/_connector.py").read_text(encoding="utf-8")
for _needle in (
    "def _season_results(kind, year):",
    "def _result_rows(kind, year, rounds=None):",
    'season_rows = _result_rows("race_results", year)',
    "did not take part in the",
    'return rows[column].fillna("").astype(str)',
):
    if _needle not in f1_source:
        raise SystemExit(f"f1 season results drift: {_needle}")

request = b'{"requires":[],"optional":[]}'
successes = (
    ("arena_soccer_event", "soccer-exact-authoritative", "with_iptc_graph"),
    ("arena_nfl_event", "nfl-exact-authoritative", "with_iptc_graph"),
    ("arena_nba_event", "nba-exact-authoritative", "with_iptc_graph"),
    ("arena_soccer_event", "soccer-exact-provider-scoped", "operational_only"),
    ("arena_nfl_event", "nfl-exact-provider-scoped", "operational_only"),
    ("arena_nba_event", "nba-exact-provider-scoped", "operational_only"),
    ("arena_soccer_event", "soccer-reduced-provider-scoped", "operational_only"),
    ("arena_soccer_longitudinal", "soccer-date-range-string", "operational_only"),
    ("arena_soccer_longitudinal", "soccer-season-number", "operational_only"),
    ("arena_nfl_longitudinal", "nfl-rolling-anchor-number", "operational_only"),
    ("arena_nfl_longitudinal", "nfl-season-string", "operational_only"),
    ("arena_nba_longitudinal", "nba-career-string", "operational_only"),
)
for operation, fixture_id, mode in successes:
    arguments = f'{{"fixture_id":"{fixture_id}"}}'.encode()
    if "longitudinal" in operation:
        output = canonical.to_longitudinal_envelope(
            operation=operation,
            request_bytes=request,
            operation_arguments_bytes=arguments,
            consumer_tier="prototype",
        )
        root = json.loads(output)["machina_longitudinal_schema"]
    else:
        output = canonical.to_successor_envelope(
            operation=operation,
            request_bytes=request,
            operation_arguments_bytes=arguments,
            output_mode=mode,
            consumer_tier="prototype",
        )
        root = json.loads(output)["machina_sports_schema"]
    if root["rights"]["operation"] != operation:
        raise SystemExit(f"installed operation returned wrong rights: {operation}")

refusals = (
    (
        "arena_soccer_refusal_event",
        b'{"fixture_id":"provider-scoped-graph"}',
        "with_iptc_graph",
        "prototype",
        request,
        "canonical-identity-required-for-graph",
    ),
    (
        "arena_soccer_refusal_event",
        b'{"fixture_id":"reduced-graph"}',
        "with_iptc_graph",
        "prototype",
        request,
        "exact-event-start-time-required",
    ),
    (
        "arena_soccer_refusal_event",
        b'{"fixture_id":"source-representation-mismatch"}',
        "operational_only",
        "prototype",
        request,
        "source-representation-mismatch",
    ),
    (
        "arena_nfl_refusal_event",
        b'{"fixture_id":"rights-ineligible"}',
        "operational_only",
        "production",
        request,
        "consumer-tier-not-allowed",
    ),
    (
        "arena_nfl_refusal_event",
        b'{"fixture_id":"unsupported-capability"}',
        "operational_only",
        "prototype",
        b'{"requires":["adapter.can_supply.event.action.spatial_evidence"],"optional":[]}',
        "required-adapter-capability-missing",
    ),
    (
        "arena_nba_refusal_event",
        b'{"fixture_id":"ambiguous-identity"}',
        "with_iptc_graph",
        "prototype",
        request,
        "canonical-identity-required-for-graph",
    ),
    (
        "arena_nba_refusal_event",
        b'{"fixture_id":"unpromised-managed-collection"}',
        "operational_only",
        "prototype",
        request,
        "unpromised-managed-collection-present",
    ),
    (
        "arena_nba_refusal_event",
        b'{"fixture_id":"unresolved-identity"}',
        "with_iptc_graph",
        "prototype",
        request,
        "canonical-identity-required-for-graph",
    ),
    (
        "arena_nfl_refusal_event",
        b'{"event_id":"1","event_id":"2"}',
        "operational_only",
        "prototype",
        request,
        "duplicate-json-key",
    ),
    (
        "arena_nfl_refusal_event",
        b'{"api_key":"synthetic-not-a-secret"}',
        "operational_only",
        "prototype",
        request,
        "secret-operation-argument-forbidden",
    ),
    (
        "arena_nfl_refusal_event",
        b'{"undeclared_selector":"synthetic"}',
        "operational_only",
        "prototype",
        request,
        "unknown-operation-argument",
    ),
)
for operation, arguments, mode, tier, request_bytes, expected in refusals:
    try:
        canonical.to_successor_envelope(
            operation=operation,
            request_bytes=request_bytes,
            operation_arguments_bytes=arguments,
            output_mode=mode,
            consumer_tier=tier,
        )
    except successor.CanonicalContractError as error:
        if error.reason != expected:
            raise SystemExit(f"installed refusal drift: {operation}: {error.reason}") from error
    else:
        raise SystemExit(f"installed refusal unexpectedly succeeded: {operation}")

try:
    importlib.import_module("machina_sports_canonical")
except ModuleNotFoundError:
    pass
else:
    raise SystemExit("external machina_sports_canonical dependency is present")
