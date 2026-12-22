"""Where one soccer player is now: club, season numbers, latest match, next match and injury listing."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sports_skills import _espn_player
from sports_skills._espn_base import _as_dict
from sports_skills._espn_player import _PLAYER, _fold, _local, _read, _search, _when
from sports_skills.football._connector import (
    _get_fpl_bootstrap,
    _map_fpl_injury_status,
    _stat_number,
    get_player_season_stats,
    get_team_schedule,
)

#: Seconds to keep a player's page: a transfer shows within minutes.
_PAGE_TTL = 600


def _words(*names):
    return set(re.findall(r"[^\W_]+", " ".join(_fold(name) for name in names)))


def _fpl_listing(name):
    """The player's entry in the Premier League's fantasy game, or None unless exactly one fits.

    The game has full legal names ("Rodrigo Hernandez Cascante") and the name on the shirt ("Rodri").
    """
    listed = (_get_fpl_bootstrap() or {}).get("elements") or []
    found = [p for p in listed if _words(name) <= _words(p["first_name"], p["second_name"], p["web_name"])]
    if len(found) > 1:
        found = [p for p in found if _fold(p["web_name"]) == _fold(name)]
    return found[0] if len(found) == 1 else None


def _match(event, team_id, zone):
    """One match of the club's schedule from its side, or None."""
    sides = _as_dict(event).get("competitors") or []
    ours = next((s for s in sides if str(_as_dict(s.get("team")).get("id")) == team_id), None)
    theirs = next((s for s in sides if s is not ours), None)
    if not ours or not theirs:
        return None
    day, local_start = _local(event.get("start_time"), zone)
    match = {
        "event_id": str(event.get("id", "")),
        "status": event.get("status"),
        "competition": _as_dict(event.get("competition")).get("name", ""),
        "start_time": event.get("start_time"),
        "day": day,
        "local_start": local_start,
        "opponent": _as_dict(theirs.get("team")).get("name", ""),
        "home_away": ours.get("qualifier", ""),
    }
    if event.get("status") != "not_started":
        match["score"] = f"{ours.get('score')}-{theirs.get('score')}"
    return match


def _for_team(competitions, league, league_stats):
    """The sum of the season's competitions, or None when ESPN's list is known to miss matches.

    It misses some in Brazil's cups and state championships, and it can disagree with its own league totals.
    """
    if str(league).startswith("bra."):
        return None
    row = next((c["stats"] for c in competitions if c["league"] == league), {})
    if any(league_stats and row.get(key) != league_stats.get(key) for key in ("totalGoals", "goalAssists")):
        return None
    total = {}
    for competition in competitions:
        for key, value in competition["stats"].items():
            if isinstance(value, (int, float)):
                total[key] = total.get(key, 0) + value
    return total or None


def _count(number, noun):
    return f"{number} {noun if number == 1 else noun + 's'}"


def _numbers(stats, keeper):
    """ "2 goals and 1 assist", or a goalkeeper's clean sheets."""
    if keeper and "cleanSheet" in stats:
        clean, conceded = stats["cleanSheet"], stats.get("goalsConceded", 0)
        return f"{_count(clean, 'clean sheet')} and {_count(conceded, 'goal')} conceded"
    return f"{_count(stats.get('totalGoals', 0), 'goal')} and {_count(stats.get('goalAssists', 0), 'assist')}"


def _result(match):
    ours, _, theirs = match["score"].partition("-")
    if ours == theirs:  # a cup tie can be decided on penalties, which the score does not show
        return f"finished level {match['score']}"
    return f"{'won' if int(ours) > int(theirs) else 'lost'} {match['score']}"


def _summary(out, asked, keeper, zone):
    name, team, season = out["player"]["name"], out["team"], out["season_stats"]
    last, nxt, played = out["last_game"], out["next_game"], out["last_played"]
    league = f" ({team['league']})" if team and team["league"] else ""
    said = [f"{name} plays for {team['name']}{league}." if team else f"ESPN lists no current club for {name}."]
    if team and season:
        total, league_only = season["for_team"], season["league"] or {}
        in_league = (
            f"{_numbers(league_only, keeper)} in {league_only['appearances']} {team['league']} appearances"
            if league_only.get("appearances") and not keeper
            else ""
        )
        if total:
            text = f"{name} has {_numbers(total, keeper)} in all competitions for {team['name']} this season"
            said.append(f"{text}, including {in_league}." if in_league else f"{text}.")
        elif in_league:
            said.append(f"{name} has {in_league} this season.")
            if season["cups_incomplete"]:
                said.append(
                    "ESPN's numbers for Brazilian cups and state championships are incomplete:"
                    " search for a total across all competitions."
                )
        elif not season["competitions"]:
            said.append(f"ESPN lists no appearance for {team['name']} this season.")
    if last:
        text = f"Last match: {_when(last)}, {last['home_away']} against {last['opponent']}, {_result(last)} ({last['competition']})"
        if last["played"]:
            came = "started" if last["role"] == "Started" else "came on as a substitute"
            text += f"; {name} {came}: {_numbers(last['stats'], keeper).replace(' and ', ', ')}"
        elif last["played"] is False:
            text += f"; {name} did not play in it"
        said.append(text + ".")
    if played:
        said.append(f"{name} last played {played['local_start']}, against {played['opponent']}.")
    if nxt and nxt["status"] != "not_started":
        said.append(
            f"Playing now: {nxt['home_away']} against {nxt['opponent']}, {nxt['score']} ({nxt['competition']})."
        )
    elif last or nxt:
        if "today" not in [game["day"] for game in (last, nxt) if game]:
            today = _espn_player._now().astimezone(zone)
            said.append(f"No match today ({today:%a}, {today:%b} {today.day}).")
        if nxt:
            said.append(
                f"Next match: {_when(nxt)}, {nxt['home_away']} against {nxt['opponent']} ({nxt['competition']})."
            )
    injury = out["injury"]
    if injury:
        news = f" {injury['news']}." if injury["news"] else ""
        said.append(f"Injury listing (Fantasy Premier League): {injury['status']}.{news}")
    elif out["injury_checked"]:
        said.append(
            f"Fantasy Premier League lists no injury or suspension for {name};"
            " lineups are confirmed about an hour before kickoff."
        )
    else:
        said.append(
            f"No injury list was found for {name}: check recent news before saying whether {name} is fit or injured."
        )
    same = [p for p in out["other_players"] if _fold(p["name"]) == _fold(asked) != _fold(name)]
    if same:
        named = " and ".join(f"{p['name']} ({p['team'] or 'no club'})" for p in same)
        said.append(f"ESPN also has {named}, if that is who is meant.")
    if out["unavailable"]:
        said.append(f"Could not read: {', '.join(out['unavailable'])}.")
    return " ".join(said)


def get_player_status(request_data):
    """One soccer player's club, season, latest match, next match and injury listing.

    ``last_game`` is the club's latest finished match and ``played`` says whether the player was in
    it; when not, ``last_played`` is the player's own latest match, for club or country.
    ``season_stats.for_team`` adds up this season's competitions for the club. Injuries come from the
    Premier League's fantasy game, the only open list: ``injury_checked`` is False when the player is
    not on it. A source that cannot be read is named in ``unavailable``.
    """
    params = request_data.get("params", {})
    name = str(params.get("player_name") or "").strip()
    if not name:
        return {"error": True, "message": "player_name is required, for example 'Erling Haaland'."}
    timezone = params.get("timezone") or "America/New_York"
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, OSError, TypeError):
        return {
            "error": True,
            "message": f"timezone must be an IANA zone name (e.g. 'America/New_York'), got {timezone!r}",
        }
    players, err = _search("soccer/", name)
    if err:
        return err
    if not players:
        return {
            "error": True,
            "message": f"ESPN has no soccer player named {name!r}. Try the player's full name, or only the name on the shirt.",
        }
    # Many players go by one name, so ESPN's order decides among everyone who has it.
    players.sort(key=lambda p: not _words(name) <= _words(p["name"]))
    player_id = players[0]["player_id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        season_read = pool.submit(get_player_season_stats, {"params": {"player_id": player_id}})
        # ESPN serves a player under any league's address and names their own.
        page, page_error = _read(f"{_PLAYER}/soccer/eng.1/athletes/{player_id}", _PAGE_TTL)
        athlete, league = _as_dict(page.get("athlete")), _as_dict(page.get("league"))
        # The search can name the national team; the player's page has the club.
        club = _as_dict(athlete.get("team"))
        team_id = str(club.get("id") or "")
        name = athlete.get("displayName") or players[0]["name"]
        schedule_read = pool.submit(get_team_schedule, {"params": {"team_id": team_id}}) if team_id else None
        listing = _fpl_listing(name) if league.get("slug") == "eng.1" else None
        schedule = schedule_read.result() if schedule_read else {}
        season = season_read.result()

    failed = {
        "player page": page_error,
        "season stats": season.get("error"),
        "team schedule": schedule.get("error"),
    }
    last = _match(schedule.get("last_game"), team_id, zone)
    latest = next(iter(season.get("matches") or []), None)
    latest_stats = {key: _stat_number(value) for key, value in latest["stats"].items()} if latest else {}
    last_played = None
    if last:
        last["played"] = None if season.get("error") else bool(latest) and latest["event_id"] == last["event_id"]
        last["role"] = latest_stats.get("appearances") if last["played"] else None
        last["stats"] = latest_stats if last["played"] else None
    if latest and not (last and last["played"]):
        day, local_start = _local(latest["game_date"], zone)
        last_played = {
            "event_id": latest["event_id"],
            "day": day,
            "local_start": local_start,
            "competition": latest.get("competition", ""),
            "opponent": latest.get("opponent_name", ""),
            "result": latest.get("result", ""),
            "stats": latest_stats,
        }
    competitions = [
        c
        for c in _as_dict(season.get("season_totals")).get("competitions") or []
        if c["team_id"] == team_id and "friendly" not in c["league"] and c["league"] != "esp.joan_gamper"
    ]
    league_stats = _as_dict(season.get("league_totals")).get("stats")
    status = _map_fpl_injury_status(listing["status"]) if listing and listing["status"] != "a" else None
    position = _as_dict(athlete.get("position")).get("displayName", "")
    out = {
        "player": {"player_id": player_id, "name": name, "position": position},
        "team": {"id": team_id, "name": club.get("displayName", ""), "league": league.get("name", "")}
        if team_id
        else None,
        "last_game": last,
        "last_played": last_played,
        "next_game": _match(schedule.get("next_game"), team_id, zone),
        "injury": status and {"status": status, "news": listing["news"], "updated": listing.get("news_added") or ""},
        "injury_checked": bool(listing),
        "season_stats": None
        if season.get("error")
        else {
            "for_team": _for_team(competitions, league.get("slug"), league_stats),
            "cups_incomplete": str(league.get("slug")).startswith("bra."),
            "competitions": competitions,
            "league": league_stats,
        },
        "other_players": [
            {"player_id": p["player_id"], "name": p["name"], "team": p["team"] and p["team"]["name"]}
            for p in players[1:6]
        ],
        "timezone": timezone,
        "unavailable": [source for source, error in failed.items() if error],
    }
    out["summary"] = _summary(out, str(params["player_name"]), position == "Goalkeeper", zone)
    return out
