"""This week's fantasy projections, who has whom, and who is hurt, in one request (ESPN fantasy)."""

from __future__ import annotations

import collections
import datetime
import json
import math
import re

from sports_skills._espn_base import (
    _USER_AGENT,
    ESPN_STATUS_MAP,
    _cache_get,
    _cache_set,
    _espn_rate_limiter,
    _http_fetch,
    espn_request,
    scoreboard_coverage,
)
from sports_skills._espn_player import _player_key
from sports_skills.nfl._connector import SPORT_PATH, _resolve_week_params

_SEASON_URL = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{season}"
_STATE_URL = _SEASON_URL + "?view=kona_game_state"
_PLAYERS_URL = _SEASON_URL + "/segments/0/leaguedefaults/3?scoringPeriodId={week}&view=kona_player_info"
_TTL = 600
#: ESPN is asked for its most rostered players only: a name past them is not found.
_PLAYERS = 500
_LAST_WEEK = 18
_WAIVERS_EACH = 3
_POSITIONS = {1: "QB", 2: "RB", 3: "WR", 4: "TE", 5: "K", 16: "D/ST"}
#: ESPN's lineup slots for those positions.
_SLOTS = [0, 2, 4, 6, 16, 17]
_WANTED = {
    **{position: {position} for position in _POSITIONS.values()},
    "FLEX": {"RB", "WR", "TE"},
    "DST": {"D/ST"},
    "DEF": {"D/ST"},
}
_HURT = {"questionable", "doubtful", "out"}
_TEAMS = {
    1: "Atlanta Falcons",
    2: "Buffalo Bills",
    3: "Chicago Bears",
    4: "Cincinnati Bengals",
    5: "Cleveland Browns",
    6: "Dallas Cowboys",
    7: "Denver Broncos",
    8: "Detroit Lions",
    9: "Green Bay Packers",
    10: "Tennessee Titans",
    11: "Indianapolis Colts",
    12: "Kansas City Chiefs",
    13: "Las Vegas Raiders",
    14: "Los Angeles Rams",
    15: "Miami Dolphins",
    16: "Minnesota Vikings",
    17: "New England Patriots",
    18: "New Orleans Saints",
    19: "New York Giants",
    20: "New York Jets",
    21: "Philadelphia Eagles",
    22: "Arizona Cardinals",
    23: "Pittsburgh Steelers",
    24: "Los Angeles Chargers",
    25: "San Francisco 49ers",
    26: "Seattle Seahawks",
    27: "Tampa Bay Buccaneers",
    28: "Washington Commanders",
    29: "Carolina Panthers",
    30: "Jacksonville Jaguars",
    33: "Baltimore Ravens",
    34: "Houston Texans",
}


def _season():
    """The NFL season under way: January and February belong to the one that began the year before."""
    now = datetime.datetime.now(datetime.timezone.utc)
    return now.year if now.month >= 3 else now.year - 1


def _read(url, readable, wanted=None):
    """(ESPN's JSON object, error): a reply ``readable`` refuses is an error, and is not kept."""
    key = f"nfl-projections:{url}"
    data = _cache_get(key)
    if data is None:
        headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
        if wanted:
            headers["x-fantasy-filter"] = json.dumps(wanted)
        raw, err = _http_fetch(url, headers=headers, rate_limiter=_espn_rate_limiter)
        if err:
            return {}, err
        try:
            data = json.loads(raw.decode())
        except ValueError:
            data = None
        if not isinstance(data, dict) or not readable(data):
            return {}, {"error": True, "message": "ESPN fantasy's reply could not be read"}
        _cache_set(key, data, ttl=_TTL)
    return data, None


def _number(value):
    """``value`` when it is a finite number, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def _rounded(value):
    return None if value is None else round(value, 1)


#: Rounded only where shown: cut-offs and order use ESPN's own numbers.
_ROUNDED = ("projected_points", "season_average", "rostered_percent")
_NAMED = ("name", "position", "team")


def _row(item, season, week):
    """One ESPN player as the numbers we show, or None for a row without a name or a fantasy position."""
    player = item.get("player") if isinstance(item, dict) else None
    if not isinstance(player, dict) or not isinstance(player.get("fullName"), str):
        return None
    position = _POSITIONS.get(player.get("defaultPositionId"))
    if position is None:
        return None
    # ESPN's line ids: 00 + season is the season played, 11 + season + week the week projected.
    stats = player.get("stats")
    lines = {line.get("id"): line for line in stats if isinstance(line, dict)} if isinstance(stats, list) else {}
    ownership = player.get("ownership")
    row = {
        "name": player["fullName"],
        "position": position,
        "team": _TEAMS.get(player.get("proTeamId"), ""),
        "projected_points": _number(lines.get(f"11{season}{week}", {}).get("appliedTotal")),
        "season_average": _number(lines.get(f"00{season}", {}).get("appliedAverage")),
        "rostered_percent": _number(ownership.get("percentOwned") if isinstance(ownership, dict) else None),
    }
    injury = player.get("injuryStatus")
    if isinstance(injury, str) and injury != "ACTIVE":
        row["injury_status"] = injury.lower().replace("_", " ")
    return row


def _dict(value):
    return value if isinstance(value, dict) else {}


def _games(season, week):
    """({team name: its game this week}, ESPN's teams on a bye, whether the games were read, whether all 32 were).

    A bye is only known when the games and ESPN's bye list account for every team once.
    """
    key = f"nfl-projections:scoreboard:{season}:{week}"
    board = _cache_get(key)
    if board is None:
        params = {"dates": str(season), "seasontype": 2, **_resolve_week_params(week)}
        board = espn_request(SPORT_PATH, "scoreboard", params, cache=False)
        if not isinstance(board, dict) or board.get("error") or not isinstance(board.get("events"), list) or not board["events"]:
            return {}, set(), False, False
        _cache_set(key, board, ttl=120)
    byes = _dict(board.get("week")).get("teamsOnBye", [])  # ESPN leaves the list out of a week without byes
    byes = [_dict(team).get("displayName") for team in byes] if isinstance(byes, list) else [None]
    games, teams = {}, list(byes)
    for event in board["events"]:
        competitions = _dict(event).get("competitions")
        comp = _dict(competitions[0]) if isinstance(competitions, list) and len(competitions) == 1 else {}
        competitors = comp.get("competitors") if isinstance(comp.get("competitors"), list) else []
        sides = {_dict(side).get("homeAway"): _dict(_dict(side).get("team")).get("displayName") for side in competitors}
        teams += [sides.get("home"), sides.get("away")] if len(competitors) == 2 else [None]
        status = _dict(_dict(comp.get("status") or _dict(event).get("status")).get("type")).get("name", "")
        status = ESPN_STATUS_MAP.get(status, status)
        away_word = "vs" if comp.get("neutralSite") is True else "at"
        for own, other, word in (("home", "away", "vs"), ("away", "home", away_word)):
            if isinstance(sides.get(own), str) and isinstance(sides.get(other), str):
                game = {"game": f"{word} {sides[other]}", "start_time": comp.get("date", _dict(event).get("date"))}
                if status != "not_started":
                    game["game_status"] = status
                games[sides[own]] = game
    whole = sorted(teams, key=str) == sorted(_TEAMS.values()) and not scoreboard_coverage(board)
    return games, set(byes) if whole else set(), True, whole


def _named(rows, asked):
    """(rows of the players asked for, names not found, names several players share)."""
    keys = [(_player_key(row["name"]), row) for row in rows]
    found, missing, shared = [], [], {}
    for name in asked:
        base, suffix = _player_key(re.sub(r"(?i)\b(?:defen[sc]e|dst|d/st)\b", "", name))
        words = set(base.split())
        matches = (
            [row for key, row in keys if key == (base, suffix)]
            or [row for key, row in keys if key[0] == base and suffix in ("", key[1])]
            or [row for key, row in keys if words and words <= set(key[0].split()) and suffix in ("", key[1])]
        )
        if len(matches) == 1:
            if matches[0] not in found:
                found.append(matches[0])
        elif matches:
            shared[name] = sorted(row["name"] for row in matches)
        else:
            missing.append(name)
    return found, missing, shared


def _whole(value, low, high):
    """``value`` as a whole number from ``low`` to ``high``, digit strings included, else None."""
    if isinstance(value, bool) or not re.fullmatch(r"\d{1,3}", str(value).strip()):
        return None
    number = int(str(value).strip())
    return number if low <= number <= high else None


def _shown(value):
    return repr(value)[:60] if isinstance(value, (str, int, float)) else f"a {type(value).__name__}"


def get_fantasy_projections(request_data):
    params = {key: value for key, value in request_data.get("params", {}).items() if value not in (None, "")}
    limit = _whole(params.get("limit", 10), 1, 100)
    if limit is None:
        return {"error": True, "message": f"limit must be a whole number from 1 to 100, got {_shown(params['limit'])}."}
    most = _whole(params.get("max_rostered", 100), 0, 100)
    if most is None:
        return {
            "error": True,
            "message": f"max_rostered must be a whole percent from 1 to 100, got {_shown(params['max_rostered'])}.",
        }
    most = most or 100  # 0 is a number left unused, not a limit
    position = str(params.get("position", "")).strip().upper()
    if position and position not in _WANTED:
        return {
            "error": True,
            "message": f"position must be QB, RB, WR, TE, K, DST or FLEX, got {_shown(params['position'])}.",
        }
    injured = params.get("injured", False)
    if not isinstance(injured, bool):
        injured = {"true": True, "1": True, "yes": True, "false": False, "0": False, "no": False}.get(str(injured).strip().lower())
    if injured is None:
        return {"error": True, "message": f"injured must be true or false, got {_shown(params['injured'])}."}
    asked = [name.strip() for name in str(params.get("players", "")).split(",") if name.strip()]

    season = _season()
    state, err = _read(
        _STATE_URL.format(season=season),
        lambda reply: "currentScoringPeriod" in reply and isinstance(reply["currentScoringPeriod"], (dict, type(None))),
    )
    if err:
        return err
    week = (state.get("currentScoringPeriod") or {}).get("id")
    if type(week) is not int or not 1 <= week <= _LAST_WEEK:
        return {"error": True, "message": f"No week of the {season} NFL regular season is under way, so none is projected."}
    wanted = {
        "players": {
            "filterSlotIds": {"value": _SLOTS},
            "filterStatsForTopScoringPeriodIds": {"value": 1, "additionalValue": [f"00{season}", f"11{season}{week}"]},
            "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
            "limit": _PLAYERS,
        }
    }
    listed, err = _read(
        _PLAYERS_URL.format(season=season, week=week),
        lambda reply: isinstance(reply.get("players"), list) and bool(reply["players"]),
        wanted,
    )
    if err:
        return err
    seen, items = set(), []
    for item in listed["players"]:
        player_id = _dict(_dict(item).get("player")).get("id")
        if not isinstance(player_id, (int, str)) or player_id not in seen:  # a player ESPN lists twice is shown once
            seen.add(player_id)
            items.append(item)
    rows = [row for row in (_row(item, season, week) for item in items) if row]
    if not rows:
        return {"error": True, "message": "ESPN fantasy returned no players"}

    data = {"season": season, "week": week, "scoring": "PPR"}
    message = f"ESPN's projected fantasy points (PPR) for week {week}, most first"

    def projection(row):
        """No projection is below every projection, a negative one included."""
        return (row["projected_points"] is not None, row["projected_points"] or 0)

    if asked:
        found, missing, shared = _named(rows, asked)
        shown = sorted(found, key=projection, reverse=True)
        message += "."
        if missing:
            data["not_found"] = missing
            message += f" Not among ESPN's {len(rows)} most rostered players: {', '.join(missing)}."
        if shared:
            data["ambiguous"] = shared
            message += " Several players match " + "; ".join(f"{k}: {', '.join(v)}" for k, v in shared.items()) + "."
    else:
        rows = [row for row in rows if not position or row["position"] in _WANTED[position]]
        if most < 100:
            rows = [row for row in rows if row["rostered_percent"] is not None and row["rostered_percent"] <= most]
        if injured:
            rows = [row for row in rows if row.get("injury_status") in _HURT]
            # ESPN projects 0 for a player it does not expect to play, whatever his status says.
            shown = sorted(
                rows,
                key=lambda row: (
                    row["injury_status"] == "questionable" and bool(row["projected_points"]),
                    -(row["rostered_percent"] or 0),
                ),
            )[:limit]
            message = (
                f"Players questionable, doubtful or out for week {week}: those not expected to play first (out,"
                " doubtful, or projected for 0 points), each group with the most rostered in fantasy first."
                " Only quarterbacks, running backs, receivers, tight ends and kickers: no linemen or defenders,"
                " and no one on injured reserve."
            )
        else:
            rows = [row for row in rows if row["projected_points"] is not None]
            shown = sorted(rows, key=projection, reverse=True)
            message += "."
            if most < 100 and not position:
                # By points alone, quarterbacks fill the list.
                seen = collections.Counter()
                best = []
                for row in shown:
                    seen[row["position"]] += 1
                    if seen[row["position"]] <= _WAIVERS_EACH:
                        best.append(row)
                shown = best
                message += f" The list has up to {_WAIVERS_EACH} for each position."
            shown = shown[:limit]
        if most < 100:
            message += f" Only players rostered in at most {most}% of ESPN leagues."

    games, byes, read, whole = _games(season, week)
    unknown = sorted({row["team"] for row in shown if row["team"] and row["team"] not in games} - byes)
    if not read:
        message += " The week's games could not be read."
    elif unknown and not whole:
        message += f" ESPN's schedule for week {week} does not account for every team: games of {', '.join(unknown)} could not be read."
    data["players"] = [
        {
            **{key: row[key] for key in _NAMED},
            **(games.get(row["team"]) or {"game": "bye week" if row["team"] in byes else "could not be read"} if row["team"] else {}),
            **{key: _rounded(row[key]) if key in _ROUNDED else row[key] for key in row if key not in _NAMED},
        }
        for row in shown
    ]
    return {"status": True, "data": data, "message": message}
