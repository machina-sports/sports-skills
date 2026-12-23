"""Who leads a team over the season, in every league whose ESPN page names each player's own numbers."""

import threading
import time

import pytest

from sports_skills import _espn_base, cbb, cfb, mlb, nba, nfl, nhl, wnba


def _page(year, kind, **groups):
    """ESPN's page: {group: [(player, {stat: value})]}."""
    return {"requestedSeason": {"year": year, "type": kind}, "results": [
        {"name": group, "leaders": [
            {"athlete": {"displayName": player}, "statistics": [{"name": "all", "stats": [
                {"name": stat, "value": float(value), "displayValue": f"{value:.1f}"} for stat, value in stats.items()]}]}
            for player, stats in rows]}
        for group, rows in groups.items()]}


def _hoops(games, points, rebounds, assists):
    stats = {"gamesPlayed": games}
    for stat, total in (("Points", points), ("Rebounds", rebounds), ("Assists", assists)):
        stats |= {stat.lower(): total, f"avg{stat}": total / games}
    return stats


HOOPS = [("Wilson", _hoops(41, 1073, 385, 131)), ("Young", _hoops(43, 814, 189, 292))]
OILERS = [("McDavid", {"games": 39, "points": 82, "goals": 26, "assists": 56}),
          ("Draisaitl", {"games": 39, "points": 68, "goals": 32, "assists": 36}),
          ("Podkolzin", {"games": 39, "points": 29, "goals": 17, "assists": 12}),
          ("Hyman", {"games": 30, "points": 29, "goals": 15, "assists": 14}),
          ("Emberson", {"games": 31, "points": 5, "goals": 0, "assists": 5})]
HUSKIES = {
    "scoring": [("Robles", {"gamesPlayed": 13, "totalPoints": 95}), ("Lawson", {"gamesPlayed": 13, "totalPoints": 36})],
    "passing": [("Williams", {"gamesPlayed": 12, "passingYards": 2727})],
    "rushing": [("Williams", {"gamesPlayed": 12, "rushingYards": 420}), ("Bonner", {"gamesPlayed": 12, "rushingYards": 389})],
    "receiving": [("Lawson", {"gamesPlayed": 13, "receivingYards": 700})],
}
BREWERS = {
    "batting": [("Turang", {"gamesPlayed": 151, "homeRuns": 21, "RBIs": 100, "hits": 160}),
                ("Contreras", {"gamesPlayed": 147, "homeRuns": 18, "RBIs": 94, "hits": 163})],
    "pitching": [("Misiorowski", {"gamesPlayed": 30, "wins": 16, "strikeouts": 252, "saves": 0}),
                 ("Uribe", {"gamesPlayed": 60, "wins": 3, "strikeouts": 80, "saves": 30})],
}


@pytest.fixture
def leaders(monkeypatch):
    """What a league's get_team_stats says about the leaders when ESPN's page is this one."""
    def read(module, page, year, **params):
        connector = __import__(f"sports_skills.{module.__name__.split('.')[-1]}._connector", fromlist=["x"])
        monkeypatch.setattr(connector, "espn_team_id", lambda path, team: (str(team), None))
        monkeypatch.setattr(connector, "espn_core_request", lambda *a, **k: {"splits": {"categories": []}})
        monkeypatch.setattr(connector, "name_subject", lambda result, *a: result)
        monkeypatch.setattr(_espn_base, "espn_request", lambda path, resource, *a, **k: page)
        if module is nfl:
            monkeypatch.setattr(connector, "_team_list", lambda page: [])
            monkeypatch.setattr(connector, "espn_request", lambda *a, **k: {})
        return module.get_team_stats(team_id="6", season_year=year, **params)["data"].get("season_leaders")

    return read


def test_wnba_and_college_basketball_go_by_the_average(leaders):
    got = leaders(wnba, _page(2026, 2, game=HOOPS), 2026)
    assert got["season"] == "2026 regular season"
    assert got["points"][0] == {"player": "Wilson", "per_game": 26.2, "total": 1073, "games": 41}
    assert got["assists"][0]["player"] == "Young"
    assert leaders(cbb, _page(2027, 2, game=HOOPS), 2027)["season"] == "2026-27 season, tournaments included"


def test_hockey_goes_by_totals_and_names_everyone_level(leaders):
    got = leaders(nhl, _page(2027, 2, team=OILERS, goalkeeping=[("Levi", {"games": 23, "points": 1})]), 2027)
    assert got["season"] == "2026-27 regular season"
    assert got["goals"][0] == {"player": "Draisaitl", "total": 32, "games": 39}
    assert [row["player"] for row in got["points"]] == ["McDavid", "Draisaitl", "Podkolzin", "Hyman"], "two are level on 29"
    assert got["note"] == "Season totals. Only games for this team count, and a player may have left it since."


def test_college_football_has_the_points_each_player_scored(leaders):
    """ESPN's page of a college team is its whole season, bowl included, whichever part is asked for."""
    for kind, season_type in ((2, 2), (3, 2), (3, 3)):
        got = leaders(cfb, _page(2026, kind, **HUSKIES), 2026, season_type=season_type)
        assert got["season"] == "2026 season, bowls included"
        assert got["points"][0] == {"player": "Robles", "total": 95, "games": 13}
        assert got["passing_yards"] == [{"player": "Williams", "total": 2727, "games": 12}]


def test_nfl_leaves_the_points_to_top_scorers(leaders):
    got = leaders(nfl, _page(2026, 2, **HUSKIES), 2026)
    assert "points" not in got and got["rushing_yards"][0]["player"] == "Williams"


def test_mlb_has_batters_and_pitchers(leaders):
    got = leaders(mlb, _page(2026, 3, **BREWERS), 2026, season_type=3)
    assert got["season"] == "2026 postseason"
    assert [got[name][0]["player"] for name in ("home_runs", "runs_batted_in", "hits", "pitching_wins", "pitching_strikeouts")] == [
        "Turang", "Turang", "Contreras", "Misiorowski", "Misiorowski"]
    assert got["saves"] == [{"player": "Uribe", "total": 30, "games": 60}], "nobody leads with none"


@pytest.mark.parametrize("module, page, year", [
    (nhl, _page(2027, 2, team=OILERS), 2026),  # another season
    (cfb, _page(2026, 2, **HUSKIES), 2025),
    (wnba, _page(2026, 2, game=[]), 2026),
    (nba, _page(2027, 2, game=[("Doncic", {"gamesPlayed": 24})]), 2027),
    (mlb, {"error": True}, 2026),
])
def test_a_page_that_does_not_fit_names_nobody(leaders, module, page, year):
    assert leaders(module, page, year) is None


def test_a_postseason_that_has_not_begun_is_not_the_regular_season(leaders):
    assert leaders(nhl, _page(2027, 2, team=OILERS), 2027, season_type=3) is None


def test_a_page_that_trickles_in_does_not_hold_the_answer(monkeypatch):
    """No read of a page that keeps sending a little ever times out: one held an answer for 41 seconds."""
    release = threading.Event()
    monkeypatch.setattr(_espn_base, "espn_request", lambda *a, **k: release.wait(5))
    started = time.monotonic()
    try:
        assert _espn_base.season_leaders("hockey/nhl", "6", 2027, seconds=0.2) is None
    finally:
        release.set()
    assert time.monotonic() - started < 2


def test_the_preseason_asks_nothing(leaders, monkeypatch):
    assert leaders(nba, _page(2027, 1, game=HOOPS), 2027, season_type=1) is None
