"""WNBA data connector — ESPN public API.

Provides scores, standings, rosters, schedules, game summaries,
statistical leaders, and news for the WNBA.
"""

import json
import logging

from sports_skills._espn_base import (
    _USER_AGENT,
    ESPN_STATUS_MAP,
    _cache_get,
    _cache_set,
    _current_year,
    _http_fetch,
    _resolve_leaders,
    best_of_day,
    broadcast_names,
    competitor_record,
    default_standings_season,
    epoch_seconds,
    espn_core_request,
    espn_news,
    espn_player_game_log,
    espn_request,
    espn_summary,
    espn_team_id,
    espn_team_schedule,
    espn_web_request,
    event_season_type,
    fetch_season,
    game_name,
    leaders_limit,
    name_subject,
    normalize_boxscore,
    normalize_core_stats,
    normalize_futures,
    normalize_injuries,
    normalize_odds,
    normalize_score,
    normalize_scoring_plays,
    normalize_summary_odds,
    normalize_team_schedule,
    normalize_team_stats,
    normalize_transactions,
    past_season_note,
    player_tops,
    playoff_race,
    scoreboard_coverage,
    season_bookends,
    season_leaders,
    standings_fields,
    team_logo,
    within_schedule_time,
)

logger = logging.getLogger("sports_skills.wnba")

SPORT_PATH = "basketball/wnba"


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
        competitors.append({
            "team": {
                "id": str(team.get("id", "")),
                "name": team.get("displayName", ""),
                "abbreviation": team.get("abbreviation", ""),
                "logo": team_logo(team),
            },
            "home_away": c.get("homeAway", ""),
            "score": normalize_score(c["score"]) if c.get("score") is not None else None,  # none sent is not 0
            "period_scores": [int(p.get("value", 0)) for p in linescores],
            "record": competitor_record(c),
            "winner": c.get("winner", False),
        })

    odds = normalize_odds(comp.get("odds", []))

    broadcasts = broadcast_names(comp)

    return {
        "id": str(espn_event.get("id", "")),
        "name": game_name(espn_event, comp),
        "short_name": espn_event.get("shortName", ""),
        "status": ESPN_STATUS_MAP.get(status_type, status_type),
        "status_detail": status_detail,
        "start_time": comp.get("date", espn_event.get("date", "")),
        "start_ts": epoch_seconds(comp.get("date", espn_event.get("date", ""))),
        "season_type": event_season_type(espn_event),
        "venue": {
            "name": comp.get("venue", {}).get("fullName", ""),
            "city": comp.get("venue", {}).get("address", {}).get("city", ""),
            "state": comp.get("venue", {}).get("address", {}).get("state", ""),
        },
        "competitors": competitors,
        "neutral_site": comp.get("neutralSite") is True,
        "odds": odds,
        "broadcasts": broadcasts,
    }


def _normalize_standings_entries(standings_data):
    """Parse entries from an ESPN standings block."""
    entries = []
    for entry in standings_data.get("entries", []):
        team = entry.get("team", {})
        stats = {s["name"]: s.get("displayValue", s.get("value", ""))
                 for s in entry.get("stats", [])}
        entries.append({
            "team": {
                "id": str(team.get("id", "")),
                "name": team.get("displayName", ""),
                "abbreviation": team.get("abbreviation", ""),
                "logo": team.get("logos", [{}])[0].get("href", "") if team.get("logos") else "",
            },
            "wins": stats.get("wins", "0"),
            "losses": stats.get("losses", "0"),
            "win_pct": stats.get("winPercent", stats.get("winPct", "0")),
            "games_back": stats.get("gamesBehind", stats.get("GB", "")),
            "streak": stats.get("streak", ""),
            "home_record": stats.get("Home", stats.get("homeRecord", "")),
            "away_record": stats.get("Road", stats.get("awayRecord", "")),
            "conference_record": stats.get("vsConf", stats.get("conferenceRecord", stats.get("vs. Conf.", ""))),
            "division_record": stats.get("vsDiv", stats.get("divisionRecord", "")),
            "last_ten": stats.get("L10", stats.get("last10Record", stats.get("Last Ten Games", ""))),
            "points_per_game": stats.get("avgPointsFor", stats.get("pointsFor", "")),
            "opp_points_per_game": stats.get("avgPointsAgainst", stats.get("pointsAgainst", "")),
            "diff": stats.get("differential", stats.get("diff", "")),
            "playoff_seed": stats.get("playoffSeed", ""),
            "clinch": stats.get("clincher", ""),
        })
    return entries


def _normalize_standings(espn_data):
    """Normalize ESPN standings with conference/division groups.

    Handles two ESPN structures:
    - Conference -> Divisions -> Entries
    - Conference -> Direct Entries (WNBA default)
    """
    groups = []
    for child in espn_data.get("children", []):
        conference_name = child.get("name", child.get("abbreviation", ""))

        # Check for division sub-groups first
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
        # Fall back to direct standings on the conference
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
    """Normalize ESPN roster response.

    WNBA rosters are flat lists of athletes (not grouped by position like NFL).
    """
    athletes = []
    raw_athletes = espn_data.get("athletes", [])

    for athlete in raw_athletes:
        # WNBA returns flat athlete objects; NFL uses {position, items} groups
        if "items" in athlete:
            for item in athlete.get("items", []):
                athletes.append(_parse_athlete(item, athlete.get("position", "")))
        else:
            athletes.append(_parse_athlete(athlete))

    return athletes


def _parse_athlete(athlete, default_position=""):
    """Parse a single athlete record."""
    position = athlete.get("position", {})
    if isinstance(position, dict):
        pos = position.get("abbreviation", default_position)
    else:
        pos = str(position) or default_position
    return {
        "id": str(athlete.get("id", "")),
        "name": athlete.get("displayName", athlete.get("fullName", "")),
        "jersey": athlete.get("jersey", ""),
        "position": pos,
        "age": athlete.get("age", ""),
        "height": athlete.get("displayHeight", ""),
        "weight": athlete.get("displayWeight", ""),
        "experience": athlete.get("experience", {}).get("years", ""),
        "college": athlete.get("college", {}).get("name", "") if isinstance(athlete.get("college"), dict) else athlete.get("college", ""),
        "status": athlete.get("status", {}).get("type", ""),
    }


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
        **({"neutral_site": True} if comp.get("neutralSite") is True else {}),
    }

    competitors = []
    for c in comp.get("competitors", []):
        team = c.get("team", [{}])
        if isinstance(team, list):
            team = team[0] if team else {}
        competitors.append({
            "team": {
                "id": str(team.get("id", "")),
                "name": team.get("displayName", team.get("location", "")),
                "abbreviation": team.get("abbreviation", ""),
                "logo": team_logo(team),
            },
            "home_away": c.get("homeAway", ""),
            "score": c.get("score", "0"),
            "winner": c.get("winner", False),
            "record": competitor_record(c),
            "linescores": [ls.get("displayValue", "0") for ls in c.get("linescores", [])],
        })

    # Box score — player tables live under boxscore["players"], not ["teams"].
    box_teams = normalize_boxscore(summary_data.get("boxscore", {}))

    # Scoring plays — derived from plays[] when ESPN omits top-level scoringPlays
    # (it does for WNBA); the helper backfills team identity from competitors.
    scoring_plays = normalize_scoring_plays(summary_data, competitors)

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
        **player_tops("basketball", box_teams, live=comp.get("status", {}).get("type", {}).get("completed") is False),
        "boxscore": box_teams,
        "scoring_plays": scoring_plays,
        "leaders": leaders,
        "odds": normalize_summary_odds(summary_data),
    }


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


@within_schedule_time
def get_scoreboard(request_data):
    """Get live/recent WNBA scores."""
    params = request_data.get("params", {})
    date = params.get("date")

    espn_params = {}
    if date:
        espn_params["dates"] = date.replace("-", "")

    data = espn_request(SPORT_PATH, "scoreboard", espn_params or None)
    if data.get("error"):
        return data

    events = [_normalize_event(e) for e in data.get("events", [])]
    day_info = data.get("day", {})

    return {
        **best_of_day(data),
        "events": events,
        **scoreboard_coverage(data),
        "day": day_info.get("date", "") or (date or ""),
        "count": len(events),
    }


def get_standings(request_data):
    """Get WNBA standings by conference."""
    params = request_data.get("params", {})
    season = params.get("season")

    espn_params = {}
    if season:
        espn_params["season"] = season

    data = espn_web_request(SPORT_PATH, "standings", espn_params or None)
    if data.get("error"):
        return data
    data, defaulted_from = default_standings_season(
        data, season, lambda year: espn_web_request(SPORT_PATH, "standings", {**espn_params, "season": year})
    )

    groups = _normalize_standings(data)
    return {
        **playoff_race(data),
        "groups": groups,
        # The tables' own season (ESPN's envelope reports the *current* one)
        # or the requested one, with its type and status.
        **standings_fields(data, season, defaulted_from),
    }


def get_teams(request_data=None):
    """Get all WNBA teams."""
    data = espn_request(SPORT_PATH, "teams")
    if data.get("error"):
        return data

    teams = []
    for sport in data.get("sports", []):
        for league in sport.get("leagues", []):
            for team_wrapper in league.get("teams", []):
                teams.append(_normalize_team(team_wrapper))

    return {"teams": teams, "count": len(teams)}


def get_team_roster(request_data):
    """Get roster for a WNBA team."""
    params = request_data.get("params", {})
    team_id = params.get("team_id")
    if not team_id:
        return {"error": True, "message": "team_id is required"}
    team_id, unknown = espn_team_id(SPORT_PATH, team_id)
    if unknown:
        return unknown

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
    return (data.get("requestedSeason") or data.get("season", {})).get("year", "")


@within_schedule_time
def get_team_schedule(request_data):
    """Get schedule for a specific WNBA team."""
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
        **season_bookends(SPORT_PATH, _normalize_event, events, team_id, season, params.get("season_type")),
        # Prefer the requested season: ESPN's envelope reports the *current*
        # season regardless of the season filter applied to the events.
        "season": _echo_season(season, data),
        **past_season_note(season, SPORT_PATH, data),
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


def _wnba_current_season():
    """Detect the most recent completed WNBA season year."""
    import datetime
    # WNBA season runs May-October. In offseason, use previous year.
    now = datetime.datetime.utcnow()
    return now.year if now.month >= 5 else now.year - 1


def get_leaders(request_data):
    """Get WNBA statistical leaders via ESPN core API."""
    params = request_data.get("params", {})
    season = params.get("season")
    limit, limit_error = leaders_limit(params)
    if limit_error:
        return limit_error

    # The generic /leaders endpoint returns 404 in offseason.
    # Always use season-scoped URL with regular season type (2).
    resolved = season or _wnba_current_season()
    url = f"https://sports.core.api.espn.com/v2/sports/basketball/leagues/wnba/seasons/{resolved}/types/2/leaders"

    cache_key = f"wnba_leaders:{season or 'current'}:{limit}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(url, headers=headers)
    if err:
        return err
    try:
        data = json.loads(raw.decode())
    except (json.JSONDecodeError, ValueError):
        return {"error": True, "message": "ESPN core API returned invalid JSON"}

    result = {
        "categories": [
            # ESPN's bare "Points" is the season's sum; the scoring leader is by points per game.
            {**category, "name": "Total Points"} if category["name"] == "Points" else category
            for category in _resolve_leaders(data.get("categories", []), limit)
        ],
        "season": data.get("season", {}).get("year", season or ""),
    }
    _cache_set(cache_key, result, ttl=300)
    return result


def get_news(request_data):
    """Get WNBA news articles, optionally restricted to one team."""
    params = request_data.get("params", {})
    return espn_news(SPORT_PATH, 59, params.get("team_id"), _normalize_news, params.get("limit"))


@within_schedule_time
def get_schedule(request_data):
    """Get WNBA schedule for a date."""
    params = request_data.get("params", {})
    date = params.get("date")
    season = params.get("season")

    espn_params = {}
    if date:
        espn_params["dates"] = date.replace("-", "")
    if season:
        espn_params["dates"] = str(season)
        # ESPN returns 100 events unless asked for more; a season is ~375.
        espn_params["limit"] = 1000

    data = espn_request(SPORT_PATH, "scoreboard", espn_params or None)
    if data.get("error"):
        return data

    events = [_normalize_event(e) for e in data.get("events", [])]
    day_info = data.get("day", {})

    return {
        "events": events,
        "day": day_info.get("date", "") or (date or ""),
        "count": len(events),
    }


# ============================================================
# Play-by-Play & Win Probability
# ============================================================


def _normalize_plays(summary_data):
    """Normalize play-by-play data from ESPN summary."""
    plays_raw = summary_data.get("plays", [])
    if not plays_raw:
        return {"error": True, "message": "No play-by-play data available"}

    plays = []
    for p in plays_raw:
        play_type = p.get("type", {})
        team = p.get("team", {})
        play = {
            "id": str(p.get("id", "")),
            "text": p.get("text", ""),
            "type": play_type.get("text", ""),
            "period": p.get("period", {}).get("number", ""),
            "clock": p.get("clock", {}).get("displayValue", ""),
            "home_score": p.get("homeScore", ""),
            "away_score": p.get("awayScore", ""),
            "scoring_play": p.get("scoringPlay", False),
            "score_value": p.get("scoreValue", 0),
            "team_id": str(team.get("id", "")) if team else "",
            "shooting_play": p.get("shootingPlay", False),
        }
        coord = p.get("coordinate", {})
        # Non-shot plays carry ESPN's placeholder (-214748340, -214748365), not a spot.
        if coord and coord.get("x") is not None and abs(coord["x"]) < 1e6 and abs(coord.get("y") or 0) < 1e6:
            play["coordinate"] = {"x": coord.get("x"), "y": coord.get("y")}
        plays.append(play)

    return {"plays": plays, "count": len(plays)}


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


def get_play_by_play(request_data):
    """Get full play-by-play log for a WNBA game."""
    params = request_data.get("params", {})
    event_id = params.get("event_id")
    if not event_id:
        return {"error": True, "message": "event_id is required"}

    data = espn_summary(SPORT_PATH, event_id)
    if not data:
        return {"error": True, "message": f"No data found for event {event_id}"}

    return _normalize_plays(data)


def get_win_probability(request_data):
    """Get win probability timeline for a WNBA game."""
    params = request_data.get("params", {})
    event_id = params.get("event_id")
    if not event_id:
        return {"error": True, "message": "event_id is required"}

    data = espn_summary(SPORT_PATH, event_id)
    if not data:
        return {"error": True, "message": f"No data found for event {event_id}"}

    return _normalize_win_probability(data)


# ============================================================
# Injuries, Transactions, Futures, Stats
# ============================================================


def get_injuries(request_data=None):
    """Get current WNBA injury report."""
    data = espn_request(SPORT_PATH, "injuries")
    if data.get("error"):
        return data
    return normalize_injuries(data)


def get_transactions(request_data=None):
    """Get recent WNBA transactions."""
    params = (request_data or {}).get("params", {})
    limit = params.get("limit", 50)
    data = espn_request(SPORT_PATH, "transactions", {"limit": limit})
    if data.get("error"):
        return data
    return normalize_transactions(data)


def get_futures(request_data=None):
    """Get WNBA futures odds (e.g. championship winner, MVP)."""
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
    """Get WNBA team season statistics."""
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
    leaders = season_leaders(SPORT_PATH, team_id, season_year, season_type)
    if leaders:
        result = {"season_leaders": leaders, **result}
    if season_note:
        result["warnings"] = [season_note]
    result["team_id"] = str(team_id)
    result["season_year"] = season_year
    result["season_type"] = season_type
    return name_subject(result, "team", SPORT_PATH, team_id)


def get_player_stats(request_data):
    """Get WNBA player season statistics."""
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
    """Get a WNBA player's game-by-game log for one season."""
    return espn_player_game_log(SPORT_PATH, request_data.get("params", {}))
