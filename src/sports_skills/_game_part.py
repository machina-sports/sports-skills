"""One part of a game (a quarter, a half, the last minutes) from ESPN's plays.

ESPN's box score covers the whole game only, so a player's numbers in one part are
counted from the plays. ESPN's plays miss a few turnovers and steals, so each number is
given only when the same count over the whole game equals the player's box score.
"""

import re
import time

from sports_skills import _espn_base
from sports_skills._espn_base import espn_summary, normalize_football_drives
from sports_skills._espn_player import _fold

# Each league's regular periods: how many and their minutes, and an overtime's minutes.
# NFL overtime is 10 minutes in the regular season and 15 in the playoffs (None: read from
# the clock); college football overtime has no clock (0).
_PERIODS = {
    "basketball/nba": (4, 12, 5),
    "basketball/wnba": (4, 10, 5),
    "basketball/mens-college-basketball": (2, 20, 5),
    "football/nfl": (4, 15, None),
    "football/college-football": (4, 15, 0),
}
# Longer parts than this give their scoring plays only.
_MAX_PLAYS = 60
_STATS = ("PTS", "FG", "3PT", "FT", "REB", "AST", "STL", "BLK", "TO")


def _error(message):
    return {"error": True, "message": message}


def _whole(value):
    """A whole number of at least 1, or None."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 1 else None


def _seconds(clock):
    minutes, _, seconds = str(clock).rpartition(":")
    try:
        return int(minutes or 0) * 60 + float(seconds)
    except ValueError:
        return 0.0


def _ordinal(number):
    return f"{number}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(number, 'th') }"


def _period_seconds(sport_path, number, plays):
    """How long a period is, in seconds; 0 for an untimed one."""
    regular, minutes, overtime = _PERIODS[sport_path]
    if number <= regular:
        return minutes * 60
    if overtime is None:
        longest = max((_seconds(play["clock"]) for play in plays if play["period"] == number), default=0)
        overtime = 15 if longest > 600 else 10
    return overtime * 60


def _period_name(number, halves):
    regular = 2 if halves else 4
    if number > regular:
        return f"{_ordinal(number - regular)} overtime"
    return f"{_ordinal(number)} {'half' if halves else 'quarter'}"


def _latest_game(schedule):
    """The team's most recent game whose start time has passed."""
    now = time.time()
    started = [
        event
        for event in schedule.get("events") or []
        if event.get("start_ts") and event["start_ts"] <= now and event.get("status") not in ("postponed", "cancelled")
    ]
    return max(started, key=lambda event: event["start_ts"])["id"] if started else None


def _basketball_plays(summary, teams):
    plays = []
    for raw in summary.get("plays") or []:
        kind = " ".join((raw.get("type") or {}).get("text", "").split())
        if kind.startswith("End ") or kind == "Substitution":
            continue
        plays.append(
            {
                "period": (raw.get("period") or {}).get("number"),
                "clock": (raw.get("clock") or {}).get("displayValue", ""),
                "team": teams.get(str((raw.get("team") or {}).get("id")), ""),
                "text": raw.get("text", ""),
                "home": raw.get("homeScore"),
                "away": raw.get("awayScore"),
                "scoring": bool(raw.get("scoringPlay")),
                "kind": kind.lower(),
                "raw": raw,
                "who": [str((p.get("athlete") or {}).get("id")) for p in raw.get("participants") or []],
            }
        )
    return plays


def _football_plays(summary):
    # A scoring play names the team that scored, which on a defensive score is not the drive's.
    scorers = {
        str(_dict(scored).get("id")): _dict(_dict(scored).get("team")).get("abbreviation")
        for scored in summary.get("scoringPlays") or []
    }
    return [
        {
            "period": play["period"],
            "clock": play["clock"],
            "team": (play["scoring_play"] and scorers.get(play["id"])) or drive["team"]["abbreviation"],
            "text": play["text"],
            "home": play["home_score"],
            "away": play["away_score"],
            "scoring": play["scoring_play"],
        }
        for drive in normalize_football_drives(summary)["drives"]
        for play in drive["plays"]
        if not play["type"].startswith("End ")
    ]


def _count(plays, player_id):
    """A player's box-score numbers, counted from basketball plays."""
    n = dict.fromkeys(("PTS", "FGM", "FGA", "3PM", "3PA", "FTM", "FTA", "REB", "AST", "STL", "BLK", "TO"), 0)
    for play in plays:
        raw, kind, who = play["raw"], play["kind"], play["who"]
        first, second = (who + ["", ""])[:2]
        if raw.get("shootingPlay"):
            made, tried = play["scoring"], raw.get("pointsAttempted")
            if first == player_id:
                n["PTS"] += raw.get("scoreValue") or 0 if made else 0
                if tried == 1 or "free throw" in kind or "freethrow" in kind:
                    n["FTA"] += 1
                    n["FTM"] += made
                elif made or "heave" not in kind:
                    n["FGA"] += 1
                    n["FGM"] += made
                    n["3PA"] += tried == 3
                    n["3PM"] += made and tried == 3
            elif second == player_id:
                n["AST" if made else "BLK"] += 1
        elif "rebound" in kind:
            n["REB"] += first == player_id
        elif "turnover" in kind:
            n["TO"] += first == player_id
            n["STL"] += second == player_id
        elif kind in ("steal", "block shot"):
            n["STL" if kind == "steal" else "BLK"] += first == player_id
    counts = {key: n[key] for key in ("PTS", "REB", "AST", "STL", "BLK", "TO")}
    for key, made, tried in (("FG", "FGM", "FGA"), ("3PT", "3PM", "3PA"), ("FT", "FTM", "FTA")):
        counts[key] = f"{n[made]}-{n[tried]}"
    return counts


def _box_score(summary):
    """Every listed player: id, name, team, whole-game stats and why they sat out."""
    players = []
    for side in (summary.get("boxscore") or {}).get("players") or []:
        for table in side.get("statistics") or []:
            names = table.get("names") or table.get("labels") or []
            for row in table.get("athletes") or []:
                athlete = row.get("athlete") or {}
                players.append(
                    {
                        "id": str(athlete.get("id")),
                        "name": athlete.get("displayName", ""),
                        "team": (side.get("team") or {}).get("abbreviation", ""),
                        "stats": dict(zip(names, row.get("stats") or [])),
                        "reason": row.get("reason", ""),
                    }
                )
    return players


def _words(name):
    return re.findall(r"\w+", re.sub(r"[.'’]", "", _fold(name)))


def _named(players, name):
    wanted = _words(name)
    exact = [p for p in players if _words(p["name"]) == wanted]
    whole = [p for p in players if set(wanted) <= set(_words(p["name"]))]
    start = [p for p in players if all(any(w.startswith(q) for w in _words(p["name"])) for q in wanted)]
    return exact or whole or start


def _dict(value):
    return value if isinstance(value, dict) else {}


def _header(summary):
    """The game's status and its home and away sides, or None when the reply lacks any of them."""
    competitions = _dict(summary.get("header")).get("competitions")
    competition = _dict(competitions[0]) if isinstance(competitions, list) and competitions else {}
    clock = _dict(competition.get("status"))
    status = clock.get("type")
    competitors = competition.get("competitors")
    sides = {_dict(c).get("homeAway"): c for c in competitors} if isinstance(competitors, list) else {}
    if not isinstance(status, dict) or not all(_dict(_dict(sides.get(side)).get("team")).get("id") for side in ("home", "away")):
        return None
    return status, clock, {side: sides[side] for side in ("home", "away")}


def _player_numbers(player, plays, part):
    if not player["stats"]:
        reason = player["reason"].rstrip(".")
        note = f"Did not play: {reason}." if reason else "Did not play."
        return {"name": player["name"], "team": player["team"], "played": False, "note": note}
    whole, here = _count(plays, player["id"]), _count(part, player["id"])
    checked = [stat for stat in _STATS if str(whole[stat]) == str(player["stats"].get(stat))]
    result = {
        "name": player["name"],
        "team": player["team"],
        "played": True,
        "in_this_part": {stat: here[stat] for stat in checked},
    }
    if len(checked) < len(_STATS):
        result["not_counted"] = [stat for stat in _STATS if stat not in checked]
    return result


def _top_scorers(players, plays, part):
    """The part's five best scorers; None when any player's points do not add up to the box score."""
    scorers = []
    for player in players:
        if not player["stats"]:
            continue
        if str(_count(plays, player["id"])["PTS"]) != str(player["stats"].get("PTS")):
            return None
        points = _count(part, player["id"])["PTS"]
        if points:
            scorers.append({"player": player["name"], "team": player["team"], "points": points})
    return sorted(scorers, key=lambda s: -s["points"])[:5]


def game_part(sport_path, request_data, get_team_schedule):
    # A blank or 0 is an option its caller filled in without using it.
    params = {key: value for key, value in request_data.get("params", {}).items() if value not in ("", 0, "0")}
    team_id, event_id, player_name = (params.get(key) for key in ("team_id", "event_id", "player"))
    basketball = sport_path.startswith("basketball/")
    halves = sport_path == "basketball/mens-college-basketball"
    numbers = {}
    for key in ("period", "last_minutes"):
        if key in params:
            numbers[key] = _whole(params[key])
            if numbers[key] is None:
                return _error(f"{key} must be a whole number of at least 1")
    if not numbers:
        return _error("Give period, last_minutes or both")
    if not (team_id or event_id):
        return _error("Give team_id (for the team's latest game) or event_id")
    if player_name and not basketball:
        return _error("player works for basketball only. Leave it out to get the plays")
    if player_name and not _words(str(player_name)):
        return _error("player must be a player's name")
    if not event_id:
        schedule = get_team_schedule({"params": {"team_id": team_id}})
        if schedule.get("error"):
            return schedule
        event_id = _latest_game(schedule)
        if not event_id:
            return _error("This team's current schedule has no started game. Give event_id for an older one")
    summary = espn_summary(sport_path, event_id)
    header = _header(summary) if summary else None
    if not header:
        if summary:
            # An empty or partial reply is not kept as the game's summary.
            with _espn_base._cache_lock:
                _espn_base._cache.pop(f"espn_summary:{sport_path}:{event_id}", None)
        return _error(f"No data found for event {event_id}")

    status, clock, sides = header
    if status.get("state") == "pre":
        return _error(f"This game has not started ({status.get('detail', '')})")
    home, away = (sides[side]["team"].get("abbreviation", "") for side in ("home", "away"))
    teams = {str(c["team"]["id"]): c["team"].get("abbreviation", "") for c in sides.values()}
    plays = _basketball_plays(summary, teams) if basketball else _football_plays(summary)
    plays = [play for play in plays if play["period"]]
    if not plays:
        return _error("ESPN has no plays for this game")

    period, minutes = numbers.get("period"), numbers.get("last_minutes")
    if period and not any(play["period"] == period for play in plays):
        return _error(f"This game has no {_period_name(period, halves)}")
    part = [play for play in plays if not period or play["period"] == period]
    if minutes:
        # The part ends with its period, or now in a live game's current period.
        now = _whole(clock.get("period")) if status.get("state") == "in" else None
        last = period or max(now or 0, *(play["period"] for play in plays))
        live = now == last
        lengths = {number: _period_seconds(sport_path, number, plays) for number in range(1, last + 1)}
        if not lengths[last]:
            return _error("College football overtime has no game clock. Give period without last_minutes")
        end = _seconds(clock.get("displayClock", 0)) if live else 0
        final = plays[-1]
        level = _whole(sides["home"].get("score")) == _whole(sides["away"].get("score"))
        if status.get("state") == "post" and not basketball and not level and final["period"] == last > _PERIODS[sport_path][0]:
            # An overtime that is won ends with time left: when its last drive ends, or else at its last play.
            drive = (normalize_football_drives(summary)["drives"] or [{}])[-1].get("end") or {}
            stop = _seconds(drive.get("clock")) if drive.get("period") == last else 0
            end = stop if stop > 0 else _seconds(final["clock"])

        def left(play):
            later = sum(lengths[number] for number in range(play["period"] + 1, last + 1))
            return _seconds(play["clock"]) + later - end

        # A play at 1:00 is in the last minute; one at 1:01 is not.
        part = [play for play in part if left(play) <= minutes * 60]
        if not part:
            return _error("ESPN has no plays in the last minute" if minutes == 1 else f"ESPN has no plays in the last {minutes} minutes")
    name = f"last {minutes} minutes" if minutes and minutes > 1 else "last minute" if minutes else ""
    if period:
        name = f"{name} of the {_period_name(period, halves)}" if name else _period_name(period, halves)

    first = plays.index(part[0])
    before = plays[first - 1] if first else {"home": 0, "away": 0}
    score = lambda play: {home: play["home"], away: play["away"]}  # noqa: E731
    result = {
        "game": {
            "event_id": str(event_id),
            "status": status.get("detail", ""),
            **{
                side: {"team": c["team"].get("displayName", ""), "score": _whole(c.get("score")) or 0}
                for side, c in sides.items()
            },
        },
        "part": name,
        "score_before": score(before),
        "score_after": score(part[-1]),
    }
    shown = part
    if basketball:
        players = _box_score(summary)
        scorers = _top_scorers(players, plays, part)
        if scorers is not None:
            result["top_scorers"] = scorers
        if player_name:
            found = _named(players, player_name)
            shown = [play for play in part if found and found[0]["id"] in play["who"]]
            if len(found) > 1:
                return _error(f"Which player? {', '.join(p['name'] for p in found)}")
            if found:
                result["player"] = _player_numbers(found[0], plays, part)
            else:
                result["player"] = {
                    "name": player_name,
                    "note": "Nobody by this name is in the game's box score. A player who was out is not listed in it.",
                }
    if len(shown) > _MAX_PLAYS:
        shown = [play for play in shown if play["scoring"]]
        result["plays_shown"] = "scoring plays only"
    result["plays"] = [
        {
            **{key: play[key] for key in ("period", "clock", "team", "text")},
            **({"score": f"{home} {play['home']}, {away} {play['away']}"} if play["scoring"] else {}),
        }
        for play in shown
    ]
    return result
