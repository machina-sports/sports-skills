"""Who is hot: every player's averages over the last 7, 15 or 30 days, in one request (ESPN fantasy)."""

from __future__ import annotations

import json
import math

from sports_skills._espn_base import (
    _USER_AGENT,
    _cache_get,
    _cache_set,
    _end_year_season,
    _espn_rate_limiter,
    _http_fetch,
)
from sports_skills.nba._connector import get_teams

_URL = (
    "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/{season}"
    "/segments/0/leaguedefaults/1?view=kona_player_info"
)
_TTL = 900
#: ESPN is asked for its most rostered players only: the others are never checked.
_PLAYERS = 250
#: Days -> ESPN's split of the season's stats.
_WINDOWS = {7: 1, 15: 2, 30: 3}
#: Our name -> ESPN's number for the stat.
_STATS = {"points": "0", "rebounds": "6", "assists": "3", "threes": "17"}
_GAMES = "42"
#: One game is a good night, not a streak.
_MIN_GAMES = 2


def _read(season, split):
    """(ESPN's players with their season and window stats, error)."""
    key = f"nba-form:{season}:{split}"
    players = _cache_get(key)
    if players is None:
        wanted = {
            "players": {
                "filterStatsForTopScoringPeriodIds": {
                    "value": 1,
                    "additionalValue": [f"00{season}", f"0{split}{season}"],
                },
                "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
                "limit": _PLAYERS,
            }
        }
        raw, err = _http_fetch(
            _URL.format(season=season),
            headers={"User-Agent": _USER_AGENT, "Accept": "application/json", "x-fantasy-filter": json.dumps(wanted)},
            rate_limiter=_espn_rate_limiter,
        )
        if err:
            return [], err
        try:
            payload = json.loads(raw.decode())
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("error"):
            return [], {"error": True, "message": "ESPN fantasy returned an error instead of player stats"}
        players = payload.get("players") if isinstance(payload, dict) else None
        if not isinstance(players, list):
            return [], {"error": True, "message": "ESPN returned no player stats"}
        _cache_set(key, players, ttl=_TTL)
    return players, None


def _number(block, key):
    """The finite number at ``key`` in a block of ESPN stats, or None when it is not one."""
    value = block.get(key) if isinstance(block, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def _averages(line):
    """Our name -> the line's average, None for a stat ESPN sent no average for."""
    averages = line.get("averageStats") if isinstance(line, dict) else None
    return {name: _number(averages, number) for name, number in _STATS.items()}


def get_hot_players(request_data):
    params = request_data.get("params", {})
    days = 7 if params.get("days") is None else params["days"]
    stat = str(params.get("stat") or "points").lower()
    limit = 10 if params.get("limit") is None else params["limit"]
    max_rostered = params.get("max_rostered")
    if isinstance(days, bool) or not isinstance(days, int) or days not in _WINDOWS:
        return {"error": True, "message": f"days must be 7, 15 or 30, got {days!r}."}
    if stat not in _STATS:
        return {"error": True, "message": f"stat must be one of points, rebounds, assists or threes, got {stat!r}."}
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        return {"error": True, "message": f"limit must be a whole number of at least 1, got {limit!r}."}
    if max_rostered is not None and (_number(params, "max_rostered") is None or not 0 <= max_rostered <= 100):
        return {"error": True, "message": f"max_rostered must be a percent from 0 to 100, got {max_rostered!r}."}
    season = _end_year_season()
    listed, err = _read(season, _WINDOWS[days])
    if err:
        return err
    teams = {team["id"]: team["name"] for team in get_teams().get("teams") or []}

    rows, hot, known, missing = [], 0, 0, 0
    for item in listed:
        player = item.get("player") if isinstance(item, dict) else None
        lines = player.get("stats") if isinstance(player, dict) else None
        if not isinstance(lines, list):
            missing += 1
            continue
        # Source 0 is games played; the others are projections.
        splits = {
            line.get("statSplitTypeId"): line
            for line in lines
            if isinstance(line, dict) and line.get("statSourceId") == 0 and line.get("seasonId") == season
        }
        window = splits.get(_WINDOWS[days])
        if window is None:
            continue  # no games in the window
        games = _number(window.get("stats"), _GAMES)
        now, usual = _averages(window), _averages(splits.get(0))
        if games is not None and games < _MIN_GAMES:
            continue
        if games is None or now[stat] is None or usual[stat] is None:
            missing += 1  # not known to be hot or not: said, not taken for no games
            continue
        hot += 1
        rostered = _number(player.get("ownership"), "percentOwned")
        known += rostered is not None
        # An unknown share cannot be shown to be at most max_rostered.
        if max_rostered is not None and (rostered is None or rostered > max_rostered):
            continue
        row = {
            "name": player.get("fullName", ""),
            "team": teams.get(str(player.get("proTeamId")), ""),
            "games": int(games),
            **{name: None if value is None else round(value, 1) for name, value in now.items()},
            f"{stat}_season": round(usual[stat], 1),
            f"{stat}_change": round(round(now[stat], 1) - round(usual[stat], 1), 1),
            "rostered_percent": None if rostered is None else round(rostered),
        }
        injury = player.get("injuryStatus")
        if isinstance(injury, str) and injury not in ("", "ACTIVE"):
            row["injury_status"] = injury.lower().replace("_", " ")
        rows.append(row)

    data = {
        "season": f"{season - 1}-{season % 100:02d}",
        "days": days,
        "stat": stat,
        "players_received": len(listed),
        "players_without_data": missing,
        "players": sorted(rows, key=lambda row: -row[stat])[:limit],
        "biggest_rises": sorted(rows, key=lambda row: -row[f"{stat}_change"])[: min(limit, 5)],
    }
    # ESPN is asked for its most rostered players only, so a less rostered one is never seen.
    asked = "" if len(listed) == _PLAYERS else f" (asked for {_PLAYERS})"
    checked = f"the {len(listed)} most-rostered NBA players ESPN fantasy returned{asked}"
    played = f"with two games in the last {days} days"
    if not listed:
        message = "ESPN fantasy returned no players, so none was checked."
    elif not hot:
        message = (
            f"None of {checked} has two games in the last {days} days and a {stat} average for them and the season."
        )
    elif max_rostered is not None and not known:
        message = f"No player of {checked} {played} has a known rostered share."
    elif max_rostered is not None and not rows:
        message = f"None of {checked} {played} and a known share is rostered in at most {max_rostered}% of leagues."
    else:
        message = f"Checked {checked}."
    if listed:
        message += " Players outside that list were not checked."
    if missing:
        message += f" Left out {missing} without usable games or {stat} averages from ESPN."
    if max_rostered is not None and hot > known:
        message += f" Left out {hot - known} {played} whose rostered share is unknown."
    return {"status": True, "data": data, "message": message}
