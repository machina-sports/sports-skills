"""NHL API (api-web.nhle.com) connector — direct HTTP, stdlib only.

Covers the analytics layer ESPN's public endpoints do not provide: play-by-play
with on-ice shot coordinates, career and season-by-season player totals across
leagues, skater and goalie leaders, and schedules/standings reaching back to
the Original Six era. Same role the nflverse, NBA Stats, and MLB Stats
backends play for their sports.

This is the NHL's current API. The retired ``statsapi.web.nhl.com`` — which
most community documentation still describes — no longer resolves at all.
"""

from __future__ import annotations

import functools
import json
import logging
import re
import unicodedata
import urllib.parse
from datetime import datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from typing import Any

from sports_skills._espn_base import (
    RateLimiter,
    _cache_get,
    _cache_set,
    _http_fetch,
    epoch_seconds,
    espn_team_code,
)
from sports_skills._names import people, surname
from sports_skills._shaping import ShapingError, parse_limit, shape_rows

logger = logging.getLogger("sports_skills.nhl._stats")

_API_BASE = "https://api-web.nhle.com/v1"
_SEARCH_BASE = "https://search.d3.nhle.com/api/v1"


def _default_user_agent() -> str:
    """An honest project User-Agent.

    api-web.nhle.com accepts nearly any client but rejects exactly the
    ``Python-urllib/*`` prefix — the third distinct edge policy in this package
    (ESPN's site.api *requires* that prefix; stats.nba.com wants a browser plus
    client hints). So this connector must not share the ESPN User-Agent, and
    since anything else passes, it identifies itself truthfully.
    """
    try:
        pkg_version = _pkg_version("sports-skills")
    except PackageNotFoundError:
        pkg_version = "dev"
    return f"sports-skills/{pkg_version} (+https://github.com/machina-sports/sports-skills)"


_NHL_HEADERS = {"User-Agent": _default_user_agent()}

_nhl_rate_limiter = RateLimiter(max_tokens=2, refill_rate=2.0)

_TIMEOUT = 15

# ESPN and the NHL disagree on five team abbreviations. Both spellings are
# accepted everywhere a team filter exists; rows carry both systems so results
# can be joined against the ESPN-backed functions in this module.
_ESPN_TO_NHL = {"LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL", "UTAH": "UTA"}
_NHL_TO_ESPN = {v: k for k, v in _ESPN_TO_NHL.items()}

# NHL game-type codes used by the leaders and schedule endpoints.
_SEASON_TYPES = {"regular": 2, "playoffs": 3}

_SKATER_CATEGORIES = ("goals", "assists", "points", "plusMinus", "penaltyMins", "toi", "faceoffLeaders")
_GOALIE_CATEGORIES = ("wins", "shutouts", "savePctg", "goalsAgainstAverage")

# Columns ``fields`` always keeps, so a trimmed row still says what it describes.
_GAME_LOG_IDENTITY = ("game_id", "game_date", "team_abbreviation", "opponent")

# Game-log keys that become row columns rather than part of the ``stats`` bag.
_GAME_LOG_META = (
    "gameId", "gameDate", "teamAbbrev", "homeRoadFlag", "opponentAbbrev",
    "commonName", "opponentCommonName",
)


class _NhlStatsError(Exception):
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
        except (_NhlStatsError, ShapingError) as exc:
            return {"error": True, "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 — surface, never crash the agent
            logger.debug("nhl-stats call failed", exc_info=True)
            return {
                "error": True,
                "message": f"NHL Stats backend error ({type(exc).__name__}): {exc}",
            }

    return wrapper


def _request(url: str, ttl: int = 600) -> dict[str, Any] | list:
    """Fetch one NHL API URL. Rate-limited and cached."""
    cached = _cache_get(f"nhlstats:{url}")
    if cached is not None:
        return cached
    raw, err = _http_fetch(url, headers=_NHL_HEADERS, rate_limiter=_nhl_rate_limiter, timeout=_TIMEOUT)
    if err:
        raise _NhlStatsError(err.get("message", "request failed"))
    try:
        data = json.loads(raw.decode())
    except (json.JSONDecodeError, ValueError) as exc:
        raise _NhlStatsError("the NHL API returned invalid JSON") from exc
    _cache_set(f"nhlstats:{url}", data, ttl=ttl)
    return data


def day_marks(day: str) -> tuple[int, dict[str, list[tuple[str, str, int]]]]:
    """A day's goals counted, and every player's points and assists: ``{"points": [(player, club, value)]}``.

    One quick try: a scoreboard waits for it. The shootout's deciding goal is in the count, as it is in
    the score, and is nobody's point.
    """
    digits = day.replace("-", "")
    url = f"{_API_BASE}/score/{digits[:4]}-{digits[4:6]}-{digits[6:]}"
    raw, err = _http_fetch(url, headers=_NHL_HEADERS, rate_limiter=_nhl_rate_limiter, timeout=2, max_retries=0)
    if err:
        raise _NhlStatsError(err.get("message", "request failed"))
    count, names, clubs = 0, {}, {}
    marks: dict[str, dict[Any, int]] = {"points": {}, "assists": {}}
    for game in json.loads(raw.decode())["games"]:
        club = {game[side]["abbrev"]: _default(game[side]["name"]) for side in ("awayTeam", "homeTeam")}
        for goal in game.get("goals") or []:
            count += 1
            if goal["periodDescriptor"]["periodType"] == "SO":
                continue
            names[goal["playerId"]] = f"{_default(goal['firstName'])} {_default(goal['lastName'])}"
            for player, earned in [(goal, ("points",)), *((helper, ("points", "assists")) for helper in goal.get("assists") or [])]:
                key = player["playerId"]
                names.setdefault(key, _default(player["name"]))
                clubs[key] = club[goal["teamAbbrev"]]
                for name in earned:
                    marks[name][key] = marks[name].get(key, 0) + 1
    return count, {name: [(names[key], clubs[key], value) for key, value in players.items()] for name, players in marks.items()}


def _current_season_start_year() -> int:
    """The season identified by its starting year (Oct-June)."""
    now = datetime.now()
    return now.year if now.month >= 9 else now.year - 1


def _season_str(season: Any) -> str:
    """Coerce a season into the NHL's eight-digit form ("20242025").

    Accepts the starting year (2024 or "2024") or the eight-digit form.
    """
    if season is None:
        season = _current_season_start_year()
    text = str(season).strip()
    if re.fullmatch(r"\d{8}", text):
        start, end = int(text[:4]), int(text[4:])
        if end != start + 1:
            raise _NhlStatsError(
                f"Invalid season {season!r}: the two halves must be consecutive "
                "years (e.g. 20242025)."
            )
        return text
    if re.fullmatch(r"\d{4}", text):
        year = int(text)
        return f"{year}{year + 1}"
    raise _NhlStatsError(
        f"Invalid season {season!r}. Pass the starting year (e.g. 2024) or the "
        "NHL form (e.g. '20242025')."
    )


def _require_game_id(game_id: Any) -> str:
    """Validate the NHL's ten-digit game id, catching ESPN event ids early.

    NHL ids encode season, game type, and game number (e.g. ``2023030417`` is
    the 2023-24 playoffs, series game 417). ESPN event ids are nine digits
    starting with 4 — the natural mix-up given both id systems live here.
    """
    if not game_id:
        raise _NhlStatsError(
            "game_id is required — the 10-digit NHL game id from "
            "get_nhlstats_schedule (e.g. '2023030417'), not an ESPN event id."
        )
    text = str(game_id).strip()
    if re.fullmatch(r"4\d{8}", text):
        raise _NhlStatsError(
            f"{game_id!r} looks like an ESPN event id. Pass the NHL game id from "
            "get_nhlstats_schedule instead — join via game date plus team "
            "abbreviations; the two id systems share nothing."
        )
    if not re.fullmatch(r"\d{10}", text):
        raise _NhlStatsError(
            f"Invalid NHL game id {game_id!r}. Expected the 10-digit id from "
            "get_nhlstats_schedule (e.g. '2023030417')."
        )
    return text


def _normalize_team(team: Any) -> str | None:
    """A team's abbreviation or name as the NHL's abbreviation (accepts ESPN's)."""
    if team is None:
        return None
    value, unknown = espn_team_code("hockey/nhl", team)
    if unknown:
        raise _NhlStatsError(unknown["message"])
    return _ESPN_TO_NHL.get(value, value)


def _annotate_abbrs(row: dict[str, Any], abbr: Any) -> None:
    if abbr:
        text = str(abbr)
        row["team_abbreviation"] = text
        row["team_abbreviation_espn"] = _NHL_TO_ESPN.get(text, text)


def _fold(text: Any) -> str:
    """Lowercase and strip diacritics for name matching."""
    normalized = unicodedata.normalize("NFKD", str(text))
    return normalized.encode("ascii", "ignore").decode().lower()


def short_name(name: str) -> str:
    """``"a laferriere"`` for "Alex Laferriere" and for "A. Laferriere": the NHL's goals name who assisted by the initial."""
    first, _, last = _fold(name).partition(" ")
    return f"{first[:1]} {last}"


def _default(value: Any) -> Any:
    """Unwrap the NHL API's ``{"default": ...}`` localized-string wrapper."""
    if isinstance(value, dict):
        return value.get("default")
    return value


# ============================================================
# Public connector functions
# ============================================================


@_guard
def find_nhl_player(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    name = params.get("name")
    if not name:
        raise _NhlStatsError("name is required")

    def search(text, limit):
        query = urllib.parse.urlencode({"culture": "en-us", "limit": limit, "q": text})
        data = _request(f"{_SEARCH_BASE}/search/player?{query}")
        return data if isinstance(data, list) else []

    found = search(str(name), 20)
    needle = _fold(str(name).strip())
    if not any(needle in _fold(p.get("name", "")) for p in found) and surname(name):  # "Mitchell Marner"
        found = people(name, search(surname(name), 100), active="active") or found
    # The search puts "Mitch Holmberg" before "Mitch Marner": who has the name goes first, and of those who still plays.
    found.sort(key=lambda p: (needle not in _fold(p.get("name", "")), not p.get("active")))
    players = []
    for p in found:
        row = {
            "player_id": str(p.get("playerId", "")),
            "name": p.get("name"),
            "is_active": bool(p.get("active")),
            "position": p.get("positionCode"),
            "sweater": p.get("sweaterNumber"),
        }
        _annotate_abbrs(row, p.get("teamAbbrev"))
        players.append(row)
    return {
        "provider": "nhl-stats",
        "query": name,
        "players": players,
        "count": len(players),
    }


def _resolve_player(player_id: Any, player: Any) -> str:
    """Return a person id from an id or a name query."""
    if player_id is not None:
        return str(player_id)
    if not player:
        raise _NhlStatsError("Pass player_id or player (a name to search for).")
    result = find_nhl_player({"params": {"name": player}})
    if result.get("error"):
        raise _NhlStatsError(str(result.get("message")))
    needle = _fold(str(player).strip())
    matches = [p for p in result.get("players", []) if needle in _fold(p.get("name", ""))]
    matches = matches or people(player, result.get("players", []))
    if not matches:
        raise _NhlStatsError(
            f"No NHL player matched {player!r}. Try find_nhl_player to search the registry."
        )
    if len(matches) > 1:
        names = ", ".join(str(m.get("name")) for m in matches[:6])
        raise _NhlStatsError(
            f"{player!r} matched {len(matches)} players ({names}"
            + (", …" if len(matches) > 6 else "")
            + "). Pass player_id, or a more specific name."
        )
    return str(matches[0]["player_id"])


def _normalize_score_game(game: dict[str, Any]) -> dict[str, Any]:
    away, home = game.get("awayTeam") or {}, game.get("homeTeam") or {}
    row = {
        "game_id": str(game.get("id", "")),
        "game_date": game.get("gameDate"),
        "start_time": game.get("startTimeUTC"),
        "start_ts": epoch_seconds(game.get("startTimeUTC")),
        "venue_timezone": game.get("venueTimezone"),
        "venue_utc_offset": game.get("venueUTCOffset"),
        "season": str(game.get("season", "")),
        "game_type": game.get("gameType"),
        "status": game.get("gameState"),
        # How a final was decided: "REG", "OT" or "SO" (null until final). A
        # shootout winner's score includes the one goal the NHL credits for
        # the shootout, as in the official result (PHI 2-1 SO at TBL).
        "decided_by": (game.get("gameOutcome") or {}).get("lastPeriodType"),
        "away_team": _default(away.get("name")) or away.get("abbrev"),
        "home_team": _default(home.get("name")) or home.get("abbrev"),
        "away_abbreviation": away.get("abbrev"),
        "home_abbreviation": home.get("abbrev"),
        "away_score": away.get("score"),
        "home_score": home.get("score"),
        "venue": _default(game.get("venue")),
    }
    return row


@_guard
def get_nhlstats_schedule(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    date = params.get("date")
    raw_team = params.get("team")
    team = _normalize_team(raw_team)

    if team is not None:
        season = _season_str(params.get("season"))
        data = _request(f"{_API_BASE}/club-schedule-season/{team}/{season}")
        games = [_normalize_score_game(g) for g in data.get("games", [])]
        for row in games:
            _annotate_abbrs(row, team)
        result = {
            "provider": "nhl-stats",
            "season": season,
            "team": team,
            "games": games,
            "count": len(games),
        }
        if not games:
            result["warnings"] = [
                f"no games for {team!r} in {season} — the franchise may not have "
                "existed under this abbreviation that season"
            ]
        return result

    if date is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
        raise _NhlStatsError(f"Invalid date {date!r}. Use YYYY-MM-DD.")
    data = _request(f"{_API_BASE}/score/{date}" if date else f"{_API_BASE}/score/now")
    games = [_normalize_score_game(g) for g in data.get("games", [])]
    return {
        "provider": "nhl-stats",
        "date": date or data.get("currentDate"),
        "games": games,
        "count": len(games),
    }


def _with_nhl_totals(seasons: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add a combined ``team: "TOTAL"`` NHL row after each season/game type split across teams.

    A player traded mid-season has one NHL row per team. The total sums the
    counting stats (integers); rate stats (percentages, averages, TOI strings)
    are left out rather than guessed.
    """
    groups: dict[tuple[str, Any], list[dict[str, Any]]] = {}
    for row in seasons:
        if row["is_nhl"]:
            groups.setdefault((row["season"], row["game_type"]), []).append(row)
    out = []
    for row in seasons:
        out.append(row)
        group = groups.get((row["season"], row["game_type"])) if row["is_nhl"] else None
        if not group or len(group) < 2 or row is not group[-1]:
            continue
        totals: dict[str, int] = {}
        for part in group:
            for k, v in part["stats"].items():
                if k != "sequence" and isinstance(v, int) and not isinstance(v, bool):
                    totals[k] = totals.get(k, 0) + v
        out.append(
            {
                "season": row["season"],
                "league": "NHL",
                "is_nhl": True,
                "is_total": True,
                "team": "TOTAL",
                "teams": [part["team"] for part in group],
                "game_type": row["game_type"],
                "stats": totals,
            }
        )
    return out


@_guard
def get_nhlstats_player_stats(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    person_id = _resolve_player(params.get("player_id"), params.get("player"))

    data = _request(f"{_API_BASE}/player/{person_id}/landing")
    seasons = []
    for row in data.get("seasonTotals", []):
        seasons.append(
            {
                "season": str(row.get("season", "")),
                "league": row.get("leagueAbbrev"),
                "is_nhl": row.get("leagueAbbrev") == "NHL",
                "is_total": False,
                "team": _default(row.get("teamName")),
                "game_type": row.get("gameTypeId"),
                "stats": {
                    k: v
                    for k, v in row.items()
                    if k not in ("season", "leagueAbbrev", "teamName", "gameTypeId", "teamCommonName", "teamPlaceNameWithPreposition")
                },
            }
        )
    seasons = _with_nhl_totals(seasons)
    career = (data.get("careerTotals") or {}).get("regularSeason") or {}
    row = {
        "provider": "nhl-stats",
        "player_id": str(data.get("playerId", person_id)),
        "player": f"{_default(data.get('firstName')) or ''} {_default(data.get('lastName')) or ''}".strip(),
        "position": data.get("position"),
        "is_active": bool(data.get("isActive")),
        "seasons": seasons,
        "career_totals": career or None,
        "count": len(seasons),
    }
    _annotate_abbrs(row, data.get("currentTeamAbbrev"))
    return row


@_guard
def get_nhlstats_player_game_log(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    person_id = _resolve_player(params.get("player_id"), params.get("player"))
    season = _season_str(params.get("season"))
    type_key = str(params.get("season_type") or "regular").strip().lower()
    if type_key not in _SEASON_TYPES:
        raise _NhlStatsError(
            f"Invalid season_type {params.get('season_type')!r}. Valid values: regular, playoffs"
        )

    data = _request(f"{_API_BASE}/player/{person_id}/game-log/{season}/{_SEASON_TYPES[type_key]}")
    log = sorted(data.get("gameLog") or [], key=lambda g: (str(g.get("gameDate")), g.get("gameId") or 0))

    # The game log carries no score, so results come from each team's schedule
    # (one cached request per team the player played for that season).
    warnings = []
    finals: dict[int, dict[str, Any]] = {}
    for team in sorted({str(g["teamAbbrev"]) for g in log if g.get("teamAbbrev")}):
        try:
            schedule = _request(f"{_API_BASE}/club-schedule-season/{team}/{season}")
        except _NhlStatsError as exc:
            warnings.append(f"no results for {team} games: its schedule could not be read ({exc})")
            continue
        for game in schedule.get("games", []):
            if game.get("gameState") in ("OFF", "FINAL"):
                finals[game.get("id")] = game

    games = []
    for g in log:
        home = g.get("homeRoadFlag") == "H"
        row = {
            "game_id": str(g.get("gameId", "")),
            "game_date": g.get("gameDate"),
            "opponent": g.get("opponentAbbrev"),
            "home_away": {"H": "home", "R": "away"}.get(g.get("homeRoadFlag")),
            "result": None,
            "decided_by": None,
            "team_score": None,
            "opponent_score": None,
        }
        final = finals.get(g.get("gameId"))
        if final:
            ours = (final.get("homeTeam") if home else final.get("awayTeam")) or {}
            theirs = (final.get("awayTeam") if home else final.get("homeTeam")) or {}
            if ours.get("score") is not None and theirs.get("score") is not None:
                row["team_score"], row["opponent_score"] = ours["score"], theirs["score"]
                row["result"] = "W" if ours["score"] > theirs["score"] else "L"
                row["decided_by"] = (final.get("gameOutcome") or {}).get("lastPeriodType")
        _annotate_abbrs(row, g.get("teamAbbrev"))
        row["stats"] = {k: v for k, v in g.items() if k not in _GAME_LOG_META}
        games.append(row)

    total = len(games)
    games, shaping = shape_rows(games, params, identity=_GAME_LOG_IDENTITY, nested="stats")
    result = {
        "provider": "nhl-stats",
        "player_id": person_id,
        "season": season,
        "season_type": type_key,
        "games": games,
        "count": len(games),
        **shaping,
    }
    if not total:
        warnings.append(f"no {type_key} games for player {person_id} in {season}")
    if warnings:
        result["warnings"] = warnings
    return result


@_guard
def get_nhlstats_play_by_play(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    game_id = _require_game_id(params.get("game_id"))
    limit = params.get("limit")

    data = _request(f"{_API_BASE}/gamecenter/{game_id}/play-by-play")
    names = {}
    teams = {}
    for spot in data.get("rosterSpots", []):
        pid = spot.get("playerId")
        if pid is not None:
            names[pid] = f"{_default(spot.get('firstName')) or ''} {_default(spot.get('lastName')) or ''}".strip()
            teams[pid] = spot.get("teamId")

    all_plays = data.get("plays", [])
    total = len(all_plays)
    if limit is not None:
        all_plays = all_plays[: int(limit)]

    plays = []
    for p in all_plays:
        det = p.get("details") or {}
        row = {
            "period": (p.get("periodDescriptor") or {}).get("number"),
            "time_in_period": p.get("timeInPeriod"),
            "event": p.get("typeDescKey"),
            "team_id": det.get("eventOwnerTeamId"),
            "x": det.get("xCoord"),
            "y": det.get("yCoord"),
            "zone": det.get("zoneCode"),
            "shot_type": det.get("shotType"),
            "player": names.get(
                det.get("scoringPlayerId")
                or det.get("shootingPlayerId")
                or det.get("hittingPlayerId")
                or det.get("playerId")
                or det.get("committedByPlayerId")
                or det.get("winningPlayerId")
            ),
            "away_score": det.get("awayScore"),
            "home_score": det.get("homeScore"),
        }
        if p.get("typeDescKey") == "blocked-shot":
            # team_id/player are the shooter's (the NHL's eventOwnerTeamId); the
            # box score credits the block to the defending player, so name him.
            blocker = det.get("blockingPlayerId")
            row["blocking_player"] = names.get(blocker)
            row["blocking_team_id"] = teams.get(blocker)
        elif p.get("typeDescKey") == "faceoff":
            # team_id/player are the winner's; name the player who lost the draw.
            loser = det.get("losingPlayerId")
            row["losing_player"] = names.get(loser)
            row["losing_team_id"] = teams.get(loser)
        plays.append(row)

    result = {
        "provider": "nhl-stats",
        "game_id": game_id,
        "plays": plays,
        "count": len(plays),
    }
    if limit is not None and total > len(plays):
        result["truncated"] = True
        result["warnings"] = [f"results truncated to limit={int(limit)} of {total} plays"]
    return result


def _normalize_box_side(side: dict[str, Any], stats: dict[str, Any]) -> dict[str, Any]:
    abbr = side.get("abbrev") or ""
    skaters = []
    for key in ("forwards", "defense"):
        for p in stats.get(key) or []:
            skaters.append(
                {
                    "player_id": str(p.get("playerId", "")),
                    "name": _default(p.get("name")),
                    "position": p.get("position"),
                    "stats": {k: v for k, v in p.items() if k not in ("playerId", "name", "position")},
                }
            )
    goalies = [
        {
            "player_id": str(p.get("playerId", "")),
            "name": _default(p.get("name")),
            "stats": {k: v for k, v in p.items() if k not in ("playerId", "name", "position")},
        }
        for p in stats.get("goalies") or []
    ]
    out = {
        "team_id": str(side.get("id", "")),
        "team_name": _default(side.get("commonName")) or _default(side.get("name")),
        "score": side.get("score"),
        "shots": side.get("sog"),
        "skaters": skaters,
        "goalies": goalies,
    }
    _annotate_abbrs(out, abbr)
    return out


@_guard
def get_nhlstats_boxscore(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    game_id = _require_game_id(params.get("game_id"))

    data = _request(f"{_API_BASE}/gamecenter/{game_id}/boxscore")
    player_stats = data.get("playerByGameStats") or {}
    if not player_stats:
        raise _NhlStatsError(f"No box score for game_id {game_id!r}")

    return {
        "provider": "nhl-stats",
        "game_id": game_id,
        "game_date": data.get("gameDate"),
        "decided_by": (data.get("gameOutcome") or {}).get("lastPeriodType"),
        "home": _normalize_box_side(data.get("homeTeam") or {}, player_stats.get("homeTeam") or {}),
        "away": _normalize_box_side(data.get("awayTeam") or {}, player_stats.get("awayTeam") or {}),
    }


_ATTEMPTS = ("shot-on-goal", "goal", "missed-shot", "blocked-shot")


def _attempt_counts(plays: list[dict[str, Any]], team_id: Any) -> dict[str, list[int]]:
    """``[for, against]`` shot attempts of one team in one game, shootout left out."""
    counts = {"corsi": [0, 0], "corsi_5v5": [0, 0], "fenwick_5v5": [0, 0]}
    for play in plays:
        event = play.get("typeDescKey")
        if event not in _ATTEMPTS or (play.get("periodDescriptor") or {}).get("periodType") == "SO":
            continue
        # The NHL files a blocked shot under the shooter's team.
        side = 0 if (play.get("details") or {}).get("eventOwnerTeamId") == team_id else 1
        counts["corsi"][side] += 1
        if play.get("situationCode") == "1551":  # five skaters a side, both goalies in
            counts["corsi_5v5"][side] += 1
            if event != "blocked-shot":
                counts["fenwick_5v5"][side] += 1
    return counts


def _records_attempts(plays: list[dict[str, Any]]) -> bool:
    """Whether a play-by-play logs every shot attempt with the skaters on the ice.

    Older games carry only a summary (goals, shots on goal, penalties) whose plays have no
    ``situationCode``; counting those would pass shots on goal off as all attempts.
    """
    return any(play.get("typeDescKey") in _ATTEMPTS and play.get("situationCode") for play in plays)


@_guard
def get_nhlstats_shot_attempts(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    team = _normalize_team(params.get("team"))
    if team is None:
        raise _NhlStatsError("team is required, e.g. 'SJS' or 'Sharks'")
    season_type = params.get("season_type") or "regular"
    if season_type not in _SEASON_TYPES:
        raise _NhlStatsError(f"Invalid season_type {season_type!r}. Use 'regular' or 'playoffs'.")
    wanted = parse_limit(params.get("games") or 10)
    season = _season_str(params.get("season"))
    schedule = _request(f"{_API_BASE}/club-schedule-season/{team}/{season}")
    played = [
        g for g in schedule.get("games", [])
        if g.get("gameType") == _SEASON_TYPES[season_type] and g.get("gameState") in ("OFF", "FINAL")
    ]
    if not played:
        raise _NhlStatsError(f"{team} has no finished {season_type} games in {season}")

    rows = []
    totals = {"corsi": [0, 0], "corsi_5v5": [0, 0], "fenwick_5v5": [0, 0]}
    for game in played[-wanted:]:
        home = (game.get("homeTeam") or {}).get("abbrev") == team
        own, opponent = (game["homeTeam"], game["awayTeam"]) if home else (game["awayTeam"], game["homeTeam"])
        # A finished game does not change.
        plays = _request(f"{_API_BASE}/gamecenter/{game['id']}/play-by-play", ttl=86400).get("plays")
        if not plays:
            raise _NhlStatsError(f"the NHL has no play-by-play for game {game['id']}")
        if not _records_attempts(plays):
            raise _NhlStatsError(
                f"the NHL's play-by-play for game {game['id']} ({season}) does not record shot attempts: it is a summary of "
                "goals, shots on goal and penalties without missed or blocked shots or the skaters on the ice, so its shot "
                "attempts cannot be counted"
            )
        counts = _attempt_counts(plays, own.get("id"))
        for key, (taken, allowed) in counts.items():
            totals[key][0] += taken
            totals[key][1] += allowed
        rows.append({
            "game_id": str(game["id"]),
            "game_date": game.get("gameDate"),
            "opponent": opponent.get("abbrev"),
            "home_away": "home" if home else "away",
            "corsi_5v5_for": counts["corsi_5v5"][0],
            "corsi_5v5_against": counts["corsi_5v5"][1],
        })

    def share(pair):
        return {
            "for": pair[0],
            "against": pair[1],
            "share_pct": round(100 * pair[0] / sum(pair), 1) if sum(pair) else None,
        }

    return {
        "provider": "nhl-stats",
        "team": team,
        "season": season,
        "season_type": season_type,
        "games_counted": len(rows),
        "games_played": len(played),
        "note": (
            f"Counted from the play-by-play of the last {len(rows)} of {len(played)} games. Corsi is all shot "
            "attempts; Fenwick leaves out blocked ones. Shootouts are not counted."
        ),
        **{key: share(pair) for key, pair in totals.items()},
        "games": rows,
    }


@_guard
def get_nhlstats_standings(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    date = params.get("date")
    if date is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
        raise _NhlStatsError(f"Invalid date {date!r}. Use YYYY-MM-DD.")

    data = _request(f"{_API_BASE}/standings/{date}" if date else f"{_API_BASE}/standings/now")
    rows = []
    for tr in data.get("standings", []):
        row = {
            "team_name": _default(tr.get("teamName")),
            "conference": tr.get("conferenceName"),
            "division": tr.get("divisionName"),
            "games_played": tr.get("gamesPlayed"),
            "wins": tr.get("wins"),
            "losses": tr.get("losses"),
            "ot_losses": tr.get("otLosses"),
            "points": tr.get("points"),
            "point_pct": tr.get("pointPctg"),
            "goal_differential": tr.get("goalDifferential"),
            "streak": f"{tr.get('streakCode', '')}{tr.get('streakCount', '')}" or None,
            "division_rank": tr.get("divisionSequence"),
            "wildcard_rank": tr.get("wildcardSequence"),
        }
        _annotate_abbrs(row, _default(tr.get("teamAbbrev")))
        rows.append(row)
    return {
        "provider": "nhl-stats",
        "date": date or data.get("standingsDateTimeUtc", "")[:10] or None,
        "teams": rows,
        "count": len(rows),
    }


@_guard
def get_nhlstats_leaders(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    position = str(params.get("position") or "skater").strip().lower()
    if position not in ("skater", "goalie"):
        raise _NhlStatsError(f"Invalid position {params.get('position')!r}. Valid values: skater, goalie")
    valid = _SKATER_CATEGORIES if position == "skater" else _GOALIE_CATEGORIES
    category = params.get("category") or ("points" if position == "skater" else "wins")
    if category not in valid:
        raise _NhlStatsError(
            f"Invalid category {category!r} for {position}. Valid values: {', '.join(valid)}"
        )
    limit = int(params.get("limit") or 10)

    season = params.get("season")
    season_type = params.get("season_type")
    if season is not None or season_type is not None:
        season = _season_str(season)
        type_key = str(season_type or "regular").strip().lower()
        if type_key not in _SEASON_TYPES:
            raise _NhlStatsError(
                f"Invalid season_type {season_type!r}. Valid values: regular, playoffs"
            )
        path = f"{position}-stats-leaders/{season}/{_SEASON_TYPES[type_key]}"
    else:
        path = f"{position}-stats-leaders/current"

    query = urllib.parse.urlencode({"categories": category, "limit": limit})
    data = _request(f"{_API_BASE}/{path}?{query}")
    leaders = []
    for entry in data.get(category, []):
        row = {
            "rank": len(leaders) + 1,
            "player_id": str(entry.get("id", "")),
            "player": f"{_default(entry.get('firstName')) or ''} {_default(entry.get('lastName')) or ''}".strip(),
            "position": entry.get("position"),
            "value": entry.get("value"),
        }
        _annotate_abbrs(row, entry.get("teamAbbrev"))
        leaders.append(row)
    return {
        "provider": "nhl-stats",
        "position": position,
        "category": category,
        "season": season,
        "leaders": leaders,
        "count": len(leaders),
    }


# ── NHL stats reports (api.nhle.com/stats/rest) ─────────────────
# The league's own stats site: per-season report tables with 5v5 splits, shot
# attempt shares (SAT = Corsi, USAT = Fenwick), zone starts, per-60 rates, hits,
# takeaways and giveaways — none of which the api-web endpoints above carry.

_STATS_REST_BASE = "https://api.nhle.com/stats/rest/en"
#: The API serves at most this many rows per request, whatever ``limit`` asks.
_STATS_REST_PAGE = 100
_STATS_REST_MAX_ROWS = 1000

#: Report -> default sort column, for skaters and for teams.
_SKATER_REPORTS = {
    "summary": "points",
    "realtime": "hits",
    "percentages": "satPercentage",
    "scoringRates": "pointsPer605v5",
    "puckPossessions": "satPct",
    "timeonice": "timeOnIce",
    "faceoffpercentages": "faceoffWinPct",
    "penalties": "penaltyMinutes",
}
_TEAM_REPORTS = {
    "summary": "points",
    "realtime": "hits",
    "percentages": "satPct",
    "summaryshooting": "satFor",
    "faceoffpercentages": "faceoffWinPct",
    "penalties": "penaltyMinutes",
    "powerplay": "powerPlayPct",
    "penaltykill": "penaltyKillPct",
}
_POSITION_FILTERS = {
    "F": 'positionCode!="D"',
    "D": 'positionCode="D"',
    "C": 'positionCode="C"',
    "L": 'positionCode="L"',
    "R": 'positionCode="R"',
}
_SORT_COLUMN = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")


def _stats_report(kind: str, params: dict[str, Any], reports: dict[str, str]) -> dict[str, Any]:
    by_lower = {name.lower(): name for name in reports}
    asked = str(params.get("report") or "summary").strip()
    report = by_lower.get(asked.lower())
    if report is None:
        raise _NhlStatsError(f"Invalid report {asked!r}. Valid values: {', '.join(reports)}")
    season = _season_str(params.get("season"))
    type_key = str(params.get("season_type") or "regular").strip().lower()
    if type_key not in _SEASON_TYPES:
        raise _NhlStatsError(f"Invalid season_type {params.get('season_type')!r}. Valid values: regular, playoffs")
    sort = str(params.get("sort") or reports[report]).strip()
    if not _SORT_COLUMN.match(sort):
        raise _NhlStatsError(f"Invalid sort {sort!r}: give one column name from the report, e.g. {reports[report]!r}")
    direction = str(params.get("direction") or "desc").strip().upper()
    if direction not in ("ASC", "DESC"):
        raise _NhlStatsError(f"Invalid direction {params.get('direction')!r}. Valid values: desc, asc")
    try:
        limit = int(params.get("limit") or 25)
        min_games = int(params["min_games"]) if params.get("min_games") not in (None, "") else None
    except (TypeError, ValueError) as exc:
        raise _NhlStatsError("limit and min_games must be whole numbers") from exc
    if not 1 <= limit <= _STATS_REST_MAX_ROWS:
        raise _NhlStatsError(f"limit must be between 1 and {_STATS_REST_MAX_ROWS}")
    if min_games is not None and min_games < 1:
        raise _NhlStatsError("min_games must be at least 1")

    cayenne = [f"seasonId={season}", f"gameTypeId={_SEASON_TYPES[type_key]}"]
    filters: dict[str, Any] = {}
    if kind == "skater":
        position = params.get("position")
        if position not in (None, ""):
            code = str(position).strip().upper()
            if code not in _POSITION_FILTERS:
                raise _NhlStatsError(f"Invalid position {position!r}. Valid values: F, D, C, L, R")
            cayenne.append(_POSITION_FILTERS[code])
            filters["position"] = code
        team = params.get("team")
        if team not in (None, ""):
            abbr = _normalize_team(team)
            if abbr is None or not re.fullmatch(r"[A-Z]{2,4}", abbr):
                raise _NhlStatsError(f"Invalid team {team!r}: give a team abbreviation such as CAR")
            # A player traded mid-season lists every club ("CAR,NYR") and does not match one club.
            cayenne.append(f'teamAbbrevs="{abbr}"')
            filters["team"] = abbr
    if min_games is not None:
        filters["min_games"] = min_games

    query: dict[str, Any] = {
        "cayenneExp": " and ".join(cayenne),
        "sort": json.dumps([{"property": sort, "direction": direction}]),
        "limit": _STATS_REST_PAGE,
    }
    if min_games is not None:
        query["factCayenneExp"] = f"gamesPlayed>={min_games}"

    rows: list[dict[str, Any]] = []
    total = 0
    start = 0
    while len(rows) < limit:
        try:
            page = _request(f"{_STATS_REST_BASE}/{kind}/{report}?{urllib.parse.urlencode({**query, 'start': start})}")
        except _NhlStatsError as refused:
            if "Unsupported request" not in str(refused):
                raise
            raise _NhlStatsError(
                "The NHL stats site refuses requests for this report. Shots, shot share and special teams by team: "
                "get_team_rankings. Faceoffs: get_team_stats for a team, get_nhlstats_leaders with category "
                "'faceoffLeaders' for players. A team's shot attempts (Corsi, Fenwick): get_nhlstats_shot_attempts. "
                "Zone starts and players' shot attempts have no other source here."
            ) from refused
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            raise _NhlStatsError("the NHL stats API returned an unexpected payload")
        total = int(page.get("total") or 0)
        batch = page["data"]
        rows.extend(batch)
        start += len(batch)
        if len(batch) < _STATS_REST_PAGE or start >= total:
            break
    rows = rows[:limit]
    if rows and sort not in rows[0]:
        raise _NhlStatsError(
            f"Report {report!r} has no column {sort!r}. Columns: {', '.join(sorted(rows[0]))}"
        )
    return {
        "provider": "nhl-stats",
        "report": report,
        "season": season,
        "season_type": type_key,
        "sort": sort,
        "direction": direction.lower(),
        "filters": filters,
        "total": total,
        "rows": [{"rank": index + 1, **row} for index, row in enumerate(rows)],
        "count": len(rows),
    }


@_guard
def get_nhlstats_skater_report(request_data: dict[str, Any]) -> dict[str, Any]:
    return _stats_report("skater", request_data.get("params", {}), _SKATER_REPORTS)


@_guard
def get_nhlstats_team_report(request_data: dict[str, Any]) -> dict[str, Any]:
    return _stats_report("team", request_data.get("params", {}), _TEAM_REPORTS)
