"""Who is hot: every player's averages over the last 7, 15 or 30 days, in one request (ESPN fantasy)."""

from __future__ import annotations

import json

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
#: The most rostered players: everyone with a regular role.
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
            players = json.loads(raw.decode())["players"]
        except (ValueError, KeyError, TypeError):
            return [], {"error": True, "message": "ESPN returned no player stats"}
        _cache_set(key, players, ttl=_TTL)
    return players, None


def _averages(line):
    """Our name -> the line's average, or None when ESPN sent no averages for it."""
    averages = (line or {}).get("averageStats")
    if not isinstance(averages, dict):
        return None
    return {name: round(averages.get(number) or 0, 1) for name, number in _STATS.items()}


def get_hot_players(request_data):
    params = request_data.get("params", {})
    days = 7 if params.get("days") is None else params["days"]
    stat = str(params.get("stat") or "points").lower()
    limit = 10 if params.get("limit") is None else params["limit"]
    if days not in _WINDOWS:
        return {"error": True, "message": f"days must be 7, 15 or 30, got {days!r}."}
    if stat not in _STATS:
        return {"error": True, "message": f"stat must be one of points, rebounds, assists or threes, got {stat!r}."}
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        return {"error": True, "message": f"limit must be a whole number of at least 1, got {limit!r}."}
    max_rostered = params.get("max_rostered")
    season = _end_year_season()
    listed, err = _read(season, _WINDOWS[days])
    if err:
        return err
    teams = {team["id"]: team["name"] for team in get_teams().get("teams") or []}

    rows, hot = [], 0
    for item in listed:
        player = item.get("player") or {}
        # Source 0 is games played; the others are projections.
        splits = {
            line.get("statSplitTypeId"): line
            for line in player.get("stats") or []
            if line.get("statSourceId") == 0 and line.get("seasonId") == season
        }
        window, whole = splits.get(_WINDOWS[days]), splits.get(0)
        games = int((window or {}).get("stats", {}).get(_GAMES) or 0)
        now, usual = _averages(window), _averages(whole)
        if not now or not usual or games < _MIN_GAMES:
            continue
        hot += 1
        rostered = (player.get("ownership") or {}).get("percentOwned")
        # An unknown share cannot be shown to be at most max_rostered.
        if max_rostered is not None and (rostered is None or rostered > max_rostered):
            continue
        row = {
            "name": player.get("fullName", ""),
            "team": teams.get(str(player.get("proTeamId")), ""),
            "games": games,
            **now,
            f"{stat}_season": usual[stat],
            f"{stat}_change": round(now[stat] - usual[stat], 1),
            "rostered_percent": None if rostered is None else round(rostered),
        }
        if player.get("injuryStatus") not in (None, "ACTIVE"):
            row["injury_status"] = player["injuryStatus"].lower().replace("_", " ")
        rows.append(row)

    data = {
        "season": f"{season - 1}-{season % 100:02d}",
        "days": days,
        "stat": stat,
        "players_checked": len(listed),
        "players": sorted(rows, key=lambda row: -row[stat])[:limit],
        "biggest_rises": sorted(rows, key=lambda row: -row[f"{stat}_change"])[: min(limit, 5)],
    }
    # ESPN is asked for its most rostered players only, so a less rostered one is never seen.
    checked = f"the {len(listed)} most-rostered NBA players ESPN fantasy returned (asked for {_PLAYERS})"
    if not hot:
        message = f"None of {checked} has two games in the last {days} days."
    elif max_rostered is not None and not rows:
        message = (
            f"None of {checked} with two games in the last {days} days is rostered in at most {max_rostered}% of"
            " leagues. Players outside that list were not checked."
        )
    elif max_rostered is not None:
        message = f"Only {checked} were checked. Players outside that list were not."
    else:
        message = ""
    return {"status": True, "data": data, "message": message}
