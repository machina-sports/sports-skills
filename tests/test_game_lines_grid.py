"""get_game_lines over every kind of query and date against one made-up league: rules that hold in each cell."""

import itertools

import pytest

from sports_skills import _espn_base, markets
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector

#: The real read; conftest keeps it from the network in every other test.
TEAM_SCHEDULE = connector._team_schedule

TEAMS = {
    "LAL": ("13", "Los Angeles", "Lakers", "LAL"),
    "LAC": ("12", "LA", "Clippers", "LAC"),
    "GSW": ("9", "Golden State", "Warriors", "GS"),
    "MEM": ("29", "Memphis", "Grizzlies", "MEM"),
    "POR": ("22", "Portland", "Trail Blazers", "POR"),
    "UTA": ("26", "Utah", "Jazz", "UTAH"),
    "BKN": ("17", "Brooklyn", "Nets", "BKN"),
}
ROWS = [
    {"id": tid, "displayName": f"{place} {nick}", "name": nick, "location": place, "abbreviation": abbr}
    for tid, place, nick, abbr in TEAMS.values()
]
#: (venue day, away, home, status, score); the day's games start at 7:30 pm Eastern.
GAMES = [
    ("2026-10-21", "GSW", "LAL", "closed", (101, 110)),
    ("2026-10-25", "LAL", "UTA", "closed", (108, 101)),
    ("2026-10-27", "LAL", "POR", "closed", (99, 97)),
    ("2026-10-28", "LAC", "LAL", "closed", (120, 118)),
    ("2026-11-02", "UTA", "LAL", "postponed", None),
    ("2026-11-20", "UTA", "LAL", "closed", (115, 109)),
    ("2026-12-26", "MEM", "LAL", "closed", (104, 112)),
    ("2026-12-26", "LAC", "GSW", "closed", (95, 100)),
    ("2026-12-27", "GSW", "LAL", "not_started", None),
    ("2026-12-27", "MEM", "LAC", "not_started", None),
    ("2026-12-28", "GSW", "POR", "not_started", None),
    ("2026-12-29", "LAL", "LAC", "not_started", None),
    ("2026-12-31", "LAL", "UTA", "not_started", None),
    ("2027-01-01", "POR", "LAL", "postponed", None),
    ("2027-01-05", "MEM", "LAL", "not_started", None),
]
#: ESPN's schedule can write a team's code unlike its team list does: Utah is "UTAH" in the list, "UTA" in games.
SCHEDULE_CODE = {"UTA": "UTA"}
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def _side(key, home_away, score):
    tid, place, nick, abbr = TEAMS[key]
    won = bool(score) and score[home_away == "home"] > score[home_away != "home"]
    team = {"id": tid, "name": f"{place} {nick}", "abbreviation": SCHEDULE_CODE.get(key, abbr)}
    return {"team": team, "home_away": home_away, "score": score and score[home_away == "home"], "winner": won}


def _espn(day, away, home, status, score):
    y, m, d = map(int, day.split("-"))
    start = f"{y:04d}-{m:02d}-{d + 1:02d}T00:30Z" if d < 28 else f"{day}T23:30Z"
    return {
        "name": f"{_side(away, 'away', None)['team']['name']} at {_side(home, 'home', None)['team']['name']}",
        "start_time": start,
        "status": status,
        "status_detail": "Final" if status == "closed" else "",
        "neutral_site": False,
        "competitors": [_side(home, "home", score), _side(away, "away", score)],
    }


def _ticker_day(day):
    y, m, d = day.split("-")
    return f"{y[2:]}{MONTHS[int(m) - 1]}{d}"


def _lines(day, away, home):
    pair, place = away + home, (TEAMS[away][1], TEAMS[home][1])
    spread = f"KXNBASPREAD-{_ticker_day(day)}{pair}"
    total = f"KXNBATOTAL-{_ticker_day(day)}{pair}"
    market = {"status": "active", "yes_bid_dollars": "0.4800", "no_bid_dollars": "0.5000"}
    return {
        "KXNBASPREAD": {
            "event_ticker": spread,
            "title": f"{place[0]} vs {place[1]}: Spread",
            "markets": [{**market, "ticker": f"{spread}-{home}3", "title": f"{place[1]} wins by over 2.5 points"}],
        },
        "KXNBATOTAL": {
            "event_ticker": total,
            "title": f"{place[0]} vs {place[1]}: Total Points",
            "markets": [{**market, "ticker": f"{total}-220", "title": "Over 220.5 points scored"}],
        },
    }


def _open(mode):
    """The games with lines open: every game to play, only the first day's, or none of the Lakers'."""
    games = [g for g in GAMES if g[3] == "not_started"]
    if mode == "first day":
        return [g for g in games if g[0] == games[0][0]]
    if mode == "none":
        return [g for g in games if "LAL" not in g[1:3]]
    return games


@pytest.fixture
def league(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    state = {"mode": "open", "read": set()}

    class Module:
        def __init__(self, sport):
            pass

        def get_team_schedule(self, *, team_id):
            row, _ = _espn_base.match_team("basketball/nba", team_id, ROWS)
            if row is None:
                return {"status": False, "data": None, "message": f"No single team is called {team_id!r}."}
            team = {"id": row["id"], "name": row["displayName"], "abbreviation": row["abbreviation"]}
            events = [_espn(*g) for g in GAMES if any(TEAMS[k][0] == row["id"] for k in g[1:3])]
            return {"status": True, "data": {"team": team, "events": events, **_espn_base.schedule_bookends(events)}}

    def fetch(query, max_events, ttl=60, report=None, budget=None):
        again, state["read"] = query["series_ticker"] in state["read"], state["read"] | {query["series_ticker"]}
        if state["mode"] == "second read fails" and again:
            return [], {"error": True, "message": "Kalshi did not answer."}
        mode = "open" if state["mode"] == "second read fails" else state["mode"]
        events = [_lines(*g[:3]).get(query["series_ticker"]) for g in _open(mode)]
        return [e for e in events if e], None

    monkeypatch.setattr(kalshi, "_fetch_events_paged", fetch)
    monkeypatch.setattr(connector, "_fetch_schedule", lambda *_args: [])
    monkeypatch.setattr(connector, "_load_sport_module", Module)
    monkeypatch.setattr(connector, "_team_schedule", TEAM_SCHEDULE)
    monkeypatch.setattr(connector, "_league_teams", lambda sport: ROWS, raising=False)
    return state


#: (query, the first team, the teams the second name can mean other than the first).
QUERIES = [
    ("Los Angeles Lakers", "LAL", None),
    ("LAL", "LAL", None),
    ("Dubs", "GSW", None),
    ("Lakers vs Memphis Grizzlies", "LAL", {"MEM"}),
    ("Memphis Grizzlies vs Lakers", "MEM", {"LAL"}),
    ("LAL vs MEM", "LAL", {"MEM"}),
    ("MEM at LAL", "MEM", {"LAL"}),
    ("Lakers vs Grizz", "LAL", {"MEM"}),
    ("Dubs vs Lakers", "GSW", {"LAL"}),
    ("Lakers vs Dubs", "LAL", {"GSW"}),
    ("Lakers vs Utah Jazz", "LAL", {"UTA"}),
    ("Lakers vs UTA", "LAL", {"UTA"}),  # a code the league's list knows by another ("UTAH")
    ("UTAH vs LAL", "UTA", {"LAL"}),
    ("Lakers vs LA", "LAL", {"LAC"}),
    ("LAL vs LA", "LAL", {"LAC"}),
    ("Lakers vs Lakers", "LAL", set()),
    ("LAL vs Los Angeles Lakers", "LAL", set()),
    ("Lakers vs Nets", "LAL", set()),
]
DATES = [
    None,
    "2026-10-01",  # before the first listed game
    "2026-10-24",  # a past day off
    "2026-10-27",  # a past game day
    "2026-11-02",  # a past postponed game
    "2026-12-26",  # the day of a finished game, just before today
    "2026-12-27",  # today, a game to play
    "2026-12-28",  # a day off before the next game
    "2026-12-29",  # a future game day
    "2027-01-01",  # a future postponed game
    "2027-01-05",  # the last listed game
    "2027-02-01",  # after the last listed game
]
MODES = ["open", "first day", "none", "second read fails"]


@pytest.mark.parametrize(
    ("query", "first", "second", "date", "mode"), [(*q, d, m) for q, d, m in itertools.product(QUERIES, DATES, MODES)]
)
def test_every_query_and_date_keeps_to_the_schedule(league, query, first, second, date, mode):
    league["mode"] = mode
    params = {"query": query, **({"date": date} if date else {})}
    result = markets.get_game_lines(sport="nba", **params)
    message, data = result["message"], result.get("data") or {}

    theirs = [g for g in GAMES if first in g[1:3] and (second is None or second & set(g[1:3]) - {first})]
    to_play = [g for g in theirs if g[3] == "not_started"]
    asked = [g for g in to_play if date in (None, g[0])]
    open_now = set(_open("open" if mode == "second read fails" else mode))
    following = next((g for g in to_play if date and g[0] > date), None)

    for event in data.get("kalshi") or []:
        day = event["event_ticker"].split("-")[1][:7]
        pair = event["event_ticker"].split("-")[1][7:]
        game = next((g for g in theirs if _ticker_day(g[0]) == day and g[1] + g[2] == pair), None)
        assert game, f"{event['event_ticker']} is no game the schedule names for {query!r}"
        assert game[3] == "not_started", "a line was given for a game that is over"
        if date and game[0] != date:
            assert game == following and "lines of the next game" in message.casefold()
    if any(g in open_now for g in asked):
        assert "not open yet" not in message
        if mode != "second read fails":
            assert data.get("kalshi"), "an open line of the asked game was not given"
    held = next((g for g in theirs if date and g[0] >= date and g[3] != "postponed"), None)
    if date and held and held[3] == "closed":
        assert not data.get("kalshi") and "not open" not in message, "lines were offered for a day that is over"
    if date and held and held[3] == "closed" and held[0] != date and not any(g[0] == date for g in theirs):
        # A past day off: the finished games either side of it, with their scores.
        before = [g for g in theirs if g[0] < date and g[3] == "closed"]
        assert data["next_game"]["name"] == _espn(*held)["name"] and "score" in data["next_game"]
        assert data.get("last_game", {}).get("name") == (_espn(*before[-1])["name"] if before else None)
    if not theirs:
        assert "next_game" not in data and "last_game" not in data
    for key in ("last_game", "next_game"):
        game = data.get(key)
        if game:
            assert any(_espn(*g)["start_time"] == game.get("start_time") for g in theirs) or game.get("name") in {
                _espn(*g)["name"] for g in theirs
            }


SPORT_OF = {path: sport for sport, path in connector._ESPN_SPORT_PATHS.items() if sport in connector.GAME_LINE_SERIES}
ALIASES = [
    (SPORT_OF[path], alias, code, written)
    for path, codes in _espn_base._TEAM_CODE_ALIASES.items()
    if path in SPORT_OF
    for alias, code in codes.items()
    for written in (alias, code)
]


@pytest.mark.parametrize(("sport", "alias", "code", "written"), ALIASES)
def test_an_opponent_named_by_any_code_the_lookups_know_gets_its_game(monkeypatch, sport, alias, code, written):
    """ "NJ vs UTA" was "not open yet": the list has Utah as "UTAH", and its games write "UTA"."""
    first = {
        "id": "1",
        "displayName": "Testville Firsts",
        "name": "Firsts",
        "location": "Testville",
        "abbreviation": "TVF",
    }
    other = {
        "id": "2",
        "displayName": "Otherton Others",
        "name": "Others",
        "location": "Otherton",
        "abbreviation": code.upper(),
    }
    third = {
        "id": "3",
        "displayName": "Elsewhere Extras",
        "name": "Extras",
        "location": "Elsewhere",
        "abbreviation": "EXX",
    }

    def side(row, home_away, abbreviation=None):
        team = {"id": row["id"], "name": row["displayName"], "abbreviation": abbreviation or row["abbreviation"]}
        return {"team": team, "home_away": home_away, "score": None, "winner": False}

    def game(day, away, abbreviation=None):
        return {
            "name": f"{away['displayName']} at Testville Firsts",
            "start_time": f"2026-12-{day + 1}T00:30Z",
            "status": "not_started",
            "status_detail": "",
            "neutral_site": False,
            "competitors": [side(first, "home"), side(away, "away", abbreviation)],
        }

    games = [game(29, other, written.upper()), game(30, third)]

    class Module:
        def __init__(self, sport):
            pass

        def get_team_schedule(self, *, team_id):
            team = {"id": "1", "name": first["displayName"], "abbreviation": "TVF"}
            return {"status": True, "data": {"team": team, "events": games, **_espn_base.schedule_bookends(games)}}

    series = connector.GAME_LINE_SERIES[sport]["spread"]

    def event(day, away):
        pair = connector._kalshi_team_code(sport, {"abbreviation": away.upper()}) + "TVF"
        ticker = f"{series}-26DEC{day}{pair}"
        market = {"ticker": f"{ticker}-TVF3", "title": "Testville wins by over 2.5", "status": "active"}
        title = f"{'Otherton' if day == 29 else 'Elsewhere'} vs Testville: Spread"
        return {
            "event_ticker": ticker,
            "title": title,
            "markets": [{**market, "yes_bid_dollars": "0.48", "no_bid_dollars": "0.50"}],
        }

    listed = [event(29, written), event(30, "EXX")]
    monkeypatch.setattr(
        kalshi,
        "_fetch_events_paged",
        lambda query, *_a, **_k: (listed if query["series_ticker"] == series else [], None),
    )
    monkeypatch.setattr(connector, "_fetch_schedule", lambda *_args: [])
    monkeypatch.setattr(connector, "_load_sport_module", Module)
    monkeypatch.setattr(connector, "_team_schedule", TEAM_SCHEDULE)
    monkeypatch.setattr(connector, "_league_teams", lambda sport: [first, other, third], raising=False)
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    result = markets.get_game_lines(sport=sport, query=f"TVF vs {alias.upper()}", line="spread")
    assert [e["event_ticker"] for e in result["data"]["kalshi"]] == [listed[0]["event_ticker"]], result["message"]
