"""NBA data connector — ESPN public API.

Provides scores, standings, rosters, schedules, game summaries,
statistical leaders, and news for the NBA.
"""

import datetime
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from zoneinfo import ZoneInfo

from sports_skills._espn_base import (
    _USER_AGENT,
    ESPN_STATUS_MAP,
    _cache_get,
    _cache_set,
    _end_year_season,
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
    espn_with_deadline,
    event_season_type,
    fetch_season,
    fill_team_divisions,
    game_name,
    latest_completed_games,
    leaders_limit,
    name_subject,
    normalize_boxscore,
    normalize_core_stats,
    normalize_depth_chart,
    normalize_futures,
    normalize_injuries,
    normalize_odds,
    normalize_score,
    normalize_scoring_plays,
    normalize_summary_odds,
    normalize_team_schedule,
    normalize_team_stats,
    normalize_transactions,
    other_team_games,
    past_season_note,
    player_tops,
    playoff_race,
    scoreboard_coverage,
    season_bookends,
    season_span,
    standings_fields,
    team_logo,
    verify_final_summary,
    within_schedule_time,
)
from sports_skills.nba import _cdn as nba_cdn
from sports_skills.nba._injury_report import official_injury_report

logger = logging.getLogger("sports_skills.nba")

SPORT_PATH = "basketball/nba"
# NBA schedules are dated on US Eastern time: a 7:30 PM ET tip-off on Nov 2 is
# 00:30Z on Nov 3, so a UTC start time alone puts the game on the wrong day.
LEAGUE_TZ = ZoneInfo("America/New_York")


def _find_live_cdn_game(event_id):
    """Return game_id if *event_id* matches a live game on today's CDN scoreboard."""
    try:
        sb = nba_cdn.get_live_scoreboard()
        if not sb or sb.get("error"):
            return None
        for g in sb.get("games", []):
            if g.get("id") == event_id and g.get("status") == "live":
                return g["id"]
    except Exception:
        pass
    return None


# ============================================================
# ESPN Response Normalizers
# ============================================================


def _league_date(iso):
    """The league's (US Eastern) calendar date of an ISO start time, or "" when unparseable."""
    ts = epoch_seconds(iso)
    if ts is None:
        return ""
    return datetime.datetime.fromtimestamp(ts, LEAGUE_TZ).date().isoformat()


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
        competitors.append(
            {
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
            }
        )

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
        "game_date": _league_date(comp.get("date", espn_event.get("date", ""))),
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


def _neutral_record(stats):
    """Record at neutral sites: overall minus home minus road.

    ESPN's Home and Road records leave out neutral-site games (NBA Cup knockout
    games in Las Vegas, international games), so they can sum to fewer games
    than the overall record. ``""`` when a record is missing or unparseable.
    """

    def parse(record):
        try:
            wins, losses = str(record).split("-")
            return int(wins), int(losses)
        except ValueError:
            return None

    overall = parse(stats.get("overall", ""))
    home = parse(stats.get("Home", stats.get("homeRecord", "")))
    road = parse(stats.get("Road", stats.get("awayRecord", "")))
    if not (overall and home and road):
        return ""
    wins, losses = overall[0] - home[0] - road[0], overall[1] - home[1] - road[1]
    return f"{wins}-{losses}" if wins >= 0 and losses >= 0 else ""


def _normalize_standings_entries(standings_data):
    """Parse entries from an ESPN standings block."""
    entries = []
    for entry in standings_data.get("entries", []):
        team = entry.get("team", {})
        stats = {s["name"]: s.get("displayValue", s.get("value", "")) for s in entry.get("stats", [])}
        entries.append(
            {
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
                "neutral_record": _neutral_record(stats),
                "conference_record": stats.get("vsConf", stats.get("conferenceRecord", stats.get("vs. Conf.", ""))),
                "division_record": stats.get("vsDiv", stats.get("divisionRecord", stats.get("vs. Div.", ""))),
                "last_ten": stats.get("L10", stats.get("last10Record", stats.get("Last Ten Games", ""))),
                "points_per_game": stats.get("avgPointsFor", stats.get("pointsFor", "")),
                "opp_points_per_game": stats.get("avgPointsAgainst", stats.get("pointsAgainst", "")),
                "diff": stats.get("differential", stats.get("diff", "")),
                "playoff_seed": stats.get("playoffSeed", ""),
                "clinch": stats.get("clincher", ""),
            }
        )
    return entries


def _normalize_standings(espn_data):
    """Normalize ESPN standings with conference/division groups.

    Handles two ESPN structures:
    - Conference -> Divisions -> Entries
    - Conference -> Direct Entries (NBA default)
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
                    groups.append(
                        {
                            "conference": conference_name,
                            "division": division_name,
                            "entries": entries,
                        }
                    )
        # Fall back to direct standings on the conference
        elif child.get("standings"):
            entries = _normalize_standings_entries(child["standings"])
            if entries:
                groups.append(
                    {
                        "conference": conference_name,
                        "division": "",
                        "entries": entries,
                    }
                )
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

    NBA/WNBA rosters are flat lists of athletes (not grouped by position like NFL).
    """
    athletes = []
    raw_athletes = espn_data.get("athletes", [])

    for athlete in raw_athletes:
        # NBA returns flat athlete objects; NFL uses {position, items} groups
        if "items" in athlete:
            # Grouped format (NFL-style) — shouldn't happen for basketball
            for item in athlete.get("items", []):
                athletes.append(_parse_athlete(item, athlete.get("position", "")))
        else:
            # Flat format (NBA/WNBA)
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
        "college": athlete.get("college", {}).get("name", "")
        if isinstance(athlete.get("college"), dict)
        else athlete.get("college", ""),
        "status": athlete.get("status", {}).get("type", ""),
    }


def _normalize_game_summary(summary_data):
    """Normalize ESPN game summary with box score and scoring plays."""
    if not summary_data:
        return {"error": True, "message": "No summary data available"}

    header = summary_data.get("header", {})
    competitions = header.get("competitions", [{}])
    comp = competitions[0] if competitions else {}

    # Basic game info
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

    # Competitors from header
    competitors = []
    for c in comp.get("competitors", []):
        team = c.get("team", [{}])
        if isinstance(team, list):
            team = team[0] if team else {}
        competitors.append(
            {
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
            }
        )

    # Box score — player tables live under boxscore["players"], not ["teams"].
    box_teams = normalize_boxscore(summary_data.get("boxscore", {}))

    # Scoring plays — derived from plays[] when ESPN omits top-level scoringPlays
    # (it does for NBA); the helper backfills team identity from competitors.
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
            categories.append(
                {
                    "category": cat.get("displayName", cat.get("name", "")),
                    "leader": {
                        "name": athlete.get("displayName", ""),
                        "position": athlete.get("position", {}).get("abbreviation", ""),
                        "value": top_leader.get("displayValue", ""),
                    },
                }
            )
        leaders.append(
            {
                "team": {
                    "id": str(team.get("id", "")),
                    "name": team.get("displayName", ""),
                },
                "categories": categories,
            }
        )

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
        articles.append(
            {
                "headline": article.get("headline", ""),
                "description": article.get("description", ""),
                "published": article.get("published", ""),
                "type": article.get("type", ""),
                "premium": article.get("premium", False),
                "link": "",
                "images": [img.get("url", "") for img in article.get("images", [])[:1]],
            }
        )
        # Extract link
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
    """Get live/recent NBA scores."""
    params = request_data.get("params", {})
    date = params.get("date")

    # For today's games, prefer CDN (faster refresh for live data).
    if not date:
        try:
            cdn = nba_cdn.get_live_scoreboard()
            if cdn and not cdn.get("error") and cdn.get("games"):
                return cdn
        except Exception:
            pass

    # ESPN fallback (or explicit date query).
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
        # ESPN leaves "day" empty for an explicit date; the slate is that date.
        "day": day_info.get("date", "") or (date or ""),
        "count": len(events),
    }


def get_standings(request_data):
    """Get NBA standings by conference."""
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
    if defaulted_from:
        espn_params["season"] = defaulted_from - 1

    groups = _normalize_standings(data)
    # The conference tables above leave "division" empty; a level=3 request
    # names each team's division. Groups and their order are unchanged.
    division_data = espn_web_request(
        SPORT_PATH, "standings", {**espn_params, "level": 3}, timeout=10, max_retries=0
    )
    fill_team_divisions(groups, division_data)
    return {
        **playoff_race(data),
        "groups": groups,
        # The tables' own season (ESPN's envelope reports the *current* one)
        # or the requested one, with its type and status.
        **standings_fields(data, season, defaulted_from),
    }


def get_teams(request_data=None):
    """Get all NBA teams."""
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
    """Get roster for an NBA team."""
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
    return (data.get("requestedSeason") or data.get("season", {})).get("year", "")


@within_schedule_time
def get_team_schedule(request_data):
    """Get schedule for a specific NBA team."""
    params = request_data.get("params", {})
    team_id = params.get("team_id")
    season = params.get("season")
    if not team_id:
        return {"error": True, "message": "team_id is required"}
    team_id, unknown = espn_team_id(SPORT_PATH, team_id)
    if unknown:
        return unknown

    data = espn_team_schedule(
        SPORT_PATH, team_id, season, params.get("season_type"), all_types=("2", "5", "3")
    )
    data = normalize_team_schedule(data, team_id, SPORT_PATH, _normalize_event)
    if data.get("error"):
        return data
    events = data["events"]

    team_info = data.get("team", {})
    past = past_season_note(season, SPORT_PATH, data)
    return {
        "team": {
            "id": str(team_info.get("id", team_id)),
            "name": team_info.get("displayName", ""),
            "abbreviation": team_info.get("abbreviation", ""),
        },
        "events": events,
        **season_bookends(SPORT_PATH, _normalize_event, events, team_id, season, params.get("season_type"), ("2", "5", "3")),
        # What the other team plays today has no place beside a past season, also when its page has no games.
        **({} if past else other_team_games(SPORT_PATH, team_id, events)),
        # Prefer the requested season: ESPN's envelope reports the *current*
        # season regardless of the season filter applied to the events.
        "season": _echo_season(season, data),
        **past,
        "count": len(events),
    }


def _team_points(summary, team_id, scores):
    """Keep player ids. A box for a different team cannot verify this game."""
    teams = summary["boxscore"]["players"]
    team_ids = [str(t["team"]["id"]) for t in teams]
    if len(set(team_ids)) != len(team_ids) or not set(team_ids).issubset(scores):
        raise ValueError
    (team,) = (t for t in teams if str(t["team"]["id"]) == team_id)
    (table,) = (group for group in team["statistics"] if "PTS" in group["labels"])
    if table["labels"].count("PTS") != 1:
        raise ValueError
    index = table["labels"].index("PTS")
    points = {}
    for row in table["athletes"]:
        if row.get("didNotPlay"):
            continue
        player_id = str(row["athlete"]["id"])
        name = row["athlete"]["displayName"]
        value = str(row["stats"][index])
        if not player_id.isdecimal() or player_id in points or not name or not value.isdecimal():
            raise ValueError
        points[player_id] = {"player_id": player_id, "name": name, "points": int(value)}
    return list(points.values())


# At two ESPN requests per second the cold 10-game window already spends
# at least 5.5s on rate limiting. Leave time for the answer after this call.
_SCORING_SECONDS = 10.0
_SCORING_WORKERS = 3
_LEADERS_SECONDS = 3.0


def _scoring_read(future, deadline):
    value = future.result(timeout=max(0, deadline - time.monotonic()))
    if time.monotonic() >= deadline:
        raise TimeoutError
    return value


def _season_leaders(team_id, season, season_type):
    """Who leads a team over a whole season in points, rebounds and assists; None when that cannot be read.

    "Who leads the Lakers in points this season?" was answered with the sum of their last ten games, led by
    Reaves: he has 25.4 a game to Doncic's 36.5.
    """
    try:
        page = espn_with_deadline(
            time.monotonic() + _LEADERS_SECONDS, espn_request, SPORT_PATH, f"teams/{team_id}/athletes/statistics",
            {"season": season, "seasontype": season_type}, max_retries=0,
        )
        # A postseason that has not begun comes back as the regular season.
        if (page["requestedSeason"]["year"], page["requestedSeason"]["type"]) != (int(season), int(season_type)):
            return None
        leaders, others = {}, []
        for name in ("points", "rebounds", "assists"):
            average = f"avg{name.capitalize()}"
            rows = []
            for row in page["results"][0]["leaders"]:
                stats = {stat["name"]: stat for group in row["statistics"] for stat in group["stats"]}
                rows.append((stats[average]["value"], {
                    "player": row["athlete"]["displayName"], "per_game": float(stats[average]["displayValue"]),
                    "total": int(stats[name]["value"]), "games": int(stats["gamesPlayed"]["value"]),
                }))
            ranked = [row for _, row in sorted(rows, key=lambda pair: pair[0], reverse=True)]
            leaders[name] = ranked[:3]
            # A star with four games leads per game, and somebody with thirty has the most points.
            most = max(ranked, key=lambda row: row["total"])
            if most["total"] > ranked[0]["total"]:
                others.append(f" Someone else has the most {name} in total, so name both: {most['player']}, {most['total']} in {most['games']} games.")
        note = "By average per game, the usual measure: say that it is per game." + "".join(others)
        part = "postseason" if int(season_type) == 3 else "regular season"
        return {"season": f"{season_span(season)} {part}", "note": note, **leaders}
    except Exception:  # noqa: BLE001 — an addition to an answer that stands without it
        return None


def get_team_scoring(request_data):
    """Last N finals in one season. Never skip an unverifiable game to fill the window."""
    params = request_data["params"]
    team_id = str(params.get("team_id", ""))
    if not team_id.isdecimal():
        return {"error": True, "message": "Use a numeric ESPN team_id from get_teams."}
    limit = params.get("limit", 5)
    if not str(limit).isdecimal() or len(str(limit)) > 2 or not 1 <= int(limit) <= 10:
        return {"error": True, "message": "limit must be an integer from 1 to 10."}
    deadline = time.monotonic() + _SCORING_SECONDS
    pool = ThreadPoolExecutor(max_workers=_SCORING_WORKERS)
    try:
        return _recent_scoring(
            pool, deadline, team_id, int(limit), params.get("season"), params.get("season_type") or "all"
        )
    except (FutureTimeout, TimeoutError):
        return {"error": True, "message": "ESPN scoring deadline exceeded; no totals."}
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError):
        return {"error": True, "message": "Cannot verify the scoring window; no totals."}
    finally:
        # A context manager would wait for slow I/O even after the caller timed out.
        pool.shutdown(wait=False, cancel_futures=True)


def _recent_scoring(pool, deadline, team_id, limit, season, season_type):
    request = {"params": {"team_id": team_id, "season": season, "season_type": season_type}}
    schedule = _scoring_read(pool.submit(espn_with_deadline, deadline, get_team_schedule, request), deadline)
    if schedule.get("error"):
        return schedule
    window = latest_completed_games(schedule, team_id, limit)
    if len(window) < limit:
        return {
            "error": True,
            "message": f"Only {len(window)} completed games in this season selection; requested {limit}.",
        }
    ids = [event["id"] for event in window]
    part = {"all": 2, "regular": 2, "postseason": 3, "playoffs": 3}.get(season_type)
    leaders_by = min(deadline, time.monotonic() + _LEADERS_SECONDS)
    leaders = part and pool.submit(_season_leaders, team_id, schedule["season"], part)

    # Only fetch the chosen finals. Reconcile in schedule order even when a
    # later row finishes first, so a failed read never promotes an older game.
    boxes = {
        eid: pool.submit(espn_with_deadline, deadline, espn_summary, SPORT_PATH, eid, max_retries=0) for eid in ids
    }
    games = []
    totals = {}
    wins = 0
    for event in window:
        event_id = event["id"]
        try:
            summary = _scoring_read(boxes[event_id], deadline)
            scores = verify_final_summary(summary, event, team_id)
            (opponent,) = (c for c in event["competitors"] if c["team"]["id"] != team_id)
            scored, allowed = scores[team_id], scores[opponent["team"]["id"]]
            if scored <= 0 or allowed <= 0 or scored == allowed:
                raise ValueError
            players = _team_points(summary, team_id, scores)
            if sum(p["points"] for p in players) != scored:
                raise ValueError
        except (KeyError, TypeError, IndexError, ValueError, AttributeError):
            return {"error": True, "message": f"Cannot verify the full scoring line for event {event_id}; no totals."}
        wins += scored > allowed
        high = max(p["points"] for p in players)
        games.append(
            {
                "event_id": event_id,
                "game_date": event["game_date"],
                "opponent": opponent["team"]["abbreviation"],
                "team_score": scored,
                "opponent_score": allowed,
                "result": "W" if scored > allowed else "L",
                "leaders": [p for p in players if p["points"] == high],
            }
        )
        for player in players:
            total = totals.setdefault(player["player_id"], {**player, "points": 0, "games_played": 0, "by_event": {}})
            total["points"] += player["points"]
            total["games_played"] += 1
            total["by_event"][event_id] = player["points"]
    for total in totals.values():
        total["points_per_game"] = round(total["points"] / total["games_played"], 1)
    # The sum of ten games was given as the season's: "268 points in 10 games this season".
    try:
        leaders = leaders and leaders.result(timeout=max(0, leaders_by - time.monotonic()))
    except (FutureTimeout, TimeoutError):
        leaders = None  # the last games stand without them
    note = f"Only the team's last {'game' if limit == 1 else f'{limit} games'}: wins, losses, games and players are not the season's."
    return {
        "note": f"{note} Who leads the team over the season is in season_leaders." if leaders
        else f"{note} The season's leaders could not be read: don't give these totals as the season's.",
        **({"season_leaders": leaders} if leaders else {}),
        "team": schedule["team"],
        "season": schedule["season"],
        "season_type": season_type,
        "wins": wins,
        "losses": limit - wins,
        "games": games,
        "players": sorted(totals.values(), key=lambda p: p["points"], reverse=True),
    }


def get_game_summary(request_data):
    """Get detailed game summary with box score."""
    params = request_data.get("params", {})
    event_id = params.get("event_id")
    if not event_id:
        return {"error": True, "message": "event_id is required"}

    # If the game is live on CDN, prefer CDN boxscore (15s TTL vs 300s).
    game_id = _find_live_cdn_game(event_id)
    if game_id:
        try:
            result = nba_cdn.get_live_boxscore({"params": {"game_id": game_id}})
            if result and not result.get("error") and result.get("game_info"):
                return result
        except Exception:
            pass

    # ESPN fallback.
    data = espn_summary(SPORT_PATH, event_id)
    if not data:
        return {"error": True, "message": f"No summary data found for event {event_id}"}

    return _normalize_game_summary(data)


def get_leaders(request_data):
    """Get NBA statistical leaders via ESPN core API."""
    params = request_data.get("params", {})
    season = params.get("season")
    limit, limit_error = leaders_limit(params)
    if limit_error:
        return limit_error

    # Always use season-scoped URL with regular season type (2) for reliability.
    resolved = season or _end_year_season()
    url = f"https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/seasons/{resolved}/types/2/leaders"

    cache_key = f"nba_leaders:{resolved}:{limit}"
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

    year = data.get("season", {}).get("year", resolved)
    result = {
        "categories": [
            # ESPN's bare "Points" is the season's sum; the scoring leader is by points per game.
            {**category, "name": "Total Points"} if category["name"] == "Points" else category
            for category in _resolve_leaders(data.get("categories", []), limit)
        ],
        "season": year,
        "season_name": season_span(year),
    }
    _cache_set(cache_key, result, ttl=300)
    return result


def get_news(request_data):
    """Get NBA news articles, optionally restricted to one team."""
    team_id = request_data.get("params", {}).get("team_id")
    return espn_news(SPORT_PATH, 46, team_id, _normalize_news)


@within_schedule_time
def get_schedule(request_data):
    """Get NBA schedule for a date."""
    params = request_data.get("params", {})
    date = params.get("date")
    season = params.get("season")

    if season and not date:
        # ESPN's scoreboard ignores ``season`` and returns the next game day,
        # so a season-only request would answer with the wrong games.
        return {
            "error": True,
            "message": (
                f"get_schedule cannot list season {season}: ESPN's scoreboard has no season filter. "
                "Pass date=YYYY-MM-DD for one day, or use get_team_schedule(team_id, season) "
                "for a team's season."
            ),
        }

    espn_params = {}
    if date:
        espn_params["dates"] = date.replace("-", "")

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


def _summary_teams(summary_data):
    """{"home": {...}, "away": {...}} from the summary header: id, abbreviation and name."""
    comps = (summary_data.get("header") or {}).get("competitions") or [{}]
    teams = {}
    for c in comps[0].get("competitors") or []:
        side = c.get("homeAway")
        team = c.get("team") or {}
        if side in ("home", "away"):
            teams[side] = {
                "id": str(c.get("id") or team.get("id") or ""),
                "abbreviation": team.get("abbreviation", ""),
                "name": team.get("displayName", ""),
            }
    return teams


def _normalize_plays(summary_data):
    """Normalize play-by-play data from ESPN summary."""
    plays_raw = summary_data.get("plays", [])
    if not plays_raw:
        return {"error": True, "message": "No play-by-play data available"}

    # home_score/away_score and team_id are only meaningful with the teams named.
    teams = _summary_teams(summary_data)
    abbreviation = {t["id"]: t["abbreviation"] for t in teams.values() if t["id"]}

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
            "team": abbreviation.get(str(team.get("id", "")), "") if team else "",
            "shooting_play": p.get("shootingPlay", False),
        }
        coord = p.get("coordinate", {})
        # Non-shot plays carry ESPN's placeholder (-214748340, -214748365), not a spot.
        if coord and coord.get("x") is not None and abs(coord["x"]) < 1e6 and abs(coord.get("y") or 0) < 1e6:
            play["coordinate"] = {"x": coord.get("x"), "y": coord.get("y")}
        plays.append(play)

    result = {"plays": plays, "count": len(plays)}
    if teams:
        result["teams"] = teams
    return result


def _normalize_win_probability(summary_data):
    """Normalize win probability timeline from ESPN summary."""
    wp_raw = summary_data.get("winprobability", [])
    if not wp_raw:
        return {"error": True, "message": "No win probability data available for this game"}

    timeline = []
    for entry in wp_raw:
        timeline.append(
            {
                "play_id": str(entry.get("playId", "")),
                "home_win_pct": round(entry.get("homeWinPercentage", 0) * 100, 1),
                "tie_pct": round(entry.get("tiePercentage", 0) * 100, 1),
            }
        )

    return {"timeline": timeline, "count": len(timeline)}


def get_play_by_play(request_data):
    """Get full play-by-play log for an NBA game."""
    params = request_data.get("params", {})
    event_id = params.get("event_id")
    if not event_id:
        return {"error": True, "message": "event_id is required"}

    # If the game is live on CDN, prefer CDN play-by-play (15s TTL vs 300s).
    game_id = _find_live_cdn_game(event_id)
    if game_id:
        try:
            result = nba_cdn.get_live_playbyplay({"params": {"game_id": game_id}})
            if result and not result.get("error") and result.get("actions"):
                return result
        except Exception:
            pass

    # ESPN fallback.
    data = espn_summary(SPORT_PATH, event_id)
    if not data:
        return {"error": True, "message": f"No data found for event {event_id}"}

    return _normalize_plays(data)


def get_event_summary(request_data):
    """One game as its normalized event plus its play-by-play, from one ESPN summary read.

    ``event`` is the game exactly as ``get_scoreboard`` states one, and ``plays`` is what
    ``get_play_by_play`` returns for it on the ESPN path. ESPN only, never the live CDN,
    so the shape is the same before, during and after the game: this is the input the
    canonical NBA adapter reads, and it reads one shape.
    """
    params = request_data.get("params", {})
    event_id = params.get("event_id")
    if not event_id:
        return {"error": True, "message": "event_id is required"}

    data = espn_summary(SPORT_PATH, event_id)
    if not data or not data.get("header"):
        return {"error": True, "message": f"No summary data found for event {event_id}"}

    result = {"event": _normalize_event(_summary_event(data))}
    plays = _normalize_plays(data)
    if not plays.get("error"):  # a game not yet played has an event and no plays
        result["plays"] = plays
    return result


def _summary_event(summary):
    """The summary header with what a scoreboard event carries and the header lacks.

    The header has no name, short name or venue, and its odds are often empty:
    ESPN sends the venue in ``gameInfo`` and the lines in ``pickcenter``.
    """
    header = dict(summary["header"])
    comps = header.get("competitions") or [{}]
    comp = dict(comps[0])
    if not comp.get("venue"):
        comp["venue"] = (summary.get("gameInfo") or {}).get("venue") or {}
    if not comp.get("odds"):
        comp["odds"] = summary.get("pickcenter") or []
    header["competitions"] = [comp, *comps[1:]]
    teams = {c.get("homeAway"): c.get("team") or {} for c in comp.get("competitors", [])}
    away, home = teams.get("away"), teams.get("home")
    if away and home:
        header.setdefault("name", f"{away.get('displayName', '')} at {home.get('displayName', '')}")
        word = "VS" if comp.get("neutralSite") is True else "@"  # as ESPN's scoreboard has it
        header.setdefault("shortName", f"{away.get('abbreviation', '')} {word} {home.get('abbreviation', '')}")
    return header


def get_win_probability(request_data):
    """Get win probability timeline for an NBA game."""
    params = request_data.get("params", {})
    event_id = params.get("event_id")
    if not event_id:
        return {"error": True, "message": "event_id is required"}

    data = espn_summary(SPORT_PATH, event_id)
    if not data:
        return {"error": True, "message": f"No data found for event {event_id}"}

    return _normalize_win_probability(data)


# ============================================================
# Injuries, Transactions, Futures, Depth Charts, Stats
# ============================================================


def get_injuries(request_data=None):
    """Get current NBA injury report."""
    data = espn_request(SPORT_PATH, "injuries")
    if data.get("error"):
        return data
    report, error = official_injury_report()
    result = {**normalize_injuries(data), "official_report": report}
    if error:
        result["warnings"] = [
            f"Could not read the NBA's official injury report: {error.get('message') or 'unknown error'}"
        ]
    return result


def get_transactions(request_data=None):
    """Get recent NBA transactions."""
    params = (request_data or {}).get("params", {})
    limit = params.get("limit", 50)
    data = espn_request(SPORT_PATH, "transactions", {"limit": limit})
    if data.get("error"):
        return data
    return normalize_transactions(data)


def get_futures(request_data=None):
    """Get NBA futures odds (e.g. championship winner, MVP)."""
    params = (request_data or {}).get("params", {})
    limit = params.get("limit", 10)
    requested_season = params.get("season_year")
    season_year = requested_season or _end_year_season()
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


def get_depth_chart(request_data):
    """Get NBA depth chart for a team."""
    params = request_data.get("params", {})
    team_id = params.get("team_id")
    if not team_id:
        return {"error": True, "message": "team_id is required"}
    data = espn_request(SPORT_PATH, f"teams/{team_id}/depthcharts")
    if data.get("error"):
        return data
    return normalize_depth_chart(data)


def get_team_stats(request_data):
    """Get NBA team season statistics."""
    params = request_data.get("params", {})
    team_id = params.get("team_id")
    if not team_id:
        return {"error": True, "message": "team_id is required"}
    team_id, unknown = espn_team_id(SPORT_PATH, team_id)
    if unknown:
        return unknown
    requested_season = params.get("season_year")
    season_year = requested_season or _end_year_season()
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
    leaders = _season_leaders(team_id, season_year, season_type)
    if leaders:
        result = {"season_leaders": leaders, **result}
    if season_note:
        result["warnings"] = [season_note]
    result["team_id"] = str(team_id)
    result["season_year"] = season_year
    result["season_type"] = season_type
    return name_subject(result, "team", SPORT_PATH, team_id)


def get_player_stats(request_data):
    """Get NBA player season statistics."""
    params = request_data.get("params", {})
    player_id = params.get("player_id")
    if not player_id:
        return {"error": True, "message": "player_id is required"}
    requested_season = params.get("season_year")
    season_year = requested_season or _end_year_season()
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
    return espn_player_game_log(SPORT_PATH, request_data.get("params", {}))
