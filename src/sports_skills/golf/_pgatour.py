"""PGA Tour strokes-gained leaderboards from pgatour.com's public stat pages.

ESPN carries no strokes-gained data. pgatour.com's stat detail pages are
rendered on the server with the full leaderboard in the page's Next.js data,
so one plain page request serves a whole stat. The page always shows the
current season through the latest processed event; there is no season or
date window.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from sports_skills._espn_base import RateLimiter, _cache_get, _cache_set, _http_fetch
from sports_skills._shaping import ShapingError, shape_rows

logger = logging.getLogger("sports_skills.golf.pgatour")

_PAGE_URL = "https://www.pgatour.com/stats/detail/{stat_id}"
_HEADERS = {"User-Agent": "Mozilla/5.0 (sports-skills)"}
_rate_limiter = RateLimiter(max_tokens=2, refill_rate=1.0)
_TTL = 3600

_STATS = {
    "total": "02675",
    "tee_to_green": "02674",
    "off_the_tee": "02567",
    "approach": "02568",
    "around_the_green": "02569",
    "putting": "02564",
}
# Column headers abbreviate the category ("Total SG:APP").
_ABBREVIATIONS = {
    "T": "total",
    "T2G": "tee_to_green",
    "OTT": "off_the_tee",
    "APP": "approach",
    "ARG": "around_the_green",
    "P": "putting",
}
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def _column(header: str) -> str:
    """'Avg' -> avg, 'Measured Rounds' -> measured_rounds, 'Total SG:APP' -> total_sg_approach."""
    match = re.fullmatch(r"Total SG:(\w+)", header.strip())
    if match:
        return f"total_sg_{_ABBREVIATIONS.get(match.group(1), match.group(1).lower())}"
    return re.sub(r"\W+", "_", header.strip().lower()).strip("_")


def _number(text: Any) -> Any:
    if text in (None, ""):
        return None
    cleaned = str(text).replace(",", "")
    try:
        number = float(cleaned)
    except ValueError:
        return text
    return int(number) if number.is_integer() and "." not in cleaned else number


def _stat_details(stat_id: str) -> dict[str, Any] | None:
    cache_key = f"pgatour:stat:{stat_id}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    raw, err = _http_fetch(_PAGE_URL.format(stat_id=stat_id), headers=_HEADERS, rate_limiter=_rate_limiter)
    if err:
        raise RuntimeError(err.get("message", "request failed"))
    match = _NEXT_DATA.search(raw.decode("utf-8", errors="replace"))
    if not match:
        return None
    queries = json.loads(match.group(1)).get("props", {}).get("pageProps", {}).get("dehydratedState", {}).get("queries", [])
    for query in queries:
        key = query.get("queryKey") or []
        data = (query.get("state") or {}).get("data")
        # The season-to-date table, not the single-event one.
        if key and key[0] == "statDetails" and data and data.get("statType") == "YTD":
            _cache_set(cache_key, data, ttl=_TTL)
            return data
    return None


def get_strokes_gained(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    stat = str(params.get("stat") or "total").lower().strip()
    if stat not in _STATS:
        return {"error": True, "message": f"Invalid stat {stat!r}. Use one of: {', '.join(_STATS)}."}
    min_rounds = params.get("min_rounds") or 0
    try:
        min_rounds = int(min_rounds)
    except (TypeError, ValueError):
        return {"error": True, "message": f"min_rounds must be a number, got {min_rounds!r}."}

    try:
        data = _stat_details(_STATS[stat])
    except Exception as exc:  # noqa: BLE001 — surface, never crash the agent
        logger.debug("pgatour stat page failed", exc_info=True)
        return {"error": True, "message": f"pgatour.com request failed: {exc}"}
    if not data:
        return {"error": True, "message": "pgatour.com did not return the strokes-gained table."}

    rows = []
    for player in data.get("rows") or []:
        if player.get("__typename") != "StatDetailsPlayer":
            continue
        row = {
            "rank": player.get("rank"),
            "player_id": player.get("playerId"),
            "player": player.get("playerName"),
            "country": player.get("country"),
        }
        for item in player.get("stats") or []:
            row[_column(item.get("statName", ""))] = _number(item.get("statValue"))
        if (row.get("measured_rounds") or 0) >= min_rounds:
            rows.append(row)

    try:
        shaped, meta = shape_rows(rows, params, identity=("player_id", "player"))
    except ShapingError as exc:
        return {"error": True, "message": str(exc)}
    return {
        "provider": "pgatour.com",
        "stat": stat,
        "title": data.get("statTitle"),
        "season": data.get("year"),
        "through": data.get("lastProcessed"),
        "players": shaped,
        "count": len(shaped),
        **meta,
        "notes": (
            "Season to date through the latest processed event only. avg is strokes gained per "
            "measured round (total over measured rounds); rounds without ShotLink tracking, "
            "such as several majors, are not counted."
        ),
    }
