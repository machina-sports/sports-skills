"""College Football (CFB) data connector — ESPN public API.

Provides scores, standings, rosters, schedules, game summaries,
rankings (AP/Coaches polls), and news for NCAA Division I FBS football.
"""

import json
import logging
import time
import urllib.parse

from sports_skills._espn_base import (
    _USER_AGENT,
    ESPN_STATUS_MAP,
    _cache_get,
    _cache_set,
    _current_year,
    _espn_rate_limiter,
    _http_fetch,
    broadcast_names,
    competitor_record,
    default_standings_season,
    epoch_seconds,
    espn_core_request,
    espn_news,
    espn_player_game_log,
    espn_poll_labels,
    espn_rankings_week,
    espn_request,
    espn_summary,
    espn_team_id,
    espn_team_schedule,
    espn_web_request,
    espn_week_rankings,
    event_note,
    event_season_type,
    fetch_season,
    football_player_points,
    name_subject,
    normalize_boxscore,
    normalize_core_stats,
    normalize_football_drives,
    normalize_futures,
    normalize_injuries,
    normalize_odds,
    normalize_score,
    normalize_scoring_plays,
    normalize_summary_odds,
    normalize_team_schedule,
    normalize_team_stats,
    schedule_bookends,
    scoreboard_coverage,
    scoreboard_season,
    standings_fields,
    team_logo,
)

logger = logging.getLogger("sports_skills.cfb")

SPORT_PATH = "football/college-football"

# CFB has 754+ FBS teams — default ESPN limit (50) is far too low.
_TEAMS_LIMIT = 1000


# ============================================================
# ESPN Response Normalizers
# ============================================================


def _normalize_event(espn_event):
    """Normalize an ESPN scoreboard event to a standard format."""
    comp = espn_event.get("competitions", [{}])[0]
    status_obj = comp.get("status", espn_event.get("status", {}))
    status_type = status_obj.get("type", {}).get("name", "")
    status_detail = status_obj.get("type", {}).get("shortDetail", "")

    competitors = []
    for c in comp.get("competitors", []):
        team = c.get("team", {})
        linescores = c.get("linescores", [])

        # College-specific: curatedRank (AP poll ranking, 99 = unranked)
        curated = c.get("curatedRank", {})
        rank = curated.get("current", 99)

        competitors.append({
            "team": {
                "id": str(team.get("id", "")),
                "name": team.get("displayName", ""),
                "abbreviation": team.get("abbreviation", ""),
                "location": team.get("location", ""),
                "mascot": team.get("name", ""),
                "short_name": team.get("shortDisplayName", ""),
                "logo": team_logo(team),
                "conference_id": team.get("conferenceId", ""),
            },
            "home_away": c.get("homeAway", ""),
            "score": normalize_score(c["score"]) if c.get("score") is not None else None,  # none sent is not 0
            "period_scores": [int(p.get("value", 0)) for p in linescores],
            "record": competitor_record(c),
            "winner": c.get("winner", False),
            "rank": rank if rank != 99 else None,
        })

    odds = normalize_odds(comp.get("odds", []))

    broadcasts = broadcast_names(comp)

    week_info = espn_event.get("week", {})

    # Conference competition metadata
    groups = comp.get("groups", {})

    return {
        "id": str(espn_event.get("id", "")),
        "name": espn_event.get("name", ""),
        "short_name": espn_event.get("shortName", ""),
        "status": ESPN_STATUS_MAP.get(status_type, status_type),
        "status_detail": status_detail,
        "start_time": comp.get("date", espn_event.get("date", "")),
        "start_ts": epoch_seconds(comp.get("date", espn_event.get("date", ""))),
        "season_type": event_season_type(espn_event),
        "neutral_site": comp.get("neutralSite") is True,
        "venue": {
            "name": comp.get("venue", {}).get("fullName", ""),
            "city": comp.get("venue", {}).get("address", {}).get("city", ""),
            "state": comp.get("venue", {}).get("address", {}).get("state", ""),
        },
        "competitors": competitors,
        "odds": odds,
        "broadcasts": broadcasts,
        "week": week_info.get("number") if week_info else None,
        "event_note": event_note(comp),
        "conference": groups.get("name", "") if groups else "",
    }


def _parse_record(record):
    """``"12-2"`` / ``"8-3-1"`` -> ``("12", "2")``; None when not a record."""
    parts = str(record or "").split("-")
    if len(parts) < 2 or not all(p.strip().isdigit() for p in parts):
        return None
    return parts[0].strip(), parts[1].strip()


def _win_pct(overall):
    if not overall:
        return "0"
    wins, losses = int(overall[0]), int(overall[1])
    games = wins + losses
    return f"{wins / games:.3f}" if games else "0"


def _normalize_standings_entries(standings_data):
    """Parse entries from an ESPN standings block."""
    entries = []
    for entry in standings_data.get("entries", []):
        team = entry.get("team", {})
        # ESPN lists the season totals first, then repeats the same stat names
        # for each split (home, away, vs. conference, vs. ranked). Keep the
        # first occurrence so the fields are season totals, not the last split.
        stats = {}
        for s in entry.get("stats", []):
            stats.setdefault(s["name"], s.get("displayValue", s.get("value", "")))
        # CFB has no top-level losses/winPercent; the overall record ("12-2") does.
        overall = _parse_record(stats.get("overall"))
        entries.append({
            "team": {
                "id": str(team.get("id", "")),
                "name": team.get("displayName", ""),
                "abbreviation": team.get("abbreviation", ""),
                "logo": team.get("logos", [{}])[0].get("href", "") if team.get("logos") else "",
            },
            "wins": stats.get("wins", overall[0] if overall else "0"),
            "losses": stats.get("losses", overall[1] if overall else "0"),
            "win_pct": stats.get("winPercent", stats.get("winPct", _win_pct(overall))),
            "points_for": stats.get("pointsFor", "0"),
            "points_against": stats.get("pointsAgainst", "0"),
            "streak": stats.get("streak", ""),
            "conference_record": stats.get("conferenceRecord", stats.get("vs. Conf.", "")),
        })
    return entries


def _normalize_standings(espn_data):
    """Normalize ESPN standings with conference groups.

    Handles two ESPN response structures:
    - All conferences: children[] array with each conference
    - Single conference (group filter): root object IS the conference
    """
    groups = []

    # When filtered by group, the root object IS the conference (no children[])
    if not espn_data.get("children") and espn_data.get("standings"):
        conference_name = espn_data.get("name", espn_data.get("abbreviation", ""))
        entries = _normalize_standings_entries(espn_data["standings"])
        if entries:
            groups.append({
                "conference": conference_name,
                "division": "",
                "entries": entries,
            })
        return groups

    for child in espn_data.get("children", []):
        conference_name = child.get("name", child.get("abbreviation", ""))

        # Check for division sub-groups
        if child.get("children"):
            for division in child["children"]:
                division_name = division.get("name", "")
                standings = division.get("standings", {})
                entries = _normalize_standings_entries(standings)
                if entries:
                    groups.append({
                        "conference": conference_name,
                        "division": division_name,
                        "entries": entries,
                    })
        elif child.get("standings"):
            entries = _normalize_standings_entries(child["standings"])
            if entries:
                groups.append({
                    "conference": conference_name,
                    "division": "",
                    "entries": entries,
                })
    return groups


def _normalize_team(espn_team):
    """Normalize an ESPN team object."""
    team = espn_team.get("team", espn_team)
    logos = team.get("logos", [])
    return {
        "id": str(team.get("id", "")),
        "name": team.get("displayName", ""),
        "abbreviation": team.get("abbreviation", ""),
        "nickname": team.get("nickname", team.get("shortDisplayName", "")),
        "location": team.get("location", ""),
        "color": team.get("color", ""),
        "logo": logos[0].get("href", "") if logos else "",
        "is_active": team.get("isActive", True),
    }


def _normalize_roster(espn_data):
    """Normalize ESPN roster response (positional groups like NFL)."""
    athletes = []
    for group in espn_data.get("athletes", []):
        position_group = group.get("position", "")
        for item in group.get("items", []):
            athlete = item
            athletes.append({
                "id": str(athlete.get("id", "")),
                "name": athlete.get("displayName", athlete.get("fullName", "")),
                "jersey": athlete.get("jersey", ""),
                "position": athlete.get("position", {}).get("abbreviation", position_group),
                "age": athlete.get("age", ""),
                "height": athlete.get("displayHeight", ""),
                "weight": athlete.get("displayWeight", ""),
                "experience": athlete.get("experience", {}).get("years", ""),
                "status": athlete.get("status", {}).get("type", ""),
            })
    return athletes


def _normalize_game_summary(summary_data):
    """Normalize ESPN game summary with box score and scoring plays."""
    if not summary_data:
        return {"error": True, "message": "No summary data available"}

    header = summary_data.get("header", {})
    competitions = header.get("competitions", [{}])
    comp = competitions[0] if competitions else {}

    game_info = {
        "id": header.get("id", ""),
        "status": comp.get("status", {}).get("type", {}).get("name", ""),
        "status_detail": comp.get("status", {}).get("type", {}).get("shortDetail", ""),
        "start_time": comp.get("date", ""),
        "venue": {
            "name": summary_data.get("gameInfo", {}).get("venue", {}).get("fullName", ""),
            "city": summary_data.get("gameInfo", {}).get("venue", {}).get("address", {}).get("city", ""),
        },
    }

    competitors = []
    for c in comp.get("competitors", []):
        team = c.get("team", [{}])
        if isinstance(team, list):
            team = team[0] if team else {}
        rank = c.get("rank", "")
        competitors.append({
            "team": {
                "id": str(team.get("id", "")),
                "name": team.get("displayName", team.get("location", "")),
                "abbreviation": team.get("abbreviation", ""),
                "location": team.get("location", ""),
                "mascot": team.get("name", ""),
                "short_name": team.get("shortDisplayName", ""),
                "logo": team_logo(team),
            },
            "home_away": c.get("homeAway", ""),
            "score": c.get("score", "0"),
            "winner": c.get("winner", False),
            "record": competitor_record(c),
            "rank": rank if rank else None,
            "linescores": [ls.get("displayValue", "0") for ls in c.get("linescores", [])],
        })

    # Box score — player tables live under boxscore["players"], not ["teams"].
    box_teams = normalize_boxscore(summary_data.get("boxscore", {}))

    # Scoring plays — ESPN curates scoringPlays for CFB; the helper falls back to
    # plays[] otherwise and backfills team identity from competitors.
    scoring_plays = normalize_scoring_plays(summary_data, competitors)

    # Leaders
    leaders = []
    for leader_group in summary_data.get("leaders", []):
        team = leader_group.get("team", {})
        categories = []
        for cat in leader_group.get("leaders", []):
            top = cat.get("leaders", [{}])
            top_leader = top[0] if top else {}
            athlete = top_leader.get("athlete", {})
            categories.append({
                "category": cat.get("displayName", cat.get("name", "")),
                "leader": {
                    "name": athlete.get("displayName", ""),
                    "position": athlete.get("position", {}).get("abbreviation", ""),
                    "value": top_leader.get("displayValue", ""),
                },
            })
        leaders.append({
            "team": {
                "id": str(team.get("id", "")),
                "name": team.get("displayName", ""),
            },
            "categories": categories,
        })

    return {
        "game_info": game_info,
        "competitors": competitors,
        "player_points": football_player_points(
            scoring_plays, competitors, box_teams, live=comp.get("status", {}).get("type", {}).get("completed") is False
        ),
        "boxscore": box_teams,
        "scoring_plays": scoring_plays,
        "leaders": leaders,
        "odds": normalize_summary_odds(summary_data),
    }


def _normalize_rankings(espn_data):
    """Normalize ESPN rankings (AP Top 25, Coaches Poll, etc.)."""
    polls = []
    for ranking in espn_data.get("rankings", []):
        teams = []
        for entry in ranking.get("ranks", []):
            team = entry.get("team", {})
            teams.append({
                "rank": entry.get("current", ""),
                "previous_rank": entry.get("previous", ""),
                "trend": entry.get("trend", ""),
                "team": team.get("nickname", team.get("displayName", team.get("location", ""))),
                "team_id": str(team.get("id", "")),
                "abbreviation": team.get("abbreviation", ""),
                "logo": team_logo(team),
                "record": entry.get("recordSummary", ""),
                "points": entry.get("points", ""),
                "first_place_votes": entry.get("firstPlaceVotes", 0),
            })
        polls.append({
            "name": ranking.get("name", ranking.get("shortName", "")),
            "short_name": ranking.get("shortName", ""),
            "type": ranking.get("type", ""),
            **espn_poll_labels(ranking),
            "teams": teams,
        })
    return polls


def _normalize_news(espn_data):
    """Normalize ESPN news response."""
    articles = []
    for article in espn_data.get("articles", []):
        articles.append({
            "headline": article.get("headline", ""),
            "description": article.get("description", ""),
            "published": article.get("published", ""),
            "type": article.get("type", ""),
            "premium": article.get("premium", False),
            "link": "",
            "images": [img.get("url", "") for img in article.get("images", [])[:1]],
        })
        links = article.get("links", {})
        web = links.get("web", {})
        if web.get("href"):
            articles[-1]["link"] = web["href"]
        elif links.get("api", {}).get("self", {}).get("href"):
            articles[-1]["link"] = links["api"]["self"]["href"]
    return articles


# ============================================================
# Command Functions
# ============================================================


def get_scoreboard(request_data):
    """Get live/recent college football scores."""
    params = request_data.get("params", {})
    date = params.get("date")
    week = params.get("week")
    group = params.get("group")
    limit = params.get("limit")

    espn_params = {}
    if date:
        # Asked for a week too, ESPN sends an empty list, or a whole bowl season for week 1.
        espn_params["dates"] = date.replace("-", "")
    elif week:
        espn_params["week"] = week
    if group:
        espn_params["groups"] = group
    if limit:
        espn_params["limit"] = limit

    data = espn_request(SPORT_PATH, "scoreboard", espn_params or None)
    if data.get("error"):
        return data

    events = [_normalize_event(e) for e in data.get("events", [])]
    week_info = data.get("week", {})

    return {
        "events": events,
        **scoreboard_coverage(data),
        "season": scoreboard_season(data),
        "week": {
            "number": week_info.get("number", ""),
            "text": week_info.get("text", ""),
        },
        **({"day": date} if date else {}),
        "count": len(events),
    }


def get_standings(request_data):
    """Get college football standings by conference."""
    params = request_data.get("params", {})
    season = params.get("season")
    group = params.get("group")

    espn_params = {}
    if season:
        espn_params["season"] = season
    if group:
        espn_params["group"] = group

    data = espn_web_request(SPORT_PATH, "standings", espn_params or None)
    if data.get("error"):
        return data
    data, defaulted_from = default_standings_season(
        data, season, lambda year: espn_web_request(SPORT_PATH, "standings", {**espn_params, "season": year})
    )

    groups = _normalize_standings(data)
    return {
        "groups": groups,
        # The tables' own season (ESPN's envelope reports the *current* one)
        # or the requested one, with its type and status.
        **standings_fields(data, season, defaulted_from),
    }


def get_teams(request_data=None):
    """Get all FBS college football teams."""
    data = espn_request(SPORT_PATH, "teams", {"limit": _TEAMS_LIMIT})
    if data.get("error"):
        return data

    teams = []
    for sport in data.get("sports", []):
        for league in sport.get("leagues", []):
            for team_wrapper in league.get("teams", []):
                teams.append(_normalize_team(team_wrapper))

    return {"teams": teams, "count": len(teams)}


def get_team_roster(request_data):
    """Get roster for a college football team."""
    params = request_data.get("params", {})
    team_id = params.get("team_id")
    if not team_id:
        return {"error": True, "message": "team_id is required"}

    data = espn_request(SPORT_PATH, f"teams/{team_id}/roster")
    if data.get("error"):
        return data

    athletes = _normalize_roster(data)
    team_info = data.get("team", {})

    return {
        "team": {
            "id": str(team_info.get("id", team_id)),
            "name": team_info.get("displayName", ""),
            "abbreviation": team_info.get("abbreviation", ""),
        },
        "athletes": athletes,
        "count": len(athletes),
    }


def _echo_season(requested, data):
    """Report the season the events actually describe.

    ESPN's response envelope carries the current season even when the request
    filtered to an earlier one, so a requested season wins.
    """
    if requested not in (None, ""):
        try:
            return int(requested)
        except (TypeError, ValueError):
            return requested
    return data.get("season", {}).get("year", "")


#: A regular season that ended this many days ago or fewer may still have its bowls and playoff ahead.
_BOWLS_WITHIN_DAYS = 120


def _season_bookends(events, team_id, season, season_type):
    """``schedule_bookends`` of the whole season, from the part of it asked for.

    The regular season alone said that a team had no next game on the day of its bowl, and during the bowls ESPN's
    page without a season type has the bowl only, or nothing. Another part named is taken at its word.
    """
    ends = schedule_bookends(events)
    asked = str(season_type or "").strip().lower()
    last = ends["last_game"]
    if asked not in ("", "regular", "2") or (last and ends["next_game"]):
        return ends
    if last and time.time() - epoch_seconds(last["start_time"]) > _BOWLS_WITHIN_DAYS * 86400:
        return ends  # A past season.
    if not last and (asked or any(event["season_type"] == "regular" for event in events)):
        return ends  # The season has not started.
    whole = normalize_team_schedule(
        espn_team_schedule(SPORT_PATH, team_id, season, "all"), team_id, SPORT_PATH, _normalize_event
    )
    if whole.get("error"):
        return {
            **schedule_bookends([]),
            "warnings": [
                f"The rest of the season could not be read, so the last and next game are not known: {whole.get('message')}"
            ],
        }
    return schedule_bookends(whole["events"])


def get_team_schedule(request_data):
    """Get schedule for a specific college football team."""
    params = request_data.get("params", {})
    team_id = params.get("team_id")
    season = params.get("season")
    if not team_id:
        return {"error": True, "message": "team_id is required"}
    team_id, unknown = espn_team_id(SPORT_PATH, team_id)
    if unknown:
        return unknown

    data = espn_team_schedule(SPORT_PATH, team_id, season, params.get("season_type"))
    data = normalize_team_schedule(data, team_id, SPORT_PATH, _normalize_event)
    if data.get("error"):
        return data
    events = data["events"]

    team_info = data.get("team", {})
    return {
        "team": {
            "id": str(team_info.get("id", team_id)),
            "name": team_info.get("displayName", ""),
            "abbreviation": team_info.get("abbreviation", ""),
        },
        "events": events,
        **_season_bookends(events, team_id, season, params.get("season_type")),
        # Prefer the requested season: ESPN's envelope reports the *current*
        # season regardless of the season filter applied to the events.
        "season": _echo_season(season, data),
        "count": len(events),
    }


def get_game_summary(request_data):
    """Get detailed game summary with box score."""
    params = request_data.get("params", {})
    event_id = params.get("event_id")
    if not event_id:
        return {"error": True, "message": "event_id is required"}

    data = espn_summary(SPORT_PATH, event_id)
    if not data:
        return {"error": True, "message": f"No summary data found for event {event_id}"}

    return _normalize_game_summary(data)


def get_rankings(request_data):
    """Get college football rankings (AP Top 25, Coaches Poll, CFP)."""
    params = request_data.get("params", {})
    season = params.get("season")
    week = params.get("week")

    espn_params = {}
    if season:
        espn_params["seasons"] = season
    if week:
        espn_params["weeks"] = week

    if season and week:
        # The site API answers a week with the current season's poll.
        data = espn_week_rankings(SPORT_PATH, season, week)
    else:
        data = espn_request(SPORT_PATH, "rankings", espn_params or None)
    if data.get("error"):
        return data

    polls = _normalize_rankings(data)
    return {
        "polls": polls,
        # Prefer the requested season: ESPN's envelope reports the *current*
        # season regardless of the season filter applied to the events.
        # Without a season/week ESPN reports them only as latestSeason/latestWeek.
        "season": _echo_season(season, data) or (data.get("latestSeason") or {}).get("year", ""),
        # The week of the polls returned, not the current season's latest week.
        **espn_rankings_week(data),
    }


def get_news(request_data):
    """Get college football news articles, optionally restricted to one team."""
    team_id = request_data.get("params", {}).get("team_id")
    return espn_news(SPORT_PATH, 23, team_id, _normalize_news)


#: ``season_type`` of get_schedule -> ESPN's postseason "week": every bowl, or the playoff alone.
_POSTSEASON_WEEKS = {"postseason": 1, "playoff": 999}


def get_schedule(request_data):
    """Get college football schedule."""
    params = request_data.get("params", {})
    season = params.get("season")
    week = params.get("week")
    group = params.get("group")
    season_type = params.get("season_type")
    if season_type and season_type not in _POSTSEASON_WEEKS:
        return {
            "error": True,
            "message": (
                f"season_type {season_type!r} is not known: use 'postseason' (every bowl and playoff game) "
                "or 'playoff' (College Football Playoff games only), or pass a week for the regular season."
            ),
        }
    if season and not week and not season_type:
        # ESPN truncates a whole season to its first 300 games, and a larger
        # limit makes it fall back to 25.
        return {
            "error": True,
            "message": (
                "get_schedule cannot return a whole college football season: pass a week with the season, "
                "or use get_team_schedule for a team's full season."
            ),
        }

    espn_params = {}
    if season:
        espn_params["dates"] = str(season)
    if season_type:
        espn_params["seasontype"] = 3
        week = _POSTSEASON_WEEKS[season_type]
    if week:
        espn_params["week"] = week
    if group:
        espn_params["groups"] = group

    data = espn_request(SPORT_PATH, "scoreboard", espn_params or None)
    if data.get("error"):
        return data

    events = [_normalize_event(e) for e in data.get("events", [])]
    week_info = data.get("week", {})
    if not events and week and not season_type and not group:
        return {
            "error": True,
            "message": (
                f"No college football games are listed for week {week}. Weeks are regular-season weeks: read the "
                "bowls with season_type='postseason' and the College Football Playoff with season_type='playoff'."
            ),
        }

    return {
        "events": events,
        "season": scoreboard_season(data),
        "week": {
            "number": week_info.get("number", ""),
            "text": week_info.get("text", ""),
        },
        "count": len(events),
    }


# ============================================================
# Play-by-Play
# ============================================================


def _normalize_drives(summary_data):
    """Normalize college football drive-by-play data from ESPN summary, the drive in progress included."""
    return normalize_football_drives(summary_data)


def get_play_by_play(request_data):
    """Get drive-by-drive play-by-play data for a college football game."""
    params = request_data.get("params", {})
    event_id = params.get("event_id")
    if not event_id:
        return {"error": True, "message": "event_id is required"}

    data = espn_summary(SPORT_PATH, event_id)
    if not data:
        return {"error": True, "message": f"No data found for event {event_id}"}

    return _normalize_drives(data)


# ============================================================
# Win Probability
# ============================================================


def _normalize_win_probability(summary_data):
    """Normalize win probability timeline from ESPN summary."""
    wp_raw = summary_data.get("winprobability", [])
    if not wp_raw:
        return {"error": True, "message": "No win probability data available for this game"}

    timeline = []
    for entry in wp_raw:
        timeline.append({
            "play_id": str(entry.get("playId", "")),
            "home_win_pct": round(entry.get("homeWinPercentage", 0) * 100, 1),
            "tie_pct": round(entry.get("tiePercentage", 0) * 100, 1),
        })

    return {"timeline": timeline, "count": len(timeline)}


def get_win_probability(request_data):
    """Get win probability timeline for a college football game."""
    params = request_data.get("params", {})
    event_id = params.get("event_id")
    if not event_id:
        return {"error": True, "message": "event_id is required"}

    data = espn_summary(SPORT_PATH, event_id)
    if not data:
        return {"error": True, "message": f"No data found for event {event_id}"}

    return _normalize_win_probability(data)


# ============================================================
# Injuries, Futures, Stats
# ============================================================


def get_injuries(request_data=None):
    """Get current college football injury report."""
    data = espn_request(SPORT_PATH, "injuries")
    if data.get("error"):
        return data
    return normalize_injuries(data)


def get_futures(request_data=None):
    """Get college football futures odds (e.g. national championship, Heisman)."""
    params = (request_data or {}).get("params", {})
    limit = params.get("limit", 10)
    requested_season = params.get("season_year")
    season_year = requested_season or _current_year()
    data, season_year, season_note = fetch_season(
        lambda yr: espn_core_request(SPORT_PATH, f"seasons/{yr}/futures"),
        season_year,
        requested_season is not None,
    )
    if data.get("error"):
        return data
    result = normalize_futures(data, limit=limit)
    if season_note:
        result["warnings"] = [season_note]
    result["season_year"] = season_year
    return result


def get_team_stats(request_data):
    """Get college football team season statistics."""
    params = request_data.get("params", {})
    team_id = params.get("team_id")
    if not team_id:
        return {"error": True, "message": "team_id is required"}
    team_id, unknown = espn_team_id(SPORT_PATH, team_id)
    if unknown:
        return unknown
    requested_season = params.get("season_year")
    season_year = requested_season or _current_year()
    season_type = params.get("season_type", 2)
    data, season_year, season_note = fetch_season(
        lambda yr: espn_core_request(
            SPORT_PATH,
            f"seasons/{yr}/types/{season_type}/teams/{team_id}/statistics",
        ),
        season_year,
        requested_season is not None,
    )
    if data.get("error"):
        return data
    result = normalize_team_stats(data, SPORT_PATH)
    if season_note:
        result["warnings"] = [season_note]
    result["team_id"] = str(team_id)
    result["season_year"] = season_year
    result["season_type"] = season_type
    return name_subject(result, "team", SPORT_PATH, team_id)


def get_player_stats(request_data):
    """Get college football player season statistics."""
    params = request_data.get("params", {})
    player_id = params.get("player_id")
    if not player_id:
        return {"error": True, "message": "player_id is required"}
    requested_season = params.get("season_year")
    season_year = requested_season or _current_year()
    season_type = params.get("season_type", 2)
    data, season_year, season_note = fetch_season(
        lambda yr: espn_core_request(
            SPORT_PATH,
            f"seasons/{yr}/types/{season_type}/athletes/{player_id}/statistics",
        ),
        season_year,
        requested_season is not None,
    )
    if data.get("error"):
        return data
    result = normalize_core_stats(data)
    if season_note:
        result["warnings"] = [season_note]
    result["player_id"] = str(player_id)
    result["season_year"] = season_year
    result["season_type"] = season_type
    return name_subject(result, "player", SPORT_PATH, player_id)


def get_player_game_log(request_data):
    """Get a college football player's game-by-game log for one season."""
    return espn_player_game_log(SPORT_PATH, request_data.get("params", {}))


# ============================================================
# Season leaders (ESPN statistics API, by division)
# ============================================================

# ESPN's core-API leaders mix FCS players into college football leaders and
# ignore a division filter; the statistics API behind ESPN's stat pages takes
# one (group 80 = FBS, 81 = FCS).
_LEADER_GROUPS = {"fbs": 80, "fcs": 81}
_LEADER_CATEGORIES = {
    "passing": ("offense:passing", "passingYards"),
    "rushing": ("offense:rushing", "rushingYards"),
    "receiving": ("offense:receiving", "receivingYards"),
}
# Sortable stats per category, as the statistics API names them. An unknown
# sort is answered with HTTP 400, so it is refused here instead.
_LEADER_STATS = {
    "passing": ("completions", "passingAttempts", "completionPct", "passingYards", "yardsPerPassAttempt",
                "passingYardsPerGame", "longPassing", "passingTouchdowns", "interceptions", "sacks",
                "sackYardsLost", "QBR", "QBRating", "adjQBR"),
    "rushing": ("rushingAttempts", "rushingYards", "yardsPerRushAttempt", "longRushing", "rushingBigPlays",
                "rushingTouchdowns", "rushingYardsPerGame", "rushingFumbles", "rushingFumblesLost", "rushingFirstDowns"),
    "receiving": ("receptions", "receivingTargets", "receivingYards", "yardsPerReception", "receivingTouchdowns",
                  "longReception", "receivingBigPlays", "receivingYardsPerGame", "receivingFumbles",
                  "receivingFumblesLost", "receivingYardsAfterCatch", "receivingFirstDowns"),
}
_LEADERS_URL = "https://site.web.api.espn.com/apis/common/v3/sports/football/college-football/statistics/byathlete"


def get_leaders(request_data):
    """Season player leaders for one stat category, by division."""
    params = request_data.get("params", {})
    category = str(params.get("category") or "rushing").strip().lower()
    if category not in _LEADER_CATEGORIES:
        return {"error": True, "message": f"Invalid category {params.get('category')!r}. Valid values: {', '.join(_LEADER_CATEGORIES)}"}
    division = str(params.get("division") or "fbs").strip().lower()
    if division not in _LEADER_GROUPS:
        return {"error": True, "message": f"Invalid division {params.get('division')!r}. Valid values: fbs, fcs"}
    espn_category, default_stat = _LEADER_CATEGORIES[category]
    stat = str(params.get("sort") or default_stat).strip()
    if stat not in _LEADER_STATS[category]:
        return {"error": True, "message": f"Invalid sort {stat!r} for {category}. Valid values: {', '.join(_LEADER_STATS[category])}"}
    try:
        season = int(params.get("season") or _current_year())
        limit = int(params.get("limit") or 25)
    except (TypeError, ValueError):
        return {"error": True, "message": "season and limit must be whole numbers"}
    if not 1 <= limit <= 100:
        return {"error": True, "message": "limit must be between 1 and 100"}
    season_type = 3 if str(params.get("season_type") or "regular").strip().lower() in ("postseason", "3") else 2

    query = {
        "region": "us", "lang": "en", "contentorigin": "espn", "isqualified": "true",
        "page": 1, "limit": limit, "group": _LEADER_GROUPS[division], "season": season,
        "seasontype": season_type, "category": espn_category, "sort": f"{category}.{stat}:desc",
    }
    url = f"{_LEADERS_URL}?{urllib.parse.urlencode(query)}"
    data = _cache_get(f"cfb_leaders:{url}")
    if data is None:
        raw, err = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter)
        if err:
            return err
        try:
            data = json.loads(raw.decode())
        except (json.JSONDecodeError, ValueError):
            return {"error": True, "message": "ESPN statistics API returned invalid JSON"}
        _cache_set(f"cfb_leaders:{url}", data, ttl=900)

    names = next((c.get("names") or [] for c in data.get("categories", []) if c.get("name") == category), [])
    if stat not in names:
        return {"error": True, "message": f"Category {category!r} has no stat {stat!r}. Stats: {', '.join(names)}"}
    leaders = []
    for entry in data.get("athletes") or []:
        athlete = entry.get("athlete") or {}
        values = next((c.get("values") or [] for c in entry.get("categories", []) if c.get("name") == category), [])
        stats = dict(zip(names, values))
        leaders.append({
            "rank": len(leaders) + 1,
            "player_id": str(athlete.get("id", "")),
            "player": athlete.get("displayName", ""),
            "team": athlete.get("teamShortName") or athlete.get("teamName", ""),
            "position": (athlete.get("position") or {}).get("abbreviation", ""),
            "value": stats.get(stat),
            "stats": stats,
        })
    return {
        "season": season,
        "season_type": "postseason" if season_type == 3 else "regular",
        "division": division,
        "category": category,
        "stat": stat,
        "leaders": leaders,
        "count": len(leaders),
    }
