"""Who has the hardest or easiest schedule left: every team ranked by its remaining opponents' records."""

from __future__ import annotations

import datetime
from fractions import Fraction
from zoneinfo import ZoneInfo

from sports_skills._espn_base import ESPN_STATUS_MAP, _as_dict, _now, epoch_seconds, espn_request, incomplete_page

_EASTERN = ZoneInfo("America/New_York")
#: Bound scans without a calendar. A published season can also include the playoffs.
_MONTHS = 9
#: More games than any league plays in a month. ESPN's own default stops at 100.
_LIMIT = 500
#: A longer list of opponents says nothing at a glance.
_OPPONENTS_SHOWN = 6


def _end_month(page, season, period):
    """NFL lists season phases; NBA and NHL list days. The season end also covers playoffs."""
    leagues = page.get("leagues")
    if not isinstance(leagues, list) or not leagues:
        return None
    league = _as_dict(leagues[0])
    # September pages can still carry last season's entire calendar.
    year = _as_dict(league.get("season")).get("year")
    if year is not None and str(year) != str(season):
        return None
    ends = []
    for phases in (league.get("seasons"), league.get("calendar")):
        if not isinstance(phases, list):
            continue
        for phase in phases:
            if not isinstance(phase, dict):
                continue
            kind = phase.get("type", phase.get("value"))
            if isinstance(kind, dict):
                kind = kind.get("type", kind.get("id"))
            if phase.get("label") == "Regular Season" or kind in (2, "2"):
                ends.append(phase.get("endDate"))
        if phases and all(isinstance(day, str) for day in phases):
            ends.append(max(phases))
    ends.append(_as_dict(league.get("season")).get("endDate"))
    for end in ends:
        if not isinstance(end, str):
            continue
        try:
            date = datetime.datetime.fromisoformat(end.replace("Z", "+00:00"))
            if date.tzinfo:
                date = date.astimezone(_EASTERN)
            end = date.strftime("%Y%m")
            # A matching season can already be over. An undated calendar may be stale.
            if year is not None or end >= period:
                return end
        except (ValueError, OverflowError):
            continue
    return None


def _regular_competition(event):
    """Exhibitions and the NBA Cup final have season type 2 but do not affect standings."""
    if _as_dict(event.get("season")).get("type") in (1, 3, 4, 5):
        return None
    comps = event.get("competitions")
    if not isinstance(comps, list) or len(comps) != 1 or not isinstance(comps[0], dict):
        raise ValueError("expected one competition")
    comp = comps[0]
    kind = _as_dict(comp.get("type"))
    if not kind.get("abbreviation") and not kind.get("id"):
        raise ValueError("missing competition type")
    if (kind.get("abbreviation") or "STD") != "STD" or str(kind.get("id") or "1") != "1":
        return None
    statuses = [_as_dict(_as_dict(item.get("status")).get("type")) for item in (event, comp)]
    if any(s.get("name") in ("STATUS_CANCELED", "STATUS_CANCELLED") for s in statuses):
        if any(s.get("state") == "in" for s in statuses):
            raise ValueError("conflicting canceled and live status")
        return None
    return comp, statuses


def _remaining_game(event, comp, statuses, season, records, postponed):
    """Status determines whether play has begun. A kickoff time can be a placeholder."""
    info = _as_dict(event.get("season"))
    if info.get("type") != 2 or not season or str(info.get("year")) != str(season):
        raise ValueError(f"missing or mismatched season (standings: {season})")
    postponed_game = any(s.get("name") == "STATUS_POSTPONED" for s in statuses)
    if postponed_game:
        if any(s.get("completed") or ESPN_STATUS_MAP.get(str(s.get("name"))) == "closed" for s in statuses):
            raise ValueError("conflicting postponed and final status")
    elif all(
        s.get("state") == "post" and s.get("completed") is True and ESPN_STATUS_MAP.get(str(s.get("name"))) == "closed"
        for s in statuses
    ):
        return None
    start = epoch_seconds(event.get("date"))
    if start is None or ("date" in comp and epoch_seconds(comp["date"]) != start):
        raise ValueError("missing or conflicting start time")
    if postponed_game:
        postponed[event["id"]] = start
        return None
    competitors = comp.get("competitors")
    if not isinstance(competitors, list) or len(competitors) != 2:
        raise ValueError("expected two competitors")
    sides = {}
    for side in competitors:
        team = str(_as_dict(_as_dict(side).get("team")).get("id", ""))
        if team not in records:
            raise ValueError(f"team {team or '(missing ID)'} has no usable standings record")
        place = side.get("homeAway")
        if place not in ("home", "away"):
            raise ValueError("missing home or away designation")
        sides[place] = team
    if set(sides) != {"home", "away"} or sides["home"] == sides["away"]:
        raise ValueError("invalid home and away teams")
    # ESPN adds live phases (e.g. shootouts) outside the shared status map.
    # Require a named phase on both levels and rule out contradictory states.
    if all(
        s.get("state") == "in" and not s.get("completed")
        and isinstance(s.get("name"), str)
        and s["name"].startswith("STATUS_") and s["name"] not in ("STATUS_", "STATUS_TBD", "STATUS_UNKNOWN")
        and ESPN_STATUS_MAP.get(s["name"]) not in ("not_started", "closed", "suspended", "cancelled", "postponed")
        for s in statuses
    ):
        return None
    if not all(s.get("state") == "pre" and not s.get("completed") for s in statuses):
        raise ValueError("missing or conflicting game status")
    if any(s.get("name") not in ("STATUS_SCHEDULED", "STATUS_DELAYED", "STATUS_RAIN_DELAY") for s in statuses):
        raise ValueError("not confirmed as scheduled")
    return start, sides["home"], sides["away"], comp.get("neutralSite") is True, comp.get("timeValid") is False


def _games_left(sport_path, season, records, warnings, postponed):
    now = _now()
    today = datetime.datetime.fromtimestamp(now, _EASTERN)
    year, month = today.year, today.month
    games, seen = [], set()
    usable = False
    end = None
    for index in range(12):
        period = f"{year}{month:02d}"
        # A decoded 200 may be an outage or a partial page. Do not cache it as a schedule.
        data = espn_request(sport_path, "scoreboard", {"dates": period, "limit": _LIMIT}, cache=False)
        if _as_dict(data).get("error"):
            return [], False, {**data, "message": f"{period}: {data.get('message', 'scoreboard unavailable')}"}
        if incomplete_page(data) or len(data["events"]) >= _LIMIT:
            return [], False, {"error": True, "message": f"{period}: incomplete scoreboard."}
        end = end or _end_month(data, season, period)
        before = len(games)
        for number, event in enumerate(data["events"], 1):
            event = _as_dict(event)
            key = event.get("id")
            valid_id = type(key) in (str, int) and str(key).strip()
            label = f"event {key}" if valid_id else f"row {number}"
            try:
                regular = _regular_competition(event)
                if regular is None:
                    continue
                if not valid_id:
                    raise ValueError("missing event ID")
                if str(key) in seen:
                    raise ValueError("duplicate event")
                seen.add(str(key))
                game = _remaining_game(event, *regular, season, records, postponed)
            except (ValueError, OverflowError) as exc:
                warnings.append(f"{period} {label}: {exc}.")
                continue
            if game:
                games.append(game)
            # A final or live game is usable even though it adds nothing to games left.
            if key not in postponed:
                usable = True
        if end and period >= end:
            break
        if not end and index and before == len(games):
            warnings.append(f"{period}: no season end supplied; later months were assumed empty.")
            break
        if index + 1 == (12 if end else _MONTHS):
            warnings.append(f"{period}: reached the scan limit; later months were assumed empty.")
            break
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    future = sum(start > now for start in postponed.values())
    if future:
        noun = "game" if future == 1 else "games"
        warnings.append(f"{future} postponed {noun} with a future start excluded from games left.")
    return sorted(games), usable, None


def _back_to_backs(starts):
    """Count adjacent Eastern dates, not adjacent UTC dates."""
    days = {datetime.datetime.fromtimestamp(start, _EASTERN).date() for start in starts}
    return sum(1 for day in days if day + datetime.timedelta(days=1) in days)


def _numbers(row):
    """Reject missing, fractional or negative counts rather than inventing a record."""
    overtime = "overtime_losses" in row
    third = row["overtime_losses"] if overtime else row.get("ties", 0)
    values = (row.get("wins"), row.get("losses"), third)
    if not all(str(value).isdecimal() and len(str(value)) <= 3 for value in values):
        return None
    return (*map(int, values), overtime)


def _written(wins, losses, third, overtime):
    return f"{wins}-{losses}-{third}" if third or overtime else f"{wins}-{losses}"


def _share(wins, losses, third, _overtime):
    """Win percentage with a tie as half a win, which in the NHL is the share of the points."""
    played = wins + losses + third
    return Fraction(2 * wins + third, 2 * played) if played else None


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


def _tied_with_first(teams, field):
    """The first of ``teams`` and everyone tied with it, by name."""
    tied = [team["team"] for team in teams if team[field] == teams[0][field]]
    return tied[0] if len(tied) == 1 else f"{', '.join(tied[:-1])} and {tied[-1]}, tied"


def _in_words(teams, share):
    first = teams[0]
    names = _tied_with_first(teams, share)
    records = {team["opponents_record"] for team in teams if team[share] == first[share]}
    percent = f"{float(first[share]):.3f}".removeprefix("0")
    if len(records) > 1:
        return f"{names}: remaining opponents' combined record is worth {percent}"
    return f"{names}: remaining opponents are {first['opponents_record']} combined ({percent})"


def _rank(teams, share):
    """Keep exact ratios through sorting, ties and summaries. Unplayed records come last, unranked."""
    teams.sort(key=lambda row: (row[share] is None, -(row[share] or 0), row["team"]))
    ranked = [row for row in teams if row[share] is not None]
    if not ranked:
        reason = "No games have been played by these opponents." if teams else "No confirmed games to rank."
        return {"hardest": reason, "easiest": reason}
    hardest = _in_words(ranked, share)
    easiest = _in_words(sorted(ranked, key=lambda row: (row[share], row["team"])), share)
    previous = None
    for position, row in enumerate(ranked, 1):
        if row[share] != previous:
            rank = position
        row["rank"] = rank
        previous = row[share]
        row[share] = round(float(previous), 3)
    return {"hardest": hardest, "easiest": easiest}


def schedule_strength(sport_path, get_standings, request_data):
    """Rank every team of a league, conference or division by the opponents it still has to play."""
    asked = request_data.get("params", {}).get("conference")
    if asked is not None and (not isinstance(asked, str) or not asked.strip()):
        return {"error": True, "message": "Supply a non-empty conference or division name."}
    standings = get_standings({"params": {}})
    if standings.get("error"):
        return standings
    season = standings.get("season")
    result = {"season": season, "conference": asked or "whole league"}
    if standings.get("defaulted_from"):
        message = "Only last season's final records are available. No current schedule ranking."
        result.update(
            defaulted_from=standings["defaulted_from"], note=standings.get("note"),
            teams=[], count=0, hardest=None, easiest=None,
        )
        return {"status": False, "message": message, "data": result}

    rows, places, records = {}, {}, {}
    warnings = []
    for table in standings["groups"]:
        for row in table["entries"]:
            identity = _as_dict(_as_dict(row).get("team"))
            team = str(identity.get("id") or "")
            if not team or not identity.get("name"):
                warnings.append("Missing team in standings.")
                continue
            rows[team] = row
            places[team] = (table.get("conference") or "", row.get("division") or table.get("division") or "")
            record = _numbers(row)
            if record is None:
                warnings.append(f"Invalid record for {identity['name']}.")
            else:
                records[team] = record
    wanted = {team for team, place in places.items() if not asked or _belongs(asked, *place)}
    if not wanted:
        if not rows:
            return {"error": True, "message": "No usable standings."}
        if any(not division for _, division in places.values()):
            return {"error": True, "message": "Division standings unavailable. Try a conference instead."}
        known = sorted({name for place in places.values() for name in place if name})
        return {"error": True, "message": f"Unknown conference or division {asked!r}: use one of {', '.join(known)}."}

    postponed = {}
    games, usable, error = _games_left(sport_path, season, records, warnings, postponed)
    if error:
        return error
    left, starts = {}, {}
    tentative = set()
    for start, home, away, neutral, placeholder in games:
        if placeholder:
            tentative.update((home, away))
        left.setdefault(home, []).append(("neutral" if neutral else "vs", away))
        left.setdefault(away, []).append(("neutral" if neutral else "at", home))
        starts.setdefault(home, []).append(start)
        starts.setdefault(away, []).append(start)
    # Football is weekly.
    consecutive = not sport_path.startswith("football/")

    overtime = sport_path.startswith("hockey/")
    share = "opponents_points_pct" if overtime else "opponents_win_pct"
    teams = []
    for team in wanted & set(left):
        met = [records[opponent] for _, opponent in left[team]]
        combined = (*(sum(numbers[i] for numbers in met) for i in range(3)), overtime)
        entry = {
            "rank": None,
            "team": rows[team]["team"]["name"],
            "abbreviation": rows[team]["team"].get("abbreviation", ""),
            "record": _written(*records[team]),
            "games_left": len(met),
            "home_games": sum(1 for place, _ in left[team] if place == "vs"),
            "away_games": sum(1 for place, _ in left[team] if place == "at"),
            "neutral_games": sum(1 for place, _ in left[team] if place == "neutral"),
            "opponents_record": _written(*combined),
            share: _share(*combined),
        }
        if consecutive:
            entry["back_to_backs_left"] = _back_to_backs(starts[team])
        if len(met) <= _OPPONENTS_SHOWN:
            entry["opponents"] = [
                f"{place} {rows[opponent]['team']['name']} ({_written(*records[opponent])})"
                for place, opponent in left[team]
            ]
        teams.append(entry)
    result.update(_rank(teams, share))
    note = "Teams with no games left are omitted."
    if not teams:
        note = "No confirmed regular-season games to rank. " + note
    else:
        if teams[0]["rank"] is not None:
            note += " Ranked by opponents' combined records. An opponent met twice counts twice."
        if teams[-1]["rank"] is None:
            note += " Teams whose opponents have played no games have no percentage or rank."
        if consecutive:
            for name, sign in (("most_back_to_backs", -1), ("fewest_back_to_backs", 1)):
                order = sorted(teams, key=lambda row: (sign * row["back_to_backs_left"], row["team"]))
                first = order[0]["back_to_backs_left"]
                result[name] = f"{_tied_with_first(order, 'back_to_backs_left')}: {first}"
                # Without it, a conference's own leader was taken for the league's second.
                behind = [row for row in order if row["back_to_backs_left"] != first]
                if behind:
                    result[name] += f"; next {_tied_with_first(behind, 'back_to_backs_left')}: {behind[0]['back_to_backs_left']}"
            note += " A back-to-back is two games on consecutive Eastern days, both still to play."
            if tentative & wanted:
                note += " Some times are unconfirmed; back-to-back counts use the listed dates and may change."
    # ESPN retains original postponements even after listing makeup games under new IDs.
    if postponed:
        noun = "game" if len(postponed) == 1 else "games"
        note += f" {len(postponed)} postponed {noun}; makeup dates count once listed."
    message = ""
    if warnings:
        noun = "issue" if len(warnings) == 1 else "issues"
        message = f"Incomplete schedule ({len(warnings)} {noun}). " + " ".join(warnings[:3])
        result["warnings"] = warnings
        note = message + " " + note
    result.update(teams=teams, count=len(teams), complete=not warnings, note=note)
    return {"status": usable or not warnings, "message": message, "data": result}
