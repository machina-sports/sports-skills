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


def get_hot_players(request_data):
    params = request_data.get("params", {})
    days, stat = params.get("days") or 7, str(params.get("stat") or "points").lower()
    if days not in _WINDOWS:
        return {"error": True, "message": f"days must be 7, 15 or 30, got {days!r}."}
    if stat not in _STATS:
        return {"error": True, "message": f"stat must be one of points, rebounds, assists or threes, got {stat!r}."}
    max_rostered = 100 if params.get("max_rostered") is None else params["max_rostered"]
    season = _end_year_season()
    listed, err = _read(season, _WINDOWS[days])
    if err:
        return err
    teams = {team["id"]: team["name"] for team in get_teams().get("teams") or []}

    rows = []
    for item in listed:
        player = item["player"]
        # Source 0 is games played; the others are projections.
        splits = {
            line["statSplitTypeId"]: line
            for line in player.get("stats") or []
            if line["statSourceId"] == 0 and line["seasonId"] == season
        }
        window, whole = splits.get(_WINDOWS[days]), splits.get(0)
        games = int((window or {}).get("stats", {}).get(_GAMES) or 0)
        if not whole or games < _MIN_GAMES:
            continue
        now, usual = (
            {name: round(line["averageStats"].get(number) or 0, 1) for name, number in _STATS.items()}
            for line in (window, whole)
        )
        row = {
            "name": player["fullName"],
            "team": teams.get(str(player["proTeamId"]), ""),
            "games": games,
            **now,
            f"{stat}_season": usual[stat],
            f"{stat}_change": round(now[stat] - usual[stat], 1),
            "rostered_percent": round(player["ownership"]["percentOwned"]),
        }
        if row["rostered_percent"] > max_rostered:
            continue
        if player.get("injuryStatus") not in (None, "ACTIVE"):
            row["injury_status"] = player["injuryStatus"].lower().replace("_", " ")
        rows.append(row)

    limit = params.get("limit") or 10
    data = {
        "season": f"{season - 1}-{season % 100:02d}",
        "days": days,
        "stat": stat,
        "players": sorted(rows, key=lambda row: -row[stat])[:limit],
        "biggest_rises": sorted(rows, key=lambda row: -row[f"{stat}_change"])[: min(limit, 5)],
    }
    message = "" if rows else f"No NBA player has two games in the last {days} days."
    return {"status": True, "data": data, "message": message}
