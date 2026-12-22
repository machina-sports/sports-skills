"""Football data — standings, schedules, match stats, xG, transfers, and more.

Wraps ESPN, Understat, FPL, Transfermarkt, and openfootball.
No API keys required. Zero config.
"""

from __future__ import annotations

from sports_skills._response import wrap
from sports_skills.football._connector import (
    get_competition_seasons as _get_competition_seasons,
)
from sports_skills.football._connector import (
    get_competitions as _get_competitions,
)
from sports_skills.football._connector import (
    get_current_season as _get_current_season,
)
from sports_skills.football._connector import (
    get_daily_schedule as _get_daily_schedule,
)
from sports_skills.football._connector import (
    get_event_lineups as _get_event_lineups,
)
from sports_skills.football._connector import (
    get_event_players_statistics as _get_event_players_statistics,
)
from sports_skills.football._connector import (
    get_event_statistics as _get_event_statistics,
)
from sports_skills.football._connector import (
    get_event_summary as _get_event_summary,
)
from sports_skills.football._connector import (
    get_event_timeline as _get_event_timeline,
)
from sports_skills.football._connector import (
    get_event_xg as _get_event_xg,
)
from sports_skills.football._connector import (
    get_head_to_head as _get_head_to_head,
)
from sports_skills.football._connector import (
    get_match_forecast as _get_match_forecast,
)
from sports_skills.football._connector import (
    get_missing_players as _get_missing_players,
)
from sports_skills.football._connector import (
    get_player_game_log as _get_player_game_log,
)
from sports_skills.football._connector import (
    get_player_profile as _get_player_profile,
)
from sports_skills.football._connector import (
    get_player_season_stats as _get_player_season_stats,
)
from sports_skills.football._connector import (
    get_season_leaders as _get_season_leaders,
)
from sports_skills.football._connector import (
    get_season_schedule as _get_season_schedule,
)
from sports_skills.football._connector import (
    get_season_standings as _get_season_standings,
)
from sports_skills.football._connector import (
    get_season_teams as _get_season_teams,
)
from sports_skills.football._connector import (
    get_season_transfers as _get_season_transfers,
)
from sports_skills.football._connector import (
    get_team_profile as _get_team_profile,
)
from sports_skills.football._connector import (
    get_team_schedule as _get_team_schedule,
)
from sports_skills.football._connector import (
    get_team_strength as _get_team_strength,
)
from sports_skills.football._connector import (
    search_player as _search_player,
)
from sports_skills.football._connector import (
    search_team as _search_team,
)
from sports_skills.football._player_status import get_player_status as _get_player_status


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_current_season(*, competition_id: str) -> dict:
    """Detect current season for a competition.

    Args:
        competition_id: Competition slug from get_competitions() (e.g. "premier-league", "la-liga").
    """
    return wrap(_get_current_season(_params(competition_id=competition_id)))


def get_competitions() -> dict:
    """List available competitions: id, name, country and type. Instant, no request.

    For a competition's current season call get_current_season(competition_id);
    for all of its seasons, get_competition_seasons(competition_id).
    """
    return wrap(_get_competitions(_params()))


def get_competition_seasons(*, competition_id: str) -> dict:
    """Get available seasons for a competition.

    Args:
        competition_id: Competition slug from get_competitions() (e.g. "premier-league", "la-liga").
    """
    return wrap(_get_competition_seasons(_params(competition_id=competition_id)))


def get_season_schedule(*, season_id: str) -> dict:
    """Get full season match schedule.

    Args:
        season_id: Season ID in "{competition}-{year}" form (e.g. "premier-league-2025"), from get_competition_seasons().
    """
    return wrap(_get_season_schedule(_params(season_id=season_id)))


def get_season_standings(*, season_id: str) -> dict:
    """Get league table for a season.

    Args:
        season_id: Season ID in "{competition}-{year}" form (e.g. "premier-league-2025"), from get_competition_seasons().
    """
    return wrap(_get_season_standings(_params(season_id=season_id)))


def get_season_leaders(*, season_id: str) -> dict:
    """Get a season's top scorers, for any competition and past seasons.

    `leaders` is sorted by goals; each row has the player, team, goals, assists
    and played_matches. The Premier League season in progress comes from FPL
    (`source: "fpl"`, top 30); every other league and season comes from ESPN
    (`source: "espn"`, top 50, plus `assist_leaders` sorted by assists). Player
    and team ids belong to the source that returned them.

    Args:
        season_id: Season ID in "{competition}-{year}" form (e.g. "premier-league-2025"), from get_competition_seasons().
    """
    return wrap(_get_season_leaders(_params(season_id=season_id)))


def get_season_teams(*, season_id: str) -> dict:
    """Get teams in a season.

    Args:
        season_id: Season ID in "{competition}-{year}" form (e.g. "premier-league-2025"), from get_competition_seasons().
    """
    return wrap(_get_season_teams(_params(season_id=season_id)))


def get_player_status(*, player_name: str, timezone: str | None = None) -> dict:
    """Answer any question about one soccer player in one call: club, goals and assists, last match, next match, injury.

    Call this first for "how many goals does he have?", "did he play?", "is he injured?" or "when does
    he play next?", instead of search_player and three more lookups. ``summary`` says it in words.
    ``last_game`` is the club's latest match, with the player's own numbers when they played in it;
    otherwise ``last_played`` is the player's latest match, for club or country. ``season_stats.for_team``
    adds up every competition for the club this season (not for Brazilian clubs, whose cups ESPN covers in part). Injuries are listed for Premier League players
    only: when ``injury_checked`` is false, nothing says whether the player is fit. ``unavailable`` names
    every source that could not be read; what it would have said is left out, never told as an absence.
    When ESPN's pages disagree on the club, ``team`` is null and ``club_conflict`` names both;
    when the season that would settle it could not be read, ``club_unconfirmed`` names both instead.

    Args:
        player_name: Player name, full or as on the shirt (e.g. "Erling Haaland", "Vinicius Junior").
        timezone: IANA zone for the days and times (default "America/New_York").
    """
    return wrap(_get_player_status(_params(player_name=player_name, timezone=timezone)))


def search_player(*, query: str) -> dict:
    """Search for a football player by name.

    Returns Transfermarkt and ESPN IDs for use with get_player_profile.

    Args:
        query: Player name to search for (e.g. "Hugo Souza", "Salah").
    """
    return wrap(_search_player(_params(query=query)))


def search_team(*, query: str, competition_id: str | None = None) -> dict:
    """Search for a team by name across all leagues.

    Args:
        query: Team name to search for (e.g. "Arsenal", "Real Madrid").
        competition_id: Competition slug from get_competitions() (e.g. "premier-league", "la-liga"). Optional — narrows the search.
    """
    return wrap(_search_team(_params(query=query, competition_id=competition_id)))


def get_team_profile(*, team_id: str, league_slug: str | None = None) -> dict:
    """Get team profile with squad/roster.

    Args:
        team_id: ESPN team ID (numeric string), from search_team().
        league_slug: ESPN league slug (e.g. "eng.1", "esp.1"); narrows the lookup to one league.
    """
    return wrap(_get_team_profile(_params(team_id=team_id, league_slug=league_slug)))


def get_daily_schedule(*, date: str | None = None) -> dict:
    """Get all matches for a specific date across all leagues.

    ``competitions_without_a_match`` names the covered competitions that were read and have no
    match on that date. A competition in neither place is not covered.

    Args:
        date: Date string in YYYY-MM-DD format. Defaults to today.
    """
    return wrap(_get_daily_schedule(_params(date=date)))


def get_event_summary(*, event_id: str) -> dict:
    """Get match summary with basic info and scores.

    Args:
        event_id: ESPN match/event ID (numeric string), from schedules or get_daily_schedule().
    """
    return wrap(_get_event_summary(_params(event_id=event_id)))


def get_event_lineups(*, event_id: str) -> dict:
    """Get match lineups.

    Args:
        event_id: ESPN match/event ID (numeric string), from schedules or get_daily_schedule().
    """
    return wrap(_get_event_lineups(_params(event_id=event_id)))


def get_event_statistics(*, event_id: str) -> dict:
    """Get match team statistics.

    Args:
        event_id: ESPN match/event ID (numeric string), from schedules or get_daily_schedule().
    """
    return wrap(_get_event_statistics(_params(event_id=event_id)))


def get_event_timeline(*, event_id: str) -> dict:
    """Get match timeline/key events.

    Args:
        event_id: ESPN match/event ID (numeric string), from schedules or get_daily_schedule().
    """
    return wrap(_get_event_timeline(_params(event_id=event_id)))


def get_team_schedule(
    *,
    team_id: str,
    league_slug: str | None = None,
    season_year: str | None = None,
    competition_id: str | None = None,
) -> dict:
    """Get a team's results and fixtures, with its ``last_game`` and ``next_game``, from its id or its name ("Flamengo"); no search needed first.

    ``name_note`` says how a shared or short name was read, and what else it can mean (the
    men's side is taken over a women's side of the same name). Within a competition, a name
    that is not exact is the one team there that carries every word of it, or else whose own
    name lies inside it with no "Women", "Ladies", "II" or "U21" left over ("Juventus Turin";
    "and", "of", "de" and gender words in a women's competition are not counted), so
    "Arsenal Women" in the Premier League is no team.
    A name that fits several teams, such as "Inter", or that teams in two covered
    competitions share ("Santos"), is an error that lists the candidates (name, id, league); pass
    one's id as ``team_id``.

    Covers every competition, cups and friendlies included. Name a competition
    only when the question is about that competition.

    Args:
        team_id: The club or national team's full name (e.g. "Flamengo", "Tottenham"), or its ESPN team ID.
        league_slug: ESPN league slug (e.g. "eng.1", "esp.1"); narrows the lookup to one league.
        season_year: Only for an earlier season, as a 4-digit year (e.g. "2025"). NOT a season/league slug.
        competition_id: Competition slug from get_competitions() (e.g. "premier-league", "la-liga"). Optional — filters the schedule to one competition.
    """
    return wrap(
        _get_team_schedule(
            _params(
                team_id=team_id,
                league_slug=league_slug,
                season_year=season_year,
                competition_id=competition_id,
            )
        )
    )


def get_head_to_head(
    *,
    team_id: str,
    team_id_2: str,
    league_slug: str | None = None,
    max_seasons: int | None = None,
) -> dict:
    """Get head-to-head history between two teams (via football-data.co.uk).

    Covers European domestic leagues only (Premier League, Championship, La Liga,
    Serie A, Serie B, Bundesliga, Ligue 1, Eredivisie, Primeira Liga, Scottish Premiership,
    Belgian Pro League, Turkish Super Lig). Returns per-meeting results plus an
    aggregated win/draw/goal summary.

    Args:
        team_id: ESPN team ID of the first team (numeric string), from search_team().
        team_id_2: ESPN team ID of the second team (numeric string).
        league_slug: Optional league hint (e.g. "premier-league"); inferred from the
            teams when omitted.
        max_seasons: How many recent seasons to search (default 10, max 34).
    """
    return wrap(
        _get_head_to_head(
            _params(
                team_id=team_id,
                team_id_2=team_id_2,
                league_slug=league_slug,
                max_seasons=max_seasons,
            )
        )
    )


def get_team_strength(
    *,
    team_id: str,
    team_id_2: str | None = None,
    date: str | None = None,
    league_slug: str | None = None,
    max_seasons: int | None = None,
) -> dict:
    """Get a team's ClubElo strength rating, or compare two teams' Elo.

    Free ClubElo data (European clubs only) — a strength / fixture-difficulty
    control, not an official result. Returns each team's Elo rating, rank,
    country, and tier; with two teams, also the Elo difference and favorite.
    Teams that cannot be confidently matched to ClubElo are reported, not guessed.

    Args:
        team_id: ESPN team ID (numeric string), from search_team().
        team_id_2: Optional second team ESPN ID — returns an Elo comparison.
        date: Optional YYYY-MM-DD snapshot date (default today) for historical Elo.
        league_slug: Optional league hint; inferred from the teams when omitted.
        max_seasons: Optional seasons of history for the local-Elo fallback used
            when ClubElo is unreachable (default 10, max 34). Ignored while
            ClubElo is reachable.
    """
    return wrap(
        _get_team_strength(
            _params(
                team_id=team_id,
                team_id_2=team_id_2,
                date=date,
                league_slug=league_slug,
                max_seasons=max_seasons,
            )
        )
    )


def get_match_forecast(
    *,
    team_id: str,
    team_id_2: str | None = None,
    league_slug: str | None = None,
) -> dict:
    """Get ClubElo win/draw/loss + scoreline forecasts for a team's upcoming fixtures.

    Free ClubElo forecast (European clubs only). ClubElo only forecasts about a week
    ahead, so this is empty between matchdays or in the off-season. Each fixture
    includes win/draw/loss probabilities (from the team's perspective) and the most
    likely scorelines.

    Args:
        team_id: ESPN team ID (numeric string), from search_team().
        team_id_2: Optional opponent ESPN ID — filters to fixtures against that team.
        league_slug: Optional league hint; inferred from the team when omitted.
    """
    return wrap(
        _get_match_forecast(
            _params(team_id=team_id, team_id_2=team_id_2, league_slug=league_slug)
        )
    )


def get_event_xg(*, event_id: str) -> dict:
    """Get expected goals (xG) data from Understat.

    Args:
        event_id: ESPN match/event ID (numeric string), from schedules or get_daily_schedule().
    """
    return wrap(_get_event_xg(_params(event_id=event_id)))


def get_event_players_statistics(*, event_id: str) -> dict:
    """Get player-level match statistics.

    Args:
        event_id: ESPN match/event ID (numeric string), from schedules or get_daily_schedule().
    """
    return wrap(_get_event_players_statistics(_params(event_id=event_id)))


def get_missing_players(*, season_id: str) -> dict:
    """Get injured/missing/doubtful players (PL only via FPL).

    Args:
        season_id: Season ID in "{competition}-{year}" form (e.g. "premier-league-2025"), from get_competition_seasons(). Premier League seasons only.
    """
    return wrap(_get_missing_players(_params(season_id=season_id)))


def get_season_transfers(
    *, season_id: str, tm_player_ids: list[str] | None = None
) -> dict:
    """Get season transfers via Transfermarkt.

    Args:
        season_id: Season ID in "{competition}-{year}" form (e.g. "premier-league-2025"), from get_competition_seasons().
        tm_player_ids: Optional comma-separated Transfermarkt player IDs to filter by.
    """
    return wrap(
        _get_season_transfers(_params(season_id=season_id, tm_player_ids=tm_player_ids))
    )


def get_player_profile(
    *, player_id: str | None = None, fpl_id: str | None = None, tm_player_id: str | None = None
) -> dict:
    """Get player profile. At least one ID required.

    Args:
        player_id: ESPN athlete ID (any league).
        fpl_id: FPL player ID (Premier League players only).
        tm_player_id: Transfermarkt player ID (any league).
    """
    return wrap(
        _get_player_profile(_params(player_id=player_id, fpl_id=fpl_id, tm_player_id=tm_player_id))
    )


def get_player_season_stats(*, player_id: str, league_slug: str | None = None) -> dict:
    """Get a player's season totals and recent matches via ESPN.

    season_totals: this season's totals per competition (competition, league
    code, starts, goals, assists, shots, shots on target, fouls, offsides,
    cards) from ESPN's overview, and all_competitions, their sum (national-team
    competitions count when ESPN lists them). league_totals: the requested
    league's current season from ESPN's core statistics (appearances, starts,
    subIns, subOuts, minutes, goals, assists, shots, passes, cards...); null
    with a warning when ESPN has none. matches: ESPN's last ~5 matches across
    competitions, each with game_date, competition, opponent, opponent_name,
    home_away, result, score and per-match stats (appearances, goals,
    assists...).

    Args:
        player_id: ESPN athlete ID.
        league_slug: sports-skills league slug (e.g. "serie-a-brazil",
            "premier-league") or ESPN's own code ("bra.1", "eng.1").
            Omit it for the player's own domestic league.
    """
    return wrap(_get_player_season_stats(_params(player_id=player_id, league_slug=league_slug)))


def get_player_game_log(
    *,
    player_id: str,
    league_slug: str,
    season: int | None = None,
    season_type: str | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get one player's matches in one league and season via ESPN.

    One row per match, oldest first: game_id, game_date, team_abbreviation,
    opponent (abbreviation), opponent_id, opponent_name, home_away, result
    ("W"/"D"/"L"), team_score and opponent_score (the player's side first),
    season_type, note, competition, the match's stat line in stats, keyed by
    ESPN's stat names (totalGoals, goalAssists, totalShots, shotsOnTarget, ...),
    and empty_stat_line: every stat is 0, which is how ESPN lists a match the
    player sat out on the bench. ESPN splits a soccer season between its log
    without a season and season=N (a Brazilian player's Serie A and
    Libertadores), so both are read, merged, and only the named league's
    matches kept. For season and per-competition totals use
    get_player_season_stats.

    Args:
        player_id: ESPN athlete ID.
        league_slug: Required. sports-skills league slug ("premier-league") or
            ESPN's code ("usa.1", "usa.nwsl", "eng.w.1"). No default league.
        season: Season year as ESPN files it (2026 for MLS 2026). Defaults to the
            season ESPN names for the player in that league.
        season_type: "regular" (default), "postseason" (playoffs), "preseason" or
            "all". A cup inside a league's log (e.g. NWSL Challenge Cup) is only
            in "all".
        sort_by: Optional column to sort rows by, e.g. game_date or a stat key.
            Numeric-aware; missing values sort last.
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max rows to return, applied after sort_by.
        fields: Optional comma-separated columns to keep, e.g. "result,totalGoals".
            Always keeps game_id, game_date, team_abbreviation, opponent. Unknown names return the valid columns.
    """
    return wrap(
        _get_player_game_log(
            _params(
                player_id=player_id,
                league_slug=league_slug,
                season=season,
                season_type=season_type,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )
