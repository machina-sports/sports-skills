"""UFC data from ESPN — events, fight cards with per-fighter stats, fighter history.

- Season calendar: the UFC scoreboard (``?dates=YYYY``) lists every event.
- Fight card: the fight-center endpoint returns every bout of an event in one
  call — weight class, method, final round and clock, and each fighter's
  knockdowns, total and significant strikes (with head/body/leg), takedowns,
  submission attempts and control time.
- Position splits (distance/clinch/ground) come from the core API's
  per-competitor statistics, one call per fighter per bout.

Event dates are reported as US Pacific dates, the convention UFC results use;
ESPN's own timestamps are UTC (a Saturday-night card is Sunday in UTC).
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
import unicodedata
import urllib.parse
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sports_skills._espn_base import _USER_AGENT, RateLimiter, _cache_get, _cache_set, _http_fetch

logger = logging.getLogger("sports_skills.mma")

_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/mma/ufc/scoreboard"
_FIGHTCENTER = "https://site.web.api.espn.com/apis/common/v3/sports/mma/ufc/fightcenter/{event_id}"
_CORE = "https://sports.core.api.espn.com/v2/sports/mma"
_SEARCH = "https://site.web.api.espn.com/apis/search/v2"
_PACIFIC = ZoneInfo("America/Los_Angeles")
_MMA_UID = "s:3301~a:"
_ROUND_SECONDS = 300
_TTL = 900
# A long career is two small requests a bout: at the shared two a second, one fighter took 38 seconds.
_rate_limiter = RateLimiter(max_tokens=10, refill_rate=10.0)
# A finished card does not change; keep it on disk so the next process (each
# CLI call is one) does not fetch the whole season again.
_DISK_TTL = 30 * 86400


# ESPN's UFC calendar also carries Dana White's Contender Series and Road to
# UFC, whose bouts are tryouts, not UFC fights; leaders and fighter records skip them.
_NOT_UFC = re.compile(r"contender series|road to ufc", re.I)


def is_ufc_card(name: str | None) -> bool:
    return not _NOT_UFC.search(name or "")


class EspnError(Exception):
    pass


# ---------------------------------------------------------------- fetching


def _fetch(url: str, ttl: int = _TTL) -> dict[str, Any]:
    url = url.replace("http://", "https://")
    cached = _cache_get(f"mma:{url}")
    if cached is not None:
        return cached
    raw, err = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_rate_limiter)
    if err:
        raise EspnError(f"ESPN request failed: {err.get('message', 'unknown error')}")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise EspnError("ESPN returned invalid JSON") from exc
    _cache_set(f"mma:{url}", data, ttl=ttl)
    return data


def _disk_path(event_id: str) -> str:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "sports-skills", "mma", f"card-{event_id}.json")


def _read_disk(event_id: str) -> dict[str, Any] | None:
    try:
        with open(_disk_path(event_id), encoding="utf-8") as f:
            record = json.load(f)
        if 0 <= time.time() - record["fetched_at"] < _DISK_TTL and isinstance(record["card"], dict):
            return record["card"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _write_disk(event_id: str, card: dict[str, Any]) -> None:
    """Best effort, atomic: a temporary file renamed into place."""
    path = _disk_path(event_id)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".card.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"fetched_at": time.time(), "card": card}, f)
        os.replace(tmp, path)
    except OSError:
        logger.debug("could not cache card %s", event_id, exc_info=True)


# ---------------------------------------------------------------- helpers


def pacific_date(timestamp: str) -> str:
    when = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return when.astimezone(_PACIFIC).date().isoformat()


def fold(text: Any) -> str:
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _ref_id(ref: str, part: str) -> str:
    match = re.search(rf"/{part}/(\d+)", ref or "")
    return match.group(1) if match else ""


def _landed_attempted(display: str) -> tuple[int | None, int | None]:
    match = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", str(display or ""))
    return (int(match.group(1)), int(match.group(2))) if match else (None, None)


def _seconds(clock: Any) -> int | None:
    match = re.fullmatch(r"\s*(\d+):(\d{2})\s*", str(clock or ""))
    return int(match.group(1)) * 60 + int(match.group(2)) if match else None


def mmss(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    minutes, secs = divmod(int(round(seconds)), 60)
    return f"{minutes}:{secs:02d}"


# ---------------------------------------------------------------- calendar


def events(year: int) -> list[dict[str, Any]]:
    data = _fetch(f"{_SCOREBOARD}?dates={year}", ttl=3600)
    rows = []
    for league in data.get("leagues") or []:
        for item in league.get("calendar") or []:
            start = item.get("startDate")
            event_id = _ref_id((item.get("event") or {}).get("$ref", ""), "events")
            if not start or not event_id:
                continue
            rows.append({"event_id": event_id, "event": item.get("label"), "date": pacific_date(start),
                         "start_utc": start, "ufc_card": is_ufc_card(item.get("label"))})
    rows.sort(key=lambda r: r["start_utc"])
    return rows


def events_over(year: int) -> set[str]:
    """Ids of ``year``'s events ESPN lists as finished, cancelled or postponed (the request ``events`` made)."""
    data = _fetch(f"{_SCOREBOARD}?dates={year}", ttl=3600)
    over = set()
    for event in data.get("events") or []:
        kind = ((event.get("status") if isinstance(event, dict) else None) or {}).get("type") or {}
        if kind.get("state") == "post" or kind.get("completed") or kind.get("name") in (
                "STATUS_CANCELED", "STATUS_POSTPONED"):
            over.add(str(event.get("id", "")))
    return over


def event_on(day: str) -> list[dict[str, Any]]:
    """Events whose Pacific date is ``day`` (YYYY-MM-DD)."""
    return [e for e in events(int(day[:4])) if e["date"] == day]


# ---------------------------------------------------------------- fight card

_STAT_NAMES = {
    "totalStrikes": "total_strikes",
    "sigStrikes": "sig_strikes",
    "headStrikes": "sig_head",
    "bodyStrikes": "sig_body",
    "legStrikes": "sig_leg",
    "takedowns": "takedowns",
}


def _fighter(competitor: dict[str, Any]) -> dict[str, Any]:
    athlete = competitor.get("athlete") or {}
    row: dict[str, Any] = {
        "fighter_id": str(athlete.get("id") or competitor.get("id") or ""),
        "fighter": athlete.get("displayName"),
        "winner": bool(competitor.get("winner")),
        "record": competitor.get("displayRecord"),
    }
    stats = {s.get("name"): s for s in competitor.get("stats") or []}
    for name, column in _STAT_NAMES.items():
        landed, attempted = _landed_attempted((stats.get(name) or {}).get("displayValue"))
        row[f"{column}_landed"], row[f"{column}_attempted"] = landed, attempted
    knockdowns = (stats.get("knockDowns") or {}).get("value")
    submissions = (stats.get("submissions") or {}).get("value")
    row["knockdowns"] = int(knockdowns) if knockdowns is not None else None
    row["submission_attempts"] = int(submissions) if submissions is not None else None
    row["control_seconds"] = _seconds((stats.get("timeInControl") or {}).get("displayValue"))
    row["stats_available"] = bool(stats)
    return row


def _bout(raw: dict[str, Any], event: dict[str, Any], card: str | None) -> dict[str, Any]:
    status = raw.get("status") or {}
    result = status.get("result") or {}
    completed = bool((status.get("type") or {}).get("completed"))
    period = status.get("period")
    try:
        clock = float(status.get("clock"))
    except (TypeError, ValueError):
        clock = None
    cage = (period - 1) * _ROUND_SECONDS + clock if completed and period and clock is not None else None
    fighters = [_fighter(c) for c in sorted(raw.get("competitors") or [], key=lambda c: c.get("order") or 0)]
    winner = next((f["fighter"] for f in fighters if f["winner"]), None)
    return {
        "bout_id": str(raw.get("id")),
        "event_id": event["event_id"],
        "event": event["event"],
        "date": event["date"],
        "card": card,
        "weight_class": (raw.get("type") or {}).get("text"),
        "completed": completed,
        "winner": winner,
        "method": result.get("displayName"),
        "method_detail": result.get("displayDescription") or result.get("description"),
        "round": period if completed else None,
        "time": status.get("displayClock") if completed else None,
        "cage_seconds": cage,
        "fighters": fighters,
    }


def fight_card(event_id: str) -> dict[str, Any]:
    event_id = str(event_id).strip()
    if not event_id.isdigit():
        raise EspnError(f"Invalid event_id {event_id!r}: ESPN event ids are numeric (see get_events).")
    cached = _read_disk(event_id)
    if cached is not None:
        return cached
    data = _fetch(_FIGHTCENTER.format(event_id=event_id))
    raw_event = data.get("event") or {}
    if not raw_event.get("id"):
        raise EspnError(f"ESPN has no UFC event {event_id}.")
    event = {"event_id": event_id, "event": raw_event.get("name"),
             "date": pacific_date(raw_event["date"]) if raw_event.get("date") else None}
    bouts = []
    for segment in (data.get("cards") or {}).values():
        for raw in segment.get("competitions") or []:
            bouts.append(_bout(raw, event, segment.get("displayName")))
    card = {**event, "bouts": bouts}
    finished = bouts and all(b["completed"] for b in bouts)
    if finished and event["date"] and event["date"] < (date.today() - timedelta(days=2)).isoformat():
        _write_disk(event_id, card)
    return card


# ---------------------------------------------------------------- fighters


def find_fighter(name: str) -> list[dict[str, Any]]:
    name = re.sub(r"\bO(?=[A-Z][a-z])", "O'", name)  # "OMalley": the search wants the apostrophe
    query = urllib.parse.urlencode({"query": name, "limit": 10})
    data = _fetch(f"{_SEARCH}?{query}", ttl=3600)
    found = []
    for group in data.get("results") or []:
        for item in group.get("contents") or []:
            uid = item.get("uid") or ""
            if uid.startswith(_MMA_UID):
                found.append({"fighter_id": uid[len(_MMA_UID):], "fighter": item.get("displayName")})
    exact = [f for f in found if fold(f["fighter"]) == fold(name)]
    return exact or found


def event_log(fighter_id: str) -> list[tuple[str, str]]:
    """(event_id, bout_id) for every UFC bout ESPN lists for a fighter."""
    data = _fetch(f"{_CORE}/athletes/{fighter_id}/eventlog?limit=200", ttl=3600)
    pairs = []
    for item in (data.get("events") or {}).get("items") or []:
        ref = (item.get("competition") or {}).get("$ref", "")
        if "/leagues/ufc/" not in ref:
            continue
        pairs.append((_ref_id(ref, "events"), _ref_id(ref, "competitions")))
    return pairs


_POSITIONS = ("Distance", "Clinch", "Ground")
_TARGETS = ("Head", "Body", "Leg")


def position_splits(event_id: str, bout_id: str, fighter_id: str) -> dict[str, Any]:
    url = f"{_CORE}/leagues/ufc/events/{event_id}/competitions/{bout_id}/competitors/{fighter_id}/statistics"
    data = _fetch(url, ttl=_DISK_TTL)
    stats = {}
    for category in (data.get("splits") or {}).get("categories") or []:
        for item in category.get("stats") or []:
            stats[item.get("name")] = item.get("value")
    out = {}
    for position in _POSITIONS:
        for kind in ("Landed", "Attempted"):
            values = [stats.get(f"sig{position}{target}Strikes{kind}") for target in _TARGETS]
            out[f"sig_{position.lower()}_{kind.lower()}"] = (
                int(sum(v for v in values if v is not None)) if any(v is not None for v in values) else None)
    return out
