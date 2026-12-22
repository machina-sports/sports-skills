"""Season and daily schedules must not spend one ESPN request per team or league.

ESPN allows two requests a second here, so 40 requests take 20 s or more. All
ESPN calls are faked (offline).
"""

import pytest

from sports_skills.football import _connector as fc

DOWN = {"error": True, "message": "HTTP 503"}


@pytest.fixture(autouse=True)
def _isolated_cache(monkeypatch):
    monkeypatch.setattr(fc, "_cache", {})


def _event(eid, date, season=2026, league="700"):
    sides = [
        {"id": tid, "homeAway": side, "team": {"id": tid, "displayName": name}}
        for side, tid, name in (("home", "359", "Arsenal"), ("away", "357", "Leeds United"))
    ]
    comp = {"id": eid, "date": date, "competitors": sides}
    return {
        "id": eid,
        "uid": f"s:600~l:{league}~e:{eid}",
        "date": date,
        "season": {"year": season},
        "competitions": [comp],
    }


def _install(monkeypatch, answer):
    """Fake ESPN. ``answer(league, resource, params)`` returns a payload; calls are recorded."""
    calls = []

    def site(league_slug, resource="scoreboard", params=None, max_retries=None):
        calls.append((league_slug, resource, dict(params or {})))
        return answer(league_slug, resource, params or {})

    entries = [{"team": {"id": "359"}}, {"team": {"id": "357"}}]
    monkeypatch.setattr(
        fc,
        "_espn_web_request",
        lambda *a, **k: {"children": [{"standings": {"entries": entries}}]},
    )
    monkeypatch.setattr(fc, "_espn_request", site)
    monkeypatch.setattr(fc, "_openfootball_fetch", lambda slug, year: None)
    return calls


def _season(season_id="premier-league-2026"):
    result = fc.get_season_schedule({"params": {"season_id": season_id}})
    return [e["id"] for e in result["schedules"]]


def _daily():
    return fc.get_daily_schedule({"params": {"date": "2026-12-20"}})


def test_season_is_read_by_calendar_year_not_by_team(monkeypatch):
    years = {
        "2026": [_event("old", "2026-02-01T15:00Z", season=2025), _event("a", "2026-09-01T15:00Z")],
        "2027": [_event("b", "2027-03-01T15:00Z"), _event("next", "2027-09-01T15:00Z", season=2027)],
    }
    calls = _install(monkeypatch, lambda lg, res, p: {"events": years.get(p.get("dates"), [])})

    assert _season() == ["a", "b"]
    assert [res for _, res, _ in calls] == ["scoreboard", "scoreboard"]


@pytest.mark.parametrize(
    "second_year",
    [
        DOWN,
        {"events": [_event("x", "2027-01-01T15:00Z")] * 1000},
        # An empty second year would silently drop half the season.
        {"events": []},
        # A page that says more rows exist is cut off, whatever its length.
        {"events": [_event("b", "2027-03-01T15:00Z")], "hasMore": True},
    ],
)
def test_season_falls_back_to_teams_when_a_year_is_missing_or_cut_off(monkeypatch, second_year):
    def answer(league, resource, params):
        if resource.startswith("teams/"):
            return {"events": [_event("team-feed", "2026-09-01T15:00Z")], "requestedSeason": {"year": 2026}}
        if params["dates"] == "2027":
            return second_year
        return {"events": [_event("half", "2026-09-02T15:00Z")]}

    _install(monkeypatch, answer)

    assert _season() == ["team-feed"]


def test_day_is_read_in_one_request_and_keeps_only_covered_leagues(monkeypatch):
    events = [
        _event("spain", "2026-12-20T20:00Z", league="740"),
        _event("uncovered", "2026-12-20T18:00Z", league="3952"),
        _event("england", "2026-12-20T14:00Z", league="700"),
    ]
    calls = _install(monkeypatch, lambda lg, res, p: {"events": events})

    result = _daily()

    assert [(e["id"], e["competition"]["id"]) for e in result["events"]] == [
        ("england", "premier-league"),
        ("spain", "la-liga"),
    ]
    assert "partial" not in result
    assert len(calls) == 1


def test_a_day_with_no_matches_anywhere_is_read_in_one_request(monkeypatch):
    # ESPN's page for an empty day (Christmas) still names its league; asking all 33 again took 16 seconds.
    calls = _install(monkeypatch, lambda lg, res, p: {"leagues": [{"id": "600"}], "events": []})

    result = _daily()
    assert (result["date"], result["events"]) == ("2026-12-20", [])
    assert len(calls) == 1


@pytest.mark.parametrize(
    "combined", [DOWN, {"events": []}, {"events": [_event("x", "2026-12-20T14:00Z")] * 1000}]
)
def test_day_falls_back_to_each_league_when_the_combined_read_is_unusable(monkeypatch, combined):
    def answer(league, resource, params):
        if league == "all":
            return combined
        return {"events": [_event("one", "2026-12-20T14:00Z")] if league == "eng.1" else []}

    _install(monkeypatch, answer)

    assert [e["id"] for e in _daily()["events"]] == ["one"]


@pytest.mark.parametrize("uid", [None, "", "s:600~e:lost"])
def test_day_falls_back_to_each_league_when_a_combined_row_has_no_league(monkeypatch, uid):
    """A row that cannot be filed under a league would be dropped without a trace."""
    lost = _event("lost", "2026-12-20T16:00Z")
    if uid is None:
        del lost["uid"]
    else:
        lost["uid"] = uid

    def answer(league, resource, params):
        if league == "all":
            return {"events": [_event("england", "2026-12-20T14:00Z"), lost]}
        return {"events": [_event("england", "2026-12-20T14:00Z"), lost] if league == "eng.1" else []}

    calls = _install(monkeypatch, answer)

    assert sorted(e["id"] for e in _daily()["events"]) == ["england", "lost"]
    assert len(calls) > 1


def test_every_espn_league_has_its_numeric_id():
    ids = [lg["espn_id"] for lg in fc.LEAGUES.values() if lg.get("espn")]
    assert all(ids)
    assert len(ids) == len(set(ids))
