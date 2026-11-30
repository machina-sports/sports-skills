"""An Understat outage is reported as an outage, not as a match without xG."""

from sports_skills.football import _connector

MATCH = {"understat_league": "EPL", "date": "2025-08-15", "home_team": "Liverpool", "season_year": "2025", "slug": "premier-league"}


def _event_xg(monkeypatch, league_data):
    _connector._cache.clear()
    monkeypatch.setattr(_connector, "_resolve_espn_event", lambda eid, params: ("eng.1", eid))
    monkeypatch.setattr(_connector, "_espn_summary", lambda league, eid: {"header": {}})
    monkeypatch.setattr(_connector, "_get_match_context", lambda league, eid, summary: dict(MATCH))
    monkeypatch.setattr(_connector, "_understat_api", lambda path, ttl=300: league_data)
    return _connector.get_event_xg({"params": {"event_id": "740596"}})


def test_no_answer_from_understat_is_not_a_missing_match(monkeypatch):
    result = _event_xg(monkeypatch, None)
    assert "not answering right now" in result["message"]
    assert "says nothing about whether the match has xG" in result["message"]
    # Nothing is cached as "not found": the next call asks Understat again.
    assert not [k for k in _connector._cache if k.startswith(("ustat_mid:", "ustat_dates:"))]


def test_a_season_without_the_match_still_says_not_found(monkeypatch):
    other = {"dates": [{"id": "1", "datetime": "2025-08-16 15:00:00", "h": {"title": "Everton"}, "a": {"title": "Fulham"}}]}
    assert _event_xg(monkeypatch, other)["message"] == "Match not found on Understat"
