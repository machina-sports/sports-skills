"""football get_player_season_stats: season totals, league totals and labelled recent matches.

Fixtures are ESPN's athlete overview and core statistics for a Corinthians
forward's 2026 season, trimmed to the fields read.
"""

import json
from pathlib import Path

import pytest

from sports_skills import football
from sports_skills.football import _connector

FIXTURES = Path(__file__).parent / "fixtures" / "football_player_season"
OVERVIEW = "https://site.web.api.espn.com/apis/common/v3/sports/soccer/bra.1/athletes/347456/overview"
CORE = "https://sports.core.api.espn.com/v2/sports/soccer/leagues/bra.1/seasons/2026/types/1/athletes/347456/statistics"


@pytest.fixture
def espn(monkeypatch):
    """Serve URL -> fixture name, or URL -> error dict; record the URLs requested."""
    routes = {}
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        route = routes[url]
        if isinstance(route, dict):
            return None, route
        return (FIXTURES / route).read_bytes(), None

    monkeypatch.setattr(_connector, "_http_fetch", fetch)
    monkeypatch.setattr(_connector, "_cache", {})
    return routes, calls


def test_season_totals_per_competition_and_all_competitions(espn):
    routes, _ = espn
    routes[OVERVIEW] = "overview_bra.1_347456.json"
    routes[CORE] = "core_bra.1_2026_347456.json"
    data = football.get_player_season_stats(player_id="347456", league_slug="serie-a-brazil")["data"]

    totals = data["season_totals"]
    league = next(c for c in totals["competitions"] if c["league"] == "bra.1")
    assert league["competition"] == "2026 Futebol Brasileiro"
    assert (league["stats"]["starts"], league["stats"]["totalGoals"], league["stats"]["goalAssists"]) == (17, 9, 3)
    assert len(totals["competitions"]) == 5
    assert (totals["all_competitions"]["totalGoals"], totals["all_competitions"]["goalAssists"]) == (10, 4)


def test_league_totals_from_core_statistics(espn):
    routes, calls = espn
    routes[OVERVIEW] = "overview_bra.1_347456.json"
    routes[CORE] = "core_bra.1_2026_347456.json"
    data = football.get_player_season_stats(player_id="347456", league_slug="bra.1")["data"]

    assert calls == [OVERVIEW, CORE]
    totals = data["league_totals"]
    assert (totals["league"], totals["season"]) == ("bra.1", 2026)
    stats = totals["stats"]
    assert (stats["appearances"], stats["starts"], stats["subIns"], stats["minutes"]) == (25, 17, 8, 1657)
    assert (stats["totalGoals"], stats["goalAssists"], stats["totalShots"]) == (9, 3, 54)
    # Goalkeeping columns are not an outfield player's totals.
    assert "goalsConceded" not in stats
    assert "warnings" not in data


def test_recent_matches_keep_their_fields_and_gain_date_competition_opponent(espn):
    routes, _ = espn
    routes[OVERVIEW] = "overview_bra.1_347456.json"
    routes[CORE] = "core_bra.1_2026_347456.json"
    data = football.get_player_season_stats(player_id="347456", league_slug="bra.1")["data"]

    assert data["count"] == 2 and data["stat_names"][:3] == ["appearances", "totalGoals", "goalAssists"]
    first = data["matches"][0]
    assert first["event_id"] == "401841345" and first["stats"]["totalGoals"] == "1"
    assert first["game_date"].startswith("2026-12-03")
    assert (first["competition"], first["opponent_name"], first["home_away"]) == ("Brazilian Serie A", "Remo", "away")
    assert first["link"].startswith("https://www.espn.com/")


def test_league_totals_failure_does_not_fail_the_call(espn):
    routes, _ = espn
    routes[OVERVIEW] = "overview_bra.1_347456.json"
    routes[CORE] = {"error": True, "message": "HTTP 404", "status_code": 404}
    result = football.get_player_season_stats(player_id="347456", league_slug="bra.1")

    assert result["status"] is True
    data = result["data"]
    assert data["league_totals"] is None
    assert data["season_totals"]["all_competitions"]["totalGoals"] == 10
    assert data["count"] == 2
    assert data["warnings"][0].startswith("league_totals unavailable")


def test_league_the_player_has_no_season_in_warns_without_a_core_request(espn):
    routes, calls = espn
    url = OVERVIEW.replace("bra.1", "eng.1")
    routes[url] = "overview_bra.1_347456.json"
    data = football.get_player_season_stats(player_id="347456", league_slug="eng.1")["data"]

    assert calls == [url]
    assert data["league_totals"] is None
    assert "no eng.1 season" in data["warnings"][0]


def test_invalid_json_overview_is_a_text_error(espn, monkeypatch):
    monkeypatch.setattr(_connector, "_http_fetch", lambda url, **kw: (b"not json", None))
    result = football.get_player_season_stats(player_id="347456", league_slug="bra.1")
    assert result["status"] is False and "invalid JSON" in result["message"]


def test_without_a_league_the_player_s_own_league_is_read(espn):
    """A forward in Brazil has no Premier League season: his own league's totals are the ones asked for."""
    routes, calls = espn
    url = OVERVIEW.replace("bra.1", "eng.1")
    routes[url] = "overview_bra.1_347456.json"
    routes[CORE] = "core_bra.1_2026_347456.json"
    data = football.get_player_season_stats(player_id="347456")["data"]

    assert calls == [url, CORE]
    assert data["league"] == "bra.1" and data["league_totals"]["stats"]["totalGoals"] == 9
    assert "warnings" not in data


def test_the_missing_league_warning_names_the_leagues_the_player_is_in(espn):
    routes, _ = espn
    routes[OVERVIEW.replace("bra.1", "eng.1")] = "overview_bra.1_347456.json"
    data = football.get_player_season_stats(player_id="347456", league_slug="premier-league")["data"]
    assert "2026 Futebol Brasileiro" in data["warnings"][0]


def test_the_profile_s_league_is_the_player_s_not_the_page_s(monkeypatch):
    """ESPN serves any player under any league's address and names the player's own league."""
    page = {
        "athlete": {"id": "173896", "displayName": "Mohamed Salah", "team": {"id": "997", "displayName": "Trabzonspor"}},
        "league": {"slug": "tur.1", "name": "Turkish Super Lig"},
    }
    monkeypatch.setattr(_connector, "_get_fpl_bootstrap", lambda: None)
    monkeypatch.setattr(_connector, "_http_fetch", lambda url, **kwargs: (json.dumps(page).encode(), None))
    player = football.get_player_profile(player_id="173896")["data"]["player"]
    assert (player["team"], player["league"], player["league_name"]) == ("Trabzonspor", "tur.1", "Turkish Super Lig")
