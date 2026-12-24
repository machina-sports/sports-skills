"""Fields ESPN moved: logos, summary records, scoreboard season, leader rank, rankings envelope (2026-11-16)."""

import pytest

from sports_skills import _espn_base
from sports_skills.cbb import _connector as cbb
from sports_skills.cfb import _connector as cfb
from sports_skills.mlb import _connector as mlb
from sports_skills.nba import _connector as nba
from sports_skills.nfl import _connector as nfl
from sports_skills.nhl import _connector as nhl
from sports_skills.wnba import _connector as wnba

LOGOS = {
    "id": "6",
    "displayName": "Dallas Cowboys",
    "logos": [{"href": "https://a.espncdn.com/i/teamlogos/nfl/500/dal.png"}],
}


def test_team_logo_reads_logo_or_logos():
    assert _espn_base.team_logo({"logo": "https://x/a.png"}) == "https://x/a.png"
    assert _espn_base.team_logo(LOGOS) == "https://a.espncdn.com/i/teamlogos/nfl/500/dal.png"
    assert _espn_base.team_logo({}) == ""


@pytest.mark.parametrize("connector", [nfl, nba, wnba, nhl, mlb, cfb, cbb])
def test_summary_competitor_has_logo_and_record_string(connector):
    """The summary header's team has ``logos`` (no ``logo``) and ``record`` is a list."""
    competitor = {
        "id": "6",
        "homeAway": "home",
        "team": LOGOS,
        "score": "20",
        "record": [{"type": "total", "summary": "11-3"}, {"type": "home", "summary": "6-1"}],
    }
    summary = {"header": {"id": "1", "competitions": [{"competitors": [competitor], "status": {"type": {}}}]}}
    result = connector._normalize_game_summary(summary)
    (row,) = result["competitors"] if "competitors" in result else result["header"]["competitors"]
    assert row["team"]["logo"] == LOGOS["logos"][0]["href"]
    assert row["record"] == "11-3"


@pytest.mark.parametrize("connector", [nfl, nba, wnba, nhl, mlb, cfb, cbb])
def test_schedule_event_competitor_has_logo(connector):
    event = {
        "id": "1",
        "competitions": [{"competitors": [{"id": "6", "homeAway": "home", "team": LOGOS}], "status": {"type": {}}}],
    }
    (row,) = connector._normalize_event(event)["competitors"]
    assert row["team"]["logo"] == LOGOS["logos"][0]["href"]


def test_scoreboard_season_for_an_explicit_date():
    """With ``dates`` ESPN sends no top-level season; it is in leagues[0].season."""
    data = {"leagues": [{"season": {"year": 2026, "type": {"id": "2", "type": 2, "name": "Regular Season"}}}]}
    assert _espn_base.scoreboard_season(data) == {"year": 2026, "type": 2}
    assert _espn_base.scoreboard_season({"season": {"year": 2026, "type": 2}}) == {"year": 2026, "type": 2}
    assert _espn_base.scoreboard_season({}) == {"year": "", "type": ""}


@pytest.mark.parametrize(("connector", "date"), [(cfb, "2026-11-14"), (cbb, "2026-11-14")])
def test_dated_college_scoreboard_reports_its_season(monkeypatch, connector, date):
    data = {"events": [{}], "leagues": [{"season": {"year": 2026, "type": {"type": 2}}}]}
    monkeypatch.setattr(connector, "espn_request", lambda *a, **k: data)
    params = {"date": date} if connector is cbb else {"season": 2026, "week": 12}
    result = (
        connector.get_scoreboard({"params": params}) if connector is cbb else connector.get_schedule({"params": params})
    )
    assert result["season"] == {"year": 2026, "type": 2}


@pytest.mark.parametrize("connector", [nfl, cfb])
def test_a_football_date_counts_over_a_week(monkeypatch, connector):
    """Asked for both, ESPN sends no games on a day that has some, or a whole bowl season for week 1."""
    calls = []
    monkeypatch.setattr(connector, "espn_request", lambda *a, **k: calls.append(a[2]) or {"events": []})
    for week in (1, 15, 20):
        assert connector.get_scoreboard({"params": {"date": "2026-12-21", "week": week}})["day"] == "2026-12-21"
    connector.get_scoreboard({"params": {"week": 15}})
    assert calls == [{"dates": "20261221"}] * 3 + [{"seasontype": 2, "week": 15}]


@pytest.mark.parametrize("connector", [nhl, wnba, nba, mlb])
def test_dated_schedule_reports_its_day(monkeypatch, connector):
    """ESPN leaves out ``day`` for an explicit date."""
    monkeypatch.setattr(connector, "espn_request", lambda *a, **k: {"events": []})
    assert connector.get_schedule({"params": {"date": "2026-11-15"}})["day"] == "2026-11-15"


def test_leader_rank_is_the_list_position():
    """ESPN's core leader entries have no ``rank``; the list is in rank order."""
    categories = [
        {
            "displayName": "Points",
            "leaders": [
                {"athlete": {"id": "1", "displayName": "First"}, "value": 30.0},
                {"athlete": {"id": "2", "displayName": "Second"}, "value": 28.0},
            ],
        }
    ]
    (category,) = _espn_base._resolve_leaders(categories)
    assert [row["rank"] for row in category["leaders"]] == [1, 2]


@pytest.mark.parametrize(
    "name, raw, written",
    [
        ("Points Per Game", 36.39130401611328, "36.4"),
        ("Blocks Per Game", 1.926829218864441, "1.9"),
        ("Field Goal Percentage", 68.48500061035156, "68.5"),
        ("Sacks", 13.5, "13.5"),
        ("Goals", 32.0, "32"),
        ("Batting Average", 0.3156965970993042, "0.316"),
        ("On-Base-Plus-Slugging", 1.033491849899292, "1.033"),
        ("Save Percentage", 0.928, "0.928"),
        ("Earned Run Average", 1.8034000396728516, "1.80"),
        ("Goals Against Average", 2.131, "2.13"),
        ("Walks Plus Hits Per Inning Pitched", 0.8015000224113464, "0.80"),
        ("Earned Run Average", 2.0, "2.00"),
        ("On-Base-Plus-Slugging", 1.0, "1.000"),
        ("Points Per Game", 30.0, "30.0"),
        ("Sacks", 1.5, "1.5"),
    ],
)
def test_leader_values_are_written_the_way_the_sport_writes_them(name, raw, written):
    # ESPN's own text cannot be used: baseball sends a whole stat line, and 13.5 sacks reads "14".
    leader = {"athlete": {"id": "1", "displayName": "First"}, "value": raw, "displayValue": "other"}
    (category,) = _espn_base._resolve_leaders([{"displayName": name, "leaders": [leader]}])
    assert category["leaders"][0]["value"] == written


@pytest.mark.parametrize(
    "name, raw, display, expected",
    [
        ("Earned Run Average", 2.0, "2.00", "2.00"),
        ("On-Base-Plus-Slugging", 1.0, "1.000", "1.000"),
        ("Points Per Game", 30.0, "30.0", "30.0"),
        ("Assist To Turnover Ratio", 3.0, "3.00", "3.00"),
        ("Assist To Turnover Ratio", float("inf"), "INF", "INF"),
        ("Assist To Turnover Ratio", "-Infinity", "-INF", "-INF"),
        ("Assist To Turnover Ratio", float("nan"), "--", "--"),
        ("Sacks", 1.5, "2", "1.5"),
        ("Sacks", 13.5, "14", "13.5"),
        ("Batting Average", 0.316, "179-541, 53 HR", "0.316"),
        ("Points", "unavailable", "--", "--"),
        ("Points", False, "--", "--"),
        ("Points", 10**400, "--", "--"),
        ("Points", float("nan"), "", ""),
        ("Points", float("-inf"), "", ""),
        ("Points", "1e400", "", ""),
        ("Points Per Game", 9.95, "10.0", "10.0"),
        ("Points Per Game", 9.94, "10.0", "9.9"),
        ("Assists Per Game", 9.949999809265137, "10.0", "10.0"),
        ("Assists Per Game", 9.94999, "10.0", "9.9"),
    ],
)
def test_single_leader_stat_keeps_published_precision_without_losing_the_value(name, raw, display, expected):
    leader = {"value": raw, "displayValue": display}
    (category,) = _espn_base._resolve_leaders([{"displayName": name, "leaders": [leader]}])
    assert category["leaders"][0]["value"] == expected


@pytest.mark.parametrize(
    "name, raw, expected",
    [
        ("Plus/Minus", -12.5, "-12.5"),
        ("Plus/Minus", -0.5, "-0.5"),
        ("On-Base Percentage", 1.0, "1.000"),
        ("Slugging Percentage", 1.0, "1.000"),
        ("Passer Rating", 100.0, "100.0"),
        ("Yards Per Attempt", 8.0, "8.0"),
        ("Points", None, ""),
        ("On Base Plus Slugging", 1.0, "1.000"),
        ("Yards Per Pass Attempt", 1.5, "1.5"),
        ("Yards Per Pass Attempt", 8.0, "8.0"),
        ("Blocks", 1.5, "1.5"),
        ("ERA", 2.0, "2.00"),
        ("GAA", 2.0, "2.00"),
        ("WHIP", 1.0, "1.00"),
        ("Field Goal Percentage", 0.456, "0.456"),
        ("Three Point Percentage", 0.412, "0.412"),
        ("Faceoff Win Percentage", 0.553, "0.553"),
        ("Completion Percentage", 0.672, "0.672"),
        ("Save Percentage", 1.0, "1.000"),
        ("Goals Against", 45, "45"),
        ("Earned Runs", 50, "50"),
        ("Field Goal Percentage", 45.6, "45.6"),
        ("Field Goal Percentage", 1, "1"),
        ("Field Goal Percentage", 0, "0"),
        ("Blocks", 0.5, "0.5"),
        ("Sacks", 0.5, "0.5"),
        ("Shooting Percentage", 0.185, "0.185"),
        ("Win Percentage", 0.625, "0.625"),
        ("Win Ratio", 0.625, "0.625"),
        ("Yards Per Rush Attempt", 5.0, "5.0"),
        ("Yards Per Reception", 15.0, "15.0"),
        ("Yards Per Carry", 4.0, "4.0"),
        ("Total QBR", 80.0, "80.0"),
        ("QBR", 80.0, "80.0"),
    ],
)
def test_leader_without_display_text_uses_the_category_precision(name, raw, expected):
    leader = {"value": raw, "displayValue": None}
    (category,) = _espn_base._resolve_leaders([{"displayName": name, "leaders": [leader]}])
    assert category["leaders"][0]["value"] == expected


@pytest.mark.parametrize(
    "name, raw, displays, expected",
    [
        ("Batting Average", [0.3156965970993042, 0.375], [".316", ".375"], ["0.316", "0.375"]),
        ("Save Percentage", [0.9283, 0.915], [".928", ".915"], ["0.928", "0.915"]),
        ("onBasePlusSlugging", [1.0, 0.9], ["1", ".90"], ["1.000", "0.900"]),
    ],
)
def test_leaders_use_one_style_per_category_even_without_display_name(name, raw, displays, expected):
    leaders = [{"value": value, "displayValue": display} for value, display in zip(raw, displays)]
    (category,) = _espn_base._resolve_leaders([{"name": name, "leaders": leaders}])
    assert [row["value"] for row in category["leaders"]] == expected


@pytest.mark.parametrize("connector", [cfb, cbb])
def test_current_rankings_report_season_and_week(monkeypatch, connector):
    """Without arguments ESPN sends latestSeason/latestWeek, not season/week."""
    data = {"rankings": [], "latestSeason": {"year": 2026}, "latestWeek": {"number": 12}}
    monkeypatch.setattr(connector, "espn_request", lambda *a, **k: data)
    result = connector.get_rankings({"params": {}})
    assert (result["season"], result["week"]) == (2026, 12)
