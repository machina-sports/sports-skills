"""Season results across every tournament: win-loss, tiebreaks, deciding sets, titles.

- Results: ESPN's tennis scoreboard with ``?dates=YYYY`` returns every match of
  the year (about 20 MB per tour) — round, players, winner and set scores with
  tiebreak points. Kept on disk in compact form, since each CLI call is a new
  process.
- Tier and surface, which ESPN does not carry: the WTA's own API for WTA
  events (level and surface per tournament), Wikipedia's "<year> ATP Tour"
  calendar for ATP events. An event neither source places has no tier; tier
  filters then leave it out and say so.

Match dates are US Pacific; both ends of a window are inclusive.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import re
import tempfile
import time
import unicodedata
import urllib.parse
from datetime import date, datetime
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from zoneinfo import ZoneInfo

from sports_skills._espn_base import _USER_AGENT, _espn_rate_limiter, _http_fetch
from sports_skills._shaping import ShapingError, shape_rows
from sports_skills.tennis import _wta

logger = logging.getLogger("sports_skills.tennis.season")

_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/tennis/{tour}/scoreboard?dates={year}&limit={limit}"
# ESPN sends 100 events unless asked for more and gives no total, so ask for far more than a
# season holds; a reply that fills the request may be cut short.
_SCOREBOARD_LIMIT = 1000
# The WTA API sends at most 100 tournaments a page, whatever page size is asked for.
_WTA_PAGE_SIZE = 100
_WTA_MAX_PAGES = 10
_WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
_PACIFIC = ZoneInfo("America/Los_Angeles")
_SINGLES = {"atp": "Men's Singles", "wta": "Women's Singles"}
_TOUR_LEVELS = {"grand_slam", "finals", "1000", "500", "250"}
_LEVELS = {"tour", "all", "grand_slam", "finals", "1000", "500", "250", "125"}
_SURFACES = {"hard", "clay", "grass", "carpet"}
_GROUPS = ("player", "match", "tournament")
_DISK_TTL_PAST = 30 * 86400
_DISK_TTL_CURRENT = 6 * 3600
# Seasons saved before every event was read carry no format and are read again.
_DISK_FORMAT = 2
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]
_STOP = {"open", "the", "presented", "by", "de", "championships", "international", "tennis", "cup", "atp", "wta",
         "and", "tournament", "powered", "ladies", "classic", "masters", "grand", "prix"}


class SeasonError(Exception):
    pass


def _guard(fn):
    @functools.wraps(fn)
    def wrapper(request_data: dict[str, Any]) -> dict[str, Any]:
        try:
            return fn(request_data)
        except (SeasonError, ShapingError) as exc:
            return {"error": True, "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 — surface, never crash the agent
            logger.debug("tennis season call failed", exc_info=True)
            return {"error": True, "message": f"Tennis season backend error ({type(exc).__name__}): {exc}"}

    return wrapper


def _fold(text: Any) -> str:
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


# One event, three names: ESPN uses its sponsor's, in French too, and Wikipedia calls it the Canadian Open.
_CANADIAN_OPEN = re.compile(r"\b(?:omnium banque nationale|national bank open)\b")


def _words(text: Any) -> set[str]:
    return set(_CANADIAN_OPEN.sub("canadian national bank", _fold(text)).split()) - _STOP


def _pacific(timestamp: str | None) -> str | None:
    if not timestamp:
        return None
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone(_PACIFIC).date().isoformat()


# ---------------------------------------------------------------- disk cache


def _disk_path(tour: str, year: int) -> str:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "sports-skills", "tennis", f"season-{tour}-{year}.json")


def _read_disk(tour: str, year: int) -> list[dict[str, Any]] | None:
    ttl = _DISK_TTL_PAST if year < date.today().year else _DISK_TTL_CURRENT
    try:
        with open(_disk_path(tour, year), encoding="utf-8") as f:
            record = json.load(f)
        if (record.get("format") == _DISK_FORMAT and 0 <= time.time() - record["fetched_at"] < ttl
                and isinstance(record["events"], list)):
            return record["events"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _write_disk(tour: str, year: int, events: list[dict[str, Any]]) -> None:
    path = _disk_path(tour, year)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".season.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"format": _DISK_FORMAT, "fetched_at": time.time(), "events": events}, f)
        os.replace(tmp, path)
    except OSError:
        logger.debug("could not cache tennis season", exc_info=True)


# ---------------------------------------------------------------- ESPN results


def _compact_match(raw: dict[str, Any]) -> dict[str, Any] | None:
    status = raw.get("status") or {}
    competitors = sorted(raw.get("competitors") or [], key=lambda c: c.get("order") or 0)
    if not (status.get("type") or {}).get("completed") or len(competitors) != 2:
        return None
    if not any(c.get("winner") for c in competitors):
        return None
    lines = [c.get("linescores") or [] for c in competitors]
    sets = []
    for a, b in zip(*lines):
        sets.append([a.get("value"), b.get("value"), a.get("tiebreak"), b.get("tiebreak")])
    note = " ".join(n.get("text", "") for n in raw.get("notes") or [])
    return {
        "round": (raw.get("round") or {}).get("displayName"),
        "date": _pacific(raw.get("date")),
        "players": [[str((c.get("athlete") or {}).get("id") or c.get("id") or ""),
                     (c.get("athlete") or {}).get("displayName")] for c in competitors],
        "winner": 0 if competitors[0].get("winner") else 1,
        "sets": sets,
        "retired": bool(re.search(r"\bret\b|retired", note, re.I)),
    }


def _espn_season(tour: str, year: int) -> list[dict[str, Any]]:
    cached = _read_disk(tour, year)
    if cached is not None:
        return cached
    url = _SCOREBOARD.format(tour=tour, year=year, limit=_SCOREBOARD_LIMIT)
    raw, err = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter, timeout=180)
    if err:
        raise SeasonError(f"ESPN request failed: {err.get('message', 'unknown error')}")
    data = json.loads(raw.decode("utf-8"))
    if len(data.get("events") or []) >= _SCOREBOARD_LIMIT:
        raise SeasonError(f"ESPN's {tour.upper()} {year} scoreboard returned {_SCOREBOARD_LIMIT} events, the most it "
                          "was asked for, so the season may be cut short; no results are given rather than a short "
                          "season.")
    events = []
    for event in data.get("events") or []:
        group = next((g for g in event.get("groupings") or [] if (g.get("grouping") or {}).get("displayName") ==
                      _SINGLES[tour]), None)
        if not group:
            continue
        venue = next(((c.get("venue") or {}).get("fullName") for c in group.get("competitions") or []
                      if (c.get("venue") or {}).get("fullName")), "") or ""
        matches = [m for m in (_compact_match(c) for c in group.get("competitions") or []) if m]
        events.append({"event_id": event.get("id"), "name": event.get("name"), "start": _pacific(event.get("date")),
                       "city": venue.split(",")[0].strip(), "matches": matches})
    _write_disk(tour, year, events)
    return events


# ---------------------------------------------------------------- tier and surface


def _level(label: str) -> str:
    text = label.lower()
    if "grand slam" in text:
        return "grand_slam"
    if re.match(r"(?:(?:atp|wta) )?finals\b", text):
        return "finals"
    match = re.search(r"\b(1000|500|250|125)\b", text)
    return match.group(1) if match else "other"


def _wta_tournaments(year: int) -> list[dict[str, Any]]:
    """Every WTA tournament of the year, read page by page up to the total the API reports.

    Without a total, pages are read until one is empty, shorter than a full page, or only repeats tournaments
    already read; a tournament on two pages counts once.
    """
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    total = None
    for page in range(_WTA_MAX_PAGES):
        query = urllib.parse.urlencode({"page": page, "pageSize": _WTA_PAGE_SIZE, "from": f"{year}-01-01",
                                        "to": f"{year}-12-31", "excludeLevels": "ITF"})
        _, payload, _ = _wta._fetch(f"tournaments/?{query}", "content")
        info = payload.get("pageInfo") or {}
        if isinstance(info.get("numEntries"), int):
            total = info["numEntries"]
        content = payload["content"]
        new = [item for item in content if json.dumps(item, sort_keys=True) not in seen]
        seen |= {json.dumps(item, sort_keys=True) for item in new}
        items.extend(new)
        if not new or (total is not None and len(items) >= total):
            break
        if total is None and len(content) < _WTA_PAGE_SIZE:
            break
    if total is not None and len(items) < total:
        raise SeasonError(f"the WTA API listed {len(items)} of its {total} tournaments for {year}")
    rows = []
    for item in items:
        group = item.get("tournamentGroup") or {}
        surface = (item.get("surface") or "").lower() or None
        rows.append({"name": group.get("name") or item.get("title"), "city": _fold(item.get("city")),
                     "start": item.get("startDate"), "level_label": group.get("level") or item.get("level") or "",
                     "surface": surface, "indoor": item.get("inOutdoor") == "I"})
    return rows


_WIKI_CELL = re.compile(
    r"\[\[([^|\]]+)(?:\|([^\]]+))?\]\]\s*<br\s*/?>\s*(.*?)<br\s*/?>\s*"
    r"((?:Grand Slam|ATP (?:Tour )?(?:Masters )?\d+|ATP Finals|United Cup|Davis Cup|Laver Cup|Next Gen)[^<]*)<br\s*/?>\s*"
    r"(Hard|Clay|Grass|Carpet)([^<\n]*)", re.I)


def _wiki_agent() -> str:
    try:
        release = version("sports-skills")
    except PackageNotFoundError:
        release = "dev"
    return f"sports-skills/{release} (https://github.com/machina-sports/sports-skills)"


def _atp_tournaments(year: int) -> list[dict[str, Any]]:
    query = urllib.parse.urlencode({"action": "parse", "page": f"{year} ATP Tour", "prop": "wikitext",
                                    "format": "json", "formatversion": 2, "redirects": 1})
    raw, err = _http_fetch(f"{_WIKIPEDIA}?{query}", headers={"User-Agent": _wiki_agent()})
    if err:
        raise SeasonError(f"Wikipedia request failed: {err.get('message', 'unknown error')}")
    text = json.loads(raw.decode("utf-8")).get("parse", {}).get("wikitext") or ""
    headers = [(m.start(), _MONTHS.index(m.group(1).lower()) + 1)
               for m in re.finditer(r"===\s*(" + "|".join(_MONTHS) + r")\s*===", text, re.I)]
    rows = []
    for m in _WIKI_CELL.finditer(text):
        title, shown, place, label, surface, extra = m.groups()
        month = next((mo for pos, mo in reversed(headers) if pos < m.start()), None)
        place = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", place)
        rows.append({"name": shown or re.sub(r"^\d{4} ", "", title), "title": title,
                     "city": _fold(place.split(",")[0]), "month": month, "level_label": label.strip(),
                     "surface": surface.lower(), "indoor": "indoor" in extra.lower()})
    return rows


# A calendar entry this far from ESPN's start is another event. ESPN dates an
# event from its qualifying rounds, up to about ten days before the main draw.
_PLACE_WINDOW_DAYS = 14


def _place(event: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The calendar entry for an ESPN event, or None.

    Candidates share ESPN's city or a name word, and must fall in the same
    weeks: by start date (WTA) or by month, adjacent months allowed (ATP),
    December next to January.
    A city alone is not enough (Wimbledon and Queen's are both London; the
    Paris Masters is listed in Nanterre), and a name alone is not either
    (Rome hosts a WTA 1000 and a WTA 125). Among those, the most shared name
    words win, then the same city, then the nearest date.
    """
    city = _fold(event["city"])
    words = _words(event["name"])
    start = event.get("start") or ""
    if not start:
        return None
    day = date.fromisoformat(start)

    def gap(c):
        if c.get("start"):
            return abs((date.fromisoformat(c["start"]) - day).days)
        if c.get("month"):
            # Circular: an event dated late December starts the January swing.
            months = min(abs(c["month"] - day.month), 12 - abs(c["month"] - day.month))
            return 0 if months == 0 else (_PLACE_WINDOW_DAYS if months == 1 else 31 * months)
        return None

    def same_city(c):
        return bool(c["city"]) and (c["city"] == city or city in c["city"].split())

    def overlap(c):
        return len(words & (_words(c["name"]) | _words(c.get("title"))))

    pool = []
    for c in candidates:
        distance = gap(c)
        if distance is None or distance > _PLACE_WINDOW_DAYS:
            continue
        if same_city(c) or words & _words(c["name"]):
            pool.append((-overlap(c), not same_city(c), distance, c))
    if not pool:
        return None
    return min(pool, key=lambda row: row[:3])[3]


def _season(tour: str, year: int) -> tuple[list[dict[str, Any]], list[str]]:
    events = _espn_season(tour, year)
    warnings = []
    try:
        calendar = _wta_tournaments(year) if tour == "wta" else _atp_tournaments(year)
    except Exception as exc:  # noqa: BLE001 — results still work without tiers
        calendar = []
        warnings.append(f"No {tour.upper()} tier/surface calendar ({exc}); level and surface are unknown.")
    unplaced = []
    for event in events:
        hit = _place(event, calendar) if calendar else None
        event["level_label"] = hit["level_label"] if hit else None
        event["level"] = _level(hit["level_label"]) if hit else None
        event["surface"] = hit["surface"] if hit else None
        event["indoor"] = hit["indoor"] if hit else None
        if calendar and not hit:
            unplaced.append(event["name"])
    if unplaced:
        warnings.append(f"No tier/surface found for: {', '.join(unplaced[:10])}.")
    return events, warnings


# ---------------------------------------------------------------- aggregation


def _is_tiebreak(s: list[Any]) -> bool:
    return s[2] is not None or s[3] is not None or {s[0], s[1]} == {7.0, 6.0} or {s[0], s[1]} == {7, 6}


def _won_set(s: list[Any], side: int) -> bool:
    return (s[side] or 0) > (s[1 - side] or 0)


def _score_text(sets: list[list[Any]], side: int) -> str:
    """Score from ``side``'s view, e.g. "7-6(5) 6-3": a tiebreak shows the set loser's points."""
    parts = []
    for s in sets:
        a, b = s[side], s[1 - side]
        if a is None or b is None:
            continue
        text = f"{int(a)}-{int(b)}"
        loser_tb = s[3 - side] if a > b else s[2 + side]
        if _is_tiebreak(s) and loser_tb is not None:
            text += f"({int(loser_tb)})"
        parts.append(text)
    return " ".join(parts)


def _rows(tour: str, events: list[dict[str, Any]], start: str, end: str, level: str, surface: str | None):
    for event in events:
        if level == "tour" and event.get("level") not in _TOUR_LEVELS:
            continue
        if level not in ("tour", "all") and event.get("level") != level:
            continue
        if surface and event.get("surface") != surface:
            continue
        best_of = 5 if tour == "atp" and event.get("level") == "grand_slam" else 3
        for match in event["matches"]:
            if not match["date"] or not (start <= match["date"] <= end):
                continue
            if "qualif" in (match["round"] or "").lower():
                continue
            yield event, match, best_of


def _player_table(matches):
    table: dict[str, dict[str, Any]] = {}
    for event, match, best_of in matches:
        sets = [s for s in match["sets"] if s[0] is not None and s[1] is not None]
        walkover = not sets
        tiebreaks = [s for s in sets if _is_tiebreak(s)]
        deciding = len(sets) == best_of and not match["retired"]
        for side in (0, 1):
            pid, name = match["players"][side]
            row = table.setdefault(pid or name, {
                "player_id": pid, "player": name, "matches": 0, "wins": 0, "losses": 0, "walkovers_won": 0,
                "straight_sets_wins": 0, "tiebreak_sets": 0, "tiebreak_sets_won": 0, "tiebreak_matches": 0,
                "deciding_sets": 0, "deciding_sets_won": 0, "titles": 0, "finals": 0})
            won = match["winner"] == side
            if walkover:
                row["walkovers_won"] += won
                continue
            row["matches"] += 1
            row["wins" if won else "losses"] += 1
            sets_lost = sum(1 for s in sets if _won_set(s, 1 - side))
            row["straight_sets_wins"] += won and sets_lost == 0 and not match["retired"]
            row["tiebreak_sets"] += len(tiebreaks)
            row["tiebreak_sets_won"] += sum(1 for s in tiebreaks if _won_set(s, side))
            row["tiebreak_matches"] += bool(tiebreaks)
            row["deciding_sets"] += deciding
            row["deciding_sets_won"] += deciding and won
            if (match["round"] or "").lower() == "final":
                row["finals"] += 1
                row["titles"] += won
    for row in table.values():
        pct = lambda a, b: round(100 * a / b, 1) if b else None  # noqa: E731
        row["win_pct"] = pct(row["wins"], row["matches"])
        row["tiebreak_set_pct"] = pct(row["tiebreak_sets_won"], row["tiebreak_sets"])
        row["deciding_set_pct"] = pct(row["deciding_sets_won"], row["deciding_sets"])
    return list(table.values())


def _date(value: Any, what: str) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise SeasonError(f"Invalid {what} {value!r}. Use YYYY-MM-DD.")
    return text


@_guard
def get_season_results(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    tour = str(params.get("tour") or "").lower()
    if tour not in _SINGLES:
        raise SeasonError("tour is required: atp or wta.")
    today = date.today().isoformat()
    start = _date(params.get("start_date"), "start_date") or f"{today[:4]}-01-01"
    end = _date(params.get("end_date"), "end_date") or today
    if start > end:
        raise SeasonError(f"start_date {start} is after end_date {end}.")
    if int(end[:4]) - int(start[:4]) > 2:
        raise SeasonError("The window may span at most three calendar years.")
    level = str(params.get("level") or "tour").lower().replace(" ", "_")
    if level not in _LEVELS:
        raise SeasonError(f"Invalid level {level!r}. Use tour, all, grand_slam, 1000, 500, 250 or 125.")
    surface = str(params.get("surface") or "").lower() or None
    if surface and surface not in _SURFACES:
        raise SeasonError(f"Invalid surface {surface!r}. Use hard, clay, grass or carpet.")
    group = str(params.get("group_by") or "player").lower()
    if group not in _GROUPS:
        raise SeasonError(f"Invalid group_by {group!r}. Use player, match or tournament.")
    try:
        min_matches = int(params.get("min_matches") or 0)
    except (TypeError, ValueError):
        raise SeasonError(f"min_matches must be a number, got {params.get('min_matches')!r}.") from None
    player = _fold(params.get("player")) or None
    opponent = _fold(params.get("opponent")) or None

    events, warnings = [], []
    for year in range(int(start[:4]), int(end[:4]) + 1):
        season, notes = _season(tour, year)
        events += season
        warnings += notes
    matches = list(_rows(tour, events, start, end, level, surface))

    def names(match):
        return [_fold(p[1]) for p in match["players"]]

    def involves(match, who):
        return any(who == n or set(who.split()) <= set(n.split()) for n in names(match))

    if player:
        matches = [m for m in matches if involves(m[1], player)]
    if opponent:
        matches = [m for m in matches if involves(m[1], opponent)]

    if group == "player":
        rows = [r for r in _player_table(matches) if r["matches"] >= min_matches]
        if player and not opponent:
            rows = [r for r in rows if involves({"players": [[r["player_id"], r["player"]]]}, player)]
        default_sort, identity = "wins", ("player_id", "player")
    elif group == "match":
        rows = []
        for event, match, _ in matches:
            side = match["winner"]
            rows.append({"date": match["date"], "tournament": event["name"], "level": event.get("level"),
                         "surface": event.get("surface"), "round": match["round"],
                         "winner": match["players"][side][1], "loser": match["players"][1 - side][1],
                         "score": _score_text(match["sets"], side) or "walkover",
                         "retired": match["retired"], "sets": len([s for s in match["sets"] if s[0] is not None])})
        rows.sort(key=lambda r: r["date"], reverse=True)
        default_sort, identity = None, ("date", "tournament")
    else:
        by_event: dict[str, dict[str, Any]] = {}
        for event, match, _ in matches:
            row = by_event.setdefault(event["event_id"], {
                "tournament": event["name"], "city": event["city"], "start": event["start"],
                "level": event.get("level"), "level_label": event.get("level_label"),
                "surface": event.get("surface"), "matches": 0, "champion": None, "runner_up": None,
                "final_date": None, "final_score": None})
            row["matches"] += 1
            if (match["round"] or "").lower() == "final":
                side = match["winner"]
                row.update(champion=match["players"][side][1], runner_up=match["players"][1 - side][1],
                           final_date=match["date"], final_score=_score_text(match["sets"], side))
        rows = sorted(by_event.values(), key=lambda r: r["start"] or "")
        default_sort, identity = None, ("tournament",)

    shaping = {**params, "limit": params.get("limit") or (25 if group == "player" else 50)}
    if default_sort and not params.get("sort_by"):
        shaping["sort_by"] = default_sort
    shaped, meta = shape_rows(rows, shaping, identity=identity)
    result = {
        "source": "espn", "tier_source": "WTA API" if tour == "wta" else "Wikipedia (ATP Tour calendar)",
        "tour": tour, "start_date": start, "end_date": end, "level": level, "surface": surface,
        "group_by": group, "matches_counted": len(matches), "rows": shaped, **meta,
        "notes": ("Main-draw singles only (qualifying excluded); match dates are US Pacific, both ends inclusive. "
                  "level=tour means Grand Slams, 1000/500/250 events and the year-end Finals. Walkovers are not matches; a deciding "
                  "set is the final set of a match that went the distance (best of 5 at ATP Grand Slams, else 3), "
                  "and a tiebreak set is one decided by a tiebreak."),
    }
    if warnings:
        result["warnings"] = warnings
    return result
