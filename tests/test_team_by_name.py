"""US-league teams by abbreviation or name, their main numbers first, and who clinched what."""

import importlib

import pytest

from sports_skills import _espn_base

LEAGUES = ("nfl", "nba", "nhl", "mlb", "wnba", "cfb", "cbb")
NAMES = ("id", "abbreviation", "location", "name", "displayName", "shortDisplayName")
TEAMS = [
    dict(zip(NAMES, row))
    for row in (
        ("25", "SF", "San Francisco", "49ers", "San Francisco 49ers", "49ers"),
        ("9", "GS", "Golden State", "Warriors", "Golden State Warriors", "Warriors"),
        ("19", "NYG", "New York", "Giants", "New York Giants", "Giants"),
        ("20", "NYJ", "New York", "Jets", "New York Jets", "Jets"),
    )
]


@pytest.fixture
def espn(monkeypatch):
    """ESPN's team list, and a record of every other request, which gets no answer."""
    asked = []

    def request(sport_path, resource="scoreboard", params=None, **kwargs):
        if resource == "teams":
            return {"sports": [{"leagues": [{"teams": [{"team": t} for t in TEAMS]}]}]}
        asked.append(resource)
        return {"error": True, "message": "stop here"}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    for league in LEAGUES:
        connector = importlib.import_module(f"sports_skills.{league}._connector")
        monkeypatch.setattr(connector, "espn_request", request)
        monkeypatch.setattr(connector, "espn_core_request", lambda path, resource, **kwargs: request(path, resource))
    return asked


@pytest.mark.parametrize("league", LEAGUES)
@pytest.mark.parametrize("team", ["SF", "sf", "49ers", "San Francisco 49ers", "San Francisco", "25", 25])
def test_a_team_is_found_by_id_abbreviation_or_name(espn, league, team):
    """"SF" got "Incomplete or conflicting team schedule", because ESPN's rows carry the id."""
    module = importlib.import_module(f"sports_skills.{league}")
    module.get_team_schedule(team_id=team)
    module.get_team_stats(team_id=team)
    assert espn[0] == "teams/25/schedule"
    assert "/teams/25/statistics" in espn[-1]


def test_a_leagues_own_three_letter_code_finds_espns_two_letter_one(espn):
    assert _espn_base.espn_team_id("basketball/nba", "GSW") == ("9", None)


@pytest.mark.parametrize("league", LEAGUES)
@pytest.mark.parametrize("team", ["New York", "Nowhere"])
def test_an_unknown_or_shared_name_asks_nothing_about_a_team(espn, league, team):
    module = importlib.import_module(f"sports_skills.{league}")
    for read in (module.get_team_schedule, module.get_team_stats):
        result = read(team_id=team)
        assert result["status"] is False
        assert result["message"].startswith(f"No single {league.upper()} team is called '{team}'.")
    assert espn == []


def test_a_teams_main_numbers_come_first():
    """A comparison took seven more reads to find six numbers among 288."""
    def stat(name, label, value, rank=None):
        row = {"name": name, "displayName": label, "displayValue": value, "value": 1.0}
        return {**row, "rank": 1, "rankDisplayValue": rank} if rank else row

    raw = {"splits": {"categories": [
        {"displayName": "Passing", "stats": [
            stat("totalPointsPerGame", "Total Points Per Game", "30.5", "1st"), stat("sacks", "Sacks", "21")]},
        {"displayName": "Defense", "stats": [stat("sacks", "Sacks", "35", "7th")]},
        {"displayName": "Miscellaneous", "stats": [stat("turnOverDifferential", "Turnover Ratio", "9", "2nd")]},
    ]}}
    result = _espn_base.normalize_team_stats(raw, "football/nfl")
    assert list(result)[0] == "key_stats"
    assert result["key_stats"] == {
        "Total Points Per Game": "30.5 (1st)", "Defense Sacks": "35 (7th)", "Turnover Ratio": "9 (2nd)",
    }
    assert len(result["categories"]) == 3
    assert "key_stats" not in _espn_base.normalize_team_stats({"splits": {"categories": []}}, "football/nfl")


def _one_stat(name, value, shown, rank):
    row = {"name": name, "displayName": name, "value": value, "displayValue": shown, "rank": 2, "rankDisplayValue": rank}
    return {"splits": {"categories": [{"displayName": "Offense", "stats": [row]}]}}


def test_nba_ranks_are_left_out_because_they_do_not_rank_the_league():
    """Set against all 30 teams' own percentages, ESPN's ranks were up to 24 places off."""
    result = _espn_base.normalize_team_stats(_one_stat("threePointPct", 36.3, "36.3", "2nd"), "basketball/nba")
    assert result["key_stats"] == {"threePointPct": "36.3"}
    assert not {"rank", "rank_display"} & set(result["categories"][0]["stats"][0])
    wnba = _espn_base.normalize_team_stats(_one_stat("threePointPct", 36.3, "36.3", "2nd"), "basketball/wnba")
    assert wnba["key_stats"] == {"threePointPct": "36.3 (2nd)"}


@pytest.mark.parametrize("sport_path, name", [
    ("football/nfl", "totalGiveaways"),  # 1st is the team that lost the ball most
    ("baseball/mlb", "strikeoutsPerNineInnings"),  # ranks past 600 in a league of 30
    ("football/college-football", "rushingYardsPerGame"),  # ranks past the top division's size
])
def test_a_misleading_rank_is_left_off_the_main_numbers(sport_path, name):
    result = _espn_base.normalize_team_stats(_one_stat(name, 12.0, "12", "Tied-29th"), sport_path)
    assert result["key_stats"] == {name: "12"}


def test_a_percentage_espn_does_not_have_is_not_a_zero():
    raw = _one_stat("redzoneTouchdownPct", 0.0, "0.00", "Tied-1st")
    assert "key_stats" not in _espn_base.normalize_team_stats(raw, "football/college-football")
    raw = _one_stat("turnOverDifferential", 0.0, "0", "16th")
    assert _espn_base.normalize_team_stats(raw, "football/nfl")["key_stats"] == {"turnOverDifferential": "0 (16th)"}


@pytest.mark.parametrize("league", ["nfl", "nba", "nhl", "mlb", "wnba"])
def test_standings_say_in_words_who_clinched_what(monkeypatch, league):
    """"z" is a division title in the NFL, and "x" is one in MLB but only a berth in the WNBA."""
    def entry(name, clinch=None):
        stats = [{"name": "wins", "displayValue": "8"}]
        if clinch:
            stats.append({"name": "clincher", "displayValue": clinch[0], "description": clinch[1]})
        return {"team": {"id": "1", "displayName": name}, "stats": stats}

    entries = [
        entry("Carolina", ("z", "Clinched Division")), entry("Tampa Bay"), entry("Dallas", ("e", "Eliminated")),
        entry("Buffalo", ("z", "Clinched Division")),
    ]
    table = {"children": [{"name": "NFC", "standings": {"entries": entries}}]}
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    monkeypatch.setattr(connector, "espn_web_request", lambda *args, **kwargs: table)
    result = connector.get_standings({"params": {"season": 2026}})
    assert list(result)[0] == "playoff_race"
    assert result["playoff_race"] == {"Clinched Division": ["Carolina", "Buffalo"], "Eliminated": ["Dallas"]}
    entries[:] = [entry("Tampa Bay")]
    assert "playoff_race" not in connector.get_standings({"params": {"season": 2026}})


@pytest.mark.parametrize("league", LEAGUES)
@pytest.mark.parametrize("team", ["SF", "49ers", "San Francisco 49ers", "25", 25])
def test_team_news_is_found_by_id_abbreviation_or_name(espn, monkeypatch, league, team):
    """ESPN answers HTTP 400 to ?team=Blues, and an empty list to ?team=STL."""
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    asked = []

    def news(sport_path, resource="scoreboard", params=None, **kwargs):
        if resource == "teams":
            return {"sports": [{"leagues": [{"teams": [{"team": t} for t in TEAMS]}]}]}
        asked.append((resource, params))
        return {"articles": []}

    monkeypatch.setattr(_espn_base, "espn_request", news)
    monkeypatch.setattr(connector, "espn_request", news)
    result = importlib.import_module(f"sports_skills.{league}").get_news(team_id=team)
    assert asked == [("news", {"team": "25"})]
    assert result["data"]["team_id"] == "25"


@pytest.mark.parametrize("league", LEAGUES)
def test_news_for_a_shared_name_says_so(espn, league):
    result = importlib.import_module(f"sports_skills.{league}").get_news(team_id="New York")
    assert result["status"] is False
    assert "No single" in result["message"]
    assert espn == []
