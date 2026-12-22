"""A team's schedule names the days without a game between its last game and its next one.

Boston played on Sunday, December 20, and next on Wednesday, December 23. On Tuesday
morning "Did the Celtics win last night?" was answered "Yes", with Sunday's score.
"""

import pytest

from sports_skills._espn_base import schedule_bookends


def _game(start, status):
    return {"start_time": start, "status": status}


@pytest.mark.parametrize(
    "last, nxt, words",
    [
        (
            "2026-12-21T01:00Z",  # Sunday, 8 PM Eastern
            "2026-12-24T00:30Z",
            "No game on Mon, Dec 21 or Tue, Dec 22. Last game: Sun, Dec 20. Next game: Wed, Dec 23.",
        ),
        ("2026-12-21T01:00Z", "2026-12-23T00:30Z", "No game on Mon, Dec 21. Last game: Sun, Dec 20. Next game: Tue, Dec 22."),
        ("2026-12-21T01:00Z", "2026-12-22T00:30Z", None),
        ("2026-12-21T01:00Z", "2026-12-27T18:00Z", "No game from Mon, Dec 21 to Sat, Dec 26. Last game: Sun, Dec 20. Next game: Sun, Dec 27."),
        (
            "2026-10-04T19:00Z",
            "2027-03-25T19:00Z",
            "No game from Mon, Oct 5, 2026 to Wed, Mar 24, 2027. Last game: Sun, Oct 4, 2026. Next game: Thu, Mar 25, 2027.",
        ),
    ],
)  # fmt: skip
def test_names_the_days_between_two_games(last, nxt, words):
    assert schedule_bookends([_game(last, "closed"), _game(nxt, "not_started")])["days_off"] == words


def test_says_nothing_without_both_games_or_during_one():
    assert schedule_bookends([_game("2026-12-21T01:00Z", "closed")])["days_off"] is None
    assert schedule_bookends([_game("2026-12-24T00:30Z", "not_started")])["days_off"] is None
    assert schedule_bookends([])["days_off"] is None
    assert schedule_bookends([_game("2026-12-21T01:00Z", "a new status")]) == {
        "last_game": None,
        "next_game": None,
        "days_off": None,
    }


@pytest.mark.parametrize("status", ["live", "halftime", "period_break", "1st_half", "2nd_half"])
def test_says_nothing_during_any_in_progress_phase_while_keeping_next_game(status):
    in_progress = _game("2026-12-24T00:30Z", status)
    result = schedule_bookends([_game("2026-12-21T01:00Z", "closed"), in_progress])
    assert result["next_game"] == in_progress
    assert result["days_off"] is None

    scheduled = _game("2026-12-24T00:30Z", "not_started")
    control = schedule_bookends([_game("2026-12-21T01:00Z", "closed"), scheduled])
    assert control["next_game"] == scheduled
    assert control["days_off"] == "No game on Mon, Dec 21 or Tue, Dec 22. Last game: Sun, Dec 20. Next game: Wed, Dec 23."


def test_football_missing_team_schedule_includes_days_off_none(monkeypatch):
    from sports_skills.football import _connector as football

    monkeypatch.setattr(football, "_espn_request", lambda *a, **k: {"events": []})
    result = football.get_team_schedule({"params": {"team_id": "359", "league_slug": "premier-league"}})
    assert result["last_game"] is None
    assert result["next_game"] is None
    assert result["days_off"] is None
