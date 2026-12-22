"""A day's football schedule names the covered competitions that have no match on it.

Without them, a competition missing from the day's matches could not be told from one
that was not read, and a finished season was answered with "could not check".
"""

import pytest

from sports_skills.football import _connector


def _row(league, event="1"):
    return {
        "id": event,
        "uid": f"s:600~l:{_connector.LEAGUES[league]['espn_id']}~e:{event}",
        "date": "2026-12-22T18:45Z",
        "competitions": [{"competitors": []}],
    }


@pytest.fixture(autouse=True)
def no_fallback(monkeypatch):
    monkeypatch.setattr(_connector, "_openfootball_fetch", lambda *a, **k: None)


def read(monkeypatch, everything, per_league=None):
    monkeypatch.setattr(_connector, "_espn_scoreboard_all", lambda *a, **k: everything)
    monkeypatch.setattr(_connector, "_espn_request", per_league or (lambda *a, **k: pytest.fail("one read is enough")))
    return _connector.get_daily_schedule({"params": {"date": "2026-12-22"}})


def test_the_competitions_without_a_match_are_named(monkeypatch):
    result = read(monkeypatch, [_row("primeira-liga")])
    assert "Serie A Brazil" in result["competitions_without_a_match"]
    assert "Primeira Liga" not in result["competitions_without_a_match"]


def test_a_day_without_any_match_names_them_all(monkeypatch):
    result = read(monkeypatch, [])
    covered = [league["name"] for league in _connector.LEAGUES.values() if league.get("espn")]
    assert result["events"] == [] and result["competitions_without_a_match"] == covered


def test_a_competition_that_could_not_be_read_is_not_called_idle(monkeypatch):
    def per_league(slug, *a, **k):
        return {"error": True, "message": "HTTP 503"} if slug == "bra.1" else {"events": []}

    result = read(monkeypatch, None, per_league)
    assert "Serie A Brazil" not in result["competitions_without_a_match"]
    assert "Premier League" in result["competitions_without_a_match"]


def test_a_match_only_the_fallback_has_takes_its_competition_off_the_list(monkeypatch):
    match = {"date": "2026-12-22", "team1": "Arsenal", "team2": "Everton"}
    monkeypatch.setattr(
        _connector, "_openfootball_fetch", lambda slug, year: {"matches": [match]} if slug == "premier-league" else None
    )
    result = read(monkeypatch, [])
    assert len(result["events"]) == 1
    assert "Premier League" not in result["competitions_without_a_match"]
