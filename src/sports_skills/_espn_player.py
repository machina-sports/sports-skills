"""Where one player is now: current team, injury listing, latest game, next game and season numbers (ESPN)."""

from __future__ import annotations

import datetime
import json
import re
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sports_skills._espn_base import (
    _USER_AGENT,
    _as_dict,
    _cache_get,
    _cache_set,
    _espn_rate_limiter,
    _http_fetch,
    _team_list,
    epoch_seconds,
    espn_request,
    espn_summary,
    espn_with_deadline,
    match_team,
    normalize_injuries,
    player_game_log,
    summary_game_state,
)
from sports_skills._names import people, surname

_SEARCH = "https://site.api.espn.com/apis/common/v3/search"
_PLAYER = "https://site.web.api.espn.com/apis/common/v3/sports"
#: Seconds the box score may add to an answer that is complete without it.
_BOX_SCORE_SECONDS = 5
#: A running game's status, "6:25 - 2nd": the time left.
_CLOCK = re.compile(r"^(\d{1,2}:\d{2}|\d{1,2}\.\d) - (\w+)$")
#: Seconds to keep a search result: a trade shows within minutes.
_SEARCH_TTL = 600
_INJURY_TTL = 300


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _fold(text):
    return (
        "".join(c for c in unicodedata.normalize("NFKD", str(text)) if not unicodedata.combining(c)).casefold().strip()
    )


def _player_key(name):
    """Keep the generation separate so a missing suffix need not hide a unique match."""
    folded = _fold(name)
    words = re.sub(r"[.'’,]", "", folded).replace("-", " ").split()
    suffix = ""
    if len(words) > 1 and words[-1] in {"jr", "sr", "ii", "iii", "iv", "v"} and not re.search(r"\bv\.,?$", folded):
        suffix = words.pop()
    # Join spaced initials before a surname, not a whole two-letter query.
    base = re.sub(r"\b[a-z](?: [a-z]\b)+(?= )", lambda m: m[0].replace(" ", ""), " ".join(words))
    return base, suffix


def _read(url, ttl):
    """(JSON, error) for one ESPN page."""
    data = _cache_get(url)
    if data is None:
        raw, err = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter)
        if err:
            return {}, err
        try:
            data = _as_dict(json.loads(raw.decode()))
        except ValueError:
            return {}, {"error": True, "message": "ESPN returned invalid JSON"}
        _cache_set(url, data, ttl=ttl)
    return data, None


def _search(sport_path, name, limit=10):
    """(players of one league that match a name, in ESPN's order, error)."""
    sport, league = sport_path.split("/")
    query = {"query": name, "type": "player", "sport": sport, "league": league, "limit": limit}
    data, err = _read(f"{_SEARCH}?{urllib.parse.urlencode(query)}", _SEARCH_TTL)
    players = []
    for item in data.get("items") or []:
        if _as_dict(item).get("type") != "player" or not item.get("id") or not item.get("displayName"):
            continue
        teams = [_as_dict(_as_dict(rel).get("core")) for rel in item.get("teamRelationships") or []]
        team = next((t for t in teams if t.get("id") and t.get("displayName")), None)
        players.append(
            {
                "player_id": str(item["id"]),
                "name": item["displayName"],
                "active": item.get("isActive") is True,
                "team": team
                and {"id": str(team["id"]), "name": team["displayName"], "abbreviation": team.get("abbreviation", "")},
            }
        )
    return players, err


def _by_name(players, name):
    """Sort a search's players by how well they fit the name, ESPN's order for ties; an error if the suffix fits none."""
    wanted, suffix = _player_key(name)
    keys = {p["name"]: _player_key(p["name"]) for p in players}
    explicit = {base for base, generation in keys.values() if generation}
    active_names = [keys[p["name"]][0] for p in players if p["active"]]

    def rank(player):
        base, generation = keys[player["name"]]
        if suffix and generation != suffix:
            # ESPN may omit a senior's suffix. Otherwise require a single active namesake
            # and no explicit generation for that name, even among retired results.
            unique = player["active"] and active_names.count(base) == 1 and base not in explicit
            if generation or (suffix != "sr" and not unique):
                return (2,)
        if base != wanted:
            return (1,)  # Keep partial matches in ESPN's order.
        # Among active namesakes an exact free agent beats a different generation with a team.
        return 0, not player["active"], generation != suffix, not player["team"]

    players.sort(key=rank)
    if players and rank(players[0]) == (2,):
        return {"error": True, "message": f"Could not match the requested suffix for {name!r} in ESPN's results."}
    return None


def _injury(sport_path, player_id):
    """(the injury on the player's own page or None, error).

    The league-wide report leaves out some players on injured reserve; their page has them.
    """
    data, err = _read(f"{_PLAYER}/{sport_path}/athletes/{player_id}", _INJURY_TTL)
    for listed in _as_dict(data.get("athlete")).get("injuries") or []:
        if _as_dict(listed).get("status") in (None, "", "Active"):
            continue
        details = _as_dict(listed.get("details"))
        return {
            "status": listed["status"],
            "type": details.get("type") or "",
            "detail": details.get("detail") or "",
            "return_date": str(details.get("returnDate") or "")[:10],
            "updated": str(listed.get("date") or "")[:10],
            "updated_at": listed.get("date"),
        }, None
    return None, err


def _team_listing(team, count):
    return {
        "player": None,
        "team": team["team"],
        "injuries": team["injuries"],
        "summary": f"{team['team']} is a team, not a player: this is its injury listing on ESPN ({count} listed).",
    }


def _team_injuries(sport_path, name):
    """The answer for a team's name ("San Francisco 49ers", "49ers"): its injury listing; None when it is no team."""
    wanted = _fold(name)
    for team in normalize_injuries(espn_request(sport_path, "injuries"))["teams"]:
        if wanted and f" {_fold(team['team'])}".endswith(f" {wanted}"):
            return _team_listing(team, len(team["injuries"]))
    return None


def _named_team(sport_path, name, partial):
    """The answer when ``name`` names one team (its injury listing) or several (which ones), else None.

    Its code, name or what fans call it, as ``match_team`` reads them; part of a name only with ``partial``.
    """
    found, near = match_team(sport_path, name, _team_list(espn_request(sport_path, "teams", {"limit": 1000})), partial)
    league = sport_path.split("/")[1].upper()
    if not found:
        if len({t["id"] for t in near}) < 2:
            return None
        listed = ", ".join(f"{t.get('displayName')} ({t['id']})" for t in near[:8])
        return {
            "error": True,
            "message": f"No single {league} team is called '{name}'. It can mean {listed}. "
            "Use the team's full name, or the player's full name.",
        }
    data = espn_request(sport_path, "injuries")
    if not isinstance(data, dict) or data.get("error") or not isinstance(data.get("injuries"), list):
        return {
            "error": True,
            "message": f"{found.get('displayName')} is a team, not a player, and ESPN's {league} injury listing "
            "could not be read. Try again shortly.",
        }
    for team in normalize_injuries(data)["teams"]:
        if team["team_id"] == found["id"] or team["team"] == found.get("displayName"):
            return _team_listing(team, len(team["injuries"]))
    return _team_listing({"team": found.get("displayName"), "injuries": []}, 0)


def _season_stats(sport_path, player_id):
    """(the short season line of the player's own page or None, error): averages in basketball, totals elsewhere."""
    data, err = _read(f"{_PLAYER}/{sport_path}/athletes/{player_id}/overview", _INJURY_TTL)
    line = _as_dict(data.get("statistics"))
    names = line.get("names") or []
    # "2026-27 General", "2026 Passing", but only "Stats" in basketball.
    named = re.match(r"\d{4}(-\d{2})?\b", str(line.get("displayName") or ""))
    splits = {
        _fold(split["displayName"]).replace(" ", "_"): dict(zip(names, split.get("stats") or []))
        for split in line.get("splits") or []
        if split.get("displayName") and split["displayName"] != "Projected"
    }
    return ({"season": named and named.group(0), **splits} if splits else None), err


def _local(start, zone, dated_only=False):
    """(relative day or None, "Mon, Dec 21, 5:15 PM PST") for one start time."""
    stamp = epoch_seconds(start)
    if stamp is None:
        return None, None
    # A start that is not set yet carries midnight Eastern as a placeholder: only its day is real.
    moment = datetime.datetime.fromtimestamp(stamp, ZoneInfo("America/New_York") if dated_only else zone)
    away = (moment.date() - _now().astimezone(zone).date()).days
    day = {-1: "yesterday", 0: "today", 1: "tomorrow"}.get(away)
    text = f"{moment:%a}, {moment:%b} {moment.day}"
    if abs(away) > 180:
        text += f", {moment.year}"
    if dated_only:
        return day, f"{text} (time not set)"
    return day, f"{text}, {moment.hour % 12 or 12}:{moment:%M %p} {moment.tzname()}"


def _game(event, team_id, zone):
    """One schedule event from the team's side, or None."""
    sides = _as_dict(event).get("competitors") or []
    ours = next((s for s in sides if str(_as_dict(s.get("team")).get("id")) == team_id), None)
    theirs = next((s for s in sides if s is not ours), None)
    if not ours or not theirs:
        return None
    day, local_start = _local(event.get("start_time"), zone, "TBD" in str(event.get("status_detail")))
    game = {
        "event_id": str(event.get("id", "")),
        "status": event.get("status"),
        "status_detail": event.get("status_detail"),
        "start_time": event.get("start_time"),
        "day": day,
        "local_start": local_start,
        "opponent": _as_dict(theirs.get("team")).get("name", ""),
        "home_away": ours.get("home_away", ""),
    }
    if event.get("status") != "not_started" and ours.get("score") is not None and theirs.get("score") is not None:
        game["score"] = f"{ours.get('score')}-{theirs.get('score')}"
    if event.get("status") == "closed":
        try:
            margin = int(ours.get("score")) - int(theirs.get("score"))
            game["result"] = "W" if margin > 0 else "L" if margin < 0 else "T"
        except (TypeError, ValueError):
            game["result"] = None
    return game


def _box_score(sport_path, event_id, player_id):
    """(the player's numbers or None, scores by team id, status text) from a game's box score, or None if it has none.

    ESPN's game log gets a game well after its end and its team schedule has no score for some games in progress.
    A line that spans several tables (passing and rushing) keeps them apart by name.
    """
    try:
        deadline = time.monotonic() + _BOX_SCORE_SECONDS
        summary = _as_dict(espn_with_deadline(deadline, espn_summary, sport_path, event_id))
    except TimeoutError:
        return None
    if not summary:
        return None
    tables = {}
    for side in _as_dict(summary.get("boxscore")).get("players") or []:
        for table in side.get("statistics") or []:
            for row in table.get("athletes") or []:
                if str(_as_dict(row.get("athlete")).get("id")) == player_id and row.get("stats"):
                    name = table.get("name") or table.get("type") or ""
                    tables[name] = dict(zip(table.get("keys") or [], row["stats"]))
    game = next(iter(_as_dict(summary.get("header")).get("competitions") or []), {})
    scores = {str(side.get("id")): side.get("score") for side in game.get("competitors") or []}
    detail = _as_dict(_as_dict(game.get("status")).get("type")).get("shortDetail")
    stats = next(iter(tables.values())) if len(tables) == 1 else tables or None
    return stats, scores, detail, summary_game_state(summary)


def _add_live_line(game, box, team_id):
    """Put the score and the player's numbers so far on a game in progress."""
    stats, scores, detail, state = box
    ours, theirs = scores.get(team_id), next((s for team, s in scores.items() if team != team_id), None)
    if ours and theirs:
        game["score"] = f"{ours}-{theirs}"
        game["status_detail"] = detail or game["status_detail"]
    game["played"], game["stats"] = bool(stats), stats
    if state == "post":
        # The team schedule is kept for two minutes and can still call a finished game live.
        game["status"] = "closed"


def _when(game):
    return ", ".join(part for part in (game["day"], game["local_start"]) if part)


def _eastern_date(game):
    """The league's date ("2026-12-22") of a game, or None."""
    start = epoch_seconds(game["start_time"]) if game else None
    return start and f"{datetime.datetime.fromtimestamp(start, ZoneInfo('America/New_York')):%Y-%m-%d}"


def _official(report, name, team, game, zone):
    """The player's line in the league's own injury report, or None when it does not cover the next game."""
    date = _eastern_date(game)
    if not date:
        return None
    filed = next((t for t in report["teams"] if t["team"] == team["name"] and t["game_date"] == date), None)
    if not filed:
        return None
    base, suffix = _player_key(name)
    matches = [p for p in filed["players"] if _player_key(p["name"])[0] == base]
    candidates = matches
    if suffix:
        candidates = [p for p in matches if _player_key(p["name"])[1] == suffix]
    listed = candidates[0] if len(candidates) == 1 else None
    missing = "Not listed" if filed["submitted"] else "Not filed yet"
    if matches and not listed:
        missing = "Ambiguous name"
    return {
        "status": listed["status"] if listed else missing,
        "reason": listed["reason"] if listed else "",
        "published": _local(report["published"], zone)[1],
    }


def _time_left(match):
    clock, period = match.groups()
    return f"{clock} left in {'the ' if period[0].isdigit() else ''}{period}"


def _summary(out, zone):
    name, team, last, nxt = out["player"]["name"], out["team"], out["last_game"], out["next_game"]
    said = [f"{name} plays for the {team['name']}." if team else f"ESPN lists no current team for {name}."]
    if last:
        result = {"W": "won", "L": "lost", "T": "tied"}.get(last["result"], "final")
        text = f"Last game: {_when(last)}, {last['home_away']} against the {last['opponent']}, {result} {last['score']}"
        if last["played"]:
            text += f"; {name} played in it"
        elif last["played"] is False:
            text += f"; {name} has no stat line from it on ESPN"
        said.append(text + ".")
    if out["last_played"]:
        said.append(f"Latest stat line for {name}: {out['last_played']['local_start']}.")
    if (
        (last or nxt)
        and "today" not in [g["day"] for g in (last, nxt) if g]
        and (not nxt or nxt["status"] == "not_started")
    ):
        today = _now().astimezone(zone)
        said.append(f"No game today ({today:%a}, {today:%b} {today.day}).")
    if nxt and nxt["status"] == "not_started":
        said.append(f"Next game: {_when(nxt)}, {nxt['home_away']} against the {nxt['opponent']}.")
    elif nxt:
        over = nxt["status"] == "closed"
        text = f"{'Just finished' if over else 'Playing now'}, {nxt['home_away']} against the {nxt['opponent']}"
        if nxt.get("score"):
            # Named: "22-21" next to a player and an opponent was read the other way round.
            ours, theirs = nxt["score"].split("-")
            text += f": {team['name']} {ours}, {nxt['opponent']} {theirs}"
        text += f" ({_CLOCK.sub(_time_left, nxt['status_detail'] or '')})."
        if nxt.get("played"):
            text += f" {name} has played in it; the {'line' if over else 'line so far'} is in next_game.stats."
        elif "played" in nxt:
            text += f" {name} has no stat line in it{'' if over else ' so far'}."
        else:
            text += f' For {name}\'s line call get_game_summary(event_id="{nxt["event_id"]}").'
        said.append(text)
    injury, official = out["injury"], out["official_report"]
    filed = official["status"] if official else None
    if filed == "Not filed yet":
        said.append(f"The {team['name']} have not filed the NBA's official injury report for that game yet.")
    elif official:
        source = f"The NBA's official injury report for that game (published {official['published']})"
        if filed == "Ambiguous name":
            said.append(f"{source}: could not match {name} to a unique entry.")
        elif filed != "Not listed":
            why = f": {official['reason']}" if official["reason"] else ""
            said.append(f"{source} lists {name} as {filed}{why}.")
        else:
            said.append(f"{source} does not list {name}.")
    if injury:
        kind = f" ({injury['type']})" if injury["type"] else ""
        back = ""
        try:
            back_on = datetime.date.fromisoformat(injury["return_date"])
        except ValueError:  # no date listed
            pass
        else:
            back = (
                f", ESPN's estimated return {back_on:%a}, {back_on:%b} {back_on.day}"
                " (often only the team's next game, not a confirmed return)"
            )
        said.append(f"Injury listing: {injury['status']}{kind}{back}.")
        if injury["type"] == "Rest" and last:
            updated = epoch_seconds(injury.get("updated_at"))
            start = epoch_seconds(last["start_time"])
            if updated is not None and start is not None and updated < start:
                said.append("ESPN updated this rest listing before the last game.")
    elif filed in (None, "Not filed yet") and team and "injury listing" not in out["unavailable"]:
        said.append("ESPN lists no injury. Teams confirm lineups on game day.")
    if out["unavailable"]:
        said.append(f"Could not read: {', '.join(out['unavailable'])}.")
    return " ".join(said)


def espn_player_status(sport_path, params, get_team_schedule, get_official_report=None):
    """One player's current team, injury listing, latest team game and next game.

    ``last_game`` is the team's latest finished game and ``played`` says whether the
    player has a stat line from it; when not, ``last_played`` is the player's own
    latest recorded stat line. ``season_stats`` is ESPN's short line for the season, with the
    postseason, last five games and career when it has them. ``official_report`` is the player's
    line in the league's own injury report (``get_official_report``) for the next game.
    ``rested_last_game`` stays false: a missing stat line cannot confirm rest. A source
    that cannot be read is named in ``unavailable``, never returned as "nothing found".
    """
    name = str(params.get("player_name") or "").strip()
    if not name:
        return {"error": True, "message": "player_name is required, for example 'LeBron James'."}
    timezone = params.get("timezone") or "America/New_York"
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, OSError, TypeError):
        return {
            "error": True,
            "message": f"timezone must be an IANA zone name (e.g. 'America/New_York'), got {timezone!r}",
        }
    players, err = _search(sport_path, name)
    if not players and not err and surname(name):  # "JaMarr Chase", "Vlad Guerrero": the search wants the listed spelling
        players, err = _search(sport_path, surname(name), limit=50)
        players = people(name, players, active="active")
        if len({p["name"] for p in players}) > 1:
            players = []
    if err:
        return err
    # A player with every word asked as a word of their name keeps it ("Washington", "KC"); a hit that only
    # starts like a word asked ("Kingston" for "Kings") leaves the name to be a team's ("Kings", "Sox").
    wanted = set(" ".join(_player_key(name)).split())

    def says(player):
        return wanted <= set(" ".join(_player_key(player["name"])).split())

    if wanted and not any(says(p) for p in players):
        team = _named_team(sport_path, name, partial=not players)
        if team:
            return team
    if not players:
        team = _team_injuries(sport_path, name)
        if team:
            return team
        league = sport_path.split("/")[1].upper()
        return {
            "error": True,
            "message": f"ESPN has no {league} player named {name!r}. Check the spelling or the league; retired players may be missing.",
        }
    err = _by_name(players, name)
    if err:
        return err
    found, others = players[0], players[1:]
    team = found["team"]

    with ThreadPoolExecutor(max_workers=5) as pool:
        log_read = pool.submit(
            player_game_log,
            sport_path,
            {"player_id": found["player_id"], "season_type": "all", "sort_by": "game_date", "limit": 1},
        )
        schedule_read = pool.submit(get_team_schedule, {"params": {"team_id": team["id"]}}) if team else None
        injury_read = pool.submit(_injury, sport_path, found["player_id"])
        stats_read = pool.submit(_season_stats, sport_path, found["player_id"])
        official_read = pool.submit(get_official_report) if get_official_report and team else None
        log = log_read.result()
        schedule = schedule_read.result() if schedule_read else {}
        injury, injury_error = injury_read.result()
        season_stats, stats_error = stats_read.result()
        report, report_error = official_read.result() if official_read else (None, None)
    failed = {
        "team schedule": schedule.get("error"),
        "game log": log.get("error"),
        "injury listing": injury_error,
        "season stats": stats_error,
        "official injury report": report_error,
    }
    unavailable = [source for source, error in failed.items() if error]

    line = next(iter(log.get("games") or []), None)
    if season_stats:
        if not (season_stats.get("regular_season") or season_stats.get("postseason")):
            season_stats["season"] = None
        elif not season_stats["season"] and line and line.get("season_type") in ("regular", "postseason", "playin"):
            season_stats["season"] = log.get("season_label") or log.get("season")

    last = _game(schedule.get("last_game"), team["id"], zone) if team else None
    last_played = None
    if last:
        last["played"] = None if log.get("error") else bool(line) and line["game_id"] == last["event_id"]
        last["stats"] = line["stats"] if last["played"] else None
        box = None if last["played"] else _box_score(sport_path, last["event_id"], found["player_id"])
        if box and box[0] and box[3] != "in":
            last["played"], last["stats"] = True, box[0]
    if line and not (last and last["played"]):
        day, local_start = _local(line["game_date"], zone)
        last_played = {
            "event_id": line["game_id"],
            "day": day,
            "local_start": local_start,
            "opponent": line.get("opponent_name", ""),
            "result": line.get("result", ""),
            "stats": line["stats"],
        }
    next_game = _game(schedule.get("next_game"), team["id"], zone) if team else None
    if next_game and next_game["status"] != "not_started":
        box = _box_score(sport_path, next_game["event_id"], found["player_id"])
        if box:
            _add_live_line(next_game, box, team["id"])
    out = {
        "player": {key: found[key] for key in ("player_id", "name", "active")},
        "team": team,
        "last_game": last,
        "last_played": last_played,
        "next_game": next_game,
        "injury": injury,
        "rested_last_game": False,
        "official_report": _official(report, found["name"], team, next_game, zone) if report else None,
        "season_stats": season_stats,
        "other_players": [{**p, "team": p["team"] and p["team"]["name"]} for p in others],
        "timezone": timezone,
        "unavailable": unavailable,
    }
    out["summary"] = _summary(out, zone)
    return out
