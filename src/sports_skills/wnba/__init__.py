"""WNBA data — scores, standings, rosters, schedules, game summaries, and more.

Wraps ESPN public endpoints. No API keys required. Zero config.
"""

from __future__ import annotations

from sports_skills._espn_player import espn_player_status as _espn_player_status
from sports_skills._game_part import game_part as _game_part
from sports_skills._response import wrap
from sports_skills._team_rankings import team_rankings as _team_rankings
from sports_skills.wnba._connector import SPORT_PATH as _SPORT_PATH
from sports_skills.wnba._connector import (
    get_futures as _get_futures,
)
from sports_skills.wnba._connector import (
    get_game_summary as _get_game_summary,
)
from sports_skills.wnba._connector import (
    get_injuries as _get_injuries,
)
from sports_skills.wnba._connector import (
    get_leaders as _get_leaders,
)
from sports_skills.wnba._connector import (
    get_news as _get_news,
)
from sports_skills.wnba._connector import (
    get_play_by_play as _get_play_by_play,
)
from sports_skills.wnba._connector import (
    get_player_game_log as _get_player_game_log,
)
from sports_skills.wnba._connector import (
    get_player_stats as _get_player_stats,
)
from sports_skills.wnba._connector import (
    get_schedule as _get_schedule,
)
from sports_skills.wnba._connector import (
    get_scoreboard as _get_scoreboard,
)
from sports_skills.wnba._connector import (
    get_standings as _get_standings,
)
from sports_skills.wnba._connector import (
    get_team_roster as _get_team_roster,
)
from sports_skills.wnba._connector import (
    get_team_schedule as _get_team_schedule,
)
from sports_skills.wnba._connector import (
    get_team_stats as _get_team_stats,
)
from sports_skills.wnba._connector import (
    get_teams as _get_teams,
)
from sports_skills.wnba._connector import (
    get_transactions as _get_transactions,
)
from sports_skills.wnba._connector import (
    get_win_probability as _get_win_probability,
)
from sports_skills.wnba._stats import get_wnbastats_player_stats as _get_wnbastats_player_stats
from sports_skills.wnba._stats import get_wnbastats_team_stats as _get_wnbastats_team_stats


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_scoreboard(*, date: str | None = None) -> dict:
    """Get live/recent WNBA scores. Its best_of_day has the most points, rebounds and assists of the whole day, the biggest win and the closest game.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
    """
    return wrap(_get_scoreboard(_params(date=date)))


def get_standings(*, season: int | None = None) -> dict:
    """Get WNBA standings by conference, and who has clinched or been eliminated.

    Args:
        season: Season year (e.g. 2025). Defaults to current.
    """
    return wrap(_get_standings(_params(season=season)))


def get_teams() -> dict:
    """Get all WNBA teams."""
    return wrap(_get_teams(_params()))


def get_team_roster(*, team_id: str) -> dict:
    """Get full roster for a WNBA team.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Liberty").
    """
    return wrap(_get_team_roster(_params(team_id=team_id)))


def get_team_schedule(*, team_id: str, season: int | None = None, season_type: str | None = None) -> dict:
    """Get schedule for a specific WNBA team, by name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Liberty").
        season: Season year. Defaults to current.
        season_type: "regular", "postseason" (alias "playoffs"), "preseason", or "all"
            (regular + postseason). Omitted, ESPN's default (every game, each row's
            ``season_type`` says which) is returned.
    """
    return wrap(_get_team_schedule(_params(team_id=team_id, season=season, season_type=season_type)))


def get_game_summary(*, event_id: str) -> dict:
    """Get detailed game summary with top players, box score and scoring plays.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_game_summary(_params(event_id=event_id)))


def get_leaders(*, season: int | None = None, limit: int | None = None) -> dict:
    """Get WNBA statistical leaders (points, rebounds, assists, etc.).

    Who leads the league in points means "Points Per Game"; "Total Points" is the season's sum.

    Args:
        season: Season year. Defaults to current.
        limit: Leaders per category. Defaults to 10.
    """
    return wrap(_get_leaders(_params(season=season, limit=limit)))


def get_news(*, team_id: str | None = None, limit: int | None = None) -> dict:
    """Get WNBA news articles.

    Args:
        team_id: Optional team (ESPN ID, abbreviation or name) to filter news by team.
        limit: Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two.
    """
    return wrap(_get_news(_params(team_id=team_id, limit=limit)))


def get_schedule(*, date: str | None = None, season: int | None = None) -> dict:
    """Get WNBA schedule.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
        season: Season year. Defaults to current.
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
    """What happened in one part of a WNBA game (a quarter or the last minutes), with a player's numbers in it ("How was Ionescu in the 4th?"): give the team for its latest or current game.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Liberty"), for the team's latest started game.
        event_id: ESPN event ID, for any other game.
        period: Which quarter (5 = 1st overtime).
        last_minutes: The last minutes of the game, or of ``period`` when both are given.
        player: Player name (e.g. "Sabrina Ionescu"), for that player's numbers and plays only.
    """
    params = _params(team_id=team_id, event_id=event_id, period=period, last_minutes=last_minutes, player=player)
    return wrap(_game_part(_SPORT_PATH, params, _get_team_schedule))


def get_play_by_play(*, event_id: str) -> dict:
    """Get full play-by-play log for a WNBA game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_play_by_play(_params(event_id=event_id)))


def get_win_probability(*, event_id: str) -> dict:
    """Get win probability timeline for a WNBA game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_win_probability(_params(event_id=event_id)))


def get_injuries() -> dict:
    """Get current WNBA injury report for all teams."""
    return wrap(_get_injuries(_params()))


def get_transactions(*, limit: int | None = None) -> dict:
    """Get recent WNBA transactions (trades, signings, releases).

    Args:
        limit: Max number of transactions. Defaults to 50.
    """
    return wrap(_get_transactions(_params(limit=limit)))


def get_futures(*, limit: int | None = None, season_year: int | None = None) -> dict:
    """Get WNBA futures odds (championship winner, MVP, etc.).

    Args:
        limit: Max entries per futures market. Defaults to 10.
        season_year: Season year. Defaults to current.
    """
    return wrap(_get_futures(_params(limit=limit, season_year=season_year)))


def get_team_stats(
    *, team_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get WNBA team season statistics, main numbers first, and who leads the team in points, rebounds and assists this season, by team name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Liberty").
        season_year: Season year. Defaults to current.
        season_type: 2 = regular season (default), 3 = postseason.
    """
    return wrap(
        _get_team_stats(
            _params(team_id=team_id, season_year=season_year, season_type=season_type)
        )
    )


def get_team_rankings(*, stat: str) -> dict:
    """Every WNBA team ranked by one stat in the current season (best team at it, worst, a team's league rank): points, points_allowed, point_differential, field_goal_pct, field_goal_pct_allowed, three_point_pct, threes_made, free_throw_pct, rebounds, assists, turnovers, steals, blocks.

    Args:
        stat: One of the stats above, e.g. "three_point_pct".
    """
    return wrap(_team_rankings(_SPORT_PATH, _params(stat=stat)))


def get_player_stats(
    *, player_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get WNBA player season statistics.

    Args:
        player_id: ESPN athlete ID.
        season_year: Season year. Defaults to current.
        season_type: 2 = regular season (default), 3 = postseason.
    """
    return wrap(
        _get_player_stats(
            _params(
                player_id=player_id, season_year=season_year, season_type=season_type
            )
        )
    )


def get_player_status(*, player_name: str, timezone: str | None = None) -> dict:
    """Find which team a WNBA player is on now, with their season stats, latest game, next game and injury listing.

    Call this first for any question about one player ("is he playing tonight?", "how did he
    do?", "what team is he on?"): players change teams, so never assume the team. ``summary``
    says it in words. ``last_game`` has the player's stat line when they played in it, and
    ``next_game`` can be a game in progress, with the numbers so far. ``season_stats`` has the season's per-game averages and
    the career's, so a question about those needs no other lookup.
    One player only: a team's injuries are in ``get_injuries``.

    Args:
        player_name: Player name, full or partial (e.g. "Caitlin Clark").
        timezone: IANA zone for the days and times (default "America/New_York").
    """
    params = _params(player_name=player_name, timezone=timezone)["params"]
    return wrap(_espn_player_status(_SPORT_PATH, params, _get_team_schedule))


def get_player_game_log(
    *,
    player_id: str,
    season: int | None = None,
    season_type: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get a WNBA player's game-by-game log for one season via ESPN.

    One row per game, oldest first: game_id, game_date, team_abbreviation,
    opponent (abbreviation), opponent_id, opponent_name, home_away, result
    ("W"/"L"), team_score and opponent_score (the player's side first),
    season_type, note (e.g. a bowl or tournament round), and the game's stat
    line in stats, keyed by ESPN's stat names. The stat columns are the ones
    ESPN keeps for this player, so they differ by position.

    Args:
        player_id: ESPN athlete ID. Find it with get_team_roster.
        season: Season year (e.g. 2025). Defaults to the current season.
        season_type: "regular" (default), "postseason", "preseason" or "all".
        sort_by: Optional column to sort rows by, e.g. points (stat keys are
            addressable directly). Numeric-aware; missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "result,points".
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


def get_wnbastats_player_stats(
    *,
    season: int | None = None,
    season_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    measure: str | None = None,
    per_mode: str | None = None,
    last_n_games: int | None = None,
    team: str | None = None,
    min_games: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get WNBA player stats for every player over a date window (NBA Stats API, league 10).

    Base measure rows: gp, min, pts, reb, ast, stl, blk, tov, fgm/fga, fg3m/fg3a,
    ftm/fta, plus_minus, dd2 (double-doubles), td3, and ts_pct computed from
    the same row. Advanced adds off_rating, def_rating, net_rating, usg_pct,
    ts_pct and pie.

    Args:
        season: Season year (WNBA seasons are calendar years). Defaults to the latest.
        season_type: "regular" (default) or "playoffs".
        start_date: Optional first game date, YYYY-MM-DD (US Eastern, inclusive).
        end_date: Optional last game date, YYYY-MM-DD (US Eastern, inclusive),
            e.g. "2026-08-01" for "through August 1".
        location: Optional "home" or "road".
        measure: "base" (default), "advanced", "misc" or "scoring".
        per_mode: "per_game" (default) or "totals".
        last_n_games: Optional: only each player's last N games. Cannot be
            combined with dates.
        team: Optional team abbreviation or name.
        min_games: Optional minimum games played.
        sort_by: Column to sort by, e.g. pts, reb, dd2, ts_pct. Defaults to pts (base).
        descending: Sort direction. Defaults to true.
        limit: Max players (default 25).
        fields: Optional comma-separated columns to keep.
    """
    return wrap(_get_wnbastats_player_stats(_params(
        season=season, season_type=season_type, start_date=start_date, end_date=end_date, location=location,
        measure=measure, per_mode=per_mode, last_n_games=last_n_games, team=team, min_games=min_games,
        sort_by=sort_by, descending=descending, limit=limit, fields=fields)))


def get_wnbastats_team_stats(
    *,
    season: int | None = None,
    season_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    location: str | None = None,
    measure: str | None = None,
    per_mode: str | None = None,
    last_n_games: int | None = None,
    team: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get WNBA team stats over a date window (NBA Stats API, league 10).

    Base totals rows: gp, w, l, pts, plus_minus and the box score, plus
    pythagorean_wins and wins_above_pythagorean (exponent 13.91). Advanced:
    off_rating, def_rating, net_rating, pace and poss (possessions).

    Args:
        season: Season year. Defaults to the latest.
        season_type: "regular" (default) or "playoffs".
        start_date: Optional first game date, YYYY-MM-DD (US Eastern, inclusive).
        end_date: Optional last game date, YYYY-MM-DD (US Eastern, inclusive).
        location: Optional "home" or "road".
        measure: "base" (default), "advanced", "four_factors", "misc",
            "scoring", "opponent" or "defense".
        per_mode: "totals" (default) or "per_game".
        last_n_games: Optional: only each team's last N games. Cannot be
            combined with dates.
        team: Optional team abbreviation or name.
        sort_by: Column to sort by, e.g. net_rating, wins_above_pythagorean.
        descending: Sort direction. Defaults to true.
        limit: Max teams (default 25).
        fields: Optional comma-separated columns to keep.
    """
    return wrap(_get_wnbastats_team_stats(_params(
        season=season, season_type=season_type, start_date=start_date, end_date=end_date, location=location,
        measure=measure, per_mode=per_mode, last_n_games=last_n_games, team=team, sort_by=sort_by,
        descending=descending, limit=limit, fields=fields)))
