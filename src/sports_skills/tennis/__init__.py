"""Tennis data — ATP and WTA tournament scores, calendars, rankings, players, and news.

Wraps ESPN public endpoints, plus the public WTA API for WTA entry lists and
player match results (keyed by native WTA ids). No API keys required. Zero config.
"""

from __future__ import annotations

from sports_skills._response import wrap
from sports_skills.tennis._connector import (
    get_calendar as _get_calendar,
)
from sports_skills.tennis._connector import (
    get_news as _get_news,
)
from sports_skills.tennis._connector import (
    get_player_info as _get_player_info,
)
from sports_skills.tennis._connector import (
    get_rankings as _get_rankings,
)
from sports_skills.tennis._connector import (
    get_scoreboard as _get_scoreboard,
)
from sports_skills.tennis._season import (
    get_season_results as _get_season_results,
)
from sports_skills.tennis._wta import (
    get_wta_entry_list as _get_wta_entry_list,
)
from sports_skills.tennis._wta import (
    get_wta_player_results as _get_wta_player_results,
)


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_scoreboard(*, tour: str | None = None, date: str | None = None) -> dict:
    """Get active tournaments with matches for a tour.

    Args:
        tour: Tour name — "atp" or "wta". Omit to fetch both tours.
        date: Date in YYYY-MM-DD format. Defaults to today.
    """
    return wrap(_get_scoreboard(_params(tour=tour, date=date)))


def get_calendar(*, tour: str, year: int | None = None) -> dict:
    """Get full season tournament calendar.

    Args:
        tour: Tour name — "atp" or "wta".
        year: Season year. Defaults to current.
    """
    return wrap(_get_calendar(_params(tour=tour, year=year)))


def get_rankings(*, tour: str, limit: int | None = None) -> dict:
    """Get current ATP or WTA rankings. Returns athlete IDs alongside names.

    Args:
        tour: Tour name — "atp" or "wta".
        limit: Max number of ranked players to return. Defaults to 50.
    """
    return wrap(_get_rankings(_params(tour=tour, limit=limit)))


def get_player_info(*, player_id: str) -> dict:
    """Get individual player profile. Use the id field from get_rankings results to look up a player.

    Args:
        player_id: ESPN athlete ID (e.g. "3782" for Carlos Alcaraz).
    """
    return wrap(_get_player_info(_params(player_id=player_id)))


def get_news(*, tour: str) -> dict:
    """Get tennis news articles.

    Args:
        tour: Tour name — "atp" or "wta".
    """
    return wrap(_get_news(_params(tour=tour)))


def get_wta_entry_list(*, tournament_id: str, year: int) -> dict:
    """Get the WTA entry list (singles players and doubles teams) for one tournament edition.

    Args:
        tournament_id: Native WTA tournament id, digits only, no leading zeros (e.g. "901"). Not an ESPN event id.
        year: Tournament year (e.g. 2025).
    """
    return wrap(_get_wta_entry_list(_params(tournament_id=tournament_id, year=year)))


def get_wta_player_results(*, player_id: str, year: int | None = None, limit: int = 20) -> dict:
    """Get a WTA player's most recent match results (a bounded window, not full history), newest first.

    Args:
        player_id: Native WTA player id, digits only, no leading zeros (e.g. "320760"). Not an ESPN athlete id.
        year: Only matches from this tournament year, filtered by the WTA API. Omit for the latest matches.
        limit: Max matches to return, 1-200. Defaults to 20.
    """
    return wrap(_get_wta_player_results(_params(player_id=player_id, year=year, limit=limit)))


def get_season_results(
    *,
    tour: str,
    start_date: str | None = None,
    end_date: str | None = None,
    level: str | None = None,
    surface: str | None = None,
    group_by: str | None = None,
    player: str | None = None,
    opponent: str | None = None,
    min_matches: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get singles results across every tournament in a date window: win-loss, tiebreaks, deciding sets, titles.

    group_by="player" (default): per player matches, wins, losses, win_pct,
    straight_sets_wins, tiebreak_sets, tiebreak_sets_won, tiebreak_set_pct,
    tiebreak_matches, deciding_sets, deciding_sets_won, deciding_set_pct,
    finals, titles. group_by="match": one row per match (date, tournament,
    round, winner, loser, score); with player and opponent it is a
    head-to-head. group_by="tournament": champion, runner-up and final score
    per event, with level and surface. Main draw only; walkovers are not
    matches.

    Args:
        tour: "atp" or "wta".
        start_date: First match date, YYYY-MM-DD (US Pacific, inclusive).
            Defaults to January 1 of the current year.
        end_date: Last match date, YYYY-MM-DD (US Pacific, inclusive).
            Defaults to today. At most three calendar years.
        level: "tour" (default: Grand Slams, 1000/500/250 events and the
            year-end Finals), "all", "grand_slam", "finals", "1000", "500", "250", or "125" (WTA 125).
        surface: Optional "hard", "clay", "grass" or "carpet".
        group_by: "player" (default), "match", or "tournament".
        player: Optional player name; only that player's matches.
        opponent: Optional second name; with player, their head-to-head.
        min_matches: Optional minimum matches per player (group_by="player").
        sort_by: Column to sort by. Defaults to wins (player view).
        descending: Sort direction. Defaults to true.
        limit: Max rows (default 25 players, 50 matches or tournaments).
        fields: Optional comma-separated columns to keep.
    """
    return wrap(_get_season_results(_params(
        tour=tour, start_date=start_date, end_date=end_date, level=level, surface=surface, group_by=group_by,
        player=player, opponent=opponent, min_matches=min_matches, sort_by=sort_by, descending=descending,
        limit=limit, fields=fields)))
