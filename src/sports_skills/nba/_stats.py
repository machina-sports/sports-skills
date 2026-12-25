"""NBA Stats (stats.nba.com) connector — direct HTTP, stdlib only.

Covers the analytics layer ESPN's public endpoints do not provide: league game
logs back to the 1940s, career stats, advanced box scores, shot-chart
coordinates, and play-by-play v3. Same role the nflverse backend plays for NFL,
but consumed directly rather than through a third-party package.

Request shapes replicate the parameter sets stats.nba.com actually requires —
several endpoints reject requests that omit even blank-valued keys.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import re
import time
import unicodedata
import urllib.parse
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sports_skills._espn_base import (
    _USER_AGENT,
    RateLimiter,
    _cache_get,
    _cache_set,
    _espn_rate_limiter,
    _http_fetch,
    espn_team_code,
)
from sports_skills._names import people
from sports_skills._premium import UPGRADE_MARKER
from sports_skills._shaping import ShapingError, shape_rows

logger = logging.getLogger("sports_skills.nba._stats")

_STATS_BASE = "https://stats.nba.com/stats"

# stats.nba.com requires browser-shaped headers and refuses generic clients —
# the inverse of ESPN's site.api policy (which rejects browser-shaped strings
# from non-browsers). Each host gets the headers its edge accepts; do not unify
# with the shared ESPN User-Agent. `br` is deliberately absent from
# Accept-Encoding: _http_fetch can only decode gzip with the stdlib.
_STATS_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        " (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.5",
    "Accept-Encoding": "gzip, deflate",
    "Referer": "https://www.nba.com/",
    "Origin": "https://www.nba.com",
    # The client-hint trio must accompany a Chrome User-Agent — Chrome always
    # sends it, so its absence is treated as a bot signal and the request is
    # silently tarpitted. Keep the version in step with the UA above.
    "Sec-Ch-Ua": '"Not:A-Brand";v="99", "Google Chrome";v="145", "Chromium";v="145"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Fetch-Dest": "empty",
}

# stats.nba.com throttles by client and volume; stay far under its radar.
_stats_rate_limiter = RateLimiter(max_tokens=1, refill_rate=0.5)

# Fail fast: a tarpitted connection would otherwise hold an agent for minutes.
_TIMEOUT = 12

# Once the host tarpits this machine, the next calls would each wait the full
# timeout again. Each CLI call is a new process, so the cool-down is a marker
# file: while it is fresh, calls fail at once with the same throttled error.
_COOLDOWN_SECONDS = 3600


def _cooldown_file() -> str:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "sports-skills", "nbastats-throttled")


# ESPN and NBA.com disagree on six team abbreviations. Both spellings are
# accepted everywhere a team filter exists; rows carry both systems so results
# can be joined against the ESPN-backed functions in this module.
_ESPN_TO_NBA = {"GS": "GSW", "NO": "NOP", "NY": "NYK", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"}
_NBA_TO_ESPN = {v: k for k, v in _ESPN_TO_NBA.items()}

_SEASON_TYPES = {
    "regular": "Regular Season",
    "playoffs": "Playoffs",
    "preseason": "Pre Season",
    "playin": "PlayIn",
}

# Other spellings agents send for season_type (normalized like _lookup keys),
# including stats.nba.com's own values and its game-id type digits
# (1 preseason, 2 regular, 4 playoffs, 5 play-in).
_SEASON_TYPE_ALIASES = {
    "regular_season": "regular",
    "reg": "regular",
    "2": "regular",
    "playoff": "playoffs",
    "postseason": "playoffs",
    "post_season": "playoffs",
    "4": "playoffs",
    "pre_season": "preseason",
    "1": "preseason",
    "play_in": "playin",
    "playin_tournament": "playin",
    "play_in_tournament": "playin",
    "5": "playin",
}

_MEASURE_TYPES = {
    "base": "Base",
    "advanced": "Advanced",
    "four_factors": "Four Factors",
    "misc": "Misc",
    "scoring": "Scoring",
    "opponent": "Opponent",
    "defense": "Defense",
}

# The NBA's own clutch definition: the last five minutes with the score within five.
_CLUTCH_PARAMS = {"ClutchTime": "Last 5 Minutes", "AheadBehind": "Ahead or Behind", "PointDiff": 5}
_CLUTCH_DEFINITION = "last 5 minutes of the 4th quarter or overtime, score within 5 points"

# leaguedashplayerstats also serves the usage table.
_PLAYER_MEASURE_TYPES = {**_MEASURE_TYPES, "usage": "Usage"}

# stats.nba.com's value is "Per36"; "Per36Minutes" is answered with HTTP 400.
_PER_MODES = {"totals": "Totals", "per_game": "PerGame", "per_36": "Per36"}

# leaguegamelog's PlayerOrTeam values.
_PLAYER_OR_TEAM = {"team": "T", "player": "P"}


class _NbaStatsError(Exception):
    """A request cannot be built or served as asked."""


def _guard(fn):
    """Return connector errors as data instead of raising.

    These functions are called by autonomous agents, so a bad parameter or an
    upstream failure has to arrive as a readable message rather than an
    unhandled traceback.
    """

    @functools.wraps(fn)
    def wrapper(request_data: dict[str, Any]) -> dict[str, Any]:
        try:
            return fn(request_data)
        except _NbaStatsThrottled as exc:
            return {
                "error": True,
                "message": str(exc),
                UPGRADE_MARKER: "rate_limited",
            }
        except (_NbaStatsError, ShapingError) as exc:
            return {"error": True, "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 — surface, never crash the agent
            logger.debug("nba-stats call failed", exc_info=True)
            return {
                "error": True,
                "message": f"NBA Stats backend error ({type(exc).__name__}): {exc}",
            }

    return wrapper


# Columns ``fields`` always keeps, so a trimmed row still says what it describes.
_GAME_LOG_IDENTITY = ("game_id", "game_date", "team_abbreviation", "matchup")
_PLAYER_GAME_LOG_IDENTITY = ("game_id", "game_date", "player_id", "team_abbreviation", "matchup")
_TEAM_STATS_IDENTITY = ("team_id", "team_name", "team_abbreviation")
_SHOT_IDENTITY = ("game_id", "game_date", "period")


def _current_season_year() -> int:
    """The season identified by its starting year (Oct-June)."""
    now = datetime.now()
    return now.year if now.month >= 10 else now.year - 1


def _season_str(season: Any) -> str:
    """Coerce a season into stats.nba.com's "2024-25" form.

    Accepts the starting year (2024 or "2024") or the already-formatted string.
    A bare year after the current season's start names a season that has not
    begun, so it can only be the ESPN tools' end-year count: in December 2026,
    2027 is read as 2026-27 (the current season), not as an empty 2027-28.
    """
    if season is None:
        season = _current_season_year()
    text = str(season).strip()
    if re.fullmatch(r"\d{4}-\d{2}", text):
        return text
    if re.fullmatch(r"\d{4}", text):
        year = int(text)
        if year == _current_season_year() + 1:
            year -= 1
        return f"{year}-{(year + 1) % 100:02d}"
    raise _NbaStatsError(
        f"Invalid season {season!r}. Pass the starting year (e.g. 2024) or the NBA form (e.g. '2024-25')."
    )


def _require_nba_game_id(game_id: Any) -> str:
    """Validate the 10-digit NBA game id, catching ESPN event ids early.

    Passing an ESPN event id here is the natural mistake given both id systems
    live in this module — upstream answers it with a bare HTTP 400, so catch it
    before the request and say which id system is expected.
    """
    if not game_id:
        raise _NbaStatsError(
            "game_id is required — the 10-digit NBA game id from get_nbastats_game_log "
            "(e.g. '0022400061'), not an ESPN event id."
        )
    text = str(game_id).strip()
    if not re.fullmatch(r"\d{10}", text):
        hint = (
            " That looks like an ESPN event id — join via get_nbastats_game_log "
            "(game date + team abbreviations) to find the NBA game id."
            if re.fullmatch(r"4\d{8}", text)
            else ""
        )
        raise _NbaStatsError(
            f"Invalid NBA game id {game_id!r}. Expected the 10-digit id from "
            f"get_nbastats_game_log (e.g. '0022400061').{hint}"
        )
    return text


def _normalize_team(team: Any) -> str | None:
    """A team's abbreviation or name as NBA.com's abbreviation (accepts ESPN's)."""
    if team is None:
        return None
    value, unknown = espn_team_code("basketball/nba", team)
    if unknown:
        raise _NbaStatsError(unknown["message"])
    return _ESPN_TO_NBA.get(value, value)


def _lookup(mapping: Mapping[str, str], value: Any, default: str, what: str) -> str:
    if value is None:
        return mapping[default]
    key = str(value).strip().lower().replace(" ", "_").replace("-", "_")
    if key not in mapping:
        raise _NbaStatsError(f"Invalid {what} {value!r}. Valid values: {', '.join(sorted(mapping))}")
    return mapping[key]


def _season_type(value: Any) -> str:
    """season_type -> stats.nba.com SeasonType, accepting common aliases."""
    if value is not None:
        key = str(value).strip().lower().replace(" ", "_").replace("-", "_")
        value = _SEASON_TYPE_ALIASES.get(key, value)
    return _lookup(_SEASON_TYPES, value, "regular", "season_type")


class _NbaStatsThrottled(_NbaStatsError):
    """stats.nba.com is tarpitting this client — a per-IP reputation state."""


_THROTTLED_MESSAGE = (
    "stats.nba.com did not answer. It throttles by client and volume "
    "(datacenter IPs and busy callers get silently tarpitted), so wait "
    "a while before retrying — repeated retries extend the penalty. "
    "Recent responses may still be cached; the ESPN-backed and "
    "get_live_* commands in this module are unaffected."
)


def _cooling_down() -> bool:
    try:
        return time.time() - os.path.getmtime(_cooldown_file()) < _COOLDOWN_SECONDS
    except OSError:
        return False


def _start_cooldown() -> None:
    path = _cooldown_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w"):
            pass
    except OSError:
        pass


def _request(endpoint: str, params: dict[str, Any], ttl: int = 600, timeout: float | None = None) -> dict[str, Any]:
    """Fetch one stats.nba.com endpoint. Rate-limited and cached.

    ``timeout`` shortens the wait for a caller with a fallback. A timeout that
    short is not proof of a tarpit, so it raises the throttled error without
    starting the shared cool-down.

    ``max_retries=0`` is deliberate: this host throttles by silently letting
    connections time out once a client's per-IP request volume trips its bot
    heuristics, and retrying a tarpitted request only extends the penalty.
    Long cache TTLs keep the request volume low in the first place.
    """
    query = urllib.parse.urlencode(params)
    url = f"{_STATS_BASE}/{endpoint}?{query}"
    cache_key = f"nbastats:{endpoint}:{query}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    if _cooling_down():
        raise _NbaStatsThrottled(_THROTTLED_MESSAGE)
    raw, err = _http_fetch(
        url,
        headers=_STATS_HEADERS,
        rate_limiter=_stats_rate_limiter,
        timeout=timeout or _TIMEOUT,
        max_retries=0,
        decode_gzip=True,
    )
    if err:
        message = str(err.get("message", ""))
        if "timed out" in message.lower() or "timeout" in message.lower():
            if timeout is None:
                _start_cooldown()
            raise _NbaStatsThrottled(_THROTTLED_MESSAGE)
        raise _NbaStatsError(err.get("message", "request failed"))
    try:
        data = json.loads(raw.decode())
    except (json.JSONDecodeError, ValueError) as exc:
        raise _NbaStatsError("stats.nba.com returned invalid JSON") from exc
    _cache_set(cache_key, data, ttl=ttl)
    return data


def _records(data: dict[str, Any], name: str | None = None) -> list[dict[str, Any]]:
    """Turn a classic resultSets payload into records with lowercase keys."""
    sets = data.get("resultSets") or []
    chosen = None
    if name is not None:
        for rs in sets:
            if rs.get("name") == name:
                chosen = rs
                break
    if chosen is None and sets:
        chosen = sets[0]
    if not chosen:
        return []
    headers = [str(h).lower() for h in chosen.get("headers", [])]
    return [dict(zip(headers, row)) for row in chosen.get("rowSet", [])]


def _with_espn_abbreviation(rows: list[dict[str, Any]], key: str = "team_abbreviation") -> None:
    """Annotate rows with the ESPN spelling next to NBA.com's (in place)."""
    for row in rows:
        abbr = row.get(key)
        if abbr:
            row["team_abbreviation_espn"] = _NBA_TO_ESPN.get(str(abbr), str(abbr))


def _team_warnings(team: str | None, raw_team: Any, count: int) -> list[str]:
    """Explain an empty team filter rather than returning a bare empty list."""
    if team is None or count:
        return []
    note = f"team {team!r} matched no rows"
    if str(raw_team).strip().upper() != team:
        note += f" (normalized from {str(raw_team).strip().upper()!r})"
    return [note]


# ============================================================
# Player registry
# ============================================================

# The full player index changes rarely; hold it far longer than game data.
_PLAYERS_TTL = 21600


# find_nba_player has an ESPN fallback, so it waits less for the registry.
_REGISTRY_FALLBACK_TIMEOUT = 5


def _all_players(timeout: float | None = None) -> list[dict[str, Any]]:
    data = _request(
        "commonallplayers",
        {"IsOnlyCurrentSeason": 0, "LeagueID": "00", "Season": _season_str(None)},
        ttl=_PLAYERS_TTL,
        timeout=timeout,
    )
    return _records(data, "CommonAllPlayers")


def _fold(text: Any) -> str:
    """Lowercase and strip diacritics for name matching.

    The registry stores accented names ("Nikola Jokić", "Luka Dončić"), which
    the ASCII spellings people actually type would never substring-match.
    """
    normalized = unicodedata.normalize("NFKD", str(text))
    return normalized.encode("ascii", "ignore").decode().lower()


def _named_players(registry: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """The registry's players for a name; for "Steph Curry", "DeAaron Fox" or "SGA" too, which it does not contain."""

    def containing(text):
        return [row for row in registry if _fold(text) in _fold(row.get("display_first_last", ""))]

    return (
        containing(name)
        or people(name, registry, "display_first_last", "rosterstatus")
        or [row for listed in _espn_players(name)[:1] for row in containing(listed["name"])]
    )


def _resolve_player(player_id: Any, player: Any) -> tuple[str, str]:
    """Return ``(person_id, display_name)`` from an id or a name query."""
    if player_id is not None:
        return str(player_id), str(player_id)
    if not player:
        raise _NbaStatsError("Pass player_id or player (a name to search for).")
    matches = _named_players(_all_players(), str(player).strip())
    if not matches:
        raise _NbaStatsError(f"No NBA player matched {player!r}. Try find_nba_player to search the registry.")
    if len(matches) > 1:
        names = ", ".join(str(m.get("display_first_last")) for m in matches[:6])
        raise _NbaStatsError(
            f"{player!r} matched {len(matches)} players ({names}"
            + (", …" if len(matches) > 6 else "")
            + "). Pass player_id, or a more specific name."
        )
    row = matches[0]
    return str(row.get("person_id")), str(row.get("display_first_last"))


# ============================================================
# Public connector functions
# ============================================================


_ESPN_SEARCH = "https://site.api.espn.com/apis/common/v3/search"


def _espn_players(name: str, limit: int = 10) -> list[dict[str, Any]]:
    """NBA players from ESPN's search, for when stats.nba.com does not answer."""
    query = urllib.parse.urlencode(
        {"query": name, "type": "player", "sport": "basketball", "league": "nba", "limit": limit}
    )
    raw, err = _http_fetch(
        f"{_ESPN_SEARCH}?{query}",
        headers={"User-Agent": _USER_AGENT},
        rate_limiter=_espn_rate_limiter,
        timeout=8,
        max_retries=1,
    )
    if err or not raw:
        return []
    try:
        data = json.loads(raw.decode())
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
        return []
    players = []
    for item in data.get("items") or []:
        if item.get("type") != "player" or not item.get("id"):
            continue
        slugs = {
            str((rel.get("core") or {}).get("slug") or "").lower() for rel in item.get("leagueRelationships") or []
        }
        if slugs and "nba" not in slugs:
            continue
        players.append({"espn_athlete_id": str(item["id"]), "name": item.get("displayName")})
    return players


@_guard
def find_nba_player(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    name = params.get("name")
    if not name:
        raise _NbaStatsError("name is required")
    try:
        registry = _all_players(timeout=_REGISTRY_FALLBACK_TIMEOUT)
    except _NbaStatsThrottled:
        # stats.nba.com tarpits datacenter IPs. ESPN still knows the players:
        # its ids serve the ESPN-backed tools (get_player_stats), not get_nbastats_*.
        players = _espn_players(str(name).strip())
        if not players:
            raise
        return {
            "provider": "espn",
            "query": name,
            "players": players,
            "count": len(players),
            "note": (
                "stats.nba.com did not answer, so these are ESPN athlete ids from ESPN's search: "
                "use them with get_player_stats. They are not NBA.com ids, so get_nbastats_* "
                "functions cannot take them."
            ),
        }
    matches = [
        {
            "player_id": str(row.get("person_id", "")),
            "name": row.get("display_first_last"),
            "is_active": row.get("rosterstatus") == 1,
            "team": row.get("team_abbreviation") or None,
            "from_year": row.get("from_year"),
            "to_year": row.get("to_year"),
        }
        for row in _named_players(registry, str(name).strip())
    ]
    return {
        "provider": "nba-stats",
        "query": name,
        "players": matches,
        "count": len(matches),
    }


def _player_game_log(person_id: str, season: str, season_type: str) -> list[dict[str, Any]]:
    """One player's games from playergamelog, in leaguegamelog's row form.

    A few KB, where leaguegamelog's player rows are the whole league (~26k rows,
    ~5 MB a season). This endpoint names no team and dates games "Apr 11, 2025",
    newest first; rows gain team_abbreviation (from matchup), an ISO game_date,
    and date order.
    """
    data = _request(
        "playergamelog",
        {
            "DateFrom": "",
            "DateTo": "",
            "LeagueID": "00",
            "PlayerID": person_id,
            "Season": season,
            "SeasonType": season_type,
        },
    )
    rows = _records(data, "PlayerGameLog")
    for row in rows:
        try:
            row["game_date"] = datetime.strptime(str(row.get("game_date")), "%b %d, %Y").strftime("%Y-%m-%d")
        except ValueError:
            pass
        row["team_abbreviation"] = str(row.get("matchup") or "").split(" ")[0] or None
    rows.sort(key=lambda r: (str(r.get("game_date")), str(r.get("game_id"))))
    return rows


@_guard
def get_nbastats_game_log(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season = _season_str(params.get("season"))
    season_type = _season_type(params.get("season_type"))
    raw_team = params.get("team")
    team = _normalize_team(raw_team)
    raw_player = params.get("player")
    mode = params.get("player_or_team")
    if mode is None and raw_player is not None:
        mode = "player"
    if _lookup(_PLAYER_OR_TEAM, mode, "team", "player_or_team") == "P":
        return _game_log_players(params, season, season_type, raw_team, team, raw_player)
    if raw_player is not None:
        raise _NbaStatsError("player selects player rows; pass player_or_team='player' (or omit it) with player.")

    data = _request(
        "leaguegamelog",
        {
            "Counter": 0,
            "DateFrom": "",
            "DateTo": "",
            "Direction": "ASC",
            "LeagueID": "00",
            "PlayerOrTeam": "T",
            "Season": season,
            "SeasonType": season_type,
            "Sorter": "DATE",
        },
    )
    rows = _records(data, "LeagueGameLog")
    if team is not None:
        rows = [r for r in rows if str(r.get("team_abbreviation", "")).upper() == team]
    _with_espn_abbreviation(rows)
    total = len(rows)
    rows, shaping = shape_rows(rows, params, identity=_GAME_LOG_IDENTITY)

    result = {
        "provider": "nba-stats",
        "season": season,
        "season_type": season_type,
        "team": team,
        "games": rows,
        "count": len(rows),
        **shaping,
    }
    warnings = _team_warnings(team, raw_team, total)
    if warnings:
        result["warnings"] = warnings
    return result


def _matchup_sides(matchup: Any) -> tuple[str | None, str | None]:
    """``"LAL vs. HOU"`` -> ``("HOU", "home")``; ``"LAL @ HOU"`` -> ``("HOU", "away")``."""
    match = re.fullmatch(r"\s*\S+\s+(vs\.|@)\s+(\S+)\s*", str(matchup or ""))
    if not match:
        return None, None
    return match.group(2), "home" if match.group(1) == "vs." else "away"


def _game_log_players(
    params: dict[str, Any],
    season: str,
    season_type: str,
    raw_team: Any,
    team: str | None,
    raw_player: Any,
) -> dict[str, Any]:
    """get_nbastats_game_log with player_or_team="player": one row per player per game."""
    person_id = display = None
    if raw_player is not None:
        text = str(raw_player).strip()
        person_id, display = _resolve_player(text, None) if text.isdigit() else _resolve_player(None, text)
        rows = _player_game_log(person_id, season, season_type)
    else:
        data = _request(
            "leaguegamelog",
            {
                "Counter": 0,
                "DateFrom": "",
                "DateTo": "",
                "Direction": "ASC",
                "LeagueID": "00",
                "PlayerOrTeam": "P",
                "Season": season,
                "SeasonType": season_type,
                "Sorter": "DATE",
            },
        )
        rows = _records(data, "LeagueGameLog")
    if team is not None:
        rows = [r for r in rows if str(r.get("team_abbreviation", "")).upper() == team]
    _with_espn_abbreviation(rows)
    for row in rows:
        row["opponent"], row["home_away"] = _matchup_sides(row.get("matchup"))
    total = len(rows)
    rows, shaping = shape_rows(rows, params, identity=_PLAYER_GAME_LOG_IDENTITY)

    result = {
        "provider": "nba-stats",
        "season": season,
        "season_type": season_type,
        "player_or_team": "player",
        "team": team,
        "games": rows,
        "count": len(rows),
        **shaping,
    }
    if person_id is not None:
        result["player_id"] = person_id
        result["player"] = display
    warnings = _team_warnings(team, raw_team, total)
    if person_id is not None and not total and team is None:
        warnings.append(f"player {display!r} has no {season_type} games in {season}")
    if warnings:
        result["warnings"] = warnings
    return result


@_guard
def get_nbastats_player_career(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    per_mode = _lookup(_PER_MODES, params.get("per_mode"), "totals", "per_mode")
    person_id, display = _resolve_player(params.get("player_id"), params.get("player"))

    data = _request(
        "playercareerstats",
        {"LeagueID": "00", "PerMode": per_mode, "PlayerID": person_id},
    )
    seasons = _records(data, "SeasonTotalsRegularSeason")
    _with_espn_abbreviation(seasons)
    career = _records(data, "CareerTotalsRegularSeason")

    return {
        "provider": "nba-stats",
        "player_id": person_id,
        "player": display,
        "per_mode": per_mode,
        "seasons": seasons,
        "career_totals": career[0] if career else None,
        "count": len(seasons),
    }


@_guard
def get_nbastats_team_stats(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season = _season_str(params.get("season"))
    season_type = _season_type(params.get("season_type"))
    measure = _lookup(_MEASURE_TYPES, params.get("measure"), "base", "measure")
    per_mode = _lookup(_PER_MODES, params.get("per_mode"), "totals", "per_mode")
    raw_team = params.get("team")
    team = _normalize_team(raw_team)
    clutch = params.get("_clutch") is True

    # This endpoint rejects requests missing any of these keys, even blank ones.
    data = _request(
        "leaguedashteamclutch" if clutch else "leaguedashteamstats",
        {
            **(_CLUTCH_PARAMS if clutch else {}),
            "Conference": "",
            "DateFrom": "",
            "DateTo": "",
            "Division": "",
            "GameScope": "",
            "GameSegment": "",
            "LastNGames": 0,
            "LeagueID": "00",
            "Location": "",
            "MeasureType": measure,
            "Month": 0,
            "OpponentTeamID": 0,
            "Outcome": "",
            "PORound": "",
            "PaceAdjust": "N",
            "PerMode": per_mode,
            "Period": 0,
            "PlayerExperience": "",
            "PlayerPosition": "",
            "PlusMinus": "N",
            "Rank": "N",
            "Season": season,
            "SeasonSegment": "",
            "SeasonType": season_type,
            "ShotClockRange": "",
            "StarterBench": "",
            "TeamID": "",
            "TwoWay": "",
            "VsConference": "",
            "VsDivision": "",
        },
    )
    rows = _records(data, "LeagueDashTeamClutch" if clutch else "LeagueDashTeamStats")
    # This table names teams rather than abbreviating them; match on either.
    if team is not None:
        wanted_name = None
        for abbr, name in _team_names().items():
            if abbr == team:
                wanted_name = name
                break
        rows = [
            r
            for r in rows
            if str(r.get("team_abbreviation", "")).upper() == team
            or (wanted_name and r.get("team_name") == wanted_name)
        ]
    for row in rows:
        abbr = _name_to_abbr(row.get("team_name"))
        if abbr:
            row.setdefault("team_abbreviation", abbr)
    _with_espn_abbreviation(rows)
    total = len(rows)
    rows, shaping = shape_rows(rows, params, identity=_TEAM_STATS_IDENTITY)

    result = {
        "provider": "nba-stats",
        "season": season,
        "season_type": season_type,
        "measure": measure,
        "per_mode": per_mode,
        **({"clutch": _CLUTCH_DEFINITION} if clutch else {}),
        "team": team,
        "teams": rows,
        "count": len(rows),
        **shaping,
    }
    warnings = _team_warnings(team, raw_team, total)
    if warnings:
        result["warnings"] = warnings
    return result


# NBA.com's canonical franchise names by abbreviation — used to filter tables
# that carry names but not abbreviations.
_TEAM_NAMES = {
    "ATL": "Atlanta Hawks",
    "BOS": "Boston Celtics",
    "BKN": "Brooklyn Nets",
    "CHA": "Charlotte Hornets",
    "CHI": "Chicago Bulls",
    "CLE": "Cleveland Cavaliers",
    "DAL": "Dallas Mavericks",
    "DEN": "Denver Nuggets",
    "DET": "Detroit Pistons",
    "GSW": "Golden State Warriors",
    "HOU": "Houston Rockets",
    "IND": "Indiana Pacers",
    "LAC": "LA Clippers",
    "LAL": "Los Angeles Lakers",
    "MEM": "Memphis Grizzlies",
    "MIA": "Miami Heat",
    "MIL": "Milwaukee Bucks",
    "MIN": "Minnesota Timberwolves",
    "NOP": "New Orleans Pelicans",
    "NYK": "New York Knicks",
    "OKC": "Oklahoma City Thunder",
    "ORL": "Orlando Magic",
    "PHI": "Philadelphia 76ers",
    "PHX": "Phoenix Suns",
    "POR": "Portland Trail Blazers",
    "SAC": "Sacramento Kings",
    "SAS": "San Antonio Spurs",
    "TOR": "Toronto Raptors",
    "UTA": "Utah Jazz",
    "WAS": "Washington Wizards",
}


def _team_names() -> dict[str, str]:
    return _TEAM_NAMES


def _name_to_abbr(name: Any) -> str | None:
    for abbr, full in _TEAM_NAMES.items():
        if full == name:
            return abbr
    return None


def _iso_date(value: Any) -> Any:
    """shotchartdetail sends ``20241122``; game logs send ``2024-11-22``."""
    text = str(value or "")
    if re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return value


@_guard
def get_nba_game_matchup(request_data: dict[str, Any]) -> dict[str, Any]:
    """Date (US Eastern) and ESPN team abbreviations of an NBA game id.

    Lets the live commands find a game's ESPN event id when cdn.nba.com is
    unavailable. ``gameCode`` is ``"20241112/ATLBOS"`` (away then home).
    """
    game_id = _require_nba_game_id(request_data.get("params", {}).get("game_id"))
    summary = _request("boxscoresummaryv3", {"GameID": game_id}).get("boxScoreSummary") or {}
    code = str(summary.get("gameCode") or "")
    away = (summary.get("awayTeam") or {}).get("teamTricode")
    home = (summary.get("homeTeam") or {}).get("teamTricode")
    if not re.fullmatch(r"\d{8}/\w+", code) or not away or not home:
        raise _NbaStatsError(f"stats.nba.com has no game summary for game id {game_id!r}")
    return {
        "game_id": game_id,
        "date": _iso_date(code[:8]),
        "away": _NBA_TO_ESPN.get(away, away),
        "home": _NBA_TO_ESPN.get(home, home),
    }


@_guard
def get_nbastats_shot_chart(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season = _season_str(params.get("season"))
    season_type = _season_type(params.get("season_type"))
    person_id, display = _resolve_player(params.get("player_id"), params.get("player"))
    limit = params.get("limit")

    data = _request(
        "shotchartdetail",
        {
            "AheadBehind": "",
            "ClutchTime": "",
            "ContextFilter": "",
            "ContextMeasure": "FGA",
            "DateFrom": "",
            "DateTo": "",
            "EndPeriod": "",
            "EndRange": "",
            "GameID": "",
            "GameSegment": "",
            "LastNGames": 0,
            "LeagueID": "00",
            "Location": "",
            "Month": 0,
            "OpponentTeamID": 0,
            "Outcome": "",
            "Period": 0,
            "PlayerID": person_id,
            "PlayerPosition": "",
            "PointDiff": "",
            "Position": "",
            "RangeType": "",
            "RookieYear": "",
            "Season": season,
            "SeasonSegment": "",
            "SeasonType": season_type,
            "StartPeriod": "",
            "StartRange": "",
            "TeamID": 0,
            "VsConference": "",
            "VsDivision": "",
        },
    )
    rows = _records(data, "Shot_Chart_Detail")
    total = len(rows)

    shots = [
        {
            "game_id": r.get("game_id"),
            "game_date": _iso_date(r.get("game_date")),
            "period": r.get("period"),
            "minutes_remaining": r.get("minutes_remaining"),
            "seconds_remaining": r.get("seconds_remaining"),
            "action_type": r.get("action_type"),
            "shot_type": r.get("shot_type"),
            "shot_zone": r.get("shot_zone_basic"),
            "shot_area": r.get("shot_zone_area"),
            "shot_distance": r.get("shot_distance"),
            "loc_x": r.get("loc_x"),
            "loc_y": r.get("loc_y"),
            "made": r.get("shot_made_flag") == 1,
        }
        for r in rows
    ]
    shots, shaping = shape_rows(shots, params, identity=_SHOT_IDENTITY)
    result = {
        "provider": "nba-stats",
        "player_id": person_id,
        "player": display,
        "season": season,
        "season_type": season_type,
        "shots": shots,
        "count": len(shots),
        **shaping,
    }
    if limit is not None and total > len(shots):
        result["truncated"] = True
        result["warnings"] = [f"results truncated to limit={int(limit)} of {total} shots"]
    return result


@_guard
def get_nbastats_play_by_play(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    game_id = _require_nba_game_id(params.get("game_id"))
    limit = params.get("limit")

    data = _request(
        "playbyplayv3",
        {"EndPeriod": 0, "GameID": str(game_id), "StartPeriod": 0},
    )
    actions = (data.get("game") or {}).get("actions") or []
    total = len(actions)
    if limit is not None:
        actions = actions[: int(limit)]

    plays = [
        {
            "action_number": a.get("actionNumber"),
            "period": a.get("period"),
            "clock": a.get("clock"),
            "team": a.get("teamTricode") or None,
            "player": a.get("playerNameI") or None,
            "action_type": a.get("actionType"),
            "sub_type": a.get("subType") or None,
            "description": a.get("description"),
            "score_home": a.get("scoreHome"),
            "score_away": a.get("scoreAway"),
            "shot_value": a.get("shotValue") or None,
            "loc_x": a.get("xLegacy"),
            "loc_y": a.get("yLegacy"),
        }
        for a in actions
    ]
    result = {
        "provider": "nba-stats",
        "game_id": str(game_id),
        "plays": plays,
        "count": len(plays),
    }
    if limit is not None and total > len(plays):
        result["truncated"] = True
        result["warnings"] = [f"results truncated to limit={int(limit)} of {total} actions"]
    return result


def _normalize_box_team(side: dict[str, Any]) -> dict[str, Any]:
    abbr = side.get("teamTricode", "")
    players = [
        {
            "player_id": str(p.get("personId", "")),
            "name": f"{p.get('firstName', '')} {p.get('familyName', '')}".strip(),
            "position": p.get("position") or None,
            "minutes": p.get("minutes"),
            "stats": p.get("statistics") or {},
        }
        for p in side.get("players") or []
    ]
    return {
        "team_id": str(side.get("teamId", "")),
        "team": abbr,
        "team_abbreviation_espn": _NBA_TO_ESPN.get(abbr, abbr),
        "team_name": f"{side.get('teamCity', '')} {side.get('teamName', '')}".strip(),
        "stats": side.get("statistics") or {},
        "players": players,
    }


@_guard
def get_nbastats_advanced_boxscore(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    game_id = _require_nba_game_id(params.get("game_id"))

    data = _request(
        "boxscoreadvancedv3",
        {
            "EndPeriod": 0,
            "EndRange": 0,
            "GameID": str(game_id),
            "RangeType": 0,
            "StartPeriod": 0,
            "StartRange": 0,
        },
    )
    box = data.get("boxScoreAdvanced") or {}
    if not box:
        raise _NbaStatsError(f"No advanced box score for game_id {game_id!r}")

    return {
        "provider": "nba-stats",
        "game_id": str(box.get("gameId", game_id)),
        "home": _normalize_box_team(box.get("homeTeam") or {}),
        "away": _normalize_box_team(box.get("awayTeam") or {}),
    }


def _minimum(params: dict[str, Any], key: str) -> float | None:
    value = params.get(key)
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise _NbaStatsError(f"{key} must be a number") from exc
    if number < 0:
        raise _NbaStatsError(f"{key} must not be negative")
    return number


def _dashboard_params(season: str, season_type: str, measure: str, per_mode: str) -> dict[str, Any]:
    """The full parameter set the leaguedash* endpoints insist on, even blank."""
    return {
        "Conference": "",
        "DateFrom": "",
        "DateTo": "",
        "Division": "",
        "GameScope": "",
        "GameSegment": "",
        "LastNGames": 0,
        "LeagueID": "00",
        "Location": "",
        "MeasureType": measure,
        "Month": 0,
        "OpponentTeamID": 0,
        "Outcome": "",
        "PORound": "",
        "PaceAdjust": "N",
        "PerMode": per_mode,
        "Period": 0,
        "PlayerExperience": "",
        "PlayerPosition": "",
        "PlusMinus": "N",
        "Rank": "N",
        "Season": season,
        "SeasonSegment": "",
        "SeasonType": season_type,
        "ShotClockRange": "",
        "StarterBench": "",
        "TeamID": "",
        "TwoWay": "",
        "VsConference": "",
        "VsDivision": "",
    }


def _keep_team(rows: list[dict[str, Any]], team: str | None) -> list[dict[str, Any]]:
    if team is None:
        return rows
    return [r for r in rows if str(r.get("team_abbreviation", "")).upper() == team]


@_guard
def get_nbastats_lineups(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season = _season_str(params.get("season"))
    season_type = _season_type(params.get("season_type"))
    measure = _lookup(_MEASURE_TYPES, params.get("measure"), "base", "measure")
    per_mode = _lookup(_PER_MODES, params.get("per_mode"), "totals", "per_mode")
    try:
        group_size = int(params.get("group_size") or 5)
    except (TypeError, ValueError) as exc:
        raise _NbaStatsError("group_size must be 2, 3, 4 or 5") from exc
    if group_size not in (2, 3, 4, 5):
        raise _NbaStatsError("group_size must be 2, 3, 4 or 5")
    team = _normalize_team(params.get("team"))
    min_minutes = _minimum(params, "min_minutes")
    min_possessions = _minimum(params, "min_possessions")

    data = _request(
        "leaguedashlineups", {**_dashboard_params(season, season_type, measure, per_mode), "GroupQuantity": group_size}
    )
    rows = _keep_team(_records(data, "Lineups"), team)
    if min_minutes is not None:
        rows = [r for r in rows if (r.get("min") or 0) >= min_minutes]
    if min_possessions is not None:
        if rows and "poss" not in rows[0]:
            raise _NbaStatsError('min_possessions needs measure "advanced", which reports possessions')
        rows = [r for r in rows if (r.get("poss") or 0) >= min_possessions]
    _with_espn_abbreviation(rows)
    total = len(rows)
    rows, shaping = shape_rows(rows, params, identity=("group_name", "team_abbreviation"))
    return {
        "provider": "nba-stats",
        "season": season,
        "season_type": season_type,
        "measure": measure,
        "per_mode": per_mode,
        "group_size": group_size,
        "team": team,
        "matching": total,
        "lineups": rows,
        "count": len(rows),
        **shaping,
    }


@_guard
def get_nbastats_player_dashboard(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season = _season_str(params.get("season"))
    season_type = _season_type(params.get("season_type"))
    measure = _lookup(_PLAYER_MEASURE_TYPES, params.get("measure"), "base", "measure")
    per_mode = _lookup(_PER_MODES, params.get("per_mode"), "per_game", "per_mode")
    team = _normalize_team(params.get("team"))
    min_mpg = _minimum(params, "min_minutes_per_game")
    min_games = _minimum(params, "min_games")

    data = _request("leaguedashplayerstats", _dashboard_params(season, season_type, measure, per_mode))
    rows = _keep_team(_records(data, "LeagueDashPlayerStats"), team)
    # The usage table reports season-total minutes whatever PerMode asks, so
    # minutes per game come from minutes / games whenever the table is not per game.
    per_game_minutes = per_mode == "PerGame" and measure != "Usage"
    for row in rows:
        games = row.get("gp") or 0
        row["min_per_game"] = (
            (row.get("min") or 0) if per_game_minutes else round((row.get("min") or 0) / games, 1) if games else 0
        )
    if min_mpg is not None:
        rows = [r for r in rows if r["min_per_game"] >= min_mpg]
    if min_games is not None:
        rows = [r for r in rows if (r.get("gp") or 0) >= min_games]
    _with_espn_abbreviation(rows)
    total = len(rows)
    rows, shaping = shape_rows(rows, params, identity=("player_name", "team_abbreviation"))
    return {
        "provider": "nba-stats",
        "season": season,
        "season_type": season_type,
        "measure": measure,
        "per_mode": per_mode,
        "team": team,
        "matching": total,
        "players": rows,
        "count": len(rows),
        **shaping,
    }


@_guard
def get_nbastats_team_clutch(request_data: dict[str, Any]) -> dict[str, Any]:
    """League team stats over clutch minutes only (the NBA's definition)."""
    params = {**request_data.get("params", {}), "_clutch": True}
    return get_nbastats_team_stats({"params": params})
