"""NFLverse-backed NFL data provider.

Prefers ``nflreadpy`` when available and falls back to ``nfl_data_py`` for
compatibility. Returns plain normalized dicts that are wrapped by
``sports_skills._response.wrap`` in the public module.
"""

from __future__ import annotations

import collections
import contextlib
import contextvars
import functools
import inspect
import logging
import queue
import shlex
import subprocess
import sys
import threading
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sports_skills import _replay
from sports_skills._espn_base import espn_team_code
from sports_skills._shaping import ShapingError, parse_limit, shape_rows

logger = logging.getLogger("sports_skills.nfl._nflverse")


# Summary levels accepted by nflreadpy's stat loaders. "week" yields one row per
# game (and carries a `week` column); the rest are season aggregates.
_SUMMARY_LEVELS = ("week", "reg", "post", "reg+post")
_DEFAULT_SUMMARY_LEVEL = "reg"

# ESPN spells two clubs differently from nflverse. Only these two are safe to
# translate: nflverse never uses "LAR" or "WSH" in any season. Relocations
# (OAK/LV, SD/LAC, STL/LA) are deliberately absent — nflverse uses the
# era-correct abbreviation, so mapping them would corrupt historical queries.
_TEAM_ALIASES = {"LAR": "LA", "WSH": "WAS"}


# Columns ``fields`` always keeps, so a trimmed row still says what it describes.
_SCHEDULE_IDENTITY = ("game_id", "week", "away_team", "home_team")
_ROSTER_IDENTITY = ("player_id", "player_name", "team", "position")
_PLAYER_STATS_IDENTITY = ("player_id", "player_name", "position", "team", "week")
_TEAM_STATS_IDENTITY = ("team", "season", "week", "game_id")
_PBP_IDENTITY = ("play_id", "game_id")
_SNAP_COUNTS_IDENTITY = ("pfr_player_id", "player_name", "position", "team", "week")

# Next Gen Stats tables, each with the volume column ``min_attempts`` filters on.
_NEXTGEN_ATTEMPTS = {"passing": "attempts", "rushing": "rush_attempts", "receiving": "targets"}

_SNAP_SIDES = ("offense", "defense", "st")


def _current_season() -> int:
    now = datetime.now()
    return now.year if now.month >= 3 else now.year - 1


def _normalize_team(team: Any) -> str | None:
    """A team's abbreviation or name as nflverse's abbreviation (accepts ESPN's)."""
    if team is None:
        return None
    value, unknown = espn_team_code("football/nfl", team)
    if unknown:
        raise ValueError(unknown["message"])
    return _TEAM_ALIASES.get(value, value)


def _coerce_frame(obj: Any):
    """Return a pandas-like DataFrame from nflverse loaders.

    nflreadpy hands back polars frames whose ``to_pandas()`` needs pandas and
    pyarrow. When either is absent the raised ModuleNotFoundError names only the
    module, which reaches the agent verbatim and says nothing about the extra
    that supplies it.
    """
    if hasattr(obj, "to_pandas"):
        try:
            return obj.to_pandas()
        except ImportError as exc:
            raise ImportError(
                f"Converting the nflverse frame needs {exc.name or 'pandas'}, which this "
                "environment does not have. Install with: pip install sports-skills[nfl]"
            ) from exc
    return obj


def _is_missing(value: Any) -> bool:
    try:
        return bool(value != value)
    except Exception:
        return False


def _clean_scalar(value: Any) -> Any:
    if value is None or _is_missing(value):
        return None
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


def _normalize_value(value: Any) -> Any:
    value = _clean_scalar(value)
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat") and not isinstance(value, str):
        try:
            return value.isoformat()
        except Exception:
            pass
    if isinstance(value, Mapping):
        return {str(k): _normalize_value(v) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_normalize_value(v) for v in value]
    return value


def _records(df) -> list[dict]:
    if df is None:
        return []
    df = _coerce_frame(df)
    if getattr(df, "empty", False):
        return []
    return [_normalize_value(row) for row in df.to_dict(orient="records")]


def _as_id(value: Any) -> str | None:
    """Render an upstream identifier as a plain string.

    Numeric id columns arrive as floats from some backends, so a straight str()
    would yield "401671789.0" and never match the ESPN id it is meant to join to.
    """
    value = _clean_scalar(value)
    if value is None or value == "":
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    return str(value)


def _pick(row: Mapping[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in row and row[key] is not None:
            val = _clean_scalar(row[key])
            if val is not None:
                return val
    return default


class _NflverseUnavailable(Exception):
    """A requested table cannot be served by the installed backend."""


def _guard(fn):
    """Return connector errors as data instead of raising.

    These functions are called by autonomous agents, so a missing optional
    dependency or an upstream failure has to arrive as a readable message rather
    than an unhandled traceback. Such a caller may also fill in every parameter:
    an empty text and week 0, which the NFL doesn't have, are "not given".
    """

    @functools.wraps(fn)
    def wrapper(request_data: dict[str, Any]) -> dict[str, Any]:
        given = request_data.get("params") or {}
        params = {k: v for k, v in given.items() if v != "" and not (k in ("week", "through_week") and str(v) == "0")}
        try:
            return fn({**request_data, "params": params})
        except _replay.ReplayFailure as exc:
            return dict(exc.error)
        except (_NflverseUnavailable, ShapingError) as exc:
            return {"error": True, "message": str(exc)}
        except ImportError as exc:
            return {"error": True, "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 — surface, never crash the agent
            logger.debug("nflverse call failed", exc_info=True)
            return {
                "error": True,
                "message": f"nflverse backend error ({type(exc).__name__}): {exc}",
            }

    return wrapper


def _resolve_summary_level(params: Mapping[str, Any]) -> str:
    """Pick the stat summary level, defaulting to regular-season aggregates.

    An explicit ``week`` filter only exists in the weekly table, so asking for a
    week implies weekly rows.
    """
    requested = params.get("summary_level")
    if requested is None:
        return "week" if params.get("week") is not None else _DEFAULT_SUMMARY_LEVEL
    level = str(requested).strip().lower()
    if level not in _SUMMARY_LEVELS:
        raise _NflverseUnavailable(
            f"Invalid summary_level {requested!r}. Valid values: {', '.join(_SUMMARY_LEVELS)}"
        )
    if params.get("week") is not None and level != "week":
        raise _NflverseUnavailable(
            f"summary_level={level!r} has no week column; omit week or use summary_level='week'"
        )
    return level


def _resolve_season(params: Mapping[str, Any]) -> tuple[int, bool]:
    """Return ``(season, was_explicit)``.

    The distinction matters for the fallback below: an implied season may be
    adjusted, an explicitly requested one never is.
    """
    requested = params.get("season")
    if requested is None:
        return _current_season(), False
    return int(requested), True


def _load_with_season_fallback(loader, season: int, explicit: bool):
    """Load a season, stepping back one year when the default is too new.

    nflverse publishes the upcoming season's schedule months before the derived
    tables (rosters, stats, play-by-play) exist for it, so between March and the
    season opener ``_current_season()`` names a year those tables cannot serve.
    An implied season steps back and reports the substitution; an explicit one
    surfaces the backend's own error instead of quietly answering about a
    different year.
    """
    try:
        return loader(season), season, None
    except Exception as exc:
        if explicit:
            raise
        prior = season - 1
        try:
            frame = loader(prior)
        except Exception:
            raise exc from None
        note = (
            f"season {season} is not in this nflverse table yet; returned {prior}. "
            f"Pass season={season} explicitly to see the upstream error."
        )
        logger.debug("nflverse season %s unavailable; fell back to %s", season, prior)
        return frame, prior, note


def _load_provider():
    # Only a provider that is itself absent falls through. One that is installed
    # but fails on a nested import is reported, not hidden behind the fallback.
    try:
        import nflreadpy as provider  # type: ignore

        return "nflreadpy", provider
    except ImportError as exc:
        if not (isinstance(exc, ModuleNotFoundError) and exc.name == "nflreadpy"):
            raise ImportError(
                f"nflreadpy is installed but failed to import ({type(exc).__name__}: {exc}). "
                "Repair or reinstall it; the nfl_data_py fallback is not used while nflreadpy is broken."
            ) from exc

    try:
        import nfl_data_py as provider  # type: ignore

        return "nfl_data_py", provider
    except ImportError as exc:
        if not (isinstance(exc, ModuleNotFoundError) and exc.name == "nfl_data_py"):
            raise ImportError(
                f"nfl_data_py is installed but failed to import ({type(exc).__name__}: {exc}). "
                "Repair or reinstall it."
            ) from exc
        args = [sys.executable, "-m", "pip", "install", "sports-skills[nfl]"]
        if sys.platform == "win32" and any(c in sys.executable for c in '&%^!|<>"()\r\n'):
            # list2cmdline is not cmd.exe escaping; don't offer a command it would misparse.
            hint = (
                f"Activate the environment of the running interpreter ({sys.executable}) "
                "and install the sports-skills[nfl] extra with its package manager."
            )
        elif sys.platform == "win32":
            hint = f"Install from cmd.exe with: {subprocess.list2cmdline(args)}"
        else:
            hint = f"Install with: {shlex.join(args)}"
        raise ImportError(
            f"NFLverse backend is not installed (neither nflreadpy nor nfl_data_py found). {hint}"
        ) from exc


def _replayable(loader):
    """Route a ``_load_*`` loader through ``SPORTS_SKILLS_REPLAY``.

    The frame is keyed by the loader and its data arguments (season, summary
    level), not by the backend, so a recording made with nflreadpy replays on a
    Python that only has nfl_data_py. The backend is noted in the sidecar.
    """
    signature = inspect.signature(loader)
    name = loader.__name__[len("_load_"):]

    @functools.wraps(loader)
    def wrapper(provider_name: str, provider: Any, *args: Any):
        bound = signature.bind(provider_name, provider, *args)
        key_args = {k: v for k, v in bound.arguments.items() if k not in ("provider_name", "provider")}
        return _replay.frame(
            "nflverse",
            name,
            key_args,
            lambda: loader(provider_name, provider, *args),
            provider=provider_name,
        )

    return wrapper


@_replayable
def _load_schedules(provider_name: str, provider: Any, season: int):
    if provider_name == "nflreadpy":
        return _coerce_frame(provider.load_schedules([season]))
    return _coerce_frame(provider.import_schedules([season]))


@_replayable
def _load_weekly_rosters(provider_name: str, provider: Any, season: int):
    if provider_name == "nflreadpy":
        return _coerce_frame(provider.load_rosters_weekly([season]))
    return _coerce_frame(provider.import_weekly_rosters([season]))


@_replayable
def _load_player_stats(provider_name: str, provider: Any, season: int, summary_level: str):
    if provider_name == "nflreadpy":
        try:
            return _coerce_frame(
                provider.load_player_stats([season], summary_level=summary_level)
            )
        except TypeError:
            # Older/newer nflreadpy without the keyword — falls back to its
            # default (weekly) rows rather than failing the call.
            return _coerce_frame(provider.load_player_stats([season]))
    if summary_level == "week":
        return _coerce_frame(provider.import_weekly_data([season]))
    df = _coerce_frame(provider.import_seasonal_data([season]))
    # import_seasonal_data only has player_id — enrich with roster data
    try:
        roster = _coerce_frame(provider.import_seasonal_rosters([season]))
        roster_cols = roster[["player_id", "player_name", "position", "team"]].drop_duplicates(subset=["player_id"])
        df = df.merge(roster_cols, on="player_id", how="left")
    except Exception:
        pass
    return df


@_replayable
def _load_team_stats(provider_name: str, provider: Any, season: int, summary_level: str):
    if provider_name == "nflreadpy":
        try:
            return _coerce_frame(
                provider.load_team_stats([season], summary_level=summary_level)
            )
        except TypeError:
            return _coerce_frame(provider.load_team_stats([season]))
    # nfl_data_py exposes no team-stat table. It previously returned the schedule
    # here, which normalized into rows of game metadata labelled as team stats.
    raise _NflverseUnavailable(
        "Team stats require the nflreadpy backend, which needs Python 3.10+. "
        "The installed nfl_data_py backend does not provide a team-stat table."
    )


@_replayable
def _load_pbp(provider_name: str, provider: Any, season: int):
    if provider_name == "nflreadpy":
        return _coerce_frame(provider.load_pbp([season]))
    return _coerce_frame(provider.import_pbp_data([season], downcast=True))


@_replayable
def _load_nextgen_stats(provider_name: str, provider: Any, season: int, stat_type: str):
    if provider_name == "nflreadpy":
        return _coerce_frame(provider.load_nextgen_stats([season], stat_type=stat_type))
    return _coerce_frame(provider.import_ngs_data(stat_type, [season]))


@_replayable
def _load_snap_counts(provider_name: str, provider: Any, season: int):
    if provider_name == "nflreadpy":
        return _coerce_frame(provider.load_snap_counts([season]))
    return _coerce_frame(provider.import_snap_counts([season]))


def _normalize_schedule_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "game_id": str(_pick(row, "game_id", "old_game_id", "gsis_id", default="")),
        "season": _pick(row, "season"),
        "week": _pick(row, "week"),
        "game_type": _pick(row, "game_type", "season_type"),
        "gameday": _pick(row, "gameday", "game_date"),
        "gametime": _pick(row, "gametime"),
        "weekday": _pick(row, "weekday"),
        "away_team": _pick(row, "away_team", "visitor_team_abbr"),
        "home_team": _pick(row, "home_team", "home_team_abbr"),
        "away_score": _pick(row, "away_score", "vis_score"),
        "home_score": _pick(row, "home_score", "home_score_total"),
        "location": _pick(row, "location", "stadium"),
        "result": _pick(row, "result", "game_result"),
        # `total` is the combined points actually scored; `total_line` is the
        # betting over/under. Keeping both prevents the result total being
        # mistaken for the market number.
        "total": _pick(row, "total"),
        "total_line": _pick(row, "total_line"),
        "spread_line": _pick(row, "spread_line", "spread"),
        "home_moneyline": _pick(row, "home_moneyline"),
        "away_moneyline": _pick(row, "away_moneyline"),
        # Cross-provider identifiers. `espn_event_id` is the ESPN event ID, which
        # is what joins these rows to the ESPN-backed functions in this module.
        "espn_event_id": _as_id(_pick(row, "espn")),
        "pfr_game_id": _pick(row, "pfr"),
        "gsis_game_id": _as_id(_pick(row, "gsis")),
    }


def _normalize_roster_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "season": _pick(row, "season"),
        "week": _pick(row, "week"),
        "team": _pick(row, "team", "recent_team", "team_abbr"),
        "player_id": str(_pick(row, "gsis_id", "player_id", "player_gsis_id", default="")),
        "player_name": _pick(row, "player_name", "full_name", "display_name"),
        "position": _pick(row, "position"),
        "jersey_number": _pick(row, "jersey_number", "number"),
        "status": _pick(row, "status"),
        "height": _pick(row, "height"),
        "weight": _pick(row, "weight"),
        "birth_date": _pick(row, "birth_date"),
        "college": _pick(row, "college_name", "college"),
        "years_exp": _pick(row, "years_exp", "entry_year"),
        "headshot_url": _pick(row, "headshot", "headshot_url"),
    }


#: What each of a player's scores is worth to himself. A touchdown pass is the catcher's, and ``pt_return_tds`` are
#: the touchdowns a punter gave up.
_POINTS = {
    "rushing_tds": 6, "receiving_tds": 6, "special_teams_tds": 6, "def_tds": 6, "fumble_recovery_tds": 6,
    "rushing_2pt_conversions": 2, "receiving_2pt_conversions": 2, "def_2pt_made": 2, "def_safeties": 2,
    "fg_made": 3, "pat_made": 1,
}  # fmt: skip


def _points_scored(row: Mapping[str, Any]) -> int:
    return int(sum(worth * (_normalize_value(row.get(name)) or 0) for name, worth in _POINTS.items()))


def _normalize_player_stats_row(row: Mapping[str, Any]) -> dict[str, Any]:
    base = {
        "player_id": str(_pick(row, "player_id", "gsis_id", default="")),
        "player_name": _pick(row, "player_name", "player_display_name", "full_name"),
        "position": _pick(row, "position"),
        "team": _pick(row, "recent_team", "team", "team_abbr"),
        "season": _pick(row, "season"),
        "season_type": _pick(row, "season_type", default="REG"),
    }
    stats = {}
    for key, value in row.items():
        if key in base or key in {
            "player_id",
            "gsis_id",
            "player_name",
            "player_display_name",
            "full_name",
            "position",
            "recent_team",
            "team",
            "team_abbr",
            "season",
            "season_type",
        }:
            continue
        normalized = _normalize_value(value)
        if normalized is not None:
            stats[str(key)] = normalized
    if _POINTS.keys() & row.keys():
        stats["points_scored"] = _points_scored(row)
    base["stats"] = stats
    return base


def _normalize_team_stats_row(row: Mapping[str, Any]) -> dict[str, Any]:
    base = {
        "team": _pick(row, "team", "team_abbr", "recent_team", "home_team"),
        "season": _pick(row, "season"),
        "season_type": _pick(row, "season_type", "game_type", default="REG"),
        "week": _pick(row, "week"),
        "game_id": _pick(row, "game_id", "old_game_id"),
    }
    skip_keys = {
        "team", "team_abbr", "recent_team", "home_team", "season",
        "season_type", "game_type", "week", "game_id", "old_game_id",
    }
    stats = {}
    for key, value in row.items():
        if key in base or key in skip_keys:
            continue
        normalized = _normalize_value(value)
        if normalized is not None:
            stats[str(key)] = normalized
    base["stats"] = stats
    return base


def _normalize_pbp_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "play_id": str(_pick(row, "play_id", default="")),
        "game_id": str(_pick(row, "game_id", "old_game_id", default="")),
        "season": _pick(row, "season"),
        "week": _pick(row, "week"),
        "quarter": _pick(row, "qtr", "quarter"),
        "clock": _pick(row, "time", "game_seconds_remaining"),
        "posteam": _pick(row, "posteam"),
        "defteam": _pick(row, "defteam"),
        "yardline_100": _pick(row, "yardline_100"),
        "down": _pick(row, "down"),
        "ydstogo": _pick(row, "ydstogo"),
        "play_type": _pick(row, "play_type", "play_type_nfl"),
        "desc": _pick(row, "desc"),
        "yards_gained": _pick(row, "yards_gained"),
        "epa": _pick(row, "epa"),
        "wp": _pick(row, "wp"),
        "wpa": _pick(row, "wpa"),
        "home_team": _pick(row, "home_team"),
        "away_team": _pick(row, "away_team"),
        "total_home_score": _pick(row, "total_home_score", "home_score"),
        "total_away_score": _pick(row, "total_away_score", "away_score"),
    }


def _filter_team(df, team: str | None, *columns: str):
    """Filter to a team across whichever of ``columns`` the frame actually has.

    Returns ``(frame, matched_column)``; ``matched_column`` is None when the
    frame exposes none of them, so callers can tell "filter did not apply" apart
    from "filter matched nothing".
    """
    if team is None:
        return df, None
    for col in columns:
        if col in df.columns:
            return df[df[col].astype(str).str.upper() == team], col
    return df, None


def _team_warnings(team: str | None, raw_team: Any, matched_column: str | None, count: int):
    """Explain an empty team filter rather than returning a bare empty list."""
    if team is None or count:
        return []
    if matched_column is None:
        return [f"team filter {raw_team!r} was not applied — no team column in this table"]
    note = f"team {team!r} matched no rows"
    if str(raw_team).strip().upper() != team:
        note += f" (normalized from {str(raw_team).strip().upper()!r})"
    return [note]


@_guard
def get_nflverse_schedule(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season, explicit = _resolve_season(params)
    week = int(params["week"]) if params.get("week") is not None else None

    provider_name, provider = _load_provider()
    df, season, note = _load_with_season_fallback(
        lambda yr: _load_schedules(provider_name, provider, yr), season, explicit
    )
    if week is not None and "week" in df.columns:
        df = df[df["week"] == week]

    events = [_normalize_schedule_row(row) for row in _records(df)]
    events, shaping = shape_rows(events, params, identity=_SCHEDULE_IDENTITY)
    result = {
        "provider": "nflverse",
        "provider_impl": provider_name,
        "season": season,
        "week": week,
        "events": events,
        "count": len(events),
        **shaping,
    }
    if note:
        result["warnings"] = [note]
    return result


@_guard
def get_nflverse_weekly_rosters(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season, explicit = _resolve_season(params)
    week = int(params["week"]) if params.get("week") is not None else None
    raw_team = params.get("team")
    team = _normalize_team(raw_team)

    provider_name, provider = _load_provider()
    df, season, note = _load_with_season_fallback(
        lambda yr: _load_weekly_rosters(provider_name, provider, yr), season, explicit
    )

    if week is not None and "week" in df.columns:
        df = df[df["week"] == week]
    df, matched = _filter_team(df, team, "team", "recent_team", "team_abbr")

    rosters = [_normalize_roster_row(row) for row in _records(df)]
    total = len(rosters)
    rosters, shaping = shape_rows(rosters, params, identity=_ROSTER_IDENTITY)
    result = {
        "provider": "nflverse",
        "provider_impl": provider_name,
        "season": season,
        "week": week,
        "team": team,
        "players": rosters,
        "count": len(rosters),
        **shaping,
    }
    warnings = ([note] if note else []) + _team_warnings(team, raw_team, matched, total)
    if warnings:
        result["warnings"] = warnings
    return result


@_guard
def get_nflverse_player_stats(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season, explicit = _resolve_season(params)
    player_id = params.get("player_id")
    raw_team = params.get("team")
    team = _normalize_team(raw_team)
    position = params.get("position")
    week = int(params["week"]) if params.get("week") is not None else None
    summary_level = _resolve_summary_level(params)

    provider_name, provider = _load_provider()
    df, season, note = _load_with_season_fallback(
        lambda yr: _load_player_stats(provider_name, provider, yr, summary_level),
        season,
        explicit,
    )

    if week is not None and "week" in df.columns:
        df = df[df["week"] == week]
    if player_id is not None:
        for col in ("player_id", "gsis_id"):
            if col in df.columns:
                df = df[df[col].astype(str) == str(player_id)]
                break
    df, matched = _filter_team(df, team, "recent_team", "team", "team_abbr")
    if position is not None and "position" in df.columns:
        df = df[df["position"].astype(str).str.upper() == str(position).upper()]

    stats = [_normalize_player_stats_row(row) for row in _records(df)]
    total = len(stats)
    stats, shaping = shape_rows(stats, params, identity=_PLAYER_STATS_IDENTITY, nested="stats")
    result = {
        "provider": "nflverse",
        "provider_impl": provider_name,
        "season": season,
        "summary_level": summary_level,
        "week": week,
        "player_id": player_id,
        "team": team,
        "position": position,
        "players": stats,
        "count": len(stats),
        **shaping,
    }
    warnings = ([note] if note else []) + _team_warnings(team, raw_team, matched, total)
    if warnings:
        result["warnings"] = warnings
    return result


#: For both tries together. One download in 60 stalled for eight seconds; the others took 0.15.
_TOP_SCORERS_SECONDS = 6


def _game_rows(season: int, team: str | None, season_type: str) -> list[dict]:
    """One team's game rows of a season. nflreadpy's own frame is cut down to them before it is converted: turning the
    whole league into pandas takes longer than the download."""
    name, provider = _load_provider()
    if name == "nflreadpy" and _replay.mode() == _replay.OFF:
        return provider.load_player_stats([season], summary_level="week").filter(team=team, season_type=season_type).to_dicts()
    df = _load_player_stats(name, provider, season, "week")
    return _records(df[(df["team"] == team) & (df["season_type"] == season_type)])


def top_scorers(team: Any, season: Any, postseason: bool = False) -> dict[str, str]:
    """``{"top_scorers": "Josh Jacobs 96, Brandon McManus 90, Tucker Kraft 44 (...)"}`` of one team's season.

    Added up from the game rows: a season row has all of a traded player's points under his last team, and ESPN's
    leaders have them under the team he plays for today. ``{}`` when nflverse does not answer in time or has no
    points for the team: the team's other numbers don't wait for it.
    """
    found: queue.Queue[tuple[collections.Counter, int]] = queue.Queue()

    def read():
        points: collections.Counter[tuple[str, str]] = collections.Counter()
        try:
            rows = _game_rows(int(season), _normalize_team(team), "POST" if postseason else "REG")
            if missing := [name for name in _POINTS if name not in rows[0]]:
                raise KeyError(missing)  # Without the field goals, a kicker's points would be 0 and another player lead.
            for row in rows:
                points[(row["player_id"], row["player_display_name"])] += _points_scored(row)
            # nflverse does not have a game the moment it ends: the line says how far it counts.
            found.put((points, int(max(row["week"] for row in rows))))
        except Exception:  # noqa: BLE001 — an extra, never the reason the team's stats fail
            logger.debug("no top scorers", exc_info=True)
            found.put((collections.Counter(), 0))

    points, week = collections.Counter(), 0
    for _ in range(2):
        threading.Thread(target=contextvars.copy_context().run, args=(read,), daemon=True).start()
        with contextlib.suppress(queue.Empty):
            points, week = found.get(timeout=_TOP_SCORERS_SECONDS / 2)
            break
    scorers = [(name, scored) for (_, name), scored in points.most_common() if scored]
    if not scorers:
        return {}
    least = scorers[:3][-1][1]
    names = ", ".join(f"{name} {scored}" for name, scored in scorers if scored >= least)
    part = "playoffs" if postseason else "regular season"
    return {
        "top_scorers": f"{names} (points each player scored himself for this team in the {season} {part} through"
        f" week {week}: a touchdown pass is the catcher's, not the quarterback's)"
    }


@_guard
def get_nflverse_team_stats(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season, explicit = _resolve_season(params)
    raw_team = params.get("team")
    team = _normalize_team(raw_team)
    week = int(params["week"]) if params.get("week") is not None else None
    summary_level = _resolve_summary_level(params)

    provider_name, provider = _load_provider()
    df, season, note = _load_with_season_fallback(
        lambda yr: _load_team_stats(provider_name, provider, yr, summary_level),
        season,
        explicit,
    )

    df, matched = _filter_team(df, team, "team", "team_abbr", "recent_team")
    if week is not None and "week" in df.columns:
        df = df[df["week"] == week]

    teams = [_normalize_team_stats_row(row) for row in _records(df)]
    total = len(teams)
    teams, shaping = shape_rows(teams, params, identity=_TEAM_STATS_IDENTITY, nested="stats")
    result = {
        "provider": "nflverse",
        "provider_impl": provider_name,
        "season": season,
        "summary_level": summary_level,
        "team": team,
        "week": week,
        "teams": teams,
        "count": len(teams),
        **shaping,
    }
    warnings = ([note] if note else []) + _team_warnings(team, raw_team, matched, total)
    if warnings:
        result["warnings"] = warnings
    return result


@_guard
def get_nflverse_play_by_play(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season, explicit = _resolve_season(params)
    week = int(params["week"]) if params.get("week") is not None else None
    raw_team = params.get("team")
    team = _normalize_team(raw_team)
    game_id = params.get("game_id")
    limit = params.get("limit")
    sort_by = params.get("sort_by")

    provider_name, provider = _load_provider()
    df, season, note = _load_with_season_fallback(
        lambda yr: _load_pbp(provider_name, provider, yr), season, explicit
    )

    if week is not None and "week" in df.columns:
        df = df[df["week"] == week]
    matched = None
    if team is not None:
        mask = None
        for col in ("posteam", "home_team", "away_team", "defteam"):
            if col in df.columns:
                col_mask = df[col].astype(str).str.upper() == team
                mask = col_mask if mask is None else (mask | col_mask)
                matched = col
        if mask is not None:
            df = df[mask]
    if game_id is not None:
        for col in ("game_id", "old_game_id"):
            if col in df.columns:
                df = df[df[col].astype(str) == str(game_id)]
                break
    total = len(df)
    # Without a sort, truncate before normalizing: a season is ~50k plays.
    if limit is not None and sort_by is None:
        df = df.head(parse_limit(limit))

    plays = [_normalize_pbp_row(row) for row in _records(df)]
    plays, shaping = shape_rows(plays, params, identity=_PBP_IDENTITY, total_rows=total)
    result = {
        "provider": "nflverse",
        "provider_impl": provider_name,
        "season": season,
        "week": week,
        "team": team,
        "game_id": game_id,
        "plays": plays,
        "count": len(plays),
        **shaping,
    }
    # `limit` truncates silently otherwise — say so rather than implying the game
    # only had this many plays.
    if note:
        result["warnings"] = [note]
    if limit is not None and len(plays) >= int(limit):
        result["truncated"] = True
        result.setdefault("warnings", []).append(f"results truncated to limit={int(limit)}")
    warnings = _team_warnings(team, raw_team, matched, len(plays))
    if warnings:
        result.setdefault("warnings", []).extend(warnings)
    return result


@_guard
def get_nflverse_nextgen_stats(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    stat_type = str(params.get("stat_type", "")).strip().lower()
    if stat_type not in _NEXTGEN_ATTEMPTS:
        raise _NflverseUnavailable(
            f"Invalid stat_type {params.get('stat_type')!r}. Valid values: {', '.join(_NEXTGEN_ATTEMPTS)}"
        )
    season, explicit = _resolve_season(params)
    week = int(params["week"]) if params.get("week") is not None else None
    min_attempts = int(params["min_attempts"]) if params.get("min_attempts") is not None else None

    provider_name, provider = _load_provider()
    df, season, note = _load_with_season_fallback(
        lambda yr: _load_nextgen_stats(provider_name, provider, yr, stat_type), season, explicit
    )

    # nflverse stores each player's regular-season total as week 0.
    df = df[df["week"] == (week or 0)]
    if min_attempts is not None:
        df = df[df[_NEXTGEN_ATTEMPTS[stat_type]] >= min_attempts]
    df = df.rename(columns={"player_gsis_id": "player_id", "player_position": "position"})

    players = [_normalize_player_stats_row(row) for row in _records(df)]
    players, shaping = shape_rows(players, params, identity=_PLAYER_STATS_IDENTITY, nested="stats")
    result = {
        "provider": "nflverse",
        "provider_impl": provider_name,
        "season": season,
        "stat_type": stat_type,
        "week": week,
        "min_attempts": min_attempts,
        "players": players,
        "count": len(players),
        **shaping,
    }
    if note:
        result["warnings"] = [note]
    return result


def _with_team_snaps(df):
    """Add each game's team snap totals as ``team_<side>_snaps`` columns.

    The table has only each player's count and two-decimal share, so the team
    total is recovered from the player with the most snaps, whose share carries
    the least rounding error.
    """
    keys = ["game_id", "team"]
    for side in _SNAP_SIDES:
        snaps, pct = f"{side}_snaps", f"{side}_pct"
        top = df.sort_values(snaps).drop_duplicates(keys, keep="last")
        top = top[top[pct] > 0]
        totals = top[keys].assign(**{f"team_{side}_snaps": (top[snaps] / top[pct]).round()})
        df = df.merge(totals, on=keys, how="left")
    return df


def _aggregate_snap_counts(df):
    """One row per player: snap totals and share of the team's snaps in the games he played."""
    columns = {
        "player": ("player", "last"),
        "position": ("position", "last"),
        "team": ("team", "last"),
        "season": ("season", "last"),
        "games": ("game_id", "nunique"),
    }
    for side in _SNAP_SIDES:
        columns[f"{side}_snaps"] = (f"{side}_snaps", "sum")
        columns[f"team_{side}_snaps"] = (f"team_{side}_snaps", "sum")
    out = df.sort_values("week").groupby("pfr_player_id", sort=False).agg(**columns).reset_index()
    for side in _SNAP_SIDES:
        snaps, team_snaps = f"{side}_snaps", f"team_{side}_snaps"
        out[[snaps, team_snaps]] = out[[snaps, team_snaps]].astype(int)
        out[f"{side}_pct"] = (out[snaps] / out[team_snaps]).round(3)
    return out


@_guard
def get_nflverse_snap_counts(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season, explicit = _resolve_season(params)
    week = int(params["week"]) if params.get("week") is not None else None
    raw_team = params.get("team")
    team = _normalize_team(raw_team)
    position = params.get("position")
    summary_level = _resolve_summary_level(params)

    provider_name, provider = _load_provider()
    df, season, note = _load_with_season_fallback(
        lambda yr: _load_snap_counts(provider_name, provider, yr), season, explicit
    )

    if summary_level == "reg":
        df = df[df["game_type"] == "REG"]
    elif summary_level == "post":
        df = df[df["game_type"] != "REG"]
    if week is not None:
        df = df[df["week"] == week]
    if summary_level != "week":
        # Team totals come from every player in the game, so before the filters.
        df = _with_team_snaps(df)
    df, matched = _filter_team(df, team, "team")
    if position is not None:
        df = df[df["position"].astype(str).str.upper() == str(position).upper()]
    if summary_level != "week":
        df = _aggregate_snap_counts(df)

    players = _records(df.rename(columns={"player": "player_name"}))
    total = len(players)
    players, shaping = shape_rows(players, params, identity=_SNAP_COUNTS_IDENTITY)
    result = {
        "provider": "nflverse",
        "provider_impl": provider_name,
        "season": season,
        "summary_level": summary_level,
        "week": week,
        "team": team,
        "position": position,
        "players": players,
        "count": len(players),
        **shaping,
    }
    warnings = ([note] if note else []) + _team_warnings(team, raw_team, matched, total)
    if warnings:
        result["warnings"] = warnings
    return result


@_guard
def get_nflverse_pass_rate_over_expected(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season, explicit = _resolve_season(params)
    through_week = int(params["through_week"]) if params.get("through_week") is not None else None

    provider_name, provider = _load_provider()
    df, season, note = _load_with_season_fallback(
        lambda yr: _load_pbp(provider_name, provider, yr), season, explicit
    )

    df = df[(df["season_type"] == "REG") & df["pass_oe"].notna()]
    if through_week is not None:
        df = df[df["week"] <= through_week]
    grouped = df.groupby("posteam")
    plays = grouped.size()
    teams = []
    for posteam, row in grouped[["pass_oe", "xpass"]].mean().iterrows():
        # pass_oe is already in percentage points (100 * (pass - xpass)); xpass is a probability.
        over_expected, expected = float(row["pass_oe"]), float(row["xpass"]) * 100
        teams.append(
            {
                "team": posteam,
                "plays": int(plays[posteam]),
                "pass_rate": round(expected + over_expected, 2),
                "expected_pass_rate": round(expected, 2),
                "pass_rate_over_expected": round(over_expected, 2),
            }
        )

    teams, shaping = shape_rows(teams, {"sort_by": "pass_rate_over_expected", **params}, identity=("team",))
    result = {
        "provider": "nflverse",
        "provider_impl": provider_name,
        "season": season,
        "season_type": "REG",
        "through_week": through_week,
        "teams": teams,
        "count": len(teams),
        **shaping,
    }
    if note:
        result["warnings"] = [note]
    return result
