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
PROFILE = "https://site.api.espn.com/apis/common/v3/sports/soccer/eng.1/athletes/347456"


@pytest.fixture
def espn(monkeypatch):
    """Serve URL -> fixture name, or URL -> error dict; record the URLs requested."""
    routes = {}
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        route = routes[url]
        if isinstance(route, bytes):
            return route, None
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
    routes[PROFILE] = b'{"league":{"slug":"bra.1"},"athlete":{"id":"347456","team":{"id":"874"}}}'
    routes[CORE] = "core_bra.1_2026_347456.json"
    data = football.get_player_season_stats(player_id="347456")["data"]

    assert calls == [url, PROFILE, CORE]
    assert data["league"] == "bra.1" and data["league_totals"]["stats"]["totalGoals"] == 9
    assert "warnings" not in data


def test_the_missing_league_warning_names_the_leagues_the_player_is_in(espn):
    routes, _ = espn
    routes[OVERVIEW.replace("bra.1", "eng.1")] = "overview_bra.1_347456.json"
    data = football.get_player_season_stats(player_id="347456", league_slug="premier-league")["data"]
    assert "2026 Futebol Brasileiro" in data["warnings"][0]


def test_own_league_does_not_fill_an_explicit_premier_league_request(espn):
    routes, calls = espn
    url = OVERVIEW.replace("bra.1", "eng.1")
    routes[url] = "overview_bra.1_347456.json"
    routes[PROFILE] = b'{"league":{"slug":"bra.1"}}'
    routes[CORE] = "core_bra.1_2026_347456.json"
    own = football.get_player_season_stats(player_id="347456")["data"]
    explicit = football.get_player_season_stats(player_id="347456", league_slug="eng.1")["data"]
    assert calls == [url, PROFILE, CORE, url]
    assert own["league"] == "bra.1" and own["league_totals"]["stats"]["totalGoals"] == 9
    assert explicit["league"] == "eng.1" and explicit["league_totals"] is None


def _season(monkeypatch, leagues, *, current=None, team=None):
    splits = [
        {"displayName": f"2025-26 {league}", "teamId": str(i), "leagueSlug": league, "stats": ["11"]}
        for i, league in enumerate(leagues, 1)
    ]
    overview = {"statistics": {"names": ["totalGoals"], "splits": splits}}
    profile = {"athlete": {"id": "123", "team": {"id": team}}, "league": {"slug": current}}
    calls = []

    def fetch(url, **kwargs):
        if url.endswith("/overview"):
            return json.dumps(overview).encode(), None
        if url == PROFILE.replace("347456", "123"):
            return json.dumps(profile).encode(), None
        calls.append(url)
        return b'{"splits":{"categories":[{"stats":[{"name":"totalGoals","value":11}]}]}}', None

    monkeypatch.setattr(_connector, "_http_fetch", fetch)
    monkeypatch.setattr(_connector, "_cache", {})
    return football.get_player_season_stats(player_id="123")["data"], calls


@pytest.mark.parametrize(
    "code",
    [
        "eng.2", "ita.2", "usa.nwsl", "eng.w.1", "esp.w.1", "fra.w.1", "aus.w.1",
        "ksa.1", "chn.1", "den.w.2", "sui.1", "aut.1", "gre.1", "col.1",
    ],
)
def test_domestic_league_includes_second_divisions_and_womens_leagues(monkeypatch, code):
    data, calls = _season(monkeypatch, ["uefa.champions", code])
    assert data["league"] == code
    assert data["league_totals"] == {"league": code, "season": 2025, "stats": {"totalGoals": 11}}
    assert len(calls) == 1 and f"/leagues/{code}/seasons/2025/" in calls[0]
    assert "warnings" not in data


@pytest.mark.parametrize("metadata", [{"current": "ita.1", "team": 1}, {"team": 2}, {"current": "uefa.champions", "team": 2}])
def test_transfer_uses_current_league_or_team_not_first_split(monkeypatch, metadata):
    data, calls = _season(monkeypatch, ["esp.1", "ita.1"], **metadata)
    assert data["league"] == data["league_totals"]["league"] == "ita.1"
    assert len(calls) == 1 and "/leagues/ita.1/" in calls[0]
    assert "warnings" not in data


def test_unknown_current_club_names_both_leagues_without_guessing(monkeypatch):
    data, calls = _season(monkeypatch, ["esp.1", "ita.1"])
    assert data["league"] is None and data["league_totals"] is None and not calls
    assert "esp.1" in data["warnings"][0] and "ita.1" in data["warnings"][0]


def test_profile_can_identify_a_domestic_league_outside_the_directory(monkeypatch):
    data, _ = _season(monkeypatch, ["eng.1", "ksa.1"], current="ksa.1")
    assert data["league"] == data["league_totals"]["league"] == "ksa.1"


def test_cups_and_confederations_are_not_domestic_divisions(monkeypatch):
    codes = [
        "afc.1", "caf.1", "ofc.1", "fifa.1", "uefa.1", "concacaf.1", "conmebol.1",
        "bra.copa_do_brazil", "eng.fa", "eng.league_cup", "bra.camp.paulista", "bra.supercopa_do_brazil",
    ]
    data, calls = _season(monkeypatch, codes, current="afc.1")
    assert data["league"] is None and data["league_totals"] is None and not calls


@pytest.mark.parametrize("payload", [b"bad JSON", b"null", b"[]"])
def test_unusable_profile_still_allows_the_domestic_split(espn, payload):
    routes, calls = espn
    url = OVERVIEW.replace("bra.1", "eng.1")
    routes[url] = "overview_bra.1_347456.json"
    routes[PROFILE] = payload
    routes[CORE] = "core_bra.1_2026_347456.json"
    data = football.get_player_season_stats(player_id="347456")["data"]
    assert calls == [url, PROFILE, CORE]
    assert data["league_totals"]["stats"]["totalGoals"] == 9


def test_no_domestic_split_does_not_turn_the_overview_address_into_a_league(monkeypatch):
    data, calls = _season(monkeypatch, ["fifa.world", "uefa.champions", "conmebol.libertadores"])
    assert data["league"] is None and data["league_totals"] is None
    assert not calls and "domestic league" in data["warnings"][0]


def test_no_split_yet_for_current_league_does_not_substitute_previous_one(monkeypatch):
    data, calls = _season(monkeypatch, ["esp.1"], current="ita.1")
    assert data["league"] == "ita.1" and data["league_totals"] is None
    assert not calls and "no ita.1 season" in data["warnings"][0]


def test_only_previous_club_has_a_split(monkeypatch):
    data, calls = _season(monkeypatch, ["esp.1"], team=2)
    assert data["league"] is None and data["league_totals"] is None and not calls
    assert "esp.1" in data["warnings"][0] and "current team" in data["warnings"][0]


def test_a_profile_without_a_league_does_not_inherit_the_url(monkeypatch):
    monkeypatch.setattr(_connector, "_get_fpl_bootstrap", lambda: None)
    monkeypatch.setattr(_connector, "_http_fetch", lambda *a, **kw: (b'{"athlete":{"id":"888"}}', None))
    assert football.get_player_profile(player_id="888")["data"]["player"]["league"] is None


@pytest.mark.parametrize("slug", ["  ", " serie-a-brazil ", " bra.1 "])
def test_whitespace_does_not_change_the_league(espn, slug):
    routes, calls = espn
    url = OVERVIEW if slug.strip() else OVERVIEW.replace("bra.1", "eng.1")
    routes[url] = "overview_bra.1_347456.json"
    routes[PROFILE] = b'{"league":{"slug":"bra.1"}}'
    routes[CORE] = "core_bra.1_2026_347456.json"
    data = football.get_player_season_stats(player_id="347456", league_slug=slug)["data"]
    assert data["league"] == "bra.1"
    assert calls == ([url, CORE] if slug.strip() else [url, PROFILE, CORE])


def _transfer(routes, player_id):
    profile = PROFILE.replace("347456", player_id)
    own = profile.replace("site.api", "site.web.api") + "/overview"
    explicit = own.replace("eng.1", "ksa.1")
    core = CORE.replace("bra.1", "ksa.1").replace("347456", player_id)
    overview = {
        "statistics": {"names": ["totalGoals"], "splits": [
            {"displayName": "2026 Spain", "leagueSlug": "esp.1", "teamId": "86", "stats": ["2"]},
            {"displayName": "2026 Saudi Arabia", "leagueSlug": "ksa.1", "teamId": "9999", "stats": ["15"]},
        ]},
        "gameLog": {"statistics": [{"events": []}]},
    }
    routes[own] = routes[explicit] = json.dumps(overview).encode()
    routes[profile] = b'{"league":{"slug":"ksa.1"},"athlete":{"team":{"id":"9999"}}}'
    routes[core] = b'{"splits":{"categories":[{"stats":[{"name":"totalGoals","value":15}]}]}}'
    return own, profile, explicit, core


@pytest.mark.parametrize("explicit_first", [False, True])
def test_transfer_cache_separates_own_and_current_explicit_league(espn, explicit_first):
    routes, calls = espn
    own, profile, explicit, core = _transfer(routes, "500")
    slugs = ["ksa.1", None] if explicit_first else [None, "ksa.1"]
    for slug in slugs * 2:
        data = football.get_player_season_stats(player_id="500", league_slug=slug)["data"]
        assert data["league"] == "ksa.1" and data["league_totals"]["stats"]["totalGoals"] == 15
    assert calls == ([explicit, core, own, profile, core] if explicit_first else [own, profile, core, explicit, core])


def test_transfer_cache_separates_players(espn):
    routes, calls = espn
    for player_id in ["500", "501"]:
        _transfer(routes, player_id)
        assert football.get_player_season_stats(player_id=player_id)["data"]["player_id"] == player_id
    assert len(calls) == 6


def test_a_failed_league_read_is_retried_not_replaced_by_a_previous_club(espn):
    routes, calls = espn
    own, profile, _, core = _transfer(routes, "500")
    good = routes[core]
    routes[core] = {"error": True, "message": "HTTP 404"}
    data = football.get_player_season_stats(player_id="500")["data"]
    assert data["league"] == "ksa.1" and data["league_totals"] is None and "ksa.1" in data["warnings"][0]
    routes[core] = good
    assert football.get_player_season_stats(player_id="500")["data"]["league_totals"]["stats"]["totalGoals"] == 15
    assert calls == [own, profile, core] * 2


def test_overview_league_is_a_fallback_when_the_profile_is_unavailable(espn):
    routes, _ = espn
    own, profile, _, _ = _transfer(routes, "500")
    routes[profile] = {"error": True, "message": "HTTP 404"}
    routes[own] = json.dumps({**json.loads(routes[own]), "league": {"slug": "ksa.1"}}).encode()
    data = football.get_player_season_stats(player_id="500")["data"]
    assert data["league"] == "ksa.1" and data["league_totals"]["stats"]["totalGoals"] == 15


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
