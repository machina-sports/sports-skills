"""Who has the hardest or easiest schedule left: every team ranked by its remaining opponents' records."""

from __future__ import annotations

import datetime
from zoneinfo import ZoneInfo

from sports_skills._espn_base import _now, espn_request

_EASTERN = ZoneInfo("America/New_York")
#: More months than any regular season has.
_MONTHS = 9
#: More games than any league plays in a month. ESPN's own default stops at 100.
_LIMIT = 500
#: A longer list of opponents says nothing at a glance.
_OPPONENTS_SHOWN = 6


def _games_left(sport_path):
    """(regular-season games that have not started, error), reading one month at a time."""
    today = datetime.datetime.fromtimestamp(_now(), _EASTERN)
    year, month = today.year, today.month
    games = []
    for index in range(_MONTHS):
        data = espn_request(sport_path, "scoreboard", {"dates": f"{year}{month:02d}", "limit": _LIMIT})
        if data.get("error"):
            return [], data
        found = []
        for event in data.get("events") or []:
            competition = (event.get("competitions") or [{}])[0]
            status = (competition.get("status") or {}).get("type") or {}
            if (
                (event.get("season") or {}).get("type") == 2
                and status.get("state") == "pre"
                and status.get("name") not in ("STATUS_POSTPONED", "STATUS_CANCELED")
            ):
                sides = {
                    side.get("homeAway"): str((side.get("team") or {}).get("id", ""))
                    for side in competition.get("competitors") or []
                }
                found.append((event.get("date", ""), sides.get("home"), sides.get("away")))
        # Late in a month the rest of it can be empty while the season goes on.
        if not found and index:
            break
        games += found
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return sorted(games), None


def _numbers(row):
    """(wins, losses, ties or overtime losses, whether the third number is overtime losses)."""
    overtime = "overtime_losses" in row
    third = row.get("overtime_losses") if overtime else row.get("ties")
    return int(row["wins"]), int(row["losses"]), int(third or 0), overtime


def _written(wins, losses, third, overtime):
    return f"{wins}-{losses}-{third}" if third or overtime else f"{wins}-{losses}"


def _share(wins, losses, third, _overtime):
    """Win percentage with a tie as half a win, which in the NHL is the share of the points."""
    played = wins + losses + third
    return round((wins + third / 2) / played, 3) if played else 0.0


def _belongs(wanted, conference, division):
    wanted = str(wanted).strip().lower()
    initials = "".join(word[0] for word in conference.lower().split())
    names = {
        conference.lower(),
        conference.lower().removesuffix(" conference"),
        conference.lower().removesuffix("ern conference"),
        initials,
        division.lower(),
        division.lower().removesuffix(" division"),
    }
    return wanted in names


def _in_words(teams, share):
    """The first of ``teams`` and everyone tied with it."""
    first = teams[0]
    tied = [team["team"] for team in teams if team[share] == first[share]]
    names = tied[0] if len(tied) == 1 else f"{', '.join(tied[:-1])} and {tied[-1]}, tied"
    records = {team["opponents_record"] for team in teams if team[share] == first[share]}
    percent = f"{first[share]:.3f}".removeprefix("0")
    if len(records) > 1:
        return f"{names}: remaining opponents' combined record is worth {percent}"
    return f"{names}: remaining opponents are {first['opponents_record']} combined ({percent})"


def schedule_strength(sport_path, get_standings, request_data):
    """Rank every team of a league, conference or division by the opponents it still has to play."""
    asked = request_data.get("params", {}).get("conference")
    standings = get_standings({"params": {}})
    if standings.get("error"):
        return standings
    rows, places = {}, {}
    for table in standings["groups"]:
        for row in table["entries"]:
            team = row["team"]["id"]
            rows[team] = row
            places[team] = (table.get("conference") or "", row.get("division") or "")
    wanted = {team for team, place in places.items() if not asked or _belongs(asked, *place)}
    if not wanted:
        known = sorted({name for place in places.values() for name in place if name})
        return {"error": True, "message": f"Unknown conference or division {asked!r}: use one of {', '.join(known)}."}

    games, error = _games_left(sport_path)
    if error:
        return error
    left = {}
    for _, home, away in games:
        if home in rows and away in rows:
            left.setdefault(home, []).append(("vs", away))
            left.setdefault(away, []).append(("at", home))

    teams = []
    for team in wanted & set(left):
        met = [_numbers(rows[opponent]) for _, opponent in left[team]]
        overtime = met[0][3]
        combined = (*(sum(numbers[i] for numbers in met) for i in range(3)), overtime)
        share = "opponents_points_pct" if overtime else "opponents_win_pct"
        entry = {
            "team": rows[team]["team"]["name"],
            "abbreviation": rows[team]["team"].get("abbreviation", ""),
            "record": _written(*_numbers(rows[team])),
            "games_left": len(met),
            "home_games": sum(1 for place, _ in left[team] if place == "vs"),
            "away_games": sum(1 for place, _ in left[team] if place == "at"),
            "opponents_record": _written(*combined),
            share: _share(*combined),
        }
        if len(met) <= _OPPONENTS_SHOWN:
            entry["opponents"] = [
                f"{place} {rows[opponent]['team']['name']} ({_written(*_numbers(rows[opponent]))})"
                for place, opponent in left[team]
            ]
        teams.append(entry)
    result = {"season": standings.get("season"), "conference": asked or "whole league"}
    if not teams:
        return {**result, "teams": [], "count": 0, "note": "No regular-season games are left to rank."}

    teams.sort(key=lambda entry: (-entry[share], entry["team"]))
    ranked = []
    for position, entry in enumerate(teams, 1):
        tied = ranked and ranked[-1][share] == entry[share]
        ranked.append({"rank": ranked[-1]["rank"] if tied else position, **entry})
    return {
        **result,
        "hardest": _in_words(ranked, share),
        "easiest": _in_words(sorted(ranked, key=lambda entry: (entry[share], entry["team"])), share),
        "teams": ranked,
        "count": len(ranked),
        "note": (
            "Every team's remaining regular-season games, hardest first, by the opponents' combined record so far. "
            "An opponent met twice counts twice."
        ),
    }
