"""WNBA league dashboards from the NBA Stats API (LeagueID 10).

stats.nba.com serves the WNBA with the same endpoints as the NBA, keyed by
``LeagueID=10`` and a calendar-year season ("2026"). The request client,
headers, rate limit and error handling are the NBA module's; only the league,
the season form and the WNBA-specific derived columns live here.

Dates are game dates as stats.nba.com keeps them (US Eastern).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sports_skills._espn_base import espn_team, match_team
from sports_skills._shaping import shape_rows
from sports_skills.nba._stats import (
    _MEASURE_TYPES,
    _PER_MODES,
    _guard,
    _lookup,
    _NbaStatsError,
    _records,
    _request,
    _season_type,
)

_LEAGUE_ID = "10"
#: stats.nba.com's abbreviation where ESPN's differs.
_ESPN_TO_WNBA = {"GS": "GSV", "LA": "LAS", "LV": "LVA", "NY": "NYL", "POR": "PDX", "WSH": "WAS"}
_LOCATIONS = {"home": "Home", "road": "Road", "away": "Road"}
_PLAYER_MEASURES = {k: v for k, v in _MEASURE_TYPES.items() if k in ("base", "advanced", "misc", "scoring")}
_PER_MODES_WNBA = {k: v for k, v in _PER_MODES.items() if k in ("totals", "per_game")}
# Daryl Morey's basketball exponent, the one Pythagorean expectations commonly use.
_PYTHAGOREAN_EXPONENT = 13.91
_PLAYER_IDENTITY = ("player_id", "player_name", "team_abbreviation")
_TEAM_IDENTITY = ("team_id", "team_name")
_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def _season(value: Any) -> str:
    """WNBA seasons are calendar years; before May the latest one is last year's."""
    if value in (None, ""):
        now = datetime.now()
        return str(now.year if now.month >= 5 else now.year - 1)
    text = str(value).strip()
    if not re.fullmatch(r"\d{4}", text):
        raise _NbaStatsError(f"Invalid season {value!r}. Pass the year, e.g. 2026.")
    return text


def _stats_date(value: Any, what: str) -> str:
    """YYYY-MM-DD -> stats.nba.com's MM/DD/YYYY ("" when absent)."""
    if value in (None, ""):
        return ""
    match = _DATE.fullmatch(str(value).strip())
    if not match:
        raise _NbaStatsError(f"Invalid {what} {value!r}. Use YYYY-MM-DD.")
    year, month, day = match.groups()
    return f"{month}/{day}/{year}"


def _int(value: Any, what: str) -> int:
    if value in (None, ""):
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise _NbaStatsError(f"{what} must be a whole number, got {value!r}.") from None
    if number < 0:
        raise _NbaStatsError(f"{what} must not be negative.")
    return number


def _common(params: dict[str, Any], measure_map: dict[str, str],
            default_per_mode: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Request parameters shared by both dashboards, and a summary of them for the response."""
    season = _season(params.get("season"))
    season_type = _season_type(params.get("season_type"))
    measure = _lookup(measure_map, params.get("measure"), "base", "measure")
    per_mode = _lookup(_PER_MODES_WNBA, params.get("per_mode"), default_per_mode, "per_mode")
    location = _lookup(_LOCATIONS, params.get("location"), "home", "location") if params.get("location") else ""
    start = _stats_date(params.get("start_date"), "start_date")
    end = _stats_date(params.get("end_date"), "end_date")
    last_n = _int(params.get("last_n_games"), "last_n_games")
    if last_n and (start or end):
        # The API answers this combination with an empty table.
        raise _NbaStatsError(
            "last_n_games counts back from each player's or team's latest game and cannot be combined with "
            "start_date or end_date. For the last N games before a date, use get_player_game_log."
        )
    query = {
        "Conference": "", "DateFrom": start, "DateTo": end, "Division": "", "GameScope": "", "GameSegment": "",
        "LastNGames": last_n, "LeagueID": _LEAGUE_ID, "Location": location, "MeasureType": measure, "Month": 0,
        "OpponentTeamID": 0, "Outcome": "", "PORound": 0, "PaceAdjust": "N", "PerMode": per_mode, "Period": 0,
        "PlayerExperience": "", "PlayerPosition": "", "PlusMinus": "N", "Rank": "N", "Season": season,
        "SeasonSegment": "", "SeasonType": season_type, "ShotClockRange": "", "StarterBench": "", "TeamID": 0,
        "TwoWay": 0, "VsConference": "", "VsDivision": "",
    }
    summary = {"provider": "nba-stats (WNBA)", "season": season, "season_type": season_type, "measure": measure,
               "per_mode": per_mode, "location": location or "all", "start_date": params.get("start_date"),
               "end_date": params.get("end_date"), "last_n_games": last_n or None}
    return query, summary


def _keep_team(rows: list[dict[str, Any]], team: Any) -> list[dict[str, Any]]:
    """The rows of one team, by abbreviation or name; also of a team that is no longer in ESPN's list."""
    if team in (None, ""):
        return rows
    club, unknown = espn_team("basketball/wnba", team)
    if club:
        code, name = _ESPN_TO_WNBA.get(club["abbreviation"], club["abbreviation"]), club["displayName"]
    else:  # The Connecticut Sun of 2026 are not in ESPN's list of 2027.
        own = [{"id": n, "displayName": n} for n in {r.get("team_name") for r in rows} if n]
        code, name = str(team).strip().upper(), (match_team("basketball/wnba", team, own)[0] or {}).get("id")
    kept = [r for r in rows if r.get("team_abbreviation") == code or (name and r.get("team_name") == name)]
    if unknown and not kept:
        raise _NbaStatsError(unknown["message"])
    return kept


@_guard
def get_wnbastats_player_stats(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    query, summary = _common(params, _PLAYER_MEASURES, "per_game")
    min_games = _int(params.get("min_games"), "min_games")
    query.update(College="", Country="", DraftPick="", DraftYear="", Height="", Weight="")
    rows = _records(_request("leaguedashplayerstats", query), "LeagueDashPlayerStats")
    rows = [r for r in _keep_team(rows, params.get("team")) if (r.get("gp") or 0) >= min_games]
    if summary["measure"] == "Base":
        for row in rows:
            attempts = 2 * ((row.get("fga") or 0) + 0.44 * (row.get("fta") or 0))
            row["ts_pct"] = round((row.get("pts") or 0) / attempts, 4) if attempts else None
    shaping = {**params, "limit": params.get("limit") or 25}
    if not params.get("sort_by"):
        shaping["sort_by"] = "pts" if summary["measure"] == "Base" else None
    if shaping["sort_by"] is None:
        shaping.pop("sort_by")
    shaped, meta = shape_rows(rows, shaping, identity=_PLAYER_IDENTITY)
    return {**summary, "players": shaped, "matching": len(rows), **meta,
            "notes": ("Dates are stats.nba.com game dates (US Eastern), inclusive. dd2 is points-and-rebounds or "
                      "any other double-double as the NBA Stats API counts it. ts_pct (base measure) = pts / "
                      "(2 x (fga + 0.44 x fta)), from the same table's numbers.")}


@_guard
def get_wnbastats_team_stats(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    query, summary = _common(params, _MEASURE_TYPES, "totals")
    rows = _records(_request("leaguedashteamstats", query), "LeagueDashTeamStats")
    rows = _keep_team(rows, params.get("team"))
    # From totals only: per-game points are rounded to one decimal.
    if summary["measure"] == "Base" and summary["per_mode"] == "Totals":
        e = _PYTHAGOREAN_EXPONENT
        for row in rows:
            scored = row.get("pts") or 0
            allowed = scored - (row.get("plus_minus") or 0)
            games = row.get("gp") or 0
            if scored and allowed and games:
                expected = games * scored**e / (scored**e + allowed**e)
                row["pythagorean_wins"] = round(expected, 2)
                row["wins_above_pythagorean"] = round((row.get("w") or 0) - expected, 2)
    shaping = {**params, "limit": params.get("limit") or 25}
    shaped, meta = shape_rows(rows, shaping, identity=_TEAM_IDENTITY)
    return {**summary, "teams": shaped, "count": len(shaped), **meta,
            "notes": ("Dates are stats.nba.com game dates (US Eastern), inclusive. The advanced measure carries "
                      "off_rating, def_rating, net_rating (per 100 possessions) and poss. Base totals rows add "
                      "pythagorean_wins and wins_above_pythagorean (exponent 13.91, points allowed = pts - "
                      "plus_minus).")}
