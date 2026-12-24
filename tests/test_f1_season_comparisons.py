"""Season stats and comparisons read the season's results, so no race or driver is mixed up."""

import pandas as pd
import pytest

fastf1 = pytest.importorskip("fastf1")

from sports_skills.f1 import _connector as f1  # noqa: E402

_DRIVERS = {
    "VER": ("max_verstappen", "Max", "Verstappen", "Red Bull"),
    "RUS": ("russell", "George", "Russell", "Mercedes"),
    "BEA": ("bearman", "Oliver", "Bearman", "Haas F1 Team"),
}


def _rows(*rows):
    """One race: (code, position, grid, points, status) per driver."""
    return pd.DataFrame(
        [
            {
                "driverCode": code,
                "driverId": _DRIVERS[code][0],
                "givenName": _DRIVERS[code][1],
                "familyName": _DRIVERS[code][2],
                "constructorName": _DRIVERS[code][3],
                "position": position,
                "grid": grid,
                "points": points,
                "status": status,
            }
            for code, position, grid, points, status in rows
        ]
    )


_RACES = {
    # Bearman finishes ahead of Verstappen: "ver" is also inside "Oliver".
    1: _rows(("RUS", 1, 1, 25.0, "Finished"), ("BEA", 5, 10, 10.0, "Finished"), ("VER", 6, 20, 8.0, "Lapped")),
    2: _rows(("RUS", 1, 2, 25.0, "Finished"), ("BEA", 9, 11, 2.0, "+4 Laps")),
    3: _rows(("VER", 1, 1, 25.0, "Finished"), ("RUS", 2, 2, 18.0, "Finished"), ("BEA", 20, 12, 0.0, "Retired")),
}
_SPRINTS = {3: _rows(("VER", 1, 1, 8.0, "Finished"), ("RUS", 2, 2, 7.0, "Finished"))}


class _Page:
    def __init__(self, races):
        self.description = pd.DataFrame({"round": list(races)})
        self.content = list(races.values())
        self.total_results = sum(len(r) for r in self.content)


@pytest.fixture
def season(monkeypatch):
    """Three rounds, where every request for a single race is refused by the rate limit."""

    class Ergast:
        def __init__(self, *args, **kwargs):
            pass

        def get_race_results(self, year):
            return _Page(_RACES)

        def get_sprint_results(self, year):
            return _Page(_SPRINTS)

    def refused(*args, **kwargs):
        raise RuntimeError("Too Many Requests")

    schedule = pd.DataFrame(
        {
            "RoundNumber": [1, 2, 3],
            "EventName": ["Australian Grand Prix", "Chinese Grand Prix", "Japanese Grand Prix"],
            "EventDate": pd.to_datetime(["2026-03-08", "2026-03-15", "2026-03-29"]),
            "EventFormat": ["conventional", "conventional", "sprint_qualifying"],
        }
    )
    monkeypatch.setattr(fastf1.ergast, "Ergast", Ergast)
    monkeypatch.setattr(fastf1, "get_session", refused)
    monkeypatch.setattr(fastf1, "get_event_schedule", lambda year: schedule)
    monkeypatch.setattr(f1, "_NO_LIVE_TIMING_YEARS", set())


@pytest.mark.parametrize("driver1", ["VER", "ver", "Verstappen", "Max Verstappen"])
def test_driver_comparison_keeps_to_the_two_drivers(season, driver1):
    result = f1.get_driver_comparison({"params": {"year": 2026, "driver1": driver1, "driver2": "RUS"}})
    assert result["status"] is True, result
    drivers = {d["driver_code"]: d for d in result["data"]["drivers"]}
    assert set(drivers) == {"VER", "RUS"}
    # Each driver's own season: Verstappen missed round 2, Russell won it. Sprint points in round 3.
    # Leclerc had 340 points for 2024 beside Sainz, who missed a race, and 356 in the standings.
    assert drivers["VER"]["points"] == 8 + 25 + 8
    assert drivers["RUS"]["points"] == 25 + 25 + 18 + 7
    assert (drivers["VER"]["races"], drivers["RUS"]["races"]) == (2, 3)
    assert (drivers["VER"]["wins"], drivers["RUS"]["wins"]) == (1, 2)
    assert (drivers["VER"]["podiums"], drivers["RUS"]["podiums"]) == (1, 3)
    assert (drivers["RUS"]["avg_race_position"], drivers["RUS"]["avg_qualifying_position"]) == (1.33, 1.67)
    # Only the races both drove can be compared, and the result says so.
    assert drivers["VER"]["race_h2h"] == drivers["RUS"]["race_h2h"] == 1
    assert result["data"]["races_compared"] == 2
    assert result["data"]["note"] == (
        "points, wins, podiums, races, dnfs and average positions are each driver's own season. "
        "The head-to-heads and the pace cover only the races both drove: 2."
    )
    assert [r["race"] for r in result["data"]["per_race"]] == ["Australian Grand Prix", "Japanese Grand Prix"]


def test_a_lapped_car_is_not_a_dnf(season):
    stats = {d["driver_code"]: d for d in f1.get_season_stats({"params": {"year": 2026}})["data"]["drivers"]}
    assert {code: d["dnfs"] for code, d in stats.items()} == {"VER": 0, "RUS": 0, "BEA": 1}
    result = f1.get_driver_comparison({"params": {"year": 2026, "driver1": "VER", "driver2": "BEA"}})
    assert {d["driver_code"]: d["dnfs"] for d in result["data"]["drivers"]} == {"VER": 0, "BEA": 1}


def test_season_stats_count_every_race(season):
    result = f1.get_season_stats({"params": {"year": 2026}})
    assert result["status"] is True, result
    assert result["data"]["races_counted"] == 3
    drivers = {d["driver_code"]: d for d in result["data"]["drivers"]}
    assert (drivers["RUS"]["points"], drivers["RUS"]["races"], drivers["RUS"]["wins"]) == (75, 3, 2)
    assert (drivers["VER"]["points"], drivers["VER"]["races"], drivers["VER"]["poles"]) == (41, 2, 1)


def test_team_comparison_counts_every_race(season):
    result = f1.get_team_comparison({"params": {"year": 2026, "team1": "Mercedes", "team2": "Red Bull"}})
    assert result["status"] is True, result
    assert (result["data"]["team1"]["points"], result["data"]["team1"]["wins"]) == (75, 2)
    assert (result["data"]["team2"]["points"], result["data"]["team2"]["sprint_points"]) == (41, 8)
    assert result["data"]["races_compared"] == 3


def test_an_unknown_driver_lists_the_drivers(season):
    result = f1.get_driver_comparison({"params": {"year": 2026, "driver1": "XYZ", "driver2": "RUS"}})
    assert result["status"] is False
    assert "BEA, RUS, VER" in result["message"]


@pytest.fixture
def no_sprints(season, monkeypatch):
    """A season without sprints, as every season before 2021 is."""
    monkeypatch.delitem(_SPRINTS, 3)


def test_season_stats_without_sprints(no_sprints):
    result = f1.get_season_stats({"params": {"year": 2026}})
    assert result["status"] is True, result
    drivers = {d["driver_code"]: d for d in result["data"]["drivers"]}
    assert (drivers["VER"]["points"], drivers["VER"]["sprint_points"]) == (33, 0)


def test_team_comparison_without_sprints(no_sprints):
    result = f1.get_team_comparison({"params": {"year": 2026, "team1": "Mercedes", "team2": "Red Bull"}})
    assert result["status"] is True, result
    assert (result["data"]["team2"]["points"], result["data"]["team2"]["sprint_points"]) == (33, 0)


def test_driver_comparison_without_sprints(no_sprints):
    result = f1.get_driver_comparison({"params": {"year": 2026, "driver1": "VER", "driver2": "RUS"}})
    assert result["status"] is True, result
    drivers = {d["driver_code"]: d for d in result["data"]["drivers"]}
    assert (drivers["VER"]["points"], drivers["VER"]["sprint_points"]) == (33, 0)


def test_a_season_without_results_yet(season, monkeypatch):
    """No race or sprint has a result yet, so every column comes back empty."""
    for races in (_RACES, _SPRINTS):
        for number in list(races):
            monkeypatch.delitem(races, number)
    assert f1.get_season_stats({"params": {"year": 2026}})["status"] is True
    result = f1.get_driver_comparison({"params": {"year": 2026, "driver1": "VER", "driver2": "RUS"}})
    assert result["status"] is False
    assert "No data found" in result["message"]


@pytest.mark.parametrize("driver1", ["VER", "Verstappen"])
def test_a_driver_missing_from_the_race_is_not_replaced(season, driver1):
    """Verstappen did not drive in round 2. "ver" is also inside "Oliver" Bearman."""
    result = f1.get_driver_comparison(
        {"params": {"year": 2026, "driver1": driver1, "driver2": "RUS", "event": "Chinese Grand Prix"}}
    )
    assert result["status"] is False, result
    assert "did not take part" in result["message"]
    assert "BEA" not in str(result)


def test_a_sprint_without_points_counts_as_none(season, monkeypatch):
    sprint = _rows(("VER", 1, 1, 8.0, "Finished"), ("RUS", 2, 2, 7.0, "Finished"))
    sprint.loc[0, "points"] = float("nan")
    monkeypatch.setitem(_SPRINTS, 3, sprint)
    stats = {d["driver_code"]: d for d in f1.get_season_stats({"params": {"year": 2026}})["data"]["drivers"]}
    assert (stats["VER"]["points"], stats["VER"]["sprint_points"]) == (33, 0)
    result = f1.get_team_comparison({"params": {"year": 2026, "team1": "Mercedes", "team2": "Red Bull"}})
    assert (result["data"]["team2"]["points"], result["data"]["team2"]["sprint_points"]) == (33, 0)
    result = f1.get_driver_comparison({"params": {"year": 2026, "driver1": "VER", "driver2": "RUS"}})
    drivers = {d["driver_code"]: d for d in result["data"]["drivers"]}
    assert (drivers["VER"]["points"], drivers["VER"]["sprint_points"]) == (33, 0)


@pytest.mark.parametrize("event", [None, "Japanese Grand Prix"])
def test_driver_comparison_reads_the_season_results_once(season, monkeypatch, event):
    reads = []
    real = fastf1.ergast.Ergast

    class Counted(real):
        def get_race_results(self, year):
            reads.append(year)
            return super().get_race_results(year)

    monkeypatch.setattr(fastf1.ergast, "Ergast", Counted)
    params = {"year": 2026, "driver1": "VER", "driver2": "RUS", **({"event": event} if event else {})}
    assert f1.get_driver_comparison({"params": params})["status"] is True
    assert reads == [2026]
