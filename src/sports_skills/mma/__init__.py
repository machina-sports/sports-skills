"""MMA data (UFC) — events, fight cards with fight stats, fighter history, stat leaders, rankings.

ESPN first; Wikipedia has the rankings and is the fallback for events and results. No API keys required. Zero config.
"""

from __future__ import annotations

from sports_skills._response import wrap
from sports_skills.mma._connector import get_events as _get_events
from sports_skills.mma._connector import get_fight_card as _get_fight_card
from sports_skills.mma._connector import get_fighter_bouts as _get_fighter_bouts
from sports_skills.mma._connector import get_rankings as _get_rankings
from sports_skills.mma._connector import get_stat_leaders as _get_stat_leaders


def _params(**kwargs):
    """Build params dict, filtering out None values."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_events(*, year: int | None = None) -> dict:
    """Get every UFC event in a calendar year and ``next_event``, with ESPN event ids and US Pacific dates.

    For the running year, ``next_event`` is the next UFC card ESPN does not list as
    final, cancelled or postponed (next year's first after the year's last). It is
    null with a ``warnings`` entry when ESPN lists none or next year's calendar
    can't be read. Dates and the default year are US Pacific.

    Args:
        year: Calendar year. Defaults to the current year.
    """
    return wrap(_get_events(_params(year=year)))


def get_fight_card(*, event_id: str | None = None, event: str | None = None, date: str | None = None) -> dict:
    """Get a UFC event's fight card: every bout's result and both fighters' fight stats.

    Each bout has weight_class, winner, method (KO/TKO, Submission, Decision - ...),
    round, time and cage_seconds; each fighter has knockdowns, significant and
    total strikes landed/attempted (sig_head, sig_body, sig_leg too), takedowns,
    submission_attempts and control_seconds. If ESPN fails, results come from
    Wikipedia without fight stats.

    Args:
        event_id: ESPN event id (from get_events).
        event: Event name instead of the id, e.g. "UFC 320" or
            "UFC Fight Night: Ankalaev vs. Guskov".
        date: Event date instead, YYYY-MM-DD (US Pacific).
    """
    return wrap(_get_fight_card(_params(event_id=event_id, event=event, date=date)))


def get_fighter_bouts(
    *,
    fighter: str | None = None,
    fighter_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Get one fighter's UFC bouts with fight stats, opponents' output and pooled totals.

    Each bout adds what the opponent landed (sig_strikes_absorbed,
    takedowns_absorbed, controlled_seconds) and significant strikes by
    position (sig_distance_*, sig_clinch_*, sig_ground_*).

    Args:
        fighter: Fighter name, e.g. "Merab Dvalishvili".
        fighter_id: ESPN athlete id instead of the name.
        start_date: Optional first event date, YYYY-MM-DD (US Pacific, inclusive).
        end_date: Optional last event date, YYYY-MM-DD (US Pacific, inclusive).
    """
    return wrap(_get_fighter_bouts(_params(fighter=fighter, fighter_id=fighter_id,
                                           start_date=start_date, end_date=end_date)))


def get_stat_leaders(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    group_by: str | None = None,
    weight_class: str | None = None,
    min_bouts: int | None = None,
    min_minutes: int | None = None,
    sort_by: str | None = None,
    descending: bool | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict:
    """Get UFC stat leaders over a date window, pooled across every bout (ESPN fight stats).

    group_by="fighter" (default): per fighter bouts, wins, finishes,
    cage_seconds, sig_landed, sig_attempted, sig_absorbed, sig_accuracy,
    sig_diff, sig_diff_per_bout, sig_landed_per_min, sig_diff_per_min,
    takedowns, takedown_defense, control_seconds, control_per_bout_seconds,
    control_share and controlled_seconds (time controlled by opponents).
    group_by="bout": one row per fighter per bout, for single-fight records.
    group_by="weight_class": bouts, finishes, decisions and finish_rate.

    Args:
        start_date: First event date, YYYY-MM-DD (US Pacific, inclusive).
            Defaults to January 1 of the current year.
        end_date: Last event date, YYYY-MM-DD (US Pacific, inclusive).
            Defaults to today. The window may span at most three years.
        group_by: "fighter" (default), "bout", or "weight_class".
        weight_class: Optional weight class, e.g. "Lightweight", "Women's Strawweight".
        min_bouts: Optional minimum bouts per fighter (group_by="fighter").
        min_minutes: Optional minimum cage minutes per fighter (group_by="fighter").
        sort_by: Column to sort by. Defaults to sig_landed (finish_rate for weight classes).
        descending: Sort direction. Defaults to true.
        limit: Max rows to return (default 25).
        fields: Optional comma-separated columns to keep.
    """
    return wrap(_get_stat_leaders(_params(
        start_date=start_date, end_date=end_date, group_by=group_by, weight_class=weight_class,
        min_bouts=min_bouts, min_minutes=min_minutes, sort_by=sort_by, descending=descending,
        limit=limit, fields=fields)))


def get_rankings(*, weight_class: str | None = None, system: str | None = None) -> dict:
    """Get the current UFC rankings: the champion and the 15 ranked contenders of every division, with records.

    Each list has weight_class, released (the date of the ranking) and fighters
    in order, with rank ("C" champion, "IC" interim champion, then "1" to "15"),
    name and record. Without weight_class: all 11 divisions, and pound for pound.

    Args:
        weight_class: Optional: "Heavyweight", "Women's Flyweight", "pound for pound"
            or "women". Leave out for every division.
        system: "media" (default), the media panel's vote, or "meta", the Meta UFC
            Rankings model the UFC introduced in 2026.
    """
    return wrap(_get_rankings(_params(weight_class=weight_class, system=system)))
