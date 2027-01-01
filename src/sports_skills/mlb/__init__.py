"""MLB data — scores, standings, rosters, schedules, game summaries, and more.

Wraps ESPN public endpoints. No API keys required. Zero config.
"""

from __future__ import annotations

from sports_skills._espn_base import espn_player_game_log
from sports_skills._espn_player import espn_player_status as _espn_player_status
from sports_skills._response import wrap
from sports_skills._team_rankings import team_rankings as _team_rankings
from sports_skills.mlb._connector import SPORT_PATH as _SPORT_PATH
from sports_skills.mlb._connector import (
    get_depth_chart as _get_depth_chart,
)
from sports_skills.mlb._connector import (
    get_futures as _get_futures,
)
from sports_skills.mlb._connector import (
    get_game_summary as _get_game_summary,
)
from sports_skills.mlb._connector import (
    get_injuries as _get_injuries,
)
from sports_skills.mlb._connector import (
    get_leaders as _get_leaders,
)
from sports_skills.mlb._connector import (
    get_news as _get_news,
)
from sports_skills.mlb._connector import (
    get_play_by_play as _get_play_by_play,
)
from sports_skills.mlb._connector import (
    get_player_stats as _get_player_stats,
)
from sports_skills.mlb._connector import (
    get_schedule as _get_schedule,
)
from sports_skills.mlb._connector import (
    get_scoreboard as _get_scoreboard,
)
from sports_skills.mlb._connector import (
    get_standings as _get_standings,
)
from sports_skills.mlb._connector import (
    get_team_roster as _get_team_roster,
)
from sports_skills.mlb._connector import (
    get_team_schedule as _get_team_schedule,
)
from sports_skills.mlb._connector import (
    get_team_stats as _get_team_stats,
)
from sports_skills.mlb._connector import (
    get_teams as _get_teams,
)
from sports_skills.mlb._connector import (
    get_transactions as _get_transactions,
)
from sports_skills.mlb._connector import (
    get_win_probability as _get_win_probability,
)
from sports_skills.mlb._statcast import (
    get_statcast_leaderboard as _get_statcast_leaderboard,
)
from sports_skills.mlb._stats import (
    find_mlb_player as _find_mlb_player,
)
from sports_skills.mlb._stats import (
    get_mlbstats_boxscore as _get_mlbstats_boxscore,
)
from sports_skills.mlb._stats import (
    get_mlbstats_leaders as _get_mlbstats_leaders,
)
from sports_skills.mlb._stats import (
    get_mlbstats_play_by_play as _get_mlbstats_play_by_play,
)
from sports_skills.mlb._stats import (
    get_mlbstats_player_stats as _get_mlbstats_player_stats,
)
from sports_skills.mlb._stats import (
    get_mlbstats_schedule as _get_mlbstats_schedule,
)
from sports_skills.mlb._stats import (
    get_mlbstats_standings as _get_mlbstats_standings,
)


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_scoreboard(*, date: str | None = None) -> dict:
    """Get live/recent MLB scores.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
    """
    return wrap(_get_scoreboard(_params(date=date)))


def get_standings(*, season: int | None = None) -> dict:
    """Get MLB standings by league and division, and who has clinched or been eliminated.

    Args:
        season: Season year (e.g. 2025). Defaults to current.
    """
    return wrap(_get_standings(_params(season=season)))


def get_teams() -> dict:
    """Get all 30 MLB teams."""
    return wrap(_get_teams(_params()))


def get_team_roster(*, team_id: str) -> dict:
    """Get full roster for an MLB team.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Yankees").
    """
    return wrap(_get_team_roster(_params(team_id=team_id)))


def get_team_schedule(*, team_id: str, season: int | None = None, season_type: str | None = None) -> dict:
    """Get schedule for a specific MLB team, by name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Yankees").
        season: Season year. Defaults to current.
        season_type: "regular", "postseason" (alias "playoffs"), "preseason", or "all"
            (regular + postseason). Omitted, ESPN's default is returned: the regular season,
            also for a season whose playoffs are over.
    """
    return wrap(_get_team_schedule(_params(team_id=team_id, season=season, season_type=season_type)))


def get_game_summary(*, event_id: str) -> dict:
    """Get detailed game summary with box score and scoring plays.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_game_summary(_params(event_id=event_id)))


def get_leaders(*, season: int | None = None, limit: int | None = None) -> dict:
    """Get MLB statistical leaders (batting avg, home runs, ERA, etc.).

    Args:
        season: Season year. Defaults to current.
        limit: Leaders per category. Defaults to 10.
    """
    return wrap(_get_leaders(_params(season=season, limit=limit)))


def get_news(*, team_id: str | None = None, limit: int | None = None) -> dict:
    """Get MLB news articles.

    Args:
        team_id: Optional team (ESPN ID, abbreviation or name) to filter news by team.
        limit: Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two.
    """
    return wrap(_get_news(_params(team_id=team_id, limit=limit)))


def get_schedule(*, date: str | None = None, season: int | None = None) -> dict:
    """Get MLB schedule.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
        season: Not a filter (ESPN's scoreboard has none); without a date it returns an error.
            Use get_team_schedule(team_id, season) for a season.
    """
    return wrap(_get_schedule(_params(date=date, season=season)))


def get_play_by_play(*, event_id: str) -> dict:
    """Get play-by-play log for an MLB game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_play_by_play(_params(event_id=event_id)))


def get_win_probability(*, event_id: str) -> dict:
    """Get win probability timeline for an MLB game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_win_probability(_params(event_id=event_id)))


def get_injuries() -> dict:
    """Get current MLB injury report for all teams."""
    return wrap(_get_injuries(_params()))


def get_transactions(*, limit: int | None = None) -> dict:
    """Get recent MLB transactions (trades, signings, releases).

    Args:
        limit: Max number of transactions. Defaults to 50.
    """
    return wrap(_get_transactions(_params(limit=limit)))


def get_futures(*, limit: int | None = None, season_year: int | None = None) -> dict:
    """Get MLB futures odds (World Series winner, league pennants, etc.).

    Args:
        limit: Max entries per futures market. Defaults to 10.
        season_year: Season year. Defaults to current.
    """
    return wrap(_get_futures(_params(limit=limit, season_year=season_year)))


def get_depth_chart(*, team_id: str) -> dict:
    """Get MLB depth chart for a team.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Yankees").
    """
    return wrap(_get_depth_chart(_params(team_id=team_id)))


def get_team_stats(
    *, team_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get MLB team season statistics, main numbers first, and who leads the team in home runs, RBI, hits, pitching wins, strikeouts and saves this season, by team name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Yankees").
        season_year: Season year. Defaults to current.
        season_type: 2 = regular season (default), 3 = postseason.
    """
    return wrap(
        _get_team_stats(
            _params(team_id=team_id, season_year=season_year, season_type=season_type)
        )
    )


def get_player_status(*, player_name: str, timezone: str | None = None) -> dict:
    """Find which team an MLB player is on now, with their season stats, latest game, next game and injury listing.

    Call this first for any question about one player ("is he playing tonight?", "how did he
    do?", "what team is he on?"): players change teams, so never assume the team. ``summary``
    says it in words. ``last_game`` has the player's stat line when they played in it, and
    ``next_game`` can be a game in progress, with the numbers so far. ``season_stats`` has the season's totals and
    the career's, so a question about those needs no other lookup.
    One player only: a team's injuries are in ``get_injuries``.

    Args:
        player_name: Player name, full or partial (e.g. "Shohei Ohtani").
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
    """Return per-game stats for a player ID from get_team_roster.

    Uses the roster provider's athlete ID, not the league's native ID.
    Stats vary by position. Older games come first unless sorted.

    Args:
        player_id: Athlete ID from get_team_roster.
        season: Season year. Defaults to the current season.
        season_type: "regular" (default), "postseason", "preseason" or "all".
        sort_by: Optional date or stat column used to order games.
        descending: Sort highest values first. Defaults to true when sorting.
        limit: Maximum games to return after sorting.
        fields: Optional comma-separated columns to keep.
    """
    return wrap(
        espn_player_game_log(
            _SPORT_PATH,
            _params(
                player_id=player_id,
                season=season,
                season_type=season_type,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )["params"],
        )
    )


def get_team_rankings(*, stat: str) -> dict:
    """Every MLB team ranked by one stat in the current season (best team at it, worst, a team's league rank): runs, home_runs, batting_average, on_base_pct, slugging, ops, stolen_bases, era, whip, strikeouts, opponent_average, errors.

    Args:
        stat: One of the stats above, e.g. "era".
    """
    return wrap(_team_rankings(_SPORT_PATH, _params(stat=stat)))


def get_player_stats(
    *, player_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get MLB player season statistics.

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


# ============================================================
# MLB Stats API backend (statsapi.mlb.com) — analytics layer
# ============================================================


def find_mlb_player(*, name: str) -> dict:
    """Search MLB's player registry by name.

    Returns MLB person ids, which the other get_mlbstats_* functions take as
    ``player_id``. These are MLB ids, unrelated to ESPN athlete ids. ASCII
    queries match accented names ("acuna" finds "Ronald Acuña Jr.").

    Args:
        name: Full or partial player name (e.g. "Ohtani", "Aaron Judge").
    """
    return wrap(_find_mlb_player(_params(name=name)))


def get_mlbstats_schedule(
    *,
    date: str | None = None,
    season: int | None = None,
    team: str | None = None,
    game_type: str | None = None,
) -> dict:
    """Get MLB games via the MLB Stats API, keyed by gamePk.

    The gamePk each row carries is what the other get_mlbstats_* functions
    take. History reaches back to 1901. Rows carry both MLB and ESPN team
    abbreviations; join to the ESPN functions on (game_date, teams) — the two
    id systems are unrelated.

    Args:
        date: A single day, YYYY-MM-DD.
        season: Season year for a team schedule (requires team). Defaults to the current UTC year.
        team: Team abbreviation or name. ESPN spellings ("ARI", "CHW") are translated
            to MLB's ("AZ", "CWS").
        game_type: "regular", "spring", "wildcard", "division", "lcs",
            "worldseries", or "allstar".
    """
    return wrap(
        _get_mlbstats_schedule(
            _params(date=date, season=season, team=team, game_type=game_type)
        )
    )


def get_mlbstats_player_stats(
    *,
    player_id: str | None = None,
    player: str | None = None,
    stat_type: str | None = None,
    stat_group: str | None = None,
    season: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get a player's stats via the MLB Stats API.

    stat_type="game_log" returns one split per game played, each with game_pk,
    game_date, opponent, home_away, result ("W"/"L") and that game's stat line.

    Args:
        player_id: MLB person id (e.g. "660271"). Find it with find_mlb_player.
        player: Player name to resolve instead of player_id. Must match exactly
            one player; ambiguous names return the candidates.
        stat_type: "season" (default), "career", "year_by_year", or "game_log"
            (one split per game).
        stat_group: "hitting" (default), "pitching", or "fielding".
        season: Season year when stat_type is "season" or "game_log". Defaults
            to the most recent season.
        sort_by: Optional column to sort splits by, e.g. homeRuns (stat keys are
            addressable directly). Numeric-aware; missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max splits to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "result,hits,homeRuns".
            Always keeps season, team, game_pk, game_date. Unknown names return the valid columns.
    """
    return wrap(
        _get_mlbstats_player_stats(
            _params(
                player_id=player_id,
                player=player,
                stat_type=stat_type,
                stat_group=stat_group,
                season=season,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_mlbstats_play_by_play(
    *,
    game_pk: str,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get pitch-level play-by-play via the MLB Stats API.

    Every pitch carries velocity, spin rate, and plate coordinates; balls in
    play add exit velocity, launch angle, and distance — data the ESPN-backed
    get_play_by_play does not carry.

    Args:
        game_pk: MLB game id from get_mlbstats_schedule (e.g. "775296").
            Not an ESPN event id.
        sort_by: Optional column to sort rows by, e.g. rbi. Numeric-aware;
            missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Maximum plays to return, applied after sort_by; truncation is flagged in the response.
        fields: Optional comma-separated columns to keep, e.g. "event,rbi".
            Always keeps inning, half, batter, pitcher. Unknown names return the valid columns.
    """
    return wrap(
        _get_mlbstats_play_by_play(
            _params(
                game_pk=game_pk,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )


def get_mlbstats_boxscore(*, game_pk: str) -> dict:
    """Get the full box score (team + per-player batting/pitching) via the MLB Stats API.

    Args:
        game_pk: MLB game id from get_mlbstats_schedule (e.g. "775296").
            Not an ESPN event id.
    """
    return wrap(_get_mlbstats_boxscore(_params(game_pk=game_pk)))


def get_mlbstats_standings(*, season: int | None = None) -> dict:
    """Get MLB standings by division via the MLB Stats API.

    Args:
        season: Season year. Defaults to the most recent season.
    """
    return wrap(_get_mlbstats_standings(_params(season=season)))


def get_mlbstats_leaders(
    *,
    category: str,
    season: int | None = None,
    stat_group: str | None = None,
    limit: int | None = None,
) -> dict:
    """Get league leaders for a stat category via the MLB Stats API.

    Args:
        category: MLB stat name in camelCase — e.g. "homeRuns",
            "battingAverage", "earnedRunAverage", "strikeouts", "stolenBases",
            "wins", "saves".
        season: Season year. Defaults to the most recent season.
        stat_group: Optional "hitting", "pitching", or "fielding" to
            disambiguate categories that exist in more than one group
            (e.g. strikeouts, homeRuns).
        limit: Max leaders to return (default 10).
    """
    return wrap(
        _get_mlbstats_leaders(
            _params(category=category, season=season, stat_group=stat_group, limit=limit)
        )
    )


def get_statcast_leaderboard(
    *,
    player_type: str | None = None,
    season: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    game_type: str | None = None,
    pitch_types: str | None = None,
    qualified: bool | None = None,
    min_pitches: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get a Statcast leaderboard (Baseball Savant) over a date window: velocity, spin, exit velocity, barrels, xwOBA per player.

    Pitchers: avg_velocity, avg_spin_rate, avg_extension, whiff_percent and
    what batters did against them. Batters: avg_exit_velocity,
    avg_launch_angle, hard_hit_percent, barrel_percent, avg_bat_speed. Both:
    pa, ba, xba, slg, xslg, woba, xwoba, k_percent, bb_percent.
    Exit velocity, launch angle, hard-hit and barrel rates are over batted
    balls in play.

    Args:
        player_type: "pitcher" (default) or "batter".
        season: Season year. Defaults to the most recent season.
        start_date: Optional first game date, YYYY-MM-DD (inclusive).
        end_date: Optional last game date, YYYY-MM-DD (inclusive), e.g.
            "2026-08-01" for "through August 1".
        game_type: "regular" (default) or "postseason".
        pitch_types: Optional comma-separated Statcast pitch codes to count,
            e.g. "FF,SI,FC" for fastballs (four-seam, sinker, cutter); SL
            slider, ST sweeper, CU curveball, KC knuckle curve, CH changeup,
            FS splitter. For batters, limits to pitches of those types seen.
        qualified: true keeps only players in MLB's qualified pool for the same
            dates (1 inning pitched or 3.1 plate appearances per team game).
        min_pitches: Optional minimum pitches matched per player.
        sort_by: Column to sort by, e.g. avg_velocity, avg_exit_velocity,
            xwoba. Default order is most pitches first.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Max players to return (default 25).
        fields: Optional comma-separated columns to keep. Always keeps
            player_id and player.
    """
    return wrap(
        _get_statcast_leaderboard(
            _params(
                player_type=player_type,
                season=season,
                start_date=start_date,
                end_date=end_date,
                game_type=game_type,
                pitch_types=pitch_types,
                qualified=qualified,
                min_pitches=min_pitches,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )
