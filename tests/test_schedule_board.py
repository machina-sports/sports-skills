"""The short view of a day's games: one line per game, every league and soccer competition, in one read."""

import pytest

import sports_skills.markets._connector as connector
from sports_skills import football, markets


def _side(home_away, name, code, record, rank=None, score="0"):
    return {
        "home_away": home_away, "score": score, "record": record, "rank": rank,
        "team": {"id": code, "name": name, "abbreviation": code},
    }  # fmt: skip


def _event(event_id, away, home, start, status="not_started", **more):
    return {
        "id": event_id, "name": f"{away[1]} at {home[1]}", "short_name": f"{away[2]} @ {home[2]}", "status": status,
        "status_detail": "3rd 4:10" if status == "live" else "", "start_time": start,
        "competitors": [_side(*home), _side(*away)], "odds": {"provider": "book", "details": "x" * 400}, **more,
    }  # fmt: skip


MAVS = ("away", "Dallas Mavericks", "DAL", "16-11")
DUBS = ("home", "Golden State Warriors", "GS", "15-13")
NIGHT = {
    "nba": [
        _event("1", MAVS, DUBS, "2026-12-23T03:30Z", broadcasts=["NBC", "KFAA-TV", "MavsTV", "One more"]),
        _event("2", ("away", "Utah Jazz", "UTAH", "9-20", None, "88"), ("home", "Miami Heat", "MIA", "14-15", None, "90"),
               "2026-12-22T20:00Z", status="live"),
    ],
    "cfb": [_event("3", ("away", "Arizona State Sun Devils", "ASU", "6-6"),
                   ("home", "Washington Huskies", "WASH", "8-4", 22), "2026-12-23T01:30Z",
                   event_note="Independence Bowl", season_type="postseason")],
    "cbb": [
        _event("4", ("away", "Bryant Bulldogs", "BRY", "4-9"), ("home", "Penn Quakers", "PENN", "7-4"), "2026-12-23T00:00Z"),
        _event("5", ("away", "Temple Owls", "TEM", "8-3"), ("home", "Duke Blue Devils", "DUKE", "11-1", 4), "2026-12-23T01:00Z"),
        _event("6", ("away", "Elon Phoenix", "ELON", "5-6"), ("home", "Troy Trojans", "TROY", "6-6"), "2026-12-22T17:00Z"),
    ],
}  # fmt: skip


@pytest.fixture
def night(monkeypatch):
    monkeypatch.setattr(connector, "_load_sport_module", lambda sport: _Module(NIGHT.get(sport, [])))
    match = {
        "id": "s1", "status": "not_started", "start_time": "2026-12-23T00:30Z",
        "competition": {"id": "serie-a-brazil", "name": "Serie A Brazil"},
        "competitors": [{"qualifier": "home", "team": {"name": "Flamengo"}, "score": 0},
                        {"qualifier": "away", "team": {"name": "Santos"}, "score": 0}],
    }  # fmt: skip
    monkeypatch.setattr(
        football, "get_daily_schedule", lambda date=None: {"status": True, "data": {"date": date, "events": [match]}}
    )


class _Module:
    def __init__(self, events):
        self.events = events

    def get_scoreboard(self, date=None, week=None):
        return {"status": True, "data": {"events": self.events}, "message": ""}


def _board(**kwargs):
    result = markets.get_sport_schedule(view="board", **kwargs)
    assert result["status"], result["message"]
    return result["data"]


def _league(board, name):
    return next(row for row in board["leagues"] if row["league"] == name)


def test_each_game_is_one_short_line(night):
    row = _league(_board(sport="all", date="2026-12-22"), "nba")["listed"][1]
    assert row == {
        "game": "Dallas Mavericks (16-11) at Golden State Warriors (15-13)",
        "starts": "Tue Dec 22, 10:30 PM",
        "tv": ["NBC", "KFAA-TV", "MavsTV"],
    }


def test_a_game_being_played_has_its_score_and_clock(night):
    row = _league(_board(sport="all", date="2026-12-22"), "nba")["listed"][0]
    assert (row["status"], row["score"], row["clock"]) == ("live", "Utah Jazz 88, Miami Heat 90", "3rd 4:10")


def test_ranks_and_bowl_names_are_kept(night):
    row = _league(_board(sport="all", date="2026-12-22"), "cfb")["listed"][0]
    assert row["game"] == "Arizona State Sun Devils (6-6) at No. 22 Washington Huskies (8-4)"
    assert row["event"] == "Independence Bowl"


def _college_night(monkeypatch, *games):
    monkeypatch.setattr(connector, "_load_sport_module", lambda sport: _Module(list(games) if sport == "cbb" else []))
    return _league(_board(sport="all", date="2026-12-22"), "cbb")


def _unranked(count, start="2026-12-23T00:00Z", **more):
    away, home = ("away", "Bryant Bulldogs", "BRY", "4-9"), ("home", "Penn Quakers", "PENN", "7-4")
    return [_event(f"{start}-{n}", away, home, start, **more) for n in range(count)]


def test_a_small_night_lists_every_college_game(night):
    """Three games that were only counted became "three games without listed start times"."""
    college = _league(_board(sport="all", date="2026-12-22"), "cbb")
    assert [row["game"].split(" (")[0] for row in college["listed"]] == ["Elon Phoenix", "Bryant Bulldogs", "Temple Owls"]
    assert (college["games"], college["not_listed"]) == (3, 0)
    assert not {"not_listed_status", "not_listed_are"} & set(college)


def test_on_a_big_night_colleges_list_ranked_teams_and_count_the_rest(monkeypatch, night):
    duke = NIGHT["cbb"][1]
    college = _college_night(monkeypatch, duke, *_unranked(10), *_unranked(1, "2026-12-23T03:30Z"))
    assert [row["game"] for row in college["listed"]] == ["Temple Owls (8-3) at No. 4 Duke Blue Devils (11-1)"]
    assert (college["games"], college["not_listed"]) == (12, 11)
    assert college["not_listed_are"] == (
        "games without a ranked team, starting Tue Dec 22, 7:00 PM to Tue Dec 22, 10:30 PM. "
        'Their names and times: sport="cbb"'
    )
    assert _college_night(monkeypatch, duke, *_unranked(10))["not_listed"] == 0


def test_the_games_it_does_not_list_say_when_the_time_is_not_set(monkeypatch, night):
    college = _college_night(monkeypatch, *_unranked(10), *_unranked(2, ""))
    assert college["not_listed_are"].startswith("games without a ranked team, starting Tue Dec 22, 7:00 PM, 2 at a time not set yet.")
    college = _college_night(monkeypatch, *_unranked(11, ""))
    assert college["not_listed_are"].startswith("games without a ranked team, 11 at a time not set yet.")


def test_the_games_it_does_not_list_are_counted_by_status(monkeypatch, night):
    """Counted without a status, 39 finished games left "every game tonight is over" impossible to say."""
    assert _college_night(monkeypatch, *_unranked(11))["not_listed_status"] == {"not_started": 11}
    over, playing = _unranked(10, "2026-12-22T17:00Z", status="closed"), _unranked(1, status="live")
    college = _college_night(monkeypatch, *over, *playing)
    assert (college["not_listed"], college["not_listed_status"]) == (11, {"closed": 10, "live": 1})


def test_a_league_listed_in_full_has_no_status_count(night):
    board = _board(sport="all", date="2026-12-22")
    assert not {"not_listed_status", "not_listed_are"} & set(_league(board, "nba"))
    assert "not_listed_status" not in _league(_board(sport="cbb", date="2026-12-22"), "cbb")


def test_a_game_without_a_status_is_counted_as_unknown(monkeypatch, night):
    assert _college_night(monkeypatch, *_unranked(11, status=None))["not_listed_status"] == {"unknown": 11}


def test_one_sport_lists_every_game(night):
    college = _league(_board(sport="cbb", date="2026-12-22"), "cbb")
    assert (len(college["listed"]), college["not_listed"]) == (3, 0)


def test_times_are_in_the_time_zone_asked_for(night):
    board = _board(sport="nba", date="2026-12-22", timezone="America/Los_Angeles")
    assert (board["timezone"], board["leagues"][0]["listed"][1]["starts"]) == (
        "America/Los_Angeles",
        "Tue Dec 22, 7:30 PM",
    )


def test_the_board_says_which_day_and_games_its_counts_cover(night):
    board = _board(sport="all", date="2026-12-22")
    assert board["date"] == "2026-12-22"
    assert board["counts_cover"] == (
        "every game on ESPN's schedule for 2026-12-22, which follows the US Eastern date, listed here or not. "
        f"Times in America/New_York. Soccer only from the {connector._soccer_competitions()} competitions this package covers."
    )
    board = _board(sport="all", date="2026-12-22", after="16:00", timezone="America/Los_Angeles")
    assert board["counts_cover"].startswith(
        "every game on ESPN's schedule for 2026-12-22, which follows the US Eastern date, that start at or after "
        "16:00 America/Los_Angeles on 2026-12-22, have no start time yet, or are being played"
    )


def test_after_keeps_later_games_and_the_ones_being_played(night):
    board = _board(sport="all", date="2026-12-22", after="16:00", timezone="America/Los_Angeles")
    assert (_league(board, "nba")["games"], _league(board, "cbb")["games"]) == (2, 2)
    assert board["count"] == 6


def test_soccer_is_on_the_board_by_competition(night):
    board = _board(sport="all", date="2026-12-22")
    assert _league(board, "Serie A Brazil")["listed"] == [
        {"game": "Flamengo vs Santos", "starts": "Tue Dec 22, 7:30 PM"}
    ]
    assert [row["league"] for row in board["leagues"]] == ["nba", "cfb", "Serie A Brazil", "cbb"]


def test_soccer_that_cannot_be_read_is_said(night, monkeypatch):
    monkeypatch.setattr(football, "get_daily_schedule", lambda date=None: {"status": False, "message": "timeout"})
    assert any("soccer" in warning for warning in _board(sport="all", date="2026-12-22")["warnings"])


@pytest.mark.parametrize("wrong", [{"view": "short"}, {"view": "board", "after": "tonight"}, {"view": "board", "timezone": "Pacific"}, {"after": "16:00"}])
def test_an_unknown_view_time_or_zone_is_refused(night, wrong):
    assert markets.get_sport_schedule(sport="nba", date="2026-12-22", **wrong)["status"] is False


def test_the_full_view_is_unchanged(night):
    data = markets.get_sport_schedule(sport="nba", date="2026-12-22")["data"]
    assert data["count"] == 2
    assert data["games"][0]["espn_odds"]["provider"] == "book"
