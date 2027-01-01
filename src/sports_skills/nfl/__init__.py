"""NFL data — scores, standings, rosters, schedules, game summaries, and more.

Wraps ESPN public endpoints. No API keys required. Zero config.
"""

from __future__ import annotations

from sports_skills._espn_player import espn_player_status as _espn_player_status
from sports_skills._game_part import game_part as _game_part
from sports_skills._response import wrap
from sports_skills._schedule_strength import schedule_strength as _schedule_strength
from sports_skills._team_rankings import team_rankings as _team_rankings
from sports_skills.nfl._connector import SPORT_PATH as _SPORT_PATH
from sports_skills.nfl._connector import (
    get_depth_chart as _get_depth_chart,
)
from sports_skills.nfl._connector import (
    get_futures as _get_futures,
)
from sports_skills.nfl._connector import (
    get_game_summary as _get_game_summary,
)
from sports_skills.nfl._connector import (
    get_injuries as _get_injuries,
)
from sports_skills.nfl._connector import (
    get_leaders as _get_leaders,
)
from sports_skills.nfl._connector import (
    get_news as _get_news,
)
from sports_skills.nfl._connector import (
    get_play_by_play as _get_play_by_play,
)
from sports_skills.nfl._connector import (
    get_player_game_log as _get_player_game_log,
)
from sports_skills.nfl._connector import (
    get_player_stats as _get_player_stats,
)
from sports_skills.nfl._connector import (
    get_schedule as _get_schedule,
)
from sports_skills.nfl._connector import (
    get_scoreboard as _get_scoreboard,
)
from sports_skills.nfl._connector import (
    get_standings as _get_standings,
)
from sports_skills.nfl._connector import (
    get_team_roster as _get_team_roster,
)
from sports_skills.nfl._connector import (
    get_team_schedule as _get_team_schedule,
)
from sports_skills.nfl._connector import (
    get_team_stats as _get_team_stats,
)
from sports_skills.nfl._connector import (
    get_teams as _get_teams,
)
from sports_skills.nfl._connector import (
    get_transactions as _get_transactions,
)
from sports_skills.nfl._connector import (
    get_win_probability as _get_win_probability,
)
from sports_skills.nfl._nflverse import (
    get_nflverse_nextgen_stats as _get_nflverse_nextgen_stats,
)
from sports_skills.nfl._nflverse import (
    get_nflverse_pass_rate_over_expected as _get_nflverse_pass_rate_over_expected,
)
from sports_skills.nfl._nflverse import (
    get_nflverse_play_by_play as _get_nflverse_play_by_play,
)
from sports_skills.nfl._nflverse import (
    get_nflverse_player_stats as _get_nflverse_player_stats,
)
from sports_skills.nfl._nflverse import (
    get_nflverse_schedule as _get_nflverse_schedule,
)
from sports_skills.nfl._nflverse import (
    get_nflverse_snap_counts as _get_nflverse_snap_counts,
)
from sports_skills.nfl._nflverse import (
    get_nflverse_team_stats as _get_nflverse_team_stats,
)
from sports_skills.nfl._nflverse import (
    get_nflverse_weekly_rosters as _get_nflverse_weekly_rosters,
)
from sports_skills.nfl._projections import (
    get_fantasy_projections as _get_fantasy_projections,
)
from sports_skills.nfl._sleeper import (
    get_fantasy_trending as _get_fantasy_trending,
)


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_scoreboard(*, date: str | None = None, week: int | None = None, season: int | None = None) -> dict:
    """Get live/recent NFL scores.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
        week: NFL week number (1-18 regular season, 19+ postseason). Ignored with ``date``.
        season: Season year for ``week`` (e.g. 2024). Defaults to current. Ignored with ``date``.
    """
    return wrap(_get_scoreboard(_params(date=date, week=week, season=season)))


def get_standings(*, season: int | None = None) -> dict:
    """Get NFL standings by conference and division, and who has clinched or been eliminated.

    Args:
        season: The year the season starts: 2026 means the 2026 season, its playoffs in
            January 2027 included. Omit it for the current season.
    """
    return wrap(_get_standings(_params(season=season)))


def get_schedule_strength(*, conference: str | None = None) -> dict:
    """Rank every NFL team's remaining schedule, hardest first, in one call.

    Use it for "hardest schedule left", "easiest remaining schedule" or "how tough is their run-in?"
    instead of reading team schedules one by one. ``hardest`` and ``easiest`` say the answer in
    words, with every team in a tie. ``teams`` ranks everyone by the combined record of the
    opponents still to play.
    Teams with no games left are omitted. Check ``complete`` and ``warnings`` before using the ranking.
    No ranking is returned when only last season's standings are available.

    Args:
        conference: "AFC", "NFC" or a division such as "NFC East". Defaults to the whole league.
    """
    return wrap(_schedule_strength(_SPORT_PATH, _get_standings, _params(conference=conference)))


def get_teams() -> dict:
    """Get all 32 NFL teams."""
    return wrap(_get_teams(_params()))


def get_team_roster(*, team_id: str) -> dict:
    """Get full roster for an NFL team.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "49ers").
    """
    return wrap(_get_team_roster(_params(team_id=team_id)))


def get_team_schedule(*, team_id: str, season: int | None = None) -> dict:
    """Get schedule for a specific NFL team, by name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "49ers").
        season: The year the season starts: 2026 means the 2026 season, its playoffs in
            January 2027 included. Omit it for the current season.
    """
    return wrap(_get_team_schedule(_params(team_id=team_id, season=season)))


def get_game_summary(*, event_id: str) -> dict:
    """Get detailed game summary with box score, points by player and scoring plays.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_game_summary(_params(event_id=event_id)))


def get_leaders(*, season: int | None = None, limit: int | None = None) -> dict:
    """Get NFL statistical leaders (passing, rushing, receiving, etc.), league-wide.

    One team's top scorers: get_team_stats. Its other leaders: get_nflverse_player_stats with team and sort_by.

    Args:
        season: The year the season starts: 2026 means the 2026 season, its playoffs in
            January 2027 included. Omit it for the current season.
        limit: Leaders per category. Defaults to 10.
    """
    return wrap(_get_leaders(_params(season=season, limit=limit)))


def get_news(*, team_id: str | None = None, limit: int | None = None) -> dict:
    """Get NFL news articles.

    Args:
        team_id: Optional team (ESPN ID, abbreviation or name) to filter news by team.
        limit: Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two.
    """
    return wrap(_get_news(_params(team_id=team_id, limit=limit)))


def get_schedule(*, season: int | None = None, week: int | None = None) -> dict:
    """Get one NFL week or ESPN's current scoreboard window, with coverage limits.

    A season without a week is refused; use get_team_schedule for a team's
    season. No arguments request the current window, not a complete season.

    Args:
        season: Optional season year; requires week when provided.
        week: Optional week (1-18 regular season, 19-23 postseason).
    """
    return wrap(_get_schedule(_params(season=season, week=week)))


def get_game_part(
    *,
    team_id: str | None = None,
    event_id: str | None = None,
    period: int | None = None,
    last_minutes: int | None = None,
    player: str | None = None,
) -> dict:
    """What happened in one part of an NFL game (a quarter or the last minutes), play by play: give the team for its latest or current game.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Chiefs"), for the team's latest started game.
        event_id: ESPN event ID, for any other game.
        period: Which quarter (5 = 1st overtime).
        last_minutes: The last minutes of the game, or of ``period`` when both are given.
        player: Not available for football.
    """
    params = _params(team_id=team_id, event_id=event_id, period=period, last_minutes=last_minutes, player=player)
    return wrap(_game_part(_SPORT_PATH, params, _get_team_schedule))


def get_play_by_play(*, event_id: str) -> dict:
    """Get drive-by-drive play-by-play data for an NFL game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_play_by_play(_params(event_id=event_id)))


def get_win_probability(*, event_id: str) -> dict:
    """Get win probability timeline for an NFL game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_win_probability(_params(event_id=event_id)))


def get_injuries() -> dict:
    """Get current NFL injury report for all teams."""
    return wrap(_get_injuries(_params()))


def get_transactions(*, limit: int | None = None) -> dict:
    """Get recent NFL transactions (trades, signings, releases).

    Args:
        limit: Max number of transactions. Defaults to 50.
    """
    return wrap(_get_transactions(_params(limit=limit)))


def get_futures(*, limit: int | None = None, season_year: int | None = None) -> dict:
    """Get NFL futures odds (Super Bowl winner, MVP, etc.).

    Args:
        limit: Max entries per futures market. Defaults to 10.
        season_year: The year the season starts: 2026 means the 2026 season, its playoffs in
            January 2027 included. Omit it for the current season.
    """
    return wrap(_get_futures(_params(limit=limit, season_year=season_year)))


def get_depth_chart(*, team_id: str) -> dict:
    """Get NFL depth chart for a team.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "49ers").
    """
    return wrap(_get_depth_chart(_params(team_id=team_id)))


def get_team_stats(
    *, team_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get NFL team season statistics, top scorers and main numbers first, and who leads the team in passing, rushing and receiving yards this season, by team name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "49ers").
        season_year: The year the season starts: 2026 means the 2026 season, its playoffs in
            January 2027 included. Omit it for the current season.
        season_type: 2 = regular season (default), 3 = postseason.
    """
    return wrap(
        _get_team_stats(
            _params(team_id=team_id, season_year=season_year, season_type=season_type)
        )
    )


def get_team_rankings(*, stat: str) -> dict:
    """Every NFL team ranked by one stat in the current season (best team at it, worst, a team's league rank): points, points_allowed, yards, yards_allowed, passing, passing_allowed, rushing, rushing_allowed, third_down, third_down_allowed, sacks, sacks_allowed, takeaways, giveaways, turnover_differential.

    Args:
        stat: One of the stats above, e.g. "points_allowed".
    """
    return wrap(_team_rankings(_SPORT_PATH, _params(stat=stat)))


def get_player_stats(
    *, player_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get NFL player season statistics.

    Args:
        player_id: ESPN athlete ID.
        season_year: The year the season starts: 2026 means the 2026 season, its playoffs in
            January 2027 included. Omit it for the current season.
        season_type: 2 = regular season (default), 3 = postseason.
    """
    return wrap(
        _get_player_stats(
            _params(
                player_id=player_id, season_year=season_year, season_type=season_type
            )
        )
    )


def get_fantasy_projections(
    *,
    players: str | None = None,
    position: str | None = None,
    max_rostered: int | None = None,
    injured: bool | None = None,
    limit: int | None = None,
) -> dict:
    """Biggest NFL injuries this week (injured=true), and fantasy football: who to start or flex (players="A, B"), best waivers (max_rostered=50), by ESPN projected points.

    Each row has the player's game, ``projected_points`` (PPR) for this week, ``season_average``,
    ``rostered_percent`` (share of ESPN leagues that have the player) and ``injury_status`` when
    not active. A projection is ESPN's estimate, not a result.

    Args:
        players: Names to compare, separated by commas; the other options are then not used. Names
            not found and names several players share are listed, not guessed.
        position: "QB", "RB", "WR", "TE", "K", "DST" or "FLEX" (running backs, receivers, tight ends).
        max_rostered: Only players rostered in at most this percent of leagues, such as 50 for waivers.
            Without a position, up to 3 of each.
        injured: true for the players questionable, doubtful or out: those not expected to play
            first, the most rostered on top.
        limit: How many players to show (default 10, up to 100).
    """
    return wrap(
        _get_fantasy_projections(
            _params(players=players, position=position, max_rostered=max_rostered, injured=injured, limit=limit)
        )
    )


def get_fantasy_trending(
    *, trend_type: str = "add", lookback_hours: int = 24, limit: int = 10
) -> dict:
    """Get NFL players trending in Sleeper fantasy adds or drops.

    Public Sleeper data, no API key. ``count`` is the add/drop tally Sleeper's
    API reports for the player in the window: popularity, not a projection or
    betting edge. Players carry ``sleeper_player_id`` (Sleeper's
    own ID, not an ESPN ID); name, team and position come from Sleeper's player
    catalog, and ``name_resolved`` is false where the catalog has no match.

    Args:
        trend_type: "add" (default) or "drop".
        lookback_hours: Lookback window in whole hours, 1-168. Defaults to 24.
        limit: Number of players to return, 1-100. Defaults to 10.
    """
    return wrap(
        _get_fantasy_trending(
            _params(trend_type=trend_type, lookback_hours=lookback_hours, limit=limit)
        )
    )


def get_nflverse_schedule(
    *,
    season: int | None = None,
    week: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get NFL schedule via nflverse backend.

    Each event carries ``espn_event_id``, the ESPN event ID for the same game —
    use it to join these rows to ``get_game_summary``, ``get_play_by_play``, and
    the other ESPN-backed functions here. ``total`` is the combined points
    scored; ``total_line`` is the betting over/under.

    Args:
        season: Season year. Defaults to current NFL season.
        week: Optional NFL week number.
        sort_by: Optional column to sort rows by, e.g. total. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "total".
            Always keeps game_id, week, away_team, home_team. Unknown names return the valid columns.
    """
    return wrap(
        _get_nflverse_schedule(
            _params(
                season=season,
                week=week,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nflverse_weekly_rosters(
    *,
    season: int | None = None,
    week: int | None = None,
    team: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get weekly NFL rosters via nflverse backend.

    Args:
        season: Season year. Defaults to current NFL season.
        week: Optional NFL week number.
        team: Optional team abbreviation or name. ESPN spellings
            ("LAR", "WSH") are translated to nflverse's ("LA", "WAS").
        sort_by: Optional column to sort rows by, e.g. weight. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "weight".
            Always keeps player_id, player_name, team, position. Unknown names return the valid columns.
    """
    return wrap(
        _get_nflverse_weekly_rosters(
            _params(
                season=season,
                week=week,
                team=team,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nflverse_player_stats(
    *,
    season: int | None = None,
    player_id: str | None = None,
    team: str | None = None,
    position: str | None = None,
    week: int | None = None,
    summary_level: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get NFL player stats via nflverse backend.

    Returns regular-season totals by default. Pass ``week`` (or
    ``summary_level="week"``) for per-game rows. Rows are wide (100+ stat
    columns); use sort_by/limit/fields to get e.g. a week's passing leaders.
    ``points_scored`` is what the player scored himself: a touchdown pass is the
    catcher's. A season row has all of a player's games, under his last team:
    for a team's top scorers use get_team_stats.

    Args:
        season: Season year. Defaults to current NFL season.
        player_id: Optional nflverse/GSIS player identifier.
        team: Optional team abbreviation or name. ESPN spellings ("LAR", "WSH")
            are translated to their nflverse equivalents ("LA", "WAS").
        position: Optional position filter.
        week: Optional NFL week number. Implies per-game rows.
        summary_level: One of "reg" (default), "post", "reg+post", or "week".
        sort_by: Optional column to sort rows by, e.g. passing_yards. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "passing_yards,attempts".
            Always keeps player_id, player_name, position, team, week. Unknown names return the valid columns.
    """
    return wrap(
        _get_nflverse_player_stats(
            _params(
                season=season,
                player_id=player_id,
                team=team,
                position=position,
                week=week,
                summary_level=summary_level,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nflverse_team_stats(
    *,
    season: int | None = None,
    team: str | None = None,
    week: int | None = None,
    summary_level: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get NFL team stats via nflverse backend.

    Returns regular-season totals by default. Pass ``week`` (or
    ``summary_level="week"``) for per-game rows. Requires the nflreadpy backend
    (Python 3.10+); nfl_data_py has no team-stat table.

    Args:
        season: Season year. Defaults to current NFL season.
        team: Optional team abbreviation or name. ESPN spellings ("LAR", "WSH")
            are translated to their nflverse equivalents ("LA", "WAS").
        week: Optional NFL week number. Implies per-game rows.
        summary_level: One of "reg" (default), "post", "reg+post", or "week".
        sort_by: Optional column to sort rows by, e.g. passing_yards. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "passing_yards,attempts".
            Always keeps team, season, week, game_id. Unknown names return the valid columns.
    """
    return wrap(
        _get_nflverse_team_stats(
            _params(
                season=season,
                team=team,
                week=week,
                summary_level=summary_level,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nflverse_play_by_play(
    *,
    season: int | None = None,
    week: int | None = None,
    team: str | None = None,
    game_id: str | None = None,
    limit: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    fields: str | None = None,
) -> dict:
    """Get NFL play-by-play via nflverse backend.

    Args:
        season: Season year. Defaults to current NFL season.
        week: Optional NFL week number.
        team: Optional team abbreviation or name.
        game_id: Optional nflverse game identifier.
        limit: Optional max number of plays to return, applied after sort_by.
        sort_by: Optional column to sort plays by, e.g. epa. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        fields: Optional comma-separated columns to keep, e.g. "desc,epa".
            Always keeps play_id, game_id. Unknown names return the valid columns.
    """
    return wrap(
        _get_nflverse_play_by_play(
            _params(
                season=season,
                week=week,
                team=team,
                game_id=game_id,
                limit=limit,
                sort_by=sort_by,
                descending=descending,
                fields=fields,
            )
        )
    )


def get_nflverse_nextgen_stats(
    *,
    stat_type: str,
    season: int | None = None,
    week: int | None = None,
    min_attempts: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get NFL Next Gen Stats (player tracking metrics) via nflverse backend.

    Returns each qualified player's regular-season totals by default; pass
    ``week`` for one week (19+ are playoff rounds). Metrics sit in ``stats``:
    passing has completion_percentage_above_expectation, avg_intended_air_yards,
    avg_time_to_throw, aggressiveness; rushing has rush_yards_over_expected,
    rush_yards_over_expected_per_att, efficiency, avg_time_to_los; receiving has
    avg_separation, avg_cushion, avg_yac_above_expectation. ``team`` is the
    NFL's own abbreviation here ("LAR", not nflverse's "LA"). Seasons from 2016.

    Args:
        stat_type: "passing", "rushing" or "receiving".
        season: Season year. Defaults to current NFL season.
        week: Optional NFL week number. Defaults to the season totals.
        min_attempts: Optional minimum pass attempts (passing), rush attempts
            (rushing) or targets (receiving).
        sort_by: Optional column to sort rows by, e.g.
            completion_percentage_above_expectation. Numeric-aware; missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "attempts,avg_time_to_throw".
            Always keeps player_id, player_name, position, team, week. Unknown names return the valid columns.
    """
    return wrap(
        _get_nflverse_nextgen_stats(
            _params(
                stat_type=stat_type,
                season=season,
                week=week,
                min_attempts=min_attempts,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nflverse_snap_counts(
    *,
    season: int | None = None,
    week: int | None = None,
    team: str | None = None,
    position: str | None = None,
    summary_level: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get NFL snap counts via nflverse backend.

    Returns one regular-season row per player by default: games, offense_snaps,
    defense_snaps, st_snaps (special teams), the team's snaps in the games he
    played (team_offense_snaps, ...) and his share of them (offense_pct, ...,
    0-1), with his latest team and position. Pass ``week`` (or
    ``summary_level="week"``) for per-game rows with that game's snaps and
    shares. Players are keyed by ``pfr_player_id`` (Pro Football Reference),
    not the GSIS id the other nflverse commands use.

    Args:
        season: Season year. Defaults to current NFL season.
        week: Optional NFL week number. Implies per-game rows.
        team: Optional team abbreviation or name. ESPN spellings ("LAR", "WSH")
            are translated to their nflverse equivalents ("LA", "WAS").
        position: Optional position filter, as listed by the source (e.g. "QB", "WR", "T", "LB").
        summary_level: One of "reg" (default), "post", "reg+post", or "week".
        sort_by: Optional column to sort rows by, e.g. offense_snaps. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "offense_snaps,offense_pct".
            Always keeps pfr_player_id, player_name, position, team, week. Unknown names return the valid columns.
    """
    return wrap(
        _get_nflverse_snap_counts(
            _params(
                season=season,
                week=week,
                team=team,
                position=position,
                summary_level=summary_level,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_nflverse_pass_rate_over_expected(
    *,
    season: int | None = None,
    through_week: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get each NFL team's pass rate over expected for a regular season via nflverse backend.

    One row per offense, from nflverse play-by-play: plays (those with an
    expected pass probability), pass_rate, expected_pass_rate and
    pass_rate_over_expected, all in percentage points. Positive means the team
    throws more than the game situations call for.

    Args:
        season: Season year. Defaults to current NFL season.
        through_week: Optional last regular-season week to include (e.g. 9 for weeks 1-9).
        sort_by: Column to sort rows by. Defaults to pass_rate_over_expected.
        descending: Sort direction. Defaults to true.
        limit: Optional max rows to return, applied after sorting.
        fields: Optional comma-separated columns to keep, e.g. "plays". Always keeps team.
    """
    return wrap(
        _get_nflverse_pass_rate_over_expected(
            _params(
                season=season,
                through_week=through_week,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_player_status(*, player_name: str, timezone: str | None = None) -> dict:
    """Find which team an NFL player is on now, with their season stats, latest game, next game and injury listing.

    Call this first for any question about one player ("is he playing tonight?", "how did he
    do?", "what team is he on?"): players change teams, so never assume the team. ``summary``
    says it in words. ``last_game`` has the player's stat line when they played in it, and
    ``next_game`` can be a game in progress, with the numbers so far. ``season_stats`` has the season's totals and
    the career's, so a question about those needs no other lookup.
    One player only: a team's injuries are in ``get_injuries``.

    Args:
        player_name: Player name, full or partial (e.g. "Patrick Mahomes").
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
    """Get an NFL player's game-by-game log for one season via ESPN.

    One row per game, oldest first: game_id, game_date, team_abbreviation,
    opponent (abbreviation), opponent_id, opponent_name, home_away, result
    ("W"/"L"/"T"), team_score and opponent_score (the player's side first),
    season_type, note (e.g. "Super Bowl LIX"), and the game's stat line in
    stats, keyed by ESPN's stat names (receivingYards, rushingYards,
    passingYards, ...), so they differ by position.

    Args:
        player_id: ESPN athlete ID. Find it with get_team_roster.
        season: Season year (2024 for the 2024 season, its playoffs included).
            Defaults to the current season.
        season_type: "regular" (default), "postseason", "preseason" or "all".
        sort_by: Optional column to sort rows by, e.g. game_date or a stat key.
            Numeric-aware; missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "result,receivingYards".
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
