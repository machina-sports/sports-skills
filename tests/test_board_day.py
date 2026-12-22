"""Which games a price board without a date is about, once the last ones are over."""

import datetime
from zoneinfo import ZoneInfo

import pytest

from sports_skills.markets import _connector as markets

ET = ZoneInfo("America/New_York")


def _page(*statuses, week=None, season_type=None):
    sides = [{"team": {"id": str(n), "name": f"Team {n}"}, "home_away": side} for n, side in enumerate(("home", "away"))]
    events = [{"id": f"{week}{i}", "status": status, "competitors": sides} for i, status in enumerate(statuses)]
    data = {"events": events, "week": {"number": week} if week else {}}
    if season_type:
        data["season"] = {"year": 2026, "type": season_type}
    return {"status": True, "data": data}


@pytest.fixture
def read(monkeypatch):
    """``read(sport, clock, pages)``: the statuses shown, and the reads made. ``pages`` is keyed by (date, week)."""

    def run(sport, clock, pages, date=None):
        asked = []

        class League:
            @staticmethod
            def get_scoreboard(date=None, week=None):
                asked.append((date, week))
                return pages.get((date, week), _page())

        class Clock(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.fromisoformat(clock).replace(tzinfo=ET).astimezone(tz)

        monkeypatch.setattr(markets, "_load_sport_module", lambda name: League)
        monkeypatch.setattr(markets, "datetime", Clock)
        warnings = []
        games = markets._fetch_schedule(sport, date, warnings)
        assert warnings == []
        return [game["status"] for game in games], asked

    return run


def test_after_midnight_a_finished_night_gives_way_to_todays_games(read):
    # ESPN's own page keeps yesterday's games until the US morning: the board was empty from 1 to 7 AM Eastern.
    pages = {(None, None): _page("closed", "cancelled"), ("2026-12-22", None): _page("not_started")}
    assert read("nhl", "2026-12-22T05:55", pages) == (["not_started"], [(None, None), ("2026-12-22", None)])


def test_a_late_game_still_on_keeps_its_night(read):
    pages = {(None, None): _page("closed", "live"), ("2026-12-22", None): _page("not_started")}
    assert read("cbb", "2026-12-22T00:40", pages) == (["closed", "live"], [(None, None)])
    nba = {("2026-12-21", None): _page("closed", "live"), ("2026-12-22", None): _page("not_started")}
    assert read("nba", "2026-12-22T00:40", nba)[0] == ["closed", "live"]
    assert read("nba", "2026-12-22T09:00", nba)[0] == ["not_started"]


def test_the_nfl_moves_on_to_next_week_after_monday_night(read):
    pages = {(None, None): _page("closed", week=15, season_type=2), (None, 16): _page("not_started", week=16, season_type=2)}
    assert read("nfl", "2026-12-22T05:55", pages)[0] == ["not_started"]


def test_after_the_wild_card_round_the_nfl_moves_on_to_the_next_postseason_round(read):
    # The scoreboard numbers postseason weeks from 1: wild card week 1 is unified week 19, so next is 20.
    pages = {(None, None): _page("closed", week=1, season_type=3), (None, 20): _page("not_started", week=2, season_type=3)}
    assert read("nfl", "2027-01-12T05:55", pages) == (["not_started"], [(None, None), (None, 20)])


def test_an_nfl_week_whose_successor_is_unknown_is_flagged_not_guessed(monkeypatch):
    asked = []

    class League:
        @staticmethod
        def get_scoreboard(date=None, week=None):
            asked.append((date, week))
            return _page("closed", week=3, season_type=1)  # preseason: no unified week follows it here

    monkeypatch.setattr(markets, "_load_sport_module", lambda name: League)
    incomplete = set()
    games, warnings = markets._fetch_all_schedules(["nfl"], None, incomplete)
    assert [game["status"] for game in games] == ["closed"]
    assert asked == [(None, None)]
    assert warnings == ["Could not tell which nfl week follows week 3 of season type 1"]
    assert incomplete == {"nfl"}


def test_a_day_off_keeps_the_last_games_and_a_named_date_is_kept(read):
    pages = {(None, None): _page("closed"), ("2026-12-21", None): _page("closed")}
    assert read("nhl", "2026-12-24T12:00", pages)[0] == ["closed"]
    assert read("nhl", "2026-12-22T05:55", pages, date="2026-12-21") == (["closed"], [("2026-12-21", None)])


@pytest.mark.parametrize(
    "sport, first, later, label",
    [("nfl", _page("closed", week=15, season_type=2), (None, 16), "week 16"), ("nhl", _page("closed"), ("2026-12-22", None), "2026-12-22")],
)
def test_a_failed_read_of_the_next_slate_is_reported_not_taken_as_empty(monkeypatch, sport, first, later, label):
    # Week 15 is over and week 16 fails: the finished games stay, but the board must not read as complete.
    outage = {"status": False, "message": "HTTP 503"}

    class League:
        @staticmethod
        def get_scoreboard(date=None, week=None):
            return outage if (date, week) == later else first

    class Clock(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat("2026-12-22T05:55").replace(tzinfo=ET).astimezone(tz)

    monkeypatch.setattr(markets, "_load_sport_module", lambda name: League)
    monkeypatch.setattr(markets, "datetime", Clock)
    incomplete = set()
    games, warnings = markets._fetch_all_schedules([sport], None, incomplete)
    assert [game["status"] for game in games] == ["closed"]
    assert warnings == [f"Failed to fetch {sport} {label}: HTTP 503"]
    assert incomplete == {sport}


def test_nothing_follows_the_super_bowl(read):
    # Postseason week 5 is the Super Bowl: there is no week 24 to read, and its result is not a coming game.
    pages = {(None, None): _page("closed", week=5, season_type=3), (None, 24): _page("not_started", week=6, season_type=3)}
    assert read("nfl", "2027-02-09T05:55", pages) == (["closed"], [(None, None)])


def test_the_empty_pro_bowl_week_is_skipped_for_the_super_bowl(read):
    # After the conference games, postseason week 4 (the Pro Bowl) lists nothing; week 5 has the Super Bowl.
    pages = {
        (None, None): _page("closed", week=3, season_type=3),
        (None, 22): _page(),
        (None, 23): _page("not_started", week=5, season_type=3),
    }
    assert read("nfl", "2027-01-27T05:55", pages) == (["not_started"], [(None, None), (None, 22), (None, 23)])


def test_an_nfl_week_without_a_season_type_is_flagged_not_guessed(monkeypatch):
    asked = []

    class League:
        @staticmethod
        def get_scoreboard(date=None, week=None):
            asked.append((date, week))
            return _page("closed", week=1) if week is None else _page("not_started", week=2)

    monkeypatch.setattr(markets, "_load_sport_module", lambda name: League)
    incomplete = set()
    games, warnings = markets._fetch_all_schedules(["nfl"], None, incomplete)
    assert [game["status"] for game in games] == ["closed"]
    assert asked == [(None, None)]
    assert warnings == ["Could not tell which nfl week follows week 1 of season type unknown"]
    assert incomplete == {"nfl"}


def test_a_next_slate_read_that_raises_keeps_the_finished_games(monkeypatch):
    class League:
        @staticmethod
        def get_scoreboard(date=None, week=None):
            if date:
                raise RuntimeError("down")
            return _page("closed")

    class Clock(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat("2026-12-22T05:55").replace(tzinfo=ET).astimezone(tz)

    monkeypatch.setattr(markets, "_load_sport_module", lambda name: League)
    monkeypatch.setattr(markets, "datetime", Clock)
    incomplete = set()
    games, warnings = markets._fetch_all_schedules(["nhl"], None, incomplete)
    assert [game["status"] for game in games] == ["closed"]
    assert warnings == ["Failed to fetch nhl 2026-12-22: down"]
    assert incomplete == {"nhl"}
