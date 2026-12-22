"""Championship standings read a season's results in pages, and never total a partial season."""

import pandas as pd
import pytest

fastf1 = pytest.importorskip("fastf1")

from sports_skills.f1 import _connector as f1  # noqa: E402


def _race(points, constructor="McLaren"):
    return pd.DataFrame(
        {
            "position": [1, 2],
            "points": points,
            "driverId": ["norris", "piastri"],
            "driverCode": ["NOR", "PIA"],
            "givenName": ["Lando", "Oscar"],
            "familyName": ["Norris", "Piastri"],
            "constructorName": [constructor, constructor],
        }
    )


class _Pages:
    """One result page: the race each frame belongs to, and that race's rows."""

    def __init__(self, pages, total, i=0):
        self.pages, self.total_results, self.i = pages, total, i
        self.description = pd.DataFrame({"round": [r for r, _ in pages[i]]})
        self.content = [rows for _, rows in pages[i]]

    def get_next_result_page(self):
        page = self.pages[self.i + 1]
        if isinstance(page, Exception):
            raise page
        return _Pages(self.pages, self.total_results, self.i + 1)


@pytest.fixture
def season(monkeypatch):
    """Rounds 1 and 2, with round 2 split across two pages, and a sprint in round 1."""
    calls = []
    second = _race([25.0, 18.0])
    data = {
        "race_results": ([[(1, _race([25.0, 18.0])), (2, second.iloc[:1])], [(2, second.iloc[1:])]], 4),
        "sprint_results": ([[(1, _race([8.0, 7.0]))]], 2),
    }

    class Ergast:
        def __init__(self, *args, **kwargs):
            pass

        def _get(self, kind, year):
            calls.append((kind, year))
            return _Pages(*data[kind])

        def get_race_results(self, year):
            return self._get("race_results", year)

        def get_sprint_results(self, year):
            return self._get("sprint_results", year)

    def no_session(*args, **kwargs):
        raise AssertionError("standings must not load a session per race")

    monkeypatch.setattr(fastf1.ergast, "Ergast", Ergast)
    monkeypatch.setattr(fastf1, "get_session", no_session)
    monkeypatch.setattr(fastf1, "get_event_schedule", no_session)
    return data, calls


def _standings(**params):
    return f1.get_championship_standings({"params": {"year": 2026, **params}})


def test_season_totals_come_from_the_paged_results(season):
    result = _standings()
    assert result["status"] is True, result
    assert result["data"]["driver_standings"] == [
        {
            "position": 1,
            "driver_code": "NOR",
            "full_name": "Lando Norris",
            "team": "McLaren",
            "points": 58.0,
            "sprint_points": 8.0,
            "wins": 2,
            "podiums": 2,
            "races": 2,
        },
        {
            "position": 2,
            "driver_code": "PIA",
            "full_name": "Oscar Piastri",
            "team": "McLaren",
            "points": 43.0,
            "sprint_points": 7.0,
            "wins": 0,
            "podiums": 2,
            "races": 2,
        },
    ]
    assert result["data"]["constructor_standings"] == [{"position": 1, "team": "McLaren", "points": 101.0}]
    assert result["data"]["races_counted"] == 2
    assert season[1] == [("race_results", 2026), ("sprint_results", 2026)]


def test_round_limits_races_and_sprints(season):
    result = _standings(round=1)
    assert result["status"] is True, result
    drivers = {d["driver_code"]: d for d in result["data"]["driver_standings"]}
    assert drivers["NOR"]["points"] == 33
    assert drivers["NOR"]["races"] == 1
    assert result["data"]["races_counted"] == 1
    assert result["data"]["after_round"] == 1


@pytest.mark.parametrize("kind", ["race_results", "sprint_results"])
def test_a_failed_page_is_an_error_not_a_smaller_total(season, kind):
    pages, _ = season[0][kind]
    season[0][kind] = ([pages[0], RuntimeError("Too Many Requests")], 40)
    result = _standings()
    assert result["status"] is False
    assert "driver_standings" not in (result["data"] or {})


def test_a_season_without_sprints(season):
    season[0]["sprint_results"] = ([[]], 0)
    result = _standings()
    assert result["status"] is True, result
    assert {d["driver_code"]: d["points"] for d in result["data"]["driver_standings"]} == {"NOR": 50.0, "PIA": 36.0}


def test_drivers_without_a_code_stay_apart(season):
    """Older seasons have no three-letter codes."""
    season[0]["race_results"] = ([[(1, _race([9.0, 6.0]).drop(columns="driverCode"))]], 2)
    season[0]["sprint_results"] = ([[]], 0)
    drivers = _standings()["data"]["driver_standings"]
    assert [(d["driver_code"], d["points"]) for d in drivers] == [("norris", 9.0), ("piastri", 6.0)]


def _busy(times, then):
    """A call the provider refuses ``times`` times before it answers."""
    left = [times]

    def call(*args, **kwargs):
        if left[0]:
            left[0] -= 1
            # FastF1 raises its own class for this, and keeps it in a different module per version.
            raise RuntimeError("Invalid request to Ergast! Server response: 'Too Many Requests'")
        return then(*args, **kwargs)

    return call


def test_a_busy_provider_is_asked_again_after_a_pause(season, monkeypatch):
    """The provider allows four requests a second. One refusal used to lose the whole season."""
    waits = []
    monkeypatch.setattr(f1.time, "sleep", waits.append)
    monkeypatch.setattr(fastf1.ergast.Ergast, "get_race_results", _busy(1, fastf1.ergast.Ergast.get_race_results))
    monkeypatch.setattr(_Pages, "get_next_result_page", _busy(2, _Pages.get_next_result_page))
    result = _standings()
    assert result["status"] is True, result
    assert waits == [1, 1, 2]


def test_a_provider_that_stays_busy_or_fails_otherwise_is_an_error(season, monkeypatch):
    waits = []
    monkeypatch.setattr(f1.time, "sleep", waits.append)
    monkeypatch.setattr(fastf1.ergast.Ergast, "get_race_results", _busy(99, None))
    assert _standings()["status"] is False
    assert waits == [1, 2, 3]

    def broken(*args, **kwargs):
        raise ValueError("bad data")

    monkeypatch.setattr(fastf1.ergast.Ergast, "get_race_results", broken)
    assert _standings()["status"] is False
    assert waits == [1, 2, 3], "only a busy provider is asked again"
