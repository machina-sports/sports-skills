from __future__ import annotations

import time
from datetime import datetime, timezone

import fastf1
import fastf1.ergast
import pandas as pd

from sports_skills import _replay
from sports_skills._espn_base import espn_request

try:
    from fastf1.exceptions import DataNotLoadedError
except ImportError:  # older FastF1 releases define it in core
    from fastf1.core import DataNotLoadedError

_CURRENT_YEAR = datetime.now().year

fastf1.set_log_level("WARNING")


def _frame(loader, args, live_load):
    return _replay.frame("fastf1", loader, args, live_load, provider="fastf1")


def _replay_failure(exc):
    """Error shape for a replay miss/corruption, keeping the replay flag."""
    error = {"status": False, "data": None, "message": exc.error["message"]}
    for flag in ("replay_miss", "replay_error"):
        if exc.error.get(flag):
            error[flag] = True
    return error


def _event_schedule(year):
    schedule = _frame("event_schedule", {"year": year}, lambda: fastf1.get_event_schedule(year))
    if isinstance(schedule, fastf1.events.EventSchedule):
        return schedule
    return fastf1.events.EventSchedule(schedule)


class _ReplayedSession:
    """The parts of a FastF1 session this connector reads, rebuilt from a replay."""

    def __init__(self, results, laps, info):
        self.results = fastf1.core.SessionResults(results)
        self.laps = None if laps is None else fastf1.core.Laps(laps)
        self.info = {col: info[col].iloc[0] for col in info.columns}


def _session_info(session):
    """Session metadata reported by get_session_data."""
    if isinstance(session, _ReplayedSession):
        return session.info
    # session.event is a FastF1 Event (a pandas Series): its ``.name`` is the
    # row index, not the event name, so read the columns.
    event = session.event
    session_name = getattr(session, "name", None)
    event_date = event.get("EventDate")
    session_date = "Unknown Date"
    for n in range(1, 6):
        date = event.get(f"Session{n}Date")
        if event.get(f"Session{n}") == session_name and pd.notna(date):
            session_date = date.isoformat()
    return {
        "session": str(session),
        "event_name": str(event.get("EventName", "Unknown Event")),
        "round": _safe_int(event.get("RoundNumber")),
        "event_date": event_date.strftime("%Y-%m-%d") if pd.notna(event_date) else "Unknown Date",
        "session_date": session_date,
        "session_type": session_name or "Unknown Session Type",
        "track_name": str(event.get("Location", "Unknown Track")),
    }


def _format_timedelta(td):
    """Convert pandas Timedelta to a clean time string like '1:42:06.304'."""
    if pd.isna(td) or td is None:
        return ""
    if isinstance(td, str):
        return td
    total_seconds = td.total_seconds()
    if total_seconds <= 0:
        return ""
    hours = int(total_seconds // 3600)
    minutes = int((total_seconds % 3600) // 60)
    seconds = total_seconds % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:06.3f}"
    elif minutes > 0:
        return f"{minutes}:{seconds:06.3f}"
    else:
        return f"{seconds:.3f}"


def _safe_int(val, default=""):
    """Cast numpy/pandas numeric to Python int; return default if null/missing."""
    try:
        if pd.isna(val):
            return default
    except (TypeError, ValueError):
        pass
    if val is None or val == "":
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def _validate_event(year, event_name):
    """Validate that event_name matches an actual event. Returns the exact event name or raises ValueError."""
    schedule = _event_schedule(year)
    real_events = schedule[schedule["EventFormat"] != "testing"]
    # Support "last" / "latest" to resolve to the final event on the calendar
    if event_name.lower().strip() in ("last", "latest", "last race", "most recent"):
        return real_events.iloc[-1]["EventName"]
    exact = real_events[real_events["EventName"].str.lower() == event_name.lower()]
    if not exact.empty:
        return exact.iloc[0]["EventName"]
    # Try substring match
    partial = real_events[
        real_events["EventName"].str.lower().str.contains(event_name.lower())
    ]
    if len(partial) == 1:
        return partial.iloc[0]["EventName"]
    # Then the circuit ("Monza"), unless more than one event ran there that year
    location = real_events[real_events["Location"].str.lower() == event_name.lower()]
    if len(location) == 1:
        return location.iloc[0]["EventName"]
    # No valid match — list available events
    available = ", ".join(real_events["EventName"].tolist())
    raise ValueError(
        f"Event '{event_name}' not found in {year} calendar. Available events: {available}"
    )


def get_session_data(request_data):
    try:
        params = request_data.get("params", {})

        year = params.get("session_year", 2019)
        event = params.get("session_name", "Monza")
        session_type = params.get("session_type", "Q")

        event = _validate_event(year, event)
        session = _load_session_cached(year, event, session_type=session_type, results_only=True)

        results_list = []
        if session.results is not None and not session.results.empty:
            for _, result in session.results.iterrows():
                driver_abbr = result.get("Abbreviation", "")
                result_data = {
                    "position": _safe_int(result.get("Position")),
                    "driver_number": result.get("DriverNumber", ""),
                    "driver": driver_abbr,
                    "full_name": result.get("FullName", ""),
                    "team": result.get("TeamName", ""),
                    "status": result.get("Status", ""),
                    "grid_position": _safe_int(result.get("GridPosition")),
                }
                if "Q1" in result:
                    result_data["q1"] = _format_timedelta(result.get("Q1"))
                if "Q2" in result:
                    result_data["q2"] = _format_timedelta(result.get("Q2"))
                if "Q3" in result:
                    result_data["q3"] = _format_timedelta(result.get("Q3"))
                if "Points" in result:
                    result_data["points"] = _safe_int(result.get("Points"))
                if "Time" in result:
                    result_data["time"] = _format_timedelta(result.get("Time"))
                results_list.append(result_data)

        result = {
            **_session_info(session),
            "results": results_list,
        }

        return {
            "status": True,
            "data": result,
            "message": "Session data retrieved successfully",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting session data",
        }


def get_driver_info(request_data):
    """Get driver info by loading the last race session of the season and extracting from results."""
    try:
        params = request_data.get("params", {})

        year = params.get("year", 2023)
        driver = params.get("driver")

        # Get the schedule and find the last completed race
        schedule = _event_schedule(year)
        races = schedule[schedule["EventFormat"] != "testing"]

        # Load the last race to get driver info from results
        last_race = races.iloc[-1]["EventName"]
        session = _load_session_cached(year, last_race, results_only=True)
        results = session.results

        if driver:
            # Filter by driver code or name
            driver_upper = driver.upper()
            match = results[
                (results["Abbreviation"].str.upper() == driver_upper)
                | (results["FullName"].str.lower().str.contains(driver.lower()))
            ]
            if match.empty:
                return {
                    "status": False,
                    "data": None,
                    "message": f"No information found for driver '{driver}' in {year}",
                }

            row = match.iloc[0]
            driver_data = {
                "driver_number": str(row.get("DriverNumber", "")),
                "driver_id": row.get("DriverId", ""),
                "driver_code": row.get("Abbreviation", ""),
                "first_name": row.get("FirstName", ""),
                "last_name": row.get("LastName", ""),
                "full_name": row.get("FullName", ""),
                "team_name": row.get("TeamName", ""),
                "team_color": row.get("TeamColor", ""),
                "headshot_url": row.get("HeadshotUrl", ""),
                "country_code": row.get("CountryCode", ""),
            }
            return {
                "status": True,
                "data": [driver_data],
                "message": f"Driver information for {driver} in {year} retrieved successfully",
            }
        else:
            drivers_list = []
            for _, row in results.iterrows():
                drivers_list.append(
                    {
                        "driver_number": str(row.get("DriverNumber", "")),
                        "driver_id": row.get("DriverId", ""),
                        "driver_code": row.get("Abbreviation", ""),
                        "first_name": row.get("FirstName", ""),
                        "last_name": row.get("LastName", ""),
                        "full_name": row.get("FullName", ""),
                        "team_name": row.get("TeamName", ""),
                        "team_color": row.get("TeamColor", ""),
                        "headshot_url": row.get("HeadshotUrl", ""),
                        "country_code": row.get("CountryCode", ""),
                    }
                )

            return {
                "status": True,
                "data": drivers_list,
                "message": f"Driver information for {year} retrieved successfully",
            }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting driver information",
        }


def get_team_info(request_data):
    """Get team info by loading the last race session of the season and extracting unique teams from results."""
    try:
        params = request_data.get("params", {})

        year = params.get("year", 2023)
        team = params.get("team")

        # Get the schedule and find the last completed race
        schedule = _event_schedule(year)
        races = schedule[schedule["EventFormat"] != "testing"]

        last_race = races.iloc[-1]["EventName"]
        session = _load_session_cached(year, last_race, results_only=True)
        results = session.results

        # Extract unique teams
        seen_teams = set()
        teams_list = []
        for _, row in results.iterrows():
            team_id = row.get("TeamId", "")
            if team_id in seen_teams:
                continue
            seen_teams.add(team_id)

            team_data = {
                "team_id": team_id,
                "team_name": row.get("TeamName", ""),
                "team_color": row.get("TeamColor", ""),
                "drivers": [],
            }

            # Collect all drivers for this team
            team_drivers = results[results["TeamId"] == team_id]
            for _, d in team_drivers.iterrows():
                team_data["drivers"].append(
                    {
                        "driver_code": d.get("Abbreviation", ""),
                        "full_name": d.get("FullName", ""),
                        "driver_number": str(d.get("DriverNumber", "")),
                    }
                )

            teams_list.append(team_data)

        if team:
            team_lower = team.lower()
            match = [
                t
                for t in teams_list
                if team_lower in t["team_name"].lower()
                or team_lower in t["team_id"].lower()
            ]
            if not match:
                available = ", ".join(t["team_name"] for t in teams_list)
                return {
                    "status": False,
                    "data": None,
                    "message": f"No information found for team '{team}' in {year}. Available teams: {available}",
                }
            return {
                "status": True,
                "data": match,
                "message": f"Team information for {team} in {year} retrieved successfully",
            }

        return {
            "status": True,
            "data": teams_list,
            "message": f"Team information for {year} retrieved successfully",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting team information",
        }


def _espn_race_schedule(year):
    """A season's calendar from ESPN, which has it before FastF1 does; ``(races, error)``."""
    payload = espn_request("racing/f1", "scoreboard", {"dates": year, "limit": 50})
    if payload.get("error"):
        return [], payload.get("message") or "ESPN request failed"
    races = []
    for event in payload.get("events") or []:
        sessions = {(c.get("type") or {}).get("abbreviation"): c.get("date") for c in event.get("competitions") or []}
        if not sessions.get("Race"):
            continue
        circuit = event.get("circuit") or {}
        address = circuit.get("address") or {}
        races.append(
            {
                "country": address.get("country", ""),
                "location": address.get("city", ""),
                "event_name": event.get("name", ""),
                "circuit_name": circuit.get("fullName", ""),
                "event_date": sessions["Race"],
                "event_format": "sprint" if "SR" in sessions else "conventional",
                "race_start": sessions["Race"],
            }
        )
    races.sort(key=lambda race: race["race_start"])
    return [{"round_number": i, **race} for i, race in enumerate(races, 1)], None


def _next_race(year, races):
    """The first race still ahead when ``year`` is the running season, plus any next-season warning."""
    now = datetime.now(timezone.utc)
    if year != now.year:
        return None, None
    now = now.strftime("%Y-%m-%dT%H:%MZ")

    def ahead(calendar):
        return next((race for race in calendar if race["race_start"] > now), None)

    found = ahead(races)
    if found:
        return found, None
    next_season, espn_error = _espn_race_schedule(year + 1)
    if espn_error:
        return None, f"Could not fetch Formula 1 calendar for {year + 1} from ESPN: {espn_error}"
    return ahead(next_season), None


def get_race_schedule(request_data):
    try:
        params = request_data.get("params", {})

        year = params.get("year", 2023)

        schedule = _event_schedule(year)
        events = []

        if schedule.empty:
            events, espn_error = _espn_race_schedule(year)
            if espn_error:
                return {
                    "status": False,
                    "data": None,
                    "message": f"Could not fetch Formula 1 calendar for {year} from ESPN: {espn_error}",
                }
            if not events:
                return {
                    "status": False,
                    "data": None,
                    "message": f"No Formula 1 calendar found for {year}. It may not be published yet.",
                }

        for _, row in schedule.iterrows():
            race_start = row.get("Session5DateUtc") if row.get("Session5") == "Race" else None
            event_data = {
                "round_number": _safe_int(row.get("RoundNumber")),
                "country": row.get("Country", ""),
                "location": row.get("Location", ""),
                "event_name": row.get("EventName", ""),
                "circuit_name": row.get("CircuitName", ""),
                "event_date": str(row.get("EventDate", "")),
                "event_format": row.get("EventFormat", ""),
                "race_start": race_start.strftime("%Y-%m-%dT%H:%MZ") if pd.notna(race_start) else "",
            }
            events.append(event_data)

        next_race, next_race_warning = _next_race(year, events)
        return {
            "status": True,
            **({"next_race": next_race} if next_race else {}),
            **({"warnings": [next_race_warning]} if next_race_warning else {}),
            "data": events,
            "message": f"Race schedule for {year} retrieved successfully",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting race schedule",
        }


def get_lap_data(request_data):
    try:
        params = request_data.get("params", {})

        year = params.get("year", 2023)
        event = params.get("event", "Monza")
        session_type = params.get("session_type", "R")
        driver = params.get("driver")

        event = _validate_event(year, event)
        session = _load_session_cached(year, event, session_type=session_type, laps_only=True)
        laps = _session_laps(session)
        if laps.empty:
            return _jolpica_lap_data(year, event, session_type, session.results, driver)

        if driver:
            laps = laps.pick_drivers(driver)

        # Compute fastest valid lap for dynamic sanity threshold
        valid_times = laps["LapTime"].dropna()
        if not valid_times.empty:
            fastest_seconds = valid_times.min().total_seconds()
            max_reasonable = fastest_seconds * 1.5
        else:
            max_reasonable = 150  # fallback: 2.5 min

        laps_list = []
        for _, lap in laps.iterrows():
            lap_time = lap.get("LapTime")
            s1 = lap.get("Sector1Time")
            s2 = lap.get("Sector2Time")
            s3 = lap.get("Sector3Time")

            # Reconstruct lap time from sectors when missing (common in qualifying)
            is_accurate = True
            if pd.isna(lap_time) and pd.notna(s1) and pd.notna(s2) and pd.notna(s3):
                reconstructed = s1 + s2 + s3
                # Dynamic sanity check: reject if > 1.5x the fastest valid lap
                if reconstructed.total_seconds() <= max_reasonable:
                    lap_time = reconstructed
                    is_accurate = False

            is_pit_in_lap = pd.notna(lap.get("PitInTime"))
            is_pit_out_lap = pd.notna(lap.get("PitOutTime"))
            if is_pit_in_lap or is_pit_out_lap:
                is_accurate = False

            lap_data = {
                "driver": lap.get("Driver", ""),
                "team": lap.get("Team", ""),
                "lap_number": _safe_int(lap.get("LapNumber")),
                "lap_time": _format_timedelta(lap_time),
                "is_accurate": is_accurate,
                "is_pit_in_lap": bool(is_pit_in_lap),
                "is_pit_out_lap": bool(is_pit_out_lap),
                "sector_1_time": _format_timedelta(s1),
                "sector_2_time": _format_timedelta(s2),
                "sector_3_time": _format_timedelta(s3),
                "compound": lap.get("Compound", ""),
                "tyre_life": _safe_int(lap.get("TyreLife")),
                "is_personal_best": bool(lap.get("IsPersonalBest", False)),
                "position": _safe_int(lap.get("Position")),
            }
            laps_list.append(lap_data)

        return {
            "status": True,
            "data": laps_list,
            "message": "Lap data retrieved successfully",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting lap data",
        }


def _get_completed_races(year):
    """Get list of completed race event names for a season."""
    schedule = _event_schedule(year)
    races = schedule[schedule["EventFormat"] != "testing"]
    today = pd.Timestamp.now().normalize()
    races = races[races["EventDate"] < today]
    return races["EventName"].tolist()


# Years whose lap timing failed to load in this process. A failed lap load
# re-requests every live-timing file (FastF1 does not cache the 401s), about
# 4 s a race, so later sessions of that year load results only.
_NO_LIVE_TIMING_YEARS = set()


def _load_session_cached(year, event, *, results_only=False, laps_only=False, session_type="R"):
    """Load a session (the race by default). FastF1 handles its own caching.

    results_only: load only results (no laps, telemetry, weather, messages)
    laps_only: load results + laps but skip telemetry/weather/messages
               (saves ~80% memory vs full load)

    Under ``SPORTS_SKILLS_REPLAY`` the parts this connector reads (results, laps,
    session metadata) are recorded as frames, and replay rebuilds them without
    calling FastF1, so nothing touches the network.
    """
    if laps_only and year in _NO_LIVE_TIMING_YEARS and _replay.mode() == _replay.OFF:
        laps_only, results_only = False, True

    def load():
        session = fastf1.get_session(year, event, session_type)
        if results_only:
            session.load(laps=False, telemetry=False, weather=False, messages=False)
        elif laps_only:
            session.load(telemetry=False, weather=False, messages=False)
            try:
                _ = session.laps
            except DataNotLoadedError:
                _NO_LIVE_TIMING_YEARS.add(year)
        else:
            session.load()
        return session

    if _replay.mode() == _replay.OFF:
        return load()

    live = []

    def live_session():
        if not live:
            live.append(load())
        return live[0]

    args = {
        "year": year,
        "event": event,
        "session_type": session_type,
        "load": "results" if results_only else "laps" if laps_only else "full",
    }
    results = _frame("session_results", args, lambda: live_session().results)
    laps = None if results_only else _frame("session_laps", args, lambda: live_session().laps)
    info = _frame("session_info", args, lambda: pd.DataFrame([_session_info(live_session())]))
    if live:
        # Record mode: callers get the live session, exactly as when off.
        return live[0]
    return _ReplayedSession(results, laps, info)


_NO_LIVE_TIMING = (
    "Lap timing is unavailable for this session: F1's live-timing archive now requires "
    "an F1 account (FastF1 reads F1_USERNAME and F1_PASSWORD). Results, standings, "
    "race lap times and pit stops still work."
)

# Lap columns this connector reads, so an empty frame filters like a real one.
_LAP_COLUMNS = {
    "Driver": "object",
    "Team": "object",
    "LapNumber": "float64",
    "LapTime": "timedelta64[ns]",
    "Sector1Time": "timedelta64[ns]",
    "Sector2Time": "timedelta64[ns]",
    "Sector3Time": "timedelta64[ns]",
    "PitInTime": "timedelta64[ns]",
    "PitOutTime": "timedelta64[ns]",
    "IsAccurate": "bool",
    "IsPersonalBest": "bool",
    "Deleted": "object",
    "Compound": "object",
    "TyreLife": "float64",
    "TrackStatus": "object",
    "Position": "float64",
    "SpeedST": "float64",
}


def _session_laps(session):
    """The session's laps, or an empty frame when FastF1 could not load timing.

    Without an F1 account the live-timing archive answers 401, so FastF1 loads
    results (from Jolpica) but no laps, and reading ``session.laps`` raises.
    Results-based figures must still be computed then.
    """
    try:
        laps = session.laps
    except DataNotLoadedError:
        laps = None
    return _empty_laps() if laps is None or laps.empty else laps


def _empty_laps():
    return fastf1.core.Laps(pd.DataFrame({c: pd.Series(dtype=t) for c, t in _LAP_COLUMNS.items()}))


def _race_laps(year, event):
    """A race's laps, or an empty frame: results-based figures never depend on them."""
    if year in _NO_LIVE_TIMING_YEARS and _replay.mode() == _replay.OFF:
        return _empty_laps()
    try:
        return _session_laps(_load_session_cached(year, event, laps_only=True))
    except _replay.ReplayFailure:
        raise
    except Exception:
        return _empty_laps()


def _when_free(call, *args):
    """Ask Jolpica, and again after a pause while it answers "Too Many Requests" (it allows four a second)."""
    for wait in (1, 2, 3):
        try:
            return call(*args)
        except Exception as exc:
            if "Too Many Requests" not in str(exc):
                raise
            time.sleep(wait)
    return call(*args)


def _jolpica(kind, year, event):
    """Every row of a Jolpica (Ergast) race resource; the API pages at 100 rows."""
    schedule = _event_schedule(year)
    round_number = int(schedule[schedule["EventName"] == event].iloc[0]["RoundNumber"])

    def load():
        page = _when_free(getattr(fastf1.ergast.Ergast(limit=100), f"get_{kind}"), year, round_number)
        frames = list(page.content)
        # FastF1's is_complete is False on every page after the first, so
        # count rows against the total instead.
        while sum(len(f) for f in frames) < page.total_results:
            page = _when_free(page.get_next_result_page)
            frames.extend(page.content)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    return _frame(f"jolpica_{kind}", {"year": year, "round": round_number}, load)


_SEASON_RESULT_COLUMNS = [
    "round",
    "position",
    "points",
    "driverId",
    "driverCode",
    "givenName",
    "familyName",
    "constructorName",
    "grid",
    "status",
]


def _season_results(kind, year):
    """Every row of a season's "race_results" or "sprint_results", with its round.

    This takes one request per 100 rows, not several per race: a request per
    session reaches Jolpica's rate limit late in a season. A page that fails
    raises, so totals are never built from part of a season.
    """

    def load():
        page = _when_free(getattr(fastf1.ergast.Ergast(limit=100), f"get_{kind}"), year)
        frames = []
        while page.total_results:
            frames.extend(
                rows.assign(round=number) for number, rows in zip(page.description["round"], page.content)
            )
            if sum(len(f) for f in frames) >= page.total_results:
                break
            page = _when_free(page.get_next_result_page)
        rows = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        return pd.DataFrame(rows).reindex(columns=_SEASON_RESULT_COLUMNS)

    return _frame(f"jolpica_season_{kind}", {"year": year}, load)


def _race_rounds(year, event=None):
    """Round number -> event name, for every completed race or only ``event``."""
    schedule = _event_schedule(year)
    names = [event] if event else _get_completed_races(year)
    return {int(r): n for r, n in zip(schedule["RoundNumber"], schedule["EventName"]) if n in names}


def _result_rows(kind, year, rounds=None):
    """The season's results for ``rounds`` (all when None), under the names FastF1 session results use."""
    rows = _season_results(kind, year)
    if rounds is not None:
        rows = rows[rows["round"].isin(list(rounds))]

    def text(column):
        # A season without sprints (every one before 2021) has empty numeric columns.
        return rows[column].fillna("").astype(str)

    return rows.assign(
        Abbreviation=rows["driverCode"].fillna(rows["driverId"]).fillna("").astype(str),
        FullName=text("givenName") + " " + text("familyName"),
        constructorName=text("constructorName"),
        status=text("status"),
    ).rename(
        columns={
            "constructorName": "TeamName",
            "position": "Position",
            "grid": "GridPosition",
            "points": "Points",
            "status": "Status",
        }
    )


def _is_dnf(status):
    """Lapped cars finish: "Lapped", or "+1 Lap" in older seasons."""
    return status not in ("Finished", "Lapped") and not str(status).startswith("+")


def _jolpica_drivers(results):
    """Jolpica driverId -> (abbreviation, team), from the session results."""
    return {row.get("DriverId"): (row.get("Abbreviation", ""), row.get("TeamName", "")) for _, row in results.iterrows()}


def _jolpica_pit_stops(year, event, results, driver):
    """Pit-lane times from Jolpica. It has no track status, so red flags are unknown."""
    drivers = _jolpica_drivers(results)
    stops = []
    for _, stop in _jolpica("pit_stops", year, event).iterrows():
        code, team = drivers.get(stop["driverId"], (stop["driverId"], ""))
        if (driver and code.upper() != driver.upper()) or pd.isna(stop["duration"]):
            continue
        stops.append(
            {
                "race": event,
                "team": team,
                "driver": code,
                "lap": int(stop["lap"]),
                "duration_seconds": round(stop["duration"].total_seconds(), 3),
                "red_flag": None,
            }
        )
    return stops


def _jolpica_lap_data(year, event, session_type, results, driver):
    """Race lap times from Jolpica: no sectors, tyres or speeds."""
    if session_type not in ("R", "Race"):
        return {"status": False, "data": None, "message": _NO_LIVE_TIMING}
    drivers = _jolpica_drivers(results)
    laps = _jolpica("lap_times", year, event)
    if laps.empty:
        return {"status": False, "data": None, "message": f"No lap times found for {event} {year}"}
    pits = _jolpica("pit_stops", year, event)
    pit_in = {(d, int(n)) for d, n in zip(pits.get("driverId", []), pits.get("lap", []))}

    laps_list = []
    for _, lap in laps.iterrows():
        code, team = drivers.get(lap["driverId"], (lap["driverId"], ""))
        if driver and code.upper() != driver.upper():
            continue
        n = int(lap["number"])
        is_pit_in_lap = (lap["driverId"], n) in pit_in
        is_pit_out_lap = (lap["driverId"], n - 1) in pit_in
        laps_list.append(
            {
                "driver": code,
                "team": team,
                "lap_number": n,
                "lap_time": _format_timedelta(lap["time"]),
                "is_accurate": not (is_pit_in_lap or is_pit_out_lap),
                "is_pit_in_lap": is_pit_in_lap,
                "is_pit_out_lap": is_pit_out_lap,
                "sector_1_time": "",
                "sector_2_time": "",
                "sector_3_time": "",
                "compound": "",
                "tyre_life": "",
                "is_personal_best": False,
                "position": _safe_int(lap["position"]),
            }
        )
    return {
        "status": True,
        "data": laps_list,
        "message": "Race lap times from Jolpica (F1 live timing unavailable: no sectors, tyres or speeds)",
    }


def get_pit_stops(request_data):
    """Get pit stops for a race or full season.

    Durations are pit-lane time (PitIn → PitOut), not stationary time, which
    FastF1 does not provide. Red-flag tyre changes are listed with
    ``red_flag: True`` and left out of team averages. Races without F1 live
    timing use Jolpica's pit-lane times, where ``red_flag`` is ``None``
    (unknown) and the stop counts toward team averages.
    """
    try:
        params = request_data.get("params", {})
        year = int(params.get("year", _CURRENT_YEAR))
        event = params.get("event")
        driver = params.get("driver")

        if event:
            event = _validate_event(year, event)
            race_names = [event]
        else:
            race_names = _get_completed_races(year)

        all_pits = []
        sources = set()
        for race_name in race_names:
            try:
                session = _load_session_cached(year, race_name, laps_only=True)
                laps = _session_laps(session).copy()
                if laps.empty:
                    all_pits.extend(_jolpica_pit_stops(year, race_name, session.results, driver))
                    sources.add("jolpica")
                    continue
                sources.add("fastf1")

                for drv in laps["Driver"].unique():
                    if driver and drv.upper() != driver.upper():
                        continue
                    dl = laps[laps["Driver"] == drv].sort_values("LapNumber")
                    team = dl["Team"].iloc[0] if not dl.empty else ""

                    # A stop is a pit entry on lap N followed by a pit exit on
                    # lap N+1. A pit entry with no exit is a retirement.
                    pit_in_laps = dl[dl["PitInTime"].notna()]
                    for _, pit_lap in pit_in_laps.iterrows():
                        pit_in_time = pit_lap["PitInTime"]
                        lap_num = pit_lap["LapNumber"]
                        next_lap = dl[dl["LapNumber"] == lap_num + 1]
                        if not next_lap.empty and pd.notna(
                            next_lap.iloc[0]["PitOutTime"]
                        ):
                            pit_out_time = next_lap.iloc[0]["PitOutTime"]
                            duration = (pit_out_time - pit_in_time).total_seconds()
                            # TrackStatus "5" = red flag: the car waited in the
                            # pit lane, so its pit-lane time is not a stop time.
                            red_flag = "5" in str(pit_lap.get("TrackStatus", ""))
                            all_pits.append(
                                {
                                    "race": race_name,
                                    "team": team,
                                    "driver": drv,
                                    "lap": int(lap_num),
                                    "duration_seconds": round(duration, 3),
                                    "red_flag": red_flag,
                                }
                            )
            except _replay.ReplayFailure:
                raise
            except Exception:
                continue

        # Sort by duration
        all_pits.sort(key=lambda x: x["duration_seconds"])

        # Compute team averages
        team_stats = {}
        for p in all_pits:
            if p["red_flag"]:
                continue
            t = p["team"]
            if t not in team_stats:
                team_stats[t] = {
                    "durations": [],
                    "best": float("inf"),
                    "best_detail": None,
                }
            team_stats[t]["durations"].append(p["duration_seconds"])
            if p["duration_seconds"] < team_stats[t]["best"]:
                team_stats[t]["best"] = p["duration_seconds"]
                team_stats[t]["best_detail"] = p

        team_summary = []
        for t, stats in sorted(
            team_stats.items(),
            key=lambda x: sum(x[1]["durations"]) / len(x[1]["durations"]),
        ):
            avg = sum(stats["durations"]) / len(stats["durations"])
            team_summary.append(
                {
                    "team": t,
                    "average_seconds": round(avg, 3),
                    "best_seconds": round(stats["best"], 3),
                    "total_stops": len(stats["durations"]),
                }
            )

        return {
            "status": True,
            "data": {
                "pit_stops": all_pits,
                "team_summary": team_summary,
                "total_stops": len(all_pits),
                "duration_type": "pit_lane_time",
                "source": "+".join(sorted(sources)),
            },
            "message": f"Pit stop data for {year}"
            + (f" {event}" if event else " (full season)")
            + " retrieved successfully",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting pit stop data",
        }


def get_speed_data(request_data):
    """Get speed trap and intermediate speed data for a race or full season."""
    try:
        params = request_data.get("params", {})
        year = int(params.get("year", _CURRENT_YEAR))
        event = params.get("event")
        driver = params.get("driver")

        if event:
            event = _validate_event(year, event)
            race_names = [event]
        else:
            race_names = _get_completed_races(year)

        speed_cols = {
            "SpeedST": "speed_trap",
            "SpeedFL": "finish_line",
            "SpeedI1": "intermediate_1",
            "SpeedI2": "intermediate_2",
        }
        all_speeds = []
        had_laps = False

        for race_name in race_names:
            try:
                session = _load_session_cached(year, race_name, laps_only=True)
                laps = _session_laps(session).copy()
                had_laps = had_laps or not laps.empty

                if driver:
                    laps = laps[laps["Driver"].str.upper() == driver.upper()]

                for col, label in speed_cols.items():
                    if col not in laps.columns:
                        continue
                    valid = laps[laps[col].notna() & (laps[col] > 0)]
                    if valid.empty:
                        continue
                    idx = valid[col].idxmax()
                    row = valid.loc[idx]
                    all_speeds.append(
                        {
                            "race": race_name,
                            "driver": row["Driver"],
                            "team": row["Team"],
                            "speed_kmh": float(row[col]),
                            "trap": label,
                            "lap": int(row["LapNumber"]),
                        }
                    )
            except _replay.ReplayFailure:
                raise
            except Exception:
                continue

        if race_names and not had_laps:
            return {"status": False, "data": None, "message": _NO_LIVE_TIMING}

        all_speeds.sort(key=lambda x: x["speed_kmh"], reverse=True)

        # Team top speed summary (speed trap only)
        team_speeds = {}
        for s in all_speeds:
            if s["trap"] != "speed_trap":
                continue
            t = s["team"]
            if t not in team_speeds:
                team_speeds[t] = []
            team_speeds[t].append(s["speed_kmh"])

        team_summary = []
        for t, speeds in sorted(
            team_speeds.items(), key=lambda x: max(x[1]), reverse=True
        ):
            team_summary.append(
                {
                    "team": t,
                    "max_speed_kmh": max(speeds),
                    "avg_speed_kmh": round(sum(speeds) / len(speeds), 1),
                    "readings": len(speeds),
                }
            )

        return {
            "status": True,
            "data": {"top_speeds": all_speeds[:50], "team_summary": team_summary},
            "message": f"Speed data for {year}"
            + (f" {event}" if event else " (full season)")
            + " retrieved successfully",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting speed data",
        }


def get_championship_standings(request_data):
    """Get driver and constructor championship standings by aggregating all race results.

    ``round`` (optional) limits the totals to races and sprints up to and
    including that round number.
    """
    try:
        params = request_data.get("params", {})
        year = int(params.get("year", _CURRENT_YEAR))
        after_round = params.get("round")
        if after_round is not None:
            try:
                after_round = int(after_round)
            except (TypeError, ValueError):
                return {
                    "status": False,
                    "data": None,
                    "message": f"Invalid round '{after_round}': expected a round number such as 5",
                }

        races = _season_results("race_results", year)
        sprints = _season_results("sprint_results", year)
        if after_round is not None:
            races = races[races["round"] <= after_round]
            sprints = sprints[sprints["round"] <= after_round]
        races_counted = races["round"].nunique()

        driver_points = {}
        driver_info = {}
        team_points = {}

        for rows, is_sprint in ((races, False), (sprints, True)):
            for _, row in rows.iterrows():
                drv = row["driverCode"] if pd.notna(row["driverCode"]) else row["driverId"]
                pts = float(row["points"]) if pd.notna(row["points"]) else 0
                team = row["constructorName"]

                info = driver_info.setdefault(
                    drv,
                    {
                        "full_name": f"{row['givenName']} {row['familyName']}",
                        "team": team,
                        "sprint_points": 0,
                        "wins": 0,
                        "podiums": 0,
                        "races": 0,
                    },
                )
                driver_points[drv] = driver_points.get(drv, 0) + pts
                team_points[team] = team_points.get(team, 0) + pts
                if is_sprint:
                    info["sprint_points"] += pts
                    continue
                info["races"] += 1
                if row["position"] == 1:
                    info["wins"] += 1
                if row["position"] <= 3:
                    info["podiums"] += 1

        # Sort drivers by points
        driver_standings = []
        for i, (drv, pts) in enumerate(
            sorted(driver_points.items(), key=lambda x: x[1], reverse=True), 1
        ):
            info = driver_info[drv]
            driver_standings.append(
                {
                    "position": i,
                    "driver_code": drv,
                    "full_name": info["full_name"],
                    "team": info["team"],
                    "points": pts,
                    "sprint_points": info["sprint_points"],
                    "wins": info["wins"],
                    "podiums": info["podiums"],
                    "races": info["races"],
                }
            )

        # Sort constructors by points
        constructor_standings = []
        for i, (team, pts) in enumerate(
            sorted(team_points.items(), key=lambda x: x[1], reverse=True), 1
        ):
            constructor_standings.append({"position": i, "team": team, "points": pts})

        return {
            "status": True,
            "data": {
                "driver_standings": driver_standings,
                "constructor_standings": constructor_standings,
                "races_counted": races_counted,
                "after_round": after_round,
            },
            "message": f"Championship standings for {year}"
            + (f" after round {after_round}" if after_round is not None else "")
            + f" ({races_counted} races)",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting championship standings",
        }


def get_season_stats(request_data):
    """Get aggregated season stats: fastest laps, top speeds, points, wins per driver/team."""
    try:
        params = request_data.get("params", {})
        year = int(params.get("year", _CURRENT_YEAR))

        rounds = _race_rounds(year)
        races = _result_rows("race_results", year, rounds)

        driver_stats = {}
        team_fastest_laps = {}

        for round_number, results in races.groupby("round"):
            try:
                race_name = rounds[round_number]
                laps = _race_laps(year, race_name)

                # Results-based stats
                for _, row in results.iterrows():
                    drv = row.get("Abbreviation", "")
                    team = row.get("TeamName", "")
                    pts = (
                        float(row.get("Points", 0))
                        if pd.notna(row.get("Points"))
                        else 0
                    )
                    pos = (
                        int(row.get("Position", 99))
                        if pd.notna(row.get("Position"))
                        else 99
                    )
                    grid = (
                        int(row.get("GridPosition", 99))
                        if pd.notna(row.get("GridPosition"))
                        else 99
                    )

                    if drv not in driver_stats:
                        driver_stats[drv] = {
                            "driver_code": drv,
                            "full_name": row.get("FullName", ""),
                            "team": team,
                            "points": 0,
                            "sprint_points": 0,
                            "wins": 0,
                            "podiums": 0,
                            "poles": 0,
                            "dnfs": 0,
                            "races": 0,
                            "best_finish": 99,
                            "fastest_lap_time": None,
                            "fastest_lap_race": "",
                            "top_speed_kmh": 0,
                            "top_speed_race": "",
                            "positions_gained": 0,
                        }

                    ds = driver_stats[drv]
                    ds["points"] += pts
                    ds["races"] += 1
                    if pos == 1:
                        ds["wins"] += 1
                    if pos <= 3:
                        ds["podiums"] += 1
                    if grid == 1:
                        ds["poles"] += 1
                    if _is_dnf(row.get("Status", "")):
                        ds["dnfs"] += 1
                    if pos < ds["best_finish"]:
                        ds["best_finish"] = pos
                    ds["positions_gained"] += grid - pos

                # Lap-based stats (fastest laps, top speeds)
                valid_laps = laps[laps["LapTime"].notna() & laps["IsAccurate"]]
                if not valid_laps.empty:
                    # Race fastest lap
                    fastest_idx = valid_laps["LapTime"].idxmin()
                    fl = valid_laps.loc[fastest_idx]
                    fl_team = fl["Team"]
                    if fl_team not in team_fastest_laps:
                        team_fastest_laps[fl_team] = 0
                    team_fastest_laps[fl_team] += 1

                    # Per-driver fastest lap
                    for drv in valid_laps["Driver"].unique():
                        drv_laps = valid_laps[valid_laps["Driver"] == drv]
                        best_lap = drv_laps["LapTime"].min()
                        if drv in driver_stats:
                            if (
                                driver_stats[drv]["fastest_lap_time"] is None
                                or best_lap < driver_stats[drv]["fastest_lap_time"]
                            ):
                                driver_stats[drv]["fastest_lap_time"] = best_lap
                                driver_stats[drv]["fastest_lap_race"] = race_name

                # Speed trap data
                if "SpeedST" in laps.columns:
                    for drv in laps["Driver"].unique():
                        drv_laps = laps[
                            (laps["Driver"] == drv)
                            & (laps["SpeedST"].notna())
                            & (laps["SpeedST"] > 0)
                        ]
                        if not drv_laps.empty:
                            max_speed = drv_laps["SpeedST"].max()
                            if (
                                drv in driver_stats
                                and max_speed > driver_stats[drv]["top_speed_kmh"]
                            ):
                                driver_stats[drv]["top_speed_kmh"] = float(max_speed)
                                driver_stats[drv]["top_speed_race"] = race_name

            except _replay.ReplayFailure:
                raise
            except Exception:
                continue

        for _, row in _result_rows("sprint_results", year, rounds).iterrows():
            if row["Abbreviation"] in driver_stats:
                pts = float(row["Points"]) if pd.notna(row["Points"]) else 0
                driver_stats[row["Abbreviation"]]["points"] += pts
                driver_stats[row["Abbreviation"]]["sprint_points"] += pts

        # Format output
        driver_list = []
        for drv, ds in sorted(
            driver_stats.items(), key=lambda x: x[1]["points"], reverse=True
        ):
            entry = dict(ds)
            entry["fastest_lap_time"] = _format_timedelta(entry["fastest_lap_time"])
            entry["top_speed_kmh"] = round(entry["top_speed_kmh"], 1)
            entry["avg_positions_gained"] = round(
                entry["positions_gained"] / max(entry["races"], 1), 1
            )
            del entry["positions_gained"]
            driver_list.append(entry)

        team_fl_list = [
            {"team": t, "fastest_laps": c}
            for t, c in sorted(
                team_fastest_laps.items(), key=lambda x: x[1], reverse=True
            )
        ]

        return {
            "status": True,
            "data": {
                "drivers": driver_list,
                "team_fastest_laps": team_fl_list,
                "races_counted": races["round"].nunique(),
            },
            "message": f"Season stats for {year} ({races['round'].nunique()} races)",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting season stats",
        }


def get_team_comparison(request_data):
    """Compare two teams head-to-head: qualifying, race pace, sectors, points."""
    try:
        params = request_data.get("params", {})
        year = int(params.get("year", _CURRENT_YEAR))
        team1 = params.get("team1", "")
        team2 = params.get("team2", "")
        event = params.get("event")

        if event:
            event = _validate_event(year, event)
        rounds = _race_rounds(year, event)
        races = _result_rows("race_results", year, rounds)

        def _match_team(team_name, query):
            return query.lower() in team_name.lower()

        t1_stats = {
            "points": 0,
            "sprint_points": 0,
            "wins": 0,
            "podiums": 0,
            "poles": 0,
            "best_quali": 99,
            "best_race": 99,
            "sector1_times": [],
            "sector2_times": [],
            "sector3_times": [],
            "race_paces": [],
            "team_name": "",
            "drivers": set(),
            "quali_positions": [],
            "race_positions": [],
        }
        t2_stats = {
            "points": 0,
            "sprint_points": 0,
            "wins": 0,
            "podiums": 0,
            "poles": 0,
            "best_quali": 99,
            "best_race": 99,
            "sector1_times": [],
            "sector2_times": [],
            "sector3_times": [],
            "race_paces": [],
            "team_name": "",
            "drivers": set(),
            "quali_positions": [],
            "race_positions": [],
        }
        per_race = []

        for round_number, results in races.groupby("round"):
            try:
                race_name = rounds[round_number]
                laps = _race_laps(year, race_name)

                race_entry = {"race": race_name, "team1": {}, "team2": {}}
                for stats, query in [(t1_stats, team1), (t2_stats, team2)]:
                    team_key = "team1" if query == team1 else "team2"
                    team_results = results[
                        results["TeamName"].apply(lambda x: _match_team(x, query))
                    ]
                    if team_results.empty:
                        continue
                    stats["team_name"] = team_results.iloc[0].get("TeamName", "")

                    race_pts = 0
                    best_pos = 99
                    best_grid = 99
                    for _, row in team_results.iterrows():
                        drv = row.get("Abbreviation", "")
                        stats["drivers"].add(drv)
                        pts = (
                            float(row.get("Points", 0))
                            if pd.notna(row.get("Points"))
                            else 0
                        )
                        pos = (
                            int(row.get("Position", 99))
                            if pd.notna(row.get("Position"))
                            else 99
                        )
                        grid = (
                            int(row.get("GridPosition", 99))
                            if pd.notna(row.get("GridPosition"))
                            else 99
                        )

                        race_pts += pts
                        stats["points"] += pts
                        if pos == 1:
                            stats["wins"] += 1
                        if pos <= 3:
                            stats["podiums"] += 1
                        if grid == 1:
                            stats["poles"] += 1
                        if grid < best_grid:
                            best_grid = grid
                        if pos < best_pos:
                            best_pos = pos
                        if grid < stats["best_quali"]:
                            stats["best_quali"] = grid
                        if pos < stats["best_race"]:
                            stats["best_race"] = pos
                        stats["quali_positions"].append(grid)
                        stats["race_positions"].append(pos)

                    race_entry[team_key] = {
                        "points": race_pts,
                        "best_finish": best_pos,
                        "best_grid": best_grid,
                    }

                    # Sector and pace analysis from laps
                    team_laps = laps[
                        laps["Team"].str.contains(query, case=False, regex=False, na=False)
                    ]
                    accurate = team_laps[
                        team_laps["LapTime"].notna() & team_laps["IsAccurate"]
                    ]
                    if not accurate.empty:
                        avg_pace = accurate["LapTime"].mean().total_seconds()
                        stats["race_paces"].append(avg_pace)
                        race_entry[team_key]["avg_pace"] = round(avg_pace, 3)

                        for col, key in [
                            ("Sector1Time", "sector1_times"),
                            ("Sector2Time", "sector2_times"),
                            ("Sector3Time", "sector3_times"),
                        ]:
                            valid = accurate[col].dropna()
                            if not valid.empty:
                                avg_s = valid.mean().total_seconds()
                                stats[key].append(avg_s)

                per_race.append(race_entry)

            except _replay.ReplayFailure:
                raise
            except Exception:
                continue

        for _, row in _result_rows("sprint_results", year, rounds).iterrows():
            for stats, query in [(t1_stats, team1), (t2_stats, team2)]:
                if _match_team(row["TeamName"], query):
                    pts = float(row["Points"]) if pd.notna(row["Points"]) else 0
                    stats["points"] += pts
                    stats["sprint_points"] += pts

        def _build_summary(stats):
            avg_quali = (
                round(sum(stats["quali_positions"]) / len(stats["quali_positions"]), 1)
                if stats["quali_positions"]
                else None
            )
            avg_race = (
                round(sum(stats["race_positions"]) / len(stats["race_positions"]), 1)
                if stats["race_positions"]
                else None
            )
            avg_pace = (
                round(sum(stats["race_paces"]) / len(stats["race_paces"]), 3)
                if stats["race_paces"]
                else None
            )
            return {
                "team": stats["team_name"],
                "drivers": sorted(stats["drivers"]),
                "points": stats["points"],
                "sprint_points": stats["sprint_points"],
                "wins": stats["wins"],
                "podiums": stats["podiums"],
                "poles": stats["poles"],
                "best_qualifying": stats["best_quali"]
                if stats["best_quali"] < 99
                else None,
                "best_finish": stats["best_race"] if stats["best_race"] < 99 else None,
                "avg_qualifying_position": avg_quali,
                "avg_race_position": avg_race,
                "avg_race_pace_seconds": avg_pace,
                "avg_sector1": round(
                    sum(stats["sector1_times"]) / len(stats["sector1_times"]), 3
                )
                if stats["sector1_times"]
                else None,
                "avg_sector2": round(
                    sum(stats["sector2_times"]) / len(stats["sector2_times"]), 3
                )
                if stats["sector2_times"]
                else None,
                "avg_sector3": round(
                    sum(stats["sector3_times"]) / len(stats["sector3_times"]), 3
                )
                if stats["sector3_times"]
                else None,
            }

        return {
            "status": True,
            "data": {
                "team1": _build_summary(t1_stats),
                "team2": _build_summary(t2_stats),
                "per_race": per_race,
                "races_compared": races["round"].nunique(),
            },
            "message": f"Team comparison for {year}"
            + (f" {event}" if event else " (full season)"),
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error comparing teams",
        }


def _driver_code(results, query):
    """The code of the driver a query (code or name) means, or None.

    An exact code wins: "VER" is Verstappen, though "Oliver Bearman" contains it.
    """
    query = query.strip().lower()
    match = results[results["Abbreviation"].str.lower() == query]
    if match.empty:
        match = results[results["FullName"].str.lower().str.contains(query, regex=False)]
    return None if match.empty else match.iloc[0]["Abbreviation"]


def get_driver_comparison(request_data):
    """Compare any two drivers head-to-head: qualifying H2H, race H2H, pace delta."""
    try:
        params = request_data.get("params", {})
        year = int(params.get("year", _CURRENT_YEAR))
        driver1 = params.get("driver1", "")
        driver2 = params.get("driver2", "")
        event = params.get("event")

        if not driver1 or not driver2:
            return {
                "status": False,
                "data": None,
                "message": "Both driver1 and driver2 are required.",
            }

        if event:
            event = _validate_event(year, event)
        rounds = _race_rounds(year, event)
        # Name the drivers from the whole season, so a driver who missed the
        # requested race is not taken for another whose name contains the query.
        season_rows = _result_rows("race_results", year)
        codes = [_driver_code(season_rows, driver1), _driver_code(season_rows, driver2)]
        races = season_rows[season_rows["round"].isin(list(rounds))]
        if event:
            entered = set(races["Abbreviation"])
            pairs = zip((driver1, driver2), codes)
            absent = [f"{query} ({code})" for query, code in pairs if code and code not in entered]
            if absent:
                return {
                    "status": False,
                    "data": None,
                    "message": f"{' and '.join(absent)} did not take part in the {year} {event}.",
                }

        # Collect per-race data for both drivers
        driver_stats = {}  # driver_code -> accumulated stats
        h2h_quali = {}  # driver_code -> count of quali wins
        h2h_race = {}  # driver_code -> count of race wins
        per_race = []

        for round_number, results in races.groupby("round"):
            race_name = rounds[round_number]
            try:
                rows = [results[results["Abbreviation"] == code] for code in codes]
                if any(row.empty for row in rows):
                    continue
                laps = _race_laps(year, race_name)

                drivers = []
                for row in [row.iloc[0] for row in rows]:
                    drv = row.get("Abbreviation", "")
                    pos = (
                        int(row.get("Position", 99))
                        if pd.notna(row.get("Position"))
                        else 99
                    )
                    grid = (
                        int(row.get("GridPosition", 99))
                        if pd.notna(row.get("GridPosition"))
                        else 99
                    )
                    pts = (
                        float(row.get("Points", 0))
                        if pd.notna(row.get("Points"))
                        else 0
                    )

                    if drv not in driver_stats:
                        driver_stats[drv] = {
                            "driver_code": drv,
                            "full_name": row.get("FullName", ""),
                            "team": row.get("TeamName", ""),
                            "points": 0,
                            "sprint_points": 0,
                            "wins": 0,
                            "podiums": 0,
                            "races": 0,
                            "dnfs": 0,
                            "quali_positions": [],
                            "race_positions": [],
                            "race_paces": [],
                            "fastest_laps": [],
                        }
                        h2h_quali[drv] = 0
                        h2h_race[drv] = 0

                    ds = driver_stats[drv]

                    # Pace from laps
                    drv_laps = laps[
                        (laps["Driver"] == drv)
                        & laps["LapTime"].notna()
                        & laps["IsAccurate"]
                    ]
                    avg_pace = (
                        drv_laps["LapTime"].mean().total_seconds()
                        if not drv_laps.empty
                        else None
                    )
                    fastest = drv_laps["LapTime"].min() if not drv_laps.empty else None

                    if avg_pace:
                        ds["race_paces"].append(avg_pace)
                    if fastest:
                        ds["fastest_laps"].append(fastest)

                    drivers.append(
                        {
                            "code": drv,
                            "grid": grid,
                            "pos": pos,
                            "pts": pts,
                            "avg_pace": avg_pace,
                        }
                    )

                # H2H for this race — sort by driver code for consistent ordering
                if len(drivers) >= 2:
                    drivers.sort(key=lambda x: x["code"])
                    d1, d2 = drivers[0], drivers[1]
                    # Qualifying H2H
                    if d1["grid"] < d2["grid"]:
                        h2h_quali[d1["code"]] += 1
                    elif d2["grid"] < d1["grid"]:
                        h2h_quali[d2["code"]] += 1

                    # Race H2H
                    if d1["pos"] < d2["pos"]:
                        h2h_race[d1["code"]] += 1
                    elif d2["pos"] < d1["pos"]:
                        h2h_race[d2["code"]] += 1

                    pace_gap = None
                    if d1["avg_pace"] and d2["avg_pace"]:
                        pace_gap = round(d1["avg_pace"] - d2["avg_pace"], 3)

                    quali_gap = d1["grid"] - d2["grid"]

                    per_race.append(
                        {
                            "race": race_name,
                            "drivers": [
                                {
                                    "driver": d1["code"],
                                    "grid": d1["grid"],
                                    "position": d1["pos"],
                                    "points": d1["pts"],
                                    "avg_race_pace_seconds": d1["avg_pace"],
                                },
                                {
                                    "driver": d2["code"],
                                    "grid": d2["grid"],
                                    "position": d2["pos"],
                                    "points": d2["pts"],
                                    "avg_race_pace_seconds": d2["avg_pace"],
                                },
                            ],
                            "qualifying_gap": quali_gap,
                            "pace_gap_seconds": pace_gap,
                        }
                    )

            except _replay.ReplayFailure:
                raise
            except Exception as exc:
                per_race.append({"race": race_name, "error": str(exc)})
                continue

        if not driver_stats:
            # Help the agent by listing available drivers
            abbrevs = sorted(races["Abbreviation"].unique())
            return {
                "status": False,
                "data": None,
                "message": f"No data found for '{driver1}' vs '{driver2}' in {year}. "
                f"Available drivers: {', '.join(abbrevs)}",
            }

        # Points and wins are a driver's own season. Only the races both drove were added up here, so
        # Leclerc had 340 points for 2024 beside Sainz, who missed one race, and 356 in the standings.
        for _, row in races[races["Abbreviation"].isin(list(driver_stats))].iterrows():
            ds = driver_stats[row["Abbreviation"]]
            pos = int(row["Position"]) if pd.notna(row["Position"]) else 99
            ds["points"] += float(row["Points"]) if pd.notna(row["Points"]) else 0
            ds["races"] += 1
            ds["wins"] += pos == 1
            ds["podiums"] += pos <= 3
            ds["dnfs"] += bool(_is_dnf(row.get("Status", "")))
            ds["quali_positions"].append(int(row["GridPosition"]) if pd.notna(row["GridPosition"]) else 99)
            ds["race_positions"].append(pos)

        for _, row in _result_rows("sprint_results", year, rounds).iterrows():
            if row["Abbreviation"] in driver_stats:
                pts = float(row["Points"]) if pd.notna(row["Points"]) else 0
                driver_stats[row["Abbreviation"]]["points"] += pts
                driver_stats[row["Abbreviation"]]["sprint_points"] += pts

        # Build driver summaries
        driver_summaries = []
        for drv, ds in sorted(
            driver_stats.items(), key=lambda x: x[1]["points"], reverse=True
        ):
            avg_quali = (
                round(sum(ds["quali_positions"]) / len(ds["quali_positions"]), 2)
                if ds["quali_positions"]
                else None
            )
            avg_race = (
                round(sum(ds["race_positions"]) / len(ds["race_positions"]), 2)
                if ds["race_positions"]
                else None
            )
            avg_pace = (
                round(sum(ds["race_paces"]) / len(ds["race_paces"]), 3)
                if ds["race_paces"]
                else None
            )
            best_lap = min(ds["fastest_laps"]) if ds["fastest_laps"] else None

            driver_summaries.append(
                {
                    "driver_code": ds["driver_code"],
                    "full_name": ds["full_name"],
                    "team": ds["team"],
                    "points": ds["points"],
                    "sprint_points": ds["sprint_points"],
                    "wins": ds["wins"],
                    "podiums": ds["podiums"],
                    "races": ds["races"],
                    "dnfs": ds["dnfs"],
                    "avg_qualifying_position": avg_quali,
                    "avg_race_position": avg_race,
                    "avg_race_pace_seconds": avg_pace,
                    "fastest_lap": _format_timedelta(best_lap),
                    "qualifying_h2h": h2h_quali.get(drv, 0),
                    "race_h2h": h2h_race.get(drv, 0),
                }
            )

        return {
            "status": True,
            "data": {
                "drivers": driver_summaries,
                "per_race": per_race,
                "races_compared": len(per_race),
                **({} if event else {"note": (
                    "points, wins, podiums, races, dnfs and average positions are each driver's own season. "
                    f"The head-to-heads and the pace cover only the races both drove: {len(per_race)}."
                )}),
            },
            "message": f"Driver comparison: {driver1} vs {driver2} in {year}"
            + (f" {event}" if event else " (full season)"),
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error comparing drivers",
        }


def get_tire_analysis(request_data):
    """Tire strategy and degradation analysis: compound usage, stint lengths, deg rates."""
    try:
        params = request_data.get("params", {})
        year = int(params.get("year", _CURRENT_YEAR))
        event = params.get("event")
        driver = params.get("driver")

        if event:
            event = _validate_event(year, event)
            race_names = [event]
        else:
            race_names = _get_completed_races(year)

        compound_stats = {}  # compound -> {laps, stints, deg data}
        strategy_counts = {}  # strategy string -> count
        driver_stints = []
        had_laps = False

        for race_name in race_names:
            try:
                session = _load_session_cached(year, race_name, laps_only=True)
                laps = _session_laps(session).copy()
                had_laps = had_laps or not laps.empty

                if driver:
                    laps = laps[laps["Driver"].str.upper() == driver.upper()]

                for drv in laps["Driver"].unique():
                    dl = laps[laps["Driver"] == drv].sort_values("LapNumber")
                    team = dl["Team"].iloc[0] if not dl.empty else ""

                    # Identify stints by compound changes or pit stops
                    stints = []
                    current_stint = None
                    for _, lap in dl.iterrows():
                        compound = lap.get("Compound", "")
                        tyre_life = lap.get("TyreLife", 0)
                        lap_time = lap.get("LapTime")
                        lap_num = lap.get("LapNumber", 0)

                        if not compound or pd.isna(compound):
                            continue

                        tyre_life = int(tyre_life) if pd.notna(tyre_life) else 0

                        # New stint if compound changed or tyre_life reset
                        if (
                            current_stint is None
                            or compound != current_stint["compound"]
                            or (tyre_life == 1 and current_stint["laps"] > 0)
                        ):
                            if current_stint:
                                stints.append(current_stint)
                            current_stint = {
                                "compound": compound,
                                "start_lap": int(lap_num),
                                "laps": 0,
                                "lap_times": [],
                            }

                        current_stint["laps"] += 1
                        if pd.notna(lap_time) and lap.get("IsAccurate", False):
                            current_stint["lap_times"].append(lap_time.total_seconds())

                    if current_stint:
                        stints.append(current_stint)

                    # Build strategy string
                    strategy = "-".join(s["compound"] for s in stints) if stints else ""
                    if strategy:
                        strategy_counts[strategy] = strategy_counts.get(strategy, 0) + 1

                    # Record stint data
                    for stint in stints:
                        compound = stint["compound"]
                        if compound not in compound_stats:
                            compound_stats[compound] = {
                                "total_laps": 0,
                                "stint_count": 0,
                                "stint_lengths": [],
                                "deg_rates": [],
                            }
                        cs = compound_stats[compound]
                        cs["total_laps"] += stint["laps"]
                        cs["stint_count"] += 1
                        cs["stint_lengths"].append(stint["laps"])

                        # Degradation: linear fit of lap times over the stint
                        times = stint["lap_times"]
                        if len(times) >= 5:
                            # Simple degradation: (last 3 avg - first 3 avg) / stint length
                            first_avg = sum(times[:3]) / 3
                            last_avg = sum(times[-3:]) / 3
                            deg_per_lap = (last_avg - first_avg) / max(
                                len(times) - 1, 1
                            )
                            cs["deg_rates"].append(deg_per_lap)

                        driver_stints.append(
                            {
                                "race": race_name,
                                "driver": drv,
                                "team": team,
                                "compound": compound,
                                "stint_length": stint["laps"],
                                "start_lap": stint["start_lap"],
                                "avg_pace": round(sum(times) / len(times), 3)
                                if times
                                else None,
                                "deg_per_lap": round(
                                    (sum(times[-3:]) / 3 - sum(times[:3]) / 3)
                                    / max(len(times) - 1, 1),
                                    3,
                                )
                                if len(times) >= 5
                                else None,
                            }
                        )

            except _replay.ReplayFailure:
                raise
            except Exception:
                continue

        if race_names and not had_laps:
            return {"status": False, "data": None, "message": _NO_LIVE_TIMING}

        # Build compound summary
        compound_summary = []
        for compound, cs in sorted(
            compound_stats.items(), key=lambda x: x[1]["total_laps"], reverse=True
        ):
            avg_stint = (
                round(sum(cs["stint_lengths"]) / len(cs["stint_lengths"]), 1)
                if cs["stint_lengths"]
                else 0
            )
            avg_deg = (
                round(sum(cs["deg_rates"]) / len(cs["deg_rates"]), 3)
                if cs["deg_rates"]
                else None
            )
            compound_summary.append(
                {
                    "compound": compound,
                    "total_laps": cs["total_laps"],
                    "stint_count": cs["stint_count"],
                    "avg_stint_length": avg_stint,
                    "max_stint_length": max(cs["stint_lengths"])
                    if cs["stint_lengths"]
                    else 0,
                    "min_stint_length": min(cs["stint_lengths"])
                    if cs["stint_lengths"]
                    else 0,
                    "avg_degradation_per_lap": avg_deg,
                }
            )

        # Top strategies
        top_strategies = [
            {"strategy": s, "count": c}
            for s, c in sorted(
                strategy_counts.items(), key=lambda x: x[1], reverse=True
            )
        ][:10]

        return {
            "status": True,
            "data": {
                "compound_summary": compound_summary,
                "top_strategies": top_strategies,
                "stints": driver_stints,
                "total_stints": len(driver_stints),
            },
            "message": f"Tire analysis for {year}"
            + (f" {event}" if event else " (full season)")
            + (f" driver {driver}" if driver else "")
            + " retrieved successfully",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting tire analysis",
        }


def get_race_results(request_data):
    try:
        params = request_data.get("params", {})

        year = int(params.get("year", 2023))
        event = params.get("event", "Monza")

        event = _validate_event(year, event)
        session = _load_session_cached(year, event, laps_only=True)

        results = session.results

        # FastF1's live-timing results have no FastestLapTime column (only the
        # old Ergast backend did), so derive each driver's best lap from laps.
        if "FastestLapTime" not in results.columns:
            results = results.copy()
            laps = _session_laps(session)
            timed = laps[laps["LapTime"].notna()]
            if "Deleted" in timed.columns:
                timed = timed[timed["Deleted"] != True]  # noqa: E712
            best = timed.groupby("Driver")["LapTime"].min()
            # pandas 3 cannot map through an empty timedelta Series.
            if best.empty:
                results["FastestLapTime"] = pd.Series(pd.NaT, index=results.index, dtype="timedelta64[ns]")
            else:
                results["FastestLapTime"] = pd.to_timedelta(results["Abbreviation"].map(best))

        # Find who set the fastest lap (lowest FastestLapTime)
        fastest_lap_driver = None
        if "FastestLapTime" in results.columns:
            valid_times = results[
                results["FastestLapTime"].notna()
                & (results["FastestLapTime"] > pd.Timedelta(0))
            ]
            if not valid_times.empty:
                fastest_idx = valid_times["FastestLapTime"].idxmin()
                fastest_lap_driver = results.loc[fastest_idx, "Abbreviation"]

        results_list = []
        for _, result in results.iterrows():
            driver_abbr = result.get("Abbreviation", "")
            result_data = {
                "position": _safe_int(result.get("Position")),
                "driver_number": result.get("DriverNumber", ""),
                "driver": driver_abbr,
                "full_name": result.get("FullName", ""),
                "team": result.get("TeamName", ""),
                "grid_position": _safe_int(result.get("GridPosition")),
                "status": result.get("Status", ""),
                "points": _safe_int(result.get("Points")),
                "time": _format_timedelta(result.get("Time")),
                "fastest_lap": driver_abbr == fastest_lap_driver,
                "fastest_lap_time": _format_timedelta(result.get("FastestLapTime")),
            }
            results_list.append(result_data)

        return {
            "status": True,
            "data": results_list,
            "message": f"Race results for {event} {year} retrieved successfully",
        }

    except _replay.ReplayFailure as e:
        return _replay_failure(e)
    except Exception as e:
        return {
            "status": False,
            "data": f"Error: {str(e)}",
            "message": "Error getting race results",
        }
