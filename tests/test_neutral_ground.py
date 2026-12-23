"""A game on neutral ground is "A vs B", with the place it is played: ESPN writes "A at B" for it too."""

import copy
import importlib

import pytest

from sports_skills import markets, nfl
from sports_skills.markets import _connector as connector
from tests.test_fantasy_projections import ROSTER, served, transport  # noqa: F401
from tests.test_fantasy_projections import _event as nfl_event
from tests.test_football_player_points import MONDAY, _summary
from tests.test_game_lines import MARGINS, OVERS, _event, _games, venue  # noqa: F401
from tests.test_scan_ev_right_game import PACERS, _espn_game, _listing, _scan, venues  # noqa: F401
from tests.test_schedule_board_reads import board, espn, espn_event, rows  # noqa: F401

PARIS = {"neutralSite": True, "venue": {"fullName": "Accor Arena", "address": {"city": "Paris"}}}
PELS, SPURS = "New Orleans Pelicans", "San Antonio Spurs"


def _game(neutral=True, **more):
    return espn_event("1", PELS, SPURS, "2027-01-14T19:00Z", competition={**PARIS, "neutralSite": neutral}, **more)


@pytest.mark.parametrize("league", ["nba", "nfl", "nhl", "mlb", "wnba", "cfb", "cbb"])
@pytest.mark.parametrize("neutral, name", [(True, f"{PELS} vs {SPURS}"), (False, f"{PELS} at {SPURS}"), ("true", f"{PELS} at {SPURS}")])
def test_every_scoreboard_names_a_game_on_neutral_ground_with_vs(league, neutral, name):
    normalize = importlib.import_module(f"sports_skills.{league}._connector")._normalize_event
    assert normalize(copy.deepcopy(_game(neutral)))["name"] == name


def test_the_board_says_where_a_game_on_neutral_ground_is_played(espn):  # noqa: F811
    """The New Orleans Bowl was "Louisiana at Jacksonville State", and New Mexico at Boise State is played in California."""
    espn["pages"]["nba"] = {"events": [_game(), espn_event("2", "Dallas Mavericks", "Detroit Pistons", "2027-01-15T00:00Z")]}
    paris, detroit = rows(board(sport="nba", date="2027-01-14"), "nba")
    assert (paris["game"], paris["neutral_site"]) == (f"{PELS} vs {SPURS}", "Accor Arena, Paris")
    assert paris["home_team_on_paper"] == SPURS  # "A vs B" alone was read as A at home
    assert detroit["game"] == "Dallas Mavericks at Detroit Pistons"
    assert not {"neutral_site", "home_team_on_paper"} & set(detroit)


def test_a_neutral_site_espn_does_not_name_is_still_no_home_game(espn):  # noqa: F811
    espn["pages"]["nba"] = {"events": [espn_event("1", PELS, SPURS, "2027-01-14T19:00Z", competition={"neutralSite": True})]}
    (row,) = rows(board(sport="nba", date="2027-01-14"), "nba")
    assert (row["game"], row["neutral_site"]) == (f"{PELS} vs {SPURS}", "place not named")


@pytest.fixture
def paris(venue, monkeypatch):  # noqa: F811
    """Kalshi's lines for the Paris game and a game in Detroit that night, and ESPN's schedule."""
    venue["KXNBASPREAD"] = []
    venue["KXNBATOTAL"] = [
        _event("KXNBATOTAL", "27JAN14", "NOPSAS", "New Orleans vs San Antonio: Total Points", OVERS),
        _event("KXNBATOTAL", "27JAN14", "DALDET", "Dallas vs Detroit: Total Points", OVERS),
        _event("KXNBATOTAL", "27JAN17", "SASNOP", "San Antonio vs New Orleans: Total Points", OVERS),
    ]
    teams = {"away": {"name": PELS, "abbreviation": "NO"}, "home": {"name": SPURS, "abbreviation": "SA"}}
    asked = []

    def schedule(sport, date, warnings=None):
        asked.append((sport, date))
        return [{**teams, "start_time": f"{date}T19:00Z", "neutral_site": date == "2027-01-14"}]

    monkeypatch.setattr(connector, "_fetch_schedule", schedule)
    return asked


def test_a_line_of_a_game_on_neutral_ground_names_no_home_team(paris):
    assert _games(markets.get_game_lines(sport="nba")) == [
        "Dallas at Detroit: Total Points",
        "New Orleans vs San Antonio: Total Points",
        "San Antonio at New Orleans: Total Points",
    ]
    assert sorted(paris) == [("nba", "2027-01-14"), ("nba", "2027-01-17")]


def test_a_schedule_that_cannot_be_read_leaves_the_title_as_it_was(paris, monkeypatch):
    def down(sport, date, warnings=None):
        raise RuntimeError("ESPN is down")

    monkeypatch.setattr(connector, "_fetch_schedule", down)
    result = markets.get_game_lines(sport="nba", date="2027-01-14")
    assert _games(result) == ["Dallas at Detroit: Total Points", "New Orleans at San Antonio: Total Points"]
    assert not result["data"].get("warnings")


KINDS = [
    # Bowls, the Super Bowl, a game abroad and a tournament, as ESPN marks them.
    ("cfb", "Louisiana Ragin' Cajuns", "Jacksonville State Gamecocks", True, "Caesars Superdome", "New Orleans"),
    ("cfb", "USC Trojans", "Ole Miss Rebels", True, "Allegiant Stadium", "Las Vegas"),
    ("nfl", "Seattle Seahawks", "New England Patriots", True, "Levi's Stadium", "Santa Clara"),
    ("nfl", "Houston Texans", "Jacksonville Jaguars", True, "Wembley Stadium", "London"),
    ("nhl", "Carolina Hurricanes", "Seattle Kraken", True, "Veikkaus Arena", "Helsinki"),
    ("cbb", "Howard Bison", "Michigan Wolverines", True, "KeyBank Center", "Buffalo"),
    # A playoff game on campus, a conference final and an ordinary night have a home team.
    ("cfb", "Alabama Crimson Tide", "Oklahoma Sooners", False, "Memorial Stadium", "Norman"),
    ("nfl", "Los Angeles Rams", "Seattle Seahawks", False, "Lumen Field", "Seattle"),
    ("nba", "Dallas Mavericks", "Detroit Pistons", False, "Little Caesars Arena", "Detroit"),
    # Nothing said: nothing changed.
    ("cbb", "New Mexico Lobos", "Boise State Broncos", None, "The Pavilion", "San Juan Capistrano"),
]


@pytest.mark.parametrize("league, away, home, neutral, stadium, city", KINDS)
def test_only_a_game_espn_marks_neutral_is_written_with_vs(espn, league, away, home, neutral, stadium, city):  # noqa: F811
    mark = {} if neutral is None else {"neutralSite": neutral}
    spot = {**mark, "venue": {"fullName": stadium, "address": {"city": city}}}
    espn["pages"][league] = {"events": [espn_event("1", away, home, "2027-01-14T19:00Z", competition=spot)]}
    (row,) = rows(board(sport=league, date="2027-01-14"), league)
    assert row["game"] == f"{away} {'vs' if neutral else 'at'} {home}"
    assert row.get("neutral_site") == (f"{stadium}, {city}" if neutral else None)


@pytest.mark.parametrize("league", ["nba", "nfl", "nhl", "mlb", "wnba", "cfb", "cbb"])
@pytest.mark.parametrize("neutral, word", [(True, "vs"), (False, "@"), (None, "@")])
def test_a_game_summary_and_what_is_compared_from_it_say_so_too(league, neutral, word):
    summary = _summary(20, 23, MONDAY)
    if neutral is not None:
        summary["header"]["competitions"][0]["neutralSite"] = neutral
    data = importlib.import_module(f"sports_skills.{league}._connector")._normalize_game_summary(summary)
    assert data["game_info"].get("neutral_site") == (True if neutral else None)
    game = {"identity": connector._game_identity(data)}
    assert connector._matchup(game) == f"New England Patriots {word} Kansas City Chiefs"


def test_the_nba_play_by_play_writes_it_so_as_well():
    from sports_skills.nba import _connector as nba

    header = {"competitions": [{**PARIS, "competitors": [
        {"homeAway": "home", "team": {"displayName": SPURS, "abbreviation": "SA"}},
        {"homeAway": "away", "team": {"displayName": PELS, "abbreviation": "NO"}},
    ]}]}  # fmt: skip
    event = nba._normalize_event(nba._summary_event({"header": header}))
    assert (event["name"], event["short_name"]) == (f"{PELS} vs {SPURS}", "NO VS SA")


def test_a_fantasy_player_is_not_at_the_other_teams_stadium_in_london(served):  # noqa: F811
    away_and_home = nfl_event("14", "8")
    away_and_home["competitions"][0]["neutralSite"] = True
    served(*ROSTER, events=[away_and_home])
    games = {row["name"]: row["game"] for row in nfl.get_fantasy_projections()["data"]["players"]}
    assert (games["Jahmyr Gibbs"], games["Kyren Williams"]) == ("vs Los Angeles Rams", "vs Detroit Lions")


def test_the_lines_and_prices_of_a_game_stay_with_their_team_on_neutral_ground(paris, venue, monkeypatch):  # noqa: F811
    """Only the title changes: the ticker, the team each spread names and every price are the same."""
    venue["KXNBASPREAD"] = [
        _event("KXNBASPREAD", "27JAN14", "NOPSAS", "New Orleans vs San Antonio: Spread",
               [(title.replace("Los Angeles L", "San Antonio").replace("Denver", "New Orleans"), yes, no) for title, yes, no in MARGINS]),
    ]  # fmt: skip
    neutral = markets.get_game_lines(sport="nba", query="San Antonio")
    monkeypatch.setattr(connector, "_fetch_schedule", lambda *_args: [])
    home = markets.get_game_lines(sport="nba", query="San Antonio")
    assert "New Orleans vs San Antonio: Spread" in _games(neutral) and "New Orleans at San Antonio: Spread" in _games(home)
    spread = next(event for event in neutral["data"]["kalshi"] if event["line"] == "spread")
    assert spread["main_line"] == {"title": "San Antonio wins by over 2.5 points", "yes_price": 49, "no_price": 53}
    for event in neutral["data"]["kalshi"] + home["data"]["kalshi"]:
        event["title"] = event["title"].replace(" vs ", " at ")
    assert neutral["data"] == home["data"]


@pytest.mark.parametrize("neutral", [True, False])
def test_the_value_scan_prices_the_right_team_on_neutral_ground(venues, neutral):  # noqa: F811
    game = _espn_game(*PACERS, "2026-12-13T21:00Z")
    game["competitions"][0]["neutralSite"] = neutral
    listing = _listing("26DEC13DETIND", ("IND", "DET"), "NBA")
    listing["title"] = "Detroit vs Indiana"
    venues.update(games=[game], listing=listing, bids={"IND": ".55", "DET": ".42"})
    data = _scan(sport="nba", date="2026-12-13")["data"]
    assert [(row["matchup"], row["team"], row["identifier"], row["cost"]) for row in data["opportunities"]] == [
        (f"Detroit Pistons {'vs' if neutral else '@'} Indiana Pacers", "Indiana Pacers", "KXNBAGAME-26DEC13DETIND-IND", 0.45)
    ]


def test_one_read_covers_the_nfls_week(venue, monkeypatch):  # noqa: F811
    """Its five days read one by one took 1.7 seconds. A day the week's page lacks is still read."""
    days = [("26DEC24", "HOUPHI"), ("26DEC27", "BALPIT"), ("27JAN03", "NOATL")]
    venue["KXNFLSPREAD"] = []
    venue["KXNFLTOTAL"] = [_event("KXNFLTOTAL", day, pair, "Away vs Home: Total Points", OVERS) for day, pair in days]
    asked = []

    def game(away, home, start, neutral):
        return {"away": {"abbreviation": away}, "home": {"abbreviation": home}, "start_time": start, "neutral_site": neutral}

    week = [game("HOU", "PHI", "2026-12-25T01:15Z", False), game("BAL", "PIT", "2026-12-27T18:00Z", True)]

    def schedule(sport, date, warnings=None):
        asked.append(date)
        return [game("NO", "ATL", "2027-01-03T18:00Z", True)] if date else week

    monkeypatch.setattr(connector, "_fetch_schedule", schedule)
    titles = {event["event_ticker"][-6:].lstrip("0123456789"): event["title"] for event in markets.get_game_lines(sport="nfl")["data"]["kalshi"]}
    assert asked == [None, "2027-01-03"]
    assert [title for _, title in sorted(titles.items())] == [
        "Away vs Home: Total Points", "Away at Home: Total Points", "Away vs Home: Total Points",
    ]  # fmt: skip
