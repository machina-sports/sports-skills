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


def _real(value, low=0.0, high=math.inf):
    """``value`` as a float when it is a finite number from ``low`` to ``high``, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) and low <= value <= high else None


def _get(block, key):
    return block.get(key) if isinstance(block, dict) else None


def _usable(item, season, days, stat):
    """ESPN's row for one player as the numbers we rank on, or None when it does not have them all.

    A row counts only with an id, the window's own line with a whole number of games from two to
    ``days``, and real averages of at least 0 for ``stat`` in that line and the season's. A
    rostered share that is not a percent from 0 to 100 is unknown (None).
    """
    player = _get(item, "player")
    lines = _get(player, "stats")
    player_id = _get(player, "id")
    if type(player_id) not in (int, str):
        return None
    found = {}
    for line in lines if isinstance(lines, list) else []:
        # Source 0 is games played; the others are projections.
        ids = [_get(line, key) for key in ("statSourceId", "seasonId", "statSplitTypeId")]
        if all(type(found_id) is int for found_id in ids) and ids[:2] == [0, season]:
            found.setdefault(ids[2], line)
    window, whole = found.get(_WINDOWS[days]), found.get(0)
    games = _real(_get(_get(window, "stats"), _GAMES), low=_MIN_GAMES, high=days)
    now = {name: _real(_get(_get(window, "averageStats"), number)) for name, number in _STATS.items()}
    usual = _real(_get(_get(whole, "averageStats"), _STATS[stat]))
    if games is None or not games.is_integer() or now[stat] is None or usual is None:
        return None
    injury, name = _get(player, "injuryStatus"), _get(player, "fullName")
    return {
        "id": str(player_id),  # 7 and "7" are one player
        "name": name if isinstance(name, str) else "",
        "team": str(_get(player, "proTeamId")),
        "games": int(games),
        "now": now,
        "usual": usual,
        "share": _real(_get(_get(player, "ownership"), "percentOwned"), high=100.0),
        "injury": injury.lower().replace("_", " ")
        if injury and isinstance(injury, str) and injury != "ACTIVE"
        else None,
    }


def _count(number, one, many):
    return f"{number} {one if number == 1 else many}"


def _shown(value):
    """A short description of a value we refuse: formatting any value could fail or run long."""
    if type(value) is int and abs(value) >= 10**15:
        return "a whole number with more than 15 digits"
    if isinstance(value, str):
        return repr(value) if len(value) <= 30 else f"{value[:30]!r}..."
    if value is None or type(value) in (bool, int, float):
        return repr(value)
    return f"a {type(value).__name__}"


def get_hot_players(request_data):
    params = request_data.get("params", {})
    days = 7 if params.get("days") is None else params["days"]
    stat = params.get("stat") or "points"
    limit = 10 if params.get("limit") is None else params["limit"]
    max_rostered = params.get("max_rostered")
    if type(days) is not int or days not in _WINDOWS:
        return {"error": True, "message": f"days must be 7, 15 or 30, got {_shown(days)}."}
    if not isinstance(stat, str) or stat.lower() not in _STATS:
        return {
            "error": True,
            "message": f"stat must be one of points, rebounds, assists or threes, got {_shown(stat)}.",
        }
    stat = stat.lower()
    if type(limit) is not int or limit < 1:
        return {"error": True, "message": f"limit must be a whole number of at least 1, got {_shown(limit)}."}
    if max_rostered is not None and _real(max_rostered, high=100.0) is None:
        return {"error": True, "message": f"max_rostered must be a percent from 0 to 100, got {_shown(max_rostered)}."}
    season = _end_year_season()
    listed, err = _read(season, _WINDOWS[days])
    if err:
        return err
    teams = {team["id"]: team["name"] for team in get_teams().get("teams") or []}

    usable = {}
    for item in listed:
        record = _usable(item, season, days, stat)
        if record is not None:
            usable.setdefault(record["id"], record)  # the first row of a repeated id
    unknown = sum(record["share"] is None for record in usable.values())
    rows = []
    for record in usable.values():
        # An unknown share cannot be shown to be at most max_rostered.
        if max_rostered is not None and (record["share"] is None or record["share"] > max_rostered):
            continue
        now = {name: None if value is None else round(value, 1) for name, value in record["now"].items()}
        row = {
            "name": record["name"],
            "team": teams.get(record["team"], ""),
            "games": record["games"],
            **now,
            f"{stat}_season": round(record["usual"], 1),
            f"{stat}_change": round(now[stat] - round(record["usual"], 1), 1),
            "rostered_percent": None if record["share"] is None else round(record["share"], 1),
        }
        if record["injury"]:
            row["injury_status"] = record["injury"]
        rows.append(row)

    data = {
        "season": f"{season - 1}-{season % 100:02d}",
        "days": days,
        "stat": stat,
        "players_received": len(listed),
        "players_usable": len(usable),
        "players_left_out": len(listed) - len(usable),
        "players": sorted(rows, key=lambda row: -row[stat])[:limit],
        "biggest_rises": sorted(rows, key=lambda row: -row[f"{stat}_change"])[: min(limit, 5)],
    }
    # ESPN is asked for its most rostered players only, so a less rostered one is never seen.
    asked = "" if len(listed) == _PLAYERS else f" (asked for {_PLAYERS})"
    if not listed:
        return {"status": True, "data": data, "message": "ESPN fantasy returned no players, so none was checked."}
    rule = f"one row per player id, with at least two games in the last {days} days and usable {stat} averages"
    message = (
        f"ESPN fantasy returned {_count(len(listed), 'row', 'rows')} for its most-rostered NBA players{asked}."
        f" {f'{len(usable)} of them' if usable else 'None of them'} can be ranked ({rule})."
    )
    known = len(usable) - unknown
    if max_rostered is not None and usable:
        within = f"rostered in at most {max_rostered}% of leagues"
        if not known:
            message += " None of the ranked ones has a known rostered share, so none is listed."
        elif rows:
            message += f" {_count(len(rows), 'ranked one is', 'ranked ones are')} {within}."
        else:
            message += (
                f" None of the {_count(known, 'ranked one', 'ranked ones')} with a known rostered share is {within}."
            )
        if unknown and known:
            message += f" {_count(unknown, 'ranked one has', 'ranked ones have')} an unknown rostered share and"
            message += f" {'is' if unknown == 1 else 'are'} not listed."
    message += " Players ESPN did not return were not checked."
    return {"status": True, "data": data, "message": message}
