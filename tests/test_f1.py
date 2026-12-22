"""FastF1 connector: sprint points in season totals, pit in/out laps."""

from datetime import datetime

import pandas as pd
import pytest

fastf1 = pytest.importorskip("fastf1")

from sports_skills.f1 import _connector as f1  # noqa: E402


def _schedule():
    return fastf1.events.EventSchedule(
        pd.DataFrame(
            {
                "RoundNumber": [1, 2],
                "EventName": ["Chinese Grand Prix", "Japanese Grand Prix"],
                "EventDate": pd.to_datetime(["2026-03-15", "2026-03-29"]),
                "EventFormat": ["sprint_qualifying", "conventional"],
                "Location": ["Shanghai", "Suzuka"],
                "Session1": ["Practice 1", "Practice 1"],
                "Session1Date": pd.to_datetime(["2026-03-13 11:30", "2026-03-27 11:30"]),
                "Session2": ["Sprint Qualifying", "Practice 2"],
                "Session2Date": pd.to_datetime(["2026-03-13 15:30", "2026-03-27 15:00"]),
                "Session3": ["Sprint", "Practice 3"],
                "Session3Date": pd.to_datetime(["2026-03-14 11:00", "2026-03-28 11:30"]),
                "Session4": ["Qualifying", "Qualifying"],
                "Session4Date": pd.to_datetime(["2026-03-14 15:00", "2026-03-28 15:00"]),
                "Session5": ["Race", "Race"],
                "Session5Date": pd.to_datetime(["2026-03-15 15:00", "2026-03-29 14:00"]),
            }
        )
    )


def _results(points):
    return fastf1.core.SessionResults(
        pd.DataFrame(
            {
                "Abbreviation": ["NOR", "PIA"],
                "DriverId": ["norris", "piastri"],
                "FullName": ["Lando Norris", "Oscar Piastri"],
                "TeamName": ["McLaren", "McLaren"],
                "Position": [1.0, 2.0],
                "GridPosition": [1.0, 2.0],
                "Status": ["Finished", "Finished"],
                "Points": points,
            },
            index=["4", "81"],
        )
    )


_RACE_POINTS = {"R": [25.0, 18.0], "S": [8.0, 7.0]}


class _Session:
    def __init__(self, session_type, event):
        self.session_type = session_type
        self.name = {"R": "Race", "S": "Sprint"}[session_type]
        self.event = _schedule().get_event_by_name(event)

    def load(self, laps=True, **kwargs):
        self.results = _results(_RACE_POINTS[self.session_type])
        self.laps = fastf1.core.Laps(
            pd.DataFrame(
                {
                    "Driver": ["NOR", "NOR", "NOR"] + ["PIA"] * 5,
                    "DriverNumber": ["4", "4", "4"] + ["81"] * 5,
                    "Team": ["McLaren"] * 8,
                    "LapNumber": [10.0, 11.0, 12.0, 3.0, 4.0, 20.0, 21.0, 30.0],
                    "LapTime": pd.to_timedelta(
                        ["0:01:40", "0:01:55", "0:01:36", None, None, "0:01:41", "0:02:30", "0:01:39"]
                    ),
                    "IsAccurate": [True, True, True, False, False, False, False, True],
                    # PIA: tyre change under a red flag (lap 3), a slow 65 s stop
                    # (lap 20), then retires into the pits (lap 30, no out lap).
                    "TrackStatus": ["1", "1", "1", "1245", "1", "1", "1", "1"],
                    "PitInTime": pd.to_timedelta(
                        ["0:20:00", None, None, "0:10:00", None, "0:40:00", None, "0:55:00"]
                    ),
                    "PitOutTime": pd.to_timedelta(
                        [None, "0:20:22", None, None, "0:40:40", None, "0:41:05", None]
                    ),
                }
            )
        )


class _SeasonErgast:
    """The same two races and one sprint as season-wide results."""

    def __init__(self, *args, **kwargs):
        pass

    def _page(self, points, rounds):
        rows = pd.DataFrame(
            {
                "position": [1, 2],
                "points": points,
                "driverId": ["norris", "piastri"],
                "driverCode": ["NOR", "PIA"],
                "givenName": ["Lando", "Oscar"],
                "familyName": ["Norris", "Piastri"],
                "constructorName": ["McLaren", "McLaren"],
                "grid": [1, 2],
                "status": ["Finished", "Finished"],
            }
        )
        page = _Page([rows] * len(rounds))
        page.content = [rows] * len(rounds)
        page.description = pd.DataFrame({"round": rounds})
        return page

    def get_race_results(self, season):
        return self._page(_RACE_POINTS["R"], [1, 2])

    def get_sprint_results(self, season):
        return self._page(_RACE_POINTS["S"], [1])


@pytest.fixture
def fake_fastf1(monkeypatch):
    calls = []

    def get_session(year, event, session_type):
        calls.append((event, session_type))
        return _Session(session_type, event)

    monkeypatch.setattr(fastf1, "get_event_schedule", lambda year: _schedule())
    monkeypatch.setattr(fastf1, "get_session", get_session)
    monkeypatch.setattr(fastf1.ergast, "Ergast", _SeasonErgast)
    monkeypatch.setattr(f1, "_NO_LIVE_TIMING_YEARS", set())
    return calls


def test_championship_standings_include_sprint_points(fake_fastf1):
    result = f1.get_championship_standings({"params": {"year": 2026}})
    assert result["status"] is True, result
    drivers = {d["driver_code"]: d for d in result["data"]["driver_standings"]}
    # Two races (25 + 25) plus one sprint (8).
    assert drivers["NOR"]["points"] == 58
    assert drivers["NOR"]["sprint_points"] == 8
    assert drivers["NOR"]["races"] == 2
    assert drivers["NOR"]["wins"] == 2
    teams = {t["team"]: t["points"] for t in result["data"]["constructor_standings"]}
    assert teams["McLaren"] == 25 + 18 + 25 + 18 + 8 + 7
    # Totals come from the season's results, not from a session per race.
    assert fake_fastf1 == []


def test_season_stats_include_sprint_points(fake_fastf1):
    result = f1.get_season_stats({"params": {"year": 2026}})
    assert result["status"] is True, result
    drivers = {d["driver_code"]: d for d in result["data"]["drivers"]}
    assert drivers["PIA"]["points"] == 18 + 18 + 7
    assert drivers["PIA"]["sprint_points"] == 7


def test_pit_in_and_out_laps_are_not_accurate(fake_fastf1):
    result = f1.get_lap_data({"params": {"year": 2026, "event": "Japanese Grand Prix", "driver": "NOR"}})
    assert result["status"] is True, result
    laps = {lap["lap_number"]: lap for lap in result["data"]}
    assert laps[10]["is_pit_in_lap"] is True and laps[10]["is_accurate"] is False
    assert laps[11]["is_pit_out_lap"] is True and laps[11]["is_accurate"] is False
    assert laps[12]["is_accurate"] is True
    assert laps[12]["is_pit_in_lap"] is False and laps[12]["is_pit_out_lap"] is False


def test_team_comparison_includes_sprint_points(fake_fastf1):
    result = f1.get_team_comparison({"params": {"year": 2026, "team1": "McLaren", "team2": "Ferrari"}})
    assert result["status"] is True, result
    mclaren = result["data"]["team1"]
    assert mclaren["points"] == 25 + 18 + 25 + 18 + 8 + 7
    assert mclaren["sprint_points"] == 8 + 7
    assert result["data"]["team2"]["sprint_points"] == 0


def test_driver_comparison_includes_sprint_points(fake_fastf1):
    result = f1.get_driver_comparison({"params": {"year": 2026, "driver1": "NOR", "driver2": "PIA"}})
    assert result["status"] is True, result
    drivers = {d["driver_code"]: d for d in result["data"]["drivers"]}
    assert drivers["NOR"]["points"] == 25 + 25 + 8
    assert drivers["NOR"]["sprint_points"] == 8
    assert drivers["PIA"]["sprint_points"] == 7
    assert drivers["NOR"]["races"] == 2


def test_single_event_comparison_counts_only_that_weekends_sprint(fake_fastf1):
    result = f1.get_driver_comparison(
        {"params": {"year": 2026, "driver1": "NOR", "driver2": "PIA", "event": "Japanese Grand Prix"}}
    )
    assert result["status"] is True, result
    drivers = {d["driver_code"]: d for d in result["data"]["drivers"]}
    assert drivers["NOR"]["points"] == 25
    assert drivers["NOR"]["sprint_points"] == 0


def test_pit_stops_keep_long_and_red_flag_stops(fake_fastf1):
    result = f1.get_pit_stops({"params": {"year": 2026, "event": "Japanese Grand Prix"}})
    assert result["status"] is True, result
    data = result["data"]
    stops = {(p["driver"], p["lap"]): p for p in data["pit_stops"]}
    # The 65 s stop and the red-flag tyre change are real stint changes; the
    # lap-30 pit entry has no out lap (retirement), so it is not a stop.
    assert set(stops) == {("NOR", 10), ("PIA", 20), ("PIA", 3)}
    assert stops[("NOR", 10)]["duration_seconds"] == 22.0
    assert stops[("PIA", 20)]["duration_seconds"] == 65.0
    assert stops[("PIA", 3)]["red_flag"] is True
    assert stops[("PIA", 20)]["red_flag"] is False
    assert data["total_stops"] == 3
    assert data["duration_type"] == "pit_lane_time"
    # Team averages leave out red-flag stops (the car waited in the pit lane).
    mclaren = data["team_summary"][0]
    assert mclaren["total_stops"] == 2
    assert mclaren["average_seconds"] == 43.5
    assert mclaren["best_seconds"] == 22.0


def test_race_results_fastest_lap_from_laps(fake_fastf1):
    result = f1.get_race_results({"params": {"year": 2026, "event": "Japanese Grand Prix"}})
    assert result["status"] is True, result
    rows = {r["driver"]: r for r in result["data"]}
    assert rows["NOR"]["fastest_lap"] is True
    assert rows["NOR"]["fastest_lap_time"] == "1:36.000"
    assert rows["PIA"]["fastest_lap"] is False
    assert rows["PIA"]["fastest_lap_time"] == "1:39.000"


# F1's live-timing archive answers 401 without an F1 account, so FastF1 loads
# results (from Jolpica) but no laps: reading session.laps raises.
class _NoLapsSession(_Session):
    loads = []  # the ``laps`` argument of every load, reset by the fixture

    def load(self, laps=True, **kwargs):
        _NoLapsSession.loads.append(laps)
        self.results = _results(_RACE_POINTS[self.session_type])

    @property
    def laps(self):
        raise f1.DataNotLoadedError("The data you are trying to access has not been loaded yet.")


class _Page:
    """FastF1's paged response: ``is_complete`` means this one page holds every
    row, so it stays False on every page after the first, the last included."""

    def __init__(self, pages, i=0):
        self.pages, self.i = pages, i
        self.content = [pages[i]]
        self.total_results = sum(len(p) for p in pages)
        self.is_complete = len(pages) == 1

    def get_next_result_page(self):
        if self.i + 1 >= len(self.pages):
            raise ValueError("No more data after this response.")
        return _Page(self.pages, self.i + 1)


class _FakeErgast(_SeasonErgast):
    """Jolpica (Ergast) answers in 100-row pages; two pages here."""

    def get_lap_times(self, season, round):
        assert (season, round) == (2026, 2)
        rows = pd.DataFrame(
            {
                "number": [1, 1, 2, 2, 3, 3],
                "driverId": ["norris", "piastri"] * 3,
                "position": [1, 2, 1, 2, 1, 2],
                "time": pd.to_timedelta(["0:01:40", "0:01:41", "0:01:55", "0:01:39", "0:01:36", "0:01:58"]),
            }
        )
        return _Page([rows.iloc[:4], rows.iloc[4:]])

    def get_pit_stops(self, season, round):
        assert (season, round) == (2026, 2)
        return _Page(
            [
                pd.DataFrame(
                    {
                        "driverId": ["norris", "piastri"],
                        "stop": [1, 1],
                        "lap": [1, 2],
                        "duration": pd.to_timedelta(["0:00:22.5", "0:00:21.25"]),
                    }
                )
            ]
        )


@pytest.fixture
def fake_fastf1_no_laps(monkeypatch):
    monkeypatch.setattr(fastf1, "get_event_schedule", lambda year: _schedule())
    monkeypatch.setattr(fastf1, "get_session", lambda year, event, st: _NoLapsSession(st, event))
    monkeypatch.setattr(fastf1.ergast, "Ergast", _FakeErgast)
    monkeypatch.setattr(f1, "_NO_LIVE_TIMING_YEARS", set())
    monkeypatch.setattr(_NoLapsSession, "loads", [])


def test_season_loads_skip_laps_once_live_timing_fails(fake_fastf1_no_laps):
    # Each failed lap load re-requests every live-timing file (about 4 s a
    # race), which pushed 21-race season calls past the caller's timeout.
    result = f1.get_season_stats({"params": {"year": 2026}})
    assert result["status"] is True, result
    race_loads = _NoLapsSession.loads
    assert race_loads[0] is True
    assert race_loads.count(True) == 1, race_loads


def test_race_results_without_laps(fake_fastf1_no_laps):
    result = f1.get_race_results({"params": {"year": 2026, "event": "Japanese Grand Prix"}})
    assert result["status"] is True, result
    rows = {r["driver"]: r for r in result["data"]}
    assert rows["NOR"]["position"] == 1 and rows["NOR"]["points"] == 25
    assert rows["PIA"]["grid_position"] == 2
    assert rows["NOR"]["fastest_lap"] is False
    assert rows["NOR"]["fastest_lap_time"] == ""


def test_results_based_stats_survive_missing_laps(fake_fastf1_no_laps):
    season = f1.get_season_stats({"params": {"year": 2026}})
    assert season["status"] is True, season
    drivers = {d["driver_code"]: d for d in season["data"]["drivers"]}
    assert drivers["NOR"]["points"] == 25 + 25 + 8
    assert drivers["NOR"]["fastest_lap_time"] == ""

    comparison = f1.get_driver_comparison({"params": {"year": 2026, "driver1": "NOR", "driver2": "PIA"}})
    assert comparison["status"] is True, comparison
    assert {d["driver_code"]: d["points"] for d in comparison["data"]["drivers"]}["PIA"] == 18 + 18 + 7

    teams = f1.get_team_comparison({"params": {"year": 2026, "team1": "McLaren", "team2": "Ferrari"}})
    assert teams["status"] is True, teams
    assert teams["data"]["team1"]["points"] == 25 + 18 + 25 + 18 + 8 + 7


def test_pit_stops_fall_back_to_jolpica(fake_fastf1_no_laps):
    result = f1.get_pit_stops({"params": {"year": 2026, "event": "Japanese Grand Prix"}})
    assert result["status"] is True, result
    data = result["data"]
    assert [(p["driver"], p["team"], p["lap"], p["duration_seconds"]) for p in data["pit_stops"]] == [
        ("PIA", "McLaren", 2, 21.25),
        ("NOR", "McLaren", 1, 22.5),
    ]
    # Jolpica gives no track status, so a red flag cannot be told apart.
    assert data["pit_stops"][0]["red_flag"] is None
    assert data["duration_type"] == "pit_lane_time"
    assert data["source"] == "jolpica"
    assert data["team_summary"][0]["total_stops"] == 2


def test_lap_data_falls_back_to_jolpica(fake_fastf1_no_laps):
    result = f1.get_lap_data({"params": {"year": 2026, "event": "Japanese Grand Prix", "driver": "NOR"}})
    assert result["status"] is True, result
    assert "jolpica" in result["message"].lower()
    laps = {lap["lap_number"]: lap for lap in result["data"]}
    # Both pages are read.
    assert set(laps) == {1, 2, 3}
    assert laps[3]["lap_time"] == "1:36.000"
    assert laps[3]["team"] == "McLaren"
    assert laps[1]["is_pit_in_lap"] is True and laps[1]["is_accurate"] is False
    assert laps[2]["is_pit_out_lap"] is True and laps[2]["is_accurate"] is False
    assert laps[3]["is_accurate"] is True
    assert laps[3]["compound"] == "" and laps[3]["sector_1_time"] == ""


def test_lap_data_without_laps_outside_races_is_explicit(fake_fastf1_no_laps):
    result = f1.get_lap_data({"params": {"year": 2026, "event": "Chinese Grand Prix", "session_type": "S"}})
    assert result["status"] is False
    assert "F1 account" in result["message"]


@pytest.mark.parametrize("tool", ["get_tire_analysis", "get_speed_data"])
def test_lap_only_tools_without_laps_are_explicit(fake_fastf1_no_laps, tool):
    result = getattr(f1, tool)({"params": {"year": 2026, "event": "Japanese Grand Prix"}})
    assert result["status"] is False
    assert "F1 account" in result["message"]


@pytest.mark.parametrize(
    ("event", "session_type", "name", "round_number", "event_date", "session_date", "track"),
    [
        ("Japanese Grand Prix", "R", "Race", 2, "2026-03-29", "2026-03-29T14:00:00", "Suzuka"),
        ("Chinese Grand Prix", "S", "Sprint", 1, "2026-03-15", "2026-03-14T11:00:00", "Shanghai"),
    ],
)
def test_session_data_metadata(fake_fastf1, event, session_type, name, round_number, event_date, session_date, track):
    result = f1.get_session_data(
        {"params": {"session_year": 2026, "session_name": event, "session_type": session_type}}
    )
    assert result["status"] is True, result
    data = result["data"]
    assert data["event_name"] == event
    assert data["round"] == round_number
    assert data["event_date"] == event_date
    assert data["session_date"] == session_date
    assert data["session_type"] == name
    assert data["track_name"] == track


def test_championship_standings_after_round(fake_fastf1):
    result = f1.get_championship_standings({"params": {"year": 2026, "round": 1}})
    assert result["status"] is True, result
    drivers = {d["driver_code"]: d for d in result["data"]["driver_standings"]}
    # Round 1 race (25) plus its sprint (8); round 2 is not counted.
    assert drivers["NOR"]["points"] == 33
    assert drivers["NOR"]["sprint_points"] == 8
    assert drivers["NOR"]["races"] == 1
    assert result["data"]["races_counted"] == 1
    assert result["data"]["after_round"] == 1
    assert fake_fastf1 == []


def test_championship_standings_bad_round_is_text_error(fake_fastf1):
    result = f1.get_championship_standings({"params": {"year": 2026, "round": "abc"}})
    assert result["status"] is False
    assert "round" in result["message"].lower()


def test_event_resolves_by_location(fake_fastf1):
    """The docs use the circuit ("Monza"), which is the schedule's Location."""
    result = f1.get_race_results({"params": {"year": 2026, "event": "suzuka"}})
    assert result["status"] is True, result
    assert fake_fastf1 == [("Japanese Grand Prix", "R")]


def test_shared_location_is_not_guessed(monkeypatch):
    schedule = fastf1.events.EventSchedule(
        pd.DataFrame(
            {
                "EventName": ["British Grand Prix", "70th Anniversary Grand Prix"],
                "EventFormat": ["conventional", "conventional"],
                "Location": ["Silverstone", "Silverstone"],
            }
        )
    )
    monkeypatch.setattr(fastf1, "get_event_schedule", lambda year: schedule)
    with pytest.raises(ValueError, match="not found"):
        f1._validate_event(2020, "Silverstone")


def _circuit_schedule():
    # 2020-style calendar: Sakhir hosts two events, one of them named after it.
    names = [
        "Bahrain Grand Prix",
        "Sakhir Grand Prix",
        "British Grand Prix",
        "70th Anniversary Grand Prix",
        "Italian Grand Prix",
    ]
    locations = ["Sakhir", "Sakhir", "Silverstone", "Silverstone", "Monza"]
    dates = pd.to_datetime(["2020-11-29", "2020-12-06", "2020-08-02", "2020-08-09", "2020-09-06"])
    return fastf1.events.EventSchedule(
        pd.DataFrame(
            {
                "RoundNumber": [1, 2, 3, 4, 5],
                "EventName": names,
                "EventDate": dates,
                "EventFormat": ["conventional"] * 5,
                "Location": locations,
                "Session5": ["Race"] * 5,
                "Session5Date": dates,
            }
        )
    )


class _CircuitSession:
    name = "Race"

    def __init__(self, event):
        # Exact: fastf1's fuzzy lookup also scores Location and turns "Sakhir Grand Prix" into Bahrain.
        self.event = _circuit_schedule().get_event_by_name(event, exact_match=True)

    def load(self, **kwargs):
        self.results = _results([25.0, 18.0])


@pytest.fixture
def fake_circuits(monkeypatch):
    calls = []

    def get_session(year, event, session_type):
        calls.append((event, session_type))
        return _CircuitSession(event)

    monkeypatch.setattr(fastf1, "get_event_schedule", lambda year: _circuit_schedule())
    monkeypatch.setattr(fastf1, "get_session", get_session)
    return calls


@pytest.mark.parametrize("params", [{"session_name": "Monza"}, {"session_name": "mONZA"}, {}])
def test_monza_resolves_through_public_entrypoint(fake_circuits, params):
    """Monza is the documented example and the get_session_data default."""
    result = f1.get_session_data({"params": {"session_year": 2020, "session_type": "R", **params}})
    assert result["status"] is True, result
    assert result["data"]["event_name"] == "Italian Grand Prix"
    assert result["data"]["track_name"] == "Monza"
    assert fake_circuits == [("Italian Grand Prix", "R")]


def test_event_name_match_wins_over_location(fake_circuits):
    """"Sakhir" names one event, so the shared Sakhir location must not block it."""
    result = f1.get_session_data({"params": {"session_year": 2020, "session_name": "sakhir", "session_type": "R"}})
    assert result["status"] is True, result
    assert result["data"]["event_name"] == "Sakhir Grand Prix"
    assert fake_circuits == [("Sakhir Grand Prix", "R")]


def test_shared_location_is_refused_through_public_caller(fake_circuits):
    result = f1.get_session_data(
        {"params": {"session_year": 2020, "session_name": "Silverstone", "session_type": "R"}}
    )
    assert result["status"] is False
    assert "not found" in result["data"]
    assert fake_circuits == []


def _espn_calendar(events):
    return {
        "events": [
            {
                "name": name,
                "date": f"{race[:8]}01T11:30Z",
                "circuit": {"fullName": circuit, "address": {"city": city, "country": country}},
                "competitions": [
                    {"type": {"abbreviation": kind}, "date": race if kind == "Race" else f"{race[:8]}01T11:30Z"}
                    for kind in kinds
                ],
            }
            for name, circuit, city, country, race, kinds in events
        ]
    }


_NEXT_SEASON = _espn_calendar(
    [
        ("Heineken Las Vegas Grand Prix", "Las Vegas Street Circuit", "Nevada", "USA", "2027-11-21T04:00Z", ["FP1", "Race"]),
        ("Gulf Air Bahrain Grand Prix", "Bahrain International Circuit", "Sakhir", "Bahrain", "2027-03-14T15:00Z", ["FP1", "SS", "SR", "Race"]),
    ]
)


def test_a_season_fastf1_does_not_have_yet_comes_from_espn(monkeypatch):
    """In December the next race is next season's first one, which FastF1 publishes later."""
    asked = []
    monkeypatch.setattr(f1, "_event_schedule", lambda year: _schedule().iloc[0:0])
    monkeypatch.setattr(f1, "espn_request", lambda *a, **k: asked.append((a, k)) or _NEXT_SEASON)

    result = f1.get_race_schedule({"params": {"year": 2027}})

    assert asked == [(("racing/f1", "scoreboard", {"dates": 2027, "limit": 50}), {})]
    assert result["status"] is True
    assert result["data"] == [
        {
            "round_number": 1,
            "country": "Bahrain",
            "location": "Sakhir",
            "event_name": "Gulf Air Bahrain Grand Prix",
            "circuit_name": "Bahrain International Circuit",
            "event_date": "2027-03-14T15:00Z",
            "event_format": "sprint",
            "race_start": "2027-03-14T15:00Z",
        },
        {
            "round_number": 2,
            "country": "USA",
            "location": "Nevada",
            "event_name": "Heineken Las Vegas Grand Prix",
            "circuit_name": "Las Vegas Street Circuit",
            "event_date": "2027-11-21T04:00Z",
            "event_format": "conventional",
            "race_start": "2027-11-21T04:00Z",
        },
    ]


def test_no_calendar_anywhere_is_an_error_not_an_empty_season(monkeypatch):
    monkeypatch.setattr(f1, "_event_schedule", lambda year: _schedule().iloc[0:0])
    monkeypatch.setattr(f1, "espn_request", lambda *a, **k: {"events": []})
    empty = f1.get_race_schedule({"params": {"year": 2031}})
    assert empty["status"] is False
    assert "2031" in empty["message"] and "published" in empty["message"]

    monkeypatch.setattr(f1, "espn_request", lambda *a, **k: {"error": True, "message": "HTTP 503"})
    outage = f1.get_race_schedule({"params": {"year": 2031}})
    assert outage["status"] is False
    assert "2031" in outage["message"] and "HTTP 503" in outage["message"]
    assert "published" not in outage["message"]


def test_the_calendar_gives_each_race_start_in_utc(monkeypatch):
    schedule = _schedule()
    schedule["Session5DateUtc"] = pd.to_datetime(["2026-03-15 07:00", None])
    monkeypatch.setattr(f1, "_event_schedule", lambda year: schedule)

    rows = f1.get_race_schedule({"params": {"year": 2026}})["data"]

    assert rows[0]["race_start"] == "2026-03-15T07:00Z"
    assert rows[0]["event_date"] == "2026-03-15 00:00:00"
    assert rows[1]["race_start"] == ""


class _Now(datetime):
    """A clock the next-race tests set."""

    at = None

    @classmethod
    def now(cls, tz=None):
        return cls.at.astimezone(tz)


def _next_race(monkeypatch, now, year=2026):
    schedule = _schedule()
    schedule["Session5DateUtc"] = pd.to_datetime(["2026-03-15 07:00", "2026-03-29 05:00"])
    monkeypatch.setattr(f1, "_event_schedule", lambda _year: schedule)
    monkeypatch.setattr(_Now, "at", datetime.fromisoformat(now))
    monkeypatch.setattr(f1, "datetime", _Now)
    asked = []
    monkeypatch.setattr(f1, "espn_request", lambda *a, **k: asked.append(a[2]["dates"]) or _NEXT_SEASON)
    return f1.get_race_schedule({"params": {"year": year}}).get("next_race"), asked


def test_the_current_season_names_its_next_race(monkeypatch):
    race, asked = _next_race(monkeypatch, "2026-03-20T00:00+00:00")
    assert (race["event_name"], race["race_start"]) == ("Japanese Grand Prix", "2026-03-29T05:00Z")
    assert asked == []


def test_a_race_starting_now_is_no_longer_the_next_race(monkeypatch):
    race, asked = _next_race(monkeypatch, "2026-03-15T07:00+00:00")
    assert (race["event_name"], race["race_start"]) == ("Japanese Grand Prix", "2026-03-29T05:00Z")
    assert asked == []


def test_after_the_last_race_the_next_one_is_next_season(monkeypatch):
    race, asked = _next_race(monkeypatch, "2026-12-22T07:00+00:00")
    assert (race["event_name"], race["race_start"]) == ("Gulf Air Bahrain Grand Prix", "2027-03-14T15:00Z")
    assert asked == [2027]


def test_a_past_season_has_no_next_race(monkeypatch):
    assert _next_race(monkeypatch, "2027-05-01T00:00+00:00") == (None, [])


def test_next_season_outage_keeps_the_current_season_calendar(monkeypatch):
    schedule = _schedule()
    schedule["Session5DateUtc"] = pd.to_datetime(["2026-03-15 07:00", "2026-03-29 05:00"])
    monkeypatch.setattr(f1, "_event_schedule", lambda _year: schedule)
    monkeypatch.setattr(_Now, "at", datetime.fromisoformat("2026-12-22T07:00+00:00"))
    monkeypatch.setattr(f1, "datetime", _Now)
    monkeypatch.setattr(f1, "espn_request", lambda *a, **k: {"error": True, "message": "HTTP 503"})

    result = f1.get_race_schedule({"params": {"year": 2026}})
    assert result["status"] is True
    assert "next_race" not in result
    assert len(result["data"]) == 2
    assert len(result["warnings"]) == 1
    assert "2027" in result["warnings"][0] and "HTTP 503" in result["warnings"][0]

    monkeypatch.setattr(f1, "espn_request", lambda *a, **k: {"events": []})
    empty = f1.get_race_schedule({"params": {"year": 2026}})
    assert empty["status"] is True
    assert "next_race" not in empty
    assert "warnings" not in empty
