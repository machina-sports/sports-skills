"""NBA data — scores, standings, rosters, schedules, game summaries, and more.

## Data Sources (Priority Order)

**Live game data** uses NBA CDN (cdn.nba.com) as primary source with ESPN fallback:
- ``get_live_scoreboard()`` — Real-time scores, game clock, leaders
- ``get_live_boxscore(game_id)`` — Real-time box scores, player stats
- ``get_live_playbyplay(game_id)`` — Real-time play-by-play

If NBA CDN is unavailable, these automatically fall back to ESPN.

**Static data** uses ESPN directly:
- Standings, rosters, schedules, team stats, news, etc.

No API keys required. Zero config.
"""

from __future__ import annotations

import re

from sports_skills._espn_player import espn_player_status as _espn_player_status
from sports_skills._game_part import game_part as _game_part
from sports_skills._response import wrap
from sports_skills._schedule_strength import schedule_strength as _schedule_strength
from sports_skills._team_rankings import team_rankings as _team_rankings
from sports_skills.nba._cdn import (
    get_live_boxscore as _get_live_boxscore,
)
from sports_skills.nba._cdn import (
    get_live_playbyplay as _get_live_playbyplay,
)
from sports_skills.nba._cdn import (
    get_live_scoreboard as _get_live_scoreboard,
)
from sports_skills.nba._cdn import (
    get_player_live_stats as _get_player_live_stats,
)
from sports_skills.nba._connector import SPORT_PATH as _SPORT_PATH
from sports_skills.nba._connector import (
    get_depth_chart as _get_depth_chart,
)
from sports_skills.nba._connector import (
    get_event_summary as _get_event_summary,
)
from sports_skills.nba._connector import (
    get_futures as _get_futures,
)
from sports_skills.nba._connector import (
    get_game_summary as _get_game_summary,
)
from sports_skills.nba._connector import (
    get_injuries as _get_injuries,
)
from sports_skills.nba._connector import (
    get_leaders as _get_leaders,
)
from sports_skills.nba._connector import (
    get_news as _get_news,
)
from sports_skills.nba._connector import (
    get_play_by_play as _get_play_by_play,
)
from sports_skills.nba._connector import (
    get_player_game_log as _get_player_game_log,
)
from sports_skills.nba._connector import (
    get_player_stats as _get_player_stats,
)
from sports_skills.nba._connector import (
    get_schedule as _get_schedule,
)
from sports_skills.nba._connector import (
    get_scoreboard as _get_scoreboard,
)
from sports_skills.nba._connector import (
    get_standings as _get_standings,
)
from sports_skills.nba._connector import (
    get_team_roster as _get_team_roster,
)
from sports_skills.nba._connector import (
    get_team_schedule as _get_team_schedule,
)
from sports_skills.nba._connector import (
    get_team_scoring as _get_team_scoring,
)
from sports_skills.nba._connector import (
    get_team_stats as _get_team_stats,
)
from sports_skills.nba._connector import (
    get_teams as _get_teams,
)
from sports_skills.nba._connector import (
    get_transactions as _get_transactions,
)
from sports_skills.nba._connector import (
    get_win_probability as _get_win_probability,
)
from sports_skills.nba._form import get_hot_players as _get_hot_players
from sports_skills.nba._injury_report import (
    official_injury_report as _official_injury_report,
)
from sports_skills.nba._stats import (
    find_nba_player as _find_nba_player,
)
from sports_skills.nba._stats import (
    get_nba_game_matchup as _get_nba_game_matchup,
)
from sports_skills.nba._stats import (
    get_nbastats_advanced_boxscore as _get_nbastats_advanced_boxscore,
)
from sports_skills.nba._stats import (
    get_nbastats_game_log as _get_nbastats_game_log,
)
from sports_skills.nba._stats import (
    get_nbastats_lineups as _get_nbastats_lineups,
)
from sports_skills.nba._stats import (
    get_nbastats_play_by_play as _get_nbastats_play_by_play,
)
from sports_skills.nba._stats import (
    get_nbastats_player_career as _get_nbastats_player_career,
)
from sports_skills.nba._stats import (
    get_nbastats_player_dashboard as _get_nbastats_player_dashboard,
)
from sports_skills.nba._stats import (
    get_nbastats_shot_chart as _get_nbastats_shot_chart,
)
from sports_skills.nba._stats import (
    get_nbastats_team_clutch as _get_nbastats_team_clutch,
)
from sports_skills.nba._stats import (
    get_nbastats_team_stats as _get_nbastats_team_stats,
)


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_scoreboard(*, date: str | None = None) -> dict:
    """Get NBA games and team scores for one date. Its best_of_day has the most points, rebounds and assists of the whole day, the biggest win and the closest game. There are no player statistics beyond those: for a player's own points or other stats, call get_game_summary with the game's event id from this result.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
    """
    return wrap(_get_scoreboard(_params(date=date)))


def get_standings(*, season: int | None = None) -> dict:
    """Get NBA standings by conference, and who has clinched or been eliminated.

    Args:
        season: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
    """
    return wrap(_get_standings(_params(season=season)))


def get_schedule_strength(*, conference: str | None = None) -> dict:
    """Rank every NBA team's remaining schedule in one call: hardest, easiest, most or fewest back-to-backs left.

    Use it for "hardest schedule left", "easiest remaining schedule", "most back-to-backs left" or
    "how tough is their run-in?" instead of reading team schedules one by one. ``hardest``,
    ``easiest``, ``most_back_to_backs`` and ``fewest_back_to_backs`` say the answer in words, with
    every team in a tie, and the back-to-backs name who comes next. ``teams`` ranks everyone by the combined record of the opponents still to play.
    Teams with no games left are omitted. Check ``complete`` and ``warnings`` before using the ranking.
    No ranking is returned when only last season's standings are available.

    Args:
        conference: "East", "West" or a division such as "Atlantic". Defaults to the whole league.
    """
    return wrap(_schedule_strength(_SPORT_PATH, _get_standings, _params(conference=conference)))


def get_teams() -> dict:
    """Get all 30 NBA teams."""
    return wrap(_get_teams(_params()))


def get_team_roster(*, team_id: str) -> dict:
    """Get full roster for an NBA team.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Lakers"). Give the name, or the id from get_teams; do not guess an id.
    """
    return wrap(_get_team_roster(_params(team_id=team_id)))


def get_team_schedule(*, team_id: str, season: int | None = None, season_type: str | None = None) -> dict:
    """Get schedule for a specific NBA team, by name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Lakers").
        season: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
        season_type: "regular", "postseason" (alias "playoffs"), "playin", "preseason", or
            "all" (regular + play-in + playoffs). Omitted, ESPN's default (regular season) is returned.
    """
    return wrap(_get_team_schedule(_params(team_id=team_id, season=season, season_type=season_type)))


def get_team_scoring(*, team_id: str, limit: int = 5, season: int | None = None, season_type: str = "all") -> dict:
    """Get a team's scoring over its last N completed NBA games only: player points, each game's leaders, and who leads the team over the season beside them.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Lakers").
        limit: Number of completed games, 1 to 10 (default 5). No partial totals.
        season: Season end year. Omit for the current season.
        season_type: "all" (default: regular, play-in and playoffs), "regular", "playin", "postseason" or "preseason".
    """
    return wrap(_get_team_scoring(_params(team_id=team_id, limit=limit, season=season, season_type=season_type)))


def get_game_summary(*, event_id: str) -> dict:
    """Get detailed game summary with top players, box score and scoring plays.

    Args:
        event_id: ESPN event ID, from get_scoreboard.
    """
    return wrap(_get_game_summary(_params(event_id=event_id)))


def get_leaders(*, season: int | None = None, limit: int | None = None) -> dict:
    """Get NBA statistical leaders (points, rebounds, assists, etc.).

    Who leads the league in points means "Points Per Game"; "Total Points" is the season's sum.

    Args:
        season: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
        limit: Leaders per category. Defaults to 10.
    """
    return wrap(_get_leaders(_params(season=season, limit=limit)))


def get_news(*, team_id: str | None = None, limit: int | None = None) -> dict:
    """Get NBA news articles.

    Args:
        team_id: Optional team (ESPN ID, abbreviation or name) to filter news by team.
        limit: Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two.
    """
    return wrap(_get_news(_params(team_id=team_id, limit=limit)))


def get_schedule(*, date: str | None = None, season: int | None = None) -> dict:
    """Get NBA schedule.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
        season: Not a filter (ESPN's scoreboard has none); without a date it returns an error.
            Use get_team_schedule(team_id, season) for a season.
    """
    return wrap(_get_schedule(_params(date=date, season=season)))


def get_game_part(
    *,
    team_id: str | None = None,
    event_id: str | None = None,
    period: int | None = None,
    last_minutes: int | None = None,
    player: str | None = None,
) -> dict:
    """What happened in one part of an NBA game (a quarter or the last minutes), with a player's numbers in it ("How was Brunson in the 4th?"): give the team for its latest or current game.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Knicks"), for the team's latest started game.
        event_id: ESPN event ID, for any other game.
        period: Which quarter (5 = 1st overtime).
        last_minutes: The last minutes of the game, or of ``period`` when both are given.
        player: Player name (e.g. "Jalen Brunson"), for that player's numbers and plays only.
    """
    params = _params(team_id=team_id, event_id=event_id, period=period, last_minutes=last_minutes, player=player)
    return wrap(_game_part(_SPORT_PATH, params, _get_team_schedule))


def get_play_by_play(*, event_id: str) -> dict:
    """Get full play-by-play log for an NBA game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_play_by_play(_params(event_id=event_id)))


def get_event_summary(*, event_id: str) -> dict:
    """Get one NBA game as its scoreboard event plus its play-by-play, in one read.

    The input for ``--format machina-canonical`` (with ``--start-time-precision``).

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_event_summary(_params(event_id=event_id)))


def get_win_probability(*, event_id: str) -> dict:
    """Get win probability timeline for an NBA game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_win_probability(_params(event_id=event_id)))


def get_injuries() -> dict:
    """Get current NBA injury report for all teams.

    ``teams`` is ESPN's listing. ``official_report`` is the league's own report for the games of
    today and tomorrow: for those games it wins over ESPN's listing, and a team with ``submitted``
    false has not filed yet. When the report could not be read, ``official_report`` is null and
    ``warnings`` says why.
    """
    return wrap(_get_injuries(_params()))


def get_transactions(*, limit: int | None = None) -> dict:
    """Get recent NBA transactions (trades, signings, releases).

    Args:
        limit: Max number of transactions. Defaults to 50.
    """
    return wrap(_get_transactions(_params(limit=limit)))


def get_futures(*, limit: int | None = None, season_year: int | None = None) -> dict:
    """Get NBA futures odds (championship winner, MVP, etc.).

    Args:
        limit: Max entries per futures market. Defaults to 10.
        season_year: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
    """
    return wrap(_get_futures(_params(limit=limit, season_year=season_year)))


def get_depth_chart(*, team_id: str) -> dict:
    """Get NBA depth chart for a team.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Lakers").
    """
    return wrap(_get_depth_chart(_params(team_id=team_id)))


def get_team_stats(*, team_id: str, season_year: int | None = None, season_type: int | None = None) -> dict:
    """Get NBA team season statistics, main numbers first, and who leads the team in points, rebounds and assists this season, by team name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Lakers").
        season_year: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
        season_type: 2 = regular season (default), 3 = postseason.
    """
    return wrap(_get_team_stats(_params(team_id=team_id, season_year=season_year, season_type=season_type)))


def get_team_rankings(*, stat: str) -> dict:
    """Every NBA team ranked by one stat in the current season (best team at it, worst, a team's league rank): points, points_allowed, point_differential, field_goal_pct, field_goal_pct_allowed, three_point_pct, threes_made, free_throw_pct, rebounds, assists, turnovers, steals, blocks.

    Args:
        stat: One of the stats above, e.g. "three_point_pct".
    """
    return wrap(_team_rankings(_SPORT_PATH, _params(stat=stat)))


def get_player_stats(*, player_id: str, season_year: int | None = None, season_type: int | None = None) -> dict:
    """Get NBA player season statistics.

    Args:
        player_id: ESPN athlete ID.
        season_year: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
        season_type: 2 = regular season (default), 3 = postseason.
    """
    return wrap(_get_player_stats(_params(player_id=player_id, season_year=season_year, season_type=season_type)))


# ============================================================
# NBA CDN — Real-Time Live Data
# ============================================================


def get_live_scoreboard() -> dict:
    """Get real-time NBA scores. Primary: cdn.nba.com, Fallback: ESPN.

    Uses NBA CDN for fastest live updates. Automatically falls back to
    ESPN if CDN is unavailable or returns empty data.
    """
    try:
        result = _get_live_scoreboard()
        if result and result.get("games"):
            return wrap(result)
    except Exception:
        pass
    # Fallback to ESPN
    return get_scoreboard()


def get_live_boxscore(*, game_id: str) -> dict:
    """Get real-time NBA box score. Primary: cdn.nba.com, Fallback: ESPN.

    Uses NBA CDN for fastest live updates. Automatically falls back to
    ESPN game summary if CDN is unavailable.

    Args:
        game_id: NBA game ID (e.g. "0022400001"). For the ESPN fallback it is
                 mapped to the ESPN event id (via stats.nba.com and the ESPN
                 scoreboard); if that fails, an error says so.
    """
    cdn_message = "no box score returned"
    try:
        result = _get_live_boxscore(_params(game_id=game_id))
        if result and result.get("game_info"):
            return wrap(result)
        cdn_message = (result or {}).get("message") or cdn_message
    except Exception as exc:
        cdn_message = f"{type(exc).__name__}: {exc}"
    return _espn_fallback(game_id, cdn_message, "get_game_summary", lambda eid: get_game_summary(event_id=eid))


def _espn_fallback(game_id, cdn_message, espn_command, espn_call):
    """cdn.nba.com failed: call ESPN with the game's ESPN event id, never the NBA id.

    NBA ids ("0022400001") and ESPN event ids ("401703370") share nothing, so
    the NBA id is mapped via stats.nba.com (game date + teams) and the ESPN
    scoreboard for that date. If that fails, say so instead of guessing.
    """
    text = str(game_id).strip()
    if re.fullmatch(r"4\d{8}", text):  # already an ESPN event id
        return espn_call(text)
    matchup = _get_nba_game_matchup(_params(game_id=text))
    if matchup.get("error"):
        reason = matchup.get("message")
    else:
        date, away, home = matchup["date"], matchup["away"], matchup["home"]
        board = _get_scoreboard(_params(date=date))
        reason = board.get("message") if board.get("error") else f"no ESPN event for {away} @ {home} on {date}"
        for event in board.get("events") or []:
            sides = {c.get("home_away"): (c.get("team") or {}).get("abbreviation") for c in event.get("competitors") or []}
            if sides.get("away") == away and sides.get("home") == home and event.get("id"):
                return espn_call(str(event["id"]))
    return wrap(
        {
            "error": True,
            "message": (
                f"cdn.nba.com is unavailable ({cdn_message}), and NBA game id {text!r} could not be "
                f"mapped to an ESPN event id for the ESPN fallback: {reason}. Find the ESPN event id "
                f"with get_scoreboard(date=YYYY-MM-DD) and call {espn_command}(event_id=...)."
            ),
        }
    )


def get_live_playbyplay(*, game_id: str, limit: int = 25, scoring_only: bool = False) -> dict:
    """Get real-time NBA play-by-play (most recent plays first).

    Uses NBA CDN for fastest live updates. Returns plays in reverse
    chronological order so you see what just happened.

    Args:
        game_id: NBA game ID (e.g. "0022400001").
        limit: Maximum plays to return (default 25).
        scoring_only: Only return scoring plays (default False).
    """
    cdn_message = "no plays returned"
    try:
        result = _get_live_playbyplay(_params(game_id=game_id, limit=limit, scoring_only=scoring_only))
        if result and result.get("actions"):
            return wrap(result)
        cdn_message = (result or {}).get("message") or cdn_message
    except Exception as exc:
        cdn_message = f"{type(exc).__name__}: {exc}"
    return _espn_fallback(game_id, cdn_message, "get_play_by_play", lambda eid: get_play_by_play(event_id=eid))


def get_player_live_stats(*, player_name: str) -> dict:
    """Get real-time stats for a specific NBA player in today's games.

    Searches all live/completed games to find the player and returns
    their full box score line including shooting splits, minutes,
    steals, blocks, and plus/minus. When NBA.com has no line for them the answer
    is get_player_status, from ESPN: a game in progress is its ``next_game``, a
    finished one its ``last_game``, each with the player's ``stats``.

    Args:
        player_name: Player name to search for (e.g. "Luka", "LeBron James").
                     Partial matches supported.
    """
    result = _get_player_live_stats(_params(player_name=player_name))
    return get_player_status(player_name=player_name) if result.get("error") else wrap(result)


# ============================================================
# NBA Stats backend (stats.nba.com) — analytics layer
# ============================================================


def find_nba_player(*, name: str) -> dict:
    """Search the NBA Stats player registry (all eras) by name.

    Returns NBA person ids, which the other get_nbastats_* functions take as
    ``player_id``. These are NBA.com ids, unrelated to ESPN athlete ids.

    Args:
        name: Full or partial player name (e.g. "Jokic", "LeBron James").
    """
    return wrap(_find_nba_player(_params(name=name)))


def get_nbastats_game_log(
    *,
    season: int | str | None = None,
    team: str | None = None,
    season_type: str | None = None,
    player_or_team: str | None = None,
    player: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get the league-wide game log via the NBA Stats backend.

    One row per team per game (or per player per game with
    player_or_team="player"), with the 10-digit NBA game ids the other
    get_nbastats_* functions take. matchup names the opponent and home/away
    ("LAL vs. HOU" at home, "LAL @ HOU" away); wl is the result. Player rows
    also carry opponent and home_away, parsed from matchup. History reaches back to the 1946-47 season.
    Rows carry both NBA.com and ESPN team abbreviations; join to the ESPN
    functions on (game_date, team abbreviations) — the two id systems are
    unrelated.

    Args:
        season: Prefer the span "2024-25". A bare year means the start year, except
            the current season's end year also selects the current season. Defaults to current.
        team: Optional team abbreviation or name. ESPN spellings ("GS", "NY",
            "NO", "SA", "UTAH", "WSH") are translated to NBA.com's.
        season_type: "regular" (default), "playoffs", "preseason", or "playin". Also accepts
            stats.nba.com spellings ("Regular Season", "Playoffs", "PlayIn") and 2/4/5.
        player_or_team: "team" (default) for one row per team per game, or "player" for one
            row per player per game (the whole league unless player or team narrows it).
        player: Optional player name or NBA person id (e.g. "LeBron James" or "2544"): that
            player's games only, one light request. Implies player_or_team="player".
        sort_by: Optional column to sort rows by, e.g. pts. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "game_date,matchup,wl,pts".
            Always keeps game_id, game_date, team_abbreviation, matchup (and player_id for
            player rows). Unknown names return the valid columns.
    """
    return wrap(
        _get_nbastats_game_log(
            _params(
                season=season,
                team=team,
                season_type=season_type,
                player_or_team=player_or_team,
                player=player,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nbastats_player_career(
    *,
    player_id: str | None = None,
    player: str | None = None,
    per_mode: str | None = None,
) -> dict:
    """Get a player's career, season by season, via the NBA Stats backend.

    Args:
        player_id: NBA person id (e.g. "2544"). Find it with find_nba_player.
        player: Player name to resolve instead of player_id. Must match exactly
            one player; ambiguous names return the candidates.
        per_mode: "totals" (default), "per_game", or "per_36".
    """
    return wrap(
        _get_nbastats_player_career(
            _params(player_id=player_id, player=player, per_mode=per_mode)
        )
    )


def get_nbastats_team_stats(
    *,
    season: int | str | None = None,
    team: str | None = None,
    measure: str | None = None,
    per_mode: str | None = None,
    season_type: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get league-wide team stats via the NBA Stats backend.

    The "advanced" measure adds ratings, pace, and true-shooting — data the
    ESPN-backed get_team_stats does not provide.

    Args:
        season: Prefer the span "2024-25". A bare year means the start year, except
            the current season's end year also selects the current season. Defaults to current.
        team: Optional team abbreviation or name. ESPN spellings are translated.
        measure: "base" (default), "advanced", "four_factors", "misc",
            "scoring", "opponent", or "defense".
        per_mode: "totals" (default), "per_game", or "per_36".
        season_type: "regular" (default), "playoffs", "preseason", or "playin". Also accepts
            stats.nba.com spellings ("Regular Season", "Playoffs", "PlayIn") and 2/4/5.
        sort_by: Optional column to sort rows by, e.g. pts. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "w,l,pts".
            Always keeps team_id, team_name, team_abbreviation. Unknown names return the valid columns.
    """
    return wrap(
        _get_nbastats_team_stats(
            _params(
                season=season,
                team=team,
                measure=measure,
                per_mode=per_mode,
                season_type=season_type,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nbastats_shot_chart(
    *,
    player_id: str | None = None,
    player: str | None = None,
    season: int | str | None = None,
    season_type: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get a player's shot chart (court x/y per attempt) via the NBA Stats backend.

    Coordinates are in tenths of feet from the basket (loc_x lateral,
    loc_y toward half court).

    Args:
        player_id: NBA person id. Find it with find_nba_player.
        player: Player name to resolve instead of player_id.
        season: Prefer the span "2024-25". A bare year means the start year, except
            the current season's end year also selects the current season. Defaults to current.
        season_type: "regular" (default), "playoffs", "preseason", or "playin". Also accepts
            stats.nba.com spellings ("Regular Season", "Playoffs", "PlayIn") and 2/4/5.
        sort_by: Optional column to sort rows by, e.g. shot_distance. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Maximum shots to return, applied after sort_by; truncation is flagged in the response.
        fields: Optional comma-separated columns to keep, e.g. "shot_distance,made".
            Always keeps game_id, game_date, period. Unknown names return the valid columns.
    """
    return wrap(
        _get_nbastats_shot_chart(
            _params(
                player_id=player_id,
                player=player,
                season=season,
                season_type=season_type,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nbastats_play_by_play(*, game_id: str, limit: int | None = None) -> dict:
    """Get play-by-play with court coordinates via the NBA Stats backend.

    Unlike the live CDN feed, this covers completed games from past seasons.

    Args:
        game_id: 10-digit NBA game id from get_nbastats_game_log
            (e.g. "0022400061"). Not an ESPN event id.
        limit: Maximum actions to return; truncation is flagged in the response.
    """
    return wrap(_get_nbastats_play_by_play(_params(game_id=game_id, limit=limit)))


def get_nbastats_advanced_boxscore(*, game_id: str) -> dict:
    """Get the advanced box score (ratings, pace, usage) via the NBA Stats backend.

    Args:
        game_id: 10-digit NBA game id from get_nbastats_game_log
            (e.g. "0022400061"). Not an ESPN event id.
    """
    return wrap(_get_nbastats_advanced_boxscore(_params(game_id=game_id)))


def get_player_status(*, player_name: str, timezone: str | None = None) -> dict:
    """Find which team an NBA player is on now, with their season stats, latest game, next game and injury listing.

    Call this first for any question about one player ("is he playing tonight?", "how did he
    do?", "what team is he on?"): players change teams, so never assume the team. ``summary``
    says it in words. ``last_game`` has the player's stat line when they played in it, and
    ``next_game`` can be a game in progress, with the numbers so far. ``season_stats`` has the season's per-game averages and
    the career's, so a question about those needs no other lookup. ``official_report`` is the
    player's line in the NBA's own injury report for the next game.
    One player only: a team's injuries are in ``get_injuries``.

    Args:
        player_name: Player name, full or partial (e.g. "LeBron James").
        timezone: IANA zone for the days and times (default "America/New_York").
    """
    params = _params(player_name=player_name, timezone=timezone)["params"]
    return wrap(_espn_player_status(_SPORT_PATH, params, _get_team_schedule, _official_injury_report))


def get_hot_players(
    *, days: int | None = None, stat: str | None = None, limit: int | None = None, max_rostered: int | None = None
) -> dict:
    """Rank NBA players by their averages over the last 7, 15 or 30 days: who is hot right now, in one call.

    Use it for "who's hot?", "best scorer this week" or "who is heating up?", and with
    ``max_rostered`` for fantasy waiver pickups. Only the 250 players most rostered in ESPN fantasy
    are checked, and ``message`` says so. ``players`` ranks those with two or more games in the
    window, each with the season average (``points_season``) and the difference (``points_change``).
    ``biggest_rises`` has the players furthest above their own season average. Each change is the
    difference of the two rounded numbers shown, so a drop of less than 0.05 can read 0.0.
    A row is ranked only once per player id and only with two games or more in the window (at most
    one a day) and real averages of the stat for the window and the season. ``players_received``
    counts the rows ESPN returned, ``players_usable`` those ranked, and ``players_left_out`` the
    rows that could not be ranked, before ``max_rostered`` is applied.
    ``rostered_percent`` is the share of ESPN fantasy leagues that roster the player, shown to one
    decimal; ``max_rostered`` compares the unrounded share. A share that is not a percent from 0 to
    100 is unknown (``rostered_percent`` null).
    ``injury_status`` is on a row only when the player is listed as hurt.

    Args:
        days: 7 (default), 15 or 30.
        stat: "points" (default), "rebounds", "assists" or "threes".
        limit: Players to return. Defaults to 10.
        max_rostered: Only players rostered in at most this percent (0 to 100) of ESPN fantasy
            leagues; a player whose share is unknown is not listed. 50 finds pickups that are still
            free in most leagues.
    """
    return wrap(_get_hot_players(_params(days=days, stat=stat, limit=limit, max_rostered=max_rostered)))


def get_player_game_log(
    *,
    player_id: str,
    season: int | str | None = None,
    season_type: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get an NBA player's ESPN game log. For the latest game use sort_by="game_date", descending=true, limit=1 and omit fields for the full stat line.

    Takes the ESPN athlete id, unlike get_nbastats_game_log, which reads
    stats.nba.com with NBA.com ids. One row per game, oldest first: game_id,
    game_date, team_abbreviation, opponent (abbreviation), opponent_id,
    opponent_name, home_away, result ("W"/"L"), team_score and opponent_score
    (the player's side first), season_type, note (e.g. a playoff round), and
    the game's stat line in stats, keyed by ESPN's stat names.

    Args:
        player_id: ESPN athlete ID. Find it with get_team_roster.
        season: Prefer the span "2024-25" for both ESPN and NBA Stats game logs.
            A bare year is the year the season ends (2025 for 2024-25), unlike the
            get_nbastats_* tools. Defaults to the current season.
        season_type: "regular" (default), "postseason", "playin", "preseason"
            or "all". Play-in games are not regular-season games.
        sort_by: Optional column to sort rows by, e.g. game_date or points (stat keys are
            addressable directly). Numeric-aware; missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Omit for all stats or use comma-separated ESPN keys, e.g. "result,points,totalRebounds,assists".
            Always keeps game_id, game_date, team_abbreviation, opponent. Unknown names return the valid columns.
    """
    return wrap(
        _get_player_game_log(
            _params(
                player_id=player_id,
                season=season,
                season_type=season_type,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nbastats_lineups(
    *,
    season: int | str | None = None,
    group_size: int | None = None,
    measure: str | None = None,
    per_mode: str | None = None,
    season_type: str | None = None,
    team: str | None = None,
    min_minutes: float | None = None,
    min_possessions: float | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """League-wide lineup stats via the NBA Stats backend (five-man units by default).

    Args:
        season: Prefer the span "2025-26". A bare year means the start year, except
            the current season's end year also selects the current season. Defaults to current.
        group_size: Players per lineup: 5 (default), 4, 3 or 2.
        measure: "base" (default; minutes, points, plus-minus) or "advanced" (net rating, possessions, pace).
        per_mode: "totals" (default), "per_game", or "per_36".
        season_type: "regular" (default), "playoffs", "preseason", or "playin".
        team: Optional team abbreviation or name.
        min_minutes: Only lineups with at least this many minutes (in the per_mode's units).
        min_possessions: Only lineups with at least this many possessions (needs measure "advanced").
        sort_by: Optional column to sort by, e.g. "min" or "net_rating".
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "group_name,min,net_rating".
    """
    return wrap(
        _get_nbastats_lineups(
            _params(
                season=season, group_size=group_size, measure=measure, per_mode=per_mode, season_type=season_type,
                team=team, min_minutes=min_minutes, min_possessions=min_possessions,
                sort_by=sort_by, descending=descending, limit=limit, fields=fields,
            )
        )
    )


def get_nbastats_player_dashboard(
    *,
    season: int | str | None = None,
    measure: str | None = None,
    per_mode: str | None = None,
    season_type: str | None = None,
    team: str | None = None,
    min_minutes_per_game: float | None = None,
    min_games: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """League-wide player stats via the NBA Stats backend: usage, true shooting, ratings and more.

    Args:
        season: Prefer the span "2025-26". A bare year means the start year, except
            the current season's end year also selects the current season. Defaults to current.
        measure: "base" (default), "advanced" (usage, true shooting, ratings), "usage", "four_factors", "misc", "scoring", "opponent", or "defense".
        per_mode: "per_game" (default), "totals", or "per_36".
        season_type: "regular" (default), "playoffs", "preseason", or "playin".
        team: Optional team abbreviation or name.
        min_minutes_per_game: Only players averaging at least this many minutes per game, e.g. 30.
        min_games: Only players with at least this many games played.
        sort_by: Optional column to sort by, e.g. "usg_pct" or "ts_pct".
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "player_name,usg_pct,min_per_game".
    """
    return wrap(
        _get_nbastats_player_dashboard(
            _params(
                season=season, measure=measure, per_mode=per_mode, season_type=season_type, team=team,
                min_minutes_per_game=min_minutes_per_game, min_games=min_games,
                sort_by=sort_by, descending=descending, limit=limit, fields=fields,
            )
        )
    )


def get_nbastats_team_clutch(
    *,
    season: int | str | None = None,
    team: str | None = None,
    measure: str | None = None,
    per_mode: str | None = None,
    season_type: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """League-wide team stats in clutch minutes only (last 5 minutes, score within 5), via NBA Stats.

    Args:
        season: Prefer the span "2025-26". A bare year means the start year, except
            the current season's end year also selects the current season. Defaults to current.
        team: Optional team abbreviation or name. ESPN spellings are translated.
        measure: "base" (default) or "advanced" (clutch net, offensive and defensive rating), "four_factors", "misc", "scoring", "opponent", or "defense".
        per_mode: "totals" (default), "per_game", or "per_36".
        season_type: "regular" (default), "playoffs", "preseason", or "playin".
        sort_by: Optional column to sort rows by, e.g. net_rating.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "team_name,net_rating".
    """
    return wrap(
        _get_nbastats_team_clutch(
            _params(
                season=season, team=team, measure=measure, per_mode=per_mode, season_type=season_type,
                sort_by=sort_by, descending=descending, limit=limit, fields=fields,
            )
        )
    )
