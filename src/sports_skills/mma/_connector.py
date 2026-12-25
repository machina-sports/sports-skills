"""UFC / MMA connector: ESPN first, Wikipedia for rankings and as the fallback for events and results.

ESPN carries the fight statistics (strikes, takedowns, control time); Wikipedia
carries results only. Every response names its ``source``; a Wikipedia answer
says ``stats_available: false`` and why ESPN was not used.
"""

from __future__ import annotations

import contextvars
import functools
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import Any

from sports_skills._shaping import ShapingError, shape_rows
from sports_skills.mma import _espn, _wikipedia
from sports_skills.mma._espn import EspnError, fold, mmss
from sports_skills.mma._wikipedia import WikipediaError

logger = logging.getLogger("sports_skills.mma")

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MAX_WINDOW_DAYS = 3 * 366
_GROUPS = ("fighter", "weight_class", "bout")


class MmaError(Exception):
    pass


def _guard(fn):
    """Return errors as data: these functions are called by autonomous agents."""

    @functools.wraps(fn)
    def wrapper(request_data: dict[str, Any]) -> dict[str, Any]:
        try:
            return fn(request_data)
        except (MmaError, EspnError, WikipediaError, ShapingError) as exc:
            return {"error": True, "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 — surface, never crash the agent
            logger.debug("mma call failed", exc_info=True)
            return {"error": True, "message": f"MMA backend error ({type(exc).__name__}): {exc}"}

    return wrapper


def _date(value: Any, what: str) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not _DATE.fullmatch(text):
        raise MmaError(f"Invalid {what} {value!r}. Use YYYY-MM-DD.")
    return text


def _year(value: Any) -> int:
    if value in (None, ""):
        # The year on the same US Pacific clock as the dates events are listed under.
        return int(_today()[:4])
    text = str(value).strip()
    if not re.fullmatch(r"\d{4}", text):
        raise MmaError(f"Invalid year {value!r}. Pass a calendar year, e.g. 2025.")
    return int(text)


def _int(value: Any, what: str, default: int = 0) -> int:
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise MmaError(f"{what} must be a number, got {value!r}.") from None


# ---------------------------------------------------------------- events


def _today() -> str:
    """Today's US Pacific date, the dates events are listed under."""
    return _espn.pacific_date(datetime.now(timezone.utc).isoformat())


def _next_event(year: int, rows: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str | None]:
    """(card, warning) for the running ``year``: its first UFC card from today on, else next year's first.

    A card ESPN lists as final, cancelled or postponed is not next; without a status,
    today's card stays next until Pacific midnight. No card comes with a warning
    saying why. Another year gives (None, None).
    """
    today = _today()
    if str(year) != today[:4]:
        return None, None

    def ahead(when, events):
        over = _espn.events_over(when)
        return next((e for e in events if e["ufc_card"] and e["date"] >= today and e["event_id"] not in over), None)

    when = year
    try:
        found = ahead(when, rows)
        if not found:
            when = year + 1
            found = ahead(when, _espn.events(when))
    except EspnError as exc:
        return None, f"The next UFC card is unknown: ESPN's {when} calendar could not be read ({exc})."
    return found, None if found else f"ESPN lists no UFC card from {today} through {year + 1}."


@_guard
def get_events(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    year = _year(params.get("year"))
    try:
        rows, source, note = _espn.events(year), "espn", None
        if not rows:
            raise EspnError(f"ESPN lists no UFC events for {year}.")
    except EspnError as exc:
        rows, source, note = _wikipedia.events(year), "wikipedia", f"ESPN unavailable: {exc}"
    result = {"source": source, "year": year, "events": rows, "count": len(rows),
              "notes": "Dates are US Pacific (ESPN) or local event dates (Wikipedia)."}
    if source == "wikipedia":
        result.update(fallback_reason=note, license=_wikipedia.LICENSE)
    else:
        next_event, warning = _next_event(year, rows)
        if next_event or warning:
            result["next_event"] = next_event
        if warning:
            result["warnings"] = [warning]
    return result


# ---------------------------------------------------------------- fight card


def _resolve_event(name: str | None, day: str | None) -> dict[str, Any] | None:
    """Find the ESPN event for a name (current and previous year) or a Pacific date."""
    if day:
        found = _espn.event_on(day)
        if name:
            found = [e for e in found if fold(name) in fold(e["event"])] or found
        return found[0] if found else None
    if name:
        wanted = fold(name)
        this_year = date.today().year
        for year in (this_year, this_year - 1, this_year - 2):
            for event in _espn.events(year):
                if fold(event["event"]) == wanted or wanted in fold(event["event"]):
                    return event
    return None


def _wikipedia_card(title: str, reason: str) -> dict[str, Any]:
    card = _wikipedia.fight_card(title)
    return {"source": "wikipedia", "stats_available": False, "fallback_reason": reason,
            "license": _wikipedia.LICENSE, **card, "count": len(card["bouts"])}


@_guard
def get_fight_card(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    event_id = str(params.get("event_id") or "").strip() or None
    name = str(params.get("event") or "").strip() or None
    day = _date(params.get("date"), "date")
    if not (event_id or name or day):
        raise MmaError("Pass event_id (from get_events), event (its name) or date (YYYY-MM-DD, Pacific).")
    try:
        if not event_id:
            event = _resolve_event(name, day)
            if not event:
                raise EspnError(f"ESPN has no UFC event matching {name or day!r}.")
            event_id, name = event["event_id"], event["event"]
        card = _espn.fight_card(event_id)
    except EspnError as exc:
        if not name:
            raise
        return _wikipedia_card(name, str(exc))
    return {"source": "espn", "stats_available": True, **card, "count": len(card["bouts"]),
            "notes": "cage_seconds is elapsed fight time: (round - 1) x 5 min + the final round's clock."}


# ---------------------------------------------------------------- fighter history


def _together(read, calls: list[tuple]) -> list[Any]:
    """``read(*call)`` for every call, several at a time, in order; the first error is raised."""
    if not calls:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(calls))) as pool:
        # A copied context keeps the request's deadline in the worker threads.
        return [f.result() for f in [pool.submit(contextvars.copy_context().run, read, *call) for call in calls]]


def _splits(event_id: str, bout_id: str, fighter_id: str) -> dict[str, Any]:
    try:
        return _espn.position_splits(event_id, bout_id, fighter_id)
    except EspnError:
        return {"position_splits": "unavailable"}


@_guard
def get_fighter_bouts(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    fighter_id = str(params.get("fighter_id") or "").strip()
    name = str(params.get("fighter") or "").strip()
    start = _date(params.get("start_date"), "start_date")
    end = _date(params.get("end_date"), "end_date")
    if not fighter_id:
        if not name:
            raise MmaError("Pass fighter (a name) or fighter_id.")
        found = _espn.find_fighter(name)
        if not found:
            raise MmaError(f"No UFC fighter named {name!r} on ESPN.")
        if len(found) > 1 and fold(found[0]["fighter"]) != fold(name):
            listed = ", ".join(f"{f['fighter']} ({f['fighter_id']})" for f in found[:10])
            return {"error": True, "message": f"{name!r} matches several fighters: {listed}. Pass one's fighter_id.",
                    "candidates": found[:10]}
        fighter_id = found[0]["fighter_id"]
    elif not fighter_id.isdigit():
        raise MmaError(f"Invalid fighter_id {fighter_id!r}: ESPN athlete ids are numeric.")

    bouts = []
    log = _espn.event_log(fighter_id)
    for (_, bout_id), card in zip(log, _together(_espn.fight_card, [(event_id,) for event_id, _ in log])):
        if not _espn.is_ufc_card(card["event"]):
            continue
        if (start and card["date"] < start) or (end and card["date"] > end):
            continue
        bout = next((b for b in card["bouts"] if b["bout_id"] == bout_id), None)
        if not bout or not bout["completed"]:
            continue
        me = next((f for f in bout["fighters"] if f["fighter_id"] == fighter_id), None)
        opponent = next((f for f in bout["fighters"] if f["fighter_id"] != fighter_id), None)
        if not me:
            continue
        row = {key: bout[key] for key in ("event_id", "event", "date", "bout_id", "weight_class",
                                           "method", "method_detail", "round", "time", "cage_seconds")}
        row.update(fighter=me["fighter"], opponent=opponent and opponent["fighter"],
                   result="win" if me["winner"] else ("loss" if opponent and opponent["winner"] else "draw/nc"))
        row.update({k: v for k, v in me.items() if k not in ("fighter_id", "fighter", "winner", "record")})
        if opponent:
            row["sig_strikes_absorbed"] = opponent["sig_strikes_landed"]
            row["takedowns_absorbed"] = opponent["takedowns_landed"]
            row["controlled_seconds"] = opponent["control_seconds"]
        bouts.append(row)
    for row, splits in zip(bouts, _together(_splits, [(r["event_id"], r["bout_id"], fighter_id) for r in bouts])):
        row.update(splits)
    bouts.sort(key=lambda r: r["date"], reverse=True)
    totals = _pool(bouts)
    return {"source": "espn", "fighter_id": fighter_id, "fighter": bouts[0]["fighter"] if bouts else name or None,
            "start_date": start, "end_date": end, "bouts": bouts, "count": len(bouts), "totals": totals}


def _pool(bouts: list[dict[str, Any]]) -> dict[str, Any]:
    keys = ("sig_strikes_landed", "sig_strikes_attempted", "sig_strikes_absorbed", "control_seconds",
            "controlled_seconds", "cage_seconds", "takedowns_landed", "takedowns_attempted", "knockdowns")
    totals: dict[str, Any] = {k: sum(b.get(k) or 0 for b in bouts) for k in keys}
    totals["bouts"] = len(bouts)
    totals["cage_time"] = mmss(totals["cage_seconds"])
    return totals


# ---------------------------------------------------------------- leaders


def _window(params: dict[str, Any]) -> tuple[str, str]:
    today = date.today().isoformat()
    start = _date(params.get("start_date"), "start_date") or f"{today[:4]}-01-01"
    end = _date(params.get("end_date"), "end_date") or today
    if start > end:
        raise MmaError(f"start_date {start} is after end_date {end}.")
    if (date.fromisoformat(end) - date.fromisoformat(start)).days > _MAX_WINDOW_DAYS:
        raise MmaError("The window may span at most three years.")
    return start, end


def _cards(start: str, end: str) -> list[dict[str, Any]]:
    today = date.today().isoformat()
    cards = []
    for year in range(int(start[:4]), int(end[:4]) + 1):
        for event in _espn.events(year):
            if start <= event["date"] <= end and event["date"] <= today and event["ufc_card"]:
                cards.append(_espn.fight_card(event["event_id"]))
    return cards


def _new_fighter(fighter: dict[str, Any]) -> dict[str, Any]:
    return {"fighter_id": fighter["fighter_id"], "fighter": fighter["fighter"], "bouts": 0, "wins": 0,
            "losses": 0, "finishes": 0, "cage_seconds": 0.0, "sig_landed": 0, "sig_attempted": 0,
            "sig_absorbed": 0, "total_landed": 0, "takedowns_landed": 0, "takedowns_attempted": 0,
            "opp_takedowns_landed": 0, "opp_takedowns_attempted": 0, "knockdowns": 0,
            "submission_attempts": 0, "control_seconds": 0, "controlled_seconds": 0}


def _add(acc: dict[str, Any], me: dict[str, Any], opp: dict[str, Any], bout: dict[str, Any]) -> None:
    acc["bouts"] += 1
    acc["wins"] += me["winner"]
    acc["losses"] += opp["winner"]
    acc["finishes"] += bool(me["winner"] and "decision" not in (bout["method"] or "").lower())
    acc["cage_seconds"] += bout["cage_seconds"] or 0
    for key, value in (("sig_landed", me["sig_strikes_landed"]), ("sig_attempted", me["sig_strikes_attempted"]),
                       ("sig_absorbed", opp["sig_strikes_landed"]), ("total_landed", me["total_strikes_landed"]),
                       ("takedowns_landed", me["takedowns_landed"]),
                       ("takedowns_attempted", me["takedowns_attempted"]),
                       ("opp_takedowns_landed", opp["takedowns_landed"]),
                       ("opp_takedowns_attempted", opp["takedowns_attempted"]),
                       ("knockdowns", me["knockdowns"]), ("submission_attempts", me["submission_attempts"]),
                       ("control_seconds", me["control_seconds"]), ("controlled_seconds", opp["control_seconds"])):
        acc[key] += value or 0


def _rates(acc: dict[str, Any]) -> dict[str, Any]:
    minutes = acc["cage_seconds"] / 60
    per_min = (lambda v: round(v / minutes, 2)) if minutes else (lambda v: None)
    pct = lambda a, b: round(100 * a / b, 1) if b else None  # noqa: E731
    bouts = acc["bouts"]
    acc.update(
        cage_time=mmss(acc["cage_seconds"]),
        sig_accuracy=pct(acc["sig_landed"], acc["sig_attempted"]),
        sig_diff=acc["sig_landed"] - acc["sig_absorbed"],
        sig_diff_per_bout=round((acc["sig_landed"] - acc["sig_absorbed"]) / bouts, 2) if bouts else None,
        sig_landed_per_min=per_min(acc["sig_landed"]),
        sig_absorbed_per_min=per_min(acc["sig_absorbed"]),
        sig_diff_per_min=per_min(acc["sig_landed"] - acc["sig_absorbed"]),
        control_per_bout_seconds=round(acc["control_seconds"] / bouts, 1) if bouts else None,
        control_share=pct(acc["control_seconds"], acc["cage_seconds"]),
        control_time=mmss(acc["control_seconds"]),
        controlled_time=mmss(acc["controlled_seconds"]),
        takedown_accuracy=pct(acc["takedowns_landed"], acc["takedowns_attempted"]),
        takedown_defense=(round(100 - pct(acc["opp_takedowns_landed"], acc["opp_takedowns_attempted"]), 1)
                          if acc["opp_takedowns_attempted"] else None),
    )
    acc["cage_seconds"] = round(acc["cage_seconds"], 1)
    return acc


@_guard
def get_stat_leaders(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    start, end = _window(params)
    group = str(params.get("group_by") or "fighter").lower()
    if group not in _GROUPS:
        raise MmaError(f"Invalid group_by {group!r}. Use fighter, weight_class or bout.")
    min_bouts = _int(params.get("min_bouts"), "min_bouts")
    min_minutes = _int(params.get("min_minutes"), "min_minutes")
    weight = fold(params.get("weight_class")) or None

    cards = _cards(start, end)
    bouts = [b for card in cards for b in card["bouts"]
             if b["completed"] and b["cage_seconds"] is not None and len(b["fighters"]) == 2
             and (not weight or fold(b["weight_class"]) == weight)]
    missing_stats = sum(1 for b in bouts if not all(f["stats_available"] for f in b["fighters"]))

    if group == "weight_class":
        classes: dict[str, dict[str, Any]] = {}
        for b in bouts:
            row = classes.setdefault(b["weight_class"], {"weight_class": b["weight_class"], "bouts": 0,
                                                          "decided": 0, "finishes": 0, "decisions": 0})
            row["bouts"] += 1
            if b["winner"]:
                row["decided"] += 1
                is_decision = "decision" in (b["method"] or "").lower()
                row["decisions"] += is_decision
                row["finishes"] += not is_decision
        rows = [{**r, "finish_rate": round(100 * r["finishes"] / r["decided"], 1) if r["decided"] else None}
                for r in classes.values()]
        default_sort, identity = "finish_rate", ("weight_class",)
    elif group == "bout":
        rows = []
        for b in bouts:
            for me, opp in (b["fighters"], b["fighters"][::-1]):
                rows.append({"fighter_id": me["fighter_id"], "fighter": me["fighter"], "opponent": opp["fighter"],
                             "event": b["event"], "date": b["date"], "weight_class": b["weight_class"],
                             "result": "win" if me["winner"] else ("loss" if opp["winner"] else "draw/nc"),
                             "method": b["method"], "round": b["round"], "time": b["time"],
                             "cage_seconds": b["cage_seconds"], "sig_landed": me["sig_strikes_landed"],
                             "sig_attempted": me["sig_strikes_attempted"], "sig_absorbed": opp["sig_strikes_landed"],
                             "total_landed": me["total_strikes_landed"], "takedowns_landed": me["takedowns_landed"],
                             "knockdowns": me["knockdowns"], "control_seconds": me["control_seconds"],
                             "controlled_seconds": opp["control_seconds"]})
        default_sort, identity = "sig_landed", ("fighter_id", "fighter")
    else:
        pooled: dict[str, dict[str, Any]] = {}
        for b in bouts:
            first, second = b["fighters"]
            for me, opp in ((first, second), (second, first)):
                acc = pooled.setdefault(me["fighter_id"], _new_fighter(me))
                _add(acc, me, opp, b)
        rows = [_rates(acc) for acc in pooled.values()
                if acc["bouts"] >= min_bouts and acc["cage_seconds"] >= min_minutes * 60]
        default_sort, identity = "sig_landed", ("fighter_id", "fighter")

    shaping = {**params, "sort_by": params.get("sort_by") or default_sort, "limit": params.get("limit") or 25}
    shaped, meta = shape_rows(rows, shaping, identity=identity)
    result = {
        "source": "espn", "group_by": group, "start_date": start, "end_date": end, "events": len(cards),
        "bouts": len(bouts), "rows": shaped, **meta,
        "notes": ("Event dates are US Pacific; both dates inclusive. Totals are pooled across bouts, then divided. "
                  "cage time = (final round - 1) x 5 min + the final round's clock. A finish is a win by any "
                  "method other than a decision; finish_rate is finishes over bouts with a winner. Draws and "
                  "no contests count as bouts. Contender Series and Road to UFC events are not UFC cards "
                  "and are left out."),
    }
    if missing_stats:
        result["warnings"] = [f"{missing_stats} bout(s) have no ESPN fight stats and count as zeros."]
    return result


# ---------------------------------------------------------------- rankings


def _class_words(name: Any) -> str:
    text = fold(re.sub(r"['’]", "", str(name or ""))).replace("p4p", "pound for pound")
    text = re.sub(r"\b(?:womans|womens?|female)\b", "womens", text)
    return " ".join(w for w in text.split() if w not in ("ufc", "division", "rankings", "ranking"))


def _asked_lists(lists: list[dict[str, Any]], asked: Any) -> list[dict[str, Any]]:
    """"heavyweight" is that division alone; "strawweight", "women" and "pound for pound" every list with those words."""
    want = _class_words(asked)
    if not want:
        return lists
    names = [_class_words(r["weight_class"]) for r in lists]
    for wanted in (want, re.sub(r"\bmens? ", "", want)):
        exact = [r for r, name in zip(lists, names) if name == wanted]
        if exact:
            return exact
    return [r for r, name in zip(lists, names) if set(want.split()) <= set(name.split())]


@_guard
def get_rankings(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    system = str(params.get("system") or "media").strip().lower()
    if system not in ("media", "meta"):
        raise MmaError("system must be 'media' (the media panel's vote) or 'meta' (the Meta UFC Rankings model).")
    every = _wikipedia.rankings()
    lists = [r for r in every if r["system"] == system]
    warnings = []
    if not lists and every:
        warnings.append(f"The {system} rankings are no longer listed; these are the {every[0]['system']} rankings.")
        system = every[0]["system"]
        lists = [r for r in every if r["system"] == system]
    asked = _asked_lists(lists, params.get("weight_class"))
    if lists and not asked:
        raise MmaError(f"No UFC rankings for {params['weight_class']!r}. Lists: "
                       + ", ".join(r["weight_class"] for r in lists) + ".")
    readable = [{k: v for k, v in r.items() if k != "system"} for r in asked if r["fighters"]]
    if not readable:
        raise MmaError("The UFC rankings page could not be read.")
    unread = [r["weight_class"] for r in asked if not r["fighters"]]
    if unread:
        warnings.append("Could not be read right now: " + ", ".join(unread) + ".")
    result = {
        "source": "wikipedia", "license": _wikipedia.LICENSE, "system": system,
        "divisions": readable,
        "notes": ("rank C is the champion and IC an interim champion; both stand above the numbered contenders. "
                  "The UFC publishes two rankings: media (a panel's vote) and meta (the Meta UFC Rankings model). "
                  "Only the media panel ranks pound for pound."),
    }
    if warnings:
        result["warnings"] = warnings
    return result
