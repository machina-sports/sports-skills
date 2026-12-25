"""Where one soccer player is now: club, season numbers, latest match, next match and injury listing."""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sports_skills import _espn_player
from sports_skills._espn_base import (
    _as_dict,
    _cache_get,
    _cache_set,
    _espn_rate_limiter,
    epoch_seconds,
    espn_with_deadline,
    schedule_bookends,
)
from sports_skills._espn_player import _PLAYER, _SEARCH, _SEARCH_TTL, _USER_AGENT, _fold, _local, _when
from sports_skills._names import people, surname
from sports_skills.football import _connector
from sports_skills.football._connector import (
    _FPL_STATUS_MAP,
    _get_fpl_bootstrap,
    _league_totals,
    _stat_number,
    get_player_season_stats,
    get_team_schedule,
)

#: Seconds to keep a player's page: a transfer shows within minutes.
_PAGE_TTL = 600
#: Seconds for the whole lookup. A healthy one takes two or three; past this, what is missing is named.
_LOOKUP_SECONDS = 20.0
#: ESPN's states of a match that is being played (``suspended`` and ``delayed`` are not).
_LIVE = {"live", "halftime", "period_break", "1st_half", "2nd_half"}


def _words(*names):
    return set(re.findall(r"[^\W_]+", " ".join(_fold(name) for name in names)))


def _like(asked, name):
    """Whether a found name shares a word with the asked one ("Fernand" is the start of "Fernandes")."""
    found = _words(name)
    return any(any(word.startswith(part) for word in found) for part in _words(asked))


def _read(url, ttl, valid):
    """(JSON, error) for one ESPN page. A reply without the expected shape is an error, and is not kept."""
    data = _cache_get(url)
    if data is None:
        raw, err = _espn_player._http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter)
        if err:
            return {}, err
        try:
            data = json.loads(raw.decode())
        except ValueError:
            return {}, {"error": True, "message": "ESPN returned invalid JSON"}
        if not isinstance(data, dict) or not valid(data):
            return {}, {"error": True, "message": "ESPN returned an unreadable reply"}
        _cache_set(url, data, ttl=ttl)
    return data, None


def _search(sport_path, name, limit=10):
    """(soccer players that match a name, in ESPN's order, error)."""
    sport, league = sport_path.split("/")
    query = {"query": name, "type": "player", "sport": sport, "league": league, "limit": limit}
    url = f"{_SEARCH}?{urllib.parse.urlencode(query)}"
    data, err = _read(url, _SEARCH_TTL, lambda d: isinstance(d.get("items"), list))
    players = []
    for item in data.get("items") or []:
        item = _as_dict(item)
        if item.get("type") != "player" or not item.get("id") or not item.get("displayName"):
            continue
        relations = item.get("teamRelationships")
        teams = [_as_dict(_as_dict(rel).get("core")) for rel in (relations if isinstance(relations, list) else [])]
        team = next((t for t in teams if t.get("id") and t.get("displayName")), None)
        players.append(
            {
                "player_id": str(item["id"]),
                "name": str(item["displayName"]),
                "active": item.get("isActive") is True,
                "league": str(item.get("league") or ""),
                "team": team
                and {"id": str(team["id"]), "name": team["displayName"], "abbreviation": team.get("abbreviation", "")},
            }
        )
    return players, err


def _fpl_listing(name, club=None, bootstrap=None):
    """The player's entry in the Premier League's fantasy game, or None unless exactly one fits.

    Without ``club`` every club counts; ``get_player_status`` always names it.
    """
    bootstrap = _get_fpl_bootstrap() if bootstrap is None else bootstrap
    return _fpl_entry(name, club, bootstrap)[0]


def _fpl_entry(name, club, bootstrap):
    """(the player's entry in the Premier League's fantasy game or None, whether the list could be read).

    Only players of the same club count, and only one may fit. The game has full legal names
    ("Rodrigo Hernandez Cascante") and the name on the shirt ("Rodri").
    """
    bootstrap = _as_dict(bootstrap)
    teams, listed = bootstrap.get("teams"), bootstrap.get("elements")
    if not isinstance(teams, list) or not isinstance(listed, list):
        return None, False
    club = club if club is None else _as_dict(club)
    names = {
        _fold((club or {}).get(key)) for key in ("displayName", "shortDisplayName", "name") if (club or {}).get(key)
    }
    abbreviation = (club or {}).get("abbreviation")
    ours = {
        t.get("id")
        for t in map(_as_dict, teams)
        if _fold(t.get("name") or "") in names or (abbreviation and t.get("short_name") == abbreviation)
    }
    rows = [p for p in map(_as_dict, listed) if club is None or p.get("team") in ours]
    found = [
        p
        for p in rows
        if _words(name) <= _words(p.get("first_name") or "", p.get("second_name") or "", p.get("web_name") or "")
    ]
    if len(found) > 1:
        found = [p for p in found if _fold(p.get("web_name") or "") == _fold(name)]
    if len(found) != 1:
        return None, True
    row = found[0]
    news = row.get("news")
    if row.get("status") not in _FPL_STATUS_MAP or not isinstance(news if news is not None else "", str):
        return None, False
    return row, True


def _forget_fpl():
    """Drop the kept fantasy list so the next lookup reads it again."""
    with _connector._cache_lock:
        _connector._cache.pop("fpl:/bootstrap-static/", None)


def _match(event, team_id, zone):
    """One match of the club's schedule from its side, or None."""
    event = _as_dict(event)
    sides = event.get("competitors") or []
    ours = next((s for s in map(_as_dict, sides) if str(_as_dict(s.get("team")).get("id")) == team_id), None)
    theirs = next((s for s in map(_as_dict, sides) if s is not ours), None)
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
    """The sum of the season's competitions, or None when it cannot be checked against the league's own totals.

    ESPN's list misses some matches in Brazil's cups and state championships, it can file a league
    under another team, and its league totals can disagree with it.
    """
    if str(league).startswith("bra.") or not league_stats:
        return None
    row = next((c["stats"] for c in competitions if c["league"] == league), None)
    if row is None or any(row.get(key) != league_stats.get(key) for key in ("totalGoals", "goalAssists")):
        return None
    total = {}
    for competition in competitions:
        for key, value in competition["stats"].items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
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


def _counted(stats, keeper):
    """Whether one match's row has the numbers ``_numbers`` tells."""
    if keeper and "cleanSheet" in stats:
        return isinstance(stats["cleanSheet"], int) and isinstance(stats.get("goalsConceded", 0), int)
    return all(isinstance(stats.get(key), int) for key in ("totalGoals", "goalAssists"))


def _result(match):
    ours, _, theirs = str(match.get("score")).partition("-")
    if not (ours.isdigit() and theirs.isdigit()):
        return "score not listed"
    if ours == theirs:  # a cup tie can be decided on penalties, which the score does not show
        return f"finished level {match['score']}"
    return f"{'won' if int(ours) > int(theirs) else 'lost'} {match['score']}"


def _summary(out, asked, keeper, zone, late, league_name):
    name, team, season = out["player"]["name"], out["team"], out["season_stats"]
    last, nxt, played = out["last_game"], out["next_game"], out["last_played"]
    missing, conflict, unconfirmed = out["unavailable"], out.get("club_conflict"), out.get("club_unconfirmed")
    league = f" ({team['league']})" if team and team["league"] else ""
    if conflict:
        page, counted = conflict["player_page"], conflict["season_stats"]
        other = counted["name"]
        said = [
            f"ESPN's pages disagree on {name}'s club: the player page names {page['name'] or 'ESPN team ' + page['id']},"
            f" but this season's {league_name or 'league'} numbers are for {other}. Check which is current."
        ]
        # The season's numbers are told for the club they were read for.
        team = {"name": other, "league": league_name}
    elif unconfirmed:
        page, other = unconfirmed["player_page"], unconfirmed["search"]
        said = [
            f"ESPN's player page names {page['name'] or 'ESPN team ' + page['id']} as {name}'s club, but its search"
            f" names {other['name']}, and this season's numbers that would settle it could not be read."
        ]
    elif team:
        said = [f"{name} plays for {team['name']}{league}."]
    elif "player page" in missing:
        said = [f"{name}'s current club could not be read."]
    else:
        said = [f"ESPN lists no current club for {name}."]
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
            came = {"Started": " started", "Sub": " came on as a substitute"}.get(last["role"], " played in it")
            numbers = _numbers(last["stats"], keeper).replace(" and ", ", ") if _counted(last["stats"], keeper) else ""
            text += f"; {name}{came}" + (f": {numbers}" if numbers else "")
        elif last["played"] is False:
            text += f"; {name} did not play in it"
        said.append(text + ".")
    if played and (played["local_start"] or played["opponent"]):
        when = f" {played['local_start']}," if played["local_start"] else ""
        against = f" against {played['opponent']}" if played["opponent"] else ""
        said.append(f"{name} last played{when}{against}.".replace(",.", "."))
    if nxt and nxt["status"] in _LIVE:
        said.append(
            f"Playing now: {nxt['home_away']} against {nxt['opponent']}, {nxt['score']} ({nxt['competition']})."
        )
    elif last or nxt:
        if "team fixtures" not in missing and "today" not in [game["day"] for game in (last, nxt) if game]:
            today = _espn_player._now().astimezone(zone)
            said.append(f"No match today ({today:%a}, {today:%b} {today.day}).")
        if nxt:
            state = "" if nxt["status"] == "not_started" else f"; ESPN lists it as {nxt['status']}, at {nxt['score']}"
            said.append(
                f"Next match: {_when(nxt)}, {nxt['home_away']} against {nxt['opponent']} ({nxt['competition']}){state}."
            )
    injury = out["injury"]
    if injury and injury["status"] == "available":
        # Listed as available, but with a note: often a suspension or a knock still to be assessed.
        said.append(f"Fantasy Premier League lists {name} as available, with this note: {injury['news']}.")
    elif injury:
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
    same = [p for p in out["other_players"] if _fold(p["name"]) == _fold(asked)]
    if same:
        named = " and ".join(f"{p['name']} ({p['team'] or 'no club'})" for p in same)
        said.append(f"ESPN also has {named}, if that is who is meant.")
    if missing:
        said.append(f"Could not read: {', '.join(missing)}.")
    if late:
        said.append(f"The lookup stops after {_LOOKUP_SECONDS:.0f} seconds: {', '.join(late)} did not answer in time.")
    return " ".join(said)


def _within(deadline, read, *args):
    """(what ``read`` returned, None) or (None, "late"/"failed"), never past the deadline."""
    try:
        return espn_with_deadline(deadline, read, *args), None
    except TimeoutError:
        return None, "late"
    except Exception:  # noqa: BLE001 - a source that breaks is named, not raised
        return None, "failed"


def _wait(future, deadline):
    try:
        return future.result(timeout=max(0.0, deadline - time.monotonic()))
    except Exception:  # noqa: BLE001 - a read past the deadline is named, not waited for
        return None, "late" if time.monotonic() >= deadline else "failed"


def _played_rows(season, zone):
    """The player's own matches, newest first, with their numbers and local times."""
    rows = []
    for match in season.get("matches") or []:
        match = _as_dict(match)
        day, local_start = _local(match.get("game_date"), zone)
        rows.append(
            {
                "event_id": str(match.get("event_id", "")),
                "start_time": match.get("game_date") or "",
                "day": day,
                "local_start": local_start,
                "competition": match.get("competition", ""),
                "opponent": match.get("opponent_name", ""),
                "result": match.get("result", ""),
                "stats": {key: _stat_number(value) for key, value in _as_dict(match.get("stats")).items()},
            }
        )
    return rows


def _lookup(name, params, timezone, zone, deadline, late):
    players, why = _within(deadline, _search, "soccer/", name)
    if why == "late":
        return {"error": True, "message": f"ESPN's player search did not answer within {_LOOKUP_SECONDS:.0f} seconds."}
    players, err = players or ([], None)
    if why or (err and "status_code" not in err):
        return {"error": True, "message": "ESPN's player search sent a reply that could not be read; try again."}
    if err:
        return err
    # Many players go by one name, so ESPN's order decides among everyone who has it.
    players.sort(key=lambda p: not _words(name) <= _words(p["name"]))
    found = next((p for p in players if _like(name, p["name"])), None)
    if not found and surname(name):  # "Mo Salah", "Vinicius Jr": the search wants the listed spelling
        more, _ = _within(deadline, _search, "soccer/", surname(name), 50)
        players = people(name, (more or ([], None))[0], active="active")
        found = players[0] if len({p["name"] for p in players}) == 1 else None
    if not found:
        return {
            "error": True,
            "message": f"ESPN has no soccer player named {name!r}. Try the player's full name, or only the name on the shirt.",
        }
    player_id = found["player_id"]
    others = [p for p in players if p is not found]
    failed = {}

    pool = ThreadPoolExecutor(max_workers=2)
    try:
        season_read = pool.submit(_within, deadline, get_player_season_stats, {"params": {"player_id": player_id}})
        # ESPN serves a player under any league's address and names their own.
        page, why = _within(
            deadline,
            _read,
            f"{_PLAYER}/soccer/eng.1/athletes/{player_id}",
            _PAGE_TTL,
            lambda d: str(_as_dict(d.get("athlete")).get("id")) == player_id,
        )
        page, page_error = page or ({}, why)
        failed["player page"] = why or page_error
        athlete, league = _as_dict(page.get("athlete")), _as_dict(page.get("league"))
        slug = league.get("slug")
        # The search can name the national team; the player's page has the club.
        club = _as_dict(athlete.get("team"))
        team_id = str(club.get("id") or "")
        name = athlete.get("displayName") or found["name"]
        schedule_read = (
            pool.submit(_within, deadline, get_team_schedule, {"params": {"team_id": team_id}}) if team_id else None
        )
        listing, listed = None, False
        if slug == "eng.1" and team_id:
            bootstrap, why = _within(deadline, _get_fpl_bootstrap)
            listing, listed = _fpl_entry(name, club, bootstrap) if bootstrap else (None, False)
            failed["injury list"] = why or not listed
            if bootstrap and not listed:
                _forget_fpl()
        schedule, why = _wait(schedule_read, deadline) if schedule_read else ({}, None)
        schedule = _as_dict(schedule)
        failed["team schedule"] = why or schedule.get("error")
        season, why = _wait(season_read, deadline)
        season = _as_dict(season)
        listed_leagues = [_as_dict(c) for c in _as_dict(season.get("season_totals")).get("competitions") or []]
        league_row = next((c for c in listed_leagues if slug and c.get("league") == slug), None)
        readable = bool(listed_leagues or season.get("matches") or "stat_names" in season)
        failed["season stats"] = why or season.get("error") or not readable
        # ESPN can leave an old club on the player's page (Sam Kerr: Western New York Flash) while
        # this season's league numbers are for another (Gotham FC). Then neither is told as his club.
        in_league = {c.get("team_id") for c in listed_leagues if slug and c.get("league") == slug and c.get("team_id")}
        # Only when the search agrees with the season (a split alone can carry a stale team id).
        hit = _as_dict(found.get("team"))
        counted = team_id
        if team_id and team_id not in in_league and str(hit.get("id") or "") in in_league:
            counted = str(hit["id"])
        # Without the season, a search naming another club in the page's own league cannot be settled
        # either way (the page can be stale, as for Thomas Müller's "MLS All-Stars"). A search naming a
        # national team, in another league, does not dispute the page (Alex Morgan).
        unsettled = bool(
            team_id
            and failed["season stats"]
            and hit.get("id")
            and str(hit["id"]) != team_id
            and slug
            and found.get("league") == slug
        )
        competitions = [
            c
            for c in _as_dict(season.get("season_totals")).get("competitions") or []
            if isinstance(c, dict)
            and c.get("team_id") == counted
            and "friendly" not in str(c.get("league"))
            and c.get("league") != "esp.joan_gamper"
        ]
        league_totals = _as_dict(season.get("league_totals"))
        if league_row and not failed["season stats"] and season.get("league") != slug:
            # The overview named another league first (a transfer): read the club's league itself.
            year = re.match(r"(\d{4})", str(league_row.get("competition")))
            if year:
                read, why = _within(deadline, _league_totals, player_id, slug, int(year.group(1)))
                league_totals = _as_dict(read and read[0]) if not why else {}
        league_stats = _as_dict(league_totals.get("stats")) if league_totals.get("league") == slug else None
        failed["league totals"] = bool(league_row and not failed["season stats"] and not league_stats)
        coverage = _as_dict(schedule.get("coverage")).get("completeness") == "partial"
        failed["team fixtures"] = coverage
    finally:
        # A context manager would wait for a slow read even after the deadline.
        pool.shutdown(wait=False, cancel_futures=True)

    conflict = unconfirmed = None
    page_club = {"id": team_id, "name": club.get("displayName", "")}
    if counted != team_id:
        conflict = {"player_page": page_club, "season_stats": {"id": counted, "name": hit["name"]}}
    elif unsettled:
        unconfirmed = {"player_page": page_club, "search": {"id": str(hit["id"]), "name": hit["name"]}}
    if conflict or unconfirmed:
        # The page's club cannot be told, so neither can its matches or its injury list.
        schedule, coverage, listing = {}, False, None
        for source in ("team schedule", "team fixtures", "injury list"):
            failed[source] = None
    if coverage:
        # Only the upcoming fixtures were missing: the results still give the latest match.
        schedule = {**schedule, "last_game": schedule_bookends(schedule.get("events"))["last_game"], "next_game": None}
    last = _match(schedule.get("last_game"), team_id, zone)
    rows = [] if failed["season stats"] else _played_rows(season, zone)
    rows.sort(key=lambda row: row["start_time"], reverse=True)
    log_known = bool(rows) or (not failed["season stats"] and "stat_names" in season)
    if last:
        mine = next((row for row in rows if row["event_id"] == last["event_id"]), None)
        # The log keeps the latest five matches: it says he missed the club's only when it reaches back that far.
        start = epoch_seconds(last["start_time"]) or 0
        reaches = not rows or any((epoch_seconds(row["start_time"]) or start + 1) <= start for row in rows)
        last["played"] = True if mine else (False if log_known and reaches else None)
        last["role"] = mine["stats"].get("appearances") if mine else None
        last["stats"] = mine["stats"] if mine else None
    newest = rows[0] if rows else None
    last_played = None
    if newest and not (last and newest["event_id"] == last["event_id"]):
        last_played = {
            key: newest[key] for key in ("event_id", "day", "local_start", "competition", "opponent", "result", "stats")
        }
    code = listing and listing.get("status")
    news = (listing or {}).get("news") or ""
    status = _FPL_STATUS_MAP[code] if code and (code != "a" or news) else None
    position = _as_dict(athlete.get("position")).get("displayName", "")
    for source, error in failed.items():
        if error == "late":
            late.append(source)
    out = {
        "player": {"player_id": player_id, "name": name, "position": position},
        "team": {"id": team_id, "name": club.get("displayName", ""), "league": league.get("name", "")}
        if team_id and not (conflict or unconfirmed)
        else None,
        "club_conflict": conflict,
        "club_unconfirmed": unconfirmed,
        "last_game": last,
        "last_played": last_played,
        "next_game": _match(schedule.get("next_game"), team_id, zone),
        "injury": status and {"status": status, "news": news, "updated": listing.get("news_added") or ""},
        "injury_checked": bool(listing),
        "season_stats": None
        if failed["season stats"]
        else {
            "for_team": _for_team(competitions, slug, league_stats),
            "cups_incomplete": str(slug).startswith("bra."),
            "competitions": competitions,
            "league": league_stats,
        },
        "other_players": [
            {"player_id": p["player_id"], "name": p["name"], "team": p["team"] and p["team"]["name"]}
            for p in others[:5]
        ],
        "timezone": timezone,
        "unavailable": [source for source in _SOURCES if failed.get(source)],
    }
    out["summary"] = _summary(
        out, str(params["player_name"]), position == "Goalkeeper", zone, late, league.get("name", "")
    )
    return out


#: The order sources are named in ``unavailable``.
_SOURCES = ("player page", "season stats", "league totals", "team schedule", "team fixtures", "injury list")


def get_player_status(request_data):
    """One soccer player's club, season, latest match, next match and injury listing.

    ``last_game`` is the club's latest finished match and ``played`` says whether the player was in
    it (None when ESPN's list of his matches does not reach back to it); ``last_played`` is the
    player's own latest match, for club or country, when it is another one.
    ``season_stats.for_team`` adds up this season's competitions for the club, when they agree with
    the league's own totals. Injuries come from the Premier League's fantasy game, the only open
    list: ``injury_checked`` is False when the player is not on it for his club. A source that cannot
    be read is named in ``unavailable``, and the lookup stops after ``_LOOKUP_SECONDS``.
    """
    params = _as_dict(request_data).get("params")
    params = params if isinstance(params, dict) else {}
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
    late = []
    try:
        return _lookup(name, params, timezone, zone, time.monotonic() + _LOOKUP_SECONDS, late)
    except Exception:  # noqa: BLE001 - nothing ESPN sends may break the call
        return {"error": True, "message": f"ESPN's pages for {name!r} could not be read together; try again."}
