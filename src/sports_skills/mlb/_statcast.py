"""Baseball Savant Statcast leaderboards — direct HTTP, stdlib only.

Savant's Statcast search, grouped by player, aggregates every tracked pitch in
a date window: pitch velocity and spin for pitchers, exit velocity, launch
angle, hard-hit and barrel rates and expected stats (xBA, xSLG, xwOBA) for
both sides. The MLB Stats API has none of these as season or date-range
aggregates, and its play-by-play would need one request per game.

"Qualified" uses MLB's own qualified pool for the same dates (statsapi
``playerPool=qualified``), so it matches the rate-stat leaderboards.
"""

from __future__ import annotations

import csv
import io
import re
import urllib.parse
from typing import Any

from sports_skills._espn_base import (
    RateLimiter,
    _cache_get,
    _cache_set,
    _http_fetch,
)
from sports_skills._shaping import shape_rows
from sports_skills.mlb._stats import _guard, _MlbStatsError, _request, _season_str

# Savant sits behind Cloudflare, which refuses urllib's default agent string.
_SAVANT_HEADERS = {"User-Agent": "Mozilla/5.0 (sports-skills)"}
_SAVANT_URL = "https://baseballsavant.mlb.com/statcast_search/csv"
_savant_rate_limiter = RateLimiter(max_tokens=1, refill_rate=0.5)
_TIMEOUT = 90
_TTL = 1800

_PLAYER_TYPES = {"pitcher": "pitching", "batter": "hitting"}
_GAME_TYPES = {"regular": "R|", "postseason": "F|D|L|W|"}
_PITCH_TYPES = {
    "FF", "SI", "FC", "SL", "ST", "SV", "CU", "KC", "CS", "CH", "FS", "FO", "SC", "KN", "EP", "FA",
}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

# Savant column -> returned column. Counts are ints, the rest floats.
_INT_COLUMNS = {
    "pitches": "pitches",
    "pa": "pa",
    "bip": "batted_balls",
    "abs": "ab",
    "hits": "hits",
    "hrs": "home_runs",
    "so": "strikeouts",
    "bb": "walks",
    "whiffs": "whiffs",
    "swings": "swings",
    "barrels_total": "barrels",
}
_FLOAT_COLUMNS = {
    "velocity": "avg_velocity",
    "effective_speed": "avg_effective_speed",
    "spin_rate": "avg_spin_rate",
    "release_extension": "avg_extension",
    "arm_angle": "avg_arm_angle",
    "launch_speed": "avg_exit_velocity",
    "launch_angle": "avg_launch_angle",
    "hardhit_percent": "hard_hit_percent",
    "barrels_per_bbe_percent": "barrel_percent",
    "bat_speed": "avg_bat_speed",
    "swing_miss_percent": "whiff_percent",
    "k_percent": "k_percent",
    "bb_percent": "bb_percent",
    "ba": "ba",
    "xba": "xba",
    "obp": "obp",
    "xobp": "xobp",
    "slg": "slg",
    "xslg": "xslg",
    "woba": "woba",
    "xwoba": "xwoba",
    "iso": "iso",
    "babip": "babip",
}


def _date(value: Any, what: str) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not _DATE.fullmatch(text):
        raise _MlbStatsError(f"Invalid {what} {value!r}. Use YYYY-MM-DD.")
    return text


def _pitch_types(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    items = value if isinstance(value, (list, tuple)) else str(value).split(",")
    codes = [str(item).strip().upper() for item in items if str(item).strip()]
    unknown = [code for code in codes if code not in _PITCH_TYPES]
    if unknown:
        raise _MlbStatsError(
            f"Unknown pitch type(s) {', '.join(unknown)}. Use Statcast codes: "
            f"{', '.join(sorted(_PITCH_TYPES))} (fastballs are FF, SI and FC)."
        )
    return codes


def _number(text: str, kind: type) -> Any:
    if text in (None, ""):
        return None
    try:
        return kind(float(text)) if kind is int else round(float(text), 3)
    except ValueError:
        return None


def _display_name(name: str) -> str:
    """Savant writes "Last, First"; everything else in this package writes "First Last"."""
    last, sep, first = (name or "").partition(", ")
    return f"{first} {last}" if sep else name


def _fetch_savant(query: dict[str, Any]) -> list[dict[str, str]]:
    url = f"{_SAVANT_URL}?{urllib.parse.urlencode(query)}"
    cache_key = f"savant:{url}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    raw, err = _http_fetch(
        url, headers=_SAVANT_HEADERS, rate_limiter=_savant_rate_limiter, timeout=_TIMEOUT
    )
    if err:
        raise _MlbStatsError(f"Baseball Savant request failed: {err.get('message', 'unknown error')}")
    text = raw.decode("utf-8-sig", errors="replace")
    if not text.lstrip().startswith('"pitches"'):
        raise _MlbStatsError("Baseball Savant did not return a Statcast table.")
    rows = list(csv.DictReader(io.StringIO(text)))
    _cache_set(cache_key, rows, ttl=_TTL)
    return rows


def _qualified_ids(group: str, season: str, start: str | None, end: str | None) -> set[str]:
    query: dict[str, Any] = {
        "group": group,
        "playerPool": "qualified",
        "season": season,
        "sportId": 1,
        "limit": 1000,
    }
    if start or end:
        query.update(stats="byDateRange", startDate=start or f"{season}-01-01", endDate=end or f"{season}-12-31")
    else:
        query["stats"] = "season"
    splits = ((_request("stats", query).get("stats") or [{}])[0]).get("splits") or []
    return {str((split.get("player") or {}).get("id")) for split in splits}


@_guard
def get_statcast_leaderboard(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    player_type = str(params.get("player_type") or "pitcher").lower()
    if player_type not in _PLAYER_TYPES:
        raise _MlbStatsError(f"Invalid player_type {player_type!r}. Use pitcher or batter.")
    season = _season_str(params.get("season"))
    start = _date(params.get("start_date"), "start_date")
    end = _date(params.get("end_date"), "end_date")
    game_type = str(params.get("game_type") or "regular").lower()
    if game_type not in _GAME_TYPES:
        raise _MlbStatsError(f"Invalid game_type {game_type!r}. Use regular or postseason.")
    pitch_types = _pitch_types(params.get("pitch_types"))
    min_pitches = params.get("min_pitches") or 0
    try:
        min_pitches = int(min_pitches)
    except (TypeError, ValueError):
        raise _MlbStatsError(f"min_pitches must be a number, got {min_pitches!r}.") from None
    qualified = str(params.get("qualified", "")).lower() in ("true", "1", "yes")

    query: dict[str, Any] = {
        "all": "true",
        "player_type": player_type,
        "hfSea": f"{season}|",
        "hfGT": _GAME_TYPES[game_type],
        "group_by": "name",
        "min_pitches": 0,
        "min_results": 0,
        "sort_col": "pitches",
        "sort_order": "desc",
    }
    if pitch_types:
        query["hfPT"] = "".join(f"{code}|" for code in pitch_types)
    if start:
        query["game_date_gt"] = start
    if end:
        query["game_date_lt"] = end

    rows = []
    for raw in _fetch_savant(query):
        row: dict[str, Any] = {"player_id": raw.get("player_id"), "player": _display_name(raw.get("player_name", ""))}
        row.update({name: _number(raw.get(col), int) for col, name in _INT_COLUMNS.items()})
        row.update({name: _number(raw.get(col), float) for col, name in _FLOAT_COLUMNS.items()})
        if (row["pitches"] or 0) >= min_pitches:
            rows.append(row)

    pool = None
    if qualified:
        ids = _qualified_ids(_PLAYER_TYPES[player_type], season, start, end)
        pool = len(ids)
        rows = [row for row in rows if row["player_id"] in ids]

    # About 600 players match a full season; the default keeps a reply readable.
    shaped, meta = shape_rows(rows, {**params, "limit": params.get("limit") or 25}, identity=("player_id", "player"))
    result: dict[str, Any] = {
        "provider": "baseball-savant",
        "player_type": player_type,
        "season": season,
        "game_type": game_type,
        "start_date": start,
        "end_date": end,
        "pitch_types": pitch_types or "all",
        "players": shaped,
        **meta,
        "notes": (
            "Dates are inclusive. avg_velocity is release speed of the pitches matched; "
            "avg_exit_velocity, avg_launch_angle, hard_hit_percent and barrel_percent are "
            "over batted balls in play."
        ),
    }
    if pool is not None:
        result["qualified_pool"] = pool
    return result
