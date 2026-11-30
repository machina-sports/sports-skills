"""Golf data — tournament leaderboards, schedules, player profiles, and news.

Wraps ESPN public endpoints for PGA Tour, LPGA, and DP World Tour.
No API keys required. Zero config.
"""

from __future__ import annotations

from sports_skills._response import wrap
from sports_skills.golf._connector import (
    get_leaderboard as _get_leaderboard,
)
from sports_skills.golf._connector import (
    get_news as _get_news,
)
from sports_skills.golf._connector import (
    get_player_info as _get_player_info,
)
from sports_skills.golf._connector import (
    get_player_overview as _get_player_overview,
)
from sports_skills.golf._connector import (
    get_schedule as _get_schedule,
)
from sports_skills.golf._connector import (
    get_scorecard as _get_scorecard,
)
from sports_skills.golf._pgatour import (
    get_strokes_gained as _get_strokes_gained,
)


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_leaderboard(
    *, tour: str, event_id: str | None = None, date: str | None = None
) -> dict:
    """Get a tournament leaderboard (the current one unless event_id or date is given).

    Args:
        tour: Tour name — "pga", "lpga", or "eur" (DP World Tour).
        event_id: ESPN event ID (from get_schedule) — reaches completed tournaments.
        date: Any day of the tournament (YYYY-MM-DD).
    """
    return wrap(_get_leaderboard(_params(tour=tour, event_id=event_id, date=date)))


def get_schedule(*, tour: str, year: int | None = None) -> dict:
    """Get full season tournament schedule.

    Args:
        tour: Tour name — "pga", "lpga", or "eur".
        year: Season year. Defaults to current.
    """
    return wrap(_get_schedule(_params(tour=tour, year=year)))


def get_player_info(*, player_id: str, tour: str | None = None) -> dict:
    """Get golfer profile.

    Args:
        player_id: ESPN athlete ID.
        tour: Tour for lookup — "pga", "lpga", or "eur". Defaults to "pga".
    """
    return wrap(_get_player_info(_params(player_id=player_id, tour=tour)))


def get_news(*, tour: str) -> dict:
    """Get golf news articles.

    Args:
        tour: Tour name — "pga", "lpga", or "eur".
    """
    return wrap(_get_news(_params(tour=tour)))


def get_player_overview(*, player_id: str, tour: str | None = None) -> dict:
    """Get golfer season overview with stats, rankings, and recent results.

    Args:
        player_id: ESPN athlete ID.
        tour: Tour for lookup — "pga", "lpga", or "eur". Defaults to "pga".
    """
    return wrap(_get_player_overview(_params(player_id=player_id, tour=tour)))


def get_scorecard(
    *, tour: str, player_id: str, event_id: str | None = None, date: str | None = None
) -> dict:
    """Get hole-by-hole scorecard for a golfer (the current tournament unless event_id or date is given).

    Args:
        tour: Tour name — "pga", "lpga", or "eur".
        player_id: ESPN athlete ID.
        event_id: ESPN event ID (from get_schedule) — reaches completed tournaments.
        date: Any day of the tournament (YYYY-MM-DD).
    """
    return wrap(
        _get_scorecard(
            _params(tour=tour, player_id=player_id, event_id=event_id, date=date)
        )
    )


def get_strokes_gained(
    *,
    stat: str | None = None,
    min_rounds: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get the PGA Tour strokes-gained leaderboard for the current season to date (pgatour.com).

    Each row has rank, player, avg (strokes gained per measured round),
    season totals (e.g. total_sg_approach) and measured_rounds. Covers the
    current season through the latest processed event only: no past seasons,
    no date window. Rounds without ShotLink tracking are not counted.

    Args:
        stat: "total" (default), "tee_to_green", "off_the_tee", "approach",
            "around_the_green", or "putting".
        min_rounds: Optional minimum measured rounds.
        sort_by: Column to sort by, e.g. avg, total_sg_approach,
            measured_rounds. Default order is PGA Tour's rank (by avg).
        descending: Sort direction when sort_by is given. Defaults to true.
        limit: Optional max players to return.
        fields: Optional comma-separated columns to keep. Always keeps
            player_id and player.
    """
    return wrap(
        _get_strokes_gained(
            _params(
                stat=stat,
                min_rounds=min_rounds,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
                fields=fields,
            )
        )
    )
