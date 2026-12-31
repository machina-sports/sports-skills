"""College Football (CFB) data — scores, standings, rosters, schedules, rankings, and more.

Wraps ESPN public endpoints. No API keys required. Zero config.
"""

from __future__ import annotations

from sports_skills._game_part import game_part as _game_part
from sports_skills._ncaa import (
    fetch_boxscore as _fetch_ncaa_boxscore,
)
from sports_skills._ncaa import (
    fetch_game_info as _fetch_ncaa_game_info,
)
from sports_skills._ncaa import (
    fetch_play_by_play as _fetch_ncaa_play_by_play,
)
from sports_skills._ncaa import (
    fetch_schedule as _fetch_ncaa_schedule,
)
from sports_skills._ncaa import (
    fetch_schools as _fetch_ncaa_schools,
)
from sports_skills._ncaa import (
    fetch_scoreboard as _fetch_ncaa_scoreboard,
)
from sports_skills._ncaa import (
    fetch_scoring_summary as _fetch_ncaa_scoring_summary,
)
from sports_skills._ncaa import (
    guard as _ncaa_guard,
)
from sports_skills._response import wrap
from sports_skills.cfb._connector import SPORT_PATH as _SPORT_PATH
from sports_skills.cfb._connector import (
    get_futures as _get_futures,
)
from sports_skills.cfb._connector import (
    get_game_summary as _get_game_summary,
)
from sports_skills.cfb._connector import (
    get_injuries as _get_injuries,
)
from sports_skills.cfb._connector import (
    get_leaders as _get_leaders,
)
from sports_skills.cfb._connector import (
    get_news as _get_news,
)
from sports_skills.cfb._connector import (
    get_play_by_play as _get_play_by_play,
)
from sports_skills.cfb._connector import (
    get_player_game_log as _get_player_game_log,
)
from sports_skills.cfb._connector import (
    get_player_stats as _get_player_stats,
)
from sports_skills.cfb._connector import (
    get_rankings as _get_rankings,
)
from sports_skills.cfb._connector import (
    get_schedule as _get_schedule,
)
from sports_skills.cfb._connector import (
    get_scoreboard as _get_scoreboard,
)
from sports_skills.cfb._connector import (
    get_standings as _get_standings,
)
from sports_skills.cfb._connector import (
    get_team_roster as _get_team_roster,
)
from sports_skills.cfb._connector import (
    get_team_schedule as _get_team_schedule,
)
from sports_skills.cfb._connector import (
    get_team_stats as _get_team_stats,
)
from sports_skills.cfb._connector import (
    get_teams as _get_teams,
)
from sports_skills.cfb._connector import (
    get_win_probability as _get_win_probability,
)


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_scoreboard(*, date: str | None = None, week: int | None = None, group: int | None = None, limit: int | None = None) -> dict:
    """Get live/recent college football scores.

    Args:
        date: Date in YYYY-MM-DD format. Defaults to today.
        week: CFB week number. Ignored with ``date``.
        group: Conference group ID to filter by.
        limit: Max number of events to return.
    """
    return wrap(_get_scoreboard(_params(date=date, week=week, group=group, limit=limit)))


def get_standings(*, season: int | None = None, group: int | None = None) -> dict:
    """Get college football standings by conference.

    Args:
        season: The year the season starts: 2026 means the 2026 season, its bowls and playoff in
            January 2027 included. Omit it for the current season.
        group: Conference ID to filter (e.g. 1=ACC, 4=Big 12, 5=Big Ten, 8=SEC, 9=Pac-12).
    """
    return wrap(_get_standings(_params(season=season, group=group)))


def get_teams() -> dict:
    """Get all FBS college football teams."""
    return wrap(_get_teams(_params()))


def get_team_roster(*, team_id: str) -> dict:
    """Get full roster for a college football team.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Alabama").
    """
    return wrap(_get_team_roster(_params(team_id=team_id)))


def get_team_schedule(*, team_id: str, season: int | None = None, season_type: str | None = None) -> dict:
    """Get schedule for a specific college football team, by name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Alabama").
        season: The year the season starts: 2026 means the 2026 season, its bowls and playoff in
            January 2027 included. Omit it for the current season.
        season_type: "regular", "postseason" (alias "playoffs"), "preseason", or "all"
            (regular + postseason). Omitted, ESPN's own choice is returned: the regular season,
            or the bowl and playoff games alone during the bowls.

    ``last_game`` and ``next_game`` are the season's, bowls included, also when ``events`` has
    the regular season only. ``other_team_games`` has what the school's basketball
    team plays today or played yesterday, if anything.
    """
    return wrap(_get_team_schedule(_params(team_id=team_id, season=season, season_type=season_type)))


def get_game_summary(*, event_id: str) -> dict:
    """Get detailed game summary with box score, points by player and scoring plays.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_game_summary(_params(event_id=event_id)))


def get_rankings(*, season: int | None = None, week: int | None = None) -> dict:
    """Get college football rankings (AP Top 25, Coaches Poll, CFP).

    Each poll carries its date, headline, week_label and season_type. A past
    season without a week returns that season's last poll, which is the
    postseason one; for the last regular-season poll pass
    week=regular_season_weeks from that response.

    Args:
        season: The year the season starts: 2026 means the 2026 season, its bowls and playoff in
            January 2027 included. Omit it for the current season.
        week: Regular-season week number for historical rankings.
    """
    return wrap(_get_rankings(_params(season=season, week=week)))


def get_news(*, team_id: str | None = None, limit: int | None = None) -> dict:
    """Get college football news articles.

    Args:
        team_id: Optional team (ESPN ID, abbreviation or name) to filter news by team.
        limit: Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two.
    """
    return wrap(_get_news(_params(team_id=team_id, limit=limit)))


def get_schedule(
    *, season: int | None = None, week: int | None = None, group: int | None = None, season_type: str | None = None
) -> dict:
    """Get college football schedule: a regular-season week, the bowls, or the College Football Playoff.

    Each game's ``event_note`` names its bowl and playoff round.

    Args:
        season: The year the season starts: 2026 means the 2026 season, its bowls and playoff in
            January 2027 included. Omit it for the current season.
        week: Regular-season week number.
        group: Conference group ID to filter by.
        season_type: "postseason" for every bowl and playoff game, "playoff" for the
            College Football Playoff only. No week needed.
    """
    return wrap(_get_schedule(_params(season=season, week=week, group=group, season_type=season_type)))


def get_game_part(
    *,
    team_id: str | None = None,
    event_id: str | None = None,
    period: int | None = None,
    last_minutes: int | None = None,
    player: str | None = None,
) -> dict:
    """What happened in one part of a college football game (a quarter or the last minutes), play by play: give the team for its latest or current game.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Alabama"), for the team's latest started game.
        event_id: ESPN event ID, for any other game.
        period: Which quarter (5 = 1st overtime).
        last_minutes: The last minutes of the game, or of ``period`` when both are given.
        player: Not available for football.
    """
    params = _params(team_id=team_id, event_id=event_id, period=period, last_minutes=last_minutes, player=player)
    return wrap(_game_part(_SPORT_PATH, params, _get_team_schedule))


def get_play_by_play(*, event_id: str) -> dict:
    """Get drive-by-drive play-by-play data for a college football game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_play_by_play(_params(event_id=event_id)))


def get_win_probability(*, event_id: str) -> dict:
    """Get win probability timeline for a college football game.

    Args:
        event_id: ESPN event ID.
    """
    return wrap(_get_win_probability(_params(event_id=event_id)))


def get_injuries() -> dict:
    """Get current college football injury report for all teams."""
    return wrap(_get_injuries(_params()))


def get_futures(*, limit: int | None = None, season_year: int | None = None) -> dict:
    """Get college football futures odds (national championship, Heisman, etc.).

    Args:
        limit: Max entries per futures market. Defaults to 10.
        season_year: The year the season starts: 2026 means the 2026 season, its bowls and playoff in
            January 2027 included. Omit it for the current season.
    """
    return wrap(_get_futures(_params(limit=limit, season_year=season_year)))


def get_team_stats(
    *, team_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get college football team season statistics, main numbers first, and who leads the team in points scored, passing, rushing and receiving yards this season, by team name, abbreviation or ESPN id.

    Args:
        team_id: ESPN team ID, abbreviation or name (e.g. "Alabama").
        season_year: The year the season starts: 2026 means the 2026 season, its bowls and playoff in
            January 2027 included. Omit it for the current season.
        season_type: 2 = regular season (default), 3 = postseason.
    """
    return wrap(
        _get_team_stats(
            _params(team_id=team_id, season_year=season_year, season_type=season_type)
        )
    )


def get_player_stats(
    *, player_id: str, season_year: int | None = None, season_type: int | None = None
) -> dict:
    """Get college football player season statistics.

    Args:
        player_id: ESPN athlete ID.
        season_year: The year the season starts: 2026 means the 2026 season, its bowls and playoff in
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


# ============================================================
# Official NCAA backend (sdataprod.ncaa.com + ncaa.com)
# ============================================================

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
    """Get a college football player's game-by-game log for one season via ESPN.

    One row per game, oldest first: game_id, game_date, team_abbreviation,
    opponent (abbreviation), opponent_id, opponent_name, home_away, result
    ("W"/"L"), team_score and opponent_score (the player's side first),
    season_type, note (e.g. a bowl or tournament round), and the game's stat
    line in stats, keyed by ESPN's stat names. The stat columns are the ones
    ESPN keeps for this player, so they differ by position.

    Args:
        player_id: ESPN athlete ID. Find it with get_team_roster.
        season: Season year (e.g. 2025 for the 2025 season). Defaults to the current season.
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


def _ncaa_call(fetch, *args, **kwargs):
    """Run one shared-NCAA fetcher through the agent-safe error guard."""
    return _ncaa_guard(lambda _rd: fetch(*args, **kwargs))({})


def _ncaa_scoreboard(sport, division, **kw):
    return _ncaa_call(_fetch_ncaa_scoreboard, sport, division, **kw)


def _ncaa_schedule(sport, division, **kw):
    return _ncaa_call(_fetch_ncaa_schedule, sport, division, **kw)


def _ncaa_game_info(game_id):
    return _ncaa_call(_fetch_ncaa_game_info, game_id)


def _ncaa_boxscore(sport, game_id):
    return _ncaa_call(_fetch_ncaa_boxscore, sport, game_id)


def _ncaa_play_by_play(sport, game_id, limit):
    return _ncaa_call(_fetch_ncaa_play_by_play, sport, game_id, limit)


def _ncaa_scoring_summary(game_id):
    return _ncaa_call(_fetch_ncaa_scoring_summary, game_id)


def _ncaa_schools(query):
    return _ncaa_call(_fetch_ncaa_schools, query)



def get_ncaa_scoreboard(*, week: int, division: str | None = None, season: int | None = None) -> dict:
    """Get the official NCAA scoreboard — including FCS, which ESPN barely covers.

    Rows carry NCAA game ids, which the other get_ncaa_* functions take. NCAA
    ids and ESPN event ids share nothing; join on game date plus team names.

    Args:
        week: Week number (1-20; 16+ are the playoff).
        division: "fbs" (default) or "fcs".
        season: Season starting year (e.g. 2024). Defaults to the current season.
    """
    return wrap(_ncaa_scoreboard("football", division, year=season, week=week))


def get_ncaa_schedule(*, division: str | None = None, season: int | None = None) -> dict:
    """Get which weeks have games, from the official NCAA schedule index.

    Args:
        division: "fbs" (default) or "fcs".
        season: Season starting year (e.g. 2024). Defaults to the current season.
    """
    return wrap(_ncaa_schedule("football", division, year=season))


def get_ncaa_game(*, game_id: str) -> dict:
    """Get official NCAA game information for one game.

    Args:
        game_id: NCAA game id from get_ncaa_scoreboard (e.g. "6306261").
            Not an ESPN event id.
    """
    return wrap(_ncaa_game_info(game_id))


def get_ncaa_boxscore(*, game_id: str) -> dict:
    """Get the official NCAA box score for one game.

    Args:
        game_id: NCAA game id from get_ncaa_scoreboard (e.g. "6306261").
            Not an ESPN event id.
    """
    return wrap(_ncaa_boxscore("football", game_id))


def get_ncaa_play_by_play(*, game_id: str, limit: int | None = None) -> dict:
    """Get official NCAA play-by-play with drive context for one game.

    Args:
        game_id: NCAA game id from get_ncaa_scoreboard (e.g. "6306261").
            Not an ESPN event id.
        limit: Maximum plays to return; truncation is flagged in the response.
    """
    return wrap(_ncaa_play_by_play("football", game_id, limit))


def get_ncaa_scoring_summary(*, game_id: str) -> dict:
    """Get the official NCAA scoring summary for one game.

    Args:
        game_id: NCAA game id from get_ncaa_scoreboard (e.g. "6306261").
            Not an ESPN event id.
    """
    return wrap(_ncaa_scoring_summary(game_id))


def get_ncaa_schools(*, query: str | None = None) -> dict:
    """Search the NCAA schools index (~1,200 schools, all divisions).

    Args:
        query: Optional name or slug filter (e.g. "michigan").
    """
    return wrap(_ncaa_schools(query))


def get_leaders(
    *,
    category: str | None = None,
    season: int | None = None,
    division: str | None = None,
    sort: str | None = None,
    season_type: str | None = None,
    limit: int | None = None,
) -> dict:
    """Season player leaders for a stat category, FBS only by default (passing, rushing, receiving).

    Args:
        category: "rushing" (default), "passing", or "receiving".
        season: Season year, e.g. 2025 for the 2025 season. Defaults to current.
        division: "fbs" (default) or "fcs". The plain ESPN leaders mix both divisions.
        sort: Stat to rank by, e.g. "rushingYards" (default for rushing), "passingYards", "receivingYards", "rushingTouchdowns", "yardsPerRushAttempt".
        season_type: "regular" (default; through conference championship week) or "postseason" (bowls and playoff).
        limit: Leaders to return (default 25, max 100).
    """
    return wrap(
        _get_leaders(
            _params(category=category, season=season, division=division, sort=sort, season_type=season_type, limit=limit)
        )
    )
