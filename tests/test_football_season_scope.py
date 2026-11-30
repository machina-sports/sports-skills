"""football: season-scoped commands must not answer with another season's data."""

from sports_skills.football import _connector as fc


def _espn_event(event_id, date, season_year):
    return {
        "id": event_id,
        "date": date,
        "season": {"year": season_year},
        "competitions": [{"competitors": [], "status": {"type": {}}}],
    }


def _fake_schedule(monkeypatch):
    """ESPN eng.1 Arsenal (359) as observed 2026-09: fixture=true ignores `season`."""

    def fake(league_slug, resource="scoreboard", params=None, max_retries=3):
        params = params or {}
        if params.get("fixture") == "true":
            return {
                "requestedSeason": {"year": 2026},
                "events": [_espn_event("f1", "2027-05-30T15:00Z", 2026)],
            }
        year = int(params.get("season", 2026))
        return {
            "requestedSeason": {"year": year},
            "events": [_espn_event(f"r{year}", f"{year}-08-17T15:00Z", year)],
        }

    monkeypatch.setattr(fc, "_espn_request", fake)


def test_past_season_schedule_excludes_current_fixtures(monkeypatch):
    _fake_schedule(monkeypatch)
    result = fc.get_team_schedule(
        {"params": {"team_id": "359", "league_slug": "premier-league", "season_year": 2024}}
    )
    assert [e["id"] for e in result["events"]] == ["r2024"]


def test_current_season_schedule_keeps_fixtures(monkeypatch):
    _fake_schedule(monkeypatch)
    result = fc.get_team_schedule(
        {"params": {"team_id": "359", "league_slug": "premier-league", "season_year": 2026}}
    )
    assert [e["id"] for e in result["events"]] == ["r2026", "f1"]
    # Without season_year, behaviour is unchanged (results + fixtures).
    result = fc.get_team_schedule({"params": {"team_id": "359", "league_slug": "premier-league"}})
    assert [e["id"] for e in result["events"]] == ["r2026", "f1"]


def _bootstrap():
    return {
        "events": [{"deadline_time": "2026-08-21T17:30:00Z"}],
        "teams": [{"id": 1, "code": 3, "name": "Arsenal", "short_name": "ARS"}],
        "elements": [
            {"id": 7, "code": 7, "first_name": "Bukayo", "second_name": "Saka", "team": 1,
             "goals_scored": 4, "assists": 2, "starts": 5, "element_type": 3},
        ],
    }


def _espn_leader(name, team, goals, assists, matches):
    return {
        "value": float(goals),
        "athlete": {
            "id": "1", "displayName": name, "team": {"id": "9", "displayName": team, "abbreviation": team[:3].upper()},
            "statistics": [{"name": "appearances", "value": float(matches)}, {"name": "totalGoals", "value": float(goals)},
                           {"name": "goalAssists", "value": float(assists)}],
        },
    }


ESPN_STATISTICS = {
    "stats": [
        {"name": "goalsLeaders", "leaders": [_espn_leader("Mohamed Salah", "Liverpool", 29, 18, 38)]},
        {"name": "assistsLeaders", "leaders": [_espn_leader("Mohamed Salah", "Liverpool", 29, 18, 38)]},
    ]
}


def _serve_espn(monkeypatch, payload):
    calls = []

    def fake(league_slug, resource="scoreboard", params=None, **kwargs):
        calls.append((league_slug, resource, params))
        return payload

    monkeypatch.setattr(fc, "_espn_request", fake)
    return calls


def test_a_season_fpl_does_not_have_comes_from_espn_not_from_the_current_fpl_season(monkeypatch):
    monkeypatch.setattr(fc, "_get_fpl_bootstrap", _bootstrap)
    calls = _serve_espn(monkeypatch, ESPN_STATISTICS)
    result = fc.get_season_leaders({"params": {"season_id": "premier-league-2024"}})
    assert calls == [("eng.1", "statistics", {"season": "2024"})]
    assert result["source"] == "espn"
    assert result["leaders"][0] == {
        "player": {"id": "1", "name": "Mohamed Salah"},
        "team": {"id": "9", "name": "Liverpool", "abbreviation": "LIV"},
        "goals": 29, "assists": 18, "played_matches": 38,
    }
    assert result["assist_leaders"][0]["assists"] == 18


def test_season_leaders_for_other_leagues_come_from_espn(monkeypatch):
    calls = _serve_espn(monkeypatch, ESPN_STATISTICS)
    result = fc.get_season_leaders({"params": {"season_id": "bundesliga-2025"}})
    assert calls == [("ger.1", "statistics", {"season": "2025"})]
    assert result["leaders"][0]["goals"] == 29


def test_a_season_espn_has_no_leaders_for_says_so(monkeypatch):
    monkeypatch.setattr(fc, "_get_fpl_bootstrap", _bootstrap)
    _serve_espn(monkeypatch, {"stats": []})
    result = fc.get_season_leaders({"params": {"season_id": "premier-league-1995"}})
    assert result == {"leaders": [], "message": "No season leaders available for premier-league-1995"}


def test_season_leaders_for_current_season(monkeypatch):
    monkeypatch.setattr(fc, "_get_fpl_bootstrap", _bootstrap)
    result = fc.get_season_leaders({"params": {"season_id": "premier-league-2026"}})
    assert result["leaders"][0]["goals"] == 4
    assert result["source"] == "fpl"


def test_get_competitions_lists_every_league_without_a_request(monkeypatch):
    def no_request(*args, **kwargs):
        raise AssertionError("get_competitions must not make a request")

    monkeypatch.setattr(fc, "_detect_current_season", no_request)
    monkeypatch.setattr(fc, "_espn_request", no_request)
    competitions = fc.get_competitions({"params": {}})["competitions"]
    assert [c["id"] for c in competitions] == list(fc.LEAGUES)
    assert competitions[0].keys() == {"id", "name", "category", "type"}
