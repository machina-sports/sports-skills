"""NHL data — scores, standings, rosters, schedules, game summaries, and more.

Wraps ESPN public endpoints. No API keys required. Zero config.
"""

from __future__ import annotations

from sports_skills._espn_base import espn_player_game_log
from sports_skills._espn_player import espn_player_status as _espn_player_status
from sports_skills._response import wrap
from sports_skills._schedule_strength import schedule_strength as _schedule_strength
from sports_skills._team_rankings import team_rankings as _team_rankings
from sports_skills.nhl._connector import SPORT_PATH as _SPORT_PATH
from sports_skills.nhl._connector import (
    get_futures as _get_futures,
)
from sports_skills.nhl._connector import (
    get_game_summary as _get_game_summary,
)
from sports_skills.nhl._connector import (
    get_injuries as _get_injuries,
)
from sports_skills.nhl._connector import (
    get_leaders as _get_leaders,
)
from sports_skills.nhl._connector import (
    get_news as _get_news,
)
from sports_skills.nhl._connector import (
    get_play_by_play as _get_play_by_play,
)
from sports_skills.nhl._connector import (
    get_player_stats as _get_player_stats,
)
from sports_skills.nhl._connector import (
    get_schedule as _get_schedule,
)
from sports_skills.nhl._connector import (
    get_scoreboard as _get_scoreboard,
)
from sports_skills.nhl._connector import (
    get_standings as _get_standings,
)
from sports_skills.nhl._connector import (
    get_team_roster as _get_team_roster,
)
from sports_skills.nhl._connector import (
    get_team_schedule as _get_team_schedule,
)
from sports_skills.nhl._connector import (
    get_team_stats as _get_team_stats,
)
from sports_skills.nhl._connector import (
    get_teams as _get_teams,
)
from sports_skills.nhl._connector import (
    get_transactions as _get_transactions,
)
from sports_skills.nhl._stats import (
    find_nhl_player as _find_nhl_player,
)
from sports_skills.nhl._stats import (
    get_nhlstats_boxscore as _get_nhlstats_boxscore,
)
from sports_skills.nhl._stats import (
    get_nhlstats_leaders as _get_nhlstats_leaders,
)
from sports_skills.nhl._stats import (
    get_nhlstats_play_by_play as _get_nhlstats_play_by_play,
)
from sports_skills.nhl._stats import (
    get_nhlstats_player_game_log as _get_nhlstats_player_game_log,
)
from sports_skills.nhl._stats import (
    get_nhlstats_player_stats as _get_nhlstats_player_stats,
)
from sports_skills.nhl._stats import (
    get_nhlstats_schedule as _get_nhlstats_schedule,
)
from sports_skills.nhl._stats import (
    get_nhlstats_shot_attempts as _get_nhlstats_shot_attempts,
)
from sports_skills.nhl._stats import (
    get_nhlstats_skater_report as _get_nhlstats_skater_report,
)
from sports_skills.nhl._stats import (
    get_nhlstats_standings as _get_nhlstats_standings,
)
from sports_skills.nhl._stats import (
    get_nhlstats_team_report as _get_nhlstats_team_report,
)


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_scoreboard(*, date: str | None = None) -> dict:
    """Get live/recent NHL scores. Its best_of_day has the most goals, assists, points and saves of the whole day, the biggest win and the closest game.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
    """
    return wrap(_get_scoreboard(_params(date=date)))


def get_standings(*, season: int | None = None) -> dict:
    """Get NHL standings by conference and division, and who has clinched or been eliminated.

    Args:
        season: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
    """
    return wrap(_get_standings(_params(season=season)))


def get_schedule_strength(*, conference: str | None = None) -> dict:
    """Rank every NHL team's remaining schedule in one call: hardest, easiest, most or fewest back-to-backs left.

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
    """Get all 32 NHL teams."""
    return wrap(_get_teams(_params()))


def get_team_roster(*, team_id: str) -> dict:
    """Get full roster for an NHL team.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Bruins").
    """
    return wrap(_get_team_roster(_params(team_id=team_id)))


def get_team_schedule(*, team_id: str, season: int | None = None, season_type: str | None = None) -> dict:
    """Get schedule for a specific NHL team, by name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Bruins").
        season: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
        season_type: "regular", "postseason" (alias "playoffs"), "preseason", or "all"
            (regular + postseason). Omitted, ESPN's default is returned: the regular season,
            also for a season whose playoffs are over.
    """
    return wrap(_get_team_schedule(_params(team_id=team_id, season=season, season_type=season_type)))


def get_game_summary(*, event_id: str) -> dict:
    """Get detailed game summary with top players, box score and scoring plays.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_game_summary(_params(event_id=event_id)))


def get_leaders(*, season: int | None = None, limit: int | None = None) -> dict:
    """Get NHL statistical leaders (goals, assists, points, etc.).

    Args:
        season: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
        limit: Leaders per category. Defaults to 10.
    """
    return wrap(_get_leaders(_params(season=season, limit=limit)))


def get_news(*, team_id: str | None = None, limit: int | None = None) -> dict:
    """Get NHL news articles.

    Args:
        team_id: Optional team (ESPN ID, abbreviation or name) to filter news by team.
        limit: Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two.
    """
    return wrap(_get_news(_params(team_id=team_id, limit=limit)))


def get_schedule(*, date: str | None = None, season: int | None = None) -> dict:
    """Get NHL schedule.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
        season: Not a filter (ESPN's scoreboard has none); without a date it returns an error.
            Use get_team_schedule(team_id, season) for a season.
    """
    return wrap(_get_schedule(_params(date=date, season=season)))


def get_play_by_play(*, event_id: str) -> dict:
    """Get full play-by-play log for an NHL game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_play_by_play(_params(event_id=event_id)))


def get_injuries() -> dict:
    """Get current NHL injury report for all teams."""
    return wrap(_get_injuries(_params()))


def get_transactions(*, limit: int | None = None) -> dict:
    """Get recent NHL transactions (trades, signings, releases).

    Args:
        limit: Max number of transactions. Defaults to 50.
    """
    return wrap(_get_transactions(_params(limit=limit)))


def get_futures(*, limit: int | None = None, season_year: int | None = None) -> dict:
    """Get NHL futures odds (Stanley Cup winner, Hart Trophy, etc.).

    Args:
        limit: Max entries per futures market. Defaults to 10.
        season_year: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
    """
    return wrap(_get_futures(_params(limit=limit, season_year=season_year)))


def get_team_stats(
    *, team_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get NHL team season statistics, main numbers first, and who leads the team in points, goals and assists this season, by team name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Bruins").
        season_year: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
        season_type: 2 = regular season (default), 3 = postseason.
    """
    return wrap(
        _get_team_stats(
            _params(team_id=team_id, season_year=season_year, season_type=season_type)
        )
    )


def get_player_status(*, player_name: str, timezone: str | None = None) -> dict:
    """Find which team an NHL player is on now, with their season stats, latest game, next game and injury listing.

    Call this first for any question about one player ("is he playing tonight?", "how did he
    do?", "what team is he on?"): players change teams, so never assume the team. ``summary``
    says it in words. ``last_game`` has the player's stat line when they played in it, and
    ``next_game`` can be a game in progress, with the numbers so far. ``season_stats`` has the season's totals and
    the career's, so a question about those needs no other lookup.
    One player only: a team's injuries are in ``get_injuries``.

    Args:
        player_name: Player name, full or partial (e.g. "Connor McDavid").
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
        season: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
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
    """Every NHL team ranked by one stat in the current season (best team at it, worst, a team's league rank): goals, goals_allowed, shots, shots_allowed, shot_share, power_play, penalty_kill, shooting_pct, save_pct, shutouts, penalty_minutes. For faceoffs, use get_team_stats (one team) or get_nhlstats_leaders with category "faceoffLeaders" (players).

    Args:
        stat: One of the stats above, e.g. "power_play".
    """
    return wrap(_team_rankings(_SPORT_PATH, _params(stat=stat)))


def get_player_stats(
    *, player_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get NHL player season statistics.

    Args:
        player_id: ESPN athlete ID.
        season_year: The year the season ends: 2027 means the 2026-27 season. Omit it for the
            current season; set it only when a past season is asked for.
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
# NHL API backend (api-web.nhle.com) — analytics layer
# ============================================================


def find_nhl_player(*, name: str) -> dict:
    """Search the NHL's player registry by name.

    Returns NHL player ids, which the other get_nhlstats_* functions take as
    ``player_id``. These are NHL ids, unrelated to ESPN athlete ids. ASCII
    queries match accented names ("stutzle" finds "Tim Stützle").

    Args:
        name: Full or partial player name (e.g. "McDavid", "Auston Matthews").
    """
    return wrap(_find_nhl_player(_params(name=name)))


def get_nhlstats_schedule(
    *,
    date: str | None = None,
    season: int | str | None = None,
    team: str | None = None,
) -> dict:
    """Get NHL games via the NHL API, keyed by NHL game ids.

    The 10-digit game id each row carries is what the other get_nhlstats_*
    functions take. Team season schedules reach back to the Original Six era.
    Rows carry both NHL and ESPN team abbreviations; join to the ESPN functions
    on (game_date, teams) — the two id systems are unrelated.

    Args:
        date: A single day, YYYY-MM-DD. Defaults to today when no team is given.
        season: Season starting year (e.g. 2024) or NHL form ("20242025").
            Used with team.
        team: Team abbreviation for a full season schedule. ESPN spellings
            ("LA", "NJ", "SJ", "TB", "UTAH") are translated to the NHL's.
    """
    return wrap(_get_nhlstats_schedule(_params(date=date, season=season, team=team)))


def get_nhlstats_player_stats(
    *, player_id: str | None = None, player: str | None = None
) -> dict:
    """Get a player's career, season by season, via the NHL API.

    Rows cover every league the player appeared in (each labelled with
    ``league``), plus NHL career regular-season totals.

    Args:
        player_id: NHL player id (e.g. "8478402"). Find it with find_nhl_player.
        player: Player name to resolve instead of player_id. Must match exactly
            one player; ambiguous names return the candidates.
    """
    return wrap(_get_nhlstats_player_stats(_params(player_id=player_id, player=player)))


def get_nhlstats_player_game_log(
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
    """Get a player's game-by-game log for one season via the NHL API.

    One row per game, oldest first: game_id, game_date, opponent, home_away,
    result ("W"/"L"), decided_by ("REG"/"OT"/"SO"), team_score and
    opponent_score (from the team's schedule), and the game's stat line in
    stats (skaters: goals, assists, points, shots, toi, ...; goalies:
    decision, shotsAgainst, savePctg, ...).

    Args:
        player_id: NHL player id (e.g. "8478402"). Find it with find_nhl_player.
        player: Player name to resolve instead of player_id. Must match exactly
            one player; ambiguous names return the candidates.
        season: Season starting year (e.g. 2025) or NHL form ("20252026").
            Defaults to the current season.
        season_type: "regular" (default) or "playoffs".
        sort_by: Optional column to sort rows by, e.g. points (stat keys are
            addressable directly). Numeric-aware; missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "result,goals,assists".
            Always keeps game_id, game_date, team_abbreviation, opponent. Unknown names return the valid columns.
    """
    return wrap(
        _get_nhlstats_player_game_log(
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


def get_nhlstats_play_by_play(*, game_id: str, limit: int | None = None) -> dict:
    """Get play-by-play with on-ice coordinates via the NHL API.

    Every event carries x/y rink coordinates, zone, and shot type — data the
    ESPN-backed get_play_by_play does not carry. Covers completed games from
    past seasons.

    Args:
        game_id: 10-digit NHL game id from get_nhlstats_schedule
            (e.g. "2023030417"). Not an ESPN event id.
        limit: Maximum plays to return; truncation is flagged in the response.
    """
    return wrap(_get_nhlstats_play_by_play(_params(game_id=game_id, limit=limit)))


def get_nhlstats_boxscore(*, game_id: str) -> dict:
    """Get the full box score (skaters + goalies per team) via the NHL API.

    Args:
        game_id: 10-digit NHL game id from get_nhlstats_schedule
            (e.g. "2023030417"). Not an ESPN event id.
    """
    return wrap(_get_nhlstats_boxscore(_params(game_id=game_id)))


def get_nhlstats_shot_attempts(
    *, team: str, games: int | None = None, season: int | str | None = None, season_type: str | None = None
) -> dict:
    """One NHL team's shot attempts for and against, and its share: Corsi (5v5 and all situations) and Fenwick (5v5).

    Counted from the NHL's play-by-play, about half a second a game. Older games whose play-by-play
    does not record every shot attempt are an error, not numbers.

    Args:
        team: Team name or abbreviation, e.g. "SJS".
        games: How many of its latest finished games to count (default 10; 82 for a whole season).
        season: Season starting year (e.g. 2026 for 2026-27) or NHL form ("20262027"). Defaults to the current season.
        season_type: "regular" (default) or "playoffs".
    """
    return wrap(_get_nhlstats_shot_attempts(_params(team=team, games=games, season=season, season_type=season_type)))


def get_nhlstats_standings(*, date: str | None = None) -> dict:
    """Get NHL standings via the NHL API, current or for any historical date.

    Args:
        date: Standings as of this day, YYYY-MM-DD (reaches back to 1917).
            Defaults to now.
    """
    return wrap(_get_nhlstats_standings(_params(date=date)))


def get_nhlstats_leaders(
    *,
    category: str | None = None,
    position: str | None = None,
    season: int | str | None = None,
    season_type: str | None = None,
    limit: int | None = None,
) -> dict:
    """Get skater or goalie leaders via the NHL API.

    Args:
        category: Skater: "goals", "assists", "points" (default), "plusMinus",
            "penaltyMins", "toi", "faceoffLeaders". Goalie: "wins" (default),
            "shutouts", "savePctg", "goalsAgainstAverage".
        position: "skater" (default) or "goalie".
        season: Season starting year (e.g. 2024) or NHL form ("20242025").
            Defaults to the current leaders.
        season_type: "regular" (default) or "playoffs". Used with season.
        limit: Max leaders to return (default 10).
    """
    return wrap(
        _get_nhlstats_leaders(
            _params(
                category=category,
                position=position,
                season=season,
                season_type=season_type,
                limit=limit,
            )
        )
    )


def get_nhlstats_skater_report(
    *,
    report: str | None = None,
    season: int | str | None = None,
    season_type: str | None = None,
    sort: str | None = None,
    direction: str | None = None,
    min_games: int | None = None,
    position: str | None = None,
    team: str | None = None,
    limit: int | None = None,
) -> dict:
    """League-wide skater table from the NHL stats site (5v5, Corsi/Fenwick, per-60, hits, takeaways).

    The site refuses these requests since December 2026.

    Args:
        report: "summary" (default; points, goals, shooting), "realtime" (hits, takeaways, giveaways, per 60), "percentages" (5v5 SAT/USAT %, zone starts), "scoringRates" (5v5 points, goals, per 60), "puckPossessions", "timeonice", "faceoffpercentages", "penalties".
        season: Season starting year (e.g. 2025 for 2025-26) or NHL form ("20252026"). Defaults to the current season.
        season_type: "regular" (default) or "playoffs".
        sort: Column to rank by, e.g. "pointsPer605v5", "satPercentage", "takeawaysPer60" (default depends on the report).
        direction: "desc" (default) or "asc".
        min_games: Only skaters with at least this many games played, e.g. 60.
        position: "F" (forwards), "D", "C", "L" or "R".
        team: Team abbreviation or name, e.g. "CAR" (players traded mid-season are listed under all their clubs and do not match one).
        limit: Rows to return, ranked by sort (default 25, max 1000).
    """
    return wrap(
        _get_nhlstats_skater_report(
            _params(
                report=report,
                season=season,
                season_type=season_type,
                sort=sort,
                direction=direction,
                min_games=min_games,
                position=position,
                team=team,
                limit=limit,
            )
        )
    )


def get_nhlstats_team_report(
    *,
    report: str | None = None,
    season: int | str | None = None,
    season_type: str | None = None,
    sort: str | None = None,
    direction: str | None = None,
    limit: int | None = None,
) -> dict:
    """League-wide team table from the NHL stats site (5v5 shot-attempt shares, shooting, special teams).

    The site refuses these requests since December 2026; get_team_rankings has shots, shot share and special teams, and get_nhlstats_shot_attempts one team's Corsi and Fenwick.

    Args:
        report: "summary" (default), "percentages" (5v5 SAT % = Corsi, USAT % = Fenwick, zone starts), "summaryshooting" (shot attempts for and against), "realtime", "faceoffpercentages", "penalties", "powerplay", "penaltykill".
        season: Season starting year (e.g. 2025 for 2025-26) or NHL form ("20252026"). Defaults to the current season.
        season_type: "regular" (default) or "playoffs".
        sort: Column to rank by, e.g. "satPct", "usatPct" (default depends on the report).
        direction: "desc" (default) or "asc".
        limit: Rows to return, ranked by sort (default 25, max 1000).
    """
    return wrap(
        _get_nhlstats_team_report(
            _params(
                report=report,
                season=season,
                season_type=season_type,
                sort=sort,
                direction=direction,
                limit=limit,
            )
        )
    )
