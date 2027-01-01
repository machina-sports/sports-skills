"""Markets orchestration — connects ESPN schedules with prediction markets.

Bridges ESPN live schedules (NBA, NFL, MLB, NHL, WNBA, CFB, CBB) with
Kalshi and Polymarket prediction markets. Provides entity matching,
odds normalization, and cross-platform search.

Uses stdlib only (difflib for fuzzy matching). Network calls go through
the existing kalshi, polymarket, and sport-specific modules.
"""

from __future__ import annotations

import collections
import contextvars
import copy
import difflib
import functools
import itertools
import json
import logging
import math
import os
import re
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date as dt_date
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sports_skills import _espn_base, _shared_cache
from sports_skills._espn_base import ESPN_STATUS_MAP, incomplete_page, plain_score, play_began
from sports_skills._two_way_book import buy_prices

logger = logging.getLogger("sports_skills.markets")


# ============================================================
# 2A. Sport-to-Platform Mapping Tables
# ============================================================

KALSHI_SERIES = {
    # US sports
    "nfl": "KXNFL",
    "nba": "KXNBA",
    "mlb": "KXMLB",
    "nhl": "KXNHL",
    "wnba": "KXWNBA",
    "cfb": "KXNCAAF",
    "cbb": "KXNCAAMB",
    # Football
    "epl": "KXEPLGAME",
    "ucl": "KXUCL",
    "laliga": "KXLALIGA",
    "bundesliga": "KXBUNDESLIGA",
    "seriea": "KXSERIEA",
    "ligue1": "KXLIGUE1",
    "mls": "KXMLSGAME",
    # FIFA World Cup 2026 match winners. The kalshi module's KALSHI_SERIES
    # covers the full set of WC series (winner, groups, futures); this
    # single-ticker map points at the match-market series.
    "worldcup": "KXWCGAME",
}

# Maps common sport codes to Polymarket sport codes for the /sports endpoint.
# Polymarket covers far more leagues; these are the shared ones.
POLYMARKET_SPORTS = {
    # US sports (shared with ESPN)
    "nfl": "nfl",
    "nba": "nba",
    "mlb": "mlb",
    "nhl": "nhl",
    "wnba": "wnba",
    "cfb": "cfb",
    "cbb": "cbb",
    # Football
    "epl": "epl",
    "ucl": "ucl",
    "laliga": "lal",
    "bundesliga": "bun",
    "seriea": "sea",
    "ligue1": "fl1",
    "mls": "mls",
    # FIFA World Cup 2026 (Polymarket series 11433)
    "worldcup": "fifwc",
}

SCOREBOARD_SPORTS = {"nfl", "nba", "mlb", "nhl", "wnba", "cfb", "cbb"}
_DASHBOARD_STATES = {
    "not_started", "scheduled", "live", "in_progress", "halftime", "period_break", "1st_half", "2nd_half"
}

# Meta-sports fan out across multiple league codes when the caller wants
# "all of X" rather than a single league. The classic case is football: both
# Polymarket and Kalshi list per-league markets (EPL, UCL, …) plus tournament
# markets (FIFA World Cup, qualifiers) that aren't sport-tagged on either
# venue's API and are only reachable via keyword search. A `sport="football"`
# query against `get_sport_markets` should surface all of those at once.
META_SPORTS = {
    "football": {
        # Per-league codes that already exist in KALSHI_SERIES / POLYMARKET_SPORTS.
        "leagues": ["epl", "ucl", "laliga", "bundesliga", "seriea", "ligue1", "mls", "worldcup"],
        # Polymarket keyword fallbacks — these surface tournament markets that
        # aren't tagged with a sport code (FIFA World Cup futures, qualifiers,
        # international friendlies). "FIFA" is the discriminating keyword that
        # appears in every World-Cup market title.
        "polymarket_keywords": ["FIFA"],
    },
}

# Common aliases — accept these as synonyms for the canonical META_SPORTS key.
META_SPORT_ALIASES = {
    "soccer": "football",
}

# ESPN sport module name → SPORT_PATH mapping (for reference)
_SPORT_MODULES = {
    "nfl": "nfl",
    "nba": "nba",
    "mlb": "mlb",
    "nhl": "nhl",
    "wnba": "wnba",
    "cfb": "cfb",
    "cbb": "cbb",
}


# ============================================================
# 2B. Entity Matching (stdlib difflib.SequenceMatcher)
# ============================================================

_PUNCT_RE = re.compile(r"[^\w\s]")
_SPACE_RE = re.compile(r"\s+")

MATCH_THRESHOLD = 0.55


def _normalize_name(name: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    name = name.lower()
    name = _PUNCT_RE.sub("", name)
    name = _SPACE_RE.sub(" ", name).strip()
    return name


def _match_score(query: str, candidate: str) -> float:
    """0-1 similarity. Substring containment = fast path (0.85+)."""
    nq = _normalize_name(query)
    nc = _normalize_name(candidate)

    if not nq or not nc:
        return 0.0

    # Exact match
    if nq == nc:
        return 1.0

    # Substring containment — common case like "Chiefs" in "Kansas City Chiefs"
    if nq in nc or nc in nq:
        shorter = min(len(nq), len(nc))
        longer = max(len(nq), len(nc))
        return 0.85 + 0.15 * (shorter / longer)

    # SequenceMatcher for fuzzy matching
    return difflib.SequenceMatcher(None, nq, nc).ratio()


def _best_matches(query: str, candidates: list[dict], key: str, limit: int = 5) -> list[dict]:
    """Return candidates sorted by match score, filtered by threshold."""
    scored = []
    for item in candidates:
        text = item.get(key, "")
        score = _match_score(query, text)
        if score >= MATCH_THRESHOLD:
            scored.append((score, item))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in scored[:limit]]


# ============================================================
# Response Helpers
# ============================================================


def _success(data, message=""):
    return {"status": True, "data": data, "message": message}


def _error(message, data=None):
    return {"status": False, "data": data, "message": message}


def _success_partial(data, warnings, message=""):
    """status=True as long as at least one source returned data. Failures go in data.warnings."""
    if warnings:
        data["warnings"] = warnings
    return {"status": True, "data": data, "message": message}


# ============================================================
# 2C. Schedule Fetching Abstraction
# ============================================================


def _load_sport_module(sport: str):
    """Lazy-import a sport module. Returns the module or None."""
    try:
        if sport == "nfl":
            from sports_skills import nfl

            return nfl
        elif sport == "nba":
            from sports_skills import nba

            return nba
        elif sport == "mlb":
            from sports_skills import mlb

            return mlb
        elif sport == "nhl":
            from sports_skills import nhl

            return nhl
        elif sport == "wnba":
            from sports_skills import wnba

            return wnba
        elif sport == "cfb":
            from sports_skills import cfb

            return cfb
        elif sport == "cbb":
            from sports_skills import cbb

            return cbb
    except ImportError:
        return None
    return None


def _extract_games(sport: str, scoreboard_data: dict) -> list[dict]:
    """Extract normalized game dicts from a scoreboard response."""
    if not scoreboard_data.get("status"):
        return []

    data = scoreboard_data.get("data", {})
    events = data.get("events", [])
    games = []

    for event in events:
        competitors = event.get("competitors", [])
        home = {}
        away = {}
        for c in competitors:
            team = c.get("team", {})
            entry = {
                "name": team.get("name", ""),
                "abbreviation": team.get("abbreviation", ""),
                "id": team.get("id", ""),
                "location": team.get("location", ""),
                "mascot": team.get("mascot", ""),
                "short_name": team.get("short_name", ""),
                "score": c.get("score"),
                "record": c.get("record"),
                "rank": c.get("rank"),
                "winner": c.get("winner"),
            }
            if c.get("home_away") == "home":
                home = entry
            elif c.get("home_away") == "away":
                away = entry

        espn_odds = event.get("odds", {})

        games.append(
            {
                "sport": sport,
                "event_id": event.get("id", ""),
                "name": event.get("name", ""),
                "short_name": event.get("short_name", ""),
                "start_time": event.get("start_time", ""),
                "status": event.get("status", ""),
                "status_detail": event.get("status_detail", ""),
                "neutral_site": event.get("neutral_site") is True,
                "home": home,
                "away": away,
                "broadcasts": event.get("broadcasts") or [],
                "event_note": event.get("event_note") or "",
                "espn_odds": espn_odds,
            }
        )

    return games


def _open_events(scoreboard: dict) -> list[dict]:
    events = (scoreboard.get("data") or {}).get("events") or []
    return [event for event in events if event.get("status") not in ("closed", "cancelled", "postponed")]


def _fetch_schedule(sport: str, date: str | None, warnings: list[str] | None = None) -> list[dict]:
    """Lazy-import sport module, call get_scoreboard(date=...), extract games."""
    mod = _load_sport_module(sport)
    if mod is None:
        if warnings is not None:
            warnings.append(f"Could not load module for sport '{sport}'")
        return []

    now = datetime.now(ZoneInfo("America/New_York"))
    kwargs = {}
    if date:
        kwargs["date"] = date
    elif sport == "nba":
        # The undated NBA CDN feed exposes games, not ESPN event identities.
        # A West Coast game ends after midnight in the East, on the day before.
        kwargs["date"] = (now - timedelta(hours=5)).date().isoformat()

    try:
        result = mod.get_scoreboard(**kwargs)
        if not date and result.get("status") and not _open_events(result):
            # ESPN's own page keeps a finished night until the US morning, and the NFL's week until Wednesday.
            data = result.get("data") or {}
            week = (data.get("week") or {}).get("number")
            season_type = str((data.get("season") or {}).get("type") or "")
            candidates = [{"date": now.date().isoformat()}]
            if sport == "nfl" and week:
                # The scoreboard numbers postseason weeks from 1; the unified week after it is 18 on.
                last = max(getattr(mod, "_POSTSEASON_WEEK_MAP", None) or {23: 5})
                if season_type == "2":
                    candidates = [{"week": week + 1}]
                elif season_type == "3":
                    # Nothing follows the Super Bowl; an empty week (the Pro Bowl gap) is skipped, not shown.
                    candidates = [{"week": w} for w in range(week + 19, last + 1)]
                else:
                    candidates = []
                    if warnings is not None:
                        warnings.append(f"Could not tell which nfl week follows week {week} of season type {season_type or 'unknown'}")
            for later in candidates:
                if later == kwargs:
                    continue
                label = f"week {later['week']}" if "week" in later else later["date"]
                try:
                    following = mod.get_scoreboard(**later)
                except Exception as exc:
                    # The finished games are still shown, but the next slate is unknown, not empty.
                    logger.warning("Failed to fetch %s %s scoreboard: %s", sport, label, exc)
                    if warnings is not None:
                        warnings.append(f"Failed to fetch {sport} {label}: {exc}")
                    break
                if _open_events(following):
                    result = following
                    break
                if following and not following.get("status"):
                    if warnings is not None:
                        warnings.append(
                            f"Failed to fetch {sport} {label}: {following.get('message') or 'scoreboard unavailable'}"
                        )
                    break
    except Exception as exc:
        logger.warning("Failed to fetch %s scoreboard: %s", sport, exc)
        if warnings is not None:
            warnings.append(f"Failed to fetch {sport}: {exc}")
        return []

    if not result.get("status") and warnings is not None:
        warnings.append(f"Failed to fetch {sport}: {result.get('message') or 'scoreboard unavailable'}")
    elif warnings is not None:
        data = result.get("data") or {}
        events = data.get("events") or []
        event_ids = [str(event.get("id") or "").strip() for event in events]
        if (
            incomplete_page(data)
            or incomplete_page({**result, "events": events})
            or len(set(event_ids)) != len(event_ids)
            or any(not event_id or event_id == "None" for event_id in event_ids)
            or any(
                len(event.get("competitors") or []) != 2
                or {row.get("home_away") for row in event["competitors"]} != {"home", "away"}
                or (event.get("status") in _DASHBOARD_STATES and event.get("completed"))
                for event in events
            )
        ):
            warnings.append(f"Incomplete {sport} schedule")
    return _extract_games(sport, result)


def _fetch_all_schedules(
    sports: list[str], date: str | None, incomplete: set[str] | None = None
) -> tuple[list[dict], list[str]]:
    """Every sport's games of the day, read side by side and kept in order. Returns (games, warnings)."""
    all_games = []
    warnings = []

    said: dict[str, list[str]] = {sport: [] for sport in sports}
    known = [sport for sport in said if sport in SCOREBOARD_SPORTS]
    reads = _run_parallel([functools.partial(_fetch_schedule, sport, date, said[sport]) for sport in known])
    read = dict(zip(known, reads))
    for sport in said:
        if sport not in read:
            warnings.append(f"Unknown sport '{sport}', skipping")
            continue
        games, exc = read[sport]
        all_games.extend(games or [])
        if exc is not None:
            said[sport].append(f"Failed to fetch {sport}: {exc}")
        warnings.extend(said[sport])
        if incomplete is not None and said[sport]:
            incomplete.add(sport)

    return all_games, warnings


# Venue searches are network-bound and independent: each venue has its own
# thread-safe rate limiter and cache, so they run side by side. Results are
# always read back in submission order, so output order never depends on
# which venue answered first.
_VENUE_WORKERS = 12


def _run_parallel(calls: list) -> list:
    """Run zero-argument callables concurrently; return (result, exception) pairs in order."""
    if not calls:
        return []

    def _guard(call):
        try:
            return call(), None
        except Exception as exc:  # each venue's failure is reported by its caller
            return None, exc

    if len(calls) == 1:
        return [_guard(calls[0])]
    # Each call runs in a copy of this context, so the Kalshi page budget of the
    # public call under way (kalshi.one_page_budget) is the one its threads spend.
    calls = [functools.partial(contextvars.copy_context().run, call) for call in calls]
    with ThreadPoolExecutor(max_workers=min(_VENUE_WORKERS, len(calls))) as pool:
        return list(pool.map(_guard, calls))


def _one_kalshi_budget(fn):
    """One Kalshi page budget for the whole public call, shared by every read it causes."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        from sports_skills.kalshi._connector import one_page_budget

        with one_page_budget():
            return fn(*args, **kwargs)

    return wrapper


# ============================================================
# 2D. Cross-Platform Entity Search
# ============================================================


def _note(report: dict | None, transport: str, detail: str = "") -> None:
    """Record how a source search actually went, for callers that care.

    The search helpers collapse "the provider is down", "the provider answered
    an error" and "there are genuinely no markets" into an empty list. A caller
    reporting per-source completeness cannot tell those apart afterwards, so an
    optional ``report`` dict carries the transport outcome out of band —
    existing callers that pass nothing are unaffected.
    """
    if report is not None:
        report["transport"] = transport
        report["detail"] = detail


def _market_open(market: dict, event: dict | None = None) -> bool:
    """An explicit contract state always wins over a legacy event-only status."""
    status = market.get("status", (event or {}).get("status"))
    return isinstance(status, str) and status.lower() in ("active", "open")


def _kalshi_cents(value) -> bool:
    """The compact search API reports whole cents, including a valid one-cent bid."""
    return type(value) in (int, float) and 0 < value < 100 and int(value) == value


def _buy_price(other_bid) -> float | None:
    """What one side costs in cents: 100 less the best bid on the other side, or None when nobody bids it."""
    return round(100 - other_bid, 2) if type(other_bid) in (int, float) and 0 < other_bid < 100 else None


def _bids_as_sent(yes_bid, no_bid) -> bool:
    """Whether a book gives no buy price: no bid on either side, or bids that add up to more than 100."""
    yes_price, no_price = _buy_price(no_bid), _buy_price(yes_bid)
    if yes_price is None or no_price is None:
        return yes_price is None and no_price is None
    return yes_bid + no_bid > 100


def _yes_priced(market: dict) -> bool:
    """Whether a contract has a YES price in (0, 100): a book with only NO for sale has none, and is not listed by it."""
    price = market.get("yes_price")
    return type(price) in (int, float) and 0 < price < 100


def _middle(market: dict) -> float:
    """The middle of a contract's market in cents, or its one price: what it costs says more of a thin book than of the chance.

    A book with only YES for sale has no middle, and is ranked at its YES buy price, which is at or above
    the middle it would have: no midpoint is made up for it.
    """
    yes, no = market["yes_price"], market.get("no_price")
    return (yes + 100 - no) / 2 if no else yes


def _tie_order(market: dict) -> tuple:
    """How rows tied on the middle (to 4 decimals) are ordered: the narrower spread, then the title and ticker.

    A book with one side for sale has no spread and comes after the others it ties with.
    """
    no = market.get("no_price")
    return (round(market["yes_price"] + no - 100, 4) if no else math.inf), market.get("title", ""), market.get("ticker", "")


def _unique_dashboard_rows(rows: list[dict]) -> list[dict]:
    """Resolve repeated contracts before either dashboard view consumes them.

    A missing or endpoint quote cannot overwrite a live bid. Contradictory
    states or two usable prices for one ticker invalidate that ticker entirely.
    Keep unrelated rows and their source order, including unpriced listings.
    """
    selected = {}
    conflicts = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        ticker = row.get("ticker")
        if not isinstance(ticker, str) or not ticker:
            continue
        prior = selected.get(ticker)
        if prior is None:
            selected[ticker] = row
        elif prior.get("status") != row.get("status") and not (_market_open(prior) and _market_open(row)):
            conflicts.add(ticker)
        elif _kalshi_cents(row.get("yes_price")):
            if not _kalshi_cents(prior.get("yes_price")):
                selected[ticker] = row
            else:
                conflicts.add(ticker)
    return [row for ticker, row in selected.items() if ticker not in conflicts]


class _KalshiGaps:
    """Each Kalshi list one answer read only in part (``cut``) or not at all (``failed``), and why."""

    def __init__(self):
        self.cut: dict[str, None] = {}
        self.failed: dict[str, None] = {}
        self._lock = threading.Lock()

    def add(self, cut=(), failed=()) -> None:
        with self._lock:
            self.cut.update(dict.fromkeys(cut))
            self.failed.update(dict.fromkeys(failed))

    def view(self) -> dict:
        """``{"cut": [...], "failed": [...]}``, each reason once; {} when every list was read whole."""
        with self._lock:
            # A read of one list that failed says only the error ("HTTP 503 ..."); a read of
            # several names the list ("KXNBAGAME failed: HTTP 503 ..."). The named one says both.
            failed = [why for why in self.failed if not any(other.endswith(f" failed: {why}") for other in self.failed)]
            return {key: list(found) for key, found in (("cut", self.cut), ("failed", failed)) if found}


#: The gaps of the answer under way (``_kalshi_gap_scope``), shared by the threads it starts.
_KALSHI_GAPS = contextvars.ContextVar("markets_kalshi_gaps", default=None)


def _kalshi_gap_scope(fn):
    """Every public markets answer that reads Kalshi: what its reads left out is collected
    (an outer answer gets it too) and said once, in data as ``listing_gaps`` and in the
    message. An answer with a gap is never cached (``_cacheable_odds``)."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        outer, gaps = _KALSHI_GAPS.get(), _KalshiGaps()
        token = _KALSHI_GAPS.set(gaps)
        try:
            result = fn(*args, **kwargs)
        finally:
            _KALSHI_GAPS.reset(token)
            if outer is not None:
                outer.add(gaps.cut, gaps.failed)
        _say_gaps(result, gaps.view())
        return result

    return wrapper


def _say_gaps(result, gaps: dict) -> None:
    """Put ``gaps`` in the answer's data and, each reason it does not already say, in its message."""
    if not gaps or not isinstance(result, dict):
        return
    data = result.get("data")
    if isinstance(data, dict):
        data["listing_gaps"] = gaps
    else:
        result["data"] = {"listing_gaps": gaps}
    message = str(result.get("message") or "")
    unsaid = {key: [why for why in gaps.get(key, []) if why not in message] for key in ("cut", "failed")}
    result["message"] = _with_listing_gaps(message, unsaid).strip()


def _with_listing_gaps(message: str, gaps: dict) -> str:
    """``message`` plus, once each, what Kalshi left unread: an answer built on a cut or
    failed listing says so where it is read first, not only in data. A cut counts whether
    or not anything matched."""
    if (gaps.get("cut") or gaps.get("failed")) and message and message.rstrip()[-1] not in ".!?:":
        message = message.rstrip() + "."
    if gaps.get("cut"):
        message += f" Kalshi listing read only in part: {'; '.join(gaps['cut'])}."
    if gaps.get("failed"):
        message += f" Kalshi could not be read: {'; '.join(gaps['failed'])}."
    return message


def _kalshi_gaps(result: dict) -> tuple[list[str], list[str]]:
    """(each list a Kalshi reply read only in part, and why; each list that failed, and why).

    Read from the reply's gap fields (``truncated_reasons``, ``failed_reasons``,
    ``matched``), never from its message.
    """
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    cut = [str(why) for why in data.get("truncated_reasons") or []]
    if data.get("matched"):
        cut.append(f"the first {data.get('count')} of {data['matched']} matches")
    return cut, [str(why) for why in data.get("failed_reasons") or []]


def _kalshi_gap(result: dict) -> str:
    """What a Kalshi reply that read some of its lists only in part left out, else ''.

    The lists and why ("KXNBAGAME Kalshi repeated a page cursor"), not the whole
    message: a note built on it would say "the listing is incomplete" twice.
    """
    cut, failed = _kalshi_gaps(result)
    return "; ".join([*failed, *cut])


def _record_kalshi(result: dict | None = None, failure: str = "") -> None:
    """Add what one Kalshi read left out to the answer under way: its gaps, or the whole
    read when it failed with none named (an outage)."""
    gaps = _KALSHI_GAPS.get()
    if gaps is None:
        return
    cut, failed = _kalshi_gaps(result or {})
    if failure or (result is not None and not result.get("status") and not cut and not failed):
        failed = [failure or (result or {}).get("message") or "Kalshi search failed"]
    gaps.add(cut, failed)


def _search_kalshi(
    entity: str,
    sport: str | None,
    report: dict | None = None,
    series_ticker: str | None = None,
    limit: int = 200,
) -> list[dict]:
    """Use kalshi.search_markets for sport-filtered search with fuzzy matching.

    With ``series_ticker`` only that series is read, in full, every match is
    kept (``limit`` is not applied), and ``entity`` may be empty to return
    every event in it.
    """
    try:
        from sports_skills import kalshi
    except ImportError:
        logger.warning("kalshi module not available")
        _note(report, "error", "kalshi module not available")
        return []

    try:
        if series_ticker:
            from sports_skills.kalshi._connector import _find_markets

            result = _find_markets(
                {"params": {"series_ticker": series_ticker, "sport": sport, "query": entity, "limit": limit}},
                cap=False,
            )
        else:
            # Every match, up to the public cap; a reply cut at it says so (``matched``).
            result = kalshi.search_markets(sport=sport, query=entity, limit=1000)
    except Exception as exc:
        logger.warning("Kalshi search failed: %s", exc)
        _note(report, "error", str(exc))
        _record_kalshi(failure=str(exc))
        return []

    down = not result.get("status") and not _kalshi_gap(result)
    # One list asked for by name and not read: the answer says which.
    _record_kalshi(result, f"{series_ticker} failed: {result.get('message')}" if down and series_ticker else "")
    if down:
        _note(report, "error", result.get("message", "Kalshi search returned an error"))
        return []
    # No match in a listing read only in part is a gap, not an outage: it is said as one.
    _note(report, "ok")

    data = result.get("data") or {}
    # Some lists failed or were not read to the end: what was found is returned, and the gap is said.
    if report is not None and _kalshi_gap(result):
        report["incomplete"] = _kalshi_gap(result)
        report["warnings"] = [{"message": report["incomplete"]}]
    markets = data.get("markets", [])
    if not isinstance(markets, list):
        markets = []

    # Group markets by event_ticker for consistent output
    events_map: dict[str, dict] = {}
    for m in markets:
        if not isinstance(m, dict):
            continue
        event_ticker = m.get("event_ticker", "")
        if not isinstance(event_ticker, str):
            continue
        status = str(m.get("status") or "").lower()
        if event_ticker not in events_map:
            events_map[event_ticker] = {
                "source": "kalshi",
                "event_ticker": event_ticker,
                "title": m.get("event_title", ""),
                "status": status,
                "price_unit": "cents",
                "markets": [],
            }
        elif events_map[event_ticker]["status"] != status:
            both_open = _market_open(events_map[event_ticker]) and _market_open(m)
            events_map[event_ticker]["status"] = "active" if both_open else "mixed"
        yes_bid, no_bid = m.get("yes_bid"), m.get("no_bid")
        # A buyer pays what the best bid on the other side leaves of a dollar.
        yes_price, no_price = _buy_price(no_bid), _buy_price(yes_bid)
        if _bids_as_sent(yes_bid, no_bid):
            # No bid on either side, or bids that cross: the bids or last price as they are.
            yes_price, no_price = m.get("yes_bid", m.get("last_price", 0)), m.get("no_bid", 0)
            if report is not None:
                report.setdefault("not_buy_prices", set()).add(m.get("ticker", ""))
        events_map[event_ticker]["markets"].append(
            {
                "ticker": m.get("ticker", ""),
                "title": m.get("title", ""),
                "subtitle": m.get("subtitle", ""),
                "status": status,
                # With one side bid, the other side has no seller: its price is None, not the bid.
                "yes_price": yes_price,
                "no_price": no_price,
                "volume": m.get("volume", 0),
            }
        )

    return list(events_map.values())


def _search_polymarket(
    entity: str, sport: str | None = None, report: dict | None = None, at_buy_prices: bool = False
) -> list[dict]:
    """Use polymarket.search_markets with sport filtering when available.

    ``at_buy_prices`` gives what a buyer pays, for a list shown as it is, and says so in ``price_kind``.
    Such a list also has the futures that Polymarket's own search finds. Without it, for the lookup of
    one game, each price is the middle of the market's order book.
    """
    try:
        from sports_skills import polymarket
    except ImportError:
        logger.warning("polymarket module not available")
        _note(report, "error", "polymarket module not available")
        return []

    try:
        kwargs = {"query": entity, "tag_id": 1, "lists_only": not at_buy_prices}
        # Use sport-based filtering for much better results
        if sport and sport in POLYMARKET_SPORTS:
            kwargs["sport"] = POLYMARKET_SPORTS[sport]
        result = polymarket.search_markets(**kwargs)
    except Exception as exc:
        logger.warning("Polymarket search failed: %s", exc)
        _note(report, "error", str(exc))
        return []

    if not result.get("status"):
        _note(report, "error", result.get("message", "Polymarket search returned an error"))
        return []
    _note(report, "ok")

    data = result.get("data", {})
    _note_partial(report, data)
    markets = data.get("markets", [])
    if not isinstance(markets, list):
        markets = []

    results = []
    for market in markets:
        buyable = at_buy_prices and bool(market.get("outcomes")) and all(o.get("buy_price") for o in market["outcomes"])
        # Outcomes come from the normalized market structure
        outcomes = []
        for o in market.get("outcomes", []):
            outcomes.append(
                {
                    "token_id": o.get("clob_token_id", ""),
                    "outcome": o.get("name", ""),
                    "price": o["buy_price"] if buyable else o.get("price", 0),
                }
            )

        results.append(
            {
                "source": "polymarket",
                "market_id": market.get("id", ""),
                "status": market.get("status", ""),
                "title": market.get("question", ""),
                "slug": market.get("slug", ""),
                "volume": market.get("volume", 0),
                "game_start_time": market.get("game_start_time"),
                "sports_market_type": market.get("sports_market_type", ""),
                **({"price_kind": "book_ask" if buyable else "outcome_price"} if at_buy_prices else {}),
                "price_at": market.get("price_at", ""),
                "outcomes": outcomes,
            }
        )

    states = {}
    for row in results:
        if row["market_id"]:
            states.setdefault(row["market_id"], set()).add(_market_open(row))
    for row in results:
        if len(states.get(row["market_id"], ())) > 1:
            row["status"] = "mixed"
    return results


def _polymarket_arb_outcomes(markets: list[dict]) -> tuple[list[dict], str | None]:
    """Return one complete Polymarket game moneyline for arbitrage comparison."""
    moneylines = [
        market for market in markets if market.get("sports_market_type") == "moneyline" and market.get("outcomes")
    ]
    if len(moneylines) > 1:
        return [], "Skipped multiple Polymarket moneylines; contracts cannot share one arbitrage pool."
    if not moneylines:
        return [], None

    if "status" in moneylines[0] and not _market_open(moneylines[0]):
        return [], "Skipped inactive Polymarket moneyline."
    outcomes = moneylines[0]["outcomes"]
    valid_outcomes = []
    for outcome in outcomes:
        price = outcome.get("price")
        if not isinstance(price, (int, float)) or isinstance(price, bool):
            if price is not None:
                return [], "Skipped invalid Polymarket moneyline prices."
            continue
        if 0 < price < 1:
            valid_outcomes.append(outcome)
    if len(valid_outcomes) != len(outcomes) or len(valid_outcomes) != 2:
        return [], "Skipped incomplete Polymarket moneyline."

    labels = [str(outcome.get("outcome") or "").strip().lower() for outcome in valid_outcomes]
    if any(not label for label in labels) or len(set(labels)) != len(labels):
        return [], "Skipped invalid Polymarket moneyline outcome labels."
    if {"yes", "no"} & set(labels):
        return [], "Skipped binary Polymarket moneyline; one contract is not a complete game market."

    return valid_outcomes, None


def _prophetx_outcome_odds(outcome: dict) -> dict | None:
    """Extract top-of-book American odds from a normalized ProphetX outcome.

    Selections are optional on the public surface (empty/suspended books come
    back null); when present they are a dict or a list of price levels.
    """
    selection = outcome.get("selections")
    if isinstance(selection, list):
        selection = selection[0] if selection else None
    for candidate in (selection, outcome):
        if isinstance(candidate, dict) and candidate.get("odds_american") is not None:
            raw = candidate.get("_raw") or {}
            label = outcome.get("name") or raw.get("displayName") or raw.get("name") or ""
            return {
                "outcome": label,
                "odds_american": candidate.get("odds_american"),
                "implied_probability": candidate.get("implied_probability"),
            }
    return None


def _search_prophetx(
    entity: str, sport: str | None = None, report: dict | None = None, games_only: bool = False
) -> list[dict]:
    """Use prophetx.search_markets for exchange market discovery.

    ProphetX's public API always exposes market structure (markets/lines/
    outcomes plus totalStake); odds appear per market only when a public order
    book exists (``selections_available``) — empty/suspended books carry no
    prices. Top-of-book odds are surfaced per outcome when available.
    """
    try:
        from sports_skills import prophetx
    except ImportError:
        logger.warning("prophetx module not available")
        _note(report, "error", "prophetx module not available")
        return []

    try:
        kwargs = {"query": entity}
        if sport:
            kwargs["sport"] = sport
        if games_only:
            kwargs["games_only"] = True
        result = prophetx.search_markets(**kwargs)
    except Exception as exc:
        logger.warning("ProphetX search failed: %s", exc)
        _note(report, "error", str(exc))
        return []

    if not result.get("status"):
        _note(report, "error", result.get("message", "ProphetX search returned an error"))
        return []
    _note_partial(report, result.get("data") or {})
    _note(report, "ok")

    data = result.get("data", {})
    markets = data.get("markets", [])
    if not isinstance(markets, list):
        return []

    events_map: dict[str, dict] = {}
    for m in markets:
        event_id = m.get("event_id")
        if event_id not in events_map:
            events_map[event_id] = {
                "source": "prophetx",
                "event_id": event_id,
                "title": m.get("event_name", ""),
                "scheduled": m.get("event_scheduled", ""),
                "tournament": m.get("tournament", ""),
                "markets": [],
            }
        outcomes = []
        available = bool(m.get("selections_available")) and ("status" not in m or _market_open(m))
        if available:
            for outcome in m.get("outcomes", []) or []:
                odds = _prophetx_outcome_odds(outcome)
                if odds:
                    outcomes.append(odds)
        events_map[event_id]["markets"].append(
            {
                "market_key": m.get("market_key", ""),
                "title": m.get("name", ""),
                "type": m.get("type", ""),
                "total_stake": m.get("total_stake", 0),
                "selections_available": available,
                **({"status": m["status"]} if "status" in m else {}),
                "outcomes": outcomes,
            }
        )

    results = list(events_map.values())
    for event in results:
        if not any(m["selections_available"] for m in event["markets"]):
            event["note"] = (
                "no public order book currently exposed for this event's "
                "markets — structure/stake only (odds require an open book "
                "or the authenticated Affiliate API)"
            )
    return results


# Book enrichment costs two requests per market; keep it to a handful.
_NOVIG_MAX_BOOKS = 3


def _search_novig(entity: str, sport: str | None = None, report: dict | None = None) -> list[dict]:
    """Novig full-game MONEY markets for a query, priced from a few order books.

    The catalog carries no prices. Up to ``_NOVIG_MAX_BOOKS`` MONEY markets get
    their book; ``derived_ask`` (1 - best opposite bid, a probability) is the
    reference price to buy each side. A market is ``priced`` only when both
    sides of a two-way book have one.
    """
    try:
        from sports_skills import novig
    except ImportError:
        _note(report, "error", "novig module not available")
        return []

    try:
        kwargs = {"query": entity, "market_type": "MONEY"}
        if sport:
            kwargs["league"] = sport
        result = novig.search_markets(**kwargs)
    except Exception as exc:
        logger.warning("Novig search failed: %s", exc)
        _note(report, "error", str(exc))
        return []

    if not result.get("status"):
        _note(report, "error", result.get("message", "Novig search returned an error"))
        return []
    _note(report, "ok")

    data = result.get("data") or {}
    # Partial coverage (failed pages/books, truncation, skipped books) rides
    # out of band so an incomplete answer never reads as a clean one.
    coverage = list(data.get("warnings") or [])
    if data.get("truncated"):
        coverage.append({"stage": "search", "message": "Novig search truncated; markets may be missing"})

    events_map: dict[str, dict] = {}
    books_left = _NOVIG_MAX_BOOKS
    for m in data.get("markets") or []:
        event_id = m.get("event_id")
        event = events_map.setdefault(
            event_id,
            {
                "source": "novig",
                "event_id": event_id,
                "title": m.get("event_name", ""),
                "scheduled": m.get("event_start_time") or "",
                "league": m.get("league", ""),
                "markets": [],
            },
        )
        entry = {
            "market_id": m.get("id"),
            "title": m.get("name", ""),
            "type": m.get("type", ""),
            "status": m.get("status", ""),
            "fee": m.get("fee"),
            "voids": m.get("voids"),
            "priced": False,
            "execution_guaranteed": False,
            # Catalog labels; prices only ever come from a fetched book.
            "outcomes": [
                {"id": o.get("id"), "outcome": o.get("name", ""), "best_bid": None, "derived_ask": None}
                for o in m.get("outcomes") or []
            ],
        }
        if entry["type"] != "MONEY" or ("status" in m and not _market_open(m)):
            entry["book_status"] = "not_requested"
        elif books_left <= 0:
            entry["book_status"] = "skipped_budget"
            coverage.append(
                {
                    "stage": "book",
                    "market_id": entry["market_id"],
                    "message": f"Novig book not fetched (limit {_NOVIG_MAX_BOOKS} books per search)",
                }
            )
        else:
            books_left -= 1
            try:
                book = novig.get_order_book(market_id=entry["market_id"])
            except Exception as exc:
                book = {"status": False, "message": str(exc)}
            if book.get("status"):
                book_data = book["data"]
                entry["outcomes"] = [
                    {"id": o["id"], "outcome": o["name"], "best_bid": o["best_bid"], "derived_ask": o["derived_ask"]}
                    for o in book_data["outcomes"]
                ]
                entry["priced"] = len(entry["outcomes"]) == 2 and all(
                    o["derived_ask"] is not None for o in entry["outcomes"]
                )
                entry["book_status"] = "ok" if entry["priced"] else "empty"
                for key in ("seq", "price_basis", "retrieved_at", "note"):
                    entry[key] = book_data.get(key)
            else:
                entry["book_status"] = "error"
                coverage.append({"stage": "book", "market_id": entry["market_id"], "message": book.get("message", "")})
        event["markets"].append(entry)

    results = list(events_map.values())
    for event in results:
        if not any(m["priced"] for m in event["markets"]):
            event["note"] = "catalog only — no priced two-way order book fetched for this event"
    if report is not None and coverage:
        report["warnings"] = coverage
    return results


def _note_partial(report: dict | None, data: dict) -> None:
    """Carry a venue's own "this listing is partial" markers into ``report["warnings"]``."""
    if report is None or not isinstance(data, dict):
        return
    coverage = [w if isinstance(w, dict) else {"message": str(w)} for w in data.get("warnings") or []]
    if coverage:
        report["warnings"] = coverage


def _novig_warnings(report: dict, query: str) -> list[str]:
    """Discovery warnings from a ``_search_novig`` report: errors and partial coverage."""
    if report.get("transport") == "error":
        return [f"Novig search failed for '{query}': {report.get('detail', '')}"]
    return [f"Novig partial coverage for '{query}': {w.get('message', '')}" for w in report.get("warnings", [])]


def _search_gemini(entity: str, sport: str | None = None, report: dict | None = None) -> list[dict]:
    """Gemini Predictions markets for a query, grouped by game event.

    Each market's ``outcomes`` are its contracts with public snapshot prices
    (``buy_yes``, ``best_bid``, ``best_ask``, ...); a missing price stays None.
    Only leagues with a verified Gemini ticker prefix are searched; any other
    sport is skipped (report transport ``"skipped"``) without a request.
    """
    try:
        from sports_skills import gemini
        from sports_skills.gemini._connector import LEAGUES
    except ImportError:
        _note(report, "error", "gemini module not available")
        return []

    if sport and sport not in LEAGUES:
        _note(report, "skipped", f"Gemini has no verified '{sport}' listings")
        return []

    try:
        result = gemini.search_markets(query=entity, league=sport)
    except Exception as exc:
        logger.warning("Gemini search failed: %s", exc)
        _note(report, "error", str(exc))
        return []

    if not result.get("status"):
        _note(report, "error", result.get("message", "Gemini search returned an error"))
        return []
    _note(report, "ok")

    data = result.get("data") or {}
    coverage = list(data.get("warnings") or [])
    if data.get("truncated"):
        coverage.append({"stage": "search", "message": "Gemini search truncated; markets may be missing"})

    # Child markets (spreads, totals, props) group under their game event.
    events_map: dict[str, dict] = {}
    for m in data.get("markets") or []:
        key = m.get("parent_ticker") or m.get("ticker")
        event = events_map.setdefault(
            key,
            {
                "source": "gemini",
                "event_ticker": key,
                "title": m.get("name", ""),
                "scheduled": m.get("start_time") or "",
                "league": m.get("league", ""),
                "markets": [],
            },
        )
        if m.get("ticker") == key:
            event["title"] = m.get("name", "")
        entry = {k: v for k, v in m.items() if k not in ("_raw", "contracts")}
        entry["outcomes"] = m.get("contracts") or []
        event["markets"].append(entry)

    if report is not None and coverage:
        report["warnings"] = coverage
    return list(events_map.values())


def _gemini_warnings(report: dict, query: str) -> list[str]:
    """Discovery warnings from a ``_search_gemini`` report: errors and partial coverage."""
    if report.get("transport") == "error":
        return [f"Gemini search failed for '{query}': {report.get('detail', '')}"]
    return [f"Gemini partial coverage for '{query}': {w.get('message', '')}" for w in report.get("warnings", [])]


# ============================================================
# 2E. Odds Normalization
# ============================================================


def _normalize_price(price: float, source: str) -> dict:
    """Convert any source format to {implied_probability, american, decimal}.

    source="polymarket": price is 0-1, use betting.convert_odds(from_format="probability")
    source="kalshi":     price is 0-100 int, divide by 100 then convert
    source="espn":       price is American odds, use betting.convert_odds(from_format="american")
    source="prophetx":   price is American odds (exchange odds — from public
                         selections when an order book is exposed, or from the
                         authenticated Affiliate surface)
    source="novig":      price is 0-1 probability (order-book derived ask)
    source="gemini":     price is 0-1 probability (public snapshot contract price)
    """
    from sports_skills.betting._calcs import convert_odds

    if source in ("polymarket", "novig", "gemini"):
        if price <= 0 or price >= 1:
            return {"implied_probability": price, "american": 0.0, "decimal": 0.0, "source": source}
        result = convert_odds({"params": {"odds": price, "from_format": "probability"}})
    elif source == "kalshi":
        # The normalized Kalshi feed is in cents. Legacy decimal probabilities
        # strictly below one are also accepted by the comparison API.
        prob = price / 100.0 if price >= 1 else price
        if prob <= 0 or prob >= 1:
            return {"implied_probability": prob, "american": 0.0, "decimal": 0.0, "source": source}
        result = convert_odds({"params": {"odds": prob, "from_format": "probability"}})
    elif source in ("espn", "prophetx"):
        result = convert_odds({"params": {"odds": price, "from_format": "american"}})
    else:
        return {"implied_probability": 0.0, "american": 0.0, "decimal": 0.0, "source": source}

    if not result.get("status"):
        return {"implied_probability": 0.0, "american": 0.0, "decimal": 0.0, "source": source}

    data = result["data"]
    return {
        "implied_probability": data.get("implied_probability", 0.0),
        "american": data.get("american", 0.0),
        "decimal": data.get("decimal", 0.0),
        "source": source,
    }


# ============================================================
# 2E-bis. Executable prices, game identity, validated discovery
# ============================================================

# Prices you can actually transact at come from the top of an order book. A
# last trade or a midpoint is neither side of that book: it is a reference.
_REFERENCE_NOTE = "reference price (last trade / midpoint) — not an executable quote"

_COMPARE_REFERENCE_NOTE = (
    "Every price compared here is a reference price (sportsbook line, exchange last trade "
    "or midpoint, a Novig ask derived as the complement of the best opposite bid in a "
    "cached order-book snapshot, or a Gemini buy-YES price from a cached public event "
    "snapshot), not an executable quote — no size or fill is implied. "
    "Quotes are listed, not ranked: side_prices.*.lowest_reference and arbitrage_check stay "
    "null, and ranking_status / ranking_reason say why."
)

# compare_odds coverage (which venues priced this game) is not ranking
# eligibility (whether those prices may be ordered or pooled against each
# other). Ranking needs proof the venues settle this game identically, that
# each price means the same thing, and that the quotes were observed at the
# same moment. No current feed supplies that proof, so no lane ranks.
_RANKING_INSUFFICIENT_REASON = (
    "Admitted quotes are reported but not ranked or pooled: current feeds do not establish "
    "that these venues settle this game identically (ties, postponement, overtime, voids), "
    "that their prices mean the same thing (sportsbook line, bid or last trade, derived ask, "
    "buy-YES snapshot), or that they were observed at the same moment (most carry no "
    "observation time; cached snapshots carry only a retrieval time). lowest_reference and "
    "arbitrage_check are therefore null."
)
_RANKING_NO_QUOTES_REASON = "No venue quote was admitted for either side of this game, so there is nothing to rank."


def _finite(value):
    """float(value) when it is a finite, non-negative real number, else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if number != number or number in (float("inf"), float("-inf")) or number < 0:
        return None
    return number


def _book_levels(raw) -> list | None:
    """``[(price, size)]`` from order-book levels; None if any level is junk."""
    levels = []
    for level in raw or []:
        if not isinstance(level, (list, tuple)) or len(level) < 2:
            return None
        price, size = _finite(level[0]), _finite(level[1])
        if price is None or size is None:
            return None
        levels.append((price, size))
    return levels


def _kalshi_yes_ask(orderbook: dict) -> tuple[dict | None, str]:
    """Best executable YES ask and its depth, from a Kalshi order book.

    Kalshi quotes BIDS on both sides of a binary market. Buying YES means
    lifting the best NO bid, so the YES ask is ``1 - best_no_bid`` — the YES
    column is what someone will PAY you, never what you pay. Levels arrive as
    dollar strings under ``yes_dollars``/``no_dollars`` (``orderbook_fp``) and
    as integer cents under the legacy ``yes``/``no`` keys.

    Returns ``({"ask", "depth"}, "")`` or ``(None, reason)`` — no ask, no
    depth, or an unreadable level all fail closed.
    """
    book = orderbook if isinstance(orderbook, dict) else {}
    raw, scale = book.get("no_dollars"), 1.0
    if raw is None:
        raw, scale = book.get("no"), 0.01
    if raw is None:
        return None, "Kalshi order book has no ask: the 'no' bid side is absent"

    levels = _book_levels(raw)
    if levels is None:
        return None, "Kalshi order book carries unreadable price/size levels"
    priced = [(price * scale, size) for price, size in levels if 0 < price * scale < 1]
    if not priced:
        return None, "Kalshi order book has no ask: the 'no' bid side is empty"

    price, size = max(priced, key=lambda level: level[0])
    if size <= 0:
        return None, "Kalshi best 'no' bid has zero depth"
    return {"ask": round(1.0 - price, 4), "depth": size}, ""


def _polymarket_ask(identifier: str, book: dict) -> tuple[dict | None, str]:
    """The best ask of one Polymarket book, or why there is none."""
    asks = book.get("asks") or []
    best = asks[0] if isinstance(asks, list) and asks and isinstance(asks[0], dict) else {}
    price = _finite(best.get("price"))
    if price is None:
        price = _finite(book.get("best_ask"))
    depth = _finite(best.get("size"))
    if price is None or not 0 < price < 1:
        return None, f"Polymarket book for {identifier} has no usable ask"
    if depth is None or depth <= 0:
        return None, f"Polymarket best ask for {identifier} has zero depth"
    top = {"ask": round(price, 4), "depth": depth}
    stamp = _finite(book.get("timestamp"))
    if stamp:
        top["book_time"] = datetime.fromtimestamp(stamp / 1000, ZoneInfo("UTC")).isoformat(timespec="seconds")
    return top, ""


def _executable_ask(venue: str, identifier: str) -> tuple[dict | None, str]:
    """Top-of-book ask and depth for one contract, or a refusal reason."""
    if venue == "kalshi":
        from sports_skills import kalshi

        try:
            result = kalshi.get_market_orderbook(ticker=identifier)
        except Exception as exc:
            return None, f"Kalshi order book fetch failed for {identifier}: {exc}"
        if not result.get("status"):
            return None, f"Kalshi order book fetch failed for {identifier}: {result.get('message', '')}"
        top, reason = _kalshi_yes_ask((result.get("data") or {}).get("orderbook"))
        if top is None:
            return None, reason

    elif venue == "polymarket":
        from sports_skills import polymarket

        try:
            result = polymarket.get_order_book(token_id=identifier)
        except Exception as exc:
            return None, f"Polymarket order book fetch failed for {identifier}: {exc}"
        if not result.get("status"):
            return None, f"Polymarket order book fetch failed for {identifier}: {result.get('message', '')}"
        top, reason = _polymarket_ask(identifier, result.get("data") or {})
        if top is None:
            return None, reason

    else:
        return None, f"Unknown venue '{venue}'"

    return {"venue": venue, "identifier": identifier, "source": "orderbook", **top}, ""


def _normalized_espn_odds(summary_data: dict) -> dict | None:
    """Home/away American moneyline from a sport module's game summary.

    Three shapes reach here: the summary pickcenter normalization added for
    NFL (``home_odds``/``away_odds`` + provider), the scoreboard
    ``normalize_odds`` shape other sports return (``moneyline.home/away``), and
    the flat pair callers already pass. Both sides always come from the same
    shape — a half-filled pair returns None rather than half a market.
    """
    from sports_skills._espn_base import _american_odds

    odds = summary_data.get("odds") if isinstance(summary_data, dict) else None
    if not isinstance(odds, dict):
        return None

    home = _american_odds(odds.get("home_odds"))
    away = _american_odds(odds.get("away_odds"))
    line = odds.get("line") or "unlabeled"
    if home is None or away is None:
        moneyline = odds.get("moneyline")
        if isinstance(moneyline, dict):
            home = _american_odds(moneyline.get("home"))
            away = _american_odds(moneyline.get("away"))
            line = odds.get("line") or "close"
    if home is None or away is None:
        return None
    return {
        "home_odds": home,
        "away_odds": away,
        "provider": odds.get("provider", ""),
        "line": line,
        "captured_at": odds.get("captured_at"),
    }


def _team_nickname(team: dict) -> str:
    """Mascot token for market search — both venues title games by mascot."""
    name = str(team.get("name") or "").strip()
    return name.rsplit(" ", 1)[-1] if name else ""


def _calendar_days(start) -> set[str]:
    """The calendar days a kickoff falls on, by UTC and by US venue clock.

    Kalshi tickers carry the US venue day; Polymarket slugs and ProphetX
    schedules carry the UTC day. A 00:15 UTC kickoff is "September 21" on one
    and "September 22" on the other, so both are kept and either may match.
    An absent or unparseable timestamp yields no days at all — which is what
    makes it impossible to prove a dated market is this game.
    """
    if not start:
        return set()
    try:
        moment = _parse_iso_utc(start)
    except (ValueError, TypeError):
        return set()

    from zoneinfo import ZoneInfo

    return {
        moment.date().isoformat(),
        moment.astimezone(ZoneInfo("America/New_York")).date().isoformat(),
    }


def _venue_day(start) -> str:
    """The US venue calendar day of a kickoff — the day a Kalshi ticker carries.

    ``_calendar_days`` deliberately keeps both the UTC and the venue day so a
    market dated by either one can match. That makes two meetings of the same
    teams on consecutive days each validate against the other's ticker, which
    this day tells apart. Empty when ESPN published no usable start time.
    """
    if not start:
        return ""
    try:
        moment = _parse_iso_utc(start)
    except (ValueError, TypeError):
        return ""

    from zoneinfo import ZoneInfo

    return moment.astimezone(ZoneInfo("America/New_York")).date().isoformat()


def _same_start(scheduled, start_utc) -> bool:
    """Require the same scheduled instant, not a nearby same-team game.

    Normalize offsets, but abstain on schedule drift: no tolerance has been
    established that safely distinguishes a lone wrong doubleheader game.
    """
    if not scheduled or start_utc is None:
        return False
    try:
        moment = _parse_iso_utc(scheduled)
    except (ValueError, TypeError):
        return False
    return moment == start_utc


# Every cross-venue match is proven by team pair AND date. With no ESPN start
# time the date leg is missing, and a repeat meeting of the same matchup would
# validate exactly as well as this one — so nothing validates.
_NO_DATE_REASON = (
    "ESPN published no usable start time for this game, so no dated market can be "
    "verified against it; refusing to compare markets on team names alone"
)


def _game_identity(summary_data: dict) -> dict | None:
    """Teams, start time, and the calendar days each venue dates this game by.

    Kalshi tickers carry the US venue day; Polymarket slugs carry the UTC day.
    A 00:15 UTC kickoff is "September 21" on one venue and "September 22" on
    the other, so both are kept and either may match.
    """
    home = away = None
    for competitor in summary_data.get("competitors") or []:
        team = competitor.get("team") or {}
        entry = {
            "name": team.get("name", ""),
            "abbreviation": str(team.get("abbreviation", "")).upper(),
            "nickname": _team_nickname(team),
            **({"location": team["location"]} if team.get("location") else {}),
            **({"short_name": team["short_name"]} if team.get("short_name") else {}),
            "names": _team_names(team),
        }
        if competitor.get("home_away") == "home":
            home = entry
        elif competitor.get("home_away") == "away":
            away = entry
    if not home or not away:
        return None

    start = str((summary_data.get("game_info") or {}).get("start_time") or "")
    start_utc = None
    if start:
        try:
            start_utc = _parse_iso_utc(start)
        except (ValueError, TypeError):
            start_utc = None

    return {
        "home": home,
        "away": away,
        "start": start,
        "start_utc": start_utc,
        "dates": _calendar_days(start),
        "venue_date": _venue_day(start),
        **({"neutral": True} if (summary_data.get("game_info") or {}).get("neutral_site") is True else {}),
    }


def _matchup_query(identity: dict) -> str:
    """The search query both venues can match: '<away mascot> <home mascot>'.

    Kalshi and Polymarket both require every query token to appear in a title,
    and neither titles a game with ESPN display names — "New York Giants Los
    Angeles Rams" matches nothing against "Giants vs. Rams". Mascots do.
    """
    away = identity["away"]["nickname"] or identity["away"]["name"]
    home = identity["home"]["nickname"] or identity["home"]["name"]
    return f"{away} {home}".strip()


# ESPN and Kalshi abbreviate these teams differently (ESPN code: Kalshi code).
_KALSHI_TEAM_CODES = {
    "nba": {"GS": "GSW", "NO": "NOP", "NY": "NYK", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"},
    "nfl": {"JAX": "JAC", "WSH": "WAS"},
    "nhl": {"UTAH": "UTA"},
}


def _kalshi_team_code(sport: str, team: dict) -> str:
    """The code Kalshi uses in tickers for one of an identity's teams."""
    abbreviation = team["abbreviation"]
    return team.get("kalshi_code") or _KALSHI_TEAM_CODES.get(sport, {}).get(abbreviation, abbreviation)


def _school_of(team: dict) -> str:
    """ESPN's school name ("Florida Atlantic"): its ``location``, else the display name less the mascot."""
    location = str(team.get("location") or "").strip()
    if location:
        return location
    display, mascot = (str(team.get(key) or "").strip() for key in ("name", "mascot"))
    if mascot and display.endswith(" " + mascot):
        return display[: -len(mascot) - 1].strip()
    return ""


def _folded(text) -> tuple[str, ...]:
    """A name's words without case, accents or punctuation ("Hawai'i" is "Hawaii"). No word is dropped."""
    from sports_skills.kalshi._connector import _plain

    text = re.sub(r"['\u2018\u2019\u02bb]", "", _plain(str(text or "")))
    return tuple(re.sub(r"[^a-z0-9]+", " ", text).split())


# The one spelling table: Kalshi's "St." is ESPN's "Saint" or "State", word for word.
_SAME_WORDS = (frozenset({"st", "saint"}), frozenset({"st", "state"}))


def _name_key(words: tuple) -> tuple:
    """A name with "St.", "Saint" and "State" made one word: two names that may be equal share a key."""
    return tuple("st" if word in ("st", "saint", "state") else word for word in words)


def _same_name(words: tuple, name: tuple) -> bool:
    """Whole-name equality, word for word: never containment, never a dropped word."""
    return len(words) == len(name) and all(a == b or frozenset({a, b}) in _SAME_WORDS for a, b in zip(words, name))


def _team_names(team: dict) -> tuple[tuple[str, ...], ...]:
    """The names ESPN gives one team: school, display name, school and mascot, short name and abbreviation.

    Nothing is guessed: without ``location`` or a mascot the school is not known. ESPN's short name is
    whole ("American" for American University, "Miami OH" for Miami (OH)); a name another team of the
    day also has is refused by the day's check, not here.
    """
    school, mascot = _school_of(team), str(team.get("mascot") or "").strip()
    names = {
        _folded(name)
        for name in (
            school,
            team.get("name"),
            f"{school} {mascot}" if school and mascot else "",
            team.get("short_name"),
            team.get("abbreviation"),
        )
    }
    names.discard(())
    return tuple(sorted(names))


def _side_named(text, identity: dict) -> str | None:
    """The side whose names ``text`` is one of: "away" or "home"; "" when silent; None for neither or both."""
    words = _folded(text)
    if not words:
        return ""
    sides = [side for side in ("away", "home") if any(_same_name(words, name) for name in identity[side]["names"])]
    return sides[0] if len(sides) == 1 else None


def _names_a_team(text, identity: dict) -> bool:
    words = _folded(text)
    return bool(words) and any(_same_name(words, name) for side in ("away", "home") for name in identity[side]["names"])


# A trailing word a school's name may carry on one side only: Kalshi's "Grambling St." is ESPN's
# "Grambling", Kalshi's "Seattle" is ESPN's "Seattle U".
_OPTIONAL_TAIL = frozenset({"st", "state", "u", "university"})


def _without_tail(words: tuple) -> tuple:
    return words[:-1] if len(words) > 1 and words[-1] in _OPTIONAL_TAIL else ()


def _loose_forms(text) -> set:
    """A Kalshi name with one trailing qualifier dropped: "Miami (FL)", "Grambling St.", "Southern University"."""
    words = _folded(text)
    bare = re.fullmatch(r"(.*\S)\s*\([^()]*\)", str(text or "").strip())
    forms = {words, _without_tail(words), _folded(bare[1]) if bare else ()}
    forms.discard(())
    return forms


def _abbreviates(espn: tuple, kalshi: tuple) -> bool:
    """Word for word, each of ESPN's words is Kalshi's, or the start of it (ESPN's "App" of "Appalachian")."""
    return len(espn) == len(kalshi) and all(
        a == b or frozenset({a, b}) in _SAME_WORDS or (len(a) >= 3 and b.startswith(a)) for a, b in zip(espn, kalshi)
    )


def _college_day_names(identities: list[dict]) -> dict:
    """Which teams of one day carry each name: ``{"strict": {key: teams}, "forms": [(form, team)]}``.

    A team is ``(team names, opponent names)``. "strict" is keyed by ``_name_key``; "forms" holds each
    name but the abbreviation, also with its optional tail dropped.
    """
    strict: dict[tuple, set] = defaultdict(set)
    forms = set()
    codes = Counter(str(team.get("abbreviation") or "") for identity in identities for team in (identity["away"], identity["home"]))
    meetings = Counter(frozenset((identity["away"]["names"], identity["home"]["names"])) for identity in identities)
    for identity in identities:
        for side, other in (("away", "home"), ("home", "away")):
            team = (identity[side]["names"], identity[other]["names"])
            code = _folded(identity[side].get("abbreviation"))
            for name in identity[side]["names"]:
                strict[_name_key(name)].add(team)
                forms |= {(form, team) for form in {name, _without_tail(name)} - {(), code}}
    return {"strict": strict, "forms": sorted(forms), "seen": {}, "codes": codes, "meetings": meetings}


def _loose_side(text, identity: dict, day: dict | None) -> str | None:
    """The side ``text`` names with one optional qualifier dropped, when the day's slate allows no other reading.

    Only when ``text`` is no exact name of a team of the day, and exactly one team of the day carries
    the shortened name, or a name it abbreviates (``_abbreviates``). The caller also requires that side's own contract to
    say it and to carry ESPN's code.
    """
    if not day:
        return None
    words = _folded(text)
    if not words or day["strict"].get(_name_key(words)):
        return None
    if text not in day["seen"]:
        forms = _loose_forms(text)
        day["seen"][text] = {team for espn, (team, _) in day["forms"] if any(_abbreviates(espn, form) for form in forms)}
    teams = day["seen"][text]
    if len(teams) != 1:
        return None
    return next((side for side in ("away", "home") if identity[side]["names"] in teams), None)


def _side_in(text, identity: dict, day: dict | None) -> tuple[str | None, bool]:
    """``(side, loose)``: the side ``text`` names, exactly or else by ``_loose_side``."""
    side = _side_named(text, identity)
    if side is None:
        loose = _loose_side(text, identity, day)
        if loose:
            return loose, True
    return side, False


def _coded_side(codes_of: list, texts: list, read: dict, identity: dict, day: dict | None) -> tuple:
    """``(side, texts)`` when one contract's label is near no name of any team of the day, yet its code is
    ESPN's code of this game's ``side`` and of no other team of the day; else ``(None, ())``.

    Only on a day checked whole: the code is then known to be that school's alone. The other contract
    must still name the other side (the verdict's own checks).
    """
    unknown = [n for n, said in enumerate(texts) if any(read[text][0] is None for text in said)]
    if not day or not day.get("complete") or len(unknown) != 1:
        return None, ()
    code = codes_of[unknown[0]]
    side = next((each for each in ("away", "home") if identity[each]["abbreviation"] == code), None)
    unread = [text for text in texts[unknown[0]] if read[text][0] is None]
    if not side or day["codes"][code] != 1 or any(_near_a_day_name(text, day) for text in unread):
        return None, ()
    return side, tuple(unread)


def _near_a_day_name(text, day: dict) -> bool:
    """Whether ``text`` could be a spelling of some team of the day: it shares a first word with one of
    their names (or one starts the other), or one holds the other whole ("North Florida", "Kansas")."""
    words = _folded(text)

    def inside(short, long):
        return any(long[i : i + len(short)] == short for i in range(len(long) - len(short) + 1))

    return not words or any(
        name[0].startswith(words[0]) or words[0].startswith(name[0]) or inside(name, words) or inside(words, name)
        for name, _ in day["forms"]
    )


def _named_elsewhere(text, identity: dict, day: dict | None, opposite: list[str]) -> bool:
    """Whether ``text``, a name of this game's team, may be a team of another game that day.

    Not when the listing's texts for the other side name this game's opponent and none of them is a
    name of that other team's opponent: the other game is then ruled out. Never on a day not checked whole.
    """
    if not day:
        return False
    names = {team: opponent for team, opponent in day["strict"].get(_name_key(_folded(text)), ())}
    own = (identity["away"]["names"], identity["home"]["names"])
    others = [opponent for team, opponent in names.items() if team not in own]
    if not others:
        return False
    if not day.get("complete") or not opposite:
        return True
    said = [_folded(each) for each in opposite]
    return any(_same_name(words, name) for opponent in others for words in said for name in opponent)


# A Kalshi game title is "<team> vs <team>" or "<away> at <home>": one separator, nothing else.
_TITLE_SEPARATOR = re.compile(r"\s+(vs\.?|at|@)\s+", re.IGNORECASE)


def _title_parts(title) -> list[str]:
    """``[]`` for no title, ``[first, separator, second]``, or ``[title]`` when it is not two teams."""
    text = str(title or "").strip()
    if not text:
        return []
    parts = _TITLE_SEPARATOR.split(text)
    return [parts[0], parts[1].lower().rstrip("."), parts[2]] if len(parts) == 3 else [text]


def _contract_texts(market: dict) -> list[str]:
    """What a contract says its team is: Kalshi's ``yes_sub_title``, its title less " wins", its subtitle."""
    title = str(market.get("title") or "").strip()
    won = re.fullmatch(r"(.*\S)\s+wins", title, re.IGNORECASE)
    texts = [market.get("yes_sub_title"), won[1] if won else title, market.get("subtitle")]
    return [str(text).strip() for text in texts if str(text or "").strip()]


def _college_listing_verdict(event: dict, identity: dict, sport: str, day: dict | None = None) -> tuple[dict | None, str, str]:
    """``(codes, "", "")`` when this one Kalshi listing prices this one college game, else ``(None, reason, text)``.

    A listing tied by its codes alone is ``(codes, "code_only", "")``: the day decides it.

    Pure: it reads only the game's ESPN names, codes and start and the listing's own
    ticker, title and contracts, and no order or other listing changes the answer.
    ``codes`` is the listing's code per side. Reasons:
    "unrelated": not this game's day, start or teams, so nothing to say.
    "start": the ticker's time or game number cannot be read as this game's start.
    "espn": ESPN gives both teams one code, so no code can say a side.
    "contracts": not exactly two contracts of this listing's own ticker.
    "title": the title is not two teams; "title_name": a side of it is not one of this game's;
    "order": its home team is not ESPN's.
    "other": a contract's text is not one name of one of this game's teams.
    "unconfirmed": a contract's side is wrong, missing or contradicted.
    "pair": the ticker does not read away then home with the contracts' codes.
    "code_only": nothing in the listing names a team; only ESPN's codes tie it to the game.
    "elsewhere": a name it gives is also a name of a team of another game that day (``day``), and the
    listing's other side does not rule that game out.
    "loose": a name it gives is a team's only with a qualifier dropped, and that team's contract does not
    both say it and carry ESPN's code.
    ``day`` is ``_college_day_names`` of the day's games plus ``"complete"``; without it, names are exact.
    """
    parent = str(event.get("event_ticker") or "")
    series, _, tail = parent.partition("-")
    parts = _KALSHI_EVENT_TAIL_RE.fullmatch(tail)
    date, pair = _kalshi_event_date_pair(tail)
    if series != f"{KALSHI_SERIES.get(sport)}GAME" or not parts or date != identity["venue_date"]:
        return None, "unrelated", ""
    start = _parse_kalshi_event_tail(parent)[0] if parts[4] else None
    if start is not None and start != identity["start_utc"]:
        return None, "unrelated", ""  # another meeting of these teams
    espn = {side: identity[side]["abbreviation"] for side in ("away", "home")}
    title, markets = event.get("title"), event.get("markets") or []
    heading = _title_parts(title)
    texts = [_contract_texts(market) if isinstance(market, dict) else [] for market in markets]
    said = [*heading[::2], *(t for each in texts for t in each)]
    named = any(_names_a_team(text, identity) or _loose_side(text, identity, day) for text in said)
    if not named and pair not in (espn["away"] + espn["home"], espn["home"] + espn["away"]):
        return None, "unrelated", ""
    if (parts[4] and start is None) or (parts[6] and start is None):
        return None, "start", parent
    if espn["away"] == espn["home"]:
        return None, "espn", espn["away"]
    tickers = [str(market.get("ticker") or "") if isinstance(market, dict) else "" for market in markets]
    codes_of = [ticker[len(parent) + 1 :] for ticker in tickers]
    if len(tickers) != 2 or len(set(tickers)) != 2 or not all(t.startswith(parent + "-") for t in tickers):
        return None, "contracts", ""
    if not all(code.isalnum() and code.isupper() for code in codes_of):
        return None, "contracts", ""
    if len(heading) == 1:
        return None, "title", str(title)
    read = {text: _side_in(text, identity, day) for text in said}
    coded, unread = _coded_side(codes_of, texts, read, identity, day)
    read.update({text: (coded, False) for text in unread})
    loose = {side: text for text, (side, by_loose) in read.items() if by_loose}
    for text, (side, by_loose) in read.items():
        opposite = [other for other, (named_side, _) in read.items() if named_side and named_side != side]
        if side and not by_loose and _named_elsewhere(text, identity, day, opposite):
            return None, "elsewhere", text
    if heading:
        first, separator, second = heading
        sides = [read[first][0], read[second][0]]
        for text, side in zip((first, second), sides):
            if not side:
                return None, "title_name", text
        if sides[0] == sides[1]:
            return None, "title", str(title)
        if separator in ("at", "@") and sides != ["away", "home"]:
            return None, "order", str(title)
    codes: dict[str, str] = {}
    labelled = 0
    label_sides = set()
    for code, said in zip(codes_of, texts):
        by_label = {read[text][0] for text in said}
        if None in by_label:
            return None, "other", next(text for text in said if read[text][0] is None)
        if len(by_label) > 1:
            return None, "unconfirmed", " / ".join(said)
        by_code = {side for side in ("away", "home") if espn[side] == code}
        # The label and ESPN's code must agree on one side; either alone is enough here.
        sides = (by_label | by_code) - {""}
        if len(sides) != 1 or next(iter(sides)) in codes:
            return None, "unconfirmed", " / ".join(said)
        codes[sides.pop()] = code
        labelled += bool(by_label - {""})
        label_sides |= by_label
    # At a neutral site ESPN's home team is nominal, and Kalshi lists the two either way round; so it may
    # when both sides are named, the day is checked whole and the two schools meet once on it.
    once = bool(day and day.get("complete")) and day["meetings"][frozenset((identity["away"]["names"], identity["home"]["names"]))] == 1
    either = identity.get("neutral") or (once and labelled == 2 and not coded)
    orders = {codes["away"] + codes["home"]} | ({codes["home"] + codes["away"]} if either else set())
    if pair not in orders:
        return None, "pair", pair or ""
    for side, text in loose.items():
        if codes[side] != espn[side] or side not in label_sides:
            return None, "loose", text
    if labelled == 1:
        return None, "unconfirmed", ""
    if not labelled and not heading:
        return codes, "code_only", ""
    return codes, "", ""


_REFUSALS = {
    "start": "carries a start or game number in its ticker that cannot be read as the start of '{game}'",
    "espn": "cannot be placed: ESPN gives both teams of '{game}' the code {detail}",
    "contracts": "does not carry exactly two contracts of its own, one per team of '{game}'",
    "title": "is titled '{detail}', which is not two teams of '{game}'",
    "title_name": "names '{detail}' in its title, which is not a name ESPN gives a team of '{game}'",
    "order": "is titled '{detail}', with a home team other than ESPN's for '{game}'",
    "other": "names '{detail}', which is not a name ESPN gives a team of '{game}'",
    "unconfirmed": "may be '{game}', but its codes and labels do not place both teams",
    "pair": "lists {detail} in its ticker, not '{game}' away then home",
    "elsewhere": "names '{detail}', which ESPN also gives a team of another game that day, not only '{game}'",
    "loose": "names '{detail}', which is a name ESPN gives a team of '{game}' only with a qualifier dropped, and that team's contract does not both say it and carry ESPN's code",
    "code_only": "matches '{game}' by its codes alone, and the day's other games could not all be checked",
    "shared": "matched more than one game of the day",
    "several": "is one of several listings that match '{game}'",
}


def _college_refusal(event: dict, identity: dict, reason: str, detail: str) -> str:
    """The one warning a refused college listing gets."""
    game = f"{identity['away']['name']} @ {identity['home']['name']}"
    said = _REFUSALS[reason].format(game=game, detail=detail)
    whom = "any of them" if reason == "shared" else "it"
    return f"Kalshi listing {event.get('event_ticker')} ({event.get('title')}) {said}; not used for {whom}"


def _readable_listings(sport: str, events) -> tuple[list[dict], list[str]]:
    """``(listings, warnings)``: the rows of a series read that are events whose contracts, if any, are a list.

    Every other row gets one warning, named by its ticker in the series, else by its place in the read.
    """
    readable, unread = [], []
    for number, event in enumerate(events or [], 1):
        if isinstance(event, dict) and isinstance(event.get("markets") or [], list):
            readable.append(event)
            continue
        series = f"{KALSHI_SERIES.get(sport)}GAME"
        ticker = str(event.get("event_ticker") or "").strip() if isinstance(event, dict) else ""
        if ticker.startswith(f"{series}-") and " " not in ticker:
            name = ticker
        else:
            name = f"{series}-row{number}" + (f" ({ticker})" if ticker else "")
        unread.append(f"Kalshi listing {name} is not an event with a list of contracts; not used")
    return readable, unread


def _college_answers(sport: str, identities: list[dict], complete: bool, events: list[dict]) -> dict:
    """Every college game of one venue day, judged once against every listing of the series.

    ``{event_id: {"priced": (event, codes) or None, "refused": {listing: warning}}}``.
    A listing two games accept prices neither; a game several listings fit takes
    none of them; a listing tied by its codes alone needs the whole day checked.
    A listing priced for one game is that game's, and the others say nothing of it.
    """
    games: dict[str, dict] = {}
    for identity in identities:
        games.setdefault(str(identity["event_id"]), identity)
    events, unread = _readable_listings(sport, events)
    listings: dict[str, dict] = {}
    conflicting = set()
    for event in events:
        ticker = str(event.get("event_ticker") or "")
        if ticker in listings and json.dumps(listings[ticker], sort_keys=True, default=str) != json.dumps(
            event, sort_keys=True, default=str
        ):
            conflicting.add(ticker)
        listings.setdefault(ticker, event)
    # Which teams of the day carry each name: a name two teams carry names neither, unless the listing rules one out.
    day = {**_college_day_names(list(games.values())), "complete": complete}
    verdicts = {}
    for game_id, identity in games.items():
        for ticker, event in listings.items():
            codes, reason, detail = _college_listing_verdict(event, identity, sport, day)
            if ticker in conflicting and reason != "unrelated":
                codes, reason, detail = None, "contracts", ""
            verdicts[game_id, ticker] = (codes, reason, detail)
    takers = Counter(ticker for (_, ticker), (_, reason, _) in verdicts.items() if reason in ("", "code_only"))
    answers = {}
    for game_id, identity in games.items():
        fits, refused = [], {}
        for ticker in sorted(listings):
            codes, reason, detail = verdicts[game_id, ticker]
            if reason in ("", "code_only") and takers[ticker] > 1:
                reason = "shared"
            elif reason == "code_only" and complete:
                reason = ""
            if reason == "unrelated":
                continue
            if reason:
                refused[ticker] = (reason, detail)
            else:
                fits.append((ticker, codes))
        if len(fits) > 1:
            refused.update({ticker: ("several", "") for ticker, _ in fits})
            fits = []
        answers[game_id] = {"priced": (listings[fits[0][0]], fits[0][1]) if fits else None, "refused": refused}
    taken = {answer["priced"][0]["event_ticker"] for answer in answers.values() if answer["priced"]}
    for game_id, answer in answers.items():
        answer["refused"] = {
            ticker: _college_refusal(listings[ticker], games[game_id], reason, detail)
            for ticker, (reason, detail) in sorted(answer["refused"].items())
            if ticker not in taken
        }
        answer["refused"].update((f"unread {number}", warning) for number, warning in enumerate(unread))
    return answers


_SERIES_PAGES = 25


def _kalshi_series_events(sport: str, statuses: tuple = ("open",)) -> tuple[list[dict], str]:
    """Every event of the sport's game series in each status, with nested contracts: ``(events, error)``.

    The whole list or nothing: a page that fails, or a list that does not end, is an error.
    The page requests are the ones the series search makes, so they share its cache.
    """
    from sports_skills.kalshi._connector import _SEARCH_PAGE_BUDGET, _UNSENT, _check_error, _page_budget, _request_page

    series = f"{KALSHI_SERIES[sport]}GAME"

    def unread(why, cut=False):
        gaps = _KALSHI_GAPS.get()
        if gaps is not None:
            gaps.add(**{"cut" if cut else "failed": [f"{series} {why}"]})
        return [], f"{series} {why}"

    events: list = []
    budget = _page_budget()
    for status in statuses:
        cursor, seen = "", set()
        for _ in range(_SERIES_PAGES):
            query = {"status": status, "with_nested_markets": "true", "series_ticker": series, "limit": 200}
            if cursor:
                query["cursor"] = cursor
            response = _request_page("/events", query, 60, budget)
            if response is _UNSENT:
                return unread(f"not read past this call's budget of {_SEARCH_PAGE_BUDGET} requests", cut=True)
            error = _check_error(response) if isinstance(response, dict) else {"message": "Kalshi returned no list"}
            if error:
                return unread(f"failed: {error.get('message') or 'Kalshi returned an error'}")
            page = response.get("events") or []
            if not isinstance(page, list):
                return unread("is not a list of events")
            events.extend(page)  # a row that is no listing is named by _readable_listings
            cursor = response.get("cursor") or ""
            # An empty page that still carries a cursor is not the end: the next page may hold the game.
            if not cursor:
                break
            if cursor in seen:
                return unread("Kalshi repeated a page cursor", cut=True)
            seen.add(cursor)
        else:
            return unread(f"did not end within {_SERIES_PAGES} pages", cut=True)
    return events, ""


def _college_identity(game: dict) -> dict | None:
    """The identity the college verdict reads, from a scoreboard row: names per team and the event id."""
    identity = _scheduled_game_identity(game)
    if identity is None or not game.get("event_id"):
        return None
    for side in ("away", "home"):
        identity[side]["names"] = _team_names(game.get(side) or {})
    identity["event_id"] = str(game["event_id"])
    identity["neutral"] = game.get("neutral_site") is True
    return identity


def _college_day(sport: str, day: str, statuses: tuple = ("open",), slate=None, own: dict | None = None) -> dict:
    """The answer for every game of one college venue day, from one read of the day and one of the series.

    ``slate`` is ``(scoreboard rows, complete)`` when the caller already read the day.
    ``own`` is the asking game's identity, used when the day's scoreboard lacks it.
    Returns ``{"answers": {...}, "error": "..."}``.
    """
    if slate is None:
        problems: list[str] = []
        try:
            rows = _fetch_schedule(sport, day, problems)
        except Exception as exc:  # the day is unknown: nothing tied by codes alone is priced
            rows, problems = [], [str(exc)]
        slate = (rows, not problems)
    rows, complete = slate
    identities = [identity for identity in map(_college_identity, rows) if identity and identity["venue_date"] == day]
    if own is not None and own["event_id"] not in {identity["event_id"] for identity in identities}:
        identities.append(own)
        complete = False
    events, error = _kalshi_series_events(sport, statuses)
    if error:
        return {"answers": {}, "error": error}
    return {"answers": _college_answers(sport, identities, complete, events), "error": ""}


def _college_answer(sport: str, identity: dict, statuses: tuple = ("open",)) -> dict:
    """One college game's answer, read from its whole day: ``{"priced", "refused", "error"}``."""
    day = identity.get("venue_date") or ""
    if not day:
        return {"priced": None, "refused": {}, "error": ""}
    found = _college_day(sport, day, statuses, own=identity)
    answer = found["answers"].get(identity["event_id"], {"priced": None, "refused": {}})
    return {**answer, "error": found["error"]}


def _college_contracts(answer: dict) -> dict | None:
    """The priced listing's contract per side, as ``{"event", "away", "home"}``, or None."""
    if not answer.get("priced"):
        return None
    event, codes = answer["priced"]
    by_ticker = {market["ticker"]: market for market in event.get("markets") or []}
    return {"event": event, **{side: by_ticker[f"{event['event_ticker']}-{codes[side]}"] for side in ("away", "home")}}


def _buy_prices(yes_bid, no_bid) -> tuple:
    """What a buyer pays for each side: what the best bid on the other leaves of a dollar.

    A side nobody bids against has no seller: its price is None, not its bid. With no bid on
    either side, or bids that add up to more than 100, the bids are given as sent.
    """
    if _bids_as_sent(yes_bid, no_bid):
        return yes_bid, no_bid
    return _buy_price(no_bid), _buy_price(yes_bid)


def _college_event_view(event: dict, report: dict | None = None) -> dict:
    """A raw Kalshi event as the series search lists it, so every view reads one shape.

    A contract whose prices are its bids as sent (``_bids_as_sent``) is named in
    ``report["not_buy_prices"]``, as the series search does.
    """
    from sports_skills.kalshi._connector import _price_cents, _volume_units

    markets = []
    for market in event.get("markets") or []:
        yes_bid, no_bid = _price_cents(market, "yes_bid", exact=True), _price_cents(market, "no_bid", exact=True)
        yes_price, no_price = _buy_prices(yes_bid, no_bid)
        if report is not None and _bids_as_sent(yes_bid, no_bid):
            report.setdefault("not_buy_prices", set()).add(market.get("ticker", ""))
        markets.append(
            {
                "ticker": market.get("ticker", ""),
                "title": market.get("title", market.get("subtitle", "")),
                "subtitle": market.get("subtitle", ""),
                "status": str(market.get("status") or "").lower(),
                "yes_price": yes_price,
                "no_price": no_price,
                "volume": _volume_units(market),
            }
        )
    statuses = {market["status"] for market in markets}
    status = statuses.pop() if len(statuses) == 1 else "mixed"
    if status == "mixed" and all(_market_open(market) for market in markets):
        status = "active"
    return {
        "source": "kalshi",
        "event_ticker": event.get("event_ticker", ""),
        "title": event.get("title", ""),
        "status": status,
        "price_unit": "cents",
        "markets": markets,
    }


def _kalshi_event_date_pair(tail: str) -> tuple[str | None, str | None]:
    """('YYYY-MM-DD', 'AWAYHOME') from a Kalshi game event ticker's tail."""
    match = _KALSHI_EVENT_TAIL_RE.match(str(tail or ""))
    if not match:
        return None, None
    yy, mon, dd, _hhmm, pair, _game_num = match.groups()
    month = _TICKER_MONTHS.get(mon)
    if month is None:
        return None, pair
    return f"20{yy}-{month:02d}-{int(dd):02d}", pair


def _game_number_proven(event_ticker: str, start_utc) -> bool:
    """A doubleheader game's ticker (``...TBBOSG2``) is this game only at this game's exact start.

    Its other game is the same teams on the same day, so no tolerance tells them
    apart, and no start (``start_utc`` None) proves neither. A ticker without a
    game number passes.
    """
    start, _, game_num = _parse_kalshi_event_tail(event_ticker)
    return not game_num or (start is not None and start == start_utc)


def _on_the_venue_day(events: list[dict], identity: dict) -> list[dict]:
    """Prove the fixture before a dashboard contract inherits its scheduled start.

    One listed market can still be tomorrow's rematch or the other half of a
    doubleheader. The Kalshi date is Eastern, even after midnight UTC.
    Preserve unrelated text-search listings, which cannot rank as winners.
    """
    sport = identity["sport"]
    series = _kalshi_game_series(sport)
    if not series:
        return events
    away, home = (_kalshi_team_code(sport, identity[side]) for side in ("away", "home"))
    matched = []
    for event in events:
        ticker = str(event.get("event_ticker") or "")
        prefix, _, tail = ticker.partition("-")
        if prefix != series:
            if not any(str(m.get("ticker", "")).startswith(series + "-") for m in event.get("markets") or []):
                matched.append(event)
            continue
        parts = _KALSHI_EVENT_TAIL_RE.fullmatch(tail)
        if not parts or not away or not home or away == home or identity["ambiguous_start"]:
            continue
        date, pair = _kalshi_event_date_pair(tail)
        if not date or date != identity["venue_date"] or pair != away + home:
            continue
        # Never infer game number from listing order. For MLB even a partial
        # schedule could be missing the second game of a doubleheader.
        if not _game_number_proven(ticker, identity["start_utc"]):
            continue
        if parts[4] or sport == "mlb" or identity["repeat_matchup"]:
            start, _, _ = _parse_kalshi_event_tail(ticker)
            if start is None or start != identity["start_utc"]:
                continue
        matched.append(event)
    return matched


def _search_kalshi_game(identity: dict, sport: str, report: dict | None = None) -> list[dict]:
    """This game's Kalshi winner event, picked from the sport's game series by ticker.

    Kalshi titles games by location ("Miami vs Buffalo"), so a mascot query
    finds nothing outside the NBA. Falls back to the text search when the
    series has no event for this game. College games never come here: their
    listings are judged once for the whole day by `_college_day`.
    """
    return _listed_kalshi_game(identity, sport, report) or _search_kalshi(_matchup_query(identity), sport, report=report)


def _listed_kalshi_game(identity: dict, sport: str, report: dict | None = None) -> list[dict] | None:
    """This game's winner event in the sport's game series. None when it cannot be looked up there."""
    series = _kalshi_game_series(sport)
    if not series or not identity.get("dates"):
        return None
    events = _search_kalshi("", sport, report=report, series_ticker=series, limit=1000)
    return [event for event in events if _coded_sides(event, sport, identity)]


def _board_kalshi_game(identity: dict, sport: str, report: dict | None = None) -> list[dict]:
    """The board shows a game's winner prices only, so a game missing from the game series
    (it is over, or not listed) is not looked for in the sport's other series, one read each."""
    listed = _listed_kalshi_game(identity, sport, report)
    return _search_kalshi_game(identity, sport, report=report) if listed is None else listed


def _college_kalshi_search(identity: dict, sport: str, report: dict | None = None, answer: dict | None = None) -> list:
    """The college game's priced Kalshi listing, in the series search's shape, read from the day's answer.

    The refusals go to ``report["college_warnings"]``; an unread series is a transport error.
    """
    if answer is None:
        answer = _college_answer(sport, identity)
    if report is not None:
        report["college_warnings"] = list(answer["refused"].values())
    if answer["error"]:
        _note(report, "error", answer["error"])
        return []
    _note(report, "ok")
    if not answer["priced"]:
        return []
    event, codes = answer["priced"]
    for side in ("away", "home"):
        identity[side]["kalshi_code"] = codes[side]
    return [_college_event_view(event, report)]


def _coded_sides(event: dict, sport: str, identity: dict) -> bool:
    """Whether any of the listing's contracts carries this game's ticker codes."""
    markets = event.get("markets") or []
    return any(not _kalshi_ticker_identity(m.get("ticker"), sport, identity, side) for m in markets for side in ("home", "away"))


def _kalshi_ticker_identity(ticker: str, sport: str, identity: dict, side: str) -> str:
    """Why this Kalshi ticker is NOT this game's `side` market — "" if it is.

    Every leg is load-bearing: the series says full game rather than a
    derivative, the team pair says this matchup, the embedded date says this
    meeting of it, and the suffix says this side. A ticker that fails any of
    them prices a different bet than the caller asked about.
    """
    ticker = str(ticker or "").strip().upper()
    if not identity["dates"]:
        return _NO_DATE_REASON
    series = _kalshi_game_series(sport)
    if not series:
        return f"No Kalshi game series is mapped for sport '{sport}'"

    parts = ticker.split("-")
    if len(parts) != 3 or parts[0] != series:
        return (
            f"Kalshi ticker '{ticker}' is not a {series} full-game winner market "
            f"(expected {series}-<date><teams>-<team>)"
        )

    date, pair = _kalshi_event_date_pair(parts[1])
    if not pair:
        return f"Kalshi ticker '{ticker}' does not name a dated matchup"

    home_abbr = _kalshi_team_code(sport, identity["home"])
    away_abbr = _kalshi_team_code(sport, identity["away"])
    if pair not in (f"{away_abbr}{home_abbr}", f"{home_abbr}{away_abbr}"):
        return f"Kalshi ticker '{ticker}' prices {pair}, not {away_abbr} @ {home_abbr}"

    if not date:
        return f"Kalshi ticker '{ticker}' carries no parseable event date"
    if date not in identity["dates"]:
        return f"Kalshi ticker '{ticker}' is dated {date}; this game is played {' / '.join(sorted(identity['dates']))}"

    want = _kalshi_team_code(sport, identity[side])
    if parts[2] != want:
        return f"Kalshi ticker '{ticker}' is the {parts[2]} side; {side} here is {want}"
    return ""


# A full-game Polymarket moneyline slug is exactly {league}-{away}-{home}-{date}.
# Anything appended (-1h, -more-markets, prop suffixes) prices something else.
_POLY_FULL_GAME_SLUG_RE = re.compile(r"^[a-z0-9]+-[a-z0-9]+-[a-z0-9]+-(\d{4}-\d{2}-\d{2})$")


def _poly_side_outcome(market: dict, identity: dict, side: str) -> dict | None:
    """The outcome of a two-way market that names `side`'s team, or None."""
    outcomes = market.get("outcomes") or []
    if len(outcomes) != 2:
        return None
    want = identity[side]["name"]
    other = identity["away" if side == "home" else "home"]["name"]

    found = None
    for outcome in outcomes:
        label = str(outcome.get("outcome") or "")
        score = _match_score(label, want)
        if score >= MATCH_THRESHOLD and score > _match_score(label, other):
            if found is not None:
                return None  # both labels claim the same team — unusable
            found = outcome
    return found


def _poly_market_identity(market: dict, identity: dict, side: str) -> str:
    """Why this Polymarket market is NOT this game's moneyline — "" if it is."""
    title = market.get("title") or market.get("slug") or "market"
    if "status" in market and not _market_open(market):
        return f"Polymarket '{title}' is not active"
    if not identity["dates"]:
        return _NO_DATE_REASON
    market_type = market.get("sports_market_type") or ""
    if market_type != "moneyline":
        return f"Polymarket '{title}' is a '{market_type or 'untyped'}' market, not the moneyline"

    slug = str(market.get("slug") or "")
    match = _POLY_FULL_GAME_SLUG_RE.match(slug)
    if not match:
        return f"Polymarket slug '{slug}' is not a full-game moneyline slug"

    league = POLYMARKET_SPORTS.get(identity.get("sport"))
    if league and slug.split("-", 1)[0] != league:
        return f"Polymarket '{slug}' is not a {league} game"
    tokens = [str(row.get("token_id") or "").strip() for row in market.get("outcomes") or []]
    if len(tokens) == 2 and tokens[0] and tokens[0] == tokens[1]:
        return f"Polymarket '{slug}' reuses a token for both outcomes"
    date = match.group(1)
    if date not in identity["dates"]:
        return f"Polymarket '{slug}' is dated {date}; this game is played {' / '.join(sorted(identity['dates']))}"

    scheduled = market.get("game_start_time")
    if (scheduled or league == "mlb") and not _same_start(scheduled, identity["start_utc"]):
        return f"Polymarket '{slug}' scheduled start does not match this ESPN game"

    if _poly_side_outcome(market, identity, "home") is None or _poly_side_outcome(market, identity, "away") is None:
        labels = ", ".join(str(o.get("outcome") or "?") for o in market.get("outcomes") or []) or "none"
        return (
            f"Polymarket '{title}' outcomes ({labels}) do not name "
            f"{identity['away']['name']} and {identity['home']['name']}"
        )
    return ""


def _find_poly_game_market(sport: str, identity: dict, side: str, report: dict) -> tuple[dict | None, str, bool]:
    """One validated full-game moneyline for this exact game.

    Returns ``(market, reason, refuse)``. ``refuse`` marks an answer the caller
    must not paper over: several full-game candidates survived validation and
    picking one would be a guess about which bet the caller meant.
    """
    transport: dict = {}
    markets = _search_polymarket(_matchup_query(identity), sport, report=transport) or []
    if transport.get("transport") == "error":
        report.update({"outcome": "error", "detail": transport.get("detail", ""), "count": 0})
        return None, f"Polymarket search failed: {transport.get('detail', '')}", False

    report["count"] = len(markets)
    if not markets:
        report.update({"outcome": "empty", "detail": "Polymarket returned no markets for this matchup"})
        return None, report["detail"], False

    valid, rejected, seen = [], [], set()
    for market in markets:
        key = str(market.get("market_id") or market.get("slug") or id(market))
        if key in seen:
            continue
        seen.add(key)
        reason = _poly_market_identity(market, {**identity, "sport": sport}, side)
        if reason:
            rejected.append(reason)
        else:
            valid.append(market)

    if not valid:
        detail = "; ".join(rejected[:3])
        report.update({"outcome": "unmatched", "detail": detail})
        return None, detail, False

    if len(valid) > 1:
        slugs = ", ".join(str(m.get("slug") or m.get("market_id")) for m in valid)
        detail = f"ambiguous full-game candidates: {slugs}"
        report.update({"outcome": "unmatched", "detail": detail})
        return None, f"Refusing {detail} — cannot tell which market you mean", True

    report["outcome"] = "ok"
    return valid[0], "", False


# ============================================================
# Schedule + Market Orchestration
# ============================================================


def _scheduled_game_identity(game: dict) -> dict | None:
    """The identity `_game_identity` builds, from a dashboard scoreboard row.

    `_extract_games` has already flattened ESPN's event into home and away team
    dicts and a start time, so the dashboard reaches the same teams, start and
    calendar days without fetching a summary per game.
    """
    return _game_identity(
        {
            "competitors": [
                {"team": game.get("home") or {}, "home_away": "home"},
                {"team": game.get("away") or {}, "home_away": "away"},
            ],
            "game_info": {"start_time": game.get("start_time"), "neutral_site": game.get("neutral_site")},
        }
    )


def _kalshi_game_moneyline(kalshi_events: list[dict], sport: str, identity: dict) -> dict | None:
    """This game's Kalshi full-game winner prices, or None.

    Only when exactly one ticker per side passes ``_kalshi_ticker_identity`` and
    both carry a probability strictly between 0 and 1: anything else is
    ambiguous or half a market, and compare_odds explains why per game.
    """
    result = {}
    winner_event = None
    for event in kalshi_events or []:
        for market in event.get("markets") or []:
            ticker = str(market.get("ticker", "") or "")
            price = market.get("yes_price")
            if not _kalshi_cents(price):
                continue
            for side in ("home", "away"):
                if _kalshi_ticker_identity(ticker, sport, identity, side):
                    continue
                parent = ticker.rsplit("-", 1)[0]
                if (
                    not _market_open(market, event)
                    or side in result
                    or parent != event.get("event_ticker")
                    or winner_event not in (None, parent)
                ):
                    return None
                winner_event = parent
                result[side] = {"team": identity[side]["name"], "ticker": ticker, "implied_probability": price / 100}
    if len(result) != 2:
        return None
    result["gap"] = round(abs(result["home"]["implied_probability"] - result["away"]["implied_probability"]), 4)
    return result


# A whole answer for one game (compare_odds) or one slate (get_todays_markets)
# is reused for a short while: an agent asks for the same game again within
# one question, and many people ask about tonight's same few games. Venue
# responses underneath keep their own, shorter caches.
ODDS_CACHE_ENV = "SPORTS_SKILLS_ODDS_CACHE_SECONDS"
_DEFAULT_ODDS_CACHE_SECONDS = 60.0


def _odds_cache_seconds() -> float:
    raw = (os.environ.get(ODDS_CACHE_ENV) or "").strip()
    if not raw:
        return _DEFAULT_ODDS_CACHE_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return _DEFAULT_ODDS_CACHE_SECONDS
    return value if math.isfinite(value) and value >= 0 else _DEFAULT_ODDS_CACHE_SECONDS


def _cacheable_odds(result) -> bool:
    # A failed venue can still leave a useful answer. Retry it on the next read.
    if not isinstance(result, dict) or result.get("status") is not True:
        return False
    data = result.get("data")
    if not isinstance(data, dict) or data.get("warnings") or data.get("listing_gaps"):
        return False  # a Kalshi list read only in part, or not at all, is read again next time
    sources = data.get("sources", {})
    return isinstance(sources, dict) and all(
        isinstance(source, dict) and source.get("outcome") != "error" and not source.get("warnings")
        for source in sources.values()
    )


def _odds_cached(name: str, fields: tuple[str, ...], version: int = 4):
    """Serve ``name``'s successful results from the shared cache, keyed by ``fields``.

    Concurrent callers for the same key wait for the first one instead of
    repeating its venue searches. Failures are never stored. A new ``version``
    stops serving answers stored in an older shape.
    """

    def wrap(fn):
        @functools.wraps(fn)
        def cached(request_data: dict) -> dict:
            ttl = _odds_cache_seconds()
            params = request_data.get("params", {})
            # A pasted US market carries its own validated event and quotes.
            # Never reuse an ordinary comparison for extra inputs or vice versa.
            if ttl <= 0 or not isinstance(params, dict) or params.keys() - fields:
                return fn(request_data)
            if any(value is not None and not isinstance(value, str) for value in params.values()):
                return fn(request_data)
            parts = {f: params.get(f) or "" for f in fields}
            if "sport" in parts:
                parts["sport"] = parts["sport"].lower()
            if "date" in fields and not parts["date"]:
                # A live scoreboard can use a different feed than an explicit date.
                parts["today"] = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
            # Never reuse a pre-validation result across rolling SDK upgrades.
            key = f"markets:v{version}:{name}:{json.dumps(parts, sort_keys=True)}"
            hit = _shared_cache.get_or_wait(key)
            if _cacheable_odds(hit):
                return copy.deepcopy(hit)
            try:
                result = fn(request_data)
            except BaseException:
                _shared_cache.release(key)
                raise
            if _cacheable_odds(result):
                _shared_cache.put(key, result, ttl)
            else:
                _shared_cache.release(key)
            return result

        return cached

    return wrap


_COLLEGE = ("cbb", "cfb")


def _listing_warnings(warnings: list[str], refused: list[str], warned: set[str]) -> None:
    """Add each refused listing's warning once, however many of the day's games refused it."""
    for warning in refused:
        listing = warning.split(" ", 3)[2]
        if listing not in warned:
            warned.add(listing)
            warnings.append(warning)


def _college_slate_days(games: list[dict], date, incomplete) -> dict:
    """Each college sport's slate, by venue day: ``{(sport, day): (rows, complete)}``.

    A day is checked whole only when the sport's schedule came back complete and is that day's:
    the asked date, or, with no date asked, the one day every row of the sport is played on.
    """
    rows_of: dict[str, list[dict]] = defaultdict(list)
    for game in games:
        if game.get("sport") in _COLLEGE:
            rows_of[game["sport"]].append(game)
    days: dict = {}
    for sport, rows in rows_of.items():
        venue_days = sorted({_venue_day(row.get("start_time")) for row in rows})
        for day in venue_days:
            whole = sport not in incomplete and (day == date if date else len(venue_days) == 1) and bool(day)
            days[sport, day] = (rows, whole)
    return days


def _college_slate_answer(days: dict, sport: str, game: dict, identity: dict) -> dict:
    """One slate game's answer from its day, the day judged once for every game on it."""
    day = identity.get("venue_date") or ""
    identity["event_id"] = str(game.get("event_id") or "")
    if not day or not identity["event_id"]:
        return {"priced": None, "refused": {}, "error": ""}
    key = (sport, day, "answers")
    if key not in days:
        try:
            days[key] = _college_day(sport, day, slate=days.get((sport, day), ([], False)))
        except Exception as exc:
            days[key] = {"answers": {}, "error": str(exc)}
    found = days[key]
    answer = found["answers"].get(identity["event_id"], {"priced": None, "refused": {}})
    return {**answer, "error": found["error"]}


def _college_answers_from(sport: str, games: list[dict], date, incomplete, events: list[dict]) -> dict:
    """The answer for every ``sport`` game in ``games``, from Kalshi listings the caller already read.

    ``{event_id: {"priced": (event, codes) or None, "refused": {listing: warning}}}``, each venue day
    judged once, as ``_college_answers`` judges it; for a caller that reads other listings, such as settled ones.
    """
    answers: dict = {}
    for (each, day), (rows, complete) in sorted(_college_slate_days(games, date, incomplete).items()):
        if each == sport:
            identities = [identity for identity in map(_college_identity, rows) if identity and identity["venue_date"] == day]
            answers.update(_college_answers(sport, identities, complete, events))
    return answers


def _one_game_per_contract(
    claims: list[tuple[dict, dict, dict]], board: list[dict], warnings: list[str], board_view: bool
) -> None:
    """Leave a Kalshi contract on at most one of the day's games.

    Each game reads the listings on its own, so two of them can both take one
    contract. Then neither game is priced from it: a listing two games claim
    prices none of them.
    """
    by_ticker = defaultdict(list)
    for claim in claims:
        for side in ("home", "away"):
            by_ticker[claim[2][f"{side}_ticker"]].append(claim)
    left_without: dict[str, list[str]] = {}  # one warning per listing, naming every game left without it
    for ticker, shared in by_ticker.items():
        if len({claim[2].get("event_id") or id(claim[2]) for claim in shared}) < 2:
            continue
        for game_entry, _, row in shared:
            if any(kept is row for kept in board):
                board[:] = [kept for kept in board if kept is not row]
            games = left_without.setdefault(str(ticker).rsplit("-", 1)[0], [])
            if row["name"] not in games:
                games.append(row["name"])
            game_entry.pop("kalshi_moneyline", None)
            if board_view:
                game_entry.pop("kalshi_markets", None)
    for listing, names in left_without.items():
        warnings.append(f"Kalshi listing {listing} matched more than one game; not used for {', '.join(map(repr, names))}")


@_odds_cached("get_todays_markets", ("sport", "date", "view"))
@_one_kalshi_budget
@_kalshi_gap_scope
def get_todays_markets(request_data: dict) -> dict:
    """Fetch ESPN schedule, search Kalshi, Polymarket, ProphetX, Novig and Gemini, return unified dashboard.

    Gemini is searched only for leagues it lists (every sport here except cbb); cbb skips it.

    Params:
        sport (str): Sport key (nba, nfl, etc.). Omit, or "all", for all sports.
        date (str): Date in YYYY-MM-DD format. Defaults to today.
        view (str): "full" (default) or "board": only Kalshi is searched and each game is
            a short summary, for slate-wide questions. The full dashboard of a big slate
            runs to hundreds of KB, mostly other venues' listings.
    """
    params = request_data.get("params", {})
    sport = params.get("sport")
    date = params.get("date")
    view = str(params.get("view") or "full").strip().lower()
    if view not in ("full", "board"):
        return _error(f"Invalid view {params.get('view')!r}. Use 'full' or 'board'.")

    if sport and str(sport).lower() != "all":
        sport = str(sport).lower()
        if sport not in SCOREBOARD_SPORTS:
            return _error(f"Unknown sport '{sport}'. Available: {', '.join(sorted(SCOREBOARD_SPORTS))}")
        sports = [sport]
    else:
        sports = sorted(SCOREBOARD_SPORTS)

    incomplete: set[str] = set()
    games, warnings = _fetch_all_schedules(sports, date, incomplete)
    coverage = {"incomplete_sports": sorted(incomplete)} if incomplete else {}

    if not games:
        return _success_partial(
            {"games": [], "count": 0, "markets_searched": False, **coverage},
            warnings,
            "No games found for the selected sport(s) and date.",
        )

    # Search prediction markets for each game: every (game, venue) search runs
    # side by side, then each game's results and warnings are read back in order.
    venues = (
        ("kalshi", "Kalshi", _search_kalshi),
        ("polymarket", "Polymarket", _search_polymarket),
        ("prophetx", "ProphetX", functools.partial(_search_prophetx, games_only=True)),
        ("novig", "Novig", _search_novig),
        ("gemini", "Gemini", _search_gemini),
    )
    if view == "board":
        venues = venues[:1]
    plans = []
    calls = []
    meetings = Counter()
    starts = Counter()
    seen_events = set()
    college_days = _college_slate_days(games, date, incomplete)
    for game in games:
        # ESPN display names match nothing on these venues: neither titles a
        # game "Dallas Mavericks Denver Nuggets", and Kalshi titles games by
        # city. Search the way compare_odds does — by mascot, and on Kalshi by
        # the game series ticker. The display names are only left for a game
        # ESPN named no teams for, where there is no identity to search from.
        identity = _scheduled_game_identity(game)
        home_name = game["home"].get("name", "")
        away_name = game["away"].get("name", "")
        if identity:
            identity["sport"] = game["sport"]
            key = (
                game["sport"],
                identity["venue_date"],
                identity["away"]["abbreviation"],
                identity["home"]["abbreviation"],
            )
            identity["meeting"] = key
            # A row ESPN lists twice is still one game.
            event_key = (game["sport"], game.get("event_id")) if game.get("event_id") else id(game)
            if event_key not in seen_events:
                seen_events.add(event_key)
                meetings[key] += 1
                starts[key, identity["start_utc"]] += 1
            search_query = _matchup_query(identity)
        else:
            search_query = f"{away_name} {home_name}" if away_name and home_name else game.get("name", "")
        sport_key = game["sport"]
        reports = {name: {} for name, _, _ in venues}
        plans.append((game, search_query, reports, identity))
        for name, _, search in venues:
            if name == "kalshi" and identity and sport_key in _COLLEGE:
                answer = _college_slate_answer(college_days, sport_key, game, identity)
                calls.append(lambda i=identity, sp=sport_key, r=reports[name], a=answer: _college_kalshi_search(i, sp, r, a))
            elif name == "kalshi" and identity:
                find = _board_kalshi_game if view == "board" else _search_kalshi_game
                calls.append(
                    lambda i=identity, sp=sport_key, r=reports[name], f=find: _on_the_venue_day(f(i, sp, report=r), i)
                )
            else:
                calls.append(functools.partial(search, search_query, sport_key, report=reports[name]))

    for game, _, _, identity in plans:
        if identity:
            key = identity["meeting"]
            identity["repeat_matchup"] = meetings[key] > 1
            identity["ambiguous_start"] = starts[key, identity["start_utc"]] > 1

    outcomes = iter(_run_parallel(calls))
    dashboard = []
    board = []
    claims = []
    warned: set[str] = set()
    for game, search_query, reports, identity in plans:
        found = {}
        for name, label, _ in venues:
            result, exc = next(outcomes)
            report = reports[name]
            if exc is not None:
                warnings.append(f"{label} search failed for '{search_query}': {exc}")
            elif report.get("transport") == "error":
                warnings.append(f"{label} search failed for '{search_query}': {report.get('detail', '')}")
            elif name == "novig":
                warnings.extend(_novig_warnings(report, search_query))
            elif name == "gemini":
                warnings.extend(_gemini_warnings(report, search_query))
            else:
                # A listing read only in part: what was found is shown, and the gap is said.
                warnings.extend(
                    f"{label} partial coverage for '{search_query}': {w.get('message', '')}"
                    for w in report.get("warnings", [])
                )
            _listing_warnings(warnings, report.get("college_warnings") or [], warned)
            found[name] = result or []

        # Both views must see the same rows. Do not rewrite a shared search/cache result.
        found["kalshi"] = [
            {**event, "markets": _unique_dashboard_rows(event["markets"])}
            if event.get("markets") else event
            for event in found["kalshi"]
        ]
        # A college game's answer already weighs a day ESPN listed only in part.
        eligible = (
            (game["sport"] not in incomplete or game["sport"] in _COLLEGE)
            and isinstance(game.get("status"), str)
            and game["status"] in _DASHBOARD_STATES
            and game.get("event_id")
        )
        moneyline = _kalshi_game_moneyline(found["kalshi"], game["sport"], identity) if identity and eligible else None
        if view == "board":
            game_entry = {
                key: game.get(key)
                for key in ("sport", "event_id", "name", "short_name", "start_time", "status", "status_detail")
            }
            game_entry["home"] = {k: game["home"].get(k) for k in ("name", "abbreviation", "score")}
            game_entry["away"] = {k: game["away"].get(k) for k in ("name", "abbreviation", "score")}
            game_entry["kalshi_market_count"] = sum(len(e.get("markets") or []) for e in found["kalshi"])
            if moneyline:
                # Keep the two source contracts, not all props or a synthetic opposite price.
                winners = {moneyline[side]["ticker"] for side in ("home", "away")}
                game_entry["kalshi_markets"] = []
                for event in found["kalshi"]:
                    sides = [
                        m for m in event.get("markets") or []
                        if m.get("ticker") in winners and _market_open(m, event) and _kalshi_cents(m.get("yes_price"))
                    ]
                    if sides:
                        game_entry["kalshi_markets"].append({**event, "markets": sides})
        else:
            game_entry = {
                **game,
                "kalshi_markets": found["kalshi"],
                "polymarket_markets": found["polymarket"],
                "prophetx_markets": found["prophetx"],
                "novig_markets": found["novig"],
                "gemini_markets": found["gemini"],
            }
        if moneyline:
            game_entry["kalshi_moneyline"] = moneyline
            board.append(
                {
                    "sport": game["sport"],
                    "event_id": game.get("event_id"),
                    "name": game.get("name") or f"{identity['away']['name']} @ {identity['home']['name']}",
                    "start_time": game.get("start_time"),
                    "status": game.get("status"),
                    "status_detail": game.get("status_detail"),
                    "home": moneyline["home"]["team"],
                    "home_probability": moneyline["home"]["implied_probability"],
                    "home_ticker": moneyline["home"]["ticker"],
                    "away": moneyline["away"]["team"],
                    "away_probability": moneyline["away"]["implied_probability"],
                    "away_ticker": moneyline["away"]["ticker"],
                    "gap": moneyline["gap"],
                }
            )
            claims.append((game_entry, identity, board[-1]))
        dashboard.append(game_entry)

    _one_game_per_contract(claims, board, warnings, view == "board")
    board.sort(key=lambda row: (row["gap"], row["name"]))
    return _success_partial(
        {
            "games": dashboard,
            **coverage,
            "count": len(dashboard),
            "markets_searched": True,
            "view": view,
            # Closest game first, biggest favorite last: one read answers
            # "closest odds tonight" without a compare_odds call per game.
            "moneyline_board": board,
            "moneyline_board_note": (
                "Kalshi full-game winner prices for the games with one validated market per side,"
                " sorted by gap (closest first). A game missing here had no such market with a"
                " price, which can happen once it has started; use compare_odds on one game for"
                " every venue and ESPN's line."
            ),
        },
        warnings,
        f"Found {len(dashboard)} game(s) with market data."
        + (" Results are incomplete: some reads failed or were partial (see warnings)." if warnings else ""),
    )


#: Kalshi's per-game player lines: what is counted -> its series.
PLAYER_PROP_SERIES = {
    "nba": {
        "points": "KXNBAPTS",
        "rebounds": "KXNBAREB",
        "assists": "KXNBAAST",
        "threes": "KXNBA3PT",
        "points_rebounds_assists": "KXNBAPRA",
    },
    "nfl": {
        "touchdowns": "KXNFLTD",
        "passing_yards": "KXNFLPASSYDS",
        "passing_touchdowns": "KXNFLPASSTDS",
        "rushing_yards": "KXNFLRSHYDS",
        "receiving_yards": "KXNFLRECYDS",
        "receptions": "KXNFLREC",
    },
}
#: Kalshi's per-game over/unders and spreads: sport -> line -> its series.
GAME_LINE_SERIES = {
    sport: {"total": f"KX{code}TOTAL", "spread": f"KX{code}SPREAD"}
    for sport, code in {
        "nba": "NBA",
        "wnba": "WNBA",
        "nfl": "NFL",
        "nhl": "NHL",
        "mlb": "MLB",
        "cbb": "NCAAMB",
        "cfb": "NCAAF",
        "epl": "EPL",
        "ucl": "UCL",
        "laliga": "LALIGA",
        "bundesliga": "BUNDESLIGA",
        "seriea": "SERIEA",
        "ligue1": "LIGUE1",
        "mls": "MLS",
    }.items()
}
#: Leagues whose Kalshi titles name the visitor first, checked against the schedule: "Portland vs Boston" is
#: played in Boston, and was read as a game in Portland. College games on neutral ground come either way round,
#: and soccer lists the home team first.
_VISITOR_FIRST = ("nba", "nfl", "nhl")
#: A game's status while it is played, breaks included.
_BEING_PLAYED = ("live", "halftime", "period_break")
#: The longest the lines wait for ESPN to say which of their games are on neutral ground.
_NEUTRAL_READ_SECONDS = 3
#: A night's list stays short enough to read whole; a player's own list is never cut.
_PROP_LINES_SHOWN = 60
_PROP_PLAYERS_PER_GAME = 3


def _kalshi_lines(sport: str, query: str, date: str, series: dict[str, str], key: str) -> tuple:
    """Open events of each named series, each with its name under ``key``: ``(events, dates, warnings)``."""
    names = list(series)
    reports: list[dict] = [{} for _ in names]
    reads = _run_parallel(
        [
            functools.partial(_search_kalshi, query, sport, report=report, series_ticker=series[name], limit=1000)
            for name, report in zip(names, reports)
        ]
    )
    events, dates, warnings = [], set(), []
    for name, report, (found, exc) in zip(names, reports, reads):
        if exc is not None or report.get("transport") == "error":
            warnings.append(f"{name} lines could not be read: {exc or report.get('detail')}")
            continue
        if report.get("incomplete"):
            warnings.append(f"{name} lines were read only in part: {report['incomplete']}")
        for event in found or []:
            game_date, _ = _kalshi_event_date_pair(event["event_ticker"].partition("-")[2])
            lines = [m for m in event["markets"] if _market_open(m) and _yes_priced(m)]
            if not lines:
                continue
            dates.add(game_date)
            if not date or game_date == date:
                events.append({**event, key: name, "game_date": game_date, "markets": lines})
    events.sort(key=lambda event: (event["game_date"] or "", names.index(event[key]), event["title"]))
    return events, sorted(day for day in dates if day), warnings


#: Leagues whose line titles name schools the way Kalshi writes them ("Arizona St. vs Washington").
_COLLEGE_LINE_SPORTS = ("cfb", "cbb")


#: "A vs B", "A at B", "A @ B": the joins of a two-school query, kept by ``split``.
_SCHOOL_PAIR = re.compile(r"(\s+(?:vs\.?|at)\s+|\s*@\s*)", re.IGNORECASE)


def _nameless_side(sport: str, query) -> str:
    """The part of a query that was given but can name no team, or ``""``.

    That is the whole query, or one side of two teams ("??? vs Boston", "Boston @ 勇士"), when its text has
    no word left once case, accents and punctuation are folded away, and no alias of the league's team
    lookups is written that way. A side left blank ("Celtics @") is no side. A blank query names nothing to
    refuse: it asks for every game.
    """
    query = str(query or "").strip()
    path = _ESPN_SPORT_PATHS.get(sport, "")
    aliases = {**_espn_base._TEAM_NICKNAMES.get(path, {}), **_espn_base._TEAM_CODE_ALIASES.get(path, {})}
    sides = [query, *(part.strip() for part in _SCHOOL_PAIR.split(query)[::2])] if query else []
    return next((side for side in sides if side and not _folded(side) and side.casefold() not in aliases), "")


def _kalshi_school_spelling(query: str) -> tuple[str, list[str]]:
    """``("Arizona St. vs Washington", ["Arizona St."])``: each school of the query whose name ends in "State",
    as Kalshi writes it, and the names so rewritten. "Cal State Northridge" is Kalshi's own spelling, and
    "State" alone names no school."""
    parts = _SCHOOL_PAIR.split(query)
    schools = []
    for i in range(0, len(parts), 2):
        spelled = re.sub(r"(?i)(?<=\w)\s+state\s*$", " St.", parts[i].strip())
        if spelled != parts[i].strip():
            parts[i] = spelled
            schools.append(spelled)
    return "".join(parts), schools


def _school_sides(event: dict) -> list[str]:
    """The two schools of a Kalshi game, from its title ("Duke vs Arizona: Total Points"), as ``_school_key``."""
    return [_school_key(side) for side in re.split(r" (?:vs\.?|at|@) ", str(event.get("title") or "").partition(":")[0])]


def _is_the_game_named(event: dict, spelled: str) -> bool:
    """A query with a "State" name rewritten names the game exactly: one school is one side, and a pair is
    the game's two schools, either way round, so "Arizona St. vs Arizona" is no game of Arizona St.'s."""
    asked = [_school_key(name) for name in _SCHOOL_PAIR.split(spelled)[::2]]
    sides = _school_sides(event)
    if len(asked) == 1:
        return asked[0] in sides
    return len(asked) == 2 and asked[0] != asked[1] and sorted(asked) == sorted(sides)


def _school_key(name: str) -> str:
    """A school's name with case and dots aside: "Arizona St." and "arizona st" are "arizona st"."""
    return " ".join(re.findall(r"\w+(?:'\w+)?", str(name or "").lower()))


def _the_school_asked(events: list[dict], query: str) -> list[dict]:
    """The games of the school named, when a name matched more than one.

    A game with a side named exactly as asked wins: "Arizona" is Duke vs Arizona, not Arizona St. vs
    Washington. Without one, a game matched only through "<query> St." is another school's and is dropped.
    """
    asked = _school_key(query)
    sides = _school_sides
    exact = [event for event in events if asked in sides(event)]
    if exact:
        return exact
    sibling = f"{asked} st"

    def named_otherwise(side):
        return side != sibling and re.search(rf"(?<!\w){re.escape(asked)}(?!\w)", side) is not None

    return [event for event in events if sibling not in sides(event) or any(map(named_otherwise, sides(event)))]


#: Kalshi's name for a school that neither ESPN's school name nor its nickname gives.
_KALSHI_SCHOOLS = {
    "Long Island University": "LIU",
    "Miami": "Miami (FL)",
    "SE Louisiana": "Southeastern Louisiana",
    "Seattle U": "Seattle",
}


def _schools_by_full_name(sport: str, query: str) -> list[set[str]]:
    """The names, as ``_school_key``, of each school asked, when one is asked by ESPN's full name: "Washington Huskies".

    Empty when no school of the query is, or ESPN's team list could not be read.
    """
    from sports_skills.kalshi._connector import _plain

    asked = _SCHOOL_PAIR.split(query)[::2]
    if not any(" " in name.strip() for name in asked):
        return []
    # Asked once: this only widens a search that found nothing, and must not hold its reply up. Not kept
    # either: the cache is shared with get_teams, and a list that cannot be read would stay there.
    listed = _espn_base.espn_request(_ESPN_SPORT_PATHS[sport], "teams", {"limit": 1000}, max_retries=0, cache=False)
    listed = _espn_base._team_list(listed)
    places = Counter(_folded(team.get("location")) for team in listed)
    teams = defaultdict(set)
    for team in listed:
        place, nickname = team.get("location"), team.get("nickname")
        # Of two schools in one place ("Troy Trojans", "Troy Vikings"), its name is the one that goes by it.
        shared = places[_folded(place)] > 1 and _folded(nickname) != _folded(place)
        names = (None if shared else place, nickname, _KALSHI_SCHOOLS.get(str(place)))
        teams[_folded(team.get("displayName"))] |= {
            _school_key(_kalshi_school_spelling(_plain(name))[0]) for name in names if name and isinstance(name, str)
        }
    found = [teams.get(_folded(name)) for name in asked]
    if not any(found):
        return []
    return [names or {_school_key(_kalshi_school_spelling(name)[0])} for names, name in zip(found, asked)]


def _bowl_schools(query: str) -> str:
    """"Louisiana Ragin' Cajuns vs Jacksonville State Gamecocks" for "New Orleans Bowl", ESPN's "AWM New Orleans Bowl".

    Empty when that name is not one bowl on ESPN's page, or the page could not be read.
    """
    words = " ".join(_folded(query)).partition("bowl")[0]
    asked = f" {re.sub(r'^(?:(?:the|20[0-9][0-9]) )+', '', words)}bowl "
    # ESPN's undated page has every bowl of the season during the bowls.
    read = functools.partial(
        _espn_base.espn_with_deadline, time.monotonic() + _NEUTRAL_READ_SECONDS, _fetch_schedule, "cfb", None
    )
    [(games, _)] = _run_parallel([read])
    found = [game for game in games or [] if asked in f" {' '.join(_folded(game['event_note']))} "]
    return " vs ".join(found[0][side]["name"] for side in ("away", "home")) if len(found) == 1 else ""


def _is_the_game_of(event: dict, schools: list[set[str]]) -> bool:
    """One school is one side of the game, and two are its two sides, either way round. A side is the whole name."""
    sides = _school_sides(event)
    if len(schools) == 1:
        return not schools[0].isdisjoint(sides)
    return len(schools) == len(sides) == 2 and any(
        first in schools[0] and second in schools[1] for first, second in (sides, sides[::-1])
    )


def _lines_counted(shown: int, listed: int, kind: str, warnings: list[str]) -> tuple[str, str]:
    """``("3 of 9 open Kalshi lines", "")``; with a list read in part, the count is of the lines returned and says so."""
    if not warnings:
        return f"{shown} of {listed} open Kalshi {kind}lines", ""
    return (
        f"{shown} of the {listed} open Kalshi {kind}lines returned",
        f" The listing is incomplete: {'; '.join(warnings)}.",
    )


#: No line found while a list failed: an outage is not a line that is not open.
_UNREAD_LINES = (
    "No open Kalshi line was found in the lists that answered, but some could not be read in full (see warnings):"
    " do not say the line is not open."
)


def _nearest_even(lines: list[dict]) -> dict:
    return min(lines, key=lambda line: (round(abs(_middle(line) - 50), 4), *_tie_order(line)))


#: Widest a game's main line may be, in cents: its YES and NO buy prices add up to at most 100 plus this.
#: On Kalshi's college, NBA, NFL and NHL ladders every main line that matched the posted line was 12 or
#: narrower, and every wider one was a lopsided book (64/96, 94/89) whose middle says little of the game.
_MAIN_LINE_WIDEST = 20


def _near_even(line: dict) -> bool:
    """Both of a line's prices are from 40 to 60 cents."""
    return all(40 <= line[side] <= 60 for side in ("yes_price", "no_price"))


_MARGIN_TITLE_RE = re.compile(r"(.+) wins by over (\S+ \S+)")


def _priced_as_the_other_team(main: dict, shown: list[dict]) -> bool:
    """Another team's line at the same number, shown at the same YES price or a cent from it.

    Utah at 48 and Chicago at 47 cents to win by over 1.5 was a game Kalshi's winner prices gave to Chicago.
    """
    own = _MARGIN_TITLE_RE.fullmatch(main["title"])
    return bool(own) and any(
        (other := _MARGIN_TITLE_RE.fullmatch(line["title"]))
        and other[1] != own[1]
        and other[2] == own[2]
        and abs(line["yes_price"] - main["yes_price"]) <= 1
        for line in shown
    )


def _main_line(shown: list[dict]) -> dict | None:
    """The line people mean among those shown: nearest an even price, with both sides quoted and close.

    A line with one side for sale, or sides far apart, is not one: none of them is named.
    """
    quoted = [
        line
        for line in shown
        if type(line.get("no_price")) in (int, float)
        and line["yes_price"] + line["no_price"] - 100 <= _MAIN_LINE_WIDEST
    ]
    return _nearest_even(quoted) if quoted else None


def _main_player_lines(lines: list[dict], players_shown: int) -> list[dict]:
    """Each player's line nearest an even price, highest line first."""
    by_player: dict[str, list[dict]] = {}
    for line in lines:
        by_player.setdefault(line["title"].split(":")[0], []).append(line)
    main = [_nearest_even(own) for own in by_player.values()]

    def height(line):
        number = re.search(r"(\d+(?:\.\d+)?)\+", line["title"])
        return (float(number[1]) if number else 0, _middle(line))

    return sorted(main, key=height, reverse=True)[:players_shown]


@_odds_cached("get_player_props", ("sport", "query", "stat", "date"))
@_one_kalshi_budget
@_kalshi_gap_scope
def get_player_props(request_data: dict) -> dict:
    """Kalshi's player lines for a night's games, or every line for one player.

    Params:
        sport (str): "nba" or "nfl".
        query (str): Optional player or team name.
        stat (str): Optional, one key of PLAYER_PROP_SERIES[sport].
        date (str): Optional US Eastern game date, YYYY-MM-DD.
    """
    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").strip().lower()
    query = str(params.get("query") or "").strip()
    stat = str(params.get("stat") or "").strip().lower()
    date = str(params.get("date") or "").strip()
    series = PLAYER_PROP_SERIES.get(sport)
    if not series:
        return _error(f"Player lines are read for: {', '.join(PLAYER_PROP_SERIES)}. Got sport {params.get('sport')!r}.")
    if stat and stat not in series:
        return _error(f"Unknown stat {params.get('stat')!r} for {sport}. Use one of: {', '.join(series)}.")
    if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        return _error(f"Invalid date {params.get('date')!r}. Use YYYY-MM-DD.")

    if stat:
        series = {stat: series[stat]}
    events, dates, warnings = _kalshi_lines(sport, query, date, series, "stat")
    # Every list failed outright. A list read in part still has its dates and lines.
    if len(warnings) == len(series) and not dates:
        return _error("; ".join(warnings))

    listed = sum(len(event["markets"]) for event in events)
    players_shown = max(1, min(_PROP_PLAYERS_PER_GAME, _PROP_LINES_SHOWN // max(1, len(events))))
    for event in events:
        # A player's name leaves one player: give the whole ladder. A team's leaves the roster.
        if not query or len({line["title"].split(":")[0] for line in event["markets"]}) > 1:
            event["markets"] = _main_player_lines(event["markets"], players_shown)
    shown = sum(len(event["markets"]) for event in events)
    counted, incomplete = _lines_counted(shown, listed, "player ", warnings)
    return _success_partial(
        {
            "sport": sport,
            "kalshi": events,
            "lines_shown": shown,
            "lines_listed": listed,
            "dates_listed": dates,
        },
        warnings,
        f"{counted}. A player's line shown for a night is the one nearest an"
        f" even price; pass query with a player's name for all of that player's lines.{incomplete}"
        if listed
        else "Kalshi lists no open player line for this request. dates_listed has the game dates that have lines."
        if not warnings
        else _UNREAD_LINES,
    )


@_odds_cached("get_game_lines", ("sport", "query", "line", "date"), version=7)
@_one_kalshi_budget
@_kalshi_gap_scope
def get_game_lines(request_data: dict) -> dict:
    """Kalshi's over/unders and spreads: each game's main line, or the ladder of a named game.

    Params:
        sport (str): One key of GAME_LINE_SERIES, or a league name.
        query (str): Optional team name, or a college football bowl's name.
        line (str): Optional, "total" or "spread".
        date (str): Optional US Eastern game date, YYYY-MM-DD.
    """
    from sports_skills.kalshi._connector import _sport_code

    params = request_data.get("params", {})
    sport = _sport_code(params.get("sport"))
    query = str(params.get("query") or "").strip()
    line = str(params.get("line") or "").strip().lower()
    date = str(params.get("date") or "").strip()
    series = GAME_LINE_SERIES.get(sport)
    if not series:
        return _error(f"Game lines are read for: {', '.join(GAME_LINE_SERIES)}. Got sport {params.get('sport')!r}.")
    if line and line not in series:
        return _error(f"Unknown line {params.get('line')!r}. Use one of: {', '.join(series)}.")
    if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        return _error(f"Invalid date {params.get('date')!r}. Use YYYY-MM-DD.")
    if line:
        series = {line: series[line]}
    unknown_bowl, read_as = False, ""
    # Before any market or schedule is read: "???" is not a blank query, and "Boston vs ???" is not "Boston".
    nameless = _nameless_side(sport, query)
    if nameless:
        read_as = f"No team can be read from {nameless!r}, so no game is named. "
        events, dates, warnings = [], [], []
    elif sport == "cfb" and "bowl" in _folded(query):
        schools = _bowl_schools(query)
        if schools:
            # Arizona plays in the Holiday Bowl: "Arizona bowl game" was told that the Arizona Bowl's line is not open.
            read_as = f"This is the bowl called {query!r}, {schools}; for a school's own bowl game ask with the school's name alone. "
        query, unknown_bowl = schools or query, not schools
    if not nameless and sport in _COLLEGE_LINE_SPORTS and query:
        spelled, schools = _kalshi_school_spelling(query)
        every, dates, warnings = _kalshi_lines(sport, spelled, "", series, "line")
        if schools:
            # "Washington State" is one school: a game of Washington and Arizona St. has its words, not it.
            every = [event for event in every if _is_the_game_named(event, spelled)]
        else:
            every = _the_school_asked(every, query)
        events = [event for event in every if not date or event["game_date"] == date]
        dates = sorted({event["game_date"] for event in every if event["game_date"]})
        if schools and not every:
            # No such school listed: the words asked, read as they are written.
            events, dates, warnings = _kalshi_lines(sport, query, date, series, "line")
        if not dates and not warnings and (named := _schools_by_full_name(sport, query)):
            every, _, warnings = _kalshi_lines(sport, "", "", series, "line")
            every = [event for event in every if _is_the_game_of(event, named)]
            events = [event for event in every if not date or event["game_date"] == date]
            dates = sorted({event["game_date"] for event in every if event["game_date"]})
    elif not nameless:
        events, dates, warnings = _kalshi_lines(sport, query, date, series, "line")
    # Every list failed outright. A list read in part still has its dates and lines.
    if len(warnings) == len(series) and not dates:
        return _error("; ".join(warnings))

    games, off, settled = {}, "", ""
    # Only a league with an ESPN schedule here (not the soccer ones) has one to read: the others answer without it.
    if not nameless and not events and not warnings and sport in _ESPN_SPORT_PATHS and sport not in _COLLEGE:
        games, off, matchups, settled = _team_games(sport, query, date)
        if matchups and not settled:
            # Kalshi titles a game by place ("Golden State"), so "GSW" or "Dubs" found none of its lines though
            # the schedule had named the game: they are looked up by its teams and date instead.
            every, _, warnings = _kalshi_lines(sport, "", "", series, "line")
            every = [
                event for event in every if _kalshi_event_date_pair(event["event_ticker"].partition("-")[2]) in matchups
            ]
            events = [event for event in every if not date or event["game_date"] == date]
            dates = sorted({event["game_date"] for event in every if event["game_date"]})
            if events:
                # The answer the full name gets, which has the lines and no schedule.
                games, off = {}, ""
    coming = games.get("next_game", {})
    if settled:
        # A past day: the games around it are over, and today's lines are no answer for it.
        return _success_partial({"sport": sport, "kalshi": [], "lines_shown": 0, "lines_listed": 0, "dates_listed": dates, **games}, warnings, read_as + settled)
    if off:
        # "The spread tonight" was "not open yet" on a night the team did not play.
        read_as += off
        if coming.get("game_date") in dates:
            following = get_game_lines({"params": {**params, "date": coming["game_date"]}})
            return {**following, "message": f"{read_as}These are the lines of the next game. {following['message']}"}

    listed = sum(len(event["markets"]) for event in events)
    ladder = bool(query) and len(events) <= 2 * len(series)
    fell_back = unnamed = False
    level = set()  # Games whose main line is priced like the other team's at that number.
    neutral = _neutral_pairs(sport, {e["game_date"] for e in events if e["game_date"]}) if sport in _VISITOR_FIRST else set()
    for event in events:
        lines = event.pop("markets")
        # The Super Bowl, the one NFL game of February, is at neither team's stadium.
        # So is a game ESPN marks neutral, such as the NBA's in Paris.
        pair = _kalshi_event_date_pair(event["event_ticker"].partition("-")[2])
        if sport in _VISITOR_FIRST and not (sport == "nfl" and (event["game_date"] or "")[5:7] == "02") and pair not in neutral:
            event["title"] = event["title"].replace(" vs ", " at ", 1)
        in_doubt = [m for m in lines if 10 <= m["yes_price"] <= 90] if ladder else []
        fell_back = fell_back or (ladder and not in_doubt)
        # Only a line the answer shows: one left out was named as the line at 94 and 89 cents.
        if main := _main_line(in_doubt):
            # Ahead of the rungs: a reader took the most traded one for the line.
            event["main_line"] = {key: main[key] for key in ("title", "yes_price", "no_price")}
            if _priced_as_the_other_team(main, in_doubt):
                level.add(event["event_ticker"])
        unnamed = unnamed or bool(in_doubt and not main)
        event["markets"] = in_doubt or [_nearest_even(lines)]
    shown = sum(len(event["markets"]) for event in events)
    counted, incomplete = _lines_counted(shown, listed, "", warnings)
    if not listed and warnings:
        message = _UNREAD_LINES
    elif unknown_bowl and not listed:
        message = (
            "Kalshi names the two schools of a bowl, not the bowl, and this name did not match one bowl on ESPN's page:"
            " ask again with the two schools. This does not say that its line is not open."
        )
    elif "last_game" in games and (games["last_game"]["game_date"] == date != coming.get("game_date") or not (date or coming)):
        message = "last_game is over, so it has no line any more: give its result, and do not say that a line is still to open."
    elif coming.get("status") in _BEING_PLAYED and date in ("", coming["game_date"]):
        message = (
            f"next_game is being played, and has no open {' or '.join(series)} any more: give its score,"
            " and the winner prices in kalshi_moneyline when it has them."
        )
    elif "kalshi_moneyline" in coming and (off or date in ("", coming["game_date"])):
        # Told last, after "not open yet: say so", the prices were left out of the answer.
        message = (
            "Lead with next_game's winner prices, in kalshi_moneyline: the team the market favors and each team's chance."
            f" Then say that its {' and '.join(series)} {'is' if line else 'are'} not open yet. No other lookup has more."
        )
        if not date and "last_game" in games:
            message += " Asked about last_game or that opponent instead: it is over and has no line any more, so give its result."
    elif not listed:
        message = (
            "Kalshi's line for this request is not open yet, and no other lookup has it: say so."
            " This is about the spread and the total only: the game's winner can have a price already, in get_todays_markets for its date."
            " dates_listed has the game dates that have lines; the others open a few days ahead at most."
        )
        if not date and "last_game" in games:
            message += " last_game is over and has no line any more: asked about that game or that opponent, give its result."
    elif ladder:
        message = f"{counted}; those priced below 10 or above 90 cents are left out."
        named = {event["line"] for event in events if "main_line" in event}
        if named:
            message += (
                " main_line is the over/under or the spread people mean, the line shown nearest an even price;"
                " the rest are the same game at other numbers."
            )
        if "total" in named:
            message += (
                " When both prices of an over/under are near 50 cents, they alone favor neither side: say it is close"
                " to even, and pick a side only for a reason you name."
            )
        # A spread's line names the favorite only when it is priced near even: the Islanders were the team of a
        # 30/71 line "New York I wins by over 1.5 goals" while the books had Boston favored.
        # Both teams' "wins by over 1.5" at 48/53 lean neither way, though one of them is the main line.
        favors = [
            _near_even(event["main_line"]) and event["event_ticker"] not in level
            for event in events
            if event["line"] == "spread" and "main_line" in event
        ]
        if any(favors):
            message += (
                " The team named in a spread's main_line with both prices from 40 to 60 cents, and not within a"
                " cent of the other team's line at that number, is the one Kalshi's market favors, by about that margin,"
                " though another book can differ on a close game; prices near 50 cents do not mean that the teams"
                " are even."
            )
        if not all(favors):
            message += (
                " A spread's main_line with a price below 40 or above 60 cents, or within a cent of the other team's"
                " line at that number, says only that its team must win by more than that number: it does not say"
                " which team is the favorite."
            )
        if unnamed:
            message += (
                " A game without main_line has no line shown whose YES and NO prices are both quoted and add up"
                f" to {100 + _MAIN_LINE_WIDEST} cents or less, so none is the line people mean: do not name one."
            )
        if fell_back:
            message += " A game with no line from 10 to 90 cents shows its one line nearest an even price instead."
        message += incomplete
    else:
        message = (
            f"{counted}: each game's line nearest an even price.{incomplete}"
            if incomplete
            else f"The main line of every game listed, the one nearest an even price: {counted}."
            " The rest are the same games at other numbers, so no game is missing."
        )
    message = read_as + message
    return _success_partial(
        {"sport": sport, "kalshi": events, "lines_shown": shown, "lines_listed": listed, "dates_listed": dates, **games},
        warnings,
        message,
    )


def _team_schedule(sport: str, team: str) -> dict:
    """The team's ESPN schedule. Empty when no single team has the name, or it is not read in time."""
    deadline = time.monotonic() + _NEUTRAL_READ_SECONDS

    def read():
        return _espn_base.espn_with_deadline(deadline, _load_sport_module(sport).get_team_schedule, team_id=team)

    [(schedule, _)] = _run_parallel([read])
    return (schedule or {}).get("data") or {}


def _team_games(sport: str, query: str, date: str) -> tuple[dict, str, set, str]:
    """``(rows, why the date asked has no game, the games' Kalshi matchups, the whole answer when it is settled)``.

    Of the team or the two teams named, from the first team's ESPN schedule. With a second team named, only the
    games whose opponent (never the first team itself) has that name count. ``rows`` has ``last_game`` and
    ``next_game``: the team's latest finished game and its next one to play, or a game of ``date`` in their place.
    On a past day without a game (the first game after it is over too), they are the finished games either side of
    it, with their scores, and the settled answer says that no line is open for it. A game still to play has
    Kalshi's winner prices, when it is listed. The matchups are the ``(date, pair)`` of each game, as Kalshi's
    tickers carry them, both ways round. Empty without a schedule: the lines never fail with it.
    """
    team, *others = [part.strip() for part in _SCHOOL_PAIR.split(query)[::2]]
    data = _team_schedule(sport, team) if team else {}
    path = _ESPN_SPORT_PATHS[sport]

    def sides_of(game):
        return {side.get("home_away"): side.get("team") or {} for side in (game or {}).get("competitors") or []}

    def same(one, other):
        if one.get("id") and other.get("id"):
            return str(one["id"]) == str(other["id"])
        return bool(one.get("name")) and _folded(one.get("name")) == _folded(other.get("name"))

    # The second name is read as the first one is, from the league's list: "UTA" is Utah's "UTAH" there, and
    # "LA" can be either Los Angeles team. Without the list, each game's side is matched on its own.
    meant = {}
    if others and data:
        rows = _league_teams(sport)
        for other in others:
            found, near = _espn_base.match_team(path, other, rows) if rows else (None, [])
            meant[other] = {str(row["id"]) for row in ([found] if found else near)}

    def is_named(name, side):
        # "Warriors", or what the team lookups also read: "GSW", "Dubs". A name of no words is not in every name.
        if _folded(name) and set(_folded(name)) <= set(_folded(side.get("name"))):
            return True
        if meant.get(name) and side.get("id"):
            return str(side["id"]) in meant[name]
        row = {"id": "0", "displayName": side.get("name"), "abbreviation": side.get("abbreviation")}
        return bool(_espn_base.match_team(path, name, [row])[0])

    listed = [game for game in [*(data.get("events") or []), data.get("last_game"), data.get("next_game")] if game]
    own = data.get("team") or {}
    if not (own.get("id") or own.get("name")):
        # A page without its team: the one side in every game, else the side the first name asked is.
        common = None
        for game in listed:
            names = {_folded(side.get("name")) for side in sides_of(game).values() if side.get("name")}
            if names:
                common = names if common is None else common & names
        named = [game for game in listed if any(side.get("name") for side in sides_of(game).values())]
        everywhere = [side for side in sides_of(named[0]).values() if _folded(side.get("name")) in common] if named else []
        if len(everywhere) > 1:
            everywhere = [side for side in everywhere if is_named(team, side)]
        own = everywhere[0] if len(everywhere) == 1 else {}

    def opponent(game):
        mine = [side for side in sides_of(game).values() if same(own, side)]
        rest = [side for side in sides_of(game).values() if not same(own, side)]
        return rest[0] if len(mine) == 1 and len(rest) == 1 else None

    def usable(game):
        # ESPN's schedule can have an empty slot, with no teams and no status.
        sides, against = sides_of(game), opponent(game)
        return bool(
            (sides.get("home") or {}).get("name")
            and (sides.get("away") or {}).get("name")
            and _venue_day(game.get("start_time"))
            and game.get("status")
            and against
            and all(is_named(other, against) for other in others)
        )

    def over(game):
        return game["status"] == "closed"

    def called_off(game):
        return game["status"] in ("postponed", "cancelled")

    games, seen = [], set()
    for game in sorted((game for game in listed if usable(game)), key=lambda game: _parse_iso_utc(game["start_time"])):
        if (game["start_time"], game["name"]) not in seen:
            seen.add((game["start_time"], game["name"]))
            games.append(game)
    finished = [game for game in games if over(game)]
    to_come = [game for game in games if not over(game) and not called_off(game)]
    last, coming = (finished[-1] if finished else None), (to_come[0] if to_come else None)
    if not others:
        # ESPN's own picks, when they are of this page; the lists above are only as long as the page.
        last = data.get("last_game") if usable(data.get("last_game")) else last
        coming = data.get("next_game") if usable(data.get("next_game")) else coming
    meet = "These teams do not meet" if others else "This team has no game"
    off = settled = ""
    if date:
        day = _venue_day
        that_day = [game for game in games if day(game["start_time"]) == date]
        before = [game for game in finished if day(game["start_time"]) < date]
        after = [game for game in games if day(game["start_time"]) > date and not called_off(game)]
        following = after[0] if after else None
        if [game for game in that_day if game in to_come]:
            coming = next(game for game in that_day if game in to_come)
        elif [game for game in that_day if over(game)]:
            last = next(game for game in reversed(that_day) if over(game))
            settled = (
                f"The game on {date} is over and has no line any more: give its result, in last_game,"
                " and do not say that a line is still to open."
            )
        elif that_day or (games and day(games[0]["start_time"]) < date and following):
            # A day off between two listed games, or a game called off; a season's page can leave out its
            # playoffs, so a day after the last listed game is not said to have none.
            off = f"The game on {date} is {that_day[0]['status']}: say so first. " if that_day else (
                f"{meet} on {date}: say so first. "
            )
            last = before[-1] if before else None
            coming = following
        elif following and over(following):
            # Before the first game listed, which is over: no line is open for that day either.
            off, last, coming = f"No game of {'these teams' if others else 'this team'} is listed on {date}. ", None, following
        if off and not (coming and not over(coming)):
            # Nothing after the day is still to play: its games are over, and no line is open for it.
            around = [key for key, game in (("last_game", last), ("next_game", coming)) if game]
            settled = off + (
                f"{' and '.join(around)} {'is' if len(around) == 1 else 'are'} over and {'has' if len(around) == 1 else 'have'}"
                " no line any more: give the result, and do not say that a line is still to open."
                if around
                else "No other game of theirs is listed around it, so no line is open for it."
            )

    rows = {}
    for key, game in (("last_game", last), ("next_game", coming)):
        if not game:
            continue
        sides = {side["home_away"]: side for side in game["competitors"]}
        row = {"name": game["name"], "game_date": _venue_day(game["start_time"])}
        row |= {"start_time": game["start_time"], "status": game["status"]}
        played = over(game) or game["status"] in _BEING_PLAYED
        if played and all(side.get("score") is not None for side in sides.values()):
            row["score"] = ", ".join(f"{sides[side]['team']['name']} {sides[side]['score']}" for side in ("away", "home"))
        if key == "next_game" and not played and not called_off(game):
            identity = _game_identity({"competitors": game["competitors"], "game_info": game})
            [(events, _)] = _run_parallel([functools.partial(_board_kalshi_game, identity, sport)])
            if winner := _kalshi_game_moneyline(events, sport, identity):
                row["kalshi_moneyline"] = winner
        rows[key] = row
    matchups = set()
    for game in games:
        sides = sides_of(game)
        away, home = (
            _kalshi_team_code(sport, {"abbreviation": str(sides[side].get("abbreviation") or "").upper()})
            for side in ("away", "home")
        )
        if away and home:
            day = _venue_day(game["start_time"])
            matchups |= {(day, away + home), (day, home + away)}
    return rows, off, matchups, settled


def _neutral_pairs(sport: str, dates: set[str]) -> set[tuple[str, str]]:
    """The ``(date, pair)`` of each game ESPN marks as played on neutral ground, with the pair both ways round.

    A day that ESPN does not give in time has none: the lines never wait for it, nor fail with it.
    """
    deadline = time.monotonic() + _NEUTRAL_READ_SECONDS

    def read(*days):
        calls = [functools.partial(_espn_base.espn_with_deadline, deadline, _fetch_schedule, sport, day) for day in days]
        return [(_venue_day(game["start_time"]), game) for games, _ in _run_parallel(calls) for game in games or []]

    # The NFL's page is the whole week: its five days took 1.7 seconds one by one, the page 0.2.
    games = read(None) if sport == "nfl" and dates else []
    games += read(*sorted(dates - {day for day, _ in games}))
    pairs = set()
    for day, game in games:
        if game.get("neutral_site") is True:
            away, home = (_kalshi_team_code(sport, game[side]) for side in ("away", "home"))
            pairs |= {(day, f"{away}{home}"), (day, f"{home}{away}")}
    return pairs


def _yesterday() -> str:
    return (datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=1)).isoformat()


_UPSETS_SHOWN = 10
#: A settled listing counts for a day when it closed between that day's midnight and noon the next day,
#: US Eastern: the last games of a night close by about 2 AM, and the next day's by early afternoon at the soonest.
_UPSET_CLOSE_HOURS = 36
#: Pages of settled listings read per league; one page holds up to 1000 markets, two per game.
_UPSET_LISTING_PAGES = 3
#: The price before the start is the last trade less than this long before it, or there is none.
_UPSET_PRICE_AGE = 86400
#: Kalshi answers at most this many candles per request, across all of its markets, and this many markets.
_KALSHI_CANDLE_CAP = 10000
_KALSHI_CANDLE_TICKERS = 100


def _upsets_date(value):
    """('YYYY-MM-DD', None) for a calendar date, an omitted one meaning yesterday, or (None, error).

    Only None or "" is omitted: False or any other value that is not text is refused.
    """
    if value is None or value == "":
        return _yesterday(), None
    text = value.strip() if isinstance(value, str) else None
    if text and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return dt_date.fromisoformat(text).isoformat(), None
        except ValueError:
            pass
    return None, f"Invalid date {value!r}. Use YYYY-MM-DD."


def _upsets_limit(value):
    """(limit, None), 10 when omitted, or (None, error) for anything but a positive whole number."""
    if value is None or value == "":
        return _UPSETS_SHOWN, None
    if not isinstance(value, bool):
        try:
            limit = int(str(value).strip())
        except ValueError:
            limit = 0
        if limit >= 1 and str(value).strip().lstrip("+").isdigit():
            return limit, None
    return None, f"Invalid limit {value!r}: must be a positive integer."


def _finished_result(game: dict):
    """('home'|'away', None) for the winner of a finished game, ('tie', None), or (None, why it cannot be judged).

    The winner is ESPN's winner flag, and both final scores must be there and agree with it.
    """
    scores = {side: _finite((game.get(side) or {}).get("score")) for side in ("home", "away")}
    flags = [side for side in ("home", "away") if (game.get(side) or {}).get("winner") is True]
    if None in scores.values():
        return None, "ESPN shows no final score"
    if scores["home"] == scores["away"] and not flags:
        return "tie", None
    other = {"home": "away", "away": "home"}
    if len(flags) != 1 or scores[flags[0]] <= scores[other[flags[0]]]:
        return None, "ESPN's winner and final score disagree"
    return flags[0], None


def _unsent(response) -> bool:
    """Whether this call's Kalshi budget, not Kalshi, stopped the request (or its retry after a 429)."""
    from sports_skills.kalshi import _connector as kalshi

    return response is kalshi._UNSENT or (isinstance(response, dict) and bool(response.get("unsent_retry")))


def _settled_game_listings(series: str, day_start: int):
    """The league's settled Kalshi game listings that closed in the day's window, as events.

    Returns (events, gap): gap is None when the listing was read whole, else the list and why it
    was not, and the gap is added to the answer's ``listing_gaps``. At most ``_UPSET_LISTING_PAGES``
    requests, each spent from the call's Kalshi page budget.
    """
    from sports_skills.kalshi import _connector as kalshi

    name = f"{series}GAME"
    query = {
        "series_ticker": name,
        "status": "settled",
        "min_close_ts": day_start,
        "max_close_ts": day_start + _UPSET_CLOSE_HOURS * 3600,
        "limit": 1000,
    }
    gaps = _KALSHI_GAPS.get() or _KalshiGaps()
    markets, cursor, seen = [], "", set()
    for _ in range(_UPSET_LISTING_PAGES):
        page = {**query, **({"cursor": cursor} if cursor else {})}
        response = kalshi._request_page("/markets", page, 600, kalshi._page_budget())
        if _unsent(response):
            gap = f"{name} not read past this call's budget of {kalshi._SEARCH_PAGE_BUDGET} requests"
            gaps.add(cut=[gap])
            return [], gap
        err = kalshi._check_error(response)
        listed = response.get("markets") if isinstance(response, dict) and not err else None
        if not isinstance(listed, list) or not all(isinstance(market, dict) for market in listed):
            why = (err or {}).get("message") or "Kalshi sent a page without a list of markets"
            gap = f"{name} failed: {why}"
            gaps.add(failed=[gap])
            return [], gap
        markets.extend(listed)
        cursor = response.get("cursor") or ""
        if not cursor:
            break
        if cursor in seen:
            gaps.add(cut=[f"{name} Kalshi repeated a page cursor"])
            return [], f"{name} Kalshi repeated a page cursor"
        seen.add(cursor)
    else:
        gap = f"{name} stopped after {_UPSET_LISTING_PAGES} pages"
        gaps.add(cut=[gap])
        return [], gap
    events: dict[str, dict] = {}
    for market in markets:
        ticker = str(market.get("ticker") or "")
        event_ticker = str(market.get("event_ticker") or "")
        if event_ticker and ticker.rsplit("-", 1)[0] == event_ticker:
            events.setdefault(event_ticker, {"event_ticker": event_ticker, "markets": []})["markets"].append(market)
    for event in events.values():
        # The event's own title, "Away vs Home", as the listing search reads it.
        _, pair = _kalshi_event_date_pair(event["event_ticker"].partition("-")[2])
        sides = {m["ticker"].rsplit("-", 1)[1]: str(m.get("yes_sub_title") or "") for m in event["markets"]}
        for away, home in itertools.permutations(sides, 2):
            if pair == away + home and sides[away] and sides[home]:
                event["title"] = f"{sides[away]} vs {sides[home]}"
    return list(events.values()), None


def _reversed_identity(identity: dict) -> dict:
    """The same game with ESPN's away and home swapped, as a neutral-site listing may write it."""
    return {**identity, "away": dict(identity["home"]), "home": dict(identity["away"])}


def _own_listing(events: list[dict], row: dict):
    """(winner's market, None) from the one listing that is this game, or (None, why there is none).

    At a neutral site Kalshi may list the two teams the other way round. That order is read
    only when ESPN marks the game neutral, no other game of the two teams is on the schedule,
    and there is no listing in ESPN's order at all: one there without the winner's market is
    a refusal, not a reason to look the other way.
    """
    sport = row["game"]["sport"]
    other = {"home": "away", "away": "home"}

    def listed(identity):
        """The day's events that are this pairing in this order, with a market for either side."""
        return [
            event
            for event in _on_the_venue_day(events, identity)
            if any(
                not _kalshi_ticker_identity(m.get("ticker"), sport, identity, side)
                for side in ("away", "home")
                for m in event["markets"]
            )
        ]

    identity, won = row["identity"], row["won"]
    found = listed(identity)
    if not found and row["reversible"]:
        identity, won = _reversed_identity(row["identity"]), other[row["won"]]
        found = listed(identity)
    if not found:
        return None, f"no settled Kalshi listing is this game ({row['identity']['venue_date']})"
    if len(found) > 1:
        return None, "more than one Kalshi listing fits this game"
    mine = [m for m in found[0]["markets"] if not _kalshi_ticker_identity(m.get("ticker"), sport, identity, won)]
    if len(mine) != 1:
        return None, "Kalshi's listing for this game has no market for the winner" if not mine else (
            "more than one Kalshi listing fits this game"
        )
    if mine[0].get("result") != "yes":
        return None, f"Kalshi settled this game's winner market as {mine[0].get('result')!r}, not yes"
    return mine[0], None


def _college_own_listing(answer: dict, row: dict):
    """``_own_listing`` for a college game: the winner's market of the one listing its day's answer prices."""
    priced = _college_contracts(answer)
    if not priced:
        refused = next(iter(answer["refused"].values()), None)
        return None, refused or f"no settled Kalshi listing is this game ({row['identity']['venue_date']})"
    market = priced[row["won"]]
    if market.get("result") != "yes":
        return None, f"Kalshi settled this game's winner market as {market.get('result')!r}, not yes"
    return market, None


def _candle_batches(rows: list[dict], period: int, window) -> list[list[dict]]:
    """Rows in requests Kalshi accepts: at most 100 markets, and markets x candles within its cap."""
    batches: list[list[dict]] = []
    for row in sorted(rows, key=lambda r: (window(r)[0], r["ticker"])):
        batch = batches[-1] if batches else None
        if batch is not None and len(batch) < _KALSHI_CANDLE_TICKERS:
            # The request runs from the batch's first start to its latest end, which need not be this row's.
            span = max(window(r)[1] for r in (*batch, row)) - window(batch[0])[0] + period
            if (len(batch) + 1) * (span // period + 1) <= _KALSHI_CANDLE_CAP:
                batch.append(row)
                continue
        batches.append([row])
    return batches


def _candle_series(reply, tickers: set[str]):
    """{ticker: [(end, price or None), ...]} from a candlesticks reply, or None if any of it is malformed.

    A candle without a close (a period without a trade) is (end, None). A missing market, a
    market sent twice or one not asked for, and a candle whose time or close cannot be read are
    malformed: never read as "no trade".
    """
    listed = reply.get("markets") if isinstance(reply, dict) else None
    if not isinstance(listed, list):
        return None
    series: dict[str, list] = {}
    for market in listed:
        ticker = market.get("market_ticker") if isinstance(market, dict) else None
        candles = market.get("candlesticks") if isinstance(market, dict) else None
        if not isinstance(ticker, str) or ticker not in tickers or ticker in series or not isinstance(candles, list):
            return None
        points = []
        for candle in candles:
            end = _candle_timestamp(candle.get("end_period_ts")) if isinstance(candle, dict) else None
            price = candle.get("price") if isinstance(candle, dict) else None
            if end is None or not isinstance(price, dict):
                return None
            traded = any(price.get(key) not in (None, "") for key in ("close_dollars", "close"))
            close = _candle_close(candle) if traded else None
            if traded and close is None:
                return None
            points.append((end, close))
        if len({end for end, _ in points}) != len(set(points)):  # one period with two different closes
            return None
        series[ticker] = points
    return series if set(series) == tickers else None


def _last_trades(rows: list[dict], period: int, window, failed: dict) -> None:
    """Set each row's last trade from ``period`` candles whose end lies in ``window(row)`` (both ends in).

    The windows only hold candles that end at or before the start. A request that fails, is
    cut or comes back malformed leaves its rows' reason in ``failed``.
    """
    from sports_skills.kalshi import _connector as kalshi

    gaps = _KALSHI_GAPS.get() or _KalshiGaps()
    for batch in _candle_batches(rows, period, window):
        tickers = {row["ticker"] for row in batch}
        params = {
            "market_tickers": ",".join(row["ticker"] for row in batch),
            "start_ts": min(window(row)[0] for row in batch) - period,
            "end_ts": max(window(row)[1] for row in batch),
            "period_interval": period // 60,
        }
        response = kalshi._request_page("/markets/candlesticks", params, 3600, kalshi._page_budget())
        series, why = None, ""
        if _unsent(response):
            why = f"price history not read past this call's budget of {kalshi._SEARCH_PAGE_BUDGET} requests"
            gaps.add(cut=[why])
        elif kalshi._check_error(response):
            why = f"price history failed: {kalshi._check_error(response).get('message') or 'Kalshi sent an error'}"
            gaps.add(failed=[why])
        else:
            series = _candle_series(response, tickers)
            if series is None:
                why = "price history failed: Kalshi sent price history that cannot be read"
                gaps.add(failed=[why])
        for row in batch:
            if why:
                failed[row["ticker"]] = why
                continue
            low, high = window(row)
            points = sorted((end, close) for end, close in series[row["ticker"]] if low <= end <= high and close is not None)
            if points:
                row["price_ts"], row["price"] = points[-1]


def _percent(price: float):
    """A price in percent to two decimals, or more where two would put it on 50, 0 or 100; whole ones stay whole."""
    for digits in range(2, 9):
        shown = round(price * 100, digits)
        if (shown < 50) == (price < 0.5) and (shown > 0) == (price > 0) and (shown < 100) == (price < 1):
            return int(shown) if shown == int(shown) else shown
    return price * 100


def _price_before_start(listed: list[dict], failed: dict) -> None:
    """Each row's last trade in a Kalshi candle lying wholly inside the 24 hours before its start.

    A candle ending at E holds the trades after E - period up to E, so it is read only when
    start - 24 h <= E - period and E <= start. Minute candles cover everything after the whole
    hour at or before start - 1 h; hourly ones the whole hours before that; and when the start is
    not on the hour, minute candles cover the part-hour that begins the 24 hours. price_time is
    the end of the candle the trade is in: its minute within the final hour or so, else its hour.
    """
    age = _UPSET_PRICE_AGE

    def todo():
        return [row for row in listed if "price" not in row and row["ticker"] not in failed]

    def minutes_from(row):  # the whole hour at or before start - 1 h
        return row["start"] - 3600 - (row["start"] - 3600) % 3600

    def first_hour_end(row):  # the first whole hour after start - 24 h
        return row["start"] - age + (-(row["start"] - age)) % 3600

    _last_trades(listed, 60, lambda r: (minutes_from(r) + 60, r["start"]), failed)
    _last_trades(todo(), 3600, lambda r: (r["start"] - age + 3600, minutes_from(r)), failed)
    _last_trades(
        [row for row in todo() if row["start"] % 3600],
        60,
        lambda r: (r["start"] - age + 60, first_hour_end(r)),
        failed,
    )


def _upsets_request(request_data: dict) -> dict:
    """The request with a whole-number limit as text, so the same question is answered from the cache."""
    params = request_data.get("params")
    limit = params.get("limit") if isinstance(params, dict) else None
    if isinstance(limit, int) and not isinstance(limit, bool):
        return {**request_data, "params": {**params, "limit": str(limit)}}
    return request_data


def get_upsets(request_data: dict) -> dict:
    """A day's finished games won by the underdog, by Kalshi's last trade before the scheduled start.

    The price is the winner's last trade in a Kalshi candle lying wholly within the 24 hours
    before ESPN's scheduled start, never one ending after it: one-minute candles after the whole
    hour at or before start - 1 h (and over the part-hour that opens the 24 hours when the start
    is off the hour), hourly ones in between; price_time is the end of the candle the trade is in.
    A game without one has no price. Each game is priced only from the one settled listing that
    is that game (its day, its teams, and for doubleheaders and repeat meetings its start). A
    neutral-site game may be listed with its teams the other way round; that order is read only
    when ESPN's neutralSite is the JSON true, the two teams have no other game on the schedule
    (one without a start included) and no listing in ESPN's order exists. A college listing names
    a school by ESPN's abbreviation, location or short name, whole words, never by a name another
    school that day (its opponent included) also has, and a label naming another school that day
    is refused whatever the listing's code. A score ESPN sends empty is no result. Price history
    or a listing page that fails, is cut or cannot be read is named in ``incomplete`` and is never
    read as "no trade"; its games stay unpriced and the answer is not cached.

    Params:
        sport (str): One of SCOREBOARD_SPORTS, or "all" (default).
        date (str): YYYY-MM-DD, the day the games were played in US Eastern time. Omitted, None
            or "" is yesterday; anything else that is not such a date is refused.
        limit (int): How many upsets to show, biggest first. Defaults to 10.
        days (int): 1 (default) to 7, the days ending on date, for one sport.
    """
    params = request_data.get("params") or {}
    days, problem = _upsets_days(params.get("days"))
    if problem:
        return _error(problem)
    one_day = {**request_data, "params": {key: value for key, value in params.items() if key != "days"}}
    return _get_upsets(_upsets_request(one_day)) if days == 1 else _upsets_of_days(one_day, days)


def _upsets_days(value):
    """(1 to 7, None), 1 when omitted, or (None, error)."""
    if value is None or value == "":
        return 1, None
    if not isinstance(value, bool) and re.fullmatch(r"[1-7]", str(value).strip()):
        return int(str(value).strip()), None
    return None, f"days must be a whole number from 1 to 7, got {_said(value) if isinstance(value, str) else value!r}."


def _upsets_of_days(request_data: dict, days: int) -> dict:
    """The upsets of ``days`` days ending on ``date`` as one ranking, each day read and kept as its own answer."""
    params = request_data["params"]
    sport = params.get("sport")
    if not isinstance(sport, str) or sport.strip().lower() not in SCOREBOARD_SPORTS:
        return _error(f"More than one day is read for one sport at a time: {', '.join(sorted(SCOREBOARD_SPORTS))}.")
    sport = sport.strip().lower()
    date, problem = _upsets_date(params.get("date"))
    if problem:
        return _error(problem)
    limit, problem = _upsets_limit(params.get("limit"))
    if problem:
        return _error(problem)
    dates = [(dt_date.fromisoformat(date) - timedelta(days=back)).isoformat() for back in reversed(range(days))]
    reads = _run_parallel(
        [
            functools.partial(_get_upsets, _upsets_request({"params": {"sport": sport, "date": day, "limit": limit}}))
            for day in dates
        ]
    )
    answers, gaps = [], []
    for day, (answer, exc) in zip(dates, reads):
        if exc is not None or answer.get("status") is not True:
            gaps.append({"sport": sport, "date": day, "reason": str(exc or answer.get("message") or "not read")})
            continue
        answers.append((day, answer["data"]))
        gaps += [{"date": day, **gap} for gap in answer["data"].get("incomplete", [])]
    if not answers:
        return _error("; ".join(dict.fromkeys(gap["reason"] for gap in gaps)))

    def total(key):
        return sum(data[key] for _, data in answers)

    def rows(key):
        return [row for _, data in answers for row in data[key]]

    # Each day's biggest ``limit`` are enough for the biggest ``limit`` of them all.
    shown = sorted(rows("upsets"), key=lambda upset: (upset["winner_price"], upset["winner"], upset["ticker"]))[:limit]
    upsets, priced, finished, ties = total("total_upsets"), total("games_with_a_price"), total("finished_games"), rows("ties")
    if finished:
        message = (
            f"{upsets} of {priced} finished games with a price from {dates[0]} to {date} were won by the underdog"
            + (f" ({len(ties)} ended tied)" if ties else "")
            + (f", showing {len(shown)} of {upsets}" if len(shown) < upsets else "")
            + f", biggest upset first. {_UPSETS_PRICE_NOTE}"
        )
    else:
        message = f"No finished games from {dates[0]} to {date}."
    if gaps:
        message += " Incomplete for " + "; ".join(f"{g['sport']} on {g['date']} ({g['reason']})" for g in gaps) + "."
    return _success_partial(
        {
            "from_date": dates[0],
            "date": date,
            "days": days,
            "upsets": shown,
            "total_upsets": upsets,
            "finished_games": finished,
            "games_with_a_price": priced,
            "ties": ties,
            "without_a_price": [{"date": day, **row} for day, data in answers for row in data["without_a_price"]],
            **({"incomplete": gaps} if gaps else {}),
        },
        [warning for _, data in answers for warning in data.get("warnings", [])]
        + [f"{gap['sport']} on {gap['date']}: {gap['reason']}" for gap in gaps],
        message,
    )


_UPSETS_PRICE_NOTE = (
    "winner_chance_before is the winner's last Kalshi trade before the scheduled"
    " start, in percent; price_time is the end of the minute (over an hour before the start, the hour)"
    " it traded in."
)


@_odds_cached("get_upsets", ("sport", "date", "limit"))
@_one_kalshi_budget
@_kalshi_gap_scope
def _get_upsets(request_data: dict) -> dict:
    params = request_data.get("params", {})
    sport = params.get("sport")
    if sport is not None and not isinstance(sport, str):
        return _error(f"Invalid sport {sport!r}. Available: all, {', '.join(sorted(SCOREBOARD_SPORTS))}")
    sport = (sport or "all").strip().lower() or "all"
    if sport != "all" and sport not in SCOREBOARD_SPORTS:
        return _error(f"Unknown sport '{sport}'. Available: all, {', '.join(sorted(SCOREBOARD_SPORTS))}")
    date, problem = _upsets_date(params.get("date"))
    if problem:
        return _error(problem)
    limit, problem = _upsets_limit(params.get("limit"))
    if problem:
        return _error(problem)
    day_start = int(datetime.fromisoformat(date).replace(tzinfo=ZoneInfo("America/New_York")).timestamp())

    sports = sorted(SCOREBOARD_SPORTS) if sport == "all" else [sport]
    unread: set[str] = set()
    games, warnings = _fetch_all_schedules(sports, date, unread)
    failed_sports = sorted(s for s in unread if not any(g["sport"] == s for g in games))
    if failed_sports == sports:
        return _error(f"The {', '.join(sports)} schedule for {date} could not be read: " + "; ".join(warnings))
    incomplete = {s: "ESPN's schedule could not be read" if s in failed_sports else "ESPN's schedule is incomplete" for s in unread}

    # Every game on the schedule, finished or not, counts when telling repeat meetings apart.
    # A row without a start or a day still counts: it is a meeting of those two teams.
    meetings, starts, fixtures, undated = Counter(), Counter(), Counter(), Counter()
    identities = {}
    for index, game in enumerate(games):
        pair = tuple((game.get(side) or {}).get("abbreviation") for side in ("away", "home"))
        fixtures[(game["sport"], frozenset(pair))] += 1
        identity = _scheduled_game_identity(game)
        if not identity or not identity.get("venue_date"):
            undated[(game["sport"], *pair)] += 1
        if not identity:
            continue
        identity["sport"] = game["sport"]
        identities[index] = identity
        day = (game["sport"], identity["venue_date"])
        pair = (identity["away"]["abbreviation"], identity["home"]["abbreviation"])
        meetings[(*day, *pair)] += 1
        starts[(*day, *pair), identity["start_utc"]] += 1

    finished, ties, unpriced = [], [], []
    closed = [index for index, game in enumerate(games) if game.get("status") == "closed"]
    for index in closed:
        game, identity = games[index], identities.get(index)
        result, why = _finished_result(game)
        if why or not identity or not identity["start_utc"]:
            unpriced.append({"sport": game["sport"], "game": game["name"], "reason": why or "ESPN shows no start time"})
            continue
        if result == "tie":
            ties.append(game["name"])
            continue
        day = (game["sport"], identity["venue_date"])
        pair = (identity["away"]["abbreviation"], identity["home"]["abbreviation"])
        identity["repeat_matchup"] = meetings[(*day, *pair)] > 1 or undated[(game["sport"], *pair)] > 0
        identity["ambiguous_start"] = starts[(*day, *pair), identity["start_utc"]] > 1
        lost = "away" if result == "home" else "home"
        finished.append(
            {
                "game": game,
                "identity": identity,
                "won": result,
                "lost": lost,
                "start": int(identity["start_utc"].timestamp()),
                "reversible": game.get("neutral_site") is True and fixtures[(game["sport"], frozenset(pair))] == 1,
            }
        )

    leagues = sorted({row["game"]["sport"] for row in finished})
    reads = _run_parallel(
        [functools.partial(_settled_game_listings, KALSHI_SERIES[league], day_start) for league in leagues]
    )
    listings = {}
    for league, (read, exc) in zip(leagues, reads):
        events, gap = read or ([], f"{KALSHI_SERIES[league]}GAME failed: {exc}")
        if exc is not None:
            (_KALSHI_GAPS.get() or _KalshiGaps()).add(failed=[gap])
        if gap:
            incomplete[league] = gap
        listings[league] = events

    unread_prices = [league for league in leagues if league in incomplete and not listings[league]]
    if leagues and len(unread_prices) == len(leagues):
        return _error("; ".join(f"{league}: {incomplete[league]}" for league in unread_prices))

    # A college game's listing is the one its day's answer prices, judged as every other view judges it.
    college = {
        league: _college_answers_from(league, games, date, incomplete, listings[league])
        for league in leagues
        if league in _COLLEGE
    }
    warned: set[str] = set()

    listed = []
    for row in finished:
        league = row["game"]["sport"]
        if league in incomplete and not listings[league]:
            why = incomplete[league]
        elif league in _COLLEGE:
            answer = college[league].get(str(row["game"].get("event_id") or "")) or {"priced": None, "refused": {}}
            _listing_warnings(warnings, list(answer["refused"].values()), warned)
            market, why = _college_own_listing(answer, row)
            # A meeting ESPN gives no day may be the one listed: in this order, or in either at a neutral site.
            pair = [row["identity"][side]["abbreviation"] for side in ("away", "home")]
            if undated[(league, *pair)] or (row["game"].get("neutral_site") is True and undated[(league, *pair[::-1])]):
                market, why = None, "ESPN lists another meeting of these teams without its day"
        else:
            market, why = _own_listing(listings[league], row)
        if why:
            unpriced.append({"sport": league, "game": row["game"]["name"], "reason": why})
            continue
        row["ticker"] = market["ticker"]
        listed.append(row)

    failed: dict[str, str] = {}
    _price_before_start(listed, failed)
    if listed and len(failed) == len(listed):
        return _error("; ".join(sorted(set(failed.values()))))

    upsets, priced, unread_history = [], 0, {}
    for row in listed:
        game = row["game"]
        if "price" not in row:
            reason = failed.get(row["ticker"]) or "no Kalshi trade in the 24 hours before the start"
            unpriced.append({"sport": game["sport"], "game": game["name"], "reason": reason})
            if row["ticker"] in failed:
                unread_history.setdefault(game["sport"], set()).add(reason)
            continue
        priced += 1
        if row["price"] < 0.5:
            upsets.append(
                {
                    "sport": game["sport"],
                    "winner": game[row["won"]]["name"],
                    "loser": game[row["lost"]]["name"],
                    "score": f"{game[row['won']]['score']}-{game[row['lost']]['score']}",
                    "winner_chance_before": _percent(row["price"]),
                    "winner_price": row["price"],
                    "price_time": datetime.fromtimestamp(row["price_ts"], tz=timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                    "start_time": game["start_time"],
                    "ticker": row["ticker"],
                }
            )
    for league, reasons in unread_history.items():
        said = "; ".join(sorted(reasons))
        incomplete[league] = f"{incomplete[league]}; {said}" if league in incomplete else said
    upsets.sort(key=lambda upset: (upset["winner_price"], upset["winner"], upset["ticker"]))
    gaps = [{"sport": league, "reason": why} for league, why in sorted(incomplete.items())]
    warnings += [f"{gap['sport']}: {gap['reason']}" for gap in gaps]
    shown = upsets[:limit]
    message = (
        f"{len(upsets)} of {priced} finished games with a price were won by the underdog"
        + (f" ({len(ties)} ended tied)" if ties else "")
        + (f", showing {len(shown)} of {len(upsets)}" if len(shown) < len(upsets) else "")
        + f", biggest upset first. {_UPSETS_PRICE_NOTE}"
    )
    if not closed:
        message = f"No finished games on {date}."
    if gaps:
        message += " Incomplete for " + "; ".join(f"{gap['sport']} ({gap['reason']})" for gap in gaps) + "."
    return _success_partial(
        {
            "date": date,
            "upsets": shown,
            "total_upsets": len(upsets),
            "finished_games": len(closed),
            "games_with_a_price": priced,
            "ties": ties,
            "without_a_price": unpriced,
            **({"incomplete": gaps} if gaps else {}),
        },
        warnings,
        message,
    )


#: Kalshi's season-long markets: sport -> what is won -> its series.
SEASON_ODDS_SERIES = {
    "nba": {
        "champion": "KXNBA",
        "east": "KXNBAEAST",
        "west": "KXNBAWEST",
        "mvp": "KXNBAMVP",
        "rookie": "KXNBAROY",
        "defensive_player": "KXNBADPOY",
        "sixth_man": "KXNBASIXTH",
        "most_improved": "KXNBAMIMP",
        "coach": "KXNBACOY",
    },
    "nfl": {
        "champion": "KXSB",
        "afc": "KXNFLAFCCHAMP",
        "nfc": "KXNFLNFCCHAMP",
        "mvp": "KXNFLMVP",
        "offensive_player": "KXNFLOPOTY",
        "defensive_player": "KXNFLDPOTY",
        "offensive_rookie": "KXNFLOROTY",
        "defensive_rookie": "KXNFLDROTY",
        "coach": "KXNFLCOTY",
    },
    "nhl": {
        "champion": "KXNHL",
        "east": "KXNHLEAST",
        "west": "KXNHLWEST",
        "mvp": "KXNHLHART",
        "rookie": "KXNHLCALDER",
        "goalie": "KXNHLVEZINA",
        "defenseman": "KXNHLNORRIS",
        "top_goal_scorer": "KXNHLRICHARD",
        "top_points": "KXNHLROSS",
        "coach": "KXNHLADAMS",
    },
    "mlb": {"champion": "KXMLB"},
    "wnba": {"champion": "KXWNBA", "mvp": "KXWNBAMVP"},
    "cfb": {"champion": "KXNCAAF", "heisman": "KXHEISMAN"},
    "cbb": {"champion": "KXMARMAD"},
    "epl": {"champion": "KXPREMIERLEAGUE"},
    "ucl": {"champion": "KXUCL"},
    "laliga": {"champion": "KXLALIGA"},
    "bundesliga": {"champion": "KXBUNDESLIGA"},
    "seriea": {"champion": "KXSERIEA"},
    "ligue1": {"champion": "KXLIGUE1"},
    "mls": {"champion": "KXMLSCUP"},
    "f1": {"champion": "KXF1", "constructors": "KXF1CONSTRUCTORS"},
}
#: Words people use for a season market, by sport: each names one key of SEASON_ODDS_SERIES[sport].
#: A word is read only inside its own sport, so "Super Bowl" is no NBA market.
_SEASON_MARKET_WORDS = {
    "nba": {"finals": "champion", "nba_finals": "champion", "eastern_conference": "east", "western_conference": "west"},
    "nfl": {"super_bowl": "champion", "afc_championship": "afc", "nfc_championship": "nfc"},
    "nhl": {
        "stanley_cup": "champion",
        "eastern_conference": "east",
        "western_conference": "west",
        "hart": "mvp",
        "calder": "rookie",
        "vezina": "goalie",
        "norris": "defenseman",
        "rocket_richard": "top_goal_scorer",
        "art_ross": "top_points",
        "jack_adams": "coach",
    },
    "mlb": {"world_series": "champion"},
    "wnba": {"finals": "champion", "wnba_finals": "champion"},
    "cfb": {"national_championship": "champion"},
    "cbb": {"national_championship": "champion", "march_madness": "champion"},
    "f1": {"drivers": "champion"},
}
#: Words for the champion in every sport.
_CHAMPION_WORDS = ("", "champion", "championship", "title", "winner")
_SEASON_NAMES_SHOWN = 10


def _season_market(sport: str, word) -> str | None:
    """The key of SEASON_ODDS_SERIES[sport] that ``word`` names, or None. No market given is the champion."""
    if word is None:
        word = ""
    if not isinstance(word, str):
        return None
    word = re.sub(r"[\s-]+", "_", word.strip().lower())
    if word in SEASON_ODDS_SERIES[sport]:
        return word
    if word in _CHAMPION_WORDS:
        return "champion"
    return _SEASON_MARKET_WORDS.get(sport, {}).get(word)


#: A price as Kalshi writes one: ASCII digits, at most one point and four places ("0.6500", ".20").
_SEASON_PRICE = re.compile(r"(?:[0-9]+(?:\.[0-9]{0,4})?|\.[0-9]{1,4})\Z")
#: Every state Kalshi gives a contract; a row in any other (or none) is not read.
_SEASON_OPEN_STATES = ("active", "open")
_SEASON_SHUT_STATES = (
    "initialized", "unopened", "inactive", "paused", "closed", "determined", "disputed", "amended", "finalized",
    "settled",
)


def _season_cents(market: dict, key: str):
    """A quote in cents, exact (``"0.0660"`` is 6.6): None when not listed, False when not a price.

    Kalshi writes dollars as text with four places; its old cent field is a whole number.
    A number in a dollar field, or anything but a whole number in the cent field, is no price.
    """
    raw = market.get(f"{key}_dollars")
    if raw in (None, ""):
        raw = market.get(key)
        if raw is None:
            return None
        return raw if type(raw) is int and 0 <= raw <= 100 else False
    if not isinstance(raw, str) or not _SEASON_PRICE.match(raw):
        return False
    value = Decimal(raw)
    if value > 1:
        return False
    cents = value * 100  # four places of a dollar are two of a cent: the float is the price written
    return int(cents) if cents == int(cents) else float(cents)


def _season_row_closed(market: dict, now: datetime):
    """True when shut, resulted or past its close time, False when open, else why the row cannot be read."""
    state = market.get("status")
    state = state.lower() if isinstance(state, str) else None
    if state not in _SEASON_OPEN_STATES + _SEASON_SHUT_STATES:
        return "has no state Kalshi gives a contract"
    if state in _SEASON_SHUT_STATES or market.get("result"):
        return True
    close = market.get("close_time")
    if close in (None, ""):
        return False
    # A date alone, or "2026-12-22X15", is no close time.
    if not isinstance(close, str) or len(close) < 11 or close[10] not in "Tt":
        return "has a close time that is not a time"
    try:
        when = datetime.fromisoformat(close.replace("Z", "+00:00"))
    except ValueError:
        return "has a close time that is not a time"
    if when.tzinfo is None:
        when = when.replace(tzinfo=ZoneInfo("UTC"))  # Kalshi's times are UTC
    return when <= now


def _season_name(market: dict):
    """The runner: yes_sub_title, else a non-blank row title, else None."""
    for field in ("yes_sub_title", "title"):
        name = market.get(field)
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


def _season_text(event: dict, field: str, default: str) -> str:
    value = event.get(field)
    return value.strip() if isinstance(value, str) and value.strip() else default


def _season_row(m: dict, ticker: str, title: str, now: datetime):
    """One row read on its own: the open row, "closed", or why it cannot be read."""
    closed = _season_row_closed(m, now)
    if isinstance(closed, str):
        return closed
    if closed:
        return "closed"
    quotes = {key: _season_cents(m, key) for key in ("yes_bid", "no_bid", "yes_ask", "no_ask")}
    # A bid of 100 on an open row is no price either: nobody pays a dollar for a dollar.
    if any(value is False for value in quotes.values()) or 100 in (quotes["yes_bid"], quotes["no_bid"]):
        return "has a bid of 100 or a quote outside 0-100 cents"
    name = _season_name(m)
    if name is None:
        return "names no one"
    # What a buyer pays, as in every other markets answer.
    yes_price, no_price = _buy_prices(quotes["yes_bid"], quotes["no_bid"])
    row = {
        "ticker": m["ticker"],
        "name": name,
        "title": f"{title.rstrip('?')}: {name}",
        "yes_price": yes_price,
        "no_price": no_price,
    }
    if quotes["yes_ask"] is not None:
        row["yes_ask"] = quotes["yes_ask"]
    return row


def _season_events(found: list, series: str, unusable: list, now: datetime) -> list:
    """Each open season of ``series``, from every copy of each event the pages sent.

    Every copy of an event, and every copy of a row, is read on its own before any are
    joined: a bad copy is named and never replaces a good one. Copies that disagree,
    or one row under two events, cannot say which is right: named, and not read.
    Raises ValueError for an event Kalshi did not send whole: no answer can rest on it.
    """
    copies: dict = {}
    for event in found:
        ticker = event.get("event_ticker")
        if not isinstance(ticker, str) or not ticker.strip():
            raise ValueError("Kalshi sent an event with no ticker")
        if not isinstance(event.get("markets"), list):
            raise ValueError(f"Kalshi sent event {ticker} with no list of rows")
        if (
            not ticker.startswith(f"{series}-")
            or not ticker[len(series) + 1 :].strip()
            or event.get("series_ticker", series) != series
        ):
            unusable.append(f"event {ticker!r} is not in {series}")
            continue
        copies.setdefault(ticker, []).append(event)
    read: dict = {}  # row ticker -> [(event ticker, copy number, row or "closed")]
    for ticker, events in copies.items():
        title = _season_text(events[0], "title", series)
        number = 0
        for copy_number, event in enumerate(events):
            for m in event["markets"]:
                number += 1
                if not isinstance(m, dict):
                    unusable.append(f"row {number} of {ticker} is not a market")
                    continue
                row_ticker = m.get("ticker")
                if not isinstance(row_ticker, str) or not row_ticker.strip():
                    unusable.append(f"row {number} of {ticker} has no ticker")
                    continue
                if (
                    not row_ticker.startswith(f"{ticker}-")
                    or not row_ticker[len(ticker) + 1 :].strip()
                    or m.get("event_ticker", ticker) != ticker
                ):
                    unusable.append(f"{row_ticker!r} is not a row of {ticker}")
                    continue
                row = _season_row(m, ticker, title, now)
                if isinstance(row, str) and row != "closed":
                    unusable.append(f"{row_ticker} {row}")
                    continue
                read.setdefault(row_ticker, []).append((ticker, copy_number, row))
    kept: dict = {ticker: [] for ticker in copies}
    for row_ticker, seen in read.items():
        if len({ticker for ticker, _, _ in seen}) > 1:
            unusable.append(f"{row_ticker} is listed under two events; not read")
            continue
        if any(row != seen[0][2] for _, _, row in seen):
            unusable.append(f"{row_ticker} is listed twice with different quotes; not read")
            continue
        if len({copy_number for _, copy_number, _ in seen}) < len(seen):
            unusable.append(f"{row_ticker} is listed twice; counted once")
        if seen[0][2] != "closed":
            kept[seen[0][0]].append(seen[0][2])
    return [_season_event(ticker, copies[ticker][0], series, rows) for ticker, rows in kept.items()]


def _season_event(ticker: str, event: dict, series: str, rows: list) -> dict | None:
    """One open season: its priced names, favorite first, or None when nothing is open.

    A name bid on YES with no NO bid has no YES price (nobody sells it) but is still listed:
    after every priced name, the highest YES bid (the cheapest NO) first, then by title and ticker.
    """
    if not rows:
        return None
    priced = [row for row in rows if row["yes_price"]]
    yes_bid_only = [row for row in rows if row["yes_price"] is None and row["no_price"]]
    if priced or yes_bid_only:
        shown = sorted(priced, key=lambda row: (-round(_middle(row), 4), *_tie_order(row)))
        shown += sorted(yes_bid_only, key=lambda row: (row["no_price"], row["title"], row["ticker"]))
    else:
        # An ask of 100 is no offer: Kalshi lists it when nobody sells.
        shown = sorted((row for row in rows if 0 < (row.get("yes_ask") or 0) < 100), key=lambda row: -row["yes_ask"])
    return {
        "source": "kalshi",
        "event_ticker": ticker,
        "title": _season_text(event, "title", series),
        "status": "active",  # only open rows are listed
        "price_unit": "cents",
        "season": _season_text(event, "sub_title", ticker[len(series) + 1 :]),
        "names_listed": len(rows),
        "names_bid": len(priced) + len(yes_bid_only),
        "markets": shown[:_SEASON_NAMES_SHOWN],
    }


def _season_line(event: dict) -> str:
    where = f"{event['title'].rstrip('?')} ({event['season']})"
    rows = event["markets"]
    priced = [row for row in rows if row["yes_price"]]
    if priced:
        tied = [row["name"] for row in priced if _middle(row) == _middle(priced[0])]
        if len(tied) == 1:
            lead = f"{tied[0]} leads at {priced[0]['yes_price']} cents"
        else:
            lead = f"{', '.join(tied[:-1])} and {tied[-1]} tied for the lead"
        return f"{where}: {lead}; top {len(rows)} of {event['names_bid']} names with a bid"
    if event["names_bid"]:
        count = event["names_bid"]
        return f"{where}: nobody sells YES now; {count} {'name is' if count == 1 else 'names are'} bid on YES only"
    count = event["names_listed"]
    return f"{where}: listed, no bids now ({count} {'name' if count == 1 else 'names'})"


#: Seasons named in the message; data["kalshi"] keeps them all.
_SEASONS_SAID = 3


@_odds_cached("get_season_odds", ("sport", "market"), version=6)
@_one_kalshi_budget
@_kalshi_gap_scope
def get_season_odds(request_data: dict) -> dict:
    """Kalshi's prices for a title, a conference or a season award: top 10 per season, favorite first.

    Params:
        sport (str): One key of SEASON_ODDS_SERIES, or a league name.
        market (str): Optional, one key of SEASON_ODDS_SERIES[sport] or a word for it in
            _SEASON_MARKET_WORDS[sport]. Defaults to the champion.
    """
    from sports_skills.kalshi._connector import _fetch_events_paged, _gap_fields, _gap_note, _page_budget, _sport_code

    params = request_data.get("params", {})
    sport = _sport_code(params["sport"]) if isinstance(params.get("sport"), str) else None
    series = SEASON_ODDS_SERIES.get(sport)
    if not series:
        return _error(f"Season odds are read for: {', '.join(SEASON_ODDS_SERIES)}. Got sport {_said(params.get('sport'))}.")
    market = _season_market(sport, params.get("market"))
    if market is None:
        return _error(f"Unknown market {_said(params.get('market'))} for {sport}. Use one of: {', '.join(series)}.")
    ticker = series[market]
    base = {"sport": sport, "market": market, "series": ticker}
    unusable: list = []
    query = {"status": "open", "with_nested_markets": "true", "series_ticker": ticker}
    try:
        # One list, read page by page: each page's copy of an event is checked before copies are joined.
        read: dict = {}
        found, err = _fetch_events_paged(query, None, ttl=60, report=read, budget=_page_budget())
        failed = [ticker] if err and not found else []
        partial = [ticker] if err and found else []
        errors = {ticker: err.get("message", "")} if err else {}
        cut = {ticker: read["cut"]} if read.get("cut") else {}
        now = datetime.now(ZoneInfo("UTC"))  # after the read: a row can close while the pages arrive
        events = [] if failed or partial or cut else _season_events(found, ticker, unusable, now)
    except Exception as exc:  # a reply that could not be read is a gap, never a crash
        reason = str(exc) if isinstance(exc, ValueError) and str(exc).startswith("Kalshi sent") else (
            f"Kalshi's reply could not be read ({type(exc).__name__})"
        )
        failed, partial, errors, cut, events = [ticker], [], {ticker: reason}, {}, []
    gaps = _gap_fields(failed, partial, errors, cut)
    _record_kalshi({"status": True, "data": gaps})
    if gaps:
        # The favourite can be on the part not read: give none, and never "not open".
        return _error(
            f"Kalshi's {sport} {market} list ({ticker}) was not read whole, so no favourite is given: "
            f"{_gap_note(failed, partial, errors, cut)}",
            {**base, "kalshi": [], "complete": False, **gaps},
        )
    events = sorted((e for e in events if e), key=lambda event: event["event_ticker"])
    data = {**base, "kalshi": events, "complete": True}
    if unusable:
        # A row not read may be the favourite: the rows read are listed, but none is named the leader.
        data["warnings"] = unusable
        data["complete"] = False
        return _error(
            f"Kalshi's {sport} {market} list ({ticker}): not every row could be read, so no favourite is given: "
            + "; ".join(unusable[:3])
            + (f" (and {len(unusable) - 3} more)" if len(unusable) > 3 else ""),
            data,
        )
    if not events:
        return _success(data, f"Kalshi's {sport} {market} market is not open now.")
    lines = [_season_line(event) for event in events[:_SEASONS_SAID]]
    if len(events) > _SEASONS_SAID:
        lines.append(f"{len(events)} seasons open in all, every one in data")
    return _success(data, "; ".join(lines) + ". A price in cents is what a buyer pays, about the market's chance in percent.")


def _said(value) -> str:
    """An argument as it can be quoted back: never a huge or unprintable value."""
    if value is None or isinstance(value, (str, bool)):
        text = repr(value)
        return text if len(text) <= 60 else text[:57] + "...'"
    return f"of type {type(value).__name__}"


@_kalshi_gap_scope
def search_entity(request_data: dict) -> dict:
    """Search Kalshi, Polymarket, ProphetX, Novig and Gemini for a team/player/event name.

    Gemini is searched only with no sport or a league in gemini's LEAGUES.

    Params:
        query (str): Search query (team name, player name, etc.).
        sport (str): Optional sport key or league name ("nba", "la-liga", "soccer").
    """
    params = request_data.get("params", {})
    query = params.get("query", "")
    sport = params.get("sport")

    if not query:
        return _error("query is required")

    if sport:
        from sports_skills.kalshi._connector import _sport_code

        sport = _sport_code(sport)
    # "football" is every league here, one Novig cannot name and ProphetX reads as American.
    novig_sport, prophetx_sport = (None, "soccer") if sport == "football" else (sport, sport)

    warnings = []
    kalshi_report: dict = {}
    poly_report: dict = {}
    prophetx_report: dict = {}
    novig_report: dict = {}
    gemini_report: dict = {}
    (
        (kalshi_results, kalshi_exc),
        (poly_results, poly_exc),
        (prophetx_results, prophetx_exc),
        (novig_results, novig_exc),
        (gemini_results, gemini_exc),
    ) = _run_parallel(
        [
            lambda: _search_kalshi(query, sport, report=kalshi_report),
            lambda: _search_polymarket(query, sport, report=poly_report, at_buy_prices=True),
            lambda: _search_prophetx(query, prophetx_sport, report=prophetx_report),
            lambda: _search_novig(query, novig_sport, report=novig_report),
            lambda: _search_gemini(query, sport, report=gemini_report),
        ]
    )
    failed, partial = [], []
    for label, exc, report in (
        ("Kalshi", kalshi_exc, kalshi_report),
        ("Polymarket", poly_exc, poly_report),
        ("ProphetX", prophetx_exc, prophetx_report),
    ):
        if exc is not None:
            warnings.append(f"{label} search failed: {exc}")
        elif report.get("transport") == "error":
            # The venue answered with an error: that is an outage, not "no markets".
            warnings.append(f"{label} search failed for '{query}': {report.get('detail', '')}")
        else:
            warnings.extend(f"{label} partial coverage for '{query}': {w.get('message', '')}" for w in report.get("warnings", []))
        if exc is not None or report.get("transport") == "error":
            failed.append(label)
        elif report.get("warnings"):
            partial.append(label)
    for label, exc, report in (("Novig", novig_exc, novig_report), ("Gemini", gemini_exc, gemini_report)):
        if exc is not None or report.get("transport") == "error":
            failed.append(label)
        elif report.get("warnings"):
            partial.append(label)
    if novig_exc is not None:
        warnings.append(f"Novig search failed: {novig_exc}")
    warnings.extend(_novig_warnings(novig_report, query))
    if gemini_exc is not None:
        warnings.append(f"Gemini search failed: {gemini_exc}")
    warnings.extend(_gemini_warnings(gemini_report, query))
    kalshi_results = kalshi_results or []
    poly_results = poly_results or []
    prophetx_results = prophetx_results or []
    novig_results = novig_results or []
    gemini_results = gemini_results or []

    total = len(kalshi_results) + len(poly_results) + len(prophetx_results) + len(novig_results) + len(gemini_results)
    reports = (kalshi_report, poly_report, prophetx_report, novig_report, gemini_report)
    excs = (kalshi_exc, poly_exc, prophetx_exc, novig_exc, gemini_exc)
    # A venue skipped for the sport was not asked. If every venue asked failed, nothing was searched.
    attempted = sum(1 for exc, report in zip(excs, reports) if exc is not None or report.get("transport") != "skipped")
    data = {
        "query": query,
        "sport": sport,
        "kalshi": kalshi_results,
        "polymarket": poly_results,
        "prophetx": prophetx_results,
        "novig": novig_results,
        "gemini": gemini_results,
        "total_results": total,
    }
    if attempted and len(failed) == attempted:
        data["warnings"] = warnings
        return _error(f"Search failed on every venue tried ({', '.join(failed)}): no market could be looked up.", data)
    return _success_partial(
        data,
        warnings,
        f"Found {total} market(s) matching '{query}'."
        + ("" if total or failed or partial else " Say that you could not find one, not that there is none.")
        + (f" Search failed on {', '.join(failed)}." if failed else "")
        + (f" Partial listing from {', '.join(partial)}." if partial else "")
        + (" Results are incomplete." if failed or partial else ""),
    )


def _provenance(
    market_id=None, contract_id=None, outcome_id=None, price_kind=None, observed_at=None, retrieved_at=None
) -> dict:
    """Where one compared quote came from. Anything the source did not provide stays None.

    market_id: the venue's two-way game market (Kalshi event ticker, Polymarket
        market id, ProphetX market key, Novig market id, Gemini event ticker).
    contract_id: the tradable instrument for this side (Kalshi market ticker,
        Polymarket CLOB token, Gemini instrument symbol).
    outcome_id: the venue's outcome id inside the market (Novig, Gemini contract id).
    price_kind: the source field (or known semantics) the price was read from.
    observed_at: the venue's own observation time for the quote — never a
        kickoff or an unrelated record update.
    retrieved_at: the original retrieval time the provider module recorded.
    """
    return {
        "market_id": market_id,
        "contract_id": contract_id,
        "outcome_id": outcome_id,
        "price_kind": price_kind,
        "observed_at": observed_at,
        "retrieved_at": retrieved_at,
    }


# Leg-label prefixes whose venue name differs from the prefix itself.
_LABEL_VENUES = {"poly": "polymarket", "polyus": "polymarket_us"}


def _poly_us_moneyline(us_event: dict) -> tuple[dict | None, str]:
    """The one open moneyline of a normalized Polymarket US event, or (None, reason)."""
    slug = us_event.get("slug") or "event"
    if us_event.get("status") != "active":
        return None, f"Polymarket US event '{slug}' is {us_event.get('status') or 'not active'}; only open markets compare"
    pool = [m for m in us_event.get("moneyline_markets") or [] if m.get("status") == "active"]
    if not pool:
        return None, f"Polymarket US event '{slug}' has no open moneyline market"
    if len(pool) > 1:
        slugs = ", ".join(str(m.get("slug")) for m in pool)
        return None, f"Ambiguous Polymarket US event '{slug}': several open moneylines ({slugs})"
    market = pool[0]
    if len(market.get("sides") or []) != 2:
        return None, f"Polymarket US market '{market.get('slug')}' is not a two-way moneyline"
    return market, ""


def _poly_us_view(us_event: dict, market: dict) -> dict:
    """A US moneyline in the shape _poly_market_identity validates.

    The event slug ({league}-{away}-{home}-{date}) carries the game; the
    market slug adds a venue prefix and is not a full-game slug itself.
    """
    return {
        "title": market.get("question") or us_event.get("title", ""),
        "slug": us_event.get("slug", ""),
        "sports_market_type": "moneyline",
        "game_start_time": us_event.get("game_start_time"),
        "outcomes": [{"outcome": s.get("team") or s.get("name", "")} for s in market.get("sides") or []],
    }


def _lookup_poly_us_event(global_slug: str) -> tuple[dict | None, str, str]:
    """(US event, "", "") confirmed for a global moneyline, or (None, outcome, detail).

    Only polymarket.resolve_us_market's confirmed matches (same game id, or
    same slug with agreeing game id and kickoff) count; an API failure is an
    error, never "no market".
    """
    try:
        from sports_skills import polymarket

        resolved = polymarket.resolve_us_market(market_slug=global_slug)
    except Exception as exc:
        resolved = {"status": False, "message": str(exc)}
    if not resolved.get("status"):
        return None, "error", f"Polymarket US lookup failed: {resolved.get('message', '')}"
    data = resolved.get("data") or {}
    if not data.get("matched") or not isinstance(data.get("us_event"), dict):
        return None, "empty", data.get("reason") or "No confirmed Polymarket US market for this game"
    return data["us_event"], "", ""


def _poly_buy_prices(token_id: str) -> tuple[float, float] | None:
    """What a buyer pays for a Polymarket outcome and for the other one, or None when the book is wide or empty.

    One book serves both outcomes: buying the other one meets this one's best bid.
    """
    from sports_skills import polymarket

    book = polymarket.get_order_book(token_id=token_id).get("data") or {}
    return buy_prices(book.get("best_bid"), book.get("best_ask"))


def _poly_us_legs(us_event: dict, identity: dict, side_for_label) -> tuple[list, dict | None, str]:
    """Per-side (side, ask, label, provenance) legs for this game's US moneyline, or ([], market, reason)."""
    market, reason = _poly_us_moneyline(us_event)
    if market is None:
        return [], None, reason
    reason = _poly_market_identity(_poly_us_view(us_event, market), identity, "home")
    if reason:
        return [], market, reason.replace("Polymarket ", "Polymarket US ", 1)
    legs, seen = [], set()
    for side in market["sides"]:
        team_side = side_for_label(side.get("team") or side.get("name"))
        ask = side.get("ask")
        if team_side is None or team_side in seen:
            return [], market, f"Polymarket US market '{market.get('slug')}' sides do not name both teams"
        if side.get("mid") is None or not isinstance(ask, (int, float)) or not 0 < ask < 1:
            return [], market, f"Polymarket US market '{market.get('slug')}' has no two-sided quote"
        seen.add(team_side)
        provenance = _provenance(
            market_id=market.get("slug") or None,
            # One instrument per market; the side picks long or short.
            contract_id=market.get("slug") or None,
            outcome_id=side.get("side") or None,
            # What a buyer pays: the long book's best ask (short side mirrored).
            price_kind="book_ask",
        )
        legs.append((team_side, float(ask), f"polyus_{side.get('name', '')}", provenance))
    return legs, market, ""


@_odds_cached("compare_odds", ("sport", "event_id"))
@_one_kalshi_budget
@_kalshi_gap_scope
def compare_odds(request_data: dict) -> dict:
    """ESPN odds + prediction market prices, normalized side-by-side.

    Admitted quotes are listed per side but never ranked or pooled:
    ``lowest_reference`` and ``arbitrage_check`` stay null and
    ``ranking_status`` is ``insufficient_evidence`` (quotes exist) or
    ``no_quotes``, with ``ranking_reason`` explaining why.

    Params:
        sport (str): Sport key (nba, nfl, etc.).
        event_id (str): ESPN event ID.
    """
    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").lower()
    event_id = params.get("event_id", "")

    if not sport:
        return _error("sport is required")
    if not event_id:
        return _error("event_id is required")
    if sport not in SCOREBOARD_SPORTS:
        return _error(f"Unknown sport '{sport}'. Available: {', '.join(sorted(SCOREBOARD_SPORTS))}")

    # Fetch ESPN game summary
    mod = _load_sport_module(sport)
    if mod is None:
        return _error(f"Could not load module for sport '{sport}'")

    try:
        summary = mod.get_game_summary(event_id=event_id)
    except Exception as exc:
        return _error(f"Failed to fetch game summary: {exc}")

    if not summary.get("status"):
        return _error(f"ESPN returned error: {summary.get('message', 'unknown')}")

    summary_data = summary.get("data", {})
    info = summary_data.get("game_info") or {}
    if info.get("id") and str(info["id"]) != str(event_id):
        return _error(f"ESPN returned a different game for event {event_id}")
    state = str(info.get("status") or "")
    if info.get("completed") or (state and ESPN_STATUS_MAP.get(state, state) not in _DASHBOARD_STATES):
        return _error(f"Event {event_id} is not scheduled or live")
    if len(summary_data.get("competitors") or []) != 2:
        return _error(f"Could not determine home/away teams from the ESPN summary for {sport} event {event_id}")

    identity = _game_identity(summary_data)
    if identity is None:
        return _error(f"Could not determine home/away teams from the ESPN summary for {sport} event {event_id}")
    identity["sport"] = sport
    home_team = identity["home"]["name"]
    away_team = identity["away"]["name"]
    identity["event_id"] = str(event_id)

    # ESPN odds: one provider's complete pair, or none at all.
    book = _normalized_espn_odds(summary_data)
    espn_comparison = {}
    if book:
        espn_comparison["home"] = _normalize_price(float(book["home_odds"]), "espn")
        espn_comparison["home"]["team"] = home_team
        espn_comparison["away"] = _normalize_price(float(book["away_odds"]), "espn")
        espn_comparison["away"]["team"] = away_team
        espn_comparison["provider"] = book["provider"]
        espn_comparison["line"] = book["line"]
        espn_comparison["captured_at"] = book["captured_at"]

    # Per-source outcomes: a provider that errored, a provider with genuinely
    # no markets, and a provider whose markets turned out to be another game
    # are three different answers, and the caller has to be able to tell.
    sources = {
        "espn": {
            "outcome": "ok" if book else "empty",
            "detail": "" if book else "ESPN published no complete moneyline for this game",
        }
    }

    # Search prediction markets with a query the venues can actually match.
    warnings = []
    search_query = _matchup_query(identity)
    found: dict[str, list] = {}

    venues = (
        (
            "kalshi",
            lambda _query, sport, report=None: (
                _college_kalshi_search(identity, sport, report)
                if sport in _COLLEGE
                else _search_kalshi_game(identity, sport, report=report)
            ),
        ),
        ("polymarket", _search_polymarket),
        ("prophetx", functools.partial(_search_prophetx, games_only=True)),
        ("novig", _search_novig),
        ("gemini", _search_gemini),
    )
    # Discovery coverage does not prove settlement equivalence. Only NBA
    # full-game winner contracts have been verified for this comparison.
    searched = [(name, search) for name, search in venues if not (name == "gemini" and sport != "nba")]
    transports = {name: {} for name, _ in searched}
    outcomes = _run_parallel(
        [lambda s=search, t=transports[name]: s(search_query, sport, report=t) for name, search in searched]
    )
    results_by_name = dict(zip((name for name, _ in searched), outcomes))
    partial_venues: list[str] = []
    for name, _search in venues:
        if name not in results_by_name:
            found[name] = []
            continue
        results, exc = results_by_name[name]
        transport = transports[name]
        if exc is not None:
            results, transport = [], {"transport": "error", "detail": str(exc)}
            warnings.append(f"{name} search failed: {exc}")
        results = results or []
        found[name] = results
        warnings.extend(transport.pop("college_warnings", None) or [])
        if transport.get("transport") == "skipped":
            continue  # the venue lists no markets for this sport: not attempted
        # A listing read only in part (a failed later page): what it found is kept, the gap is said
        # at the top level, and nothing found is "partial", not "empty".
        gaps = [w.get("message", "") if isinstance(w, dict) else str(w) for w in transport.get("warnings") or []]
        warnings.extend(f"{name} listing read only in part: {gap}" for gap in gaps)
        if gaps:
            partial_venues.append(name)
        if transport.get("transport") == "error":
            outcome = "error"
        elif not results:
            outcome = "partial" if gaps else "empty"
        else:
            # Provisional: upgraded to "ok" below if a price actually lands on
            # one of this game's sides.
            outcome = "unmatched"
        sources[name] = {
            "outcome": outcome,
            "detail": transport.get("detail", ""),
            "count": len(results),
        }
        if transport.get("warnings"):
            sources[name]["warnings"] = transport["warnings"]

    kalshi_matches = found["kalshi"]
    poly_matches = found["polymarket"]
    prophetx_matches = found["prophetx"]
    novig_matches = found["novig"]

    # Gather each admitted venue's price per side. They are reported side by
    # side but never ranked or pooled into an arbitrage check: nothing here
    # proves equal settlement, equal price meaning or contemporaneous
    # observation across venues (see _RANKING_INSUFFICIENT_REASON).
    # Each entry is (implied probability, label, provenance); see _provenance.
    side_prices = {"home": [], "away": []}
    espn_provenance = None
    if book:
        line = book.get("line")
        # A sportsbook line, not a venue contract: no market/contract/outcome
        # ids. ESPN publishes no capture time today, so observed_at stays None.
        espn_provenance = _provenance(
            price_kind=f"american_moneyline_{line}" if line and line != "unlabeled" else "american_moneyline",
            observed_at=book.get("captured_at"),
        )
    if espn_comparison.get("home") and espn_comparison["home"]["implied_probability"] > 0:
        side_prices["home"].append(
            (espn_comparison["home"]["implied_probability"], f"espn_{home_team}", espn_provenance)
        )

    if espn_comparison.get("away") and espn_comparison["away"]["implied_probability"] > 0:
        side_prices["away"].append(
            (espn_comparison["away"]["implied_probability"], f"espn_{away_team}", espn_provenance)
        )

    def _side_for_label(label):
        normalized = _normalize_name(str(label or ""))
        scores = {
            "home": _match_score(normalized, home_team),
            "away": _match_score(normalized, away_team),
        }
        side = "home" if scores["home"] >= scores["away"] else "away"
        return side if scores[side] >= MATCH_THRESHOLD else None

    def _reject(venue: str, reason: str) -> None:
        """Say why a searched market was not admitted, once, in the report."""
        if venue in sources and not sources[venue]["detail"]:
            sources[venue]["detail"] = reason

    def _refuse_ambiguous(venue: str, reason: str) -> None:
        """An ambiguity refusal leads the report; unrelated rejections never mask it."""
        if venue not in sources:
            return
        previous = sources[venue]["detail"]
        sources[venue]["detail"] = f"{reason}; {previous}" if previous else reason
        warnings.append(f"{venue}: {reason}")

    # Discovery and admission are separate: every raw hit is still reported
    # below, but only a market proven to be THIS game's full-game moneyline —
    # same matchup, same meeting of it — may price a side. A December repeat of
    # this matchup is a different bet, and pooling it with September odds
    # manufactures an arbitrage that does not exist.
    poly_valid = []
    for market in poly_matches:
        reason = _poly_market_identity(market, identity, "home")
        if reason:
            _reject("polymarket", reason)
        else:
            poly_valid.append(market)

    # Only one complete game moneyline can join the pool. Separate dated
    # markets and binary contracts are not one mutually exclusive set.
    poly_outcomes, poly_warning = _polymarket_arb_outcomes(poly_valid)
    if poly_warning:
        warnings.append(poly_warning)
        _reject("polymarket", poly_warning)
    # The one admitted moneyline these outcomes belong to (by object identity).
    poly_market = next(
        (m for m in poly_valid if any(o is outcome for o in m.get("outcomes") or [] for outcome in poly_outcomes)),
        {},
    )
    # Gamma's outcomePrices trail the order book by several cents during a game,
    # so a tight book prices both outcomes.
    poly_price_kind = "outcome_price"
    poly_buy = _poly_buy_prices(poly_outcomes[0].get("token_id")) if poly_outcomes else None
    if poly_buy is not None:
        # Price copies: the listed rows in polymarket_markets keep what the listing returned.
        poly_outcomes = [dict(outcome) for outcome in poly_outcomes]
        poly_outcomes[0]["price"], poly_outcomes[1]["price"] = poly_buy
        poly_price_kind = "book_ask"
    for outcome in poly_outcomes:
        side = _side_for_label(outcome.get("outcome"))
        if side:
            provenance = _provenance(
                market_id=poly_market.get("market_id") or None,
                # The CLOB token is the tradable contract for this outcome.
                contract_id=outcome.get("token_id") or None,
                # A reference price either way, with no venue timestamp.
                price_kind=poly_price_kind,
            )
            side_prices[side].append((outcome["price"], f"poly_{outcome.get('outcome', '')}", provenance))

    # Polymarket US is its own exchange (separate order book and contract),
    # not a mirror of the global market. Its game is found only through the
    # admitted global moneyline (confirmed game id or slug, see
    # polymarket.resolve_us_market), or handed in by compare_market_url for a
    # pasted polymarket.us link, and is then re-validated against ESPN here.
    us_event = params.get("_polymarket_us_event")
    poly_us_markets: list = []
    if us_event or poly_market.get("slug"):
        report = {"outcome": "unmatched", "detail": "", "count": 0}
        sources["polymarket_us"] = report
        if not us_event:
            us_event, outcome, detail = _lookup_poly_us_event(poly_market["slug"])
            if us_event is None:
                report.update({"outcome": outcome, "detail": detail})
        if us_event:
            poly_us_markets = list(us_event.get("moneyline_markets") or [])
            report["count"] = len(poly_us_markets)
            legs, _market, reason = _poly_us_legs(us_event, identity, _side_for_label)
            if reason:
                _reject("polymarket_us", reason)
            for side, ask, label, provenance in legs:
                side_prices[side].append((ask, label, provenance))

    # ProphetX exposes odds only when a public order book exists. Only the
    # exact full-game "Moneyline" of a date-compatible event joins the pool:
    # derivative moneylines (1st-half, first-5-innings, to-score-a-touchdown)
    # share the type, and falling back to whichever came first prices a
    # different proposition than the ESPN home/away odds.
    # Exactly ONE distinct full-game Moneyline may price this game: identical
    # repeated copies (same event, key and quotes) count once, while two
    # distinct candidates — or two snapshots of one market key that disagree —
    # are different bets or an unresolvable conflict, and are refused.
    px_candidates: list[tuple[str, dict]] = []
    px_seen_content: set = set()
    px_by_ref: dict = {}
    px_conflicts: list[str] = []
    for px in prophetx_matches:
        if not _same_start(px.get("scheduled"), identity["start_utc"]):
            _reject(
                "prophetx",
                f"ProphetX event '{px.get('title') or px.get('event_id')}' is scheduled "
                f"{px.get('scheduled') or 'at an unstated time'}; this game starts "
                f"{identity['start'] if identity['start_utc'] is not None else 'at an unstated time'}",
            )
            continue
        game_mls = [
            m
            for m in px.get("markets", [])
            if m.get("type") == "moneyline" and str(m.get("title") or "").strip() == "Moneyline" and m.get("outcomes")
        ]
        if not game_mls:
            _reject(
                "prophetx",
                f"ProphetX event '{px.get('title') or px.get('event_id')}' exposes no priced "
                "full-game Moneyline (derivative moneylines price a different proposition)",
            )
            continue
        for m in game_mls:
            quotes = repr(
                [
                    (str(o.get("outcome") or ""), o.get("implied_probability"), o.get("odds_american"))
                    for o in m.get("outcomes") or []
                ]
            )
            event_ref, market_key = repr(px.get("event_id")), str(m.get("market_key") or "").strip()
            raw_event_id = px.get("event_id")
            identified = (
                raw_event_id is not None
                and not isinstance(raw_event_id, bool)
                and bool(str(raw_event_id).strip())
                and bool(market_key)
            )
            content = (event_ref, market_key, quotes)
            # Only an identified copy (event ID AND market key) can be proven a
            # repeat; matching prices alone may be two different games.
            if identified and content in px_seen_content:
                continue  # an identical repeated copy, not a second market
            px_seen_content.add(content)
            ref = f"{market_key or 'unkeyed Moneyline'} (event {px.get('event_id')})"
            if market_key:
                prior = px_by_ref.get((event_ref, market_key))
                if prior is not None:
                    px_conflicts.append(ref)
                    continue
                px_by_ref[(event_ref, market_key)] = quotes
            px_candidates.append((ref, m))

    if px_conflicts:
        _refuse_ambiguous(
            "prophetx",
            f"conflicting ProphetX snapshots of {', '.join(px_conflicts)} — refusing to pick one price",
        )
    elif len(px_candidates) > 1:
        _refuse_ambiguous(
            "prophetx",
            f"ambiguous full-game candidates: {', '.join(ref for ref, _ in px_candidates)} "
            "— refusing to pool separate ProphetX markets",
        )
    elif px_candidates:
        px_market = px_candidates[0][1]
        for outcome in px_market.get("outcomes", []):
            prob = outcome.get("implied_probability") or 0
            side = _side_for_label(outcome.get("outcome"))
            if side and 0 < prob < 1:
                # The search shape carries no outcome/line ids and no retrieval
                # time (ProphetX stamps retrieved_at at normalization, cache hits
                # included, so it is not an original retrieval time anyway).
                provenance = _provenance(
                    market_id=str(px_market.get("market_key") or "").strip() or None,
                    price_kind="odds_american",
                )
                side_prices[side].append((prob, f"prophetx_{outcome.get('outcome', '')}", provenance))

    # Novig: exactly ONE full-game MONEY market of a date-compatible event,
    # with both outcome labels naming distinct sides of this game (labels are
    # team abbreviations, so match ESPN's before names). Two candidates — a
    # doubleheader — are different bets; mixing their best legs manufactures
    # arbitrage, so that case is refused rather than pooled.
    def _novig_side(label):
        label = str(label or "").strip().upper()
        for side in ("home", "away"):
            if label and label == identity[side]["abbreviation"]:
                return side
        return _side_for_label(label)

    novig_candidates, novig_rejections = [], []
    for nv in novig_matches:
        title = nv.get("title") or nv.get("event_id")
        if not _same_start(nv.get("scheduled"), identity["start_utc"]):
            novig_rejections.append(
                f"Novig event '{title}' starts {nv.get('scheduled') or 'at an unstated time'}; this game "
                f"starts {identity['start'] if identity['start_utc'] is not None else 'at an unstated time'}"
            )
            continue
        matching = [
            m
            for m in nv.get("markets", [])
            if m.get("type") == "MONEY"
            and len(m.get("outcomes") or []) == 2
            and {_novig_side(o.get("outcome")) for o in m["outcomes"]} == {"home", "away"}
        ]
        if not matching:
            novig_rejections.append(
                f"Novig event '{title}' has no full-game MONEY market whose outcomes name {away_team} "
                f"and {home_team} (spreads and period markets are not compared)"
            )
        novig_candidates.extend(matching)

    if len(novig_candidates) > 1:
        ids = ", ".join(str(m.get("market_id")) for m in novig_candidates)
        _reject("novig", f"ambiguous full-game candidates: {ids} — refusing to pool separate Novig games")
    elif novig_candidates:
        game_ml = novig_candidates[0]
        legs = {}
        if game_ml.get("priced"):
            for outcome in game_ml["outcomes"]:
                prob = _normalize_price(float(outcome["derived_ask"]), "novig")["implied_probability"]
                if 0 < prob < 1:
                    # Cached book snapshot: retrieved_at is the original fetch
                    # time (kept across cache hits), not an exchange timestamp.
                    provenance = _provenance(
                        market_id=game_ml.get("market_id"),
                        outcome_id=outcome.get("id"),
                        price_kind="derived_ask",
                        retrieved_at=game_ml.get("retrieved_at"),
                    )
                    legs[_novig_side(outcome.get("outcome"))] = (
                        prob,
                        f"novig_{outcome.get('outcome', '')}",
                        provenance,
                    )
        if len(legs) == 2:
            for side, leg in legs.items():
                side_prices[side].append(leg)
        else:
            _reject(
                "novig",
                f"Novig market {game_ml.get('market_id')} has no priced two-way book "
                f"(book {game_ml.get('book_status', 'unknown')}; catalog-only markets are not compared)",
            )
    for reason in novig_rejections:
        _reject("novig", reason)

    # Kalshi prices each side as its own contract, so both sides must validate
    # as this game's full-game winner market before either becomes a reference
    # leg — one contract alone is not a mutually exclusive pair. Prices arrive
    # as cents (73) or dollars (0.73); `_normalize_price` reads both.
    #
    # Exactly ONE validated ticker per side may price this game. Identical
    # repeated copies (same ticker, same price) count once; two distinct
    # tickers for one side — two qualifying events, or a stray contract inside
    # one — are different bets, and a ticker quoted at two prices is a
    # conflicting snapshot. Both are refused rather than pooled or overwritten.
    kalshi_legs: dict[str, dict[str, float]] = {"home": {}, "away": {}}
    kalshi_events: dict[str, list[str]] = {"home": [], "away": []}
    kalshi_conflicts: list[str] = []
    kalshi_event_of: dict[str, str | None] = {}
    for event in kalshi_matches:
        event_ref = str(event.get("event_ticker") or "unnamed event")
        legs: dict[str, dict[str, float]] = {}
        for market in event.get("markets") or []:
            ticker = str(market.get("ticker", "") or "")
            rejections = []
            for side in ("home", "away"):
                reason = _kalshi_ticker_identity(ticker, sport, identity, side)
                if reason:
                    rejections.append(reason)
                    continue
                if not _market_open(market, event):
                    kalshi_conflicts.append(f"{ticker} (not active)")
                    continue
                price = market.get("yes_price")
                dollars = event.get("price_unit") != "cents" and type(price) in (int, float) and 0 < price < 1
                if not (dollars or _kalshi_cents(price)):
                    rejections.append(f"Kalshi ticker '{ticker}' carries no usable yes price")
                    continue
                probability = _normalize_price(float(price), "kalshi")["implied_probability"]
                if not 0 < probability < 1:
                    rejections.append(f"Kalshi ticker '{ticker}' quotes {price}, not a probability")
                    continue
                side_legs = legs.setdefault(side, {})
                if ticker in side_legs and side_legs[ticker] != probability:
                    kalshi_conflicts.append(f"{ticker} ({side_legs[ticker]} vs {probability})")
                side_legs.setdefault(ticker, probability)
            # A ticker rejected for both sides priced neither; one rejection is
            # only the other side of a market that did match.
            if len(rejections) == 2:
                _reject("kalshi", rejections[0])
        if len(legs) == 2:
            for side, side_legs in legs.items():
                for ticker, probability in side_legs.items():
                    known = kalshi_legs[side].get(ticker)
                    if known is not None and known != probability:
                        kalshi_conflicts.append(f"{ticker} ({known} vs {probability})")
                        continue
                    kalshi_legs[side].setdefault(ticker, probability)
                    kalshi_event_of.setdefault(ticker, event.get("event_ticker") or None)
                    if event_ref not in kalshi_events[side]:
                        kalshi_events[side].append(event_ref)
        elif legs:
            _reject(
                "kalshi",
                f"Kalshi event '{event.get('event_ticker')}' priced only the "
                f"{next(iter(legs))} side; half a market is not a comparison",
            )

    # Preserve the raw listings and ambiguity diagnostics, but only price
    # contracts bound to this exact fixture under the same rules as the board.
    # A college listing comes from the game's one answer, which has already judged it whole.
    verified_parents = {
        event.get("event_ticker")
        for event in (
            kalshi_matches
            if sport in _COLLEGE
            else _on_the_venue_day(
                kalshi_matches, {**identity, "sport": sport, "ambiguous_start": False, "repeat_matchup": False}
            )
        )
    }
    if kalshi_conflicts:
        _refuse_ambiguous(
            "kalshi",
            f"conflicting Kalshi snapshots of {', '.join(kalshi_conflicts)} — refusing to pick one price",
        )
    elif any(len(kalshi_legs[side]) > 1 for side in ("home", "away")):
        tickers = ", ".join(t for side in ("home", "away") for t in kalshi_legs[side])
        events = ", ".join(dict.fromkeys(kalshi_events["home"] + kalshi_events["away"]))
        _refuse_ambiguous(
            "kalshi",
            f"ambiguous full-game candidates: {tickers} (events: {events}) — refusing to pool separate Kalshi markets",
        )
    elif any(
        parent not in verified_parents or ticker.rsplit("-", 1)[0] != parent
        for ticker, parent in kalshi_event_of.items()
    ):
        _reject("kalshi", "Kalshi event does not match this fixture's scheduled start, team order or ticker")
    elif kalshi_legs["home"] and kalshi_legs["away"]:
        for side in ("home", "away"):
            # The validated ticker itself, never one rebuilt from a team label.
            ticker, probability = next(iter(kalshi_legs[side].items()))
            provenance = _provenance(
                market_id=kalshi_event_of.get(ticker),
                contract_id=ticker,
                # A buy price (100 less the other side's bid), unless the book had no bids
                # or crossed ones and the number is a bid or last price.
                price_kind=None if ticker in transports["kalshi"].get("not_buy_prices", ()) else "buy_yes",
            )
            side_prices[side].append((probability, f"kalshi_{identity[side]['name']}", provenance))

    # Gemini: exactly ONE active full-contest moneyline of this league starting
    # at this game's exact instant, whose two open single-leg contracts name
    # this game's sides and both carry a buy-YES price in (0, 1). Child events
    # (spreads, totals, props, periods) and three-way markets price other
    # propositions; two candidates are different bets. All are refused.
    def _gemini_reason(market):
        from sports_skills.gemini._connector import LEAGUES

        ticker = market.get("ticker") or "market"
        if identity["start_utc"] is None:
            return _NO_DATE_REASON
        if market.get("league") != LEAGUES.get(sport, ("",))[0]:
            return f"Gemini '{ticker}' is not a {sport.upper()} market"
        kind = (market.get("market_type"), market.get("market_subject"), market.get("market_scope"))
        if kind != ("moneyline", "contest", "full_contest"):
            return f"Gemini '{ticker}' is a {'/'.join(str(k) for k in kind)} market, not the full-game moneyline"
        if market.get("status") != "active":
            return f"Gemini '{ticker}' is {market.get('status') or 'in an unknown state'}, not active"
        if not _same_start(market.get("start_time"), identity["start_utc"]):
            return (
                f"Gemini '{ticker}' starts {market.get('start_time') or 'at an unstated time'}; "
                f"this game starts {identity['start']}"
            )
        outcomes = market.get("outcomes") or []
        if len(outcomes) != 2:
            return f"Gemini '{ticker}' has {len(outcomes)} outcomes; only a two-way moneyline is compared"
        for o in outcomes:
            label = o.get("label") or o.get("ticker")
            # Gemini distinguishes the two LA teams with C/L in contract labels.
            team_label = {"Los Angeles C": "LA Clippers", "Los Angeles L": "Los Angeles Lakers"}.get(label, label)
            if o.get("status") != "active" or o.get("market_state") != "open" or o.get("is_combo") is not False:
                return f"Gemini '{ticker}' contract '{label}' is not an active, open, single-leg contract"
            if not 0 < (o.get("buy_yes") or 0) < 1:
                return f"Gemini '{ticker}' contract '{label}' has no usable buy price"
            if o.get("side") not in ("home", "away") or _side_for_label(team_label) != o["side"]:
                return f"Gemini '{ticker}' contract '{label}' is listed as {o.get('side')}, which ESPN contradicts"
        if {o["side"] for o in outcomes} != {"home", "away"}:
            return f"Gemini '{ticker}' contracts do not cover both sides of this game"
        return ""

    gemini_candidates, gemini_rejections = [], []
    for event in found["gemini"]:
        for market in event.get("markets") or []:
            reason = _gemini_reason(market)
            if reason:
                gemini_rejections.append(reason)
            else:
                gemini_candidates.append(market)
    if len(gemini_candidates) > 1:
        tickers = ", ".join(str(m.get("ticker")) for m in gemini_candidates)
        _reject("gemini", f"ambiguous full-game candidates: {tickers} — refusing to pool separate Gemini markets")
    elif gemini_candidates:
        gemini_market = gemini_candidates[0]
        for o in gemini_market["outcomes"]:
            # Cached public event snapshot: retrieved_at is the original fetch
            # time (kept across cache hits); Gemini sends no quote timestamp.
            provenance = _provenance(
                market_id=gemini_market.get("ticker"),
                contract_id=o.get("instrument_symbol"),
                outcome_id=o.get("id"),
                price_kind="buy_yes",
                retrieved_at=gemini_market.get("retrieved_at"),
            )
            side_prices[o["side"]].append((o["buy_yes"], f"gemini_{o.get('label', '')}", provenance))
    else:
        for reason in gemini_rejections:
            _reject("gemini", reason)

    # Eligibility, not coverage: a usable source still cannot be ranked.
    if side_prices["home"] or side_prices["away"]:
        ranking_status, ranking_reason = "insufficient_evidence", _RANKING_INSUFFICIENT_REASON
    else:
        ranking_status, ranking_reason = "no_quotes", _RANKING_NO_QUOTES_REASON

    # A source counts as usable only if it actually priced one of this game's
    # sides — transport success and a non-empty market list do not.
    contributed = {label.split("_", 1)[0] for prices in side_prices.values() for _prob, label, _prov in prices}
    for venue, prefix in (
        ("polymarket", "poly"),
        ("polymarket_us", "polyus"),
        ("prophetx", "prophetx"),
        ("kalshi", "kalshi"),
        ("novig", "novig"),
        ("gemini", "gemini"),
    ):
        if prefix in contributed:
            sources[venue]["outcome"] = "ok"

    # The admitted legs, per side, in gathering order (espn, polymarket,
    # polymarket_us, prophetx, novig, kalshi, gemini). lowest_reference stays null: no lane
    # has the evidence to rank one venue's quote against another's.
    def _side_view(side: str, team: str) -> dict:
        quotes = [
            {
                "venue": _LABEL_VENUES.get(label.split("_", 1)[0], label.split("_", 1)[0]),
                "implied_probability": probability,
                "price_basis": "reference",
                "execution_guaranteed": False,
                **provenance,
            }
            for probability, label, provenance in side_prices[side]
        ]
        return {"team": team, "quotes": quotes, "lowest_reference": None}

    usable = [name for name, report in sources.items() if report["outcome"] == "ok"]
    data = {
        "sport": sport,
        "event_id": event_id,
        "home_team": home_team,
        "away_team": away_team,
        "start_time": identity["start"],
        "espn_odds": espn_comparison,
        "kalshi_markets": kalshi_matches,
        "polymarket_markets": poly_matches,
        "polymarket_us_markets": poly_us_markets,
        "prophetx_markets": prophetx_matches,
        "novig_markets": novig_matches,
        "gemini_markets": found["gemini"],
        "arbitrage_check": None,
        "side_prices": {"home": _side_view("home", home_team), "away": _side_view("away", away_team)},
        # Nothing compared here is a quote anyone has committed to fill.
        "price_basis": "reference",
        "price_basis_note": _COMPARE_REFERENCE_NOTE,
        # Ranking eligibility, separate from source coverage below.
        "ranking_status": ranking_status,
        "ranking_reason": ranking_reason,
        "sources": sources,
        "completeness": {
            "usable_sources": usable,
            "attempted_sources": list(sources),
            # A venue whose listing was read only in part may have had a better price on the page that failed.
            "complete": len(usable) == len(sources) and not partial_venues,
            "read_in_part": partial_venues,
        },
    }
    if warnings:
        data["warnings"] = warnings

    if not usable:
        return _error(
            f"No usable price data for {_matchup({'identity': identity})}: "
            + "; ".join(f"{name} {report['outcome']}" for name, report in sources.items()),
            data,
        )

    incomplete = bool(partial_venues)
    return _success_partial(
        data,
        warnings,
        f"Odds comparison for {_matchup({'identity': identity})}."
        + (" The comparison is incomplete: a venue's listing was read only in part (see warnings)." if incomplete else ""),
    )


# ============================================================
# Pasted venue URL -> same-game comparison
# ============================================================

# Exact hosts only: a netloc carrying credentials or a port never matches.
_URL_HOSTS = {
    "polymarket.com": "polymarket",
    "www.polymarket.com": "polymarket",
    "polymarket.us": "polymarket_us",
    "www.polymarket.us": "polymarket_us",
    "kalshi.com": "kalshi",
    "www.kalshi.com": "kalshi",
}
# Plain slug/ticker segments; '%', '.', and empty segments are all refused.
_URL_SEGMENT_RE = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$")
# Query keys that only track the click. Any other key might select a
# different contract, so it is refused rather than silently dropped.
_URL_TRACKING_KEYS = {"tid", "ref", "referrer", "via", "fbclid", "gclid"}

# The one football league compare_market_url resolves (three-way, see _ucl.py).
_UCL = "ucl"

_URL_SCOPE_NOTE = (
    "Link resolution maps the source to the same game's full-game moneyline only; "
    "venues may settle ties, postponements and overtime differently."
)


def _url_date_ok(date: str) -> bool:
    """A real calendar day whose ±1 day scoreboard window is representable."""
    from datetime import date as _date
    from datetime import timedelta

    try:
        day = _date.fromisoformat(date)
        day - timedelta(days=1), day + timedelta(days=1)
    except (ValueError, OverflowError):
        return False
    return True


def _parse_market_url(url) -> tuple[dict | None, str]:
    """Validated venue identifiers from a pasted URL, or a refusal. No I/O."""
    from urllib.parse import parse_qsl, urlsplit

    unsupported = (
        "Unsupported URL: paste https://polymarket.com/event/<slug>, "
        "https://polymarket.com/sports/ucl/<slug>, https://polymarket.us/event/<slug> or "
        "https://kalshi.com/markets/<series>/<slug>/<event-ticker> (no credentials or ports)"
    )
    if not isinstance(url, str) or not url.strip() or len(url) > 512:
        return None, unsupported
    # urlsplit silently deletes tab/CR/LF, so a split host or path would pass.
    if any(ord(c) < 32 or ord(c) == 127 for c in url.strip()):
        return None, "Malformed URL: contains control characters"
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        return None, f"Malformed URL: {exc}"
    venue = _URL_HOSTS.get(parts.netloc.lower())
    if parts.scheme.lower() != "https" or venue is None:
        return None, unsupported
    if parts.fragment:
        return None, "Unsupported URL: remove the '#' fragment"
    for key, _value in parse_qsl(parts.query, keep_blank_values=True):
        if not (key.lower().startswith("utm_") or key.lower() in _URL_TRACKING_KEYS):
            return None, (
                f"Unsupported query parameter '{key}': it may select a different contract. Paste the plain event URL."
            )
    segments = parts.path.split("/")[1:]
    if segments and segments[-1] == "":
        segments.pop()
    if not segments or not all(_URL_SEGMENT_RE.match(s) for s in segments):
        return None, f"Malformed URL path '{parts.path}'"

    if venue == "polymarket":
        if segments[0] == "sports" and len(segments) == 3:
            # /sports/<league>/<slug>: only UCL, and the slug must be of that league.
            if segments[1] != _UCL or segments[2].split("-", 1)[0] != _UCL:
                return None, (
                    f"Unsupported Polymarket sports link '{parts.path}': only "
                    f"/sports/{_UCL}/{_UCL}-<home>-<away>-<date> game links are supported"
                )
        elif segments[0] != "event" or len(segments) not in (2, 3):
            return None, unsupported
        event_slug = segments[1] if segments[0] == "event" else segments[2]
        match = _POLY_FULL_GAME_SLUG_RE.match(event_slug)
        league = event_slug.split("-", 1)[0]
        if league == _UCL:
            # A UCL game is three contracts; a link to one of them is not the game.
            if not match or len(segments) != (2 if segments[0] == "event" else 3):
                return None, (
                    f"Unsupported Polymarket UCL link '{parts.path}': paste the game link "
                    f"(/sports/{_UCL}/<slug> or /event/<slug>, slug {_UCL}-<home>-<away>-<date>)"
                )
            if not _url_date_ok(match.group(1)):
                return None, f"Polymarket event '{event_slug}' carries an invalid date '{match.group(1)}'"
            route = f"sports/{_UCL}" if segments[0] == "sports" else "event"
            return {
                "venue": venue,
                "sport": _UCL,
                "date": match.group(1),
                "url": f"https://polymarket.com/{route}/{event_slug}",
                "event_slug": event_slug,
                "market_slug": "",
            }, ""
        sport = next((s for s in sorted(SCOREBOARD_SPORTS) if POLYMARKET_SPORTS.get(s) == league), None)
        if not match or sport is None:
            return None, (
                f"Unsupported Polymarket event '{event_slug}': only single games of "
                f"{', '.join(sorted(SCOREBOARD_SPORTS))} ({{league}}-{{away}}-{{home}}-{{date}}) are supported"
            )
        if not _url_date_ok(match.group(1)):
            return None, f"Polymarket event '{event_slug}' carries an invalid date '{match.group(1)}'"
        market_slug = segments[2] if len(segments) == 3 else ""
        canonical = f"https://polymarket.com/event/{event_slug}" + (f"/{market_slug}" if market_slug else "")
        return {
            "venue": venue,
            "sport": sport,
            "date": match.group(1),
            "url": canonical,
            "event_slug": event_slug,
            "market_slug": market_slug,
        }, ""

    if venue == "polymarket_us":
        # /event/<slug> only: a US event page is one game, priced on one book.
        if segments[0] != "event" or len(segments) != 2:
            return None, unsupported
        event_slug = segments[1]
        match = _POLY_FULL_GAME_SLUG_RE.match(event_slug)
        league = event_slug.split("-", 1)[0]
        sport = next((s for s in sorted(SCOREBOARD_SPORTS) if POLYMARKET_SPORTS.get(s) == league), None)
        if not match or sport is None:
            return None, (
                f"Unsupported Polymarket US event '{event_slug}': only single games of "
                f"{', '.join(sorted(SCOREBOARD_SPORTS))} ({{league}}-{{away}}-{{home}}-{{date}}) are supported"
            )
        if not _url_date_ok(match.group(1)):
            return None, f"Polymarket US event '{event_slug}' carries an invalid date '{match.group(1)}'"
        return {
            "venue": venue,
            "sport": sport,
            "date": match.group(1),
            "url": f"https://polymarket.us/event/{event_slug}",
            "event_slug": event_slug,
        }, ""

    if segments[0] != "markets" or len(segments) != 4:
        return None, unsupported
    series, ticker = segments[1].upper(), segments[3].upper()
    if "-" not in ticker or ticker.split("-", 1)[0] != series:
        return None, f"Kalshi event ticker '{ticker}' does not belong to series '{series}'"
    sport = next((s for s in sorted(SCOREBOARD_SPORTS) if _kalshi_game_series(s) == series), None)
    if series == _kalshi_game_series(_UCL):
        sport = _UCL
    date, _pair = _kalshi_event_date_pair(ticker.split("-", 1)[1])
    if sport is None or not date:
        return None, (
            f"Unsupported Kalshi series '{series}' / ticker '{ticker}': only dated game-winner events of "
            f"{', '.join(sorted(SCOREBOARD_SPORTS | {_UCL}))} are supported"
        )
    if not _url_date_ok(date):
        return None, f"Kalshi event ticker '{ticker}' carries an invalid date '{date}'"
    return {
        "venue": venue,
        "sport": sport,
        "date": date,
        "url": f"https://kalshi.com/markets/{series.lower()}/{segments[2].lower()}/{ticker.lower()}",
        "event_ticker": ticker,
    }, ""


def _resolve_poly_source(ref: dict):
    """(source metadata, identity check, "") for one open full-game moneyline, or (None, None, reason)."""
    from sports_skills import polymarket

    slug = ref["event_slug"]
    try:
        result = polymarket.get_event_details(slug=slug)
    except Exception as exc:
        return None, None, f"Polymarket event fetch failed for '{slug}': {exc}"
    if not result.get("status"):
        return None, None, f"Polymarket event fetch failed for '{slug}': {result.get('message', '')}"
    event = result.get("data") or {}
    if event.get("slug") != slug:
        return None, None, f"Polymarket returned event '{event.get('slug')}', not the requested '{slug}'"
    if event.get("status") != "active":
        return (
            None,
            None,
            f"Polymarket event '{slug}' is {event.get('status') or 'not active'}; only open markets compare",
        )

    nested = event.get("markets") or []
    if ref["market_slug"]:
        pool = [m for m in nested if m.get("slug") == ref["market_slug"]]
        if not pool:
            return None, None, f"Polymarket event '{slug}' has no market '{ref['market_slug']}'"
        if pool[0].get("sports_market_type") != "moneyline":
            return (
                None,
                None,
                (
                    f"Polymarket market '{ref['market_slug']}' is a '{pool[0].get('sports_market_type') or 'untyped'}' "
                    "market; only the full-game moneyline is supported"
                ),
            )
    else:
        pool = [m for m in nested if m.get("sports_market_type") == "moneyline"]
        if not pool:
            return None, None, f"Polymarket event '{slug}' has no full-game moneyline market"
    open_pool = [m for m in pool if m.get("status") == "active"]
    if not open_pool:
        statuses = ", ".join(f"{m.get('slug')} is {m.get('status')}" for m in pool)
        return None, None, f"Polymarket moneyline not open ({statuses}); only open markets compare"
    if len(open_pool) > 1:
        slugs = ", ".join(str(m.get("slug")) for m in open_pool)
        return (
            None,
            None,
            f"Ambiguous Polymarket event '{slug}': several open moneylines ({slugs}); paste the market URL",
        )
    market = open_pool[0]
    # The full-game moneyline carries the event's own slug; anything else
    # (suffixed, other league/date/teams) is not this event's game market.
    if market.get("slug") != slug:
        return (
            None,
            None,
            f"Polymarket moneyline '{market.get('slug')}' is not the full-game market of event '{slug}'",
        )
    outcomes = market.get("outcomes") or []
    if len(outcomes) != 2:
        return (
            None,
            None,
            f"Polymarket market '{market.get('slug')}' has {len(outcomes)} outcomes, not a two-way moneyline",
        )

    view = {
        "title": market.get("question", ""),
        "slug": market.get("slug", ""),
        "sports_market_type": "moneyline",
        "game_start_time": market.get("game_start_time") or event.get("game_start_time"),
        "outcomes": [{"outcome": o.get("name", "")} for o in outcomes],
    }
    source = {
        "venue": "polymarket",
        "url": ref["url"],
        "sport": ref["sport"],
        "event_id": event.get("id", ""),
        "event_slug": slug,
        "title": event.get("title", ""),
        "market_id": market.get("id", ""),
        "market_slug": market.get("slug", ""),
        "question": market.get("question", ""),
        "status": market.get("status", ""),
        "outcomes": [o.get("name", "") for o in outcomes],
    }
    return source, lambda identity: _poly_market_identity(view, identity, "home"), ""


def _resolve_poly_us_source(ref: dict):
    """(source metadata, identity check, "") for one open US game moneyline, or (None, None, reason).

    The normalized US event rides along in ``source["_us_event"]`` so the
    comparison prices exactly this market instead of searching for it again.
    """
    from sports_skills.polymarket._connector import _normalize_us_event, _us_events

    slug = ref["event_slug"]
    try:
        events, err = _us_events({"slug": slug, "limit": 5})
    except Exception as exc:
        events, err = None, {"message": str(exc)}
    if err:
        return None, None, f"Polymarket US event fetch failed for '{slug}': {err.get('message', '')}"
    exact = [e for e in events if e.get("slug") == slug]
    if not exact:
        return None, None, f"Polymarket US has no event '{slug}'"
    if len(exact) > 1:
        return None, None, f"Polymarket US returned several events for '{slug}'"
    event = _normalize_us_event(exact[0])
    market, reason = _poly_us_moneyline(event)
    if market is None:
        return None, None, reason
    view = _poly_us_view(event, market)
    source = {
        "venue": "polymarket_us",
        "url": ref["url"],
        "sport": ref["sport"],
        "event_id": event.get("id", ""),
        "event_slug": slug,
        "title": event.get("title", ""),
        "market_id": market.get("id", ""),
        "market_slug": market.get("slug", ""),
        "question": market.get("question", ""),
        "status": market.get("status", ""),
        "outcomes": [side.get("name", "") for side in market.get("sides") or []],
        "_us_event": event,
    }
    return source, lambda identity: _poly_market_identity(view, identity, "home"), ""


def _resolve_kalshi_source(ref: dict):
    """(source metadata, identity check, "") for one open game-winner event, or (None, None, reason)."""
    from sports_skills import kalshi

    ticker, sport = ref["event_ticker"], ref["sport"]
    try:
        result = kalshi.get_event(event_ticker=ticker, with_nested_markets=True)
    except Exception as exc:
        return None, None, f"Kalshi event fetch failed for '{ticker}': {exc}"
    if not result.get("status"):
        return None, None, f"Kalshi event fetch failed for '{ticker}': {result.get('message', '')}"
    data = result.get("data") or {}
    event = data.get("event") or {}
    if str(event.get("event_ticker") or "").upper() != ticker:
        return None, None, f"Kalshi returned event '{event.get('event_ticker')}', not the requested '{ticker}'"
    series = ticker.split("-", 1)[0]
    if event.get("series_ticker") and str(event["series_ticker"]).upper() != series:
        return None, None, f"Kalshi event '{ticker}' declares series '{event['series_ticker']}', not '{series}'"
    contracts = event.get("markets") or data.get("markets") or []
    if len(contracts) != 2:
        return None, None, f"Kalshi event '{ticker}' has {len(contracts)} markets, not the two sides of one game"
    for m in contracts:
        child = str(m.get("ticker") or "").upper()
        declared = str(m.get("event_ticker") or "").upper()
        if child.rsplit("-", 1)[0] != ticker or (declared and declared != ticker):
            return (
                None,
                None,
                f"Kalshi market '{m.get('ticker')}' (event '{m.get('event_ticker') or 'undeclared'}') "
                f"does not belong to the requested event '{ticker}'",
            )
    for m in contracts:
        if m.get("status") != "active":
            return (
                None,
                None,
                f"Kalshi market '{m.get('ticker')}' is {m.get('status') or 'not active'}; only open markets compare",
            )

    def check(identity):
        sides = set()
        for m in contracts:
            ok = [s for s in ("home", "away") if not _kalshi_ticker_identity(m.get("ticker"), sport, identity, s)]
            if len(ok) != 1:
                return _kalshi_ticker_identity(m.get("ticker"), sport, identity, "home") or "ticker names both sides"
            sides.add(ok[0])
        return "" if sides == {"home", "away"} else f"Kalshi event '{ticker}' does not price both sides"

    source = {
        "venue": "kalshi",
        "url": ref["url"],
        "sport": sport,
        "event_id": ticker,
        "series_ticker": event.get("series_ticker", ""),
        "title": event.get("title", ""),
        "market_tickers": [m.get("ticker", "") for m in contracts],
        "status": "active",
    }
    return source, check, ""


def _resolve_espn_game(sport: str, date: str, check) -> tuple[str | None, str]:
    """The ONE ESPN event the source market validates against, from date±1 scoreboards."""
    from datetime import date as _date
    from datetime import timedelta

    mod = _load_sport_module(sport)
    if mod is None:
        return None, f"Could not load module for sport '{sport}'"

    day = _date.fromisoformat(date)
    failures, matches = [], {}
    for offset in (-1, 0, 1):
        when = (day + timedelta(days=offset)).isoformat()
        try:
            board = mod.get_scoreboard(date=when)
        except Exception as exc:
            board = {"status": False, "message": str(exc)}
        if not board.get("status"):
            failures.append(f"{when}: {board.get('message') or 'unknown error'}")
            continue
        for event in (board.get("data") or {}).get("events") or []:
            identity = _game_identity(
                {"competitors": event.get("competitors"), "game_info": {"start_time": event.get("start_time")}}
            )
            # Keyed by ESPN id: the same game shows up on adjacent days.
            if identity and not check(identity):
                raw_id = event.get("id")
                if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0:
                    event_id = str(raw_id)
                elif isinstance(raw_id, str) and raw_id.isascii() and raw_id.isdigit():
                    event_id = raw_id
                else:
                    return None, (
                        f"An ESPN {sport} event on {when} matches this market but has no usable event id "
                        f"({raw_id!r}); cannot confirm which game to compare"
                    )
                matches[event_id] = event

    if len(matches) > 1:
        return None, f"Ambiguous: ESPN {sport} events {', '.join(sorted(matches))} all match this market"
    if failures:
        return (
            None,
            f"ESPN {sport} scoreboard failed ({'; '.join(failures)}); cannot confirm which game this market prices",
        )
    if not matches:
        return None, f"No ESPN {sport} game on or around {date} matches this market's teams and date"
    return next(iter(matches)), ""


@_one_kalshi_budget
@_kalshi_gap_scope
def compare_market_url(request_data: dict) -> dict:
    """Pasted Polymarket, Polymarket US or Kalshi game URL -> compare_odds for the same ESPN game.

    The URL itself is never fetched: only validated identifiers reach the
    fixed-host venue adapters, and the venue's own metadata decides the game.

    UEFA Champions League links (Polymarket ucl-*, Kalshi KXUCLGAME) resolve
    instead to a three-way home/draw/away comparison — see ``_ucl.py``.

    Params:
        url (str): https://polymarket.com/event/<slug>[/<market-slug>],
            https://polymarket.com/sports/ucl/<slug>,
            https://polymarket.us/event/<slug> or
            https://kalshi.com/markets/<series>/<slug>/<event-ticker>.
    """
    params = request_data.get("params", {})
    ref, reason = _parse_market_url(params.get("url"))
    if ref is None:
        return _error(reason)
    if ref["sport"] == _UCL:
        from sports_skills.markets._ucl import compare_ucl_url

        return compare_ucl_url(ref)

    resolve = {
        "polymarket": _resolve_poly_source,
        "polymarket_us": _resolve_poly_us_source,
        "kalshi": _resolve_kalshi_source,
    }[ref["venue"]]
    source, check, reason = resolve(ref)
    if source is None:
        return _error(reason)
    us_event = source.pop("_us_event", None)
    source["match_scope"] = _URL_SCOPE_NOTE

    event_id, reason = _resolve_espn_game(ref["sport"], ref["date"], check)
    if event_id is None:
        return _error(reason, {"source_market": source})
    source["espn_event_id"] = event_id

    compare_params = {"sport": ref["sport"], "event_id": event_id}
    if us_event:
        compare_params["_polymarket_us_event"] = us_event
    result = compare_odds({"params": compare_params})
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    found_key = f"{ref['venue']}_markets"
    source["in_downstream_search"] = None
    if found_key in data:
        if ref["venue"] == "polymarket":
            present = any(str(m.get("market_id")) == str(source["market_id"]) for m in data[found_key] or [])
        elif ref["venue"] == "polymarket_us":
            present = any(m.get("slug") == source["market_slug"] for m in data[found_key] or [])
        else:
            present = any(str(e.get("event_ticker", "")).upper() == source["event_id"] for e in data[found_key] or [])
        source["in_downstream_search"] = present
        if not present:
            data.setdefault("warnings", []).append(
                f"Source {ref['venue']} market {source.get('market_id') or source['event_id']} was not returned by "
                "the comparison's venue search; its price is not in side_prices"
            )
    data["source_market"] = source
    return {**result, "data": data}


def _read_in_part(label: str, result: dict) -> list[str]:
    """Warnings for a read that answered but says it is incomplete (its ``data.warnings``)."""
    data = result.get("data")
    if not isinstance(data, dict):
        return []
    gaps = data.get("warnings") if isinstance(data.get("warnings"), list) else []
    gaps = [g.get("message", g) if isinstance(g, dict) else g for g in gaps]
    # Kalshi says which of its lists failed or were not read to the end, and why.
    if _kalshi_gap(result):
        gaps.append(_kalshi_gap(result))
    return [f"{label} read only in part: {g}" for g in gaps]


class _ReadTally:
    """Which of the reads asked failed and which answered only in part, counted as they happen.

    Counted from each read's own status and ``data.warnings``, never from warning text: an
    upstream message may say anything ("upstream fetch failed") without the read having failed.
    """

    def __init__(self):
        self.asked = self.failed = self.partial = 0

    def failure(self, warnings: list[str], warning: str) -> None:
        self.failed += 1
        warnings.append(warning)

    def answered(self, warnings: list[str], label: str, result: dict) -> None:
        gaps = _read_in_part(label, result)
        if gaps:
            self.partial += 1
            warnings.extend(gaps)

    def all_failed(self) -> bool:
        return bool(self.asked) and self.failed == self.asked

    def note(self) -> str:
        """' Results are incomplete: ...' when some of the reads asked failed or were read in part, else ''."""
        counts = [
            f"{n} of {self.asked} reads {what}"
            for n, what in ((self.failed, "failed"), (self.partial, "answered only in part"))
            if n
        ]
        return f" Results are incomplete: {' and '.join(counts)}." if counts else ""


def _get_meta_sport_markets(sport: str, status: str, limit: int) -> dict:
    """Fan-out aggregator for sports that span multiple leagues + tournaments.

    A single-league lookup (`sport="epl"`) runs one Kalshi sport search and
    one Polymarket sport code. A meta-sport lookup (`sport="football"`) unions:
      - every per-league code in ``META_SPORTS[sport]["leagues"]``
      - every keyword in ``META_SPORTS[sport]["polymarket_keywords"]`` —
        used to surface tournament markets that aren't sport-tagged on the
        Polymarket /sports endpoint (FIFA World Cup futures, qualifiers).

    Polymarket markets are deduplicated by ``id`` (the raw key in
    Polymarket payloads; older code paths also surface it as ``market_id``,
    so both are checked) so the FIFA keyword pass doesn't double-list
    anything already returned by the per-league lookups. Each leaf call is
    capped at ``limit`` and the final union is trimmed to ``limit`` to keep
    the response bounded.
    """
    spec = META_SPORTS[sport]
    warnings: list[str] = []
    kalshi_markets: list = []
    poly_markets: list = []
    seen_poly_ids: set = set()
    tally = _ReadTally()

    for league in spec.get("leagues", []):
        if league in KALSHI_SERIES:
            tally.asked += 1
            try:
                from sports_skills import kalshi

                result = kalshi.search_markets(sport=league, status=status, limit=limit)
                _record_kalshi(result)
                if result.get("status"):
                    tally.answered(warnings, f"Kalshi {league}", result)
                    items = result.get("data", {}).get("markets", []) or []
                    if isinstance(items, list):
                        kalshi_markets.extend(items)
                else:
                    tally.failure(warnings, f"Kalshi {league} fetch failed: {result.get('message', '')}")
            except Exception as exc:
                _record_kalshi(failure=str(exc))
                tally.failure(warnings, f"Kalshi {league} fetch failed: {exc}")

        if league in POLYMARKET_SPORTS:
            tally.asked += 1
            try:
                from sports_skills import polymarket

                result = polymarket.search_markets(
                    sport=POLYMARKET_SPORTS[league],
                    limit=limit,
                )
                if result.get("status"):
                    tally.answered(warnings, f"Polymarket {league}", result)
                    items = result.get("data", {}).get("markets", []) or []
                    if isinstance(items, list):
                        for m in items:
                            mid = m.get("id") or m.get("market_id")
                            if mid and mid not in seen_poly_ids:
                                seen_poly_ids.add(mid)
                                poly_markets.append(m)
                else:
                    tally.failure(warnings, f"Polymarket {league} fetch failed: {result.get('message', '')}")
            except Exception as exc:
                tally.failure(warnings, f"Polymarket {league} fetch failed: {exc}")

    for keyword in spec.get("polymarket_keywords", []):
        tally.asked += 1
        try:
            from sports_skills import polymarket

            result = polymarket.search_markets(query=keyword, limit=limit, lists_only=True)
            if result.get("status"):
                # A keyword search can answer from one of its two reads: say so, do not drop it.
                tally.answered(warnings, f"Polymarket keyword '{keyword}'", result)
                items = result.get("data", {}).get("markets", []) or []
                if isinstance(items, list):
                    for m in items:
                        mid = m.get("id") or m.get("market_id")
                        if mid and mid not in seen_poly_ids:
                            seen_poly_ids.add(mid)
                            poly_markets.append(m)
            else:
                tally.failure(warnings, f"Polymarket keyword '{keyword}' fetch failed: {result.get('message', '')}")
        except Exception as exc:
            tally.failure(warnings, f"Polymarket keyword '{keyword}' fetch failed: {exc}")

    kalshi_markets = kalshi_markets[:limit]
    poly_markets = poly_markets[:limit]
    if tally.all_failed():
        # Every read asked failed: an outage, not "no markets".
        return _error("Every market read failed: " + "; ".join(warnings), {"sport": sport, "warnings": warnings})

    return _success_partial(
        {
            "sport": sport,
            "kalshi": kalshi_markets,
            "polymarket": poly_markets,
            "kalshi_count": len(kalshi_markets),
            "polymarket_count": len(poly_markets),
        },
        warnings,
        f"Found {len(kalshi_markets)} Kalshi + {len(poly_markets)} Polymarket market(s) for {sport}."
        + tally.note(),
    )


@_one_kalshi_budget
@_kalshi_gap_scope
def get_sport_markets(request_data: dict) -> dict:
    """Sports-filtered market listing on Kalshi and Polymarket.

    Params:
        sport (str): Sport key (nba, nfl, etc.). Also accepts meta-sport
            keys like "football" (alias: "soccer") that fan out across
            multiple league codes — see META_SPORTS.
        status (str): Market status filter (default: "open").
        limit (int): Max results per platform (default: 20).
    """
    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").lower()
    status = params.get("status", "open")
    limit = int(params.get("limit", 20))

    if not sport:
        return _error("sport is required")

    # Resolve aliases (e.g. "soccer" → "football") before any lookup.
    sport = META_SPORT_ALIASES.get(sport, sport)

    # Meta-sport: union of per-league lookups + tournament keyword searches.
    if sport in META_SPORTS:
        return _get_meta_sport_markets(sport, status, limit)

    warnings = []
    kalshi_markets = []
    poly_markets = []
    tally = _ReadTally()
    tally.asked = (sport in KALSHI_SERIES) + (sport in POLYMARKET_SPORTS)

    # Kalshi: every series the kalshi module maps for this sport (game
    # winners, spreads, totals, futures), not just the one series here.
    if sport in KALSHI_SERIES:
        try:
            from sports_skills import kalshi

            result = kalshi.search_markets(sport=sport, status=status, limit=limit)
            _record_kalshi(result)
            if result.get("status"):
                tally.answered(warnings, "Kalshi", result)
                kalshi_markets = result.get("data", {}).get("markets", [])
                if not isinstance(kalshi_markets, list):
                    kalshi_markets = []
                kalshi_markets = kalshi_markets[:limit]
            else:
                tally.failure(warnings, f"Kalshi fetch failed: {result.get('message', '')}")
        except Exception as exc:
            _record_kalshi(failure=str(exc))
            tally.failure(warnings, f"Kalshi fetch failed: {exc}")

    # Polymarket: filter by sport code via series_id
    if sport in POLYMARKET_SPORTS:
        try:
            from sports_skills import polymarket

            result = polymarket.search_markets(sport=POLYMARKET_SPORTS[sport], limit=limit)
            if result.get("status"):
                tally.answered(warnings, "Polymarket", result)
                poly_markets = result.get("data", {}).get("markets", [])
                if not isinstance(poly_markets, list):
                    poly_markets = []
            else:
                tally.failure(warnings, f"Polymarket fetch failed: {result.get('message', '')}")
        except Exception as exc:
            tally.failure(warnings, f"Polymarket fetch failed: {exc}")

    if tally.all_failed():
        # Every venue asked failed: an outage, not "no markets".
        return _error("Every market read failed: " + "; ".join(warnings), {"sport": sport, "warnings": warnings})

    return _success_partial(
        {
            "sport": sport,
            "kalshi": kalshi_markets,
            "polymarket": poly_markets,
            "kalshi_count": len(kalshi_markets),
            "polymarket_count": len(poly_markets),
        },
        warnings,
        f"Found {len(kalshi_markets)} Kalshi + {len(poly_markets)} Polymarket market(s) for {sport}."
        + tally.note(),
    )


#: The order of a day's board. Soccer competitions go between the two groups; college basketball fills most days.
_BOARD_LEAGUES = (("nfl", "nba", "nhl", "mlb", "wnba", "cfb"), ("cbb",))
#: Across all sports, a college day with more games than this without a ranked team only counts them.
_BOARD_FEW = 10
#: A game in these states has a score worth showing. "delayed" and "suspended" only once play has begun:
#: ESPN uses them both for a game stopped mid-play and for one that never began.
_BOARD_IN_PLAY = {"live", "in_progress", "halftime", "period_break", "1st_half", "2nd_half"}
_BOARD_STOPPED = {"delayed", "suspended"}
#: Games still to be decided today, kept by ``after`` whatever their start.
_BOARD_UNDECIDED = _BOARD_IN_PLAY | _BOARD_STOPPED
#: ESPN soccer states the football module reads as "not_started", as the board names them.
_BOARD_SOCCER_STOPPED = {"STATUS_DELAYED": "delayed", "STATUS_RAIN_DELAY": "delayed"}
#: Every status the ESPN status map gives; any other is a phase it does not name.
_BOARD_MAPPED = frozenset(ESPN_STATUS_MAP.values())
_DATE_ONLY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _board_start(game: dict) -> datetime | None:
    """The game's start as an aware datetime; None when ESPN gives no usable time ("TBD", blank, a date only)."""
    value = game.get("start_time")
    if not isinstance(value, str) or not value.strip() or _DATE_ONLY.fullmatch(value.strip()):
        return None
    try:
        return _parse_iso_utc(value)
    except (ValueError, TypeError, OverflowError):
        return None


def _espn_note(event: dict | None) -> dict:
    """What ESPN itself sent for one game: each side's score (None when it sent none), whether play began,
    and the ``place`` of a game on neutral ground."""
    scores = {"home": None, "away": None}
    comps = event.get("competitions") if isinstance(event, dict) else None
    comp = comps[0] if isinstance(comps, list) and comps and isinstance(comps[0], dict) else {}
    sides = comp.get("competitors")
    for side in sides if isinstance(sides, list) else []:
        if isinstance(side, dict) and side.get("homeAway") in ("home", "away"):
            scores[side["homeAway"]] = plain_score(side.get("score"))
    note = {"source": "espn", "scores": scores, "started": play_began(event)}
    if comp.get("neutralSite") is True:
        venue = comp.get("venue") or {}
        note["place"] = ", ".join(part for part in (venue.get("fullName"), (venue.get("address") or {}).get("city")) if part)
    return note


def _soccer_games(date: str) -> tuple[list[dict], list[str]]:
    """A day's soccer matches in the shape of `_extract_games`, each filed under its competition."""
    from sports_skills import football
    from sports_skills.football import _connector as football_connector

    notes: list[dict] = []
    token = football_connector.daily_schedule_notes.set(notes)
    try:
        result = football.get_daily_schedule(date=date)
    finally:
        football_connector.daily_schedule_notes.reset(token)
    if not result.get("status"):
        raise RuntimeError(result.get("message") or "schedule unavailable")
    data = result.get("data") or {}
    if data.get("partial") and not data.get("events") and not data.get("competitions_without_a_match"):
        # Not one competition answered: no match day was read at all.
        raise RuntimeError("; ".join(data.get("warnings") or []) or "schedule unavailable")
    events = data.get("events") or []
    if len(notes) != len(events):
        # Nothing says where these matches came from or what they sent: no score is shown.
        notes = [_espn_note(None) for _ in events]
    games = []
    for event, note in zip(events, notes):
        # A match without both teams is refused by the board, with a warning.
        sides = {side.get("qualifier"): side for side in event.get("competitors") or []}
        teams = {
            side: {"name": ((sides.get(side) or {}).get("team") or {}).get("name") or "", "score": (sides.get(side) or {}).get("score")}
            for side in ("home", "away")
        }
        status = event.get("status")
        if note.get("source") == "openfootball":
            # openfootball has a score for a finished match and nothing else.
            note = {**note, "scores": {side: plain_score(teams[side]["score"]) for side in teams}, "started": False}
        elif status == "not_started":
            status = _BOARD_SOCCER_STOPPED.get(note.get("espn_status"), "live" if note.get("espn_state") == "in" else status)
        sport = (event.get("competition") or {}).get("name") or "Soccer"
        games.append({**event, **teams, "status": status, "sport": sport, "_board": note})
    return games, list(data.get("warnings") or [])


def _board_time(start: datetime, zone: ZoneInfo) -> str:
    start = start.astimezone(zone)
    return f"{start:%a %b} {start.day}, {start.strftime('%I:%M %p').lstrip('0')}"


def _not_listed_are(games: list[dict], league: str, zone: ZoneInfo) -> str:
    """What a day's college games that are only counted are, and when they start."""
    starts = sorted(start for start in map(_board_start, games) if start is not None)
    text = "games without a ranked team"
    if starts:
        text += f", starting {' to '.join(dict.fromkeys(_board_time(start, zone) for start in (starts[0], starts[-1])))}"
    if len(starts) < len(games):
        text += f", {len(games) - len(starts)} at a time not set yet"
    return f'{text}. Their names and times: sport="{league}"'


def _board_row(game: dict, soccer: bool, zone: ZoneInfo, warnings: list[str]) -> dict:
    """One line of a day's board: who plays, when, and only what else is known. Gaps go in ``warnings``."""

    def side(team):
        rank = f"No. {team['rank']} " if team.get("rank") else ""
        return f"{rank}{team.get('name', '')}" + (f" ({team['record']})" if team.get("record") else "")

    # Soccer names the home side first.
    first, second = ("home", "away") if soccer else ("away", "home")
    start = _board_start(game)
    if start is not None:
        starts = _board_time(start, zone)
    elif isinstance(game.get("start_time"), str) and _DATE_ONLY.fullmatch(game["start_time"].strip()):
        # A date with no kickoff time is a calendar day, not midnight UTC.
        try:
            day = datetime.fromisoformat(game["start_time"].strip())
            starts = f"{day:%a %b} {day.day}, time not set"
        except ValueError:
            starts = "time not set"
    else:
        starts = "time not set"
    neutral = game.get("neutral_site") is True
    row = {"game": f"{side(game[first])} {'vs' if soccer or neutral else 'at'} {side(game[second])}", "starts": starts}
    if neutral:
        row["neutral_site"] = (game.get("_board") or {}).get("place") or "place not named"
        row["home_team_on_paper"] = game["home"].get("name", "")
    status = game.get("status")
    if status not in ("not_started", "scheduled"):
        row["status"] = status or ""
        note = game.get("_board") or {}
        sent = note.get("scores") or {}
        # A stopped game has a score only once play began; a score ESPN did not send is not a 0.
        if status == "closed" or status in _BOARD_IN_PLAY or (status in _BOARD_STOPPED and note.get("started")):
            names = {s: game[s].get("name", "") for s in (first, second)}
            if not any(sent.get(s) for s in (first, second)):
                row["score"] = "not sent"
            else:
                row["score"] = ", ".join(
                    f"{names[s]} {sent[s]}" if sent.get(s) else f"{names[s]} (no score sent)"
                    for s in (first, second)
                )
            if not all(sent.get(s) for s in (first, second)):
                unsent = " and ".join(names[s] for s in (first, second) if not sent.get(s))
                warnings.append(f"{row['game']}: no score sent for {unsent}")
            shootout = game.get("shootout") or {}
            if status == "closed" and shootout.get("home") is not None and shootout.get("away") is not None:
                row["penalties"] = ", ".join(f"{game[s].get('name', '')} {shootout[s]}" for s in (first, second))
        if status in _BOARD_UNDECIDED and game.get("status_detail"):
            row["clock"] = game["status_detail"]
    if game.get("event_note"):
        row["event"] = game["event_note"]
    if game.get("broadcasts"):
        row["tv"] = game["broadcasts"][:3]
    return row


def _espn_in_play(event: dict | None) -> bool:
    """Whether ESPN says a game is under way: state "in" and not completed."""
    comps = event.get("competitions") if isinstance(event, dict) else None
    comp = comps[0] if isinstance(comps, list) and comps and isinstance(comps[0], dict) else {}
    status = comp.get("status") if isinstance(comp.get("status"), dict) else (event or {}).get("status")
    kind = status.get("type") if isinstance(status, dict) else None
    return isinstance(kind, dict) and kind.get("state") == "in" and kind.get("completed") is False


def _raw_events(pages: list[dict], games: list[dict]) -> list:
    """For each game, the ESPN event it was read from, or None when that is not certain."""
    ids = [str(game.get("event_id") or "").strip() for game in games]
    events = []
    for page in pages:
        rows = page.get("events") if isinstance(page.get("events"), list) else []
        if [str((row or {}).get("id") or "").strip() if isinstance(row, dict) else None for row in rows] == ids:
            return rows  # the page the games were read from, in its order
        events += [row for row in rows if isinstance(row, dict)]
    # Otherwise by id, and only an id ESPN listed once: two games under one id are told apart by nothing.
    by_id = collections.defaultdict(list)
    for row in events:
        by_id[str(row.get("id") or "").strip()].append(row)
    return [by_id[key][0] if len(by_id[key]) == 1 else None for key in ids]


def _board_read(league: str, date: str | None) -> tuple[list[dict], list[str], str]:
    """One league's games, its warnings, and "ok", "partial" or "failed"."""
    pages: list[dict] = []
    token = _espn_base.scoreboard_pages.set(pages)
    try:
        games, problems = _fetch_all_schedules([league], date)
    finally:
        _espn_base.scoreboard_pages.reset(token)
    raw = _raw_events(pages, games)
    for game, event in zip(games, raw):
        if pages:
            game["_board"] = _espn_note(event)
            if game.get("status") not in _BOARD_MAPPED and _espn_in_play(event):
                # A phase the status map does not name, such as a shootout or overtime: ESPN says it is under way.
                game["status"] = "live"
        else:
            # Not read from an ESPN scoreboard page: only the scores it gives, and no sign that play began.
            sides = {side: plain_score((game.get(side) or {}).get("score")) for side in ("home", "away")}
            game["_board"] = {"source": "", "scores": sides, "started": False}
    if not problems:
        return games, problems, "ok"
    return games, problems, "partial" if games or f"Incomplete {league} schedule" in problems else "failed"


def _schedule_board(
    sport: str | None, date: str, after: str | None, zone: ZoneInfo, after_day: str
) -> tuple[dict, list[str], list[str], bool]:
    """ESPN's games of ``date`` by league, one short line each. Across all sports, a big college day lists its ranked teams and counts the rest.

    ``after`` is a time on ``after_day`` in ``zone``. Returns the board, its warnings, the sources not
    read in full, and whether every source failed.
    """
    earliest = datetime.fromisoformat(f"{after_day}T{after}").replace(tzinfo=zone) if after else None
    first, last = ((sport,), ()) if sport else _BOARD_LEAGUES
    labels = list(first + last)
    reads = [functools.partial(_board_read, league, date) for league in labels]
    if not sport:
        labels.append("soccer")
        reads.append(functools.partial(_soccer_games, date))
    by_league: dict[str, list[dict]] = {league: [] for league in first}
    warnings: list[str] = []
    missing: list[str] = []
    failed = 0
    from_openfootball = False
    results = list(zip(labels, _run_parallel(reads)))
    # Soccer was read last and is shown before college basketball.
    order = results[: len(first)] + results[len(first) + len(last) :] + results[len(first) : len(first) + len(last)]
    for label, (result, error) in order:
        if error is not None:
            games, problems, state = [], [f"Failed to fetch {label}: {error}"], "failed"
        elif label == "soccer":
            games, problems = result
            state = "partial" if problems else "ok"
        else:
            games, problems, state = result
        for game in games:
            from_openfootball = from_openfootball or (game.get("_board") or {}).get("source") == "openfootball"
            if not all(isinstance(name, str) and name.strip() for name in ((game.get(s) or {}).get("name") for s in ("home", "away"))):
                problems.append(f"{game.get('name') or 'A ' + label + ' game'} without both teams, left out")
                state = "partial" if state == "ok" else state
                continue
            start = _board_start(game)
            # A game with no usable start time may still be later today: kept.
            if earliest is None or start is None or game.get("status") in _BOARD_UNDECIDED or start >= earliest:
                by_league.setdefault(game["sport"], []).append(game)
        warnings.extend(problems)
        if state != "ok":
            missing.append(f"{label} ({'could not be read' if state == 'failed' else 'incomplete'})")
            failed += state == "failed"

    leagues = []
    for league, games in by_league.items():
        listed = games = sorted(
            games, key=lambda game: (_board_start(game) is None, _board_start(game) or datetime.min.replace(tzinfo=timezone.utc))
        )
        if not sport and league in ("cfb", "cbb"):
            ranked = [g for g in games if g["home"].get("rank") or g["away"].get("rank") or g.get("event_note")]
            if len(games) - len(ranked) > _BOARD_FEW:
                listed = ranked
        if games:
            rows = [_board_row(game, league not in SCOREBOARD_SPORTS, zone, warnings) for game in listed]
            entry = {"league": league, "games": len(games), "listed": rows, "not_listed": len(games) - len(rows)}
            if entry["not_listed"]:
                # Whether the night is over depends on the games not listed too.
                shown = {id(game) for game in listed}
                hidden = [game for game in games if id(game) not in shown]
                entry["not_listed_status"] = dict(collections.Counter(game.get("status") or "unknown" for game in hidden))
                entry["not_listed_are"] = _not_listed_are(hidden, league, zone)
            leagues.append(entry)

    scope = f"ESPN's schedule for {date}, which follows the US Eastern date"
    if from_openfootball:
        # The football module falls back to openfootball when no match was read from ESPN.
        scope += f" (soccer from openfootball's list for {date}, as no soccer match was read from ESPN)"
    later = (
        f", that start at or after {after} {zone.key} on {after_day}, have no start time yet,"
        " or are being played (delayed or suspended included)"
    ) if after else ""  # fmt: skip
    notes = f" Times in {zone.key}."
    if not sport:
        notes += f" Soccer only from the {_soccer_competitions()} competitions this package covers."
    cover = f"every game on {scope}{later}, listed here or not.{notes}"
    if missing:
        # A source that failed or sent part of its list: the counts are a floor, not every game.
        cover = (
            f"only the games read from {scope}{later}.{notes} "
            f"Not read in full, so their counts may be short: {', '.join(missing)}."
        )
    board = {
        "view": "board",
        "date": date,
        "timezone": zone.key,
        "leagues": leagues,
        "count": sum(row["games"] for row in leagues),
        "counts_cover": cover,
    }
    return board, warnings, missing, failed == len(labels)


def _soccer_competitions() -> int:
    from sports_skills.football._connector import LEAGUES

    return sum(1 for league in LEAGUES.values() if league.get("espn"))


def get_sport_schedule(request_data: dict) -> dict:
    """Unified ESPN schedule across one or all sports.

    Params:
        sport (str): Sport key. Omit, or "all", for all sports.
        date (str): Date in YYYY-MM-DD format: ESPN's schedule for that day, which follows the US Eastern date.
            Defaults to today. On the board, until 05:00 Eastern today is the day before, whose late games
            are still being played.
        view (str): "full" (default) or "board": one short line per game, by league. With no sport, or
            "all", the board adds soccer from the competitions the football module covers.
        after (str): Board only. Keep games that start at or after this HH:MM (ASCII digits) on ``date``,
            or without a date on today in ``timezone``; and those being played or without a start time.
        timezone (str): Board only. IANA zone of ``after`` and the start times. Defaults to US Eastern.
            It does not change which ESPN day is read: ``counts_cover`` says what the counts cover.
    """
    params = request_data.get("params", {})
    sport = params.get("sport")
    date = params.get("date")
    view = str(params.get("view") or "full").lower()
    if view not in ("full", "board"):
        return _error(f"Unknown view '{view}'. Use 'full' or 'board'.")
    after = str(params.get("after") or "")
    if view != "board" and (after or params.get("timezone")):
        return _error("'after' and 'timezone' need view='board'.")
    if after and not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", after):
        return _error(f"Invalid 'after' {after!r}. Use HH:MM, such as 16:00.")
    try:
        zone = ZoneInfo(str(params.get("timezone") or "America/New_York"))
        day = datetime.fromisoformat(str(date)).date() if date else None
    except (ValueError, OSError, ZoneInfoNotFoundError):  # "Pacific" is a folder of zones: an OSError
        return _error(f"Invalid date {date!r} or timezone {params.get('timezone')!r}. Use YYYY-MM-DD and a zone such as America/Los_Angeles.")

    if sport and str(sport).lower() != "all":
        sport = str(sport).lower()
        if sport not in SCOREBOARD_SPORTS:
            return _error(
                f"Unknown sport '{sport}'. Available: {', '.join(sorted(SCOREBOARD_SPORTS))}. For soccer, use the "
                "football commands: get_team_schedule for a team, get_daily_schedule for a day."
            )
        sports = [sport]
    else:
        sports = sorted(SCOREBOARD_SPORTS)

    if view == "board":
        if day is None:
            # ESPN files a game by the US Eastern date it starts on and keeps the night's late games on it, so
            # until 05:00 Eastern "today" is the day before: a game still being played is not lost to the next day.
            day = (datetime.now(ZoneInfo("America/New_York")) - timedelta(hours=5)).date()
            after_day = datetime.now(zone).date()
        else:
            after_day = day
        try:
            board, warnings, missing, all_failed = _schedule_board(
                sports[0] if len(sports) == 1 else None, day.isoformat(), after, zone, after_day.isoformat()
            )
        except Exception as exc:  # nothing a source sends may escape as an exception
            logger.warning("Schedule board failed: %s", exc)
            return _error(f"Could not build the schedule board: {exc}")
        gaps = f" Not read in full: {', '.join(missing)}." if missing else ""
        if all_failed:
            board["warnings"] = warnings
            return _error(f"Could not read ESPN's schedule.{gaps}", board)
        return _success_partial(board, warnings, f"Found {board['count']} game(s).{gaps}")

    games, warnings = _fetch_all_schedules(sports, date)

    return _success_partial(
        {
            "games": games,
            "count": len(games),
        },
        warnings,
        f"Found {len(games)} game(s).",
    )


def normalize_price(request_data: dict) -> dict:
    """Convert any source format to common {implied_prob, american, decimal}.

    Params:
        price (float): The price/odds value.
        source (str): Source platform — "polymarket", "novig", "gemini", "kalshi",
            "espn", or "prophetx" (American odds, from public selections when an
            order book is exposed or from the authenticated Affiliate surface).
    """
    params = request_data.get("params", {})

    try:
        price = float(params.get("price", 0))
    except (TypeError, ValueError, OverflowError) as e:
        return _error(f"Invalid price: {e}")
    if isinstance(params.get("price"), bool) or not math.isfinite(price):
        return _error("Invalid price: expected a finite number")

    source = str(params.get("source", "")).lower()
    if source not in ("polymarket", "novig", "gemini", "kalshi", "espn", "prophetx"):
        return _error(
            f"Unknown source '{source}'. Use 'polymarket', 'novig', 'gemini', 'kalshi', 'espn', or 'prophetx'."
        )
    if source == "kalshi" and not 0 <= price <= 100:
        return _error(f"Kalshi prices must be between 0 and 100 cents, got {price}")
    if source in ("novig", "polymarket") and not 0 <= price <= 1:
        return _error(f"{source} prices must be between 0 and 1, got {price}")
    if source == "gemini" and not 0 <= price <= 1:
        return _error(f"Gemini prices are 0-1 probabilities, got {price}")

    result = _normalize_price(price, source)
    return _success(result, f"Normalized {source} price {price}")


def evaluate_market(request_data: dict) -> dict:
    """ESPN reference odds + an executable market ask → fee-aware edge and Kelly.

    The evaluation buys at the ASK plus an explicit fee, for the side named by
    ``outcome``, on a market proven to be this game's full-game winner market.
    Each of those is a refusal point rather than a fallback: a wrong-team
    ticker, a derivative market, an empty book or an unknown fee ends the
    evaluation instead of quietly substituting a different bet — or a free one.

    Params:
        sport (str): Sport key (nba, nfl, etc.).
        event_id (str): ESPN event ID.
        outcome (int): Side to evaluate — 0 = home (default), 1 = away.
        token_id (str): Polymarket CLOB token ID for the chosen side. Verified
            against the validated market; a token naming the other side or
            another game is refused.
        kalshi_ticker (str): Kalshi market ticker for the chosen side.
        fee_per_contract (float): Taker fee in dollars per $1 contract.
            Required for net edge/Kelly. Omit it and the executable ask is
            still reported, but the net numbers are refused rather than
            computed as if trading were free.
    """
    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").lower()
    event_id = params.get("event_id", "")
    token_id = params.get("token_id")
    kalshi_ticker = params.get("kalshi_ticker")

    # An explicit outcome=0 is a decision; an absent one is a default. The
    # response says which, so a caller can tell a chosen home side from a
    # defaulted one.
    outcome_explicit = params.get("outcome") is not None
    try:
        outcome = int(params.get("outcome") or 0)
    except (TypeError, ValueError):
        return _error("outcome must be 0 (home) or 1 (away)")
    if outcome not in (0, 1):
        return _error("outcome must be 0 (home) or 1 (away)")
    side = "home" if outcome == 0 else "away"
    other_side = "away" if side == "home" else "home"

    fee = params.get("fee_per_contract")
    if fee is not None:
        fee = _finite(fee)
        if fee is None:
            return _error("fee_per_contract must be a non-negative number of dollars per $1 contract")

    if not sport:
        return _error("sport is required")
    if not event_id:
        return _error("event_id is required")
    if sport not in SCOREBOARD_SPORTS:
        return _error(f"Unknown sport '{sport}'. Available: {', '.join(sorted(SCOREBOARD_SPORTS))}")

    # Fetch ESPN game summary for odds
    mod = _load_sport_module(sport)
    if mod is None:
        return _error(f"Could not load module for sport '{sport}'")

    try:
        summary = mod.get_game_summary(event_id=event_id)
    except Exception as exc:
        return _error(f"Failed to fetch game summary: {exc}")

    if not summary.get("status"):
        return _error(f"ESPN returned error: {summary.get('message', 'unknown')}")

    summary_data = summary.get("data", {})

    book = _normalized_espn_odds(summary_data)
    if book is None:
        return _error("ESPN odds not available for this event")

    identity = _game_identity(summary_data)
    if identity is None:
        return _error(f"Could not determine home/away teams from the ESPN summary for {sport} event {event_id}")

    # Team pair alone does not identify a game: the same two teams meet again.
    # Without a date there is no evidence that ties a dated contract to THIS
    # event, and a warning attached to a number the caller can act on is not a
    # refusal — so the evaluation ends here.
    if not identity["dates"]:
        return _error(_NO_DATE_REASON)

    warnings: list[str] = []

    # --- Resolve the contract being evaluated -------------------------------
    sources: dict[str, dict] = {}
    market = None

    if kalshi_ticker:
        reason = _kalshi_ticker_identity(kalshi_ticker, sport, identity, side)
        if reason:
            return _error(reason)
        market = {"venue": "kalshi", "identifier": str(kalshi_ticker).strip().upper()}
        sources["kalshi"] = {"outcome": "ok", "detail": "explicit ticker validated against this game"}
    else:
        report: dict = {"outcome": "empty", "detail": ""}
        candidate, reason, refuse = _find_poly_game_market(sport, identity, side, report)
        sources["polymarket"] = report
        if refuse:
            return _error(reason)
        if candidate is not None:
            chosen = _poly_side_outcome(candidate, identity, side)
            chosen_token = str((chosen or {}).get("token_id") or "")
            if token_id and str(token_id) != chosen_token:
                opposite = _poly_side_outcome(candidate, identity, other_side) or {}
                if str(token_id) == str(opposite.get("token_id") or ""):
                    return _error(
                        f"token_id {token_id} is the {other_side} side of "
                        f"'{candidate.get('slug') or candidate.get('title')}', but outcome={outcome} "
                        f"selects the {side} team ({identity[side]['name']})"
                    )
                return _error(
                    f"token_id {token_id} is not an outcome of the validated full-game moneyline "
                    f"'{candidate.get('slug') or candidate.get('title')}' for "
                    f"{identity['away']['name']} @ {identity['home']['name']}"
                )
            if not chosen_token:
                return _error(
                    f"Polymarket '{candidate.get('slug') or candidate.get('title')}' carries no CLOB token "
                    f"for {identity[side]['name']}"
                )
            market = {
                "venue": "polymarket",
                "identifier": chosen_token,
                "title": candidate.get("title", ""),
                "slug": candidate.get("slug", ""),
            }
        elif token_id:
            # The caller named a token but nothing validated — never price it
            # blind against this game's odds.
            return _error(reason or f"Could not verify token_id {token_id} against this game")

    # --- Executable price ---------------------------------------------------
    if market is not None:
        top, reason = _executable_ask(market["venue"], market["identifier"])
        if top is None:
            return _error(reason)
        market.update({"ask": top["ask"], "depth": top["depth"], "source": top["source"]})

    # --- Fee-aware evaluation ----------------------------------------------
    evaluation = None
    effective_cost = None
    failed = False

    if market is None:
        message = (
            f"No prediction market resolved for {identity['away']['name']} @ "
            f"{identity['home']['name']}; nothing to evaluate."
        )
        fee_note = "no market to price"
    elif fee is None:
        message = (
            f"Executable ask {market['ask']} on {market['venue']} for {identity[side]['name']}. "
            "Pass fee_per_contract (dollars per $1 contract) for a net edge and Kelly — "
            "refusing to price this trade as if it were free."
        )
        fee_note = "unknown: caller supplied no fee_per_contract, so net edge and Kelly are refused"
    else:
        effective_cost = round(market["ask"] + fee, 6)
        if not 0 < effective_cost < 1:
            failed = True
            message = (
                f"Effective cost {effective_cost} (ask {market['ask']} + fee {fee}) is not a tradable "
                "price; refusing to evaluate."
            )
            effective_cost = None
            fee_note = "explicit caller fee, applied additively to the ask"
        else:
            from sports_skills.betting._calcs import evaluate_bet

            eval_result = evaluate_bet(
                {
                    "params": {
                        # book_odds is ordered [home, away]; `outcome` indexes
                        # the same sides, so the de-vigged fair probability and
                        # the executable cost describe one proposition.
                        "book_odds": f"{book['home_odds']},{book['away_odds']}",
                        "market_prob": effective_cost,
                        "book_format": "american",
                        "outcome": outcome,
                    }
                }
            )
            if not eval_result.get("status"):
                failed = True
                message = eval_result.get("message", "Evaluation failed")
            else:
                evaluation = eval_result["data"]
                message = eval_result.get("message", "")
            fee_note = "explicit caller fee, applied additively to the ask"

    data = {
        "sport": sport,
        "event_id": event_id,
        "start_time": identity["start"],
        "home_team": identity["home"]["name"],
        "away_team": identity["away"]["name"],
        "outcome": outcome,
        "outcome_explicit": outcome_explicit,
        "side": side,
        "team": identity[side]["name"],
        "espn_odds": {
            "home": book["home_odds"],
            "away": book["away_odds"],
            "provider": book["provider"],
            "line": book["line"],
            "captured_at": book["captured_at"],
        },
        "market": market,
        "fee": {"known": fee is not None, "per_contract": fee, "note": fee_note},
        # market_prob is the executable cost the evaluation actually used:
        # ask + fee, never a midpoint or a last trade.
        "effective_cost": effective_cost,
        "market_prob": effective_cost,
        "market_source": market["venue"] if market else None,
        "evaluation": evaluation,
        "sources": sources,
    }
    if warnings:
        data["warnings"] = warnings

    if failed:
        return _error(message, data)
    return _success(data, message)


# ============================================================
# 2D-bis. Slate scans: EV, arbitrage, large trades
# ============================================================

# Same guardrail the forecast skills carry (skills/world-cup/SKILL.md).
_SCAN_DISCLAIMER = "Sports intelligence only, not betting, trading, financial or investment advice."
_SETTLEMENT_UNVERIFIED = (
    "Settlement equivalence across venues is not verified: no current feed proves these contracts "
    "settle this game identically (ties, postponement, overtime, voids), which is why compare_odds "
    "leaves arbitrage_check null. Both legs can lose."
)
# Published taker fees, used when the caller passes no fee_per_contract. Read 2026-12-13.
# Kalshi: "fees = round up(M x 0.07 x C x P x (1-P))", rounded up to a centicent, "Last updated
# and effective: July 7, 2026", https://kalshi.com/docs/kalshi-fee-schedule.pdf. M and the
# fee type come live from GET /series/{ticker} (fee_multiplier, fee_type).
_KALSHI_TAKER_RATE = 0.07
# Polymarket: "fee = C x feeRate x p x (1 - p)", Sports taker feeRate 0.05, rounded to 5
# decimals, https://docs.polymarket.com/trading/fees.
_POLY_SPORTS_TAKER_RATE = 0.05
_FEE_SOURCES = {
    "kalshi": "Kalshi fee schedule effective 2026-07-07 (0.07 x P x (1-P) x series fee_multiplier)",
    "polymarket": "Polymarket Sports taker fee (0.05 x p x (1-p)), docs.polymarket.com/trading/fees",
}
# Order books are served from each venue module's cache (Kalshi 15 s, Polymarket CLOB 30 s).
# A Polymarket book carries its own timestamp; a Kalshi book does not, so its fetched_at is the
# read time and the book can be up to this much older.
_BOOK_CACHE_SECONDS = {"kalshi": 15, "polymarket": 30}
# One percentage point of fair probability, after fees: smaller gaps sit inside quote noise
# (a one-tick move is 0.01) and the uncertainty of a de-vigged sportsbook line.
SCAN_EV_DEFAULT_MIN_EDGE = 0.01
LONGSHOT_FAIR_PROB = 0.10
# Two venues that both sell a side this far under the bookmaker's fair chance moved together on news, such as a star
# ruled out. The bookmaker's line follows minutes later, so what looks like value is a line that is out of date.
LINE_BEHIND_GAP = 0.04
# ESPN statuses (_espn_base.ESPN_STATUS_MAP) of a game scheduled or under way. Postponed,
# suspended, cancelled and delayed games may never be played as scheduled, and venues can void
# or settle them differently, so scan_arbitrage leaves them out.
_ARB_STATUSES = {"not_started", "live", "halftime", "period_break", "1st_half", "2nd_half"}
SMART_MONEY_DEFAULT_MIN_USD = 1000.0
# Kalshi has no size filter: read the most recent pages per contract (1000 trades each).
_KALSHI_TRADE_PAGES = 3
_POLY_TRADE_LIMIT = 1000
# Parallel 1000-row trade pages trip Kalshi's 429; one contract at a time stays under it.
_KALSHI_TRADES_LOCK = threading.Lock()


def _scan_error(message: str) -> dict:
    """An error that still carries the scans' not-advice disclaimer."""
    return _error(message, {"disclaimer": _SCAN_DISCLAIMER})


def _utc_now() -> datetime:
    return datetime.now(ZoneInfo("UTC"))


def _game_contracts(sport: str, identity: dict) -> tuple[dict, list[str]]:
    """This game's identity-checked full-game winner contracts, per venue.

    Kalshi: exactly one ticker per side that passes `_kalshi_ticker_identity`.
    Polymarket: the single moneyline `_find_poly_game_market` validates. A venue
    with no candidate is simply absent; an ambiguous or failed one also says why.
    """
    contracts, notes = _kalshi_game_contract(sport, identity)
    polymarket, poly_notes = _poly_game_contract(sport, identity)
    return {**contracts, **polymarket}, notes + poly_notes


def _kalshi_game_contract(sport: str, identity: dict, answer: dict | None = None) -> tuple[dict, list[str]]:
    """``({"kalshi": ...} or {}, notes)``: the game's one Kalshi ticker per side, or why there is none."""
    contracts: dict = {}
    notes: list[str] = []
    if sport in _COLLEGE:
        if answer is None:
            answer = _college_answer(sport, identity)
        notes.extend(answer["refused"].values())
        if answer["error"]:
            notes.append(f"Kalshi search failed: {answer['error']}")
        priced = _college_contracts(answer)
        if priced and all(_market_open(priced[side], priced["event"]) for side in ("home", "away")):
            contracts["kalshi"] = {
                "home": priced["home"]["ticker"],
                "away": priced["away"]["ticker"],
                "event_ticker": priced["event"]["event_ticker"],
            }
        return contracts, notes

    report: dict = {}
    sides: dict[str, dict[str, str]] = {"home": {}, "away": {}}
    # The board's guard: this fixture's venue day, orientation and, where the day
    # can hold two meetings (MLB, a doubleheader, a rematch), its exact start.
    listed = _search_kalshi_game(identity, sport, report=report)
    confirmed = _on_the_venue_day(listed, identity)
    series = f"{_kalshi_game_series(sport) or ''}-"
    refused = [
        str(event.get("event_ticker"))
        for event in listed
        if str(event.get("event_ticker") or "").startswith(series) and event not in confirmed
    ]
    if refused and not confirmed:
        notes.append(
            f"Kalshi: no confirmed market for this game; {', '.join(refused)} does not match its "
            "venue day, start time or home/away order"
        )
    for event in confirmed:
        parent = str(event.get("event_ticker") or "").strip().upper()
        for market in _unique_dashboard_rows(event.get("markets") or []):
            if ("status" in market or "status" in event) and not _market_open(market, event):
                continue
            ticker = str(market.get("ticker") or "").strip().upper()
            if not ticker.startswith(parent + "-"):
                continue
            for side in sides:
                if not _kalshi_ticker_identity(ticker, sport, identity, side):
                    sides[side][ticker] = str(event.get("event_ticker") or "")
    if report.get("transport") == "error":
        notes.append(f"Kalshi search failed: {report.get('detail', '')}")
    elif all(len(found) == 1 for found in sides.values()):
        (home, event_ticker), (away, _) = next(iter(sides["home"].items())), next(iter(sides["away"].items()))
        contracts["kalshi"] = {"home": home, "away": away, "event_ticker": event_ticker}
    elif any(len(found) > 1 for found in sides.values()):
        tickers = ", ".join(t for found in sides.values() for t in found)
        notes.append(f"Kalshi: ambiguous full-game candidates {tickers}; refusing to pick one")
    elif sides["home"] or sides["away"]:
        notes.append("Kalshi: only one side of the game validated; half a market is skipped")
    if "kalshi" not in contracts and report.get("incomplete"):
        # Only a game left without its market: one that has it was not skipped for the gap.
        notes.append(f"Kalshi search read a listing only in part: {report['incomplete']}")
    return contracts, notes


def _poly_game_contract(sport: str, identity: dict) -> tuple[dict, list[str]]:
    """``({"polymarket": ...} or {}, notes)``: the one Polymarket moneyline for the game, or why there is none."""
    contracts: dict = {}
    notes: list[str] = []
    sides = ("home", "away")
    poly_report: dict = {}
    market, reason, refuse = _find_poly_game_market(sport, identity, "home", poly_report)
    if market is not None:
        tokens = {side: str((_poly_side_outcome(market, identity, side) or {}).get("token_id") or "") for side in sides}
        if all(tokens.values()):
            contracts["polymarket"] = {
                **tokens,
                "market_id": str(market.get("market_id") or ""),
                "slug": market.get("slug", ""),
            }
        else:
            notes.append(f"Polymarket '{market.get('slug')}' carries no CLOB token for one side")
    elif refuse or poly_report.get("outcome") == "error":
        notes.append(f"Polymarket: {reason}")
    return contracts, notes


def _games_of(query: str, games: list[dict], sport: str = "") -> list[dict]:
    """The games of the team a fan names ("Pacers", "IND"); by its last word ("Indy Pacers") when none has them all.

    When the last word is all that matched but every word asked names one club of the
    league ("the Red Sox", "Chicago White Sox"), only that club's games are kept: Boston
    is not the White Sox because both are "Sox". Every club asked by its nickname must be
    a side ("Thunder vs Lakers" is no game unless they play each other). A side of "vs",
    "v", "at" or "@" that names a team rules out the games that team is not in ("Boston vs
    Lakers"), and two sides cannot name the same team ("Boston vs Celtics").
    """
    from sports_skills.kalshi._connector import KALSHI_TEAMS

    words = _normalize_name(query).split()

    def named(team, asked):
        name = _normalize_name(team.get("name") or "").split()
        return asked == [_normalize_name(team.get("abbreviation") or "")] or set(asked) <= set(name)

    def of(asked):
        return [game for game in games if any(named(game.get(side) or {}, asked) for side in ("home", "away"))]

    found = of(words)
    if found:
        return found
    found = of(words[-1:])

    def club_of(team, nicknames):
        return any(f" {_normalize_name(nick)} " in f" {_normalize_name(team.get('name') or '')} " for nick in nicknames)

    table = KALSHI_TEAMS.get(sport, {})
    # Read the "vs" before punctuation goes: "A&T" is not "at".
    pair = query.lower().replace("@", " at ").split()
    cut = [n for n, word in enumerate(pair) if word.rstrip(".") in ("vs", "v", "at")]
    if len(cut) == 1:
        sides = [" ".join(half) for half in (pair[: cut[0]], pair[cut[0] + 1 :])]
        # "Duke's" is Duke and "LA's" is LA; "Saint Mary's" still names a school spelled with it.
        spelled = [_normalize_name(side).split() for side in sides]
        plain = [_normalize_name(re.sub(r"['\u2019]s\b", "", side)).split() for side in sides]
        spelled, plain = ([h[1:] if h[:1] == ["the"] else h for h in hs] for hs in (spelled, plain))
        teams = [game.get(key) or {} for game in games for key in ("home", "away")]

        def clubs_in(half):
            asked = f" {' '.join(half)} "
            return [
                ns
                for city, ns in table.items()
                if set(half) <= set(_normalize_name(" ".join((city, *ns))).split())
                or any(f" {_normalize_name(n)} " in asked for n in ns)
            ]

        def sure(team, half):
            # A half names a team only as a whole ("Boston", "BOS", "Celtics"); "Philly" or "LA" names none.
            name = _normalize_name(team.get("name") or "").split()
            codes = [team.get("abbreviation") or "", _kalshi_team_code(sport, {"abbreviation": "", **team})]
            return half in [name] + [[_normalize_name(c)] for c in codes] or any(club_of(team, ns) for ns in clubs_in(half))

        def strict(team, half):
            # A school is also named by some of its words ("Miami" of "Miami (OH) RedHawks"), and
            # by ESPN's short name ("UMass" of Massachusetts, not of UMass Lowell).
            return (
                sure(team, half)
                or half == _normalize_name(team.get("short_name") or "").split()
                or (not table and set(half) <= set(_normalize_name(team.get("name") or "").split()))
            )

        def exact(names, n):
            # A half is a name only when it is the whole of it: "St. Mary's" is not Mount St.
            # Mary's, "Connecticut" is not Central Connecticut. The spelling with "'s" counts
            # only for a name that has one ("Saint Mary's"), so "Duke's" is not the Dukes.
            return any(
                plain[n] == _normalize_name(text).split()
                or (spelled[n] != plain[n] and re.search(r"['\u2019]", text) and spelled[n] == _normalize_name(text).split())
                for text in names
                if text
            )

        def own_names(team):
            codes = [team.get("abbreviation") or "", _kalshi_team_code(sport, {"abbreviation": "", **team})]
            # In a league of clubs the city is read from the club table below, which knows
            # that ESPN's "LA" is no one club.
            school = [] if table else [team.get("location") or "", team.get("mascot") or ""]
            return [team.get("name") or "", team.get("short_name") or "", *codes, *school]

        def club_names(city, ns):
            city = " ".join(city.split()[:-1]) if len(city.split()) > 1 and len(city.split()[-1]) <= 2 else city
            return [city, *ns, *(f"{city} {n}" for n in ns)]

        def says(n, team):
            # The half is one of this team's names, or holds its club's whole nickname ("BOS Celtics").
            asked = f" {' '.join(plain[n])} "
            return exact(own_names(team), n) or any(
                club_of(team, ns) and (exact(club_names(city, ns), n) or any(f" {_normalize_name(x)} " in asked for x in ns))
                for city, ns in table.items()
            )

        def saint(team, n):
            # "St. Mary's" is Saint Mary's too, where the short name of another school is "St Mary's".
            asked, name = (re.sub(r"\bst\b", "saint", t) for t in (" ".join(spelled[n]), _normalize_name(team.get("location") or "")))
            return not table and asked.startswith("saint ") and asked == name

        def names_a_club(n):
            return any(exact(club_names(city, ns), n) for city, ns in table.items())

        def a_code(n):
            # Schools share codes and short words ("USC", "OSU", "MSU", "Jax"); a school's
            # code is a word of four letters at most. In college such a half names no one school.
            return sport in _COLLEGE and len(plain[n]) == 1 and len(plain[n][0]) <= 4

        # Only a half that is a team's name rules games out; any other half leaves the games found.
        naming = [bool(plain[n]) and not a_code(n) and (names_a_club(n) or any(says(n, team) for team in teams)) for n in range(2)]

        def keep(game):
            ends = [game.get(key) or {} for key in ("home", "away")]
            for n in range(2):
                # A half that names a team not in this game rules the game out ("Boston vs Lakers").
                if naming[n] and not any(says(n, t) or strict(t, plain[n]) or saint(t, n) for t in ends):
                    return False
            hit = [{k for k, t in enumerate(ends) if naming[n] and sure(t, plain[n])} for n in range(2)]
            # Two halves naming teams must name both sides ("Boston vs Celtics" is no game).
            # A side of every game left is named by the last word asked.
            return not (hit[0] and hit[1] and len(hit[0] | hit[1]) == 1)

        found = [game for game in found if keep(game)]
    # The clubs asked by nickname ("CHW White Sox", "Thunder vs Lakers"); else the one
    # club every word asked belongs to ("the Red Sox", "BOS Red Sox").
    asked = f" {' '.join(words)} "
    clubs = [nicknames for nicknames in table.values() if any(f" {_normalize_name(n)} " in asked for n in nicknames)]
    if not clubs:
        rest = set(words[1:] if words[:1] == ["the"] else words)
        for city, nicknames in table.items():
            codes = {
                _normalize_name(team.get("abbreviation") or "")
                for game in games
                for team in (game.get("home") or {}, game.get("away") or {})
                if club_of(team, nicknames)
            }
            if rest and rest <= set(_normalize_name(" ".join((city, *nicknames))).split()) | codes:
                clubs.append(nicknames)
        if len(clubs) != 1:
            return found
    return [
        game
        for game in found
        if all(any(club_of(game.get(side) or {}, nicknames) for side in ("home", "away")) for nicknames in clubs)
    ]


def _slate_contracts(
    params: dict, finished: list[dict] | None = None
) -> tuple[dict | None, list[dict], list[str], list[dict]]:
    """Validate sport/date, fetch the slate, resolve each game's contracts in parallel.

    Returns ``(error, games, warnings, skipped)``; each game carries ``identity``,
    ``contracts`` and ``notes``. A schedule that could not be read is an error, not
    an empty slate. Games already over are left out, and added to ``finished``.
    """
    sport = str(params.get("sport") or "").lower()
    if not sport:
        return _scan_error("sport is required"), [], [], []
    if sport not in SCOREBOARD_SPORTS:
        return _scan_error(f"Unknown sport '{sport}'. Available: {', '.join(sorted(SCOREBOARD_SPORTS))}"), [], [], []

    warnings: list[str] = []
    games = _fetch_schedule(sport, params.get("date") or None, warnings)
    failed = [w for w in warnings if w.startswith((f"Failed to fetch {sport}:", "Could not load module"))]
    query = str(params.get("query") or "").strip()
    if failed:
        asked = f"whether {query} play on this date is unknown" if query else "no game was scanned"
        return _scan_error(f"The {sport} schedule could not be read ({'; '.join(failed)}), so {asked}"), [], [], []
    slate, skipped, seen = [], [], set()
    # The board's slate flags: a rematch or a doubleheader on one venue day needs the exact start.
    meetings, starts = Counter(), Counter()
    for game in games:
        if game.get("event_id") and game["event_id"] in seen:
            continue  # a row ESPN lists twice is still one game
        seen.add(game.get("event_id"))
        identity = _scheduled_game_identity(game)
        if identity:
            key = (identity["venue_date"], identity["away"]["abbreviation"], identity["home"]["abbreviation"])
            meetings[key] += 1
            starts[key, identity["start_utc"]] += 1
            identity.update(sport=sport, meeting=key)
        if identity is None or not identity["dates"]:
            skipped.append({"event_id": game.get("event_id"), "reason": _NO_DATE_REASON})
            continue
        slate.append({**game, "identity": identity})
    for game in slate:
        identity = game["identity"]
        identity["repeat_matchup"] = meetings[identity["meeting"]] > 1
        identity["ambiguous_start"] = starts[identity["meeting"], identity["start_utc"]] > 1
    # Which game a Kalshi contract belongs to is decided on the whole slate, finished games
    # included; the query only picks which of those games are shown.
    days = _college_slate_days(games, params.get("date") or None, {sport} if warnings else set())
    answers = [
        _college_slate_answer(days, sport, game, game["identity"]) if sport in _COLLEGE else None for game in slate
    ]
    over = [game for game in slate if game.get("status") in ("closed", "final", "post")]
    if finished is not None:
        finished.extend(_games_of(query, over, sport) if query else over)
    open_games = [game for game in slate if game.get("status") not in ("closed", "final", "post")]
    answer_of = {id(game): answer for game, answer in zip(slate, answers)}
    resolved = _run_parallel(
        [functools.partial(_kalshi_game_contract, sport, game["identity"], answer_of[id(game)]) for game in open_games]
    )
    for game, (result, exc) in zip(open_games, resolved):
        if exc is not None:
            game["contracts"], game["notes"] = {}, [f"market lookup failed: {exc}"]
        else:
            game["contracts"], game["notes"] = result
    claimed = defaultdict(set)
    for game in open_games:
        for side, ticker in (game["contracts"].get("kalshi") or {}).items():
            if side != "event_ticker":
                claimed[ticker].add(game.get("event_id") or id(game))
    left_without: dict[str, list[str]] = {}  # one warning per listing, naming every game left without it
    for game in open_games:
        kalshi = game["contracts"].get("kalshi") or {}
        if any(len(claimed[kalshi.get(side)]) > 1 for side in ("home", "away")):
            del game["contracts"]["kalshi"]
            game["notes"].append("Kalshi listing matched more than one game; this game is left without it")
            listing = kalshi.get("event_ticker") or str(kalshi.get("home")).rsplit("-", 1)[0]
            if _matchup(game) not in left_without.setdefault(listing, []):
                left_without[listing].append(_matchup(game))
    for listing, names in left_without.items():
        warnings.append(f"Kalshi listing {listing} matched more than one game; not used for {', '.join(map(repr, names))}")

    query = str(params.get("query") or "").strip()
    planned = _games_of(query, open_games, sport) if query else open_games
    resolved = _run_parallel([functools.partial(_poly_game_contract, sport, game["identity"]) for game in planned])
    for game, (result, exc) in zip(planned, resolved):
        if exc is not None:
            game["notes"].append(f"market lookup failed: {exc}")
        else:
            game["contracts"].update(result[0])
            game["notes"].extend(result[1])
    warned: set[str] = set()
    for game in planned:
        refused = [n for n in game["notes"] if n.startswith("Kalshi listing K")]
        _listing_warnings(warnings, refused, warned)
        failed = [n for n in game["notes"] if n.startswith("Kalshi search failed") and sport in _COLLEGE]
        warnings.extend(note for note in failed if note not in warnings)
    return None, planned, warnings, skipped


def _matchup(game: dict) -> str:
    identity = game["identity"]
    return f"{identity['away']['name']} {'vs' if identity.get('neutral') else '@'} {identity['home']['name']}"


def _scan_fee(params: dict) -> tuple[float | None, dict | None]:
    fee = params.get("fee_per_contract")
    if fee is None:
        return None, None
    fee = _finite(fee)
    if fee is None:
        return None, _scan_error("fee_per_contract must be a non-negative number of dollars per $1 contract")
    return fee, None


def _read_time(stamp: float | None) -> str:
    """A book's read time as ISO UTC; now, if it was never stamped."""
    when = datetime.fromtimestamp(stamp, ZoneInfo("UTC")) if stamp is not None else _utc_now()
    return when.isoformat(timespec="seconds")


def _slate_asks(games: list[dict], warnings: list[str] | None = None) -> dict[str, list[dict]]:
    """Executable top-of-book ask for every resolved contract, keyed by event_id.

    A book that could not be read is a warning as well as a note, so the scan
    built without it is not cached as if that contract had no price.
    """
    plan = [
        (game, venue, side, ids[side])
        for game in games
        for venue, ids in game["contracts"].items()
        for side in ("home", "away")
    ]
    from sports_skills.kalshi import _connector as kalshi
    from sports_skills.polymarket import _connector as polymarket

    # When each book was read: a batch answered 16 s before the last one is 16 s old.
    read_at: dict[tuple[str, str], float] = {}

    def together(venue, read):
        stamps: dict[str, float] = {}
        books = read([ident for _g, listed, _s, ident in plan if listed == venue], read_at=stamps)
        read_at.update({(venue, ident): stamp for ident, stamp in stamps.items()})
        return books

    (kalshi_books, _), (polymarket_books, _) = _run_parallel(
        [
            functools.partial(together, "kalshi", kalshi.market_orderbooks),
            functools.partial(together, "polymarket", polymarket.market_orderbooks),
        ]
    )

    def top_ask(venue, ident):
        if venue == "kalshi" and ident in (kalshi_books or {}):
            return _kalshi_yes_ask(kalshi_books[ident])
        if venue == "polymarket" and ident in (polymarket_books or {}):
            return _polymarket_ask(ident, polymarket_books[ident])
        outcome = _executable_ask(venue, ident)
        read_at[venue, ident] = time.time()
        return outcome

    results = _run_parallel([functools.partial(top_ask, venue, ident) for _g, venue, _s, ident in plan])
    quotes: dict[str, list[dict]] = {}
    for (game, venue, side, ident), (outcome, exc) in zip(plan, results):
        top, reason = outcome if exc is None else (None, f"{venue} order book fetch failed: {exc}")
        if top is None:
            game["notes"].append(reason)
            if warnings is not None and "order book fetch failed" in reason:
                warnings.append(f"{_matchup(game)}: {reason}")
            continue
        quotes.setdefault(game["event_id"], []).append(
            {
                "venue": venue,
                "side": side,
                "team": game["identity"][side]["name"],
                "identifier": ident,
                "ask": top["ask"],
                "depth": top["depth"],
                "fetched_at": top.get("book_time") or _read_time(read_at.get((venue, ident))),
                "time_source": "venue book timestamp" if top.get("book_time") else "read time",
            }
        )
        if venue == "polymarket":
            # Its identifier is one side's token: the market's own id and page name are what a link needs.
            quotes[game["event_id"]][-1].update({k: v for k in ("market_id", "slug") if (v := game["contracts"][venue].get(k))})
    for side_quotes in quotes.values():
        asks = {quote["side"]: quote["ask"] for quote in side_quotes if quote["venue"] == "polymarket"}
        for quote in side_quotes:
            if quote["venue"] == "polymarket" and len(asks) == 2:
                quote["other_ask"] = asks["away" if quote["side"] == "home" else "home"]
    return quotes


def _kalshi_fee_multiplier(sport: str) -> tuple[float | None, str]:
    """The live fee multiplier of the sport's Kalshi game series, or (None, why not)."""
    from sports_skills import kalshi

    series = _kalshi_game_series(sport) or ""
    try:
        result = kalshi.get_series(series_ticker=series)
    except Exception as exc:
        result = {"status": False, "message": str(exc)}
    data = (result.get("data") or {}) if result.get("status") else {}
    fee_type = data.get("fee_type")
    multiplier = _finite(data.get("fee_multiplier"))
    if not str(fee_type or "").startswith("quadratic") or multiplier is None:
        detail = result.get("message") or f"fee_type={fee_type!r}"
        return None, f"Kalshi left out of this scan: the {series} taker fee could not be verified ({detail})"
    return multiplier, ""


def _taker_fee(venue: str, ask: float, kalshi_multiplier: float | None) -> float:
    """One contract's published taker fee at this ask."""
    if venue == "kalshi":
        model = kalshi_multiplier * _KALSHI_TAKER_RATE * ask * (1 - ask)
        return math.ceil(round(model * 10000, 6)) / 10000
    return round(_POLY_SPORTS_TAKER_RATE * ask * (1 - ask), 5)


def _price_fees(sport: str, quotes: dict[str, list[dict]], caller_fee: float | None, warnings: list[str]) -> None:
    """Attach each quote's fee and cost; drop a venue whose published fee cannot be verified."""
    multiplier = None
    if caller_fee is None and any(q["venue"] == "kalshi" for qs in quotes.values() for q in qs):
        multiplier, reason = _kalshi_fee_multiplier(sport)
        if multiplier is None:
            warnings.append(reason)
    for event_id, side_quotes in quotes.items():
        kept = []
        for quote in side_quotes:
            if caller_fee is not None:
                fee, source = caller_fee, "caller fee_per_contract"
            elif quote["venue"] == "kalshi" and multiplier is None:
                continue
            else:
                fee, source = _taker_fee(quote["venue"], quote["ask"], multiplier), _FEE_SOURCES[quote["venue"]]
            quote.update(fee_per_contract=fee, fee_source=source, cost=round(quote["ask"] + fee, 6))
            kept.append(quote)
        quotes[event_id] = kept


def _skipped_view(games: list[dict], skipped: list[dict]) -> list[dict]:
    return skipped + [
        {"event_id": game["event_id"], "matchup": _matchup(game), "reason": "; ".join(game["notes"])}
        for game in games
        if game["notes"]
    ]


def _with_quote_ages(result: dict) -> dict:
    """Quote ages as of now. A cached answer is reused for up to a minute, so ages cannot be stored in it."""
    data = result.get("data")
    if not isinstance(data, dict) or not (data.get("opportunities") or data.get("closest")):
        return result
    result = copy.deepcopy(result)
    now = _utc_now()
    for row in result["data"]["opportunities"] + result["data"].get("closest", []):
        quotes = row.get("legs") or [row]
        oldest = min(datetime.fromisoformat(quote["fetched_at"]) for quote in quotes)
        row["quote_age_seconds"] = max(0, int((now - oldest).total_seconds()))
    return result


@_one_kalshi_budget
@_kalshi_gap_scope
def scan_ev(request_data: dict) -> dict:
    """Executable asks below ESPN's de-vigged line, with quote ages as of this call."""
    params = dict(request_data.get("params", {}))
    if params.get("min_edge") == SCAN_EV_DEFAULT_MIN_EDGE:
        del params["min_edge"]  # the shared cache holds scans with the default minimum
    if str(params.get("sport") or "").lower() == "all":
        return _with_quote_ages(_scan_ev_all(params))
    return _with_quote_ages(_scan_ev({"params": params}))


#: A game being played, or in a break of its play.
_STARTED = frozenset({"live", "halftime", "period_break", "1st_half", "2nd_half"})


def _scan_message(found: int, min_edge: float, games: int, started: int, over: int, left: int) -> str:
    """What the scan found, and which games it could not price because they are on or over.

    ``left`` counts the games of the date that are neither.
    """
    counts = [f"{n} {'has' if n == 1 else 'have'} started" for n in (started,) if n]
    counts += [f"{n} {'is' if n == 1 else 'are'} over" for n in (over,) if n]
    gone = " and ".join(counts)
    if not left:
        if not gone:
            return "No game on this date."
        live = " The games that have started can still have prices: see get_game_lines." if started else ""
        return (
            f"No game on this date is left to scan: {gone}, and this scan prices a game only before it starts.{live}"
            " Scan the next date for value."
        )
    order = " Listed by edge, largest first." if found > 1 else ""
    return (
        f"{found} side(s) priced at least {round(min_edge * 100, 2):g} point(s) below ESPN's fair probability"
        f" after fees, across {games} pregame game(s).{order}" + (f" Not scanned: {gone}." if gone else "")
    )


@_kalshi_gap_scope
def _scan_ev_all(params: dict) -> dict:
    """One value scan over every sport, its rows named by sport and ranked together."""
    sports = sorted(SCOREBOARD_SPORTS)
    scans = _run_parallel([functools.partial(_scan_ev, {"params": {**params, "sport": sport}}) for sport in sports])
    done, warnings = [], []
    for sport, (result, exc) in zip(sports, scans):
        if exc is not None or not result.get("status"):
            warnings.append(f"{sport} left out: {exc or result.get('message')}")
            continue
        data = result["data"]
        named = {key: [{"sport": sport, **row} for row in data[key]] for key in ("opportunities", "closest")}
        done.append({**data, **named})
        warnings += data.get("warnings") or []
    if not done:
        return _scan_error("; ".join(warnings))
    missing = [sport for sport, (result, exc) in zip(sports, scans) if exc is not None or not result.get("status")]
    opportunities = sorted((row for data in done for row in data["opportunities"]), key=lambda row: -row["edge"])
    closest = sorted((row for data in done for row in data["closest"]), key=lambda row: -row["ev_per_dollar"])
    if not params.get("query"):
        closest = [] if opportunities else closest[:3]
    games, started, over, left = (
        sum(data[key] for data in done) for key in ("games_priced", "games_started", "games_over", "games_left")
    )
    return _success_partial(
        {
            **done[0],
            "sport": "all",
            "opportunities": opportunities,
            "closest": closest,
            "count": len(opportunities),
            "longshots_left_out": sum(data["longshots_left_out"] for data in done),
            "games_priced": games,
            "games_started": started,
            "games_over": over,
            "games_left": left,
            "skipped": [row for data in done for row in data["skipped"]],
        },
        warnings,
        _scan_message(len(opportunities), done[0]["min_edge"], games, started, over, left)
        + (f" Not scanned, their schedule or scan failed: {', '.join(missing)}." if missing else ""),
    )


@_one_kalshi_budget
@_kalshi_gap_scope
def scan_arbitrage(request_data: dict) -> dict:
    """Game-winner pairs costing under $1, with quote ages as of this call."""
    return _with_quote_ages(_scan_arbitrage(request_data))


def _line_behind(game: dict, quotes: list[dict]) -> str | None:
    """Why this game's fair chances are out of date, when both venues sell one side far under them."""
    for side in ("home", "away"):
        gaps = {q["venue"]: round(game["fair"][side] - q["ask"], 6) for q in quotes if q["side"] == side}
        if len(gaps) > 1 and min(gaps.values()) >= LINE_BEHIND_GAP:
            team = game["identity"][side]["name"]
            return (
                f"both venues sell {team} far under the bookmaker's fair chance: its line has not caught up"
                " with news yet, such as an injury, so there is no fair chance to compare a price with"
            )
    return None


@_odds_cached("scan_ev", ("sport", "date", "query"), version=5)
@_kalshi_gap_scope
def _scan_ev(request_data: dict) -> dict:
    """Executable asks on the slate's game-winner contracts vs ESPN's de-vigged line.

    Params:
        sport (str): Sport key (nba, nfl, mlb, nhl, wnba, cfb, cbb), or "all".
        date (str): YYYY-MM-DD. Defaults to today.
        query (str): Optional team name: only its game is scanned, and ``closest``
            holds both sides of it at their best price, value or not.
        fee_per_contract (float): Taker fee in dollars per $1 contract, for every
            venue. Without it each venue's published taker fee is used, and a venue
            whose fee cannot be verified is left out with a warning.
        min_edge (float): Smallest edge listed, as a probability after fees.
            Default 0.01 (one percentage point).

    When no side clears ``min_edge``, ``closest`` holds up to three sides, one per
    game, that lose the least per dollar at the fair probability. A side whose fair
    probability is under 10% is counted in ``longshots_left_out``, never listed for a
    slate: removing the margin in proportion overstates longshots by a point or two.
    A game whose sides both venues price far from the bookmaker's line is no value either:
    that line is behind the news. A slate names it in ``skipped``, a query in ``line_behind``.
    """
    params = request_data.get("params", {})
    fee, err = _scan_fee(params)
    if err:
        return err
    min_edge = params.get("min_edge")
    min_edge = SCAN_EV_DEFAULT_MIN_EDGE if min_edge is None else _finite(min_edge)
    if min_edge is None or min_edge >= 1:
        return _scan_error("min_edge must be a probability between 0 and 1")
    finished: list[dict] = []
    err, games, warnings, skipped = _slate_contracts(params, finished)
    if err:
        return err

    from sports_skills.betting._calcs import _implied_probs, _multiplicative_fair, devig

    query = str(params.get("query") or "").strip()
    priced = []
    for game in games:
        book = _normalized_espn_odds({"odds": game.get("espn_odds")})
        if query and book is None:
            game["notes"].append("no bookmaker's moneyline yet, so no fair chance to compare a price with")
        if game.get("status") != "not_started" or book is None:
            # A pregame line says nothing about a game already under way.
            continue
        fair = devig({"params": {"odds": f"{book['home_odds']},{book['away_odds']}", "format": "american"}})
        if not fair.get("status"):
            game["notes"].append(f"ESPN line could not be de-vigged: {fair.get('message', '')}")
            continue
        # Unrounded, so the longshot limit and the ranking see the true fair chance
        # (+857/-1579 is 0.0999998, under 10%, though devig shows it as 0.1).
        implied, _ = _implied_probs([float(book["home_odds"]), float(book["away_odds"])], "american")
        home_fair, away_fair = _multiplicative_fair(implied)[0]
        game["fair"] = {"home": home_fair, "away": away_fair}
        game["book"] = book
        priced.append(game)

    quotes = _slate_asks(priced, warnings)
    _price_fees(params.get("sport", "").lower(), quotes, fee, warnings)
    sides, longshots = [], 0
    for game in priced:
        behind = _line_behind(game, quotes.get(game["event_id"], []))
        if behind:
            game["notes"].append(behind)
        for quote in quotes.get(game["event_id"], []):
            cost = quote["cost"]
            fair_prob = game["fair"][quote["side"]]
            edge = round(fair_prob - cost, 6)
            if not 0 < cost < 1:
                continue
            if fair_prob < LONGSHOT_FAIR_PROB and not query:
                longshots += 1
                continue
            if behind and not query:
                continue
            row = {
                "event_id": game["event_id"],
                "matchup": _matchup(game),
                "start_time": game["identity"]["start"],
                **quote,
                "fair_prob": round(fair_prob, 3),
                "edge": round(edge, 3),
                "edge_basis": "fair_prob - (ask + fee_per_contract)",
                "ev_per_dollar": round(fair_prob / cost - 1.0, 3),
                "espn_line": {
                    "home": game["book"]["home_odds"],
                    "away": game["book"]["away_odds"],
                    "provider": game["book"]["provider"],
                },
                **({"line_behind": behind} if behind else {}),
            }
            sides.append((edge, fair_prob / cost - 1.0, row))
    # The edge as shown decides, so a side shown at the minimum is never left out; the
    # order is the unrounded edge, so sides shown level keep their true order.
    value = [
        (edge, row)
        for edge, _ev, row in sides
        if edge > 0 and row["edge"] >= min_edge and "line_behind" not in row
    ]
    opportunities = [row for _edge, row in sorted(value, key=lambda side: -side[0])]
    closest = {}
    if query or not opportunities:
        # Per dollar, not per contract: a 2-cent longshot is always a fraction of a cent from fair.
        for _edge, _ev, row in sorted(sides, key=lambda side: -side[1]):
            closest.setdefault((row["event_id"], row["side"]) if query else row["event_id"], row)
    closest = list(closest.values())
    started = sum(game.get("status") in _STARTED for game in games)
    left = len(games) - started + len(skipped)
    message = _scan_message(len(opportunities), min_edge, len(priced), started, len(finished), left)
    if query and started and not left:
        message = (
            f"The game of {query} on this date has started; this scan prices a game only before it starts."
            " It can still have prices: see get_game_lines."
        )
    elif query and not games and finished:
        message = f"The game of {query} on this date is already over; this scan prices pregame games only."
    elif query and not games:
        message = f"No game of {query} on this date. Look up the date of its next game and scan that date."

    result = _success_partial(
        {
            "sport": params.get("sport", "").lower(),
            "opportunities": opportunities,
            "closest": closest if query else closest[:3],
            "count": len(opportunities),
            "longshots_left_out": longshots,
            "games_priced": len(priced),
            "games_started": started,
            "games_over": len(finished),
            "games_left": left,
            "min_edge": min_edge,
            "fair_prob_method": (
                "the moneyline ESPN shows from the sportsbook named in espn_line.provider, "
                "with the margin removed (multiplicative de-vig)"
            ),
            "depth_basis": "contracts on offer at the ask",
            "price_basis": "executable top-of-book ask (Kalshi YES ask, Polymarket CLOB ask)",
            "max_cache_age_seconds": _BOOK_CACHE_SECONDS,
            "skipped": _skipped_view(games, skipped),
            "disclaimer": _SCAN_DISCLAIMER,
        },
        warnings,
        message,
    )
    return result


@_odds_cached("scan_arbitrage", ("sport", "date"))
@_kalshi_gap_scope
def _scan_arbitrage(request_data: dict) -> dict:
    """Games whose cheapest home ask + cheapest away ask cost less than $1.

    Params:
        sport (str): Sport key (nba, nfl, mlb, nhl, wnba, cfb, cbb).
        date (str): YYYY-MM-DD. Defaults to today.
        fee_per_contract (float): Taker fee in dollars per $1 contract, charged
            on each leg. Without it each venue's published taker fee is used, and
            a venue whose fee cannot be verified is left out with a warning.
    """
    params = request_data.get("params", {})
    fee, err = _scan_fee(params)
    if err:
        return err
    err, games, warnings, skipped = _slate_contracts(params)
    if err:
        return err

    games = [game for game in games if game.get("status") in _ARB_STATUSES]
    quotes = _slate_asks(games, warnings)
    _price_fees(params.get("sport", "").lower(), quotes, fee, warnings)
    opportunities = []
    for game in games:
        legs = {}
        for side in ("home", "away"):
            side_quotes = [q for q in quotes.get(game["event_id"], []) if q["side"] == side]
            if side_quotes:
                legs[side] = min(side_quotes, key=lambda q: q["cost"])
        if len(legs) < 2:
            continue
        total = round(legs["home"]["cost"] + legs["away"]["cost"], 6)
        if total >= 1:
            continue
        opportunities.append(
            {
                "event_id": game["event_id"],
                "matchup": _matchup(game),
                "start_time": game["identity"]["start"],
                "status": game.get("status"),
                "legs": [legs["home"], legs["away"]],
                "total_cost": total,
                "margin": round(1 - total, 6),
                "margin_basis": "1 - sum of (ask + fee_per_contract) over both legs",
                "max_contracts": min(legs["home"]["depth"], legs["away"]["depth"]),
                "cross_venue": legs["home"]["venue"] != legs["away"]["venue"],
                "max_cache_age_seconds": max(_BOOK_CACHE_SECONDS[leg["venue"]] for leg in legs.values()),
                "settlement_check": _SETTLEMENT_UNVERIFIED,
            }
        )
    opportunities.sort(key=lambda row: row["margin"], reverse=True)

    return _success_partial(
        {
            "sport": params.get("sport", "").lower(),
            "opportunities": opportunities,
            "count": len(opportunities),
            "games_scanned": len(games),
            "price_basis": "executable top-of-book ask (Kalshi YES ask, Polymarket CLOB ask)",
            "skipped": _skipped_view(games, skipped),
            "disclaimer": _SCAN_DISCLAIMER,
        },
        warnings,
        f"{len(opportunities)} game(s) where both sides cost under $1 across {len(games)} game(s).",
    )


def _kalshi_big_trades(ticker: str, side: str, min_usd: float) -> tuple[list[dict], dict]:
    """Large or block trades on one Kalshi contract, as (rows, scan info)."""
    from sports_skills import kalshi

    other = "away" if side == "home" else "home"
    rows, scanned, cursor, oldest = [], 0, None, None
    for _page in range(_KALSHI_TRADE_PAGES):
        with _KALSHI_TRADES_LOCK:
            result = kalshi.get_trades(ticker=ticker, limit=1000, cursor=cursor)
        if not result.get("status"):
            raise RuntimeError(result.get("message", "Kalshi trades fetch failed"))
        data = result.get("data") or {}
        for trade in data.get("trades") or []:
            scanned += 1
            oldest = trade.get("created_time") or oldest
            count = _finite(trade.get("count_fp"))
            yes = _finite(trade.get("yes_price_dollars"))
            taker = trade.get("taker_side")
            if count is None or yes is None or taker not in ("yes", "no"):
                continue
            # A NO taker on this team's contract is backing the other side.
            paid = yes if taker == "yes" else _finite(trade.get("no_price_dollars"))
            if paid is None:
                paid = 1 - yes
            notional = count * paid
            if notional < min_usd and not trade.get("is_block_trade"):
                continue
            rows.append(
                {
                    "side": side if taker == "yes" else other,
                    "contracts": count,
                    "price": paid,
                    "notional": notional,
                    "block": bool(trade.get("is_block_trade")),
                    "time": trade.get("created_time"),
                }
            )
        cursor = data.get("cursor")
        if not cursor:
            break
    return rows, {"trades_scanned": scanned, "oldest_scanned": oldest, "truncated": bool(cursor)}


def _poly_big_trades(contract: dict, min_usd: float) -> tuple[list[dict], dict]:
    """Large trades on one Polymarket moneyline (Data API v2, taker rows only)."""
    from sports_skills.polymarket._connector import _data, _gamma

    market = _gamma(f"/markets/{contract['market_id']}")
    condition = market.get("conditionId") if isinstance(market, dict) else None
    if not condition:
        raise RuntimeError(f"no condition id for Polymarket market {contract['market_id']}")
    # Server-side size filters, one per taker side. A BUY's notional is its cash (size x price),
    # so the CASH filter is exact. A SELL backs the other side at 1 - price, so its notional is
    # size x (1 - price) <= size: the TOKENS filter (size >= min_usd) keeps every SELL that can count.
    responses = [
        _data(
            "/v2/trades",
            params={
                "condition": condition,
                "side": taker_side,
                "filter_type": filter_type,
                "filter_amount": min_usd,
                "limit": _POLY_TRADE_LIMIT,
            },
        )
        for taker_side, filter_type in (("BUY", "CASH"), ("SELL", "TOKENS"))
    ]
    for response in responses:
        if not isinstance(response, dict) or response.get("error") or not isinstance(response.get("data"), list):
            raise RuntimeError(f"Polymarket trades fetch failed: {(response or {}).get('message', 'bad response')}")

    by_token = {contract["home"]: "home", contract["away"]: "away"}
    rows, scanned, truncated = [], 0, False
    for taker_side, response in zip(("BUY", "SELL"), responses):
        truncated = truncated or bool((response.get("pagination") or {}).get("has_more"))
        for trade in response["data"]:
            if trade.get("side") != taker_side:
                continue
            scanned += 1
            side = by_token.get(str(trade.get("token_id")))
            size, price = _finite(trade.get("size")), _finite(trade.get("price"))
            if side is None or size is None or price is None or price > 1:
                continue
            if taker_side == "SELL":
                # Selling this team's token backs the other side, paying 1 - price per share at risk.
                side, price = ("away" if side == "home" else "home"), 1 - price
            notional = size * price
            if notional < min_usd:
                continue
            stamp = trade.get("timestamp")
            rows.append(
                {
                    "side": side,
                    "contracts": size,
                    "price": price,
                    "notional": notional,
                    "block": False,
                    "time": datetime.fromtimestamp(stamp, ZoneInfo("UTC")).isoformat() if isinstance(stamp, int) else None,
                }
            )
    return rows, {"trades_scanned": scanned, "truncated": truncated}


def _aggregate_trades(rows: list[dict], identity: dict) -> dict:
    sides = {}
    for side in ("home", "away"):
        mine = [row for row in rows if row["side"] == side]
        contracts = sum(row["contracts"] for row in mine)
        sides[side] = {
            "team": identity[side]["name"],
            "trades": len(mine),
            "block_trades": sum(row["block"] for row in mine),
            "volume_usd": round(sum(row["notional"] for row in mine), 2),
            "contracts": round(contracts, 2),
            "avg_price": round(sum(row["contracts"] * row["price"] for row in mine) / contracts, 4)
            if contracts
            else None,
            "last_trade_at": max((row["time"] for row in mine if row["time"]), default=None),
        }
    return sides


def _ticker_date(ticker: str) -> str | None:
    """The date a Kalshi game ticker or Polymarket game slug carries."""
    parts = ticker.upper().split("-")
    if len(parts) >= 2 and parts[0].startswith("KX"):
        return _kalshi_event_date_pair(parts[1])[0]
    match = _POLY_FULL_GAME_SLUG_RE.match(ticker.lower())
    return match.group(1) if match else None


@_odds_cached("smart_money", ("sport", "date", "ticker"))
@_one_kalshi_budget
@_kalshi_gap_scope
def smart_money(request_data: dict) -> dict:
    """Large and block trades on the slate's game-winner contracts, summed per side.

    Params:
        sport (str): Sport key (nba, nfl, mlb, nhl, wnba, cfb, cbb).
        date (str): YYYY-MM-DD. Defaults to today (or the ticker's date).
        ticker (str): Optional Kalshi game ticker/event ticker or Polymarket
            game slug; limits the scan to that game.
        min_usd (float): Smallest trade counted, in dollars of notional
            (contracts x price paid for the side counted). Default 1000. Kalshi block trades
            count whatever their size.
    """
    params = dict(request_data.get("params", {}))
    min_usd = params.pop("min_usd", None)
    min_usd = SMART_MONEY_DEFAULT_MIN_USD if min_usd is None else _finite(min_usd)
    if min_usd is None:
        return _scan_error("min_usd must be a non-negative number of dollars")
    ticker = str(params.get("ticker") or "").strip()
    if ticker and not params.get("date"):
        params["date"] = _ticker_date(ticker)
        if not params["date"]:
            return _scan_error(f"Cannot read a game date from ticker '{ticker}'; pass date as well")

    err, games, warnings, skipped = _slate_contracts(params)
    if err:
        return err
    if ticker:
        wanted = ticker.upper()
        games = [
            game
            for game in games
            if any(wanted in {str(value).upper() for value in ids.values()} for ids in game["contracts"].values())
        ]
        if not games:
            return _scan_error(
                f"'{ticker}' is not an identity-checked full-game winner contract of any "
                f"{params['sport']} game on {params['date']}"
            )

    plan, calls = [], []
    for game in games:
        contracts = game["contracts"]
        if "kalshi" in contracts:
            for side in ("home", "away"):
                plan.append((game, "kalshi"))
                calls.append(functools.partial(_kalshi_big_trades, contracts["kalshi"][side], side, min_usd))
        if "polymarket" in contracts:
            plan.append((game, "polymarket"))
            calls.append(functools.partial(_poly_big_trades, contracts["polymarket"], min_usd))

    collected: dict = {}
    for (game, venue), (result, exc) in zip(plan, _run_parallel(calls)):
        entry = collected.setdefault(game["event_id"], {}).setdefault(
            venue, {"rows": [], "trades_scanned": 0, "truncated": False}
        )
        if exc is not None:
            # Half a game's trades would read as one-sided flow, so the venue is dropped.
            entry["failed"] = True
            warnings.append(f"{venue} trades failed for {_matchup(game)}: {exc}")
            continue
        rows, info = result
        entry["rows"].extend(rows)
        entry["trades_scanned"] += info["trades_scanned"]
        entry["truncated"] = entry["truncated"] or info["truncated"]
        if info.get("oldest_scanned"):
            entry["oldest_scanned"] = min(filter(None, [entry.get("oldest_scanned"), info["oldest_scanned"]]))

    results = []
    for game in games:
        venues = {}
        for venue, entry in collected.get(game["event_id"], {}).items():
            if entry.get("failed") or not entry["rows"]:
                continue
            venues[venue] = {
                "contracts": game["contracts"][venue],
                "sides": _aggregate_trades(entry["rows"], game["identity"]),
                "trades_scanned": entry["trades_scanned"],
                "scan_truncated": entry["truncated"],
                **({"oldest_trade_scanned": entry["oldest_scanned"]} if entry.get("oldest_scanned") else {}),
            }
        if venues:
            results.append(
                {
                    "event_id": game["event_id"],
                    "matchup": _matchup(game),
                    "status": game.get("status"),
                    "venues": venues,
                }
            )

    return _success_partial(
        {
            "sport": params.get("sport", "").lower(),
            "min_usd": min_usd,
            "games": results,
            "count": len(results),
            "games_scanned": len(games),
            "notes": [
                "notional = contracts x price paid for the side counted (1 - p for a Polymarket SELL at p)",
                "a NO taker on a Kalshi team contract, or a SELL of a Polymarket team token, is counted "
                "for the other side; in a game that can tie, that side and 'not this team' differ",
                f"Kalshi: latest {_KALSHI_TRADE_PAGES * 1000} trades per contract; Polymarket: up to "
                f"{_POLY_TRADE_LIMIT} trades at or above min_usd per market",
                "trade size says nothing about who traded or why",
            ],
            "skipped": _skipped_view(games, skipped),
            "disclaimer": _SCAN_DISCLAIMER,
        },
        warnings,
        f"{len(results)} game(s) with trades of at least ${min_usd:,.0f} across {len(games)} game(s).",
    )


# ============================================================
# 2E. Cross-Venue Game Matching & Unified Prices
# ============================================================

# Kalshi single-game event tickers encode the matchup deterministically:
#   KXMLBGAME-26JUN062210NYMSD   -> 2026-06-06, 22:10, NYM @ SD
#   KXWCGAME-26JUN27JORARG       -> 2026-06-27, JOR vs ARG (no time part)
# The trailing letters are both team codes concatenated; they are compared
# as one blob against the Polymarket slug's joined team parts, so no
# per-league team table is needed.
_KALSHI_GAME_RE = re.compile(r"^KX[A-Z0-9]*GAME-(\d{2})([A-Z]{3})(\d{2})(?:\d{4})?([A-Z]+)$")

# Polymarket single-game slugs: {league}-{away}-{home}-{YYYY-MM-DD}[-suffix]
_POLY_GAME_RE = re.compile(r"^[a-z0-9]+-([a-z0-9]+)-([a-z0-9]+)-(\d{4}-\d{2}-\d{2})(?:-|$)")

_TICKER_MONTHS = {
    "JAN": 1,
    "FEB": 2,
    "MAR": 3,
    "APR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AUG": 8,
    "SEP": 9,
    "OCT": 10,
    "NOV": 11,
    "DEC": 12,
}

# Venues title games "A vs B", "A vs. B", "A @ B" (Novig) or "A at B".
_VS_RE = re.compile(r"\s+(?:vs\.?|@|at)\s+", re.IGNORECASE)


def _kalshi_game_series(sport: str) -> str | None:
    """The sport's game-winner series, taken from the kalshi module's own list (never built:
    'KXEPLGAME' already ends in GAME). None when the sport lists no such series."""
    from sports_skills.kalshi._connector import KALSHI_SERIES as listed

    return next((name for name in listed.get(sport, []) if name.endswith("GAME")), None)


def _kalshi_game_listing(sport: str, report: dict) -> list[dict]:
    """Every open event of the sport's Kalshi game series, read whole. Thin seam for tests.

    A sport without a game series is read across all its lists, as before the seam.
    """
    return _search_kalshi("", sport, report=report, series_ticker=_kalshi_game_series(sport), limit=1000)


def _parse_kalshi_game_event(event_ticker: str) -> tuple[str, str] | None:
    """Parse a Kalshi game event ticker -> (date 'YYYY-MM-DD', team_concat)."""
    m = _KALSHI_GAME_RE.match(event_ticker or "")
    if not m:
        return None
    yy, mon, dd, teams = m.groups()
    month = _TICKER_MONTHS.get(mon)
    if not month:
        return None
    return f"20{yy}-{month:02d}-{int(dd):02d}", teams


def _parse_poly_game_slug(slug: str) -> tuple[str, str, str] | None:
    """Parse a Polymarket game slug -> (date 'YYYY-MM-DD', away, home)."""
    m = _POLY_GAME_RE.match(slug or "")
    if not m:
        return None
    away, home, date = m.groups()
    return date, away, home


def _split_matchup_title(title: str) -> tuple[str, str] | None:
    """'Milwaukee vs Colorado' / 'Brazil vs. Morocco' -> (side1, side2)."""
    if not isinstance(title, str):
        return None
    parts = _VS_RE.split(title)
    if len(parts) != 2:
        return None
    a, b = parts[0].strip(), parts[1].strip()
    if not a or not b:
        return None
    return a, b


def _titles_match(kalshi_title: str, poly_title: str) -> bool:
    """Fuzzy team-by-team comparison of two 'X vs Y' titles.

    Sides may be listed in opposite order across venues, so both
    orientations are scored and the better one must clear the threshold
    on BOTH legs.
    """
    k = _split_matchup_title(kalshi_title)
    p = _split_matchup_title(poly_title)
    if not k or not p:
        return False
    straight = min(_match_score(k[0], p[0]), _match_score(k[1], p[1]))
    crossed = min(_match_score(k[0], p[1]), _match_score(k[1], p[0]))
    return max(straight, crossed) >= MATCH_THRESHOLD


def _poly_moneyline_markets(event: dict) -> list[dict]:
    """Moneyline markets from a Polymarket event.

    US-league games carry one moneyline market with team-named outcomes;
    soccer games carry several binary ones (home win / away win / draw).
    Returns an empty list when the event has no moneyline markets.
    """
    return [m for m in (event.get("markets") or []) if m.get("sports_market_type") == "moneyline"]


# Short club names on Gemini, keyed to Kalshi's match titles.
_EPL_LISTING_NAMES = {
    "man city": "manchester city",
    "man utd": "manchester united",
    "nottingham": "nottingham forest",
    "hull": "hull city",
}


def _listing_titles_match(title: str, listing: str, sport: str) -> bool:
    """Require both teams. Fuzzy city overlap can pair the Mets with the Yankees."""
    left, right = _split_matchup_title(title), _split_matchup_title(listing)
    if not left or not right:
        return False

    def same_team(a, b):
        a, b = _normalize_name(a), _normalize_name(b)
        if not a or not b:
            return False
        if sport == "epl":
            return _EPL_LISTING_NAMES.get(a, a) == _EPL_LISTING_NAMES.get(b, b)
        if sport in {"nba", "wnba", "nfl", "nhl", "mlb"}:
            # Polymarket often uses just the mascot, e.g. "Bucks" vs "Milwaukee Bucks".
            return a == b or a.endswith(" " + b) or b.endswith(" " + a)
        return a == b

    return any(same_team(left[0], a) and same_team(left[1], b) for a, b in (right, right[::-1]))


def _list_novig_games(sport: str) -> list[dict]:
    """Novig's listed games for a league: id, title and start time only."""
    from sports_skills import novig

    result = novig.get_events(league=sport, limit=100)
    if not result.get("status"):
        raise RuntimeError(result.get("message", "Novig listing returned an error"))
    return [
        {"event_id": e.get("id"), "title": e.get("name", ""), "start_time": e.get("start_time")}
        for e in (result.get("data") or {}).get("events") or []
        if e.get("id")
    ]


def _list_prophetx_games(sport: str) -> list[dict]:
    """Read the league schedule directly. Market search only prices the first five games."""
    from sports_skills import prophetx
    from sports_skills.prophetx._connector import LEAGUE_HINTS, _scan_tournaments

    directory_warnings = []
    tournaments, error = _scan_tournaments(sport, directory_warnings)
    if error:
        raise RuntimeError(error.get("message", "ProphetX tournament lookup failed"))
    # A directory read only in part may be missing the league itself.
    if directory_warnings:
        raise RuntimeError(directory_warnings[0]["message"])
    # Ignore side tournaments such as NBA Props and NBA Futures.
    league = next((t for t in tournaments if t["name"].lower() == LEAGUE_HINTS[sport]), None)
    if not league:
        return []
    result = prophetx.get_events(tournament_id=league["id"], limit=100)
    if not result.get("status"):
        raise RuntimeError(result.get("message", "ProphetX listing returned an error"))
    # A schedule read only in part is not the league's games, as with Gemini below.
    if (result.get("data") or {}).get("warnings"):
        raise RuntimeError(result["data"]["warnings"][0]["message"])
    return [
        {"event_id": e.get("id"), "title": e.get("name", ""), "start_time": e.get("scheduled")}
        for e in (result.get("data") or {}).get("events") or []
        if e.get("id") and e.get("home") and e.get("away") and len(e.get("competitors") or []) == 2
    ]


def _list_gemini_games(sport: str) -> list[dict] | None:
    """Gemini's active games for a league; None when Gemini lists no such league."""
    from sports_skills import gemini
    from sports_skills.gemini._connector import LEAGUES

    if sport not in LEAGUES:
        return None
    result = gemini.get_events(league=sport, limit=200)
    if not result.get("status"):
        raise RuntimeError(result.get("message", "Gemini listing returned an error"))
    data = result.get("data") or {}
    if data.get("warnings"):
        raise RuntimeError(data["warnings"][0]["message"])
    # Spreads, totals and props are listed as events of their own; keep the game moneyline
    # (scope full_contest in US leagues, regulation in soccer).
    scope = "regulation" if LEAGUES[sport][1] == "soccer" else "full_contest"
    return [
        {"event_ticker": e.get("ticker"), "title": e.get("name", ""), "start_time": e.get("start_time")}
        for e in data.get("events") or []
        if e.get("ticker")
        and (e.get("market_type"), e.get("market_subject"), e.get("market_scope")) == ("moneyline", "contest", scope)
    ]


def _attach_other_venues(matches: list[dict], sport: str, warnings: list[str]) -> None:
    """Add each matched game's Novig, ProphetX and Gemini event, or None.

    Match the Kalshi start when known, otherwise its Eastern calendar date.
    A lone UTC-day hit can be the previous evening's game. This pairs listings
    only and does not establish settlement equivalence.
    """
    venues = (
        ("novig", "Novig", _list_novig_games),
        ("prophetx", "ProphetX", _list_prophetx_games),
        ("gemini", "Gemini", _list_gemini_games),
    )
    listings = _run_parallel([functools.partial(fn, sport) for _, _, fn in venues])
    for (_, label, _), (_, exc) in zip(venues, listings):
        if exc is not None:
            warnings.append(f"{label} listing failed: {exc}")
    for match in matches:
        start, _, _ = _parse_kalshi_event_tail(match["kalshi"]["event_ticker"])
        titles = (match["polymarket"]["title"], match["kalshi"]["title"])
        for (name, label, _), (games, _) in zip(venues, listings):
            hits = [
                g
                for g in games or []
                if (_same_start(g["start_time"], start) if start else _venue_day(g["start_time"]) == match["date"])
                and any(_listing_titles_match(t, g["title"], sport) for t in titles)
            ]
            match[name] = hits[0] if len(hits) == 1 else None
            if len(hits) > 1:
                warnings.append(f"{label}: {len(hits)} events fit '{match['title']}' on {match['date']}; none attached")


@_one_kalshi_budget
@_kalshi_gap_scope
def match_markets(request_data: dict) -> dict:
    """Pair the same game across Kalshi and Polymarket, then Novig, ProphetX and Gemini.

    Single-game markets encode {date, away, home} deterministically in
    Kalshi event tickers and Polymarket slugs, so games are joined on
    date + concatenated team codes — with fuzzy title matching as a
    fallback for leagues where the two venues use different team code
    conventions. Each match then carries the same game's ``novig``,
    ``prophetx`` and ``gemini`` event (or None), joined by team names and
    start date — see ``_attach_other_venues``.

    Params:
        sport (str): League code present on both venues (e.g. 'mlb',
            'nfl', 'nba', 'nhl', 'epl', 'worldcup').
        date (str): Optional YYYY-MM-DD filter. Omit for all upcoming.
    """
    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").lower()
    date_filter = params.get("date")

    if not sport:
        return _error("sport is required")
    if sport not in KALSHI_SERIES or sport not in POLYMARKET_SPORTS:
        both = sorted(set(KALSHI_SERIES) & set(POLYMARKET_SPORTS))
        return _error(f"Sport '{sport}' is not available on both venues. Available: {', '.join(both)}")

    warnings: list[str] = []

    # --- Kalshi game events ---
    # The game series read whole, as the board and the scans read it: a slice
    # taken before the date filter would drop the games past it unsaid.
    kalshi_report: dict = {}
    kalshi_events = _kalshi_game_listing(sport, kalshi_report)
    if kalshi_report.get("transport") == "error":
        warnings.append(f"Kalshi fetch failed: {kalshi_report.get('detail', '')}")
    elif kalshi_report.get("incomplete"):
        warnings.append(f"Kalshi listing is incomplete: {kalshi_report['incomplete']}")

    kalshi_games = []
    for ev in kalshi_events:
        parsed = _parse_kalshi_game_event(ev.get("event_ticker", ""))
        if not parsed:
            continue  # winner/futures/props series — not single games
        date, concat = parsed
        if date_filter and date != date_filter:
            continue
        kalshi_games.append({"event": ev, "date": date, "concat": concat.lower()})

    # --- Polymarket game events ---
    poly_events = []
    try:
        from sports_skills import polymarket

        # Broad league listing: get_todays_events is date-scoped and would drop upcoming games.
        result = polymarket.get_sports_events(sport=POLYMARKET_SPORTS[sport], limit=100)
        if result.get("status"):
            poly_events = result.get("data", {}).get("events", []) or []
        else:
            warnings.append(f"Polymarket fetch failed: {result.get('message', '')}")
    except Exception as exc:
        warnings.append(f"Polymarket fetch failed: {exc}")

    poly_games: dict[tuple[str, str], dict] = {}
    for ev in poly_events:
        parsed = _parse_poly_game_slug(ev.get("slug", ""))
        if not parsed:
            continue
        date, away, home = parsed
        if date_filter and date != date_filter:
            continue
        key = (date, f"{away}{home}")
        # Slug variants ("-more-markets", props) parse to the same key;
        # prefer the event that carries moneyline markets.
        current = poly_games.get(key)
        if current is None or (_poly_moneyline_markets(ev) and not _poly_moneyline_markets(current)):
            poly_games[key] = ev

    matches = []
    matched_poly_keys = set()
    unmatched_kalshi = []

    for kg in kalshi_games:
        ev = kg["event"]
        # Tier 1: deterministic code join — kalshi team concat equals the
        # polymarket slug's away+home joined, same date.
        key = (kg["date"], kg["concat"])
        poly_ev = poly_games.get(key)
        method = "code"

        # Tier 2: fuzzy title match within the same date.
        if poly_ev is None:
            for pkey, pev in poly_games.items():
                if pkey[0] != kg["date"] or pkey in matched_poly_keys:
                    continue
                if _titles_match(ev.get("title", ""), pev.get("title", "")):
                    poly_ev = pev
                    key = pkey
                    method = "title"
                    break

        if poly_ev is None:
            unmatched_kalshi.append(ev.get("event_ticker", ""))
            continue

        matched_poly_keys.add(key)
        moneylines = _poly_moneyline_markets(poly_ev)

        # Variant events (exact-score, halftime, ...) can crowd the
        # canonical game event out of the listing window. If the matched
        # event has no moneyline, look up the canonical slug directly.
        if not moneylines:
            canonical = re.match(r"^(.*?\d{4}-\d{2}-\d{2})", poly_ev.get("slug", ""))
            if canonical and canonical.group(1) != poly_ev.get("slug"):
                try:
                    from sports_skills import polymarket

                    detail = polymarket.get_event_details(slug=canonical.group(1))
                    if detail.get("status"):
                        candidate = detail.get("data", {})
                        candidate_mls = _poly_moneyline_markets(candidate)
                        if candidate_mls:
                            poly_ev, moneylines = candidate, candidate_mls
                except Exception as exc:
                    warnings.append(f"Canonical event lookup failed for {canonical.group(1)}: {exc}")

        matches.append(
            {
                "date": kg["date"],
                "title": poly_ev.get("title") or ev.get("title", ""),
                "match_method": method,
                "kalshi": {
                    "event_ticker": ev.get("event_ticker", ""),
                    "title": ev.get("title", ""),
                    "market_tickers": [m.get("ticker", "") for m in (ev.get("markets") or [])],
                },
                "polymarket": {
                    "slug": poly_ev.get("slug", ""),
                    "event_id": poly_ev.get("id"),
                    "title": poly_ev.get("title", ""),
                    "markets": [
                        {
                            "question": m.get("question", ""),
                            "token_ids": m.get("clob_token_ids") or [],
                            "outcomes": m.get("outcomes") or [],
                        }
                        for m in moneylines
                    ],
                },
            }
        )

    unmatched_poly = [ev.get("slug", "") for key, ev in poly_games.items() if key not in matched_poly_keys]
    if matches:
        _attach_other_venues(matches, sport, warnings)

    return _success_partial(
        {
            "sport": sport,
            "date": date_filter,
            "matches": matches,
            "match_count": len(matches),
            "unmatched": {
                "kalshi": unmatched_kalshi,
                "polymarket": unmatched_poly,
            },
        },
        warnings,
        f"Matched {len(matches)} game(s) across venues for {sport}.",
    )


def _parse_at_time(value) -> int | None:
    """Accept a Unix timestamp (int / numeric str) or ISO 8601 string."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip()
    if s.isdigit():
        return int(s)
    from datetime import datetime, timezone

    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def _candle_close(candle: dict) -> float | None:
    """Yes price (0-1) from a Kalshi candlestick's close, or None if unusable.

    ``close_dollars`` wins over the legacy integer-cent ``close``; an explicit
    zero is a real price. Non-finite or out-of-range closes are rejected.
    """
    price = candle.get("price") if isinstance(candle, dict) else None
    if not isinstance(price, dict):
        return None
    raw = price.get("close_dollars")
    if raw not in (None, ""):
        value = _finite(raw)
    else:
        legacy = price.get("close")
        if legacy in (None, ""):
            return None
        value = _finite(legacy)
        if value is not None:
            value /= 100.0
    if value is None or not 0.0 <= value <= 1.0:
        return None
    return value


def _candle_timestamp(value) -> int | None:
    """Integer Unix timestamp from a candle's end_period_ts, or None."""
    if isinstance(value, bool):
        return None
    try:
        timestamp = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return timestamp if not isinstance(value, float) or value == timestamp else None


def _kalshi_candle_points(candles, start_ts: int, end_ts: int) -> list[tuple[int, float]]:
    """Valid (timestamp, yes price) points inside [start_ts, end_ts], oldest first."""
    points = []
    for candle in candles if isinstance(candles, list) else []:
        if not isinstance(candle, dict):
            continue
        ts = _candle_timestamp(candle.get("end_period_ts"))
        if ts is None or not start_ts <= ts <= end_ts:
            continue
        price = _candle_close(candle)
        if price is not None:
            points.append((ts, price))
    points.sort(key=lambda point: point[0])
    return points


def _price_pair(yes_price: float, at_time: int) -> dict:
    """Both sides of a binary market from the yes price."""
    yes = round(float(yes_price), 4)
    return {
        "yes": {"price": yes, "at_time": at_time},
        "no": {"price": round(1.0 - yes, 4), "at_time": at_time},
    }


def _poly_history_point(point) -> tuple[int, float] | None:
    """(timestamp, yes price 0-1) from a Polymarket history row, or None.

    A row without a timestamp, or whose ``p`` is missing, null, malformed,
    negative, non-finite or above 1, is unusable — never a 0.0 price. A
    genuine 0 is kept.
    """
    if not isinstance(point, dict):
        return None
    ts = point.get("t")
    if ts is None or isinstance(ts, bool):
        return None
    try:
        ts = int(ts)
    except (TypeError, ValueError, OverflowError):
        return None
    price = _finite(point.get("p"))
    if price is None or price > 1:
        return None
    return ts, price


def _kalshi_price_at(ticker: str, at_time: int) -> tuple[float, int] | None:
    """Yes price (0-1) as of a timestamp, from Kalshi candlesticks.

    Tries hourly candles over the prior week, then daily over the prior
    31 days. Returns (price, candle_end_ts) or None.
    """
    from sports_skills import kalshi

    series_ticker = ticker.split("-", 1)[0]
    for period, lookback in ((60, 7 * 86400), (1440, 31 * 86400)):
        start_ts = at_time - lookback
        result = kalshi.get_market_candlesticks(
            series_ticker=series_ticker,
            ticker=ticker,
            start_ts=start_ts,
            end_ts=at_time,
            period_interval=period,
        )
        if not result.get("status"):
            continue
        candles = (result.get("data") or {}).get("candlesticks")
        points = _kalshi_candle_points(candles, start_ts, at_time)
        if points:
            ts, price = points[-1]
            return price, ts
    return None


def get_market_price(request_data: dict) -> dict:
    """Current or point-in-time price for a market on either venue.

    Returns both sides of the binary market as 0-1 probabilities in a
    single shape regardless of venue.

    Params:
        venue (str): 'kalshi' or 'polymarket'.
        ticker (str): Kalshi market ticker (required for kalshi).
        token_id (str): Polymarket CLOB token ID (required for polymarket).
        at_time: Optional Unix timestamp or ISO 8601 datetime for a
            historical price. Omit for the live price.
    """
    import time as _time

    params = request_data.get("params", {})
    venue = str(params.get("venue") or "").lower()
    ticker = params.get("ticker", "")
    token_id = params.get("token_id", "")

    if venue not in ("kalshi", "polymarket"):
        return _error("venue must be 'kalshi' or 'polymarket'")
    try:
        at_time = _parse_at_time(params.get("at_time"))
    except ValueError:
        return _error(
            "at_time must be a Unix timestamp or ISO 8601 datetime (e.g. 1780500000 or '2026-06-01T12:00:00+00:00')"
        )

    if venue == "kalshi":
        if not ticker:
            return _error("ticker is required for venue 'kalshi'")
        identifier = ticker

        if at_time is not None:
            found = _kalshi_price_at(ticker, at_time)
            if found is None:
                return _error(f"No Kalshi price found for {ticker} at or before {at_time} (searched 31 days back)")
            yes_price, ts = found
            source = "candlestick"
        else:
            from sports_skills import kalshi
            from sports_skills.kalshi._connector import _price_cents

            result = kalshi.get_market(ticker=ticker)
            if not result.get("status"):
                return _error(f"Kalshi market fetch failed: {result.get('message', '')}")
            market = result.get("data", {})
            cents = _price_cents(market, "last_price") or _price_cents(market, "yes_bid")
            if not cents:
                return _error(f"No price available for Kalshi market {ticker}")
            yes_price, ts = cents / 100.0, int(_time.time())
            source = "last_price"

    else:  # polymarket
        if not token_id:
            return _error("token_id is required for venue 'polymarket'")
        identifier = token_id

        from sports_skills import polymarket

        if at_time is not None:
            result = polymarket.get_price_history(token_id=token_id, as_of=at_time)
            if not result.get("status"):
                return _error(f"Polymarket history fetch failed: {result.get('message', '')}")
            history = result.get("data", {}).get("history", []) or []
            parsed = (_poly_history_point(p) for p in history)
            points = [pt for pt in parsed if pt is not None and pt[0] <= at_time]
            if not points:
                return _error(f"No Polymarket price found for token at or before {at_time}")
            ts, yes_price = max(points, key=lambda pt: pt[0])
            source = "history"
        else:
            result = polymarket.get_market_prices(token_id=token_id)
            if not result.get("status"):
                return _error(f"Polymarket price fetch failed: {result.get('message', '')}")
            mid = result.get("data", {}).get("midpoint")
            if mid is None:
                return _error(f"No midpoint available for token {token_id}")
            yes_price, ts = float(mid), int(_time.time())
            source = "midpoint"

    data = {
        "venue": venue,
        "identifier": identifier,
        "requested_at_time": at_time,
        "source": source,
    }
    data.update(_price_pair(yes_price, ts))
    return _success(
        data,
        f"{venue} yes price {data['yes']['price']:.2f}" + (f" as of {ts}" if at_time is not None else ""),
    )


_HISTORY_INTERVALS = {"1m": 1, "1h": 60, "1d": 1440}

# Widest start-to-end window Polymarket's price history accepts.
_POLY_MAX_BOUNDED_SPAN = 15 * 86400


def get_price_history(request_data: dict) -> dict:
    """Price history for a market on either venue, in one shape.

    Points are (timestamp, yes price 0-1) regardless of venue.

    Params:
        venue (str): 'kalshi' or 'polymarket'.
        ticker (str): Kalshi market ticker (required for kalshi).
        token_id (str): Polymarket CLOB token ID (required for polymarket).
        interval (str): '1m', '1h', or '1d' (default: '1d').
        start_time: Optional Unix timestamp or ISO 8601. Defaults by
            interval: 1m -> last day, 1h -> last week, 1d -> last month.
        end_time: Optional Unix timestamp or ISO 8601 (default: now).
    """
    import time as _time

    params = request_data.get("params", {})
    venue = str(params.get("venue") or "").lower()
    ticker = params.get("ticker", "")
    token_id = params.get("token_id", "")
    interval = str(params.get("interval") or "1d").lower()

    if venue not in ("kalshi", "polymarket"):
        return _error("venue must be 'kalshi' or 'polymarket'")
    if interval not in _HISTORY_INTERVALS:
        return _error("interval must be one of: 1m, 1h, 1d")
    try:
        end_time = _parse_at_time(params.get("end_time")) or int(_time.time())
        default_span = {"1m": 86400, "1h": 7 * 86400, "1d": 31 * 86400}[interval]
        start_time = _parse_at_time(params.get("start_time")) or (end_time - default_span)
    except ValueError:
        return _error("start_time/end_time must be Unix timestamps or ISO 8601 datetimes")
    if start_time >= end_time:
        return _error("start_time must be before end_time")

    points = []
    coverage_note = ""

    if venue == "kalshi":
        if not ticker:
            return _error("ticker is required for venue 'kalshi'")
        identifier = ticker

        from sports_skills import kalshi

        result = kalshi.get_market_candlesticks(
            series_ticker=ticker.split("-", 1)[0],
            ticker=ticker,
            start_ts=start_time,
            end_ts=end_time,
            period_interval=_HISTORY_INTERVALS[interval],
        )
        if not result.get("status"):
            return _error(f"Kalshi candlesticks fetch failed: {result.get('message', '')}")
        candles = (result.get("data") or {}).get("candlesticks")
        for ts, price in _kalshi_candle_points(candles, start_time, end_time):
            points.append({"timestamp": ts, "price": round(price, 4)})

    else:  # polymarket
        if not token_id:
            return _error("token_id is required for venue 'polymarket'")
        identifier = token_id

        from sports_skills import polymarket

        fidelity = _HISTORY_INTERVALS[interval]
        if end_time - start_time <= _POLY_MAX_BOUNDED_SPAN:
            # Absolute bounds, not a relative interval preset anchored at "now".
            result = polymarket.get_price_history(
                token_id=token_id,
                start_time=start_time,
                end_time=end_time,
                fidelity=fidelity,
            )
        else:
            # Wider absolute windows are rejected; use the relative preset. It is anchored at "now", so it need
            # not cover the requested window.
            clob_interval = "1m" if end_time - start_time <= 31 * 86400 else "max"
            fidelity = max(fidelity, 10)
            result = polymarket.get_price_history(token_id=token_id, interval=clob_interval, fidelity=fidelity)
            coverage_note = (
                f"Polymarket window exceeds {_POLY_MAX_BOUNDED_SPAN // 86400} days, so it was fetched with the "
                f"provider's '{clob_interval}' interval preset (relative to now) at {fidelity}-minute fidelity. "
                "Only the points that preset "
                "returned inside the requested window are shown; coverage may be partial."
            )
        if not result.get("status"):
            return _error(f"Polymarket history fetch failed: {result.get('message', '')}")
        # The live endpoint has returned points past endTs; keep the inclusive
        # local filter.
        for p in result.get("data", {}).get("history", []) or []:
            parsed = _poly_history_point(p)
            if parsed is None or not (start_time <= parsed[0] <= end_time):
                continue
            ts, price = parsed
            points.append({"timestamp": ts, "price": round(price, 4)})

    points.sort(key=lambda p: p["timestamp"])
    data = {
        "venue": venue,
        "identifier": identifier,
        "interval": interval,
        "start_time": start_time,
        "end_time": end_time,
        "points": points,
        "count": len(points),
    }
    message = f"Retrieved {len(points)} price point(s) from {venue}."
    if coverage_note:
        data["coverage"] = "possibly_partial"
        data["warnings"] = [coverage_note]
        message = f"{message} {coverage_note}"
    return _success(
        data,
        message,
    )


# ============================================================
# 2F. Momentum Explainer — mock ticks + timestamp-scoped plays
# ============================================================

# ESPN sport paths for the raw summary endpoint. Per-play UTC timestamps
# (`wallclock`) live ONLY in the raw summary payload — every sport module's
# `_normalize_plays` drops them, and PR #86's box-score fix rides that same
# shared normalizer. `get_plays_near_timestamp` therefore bypasses the
# normalized path and reads `espn_summary` directly, leaving _normalize_plays
# untouched.
_ESPN_SPORT_PATHS = {
    "nfl": "football/nfl",
    "nba": "basketball/nba",
    "mlb": "baseball/mlb",
    "nhl": "hockey/nhl",
    "wnba": "basketball/wnba",
    "cfb": "football/college-football",
    "cbb": "basketball/mens-college-basketball",
}


def _parse_iso_utc(value):
    """Parse an ISO 8601 timestamp (accepting a trailing 'Z') to an aware UTC datetime."""
    from datetime import datetime, timezone

    s = str(value).strip().replace("Z", "+00:00")
    # Gamma returns hour-only UTC offsets, unsupported by Python 3.9 and 3.10.
    if re.search(r"[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?[+-]\d{2}$", s):
        s += ":00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def get_mock_tick(request_data: dict) -> dict:
    """Deterministic timeline slice from a static mock game file.

    Reads a mock JSON file with a ``timeline`` array and returns the current
    tick chosen by system clock: ``(epoch // interval_seconds) % total_ticks``.
    No state files — the same wall-clock second always maps to the same tick,
    so a poller advances through the timeline as real time passes and loops.

    Params:
        mock_file_path (str): Path to the mock game JSON.
        interval_seconds (int): Seconds each tick is held (default: 5).
    """
    import json
    import time

    params = request_data.get("params", {})
    mock_file_path = params.get("mock_file_path")
    try:
        interval_seconds = int(params.get("interval_seconds") or 5)
    except (TypeError, ValueError):
        return _error("interval_seconds must be an integer")

    if not mock_file_path:
        return _error("mock_file_path is required")
    if interval_seconds <= 0:
        return _error("interval_seconds must be positive")

    try:
        with open(mock_file_path, encoding="utf-8") as fh:
            game = json.load(fh)
    except FileNotFoundError:
        return _error(f"Mock file not found: {mock_file_path}")
    except (OSError, json.JSONDecodeError) as exc:
        return _error(f"Could not read mock file {mock_file_path}: {exc}")

    timeline = game.get("timeline") or []
    total = len(timeline)
    if total == 0:
        return _error(f"Mock file {mock_file_path} has an empty timeline")

    idx = (int(time.time()) // interval_seconds) % total
    tick = timeline[idx]

    data = {
        "game_id": game.get("game_id", ""),
        "sport": game.get("sport", ""),
        "teams": game.get("teams", {}),
        "timestamp": tick.get("timestamp", ""),
        "game_clock": tick.get("game_clock", ""),
        "polymarket_home_price_cents": tick.get("polymarket_home_price_cents"),
        "play_by_play": tick.get("play_by_play", []),
        "tick_index": idx,
        "total_ticks": total,
    }
    return _success(
        data,
        f"Mock tick {idx + 1}/{total} for {game.get('game_id', 'game')} @ {data['polymarket_home_price_cents']}c home.",
    )


def _extract_play(p: dict) -> dict:
    """Pull the fields the explainer needs from a raw ESPN play, defensively.

    Raw play shapes differ by sport (NFL/NBA carry rich ``text``; MLB encodes
    the play in ``type``/``participants``), so every field defaults gracefully.
    """
    ptype = p.get("type") if isinstance(p.get("type"), dict) else {}
    period = p.get("period") if isinstance(p.get("period"), dict) else {}
    clock = p.get("clock") if isinstance(p.get("clock"), dict) else {}
    team = p.get("team") if isinstance(p.get("team"), dict) else {}
    return {
        "id": str(p.get("id", "")),
        "sequence": p.get("sequenceNumber", ""),
        "wallclock": p.get("wallclock", ""),
        "text": p.get("text", ""),
        "type": ptype.get("text", ""),
        # Football has the number alone.
        "period": period.get("displayValue") or {1: "1st", 2: "2nd", 3: "3rd"}.get(period.get("number"), f"{period.get('number') or ''}th".lstrip("th")),
        "game_clock": clock.get("displayValue", ""),
        "home_score": p.get("homeScore", ""),
        "away_score": p.get("awayScore", ""),
        "scoring_play": p.get("scoringPlay", False),
        "team_id": str(team.get("id", "")),
    }


def _summary_plays(summary: dict) -> list[dict]:
    """A game's plays in order. Football's are in its drives, which can repeat the play they turn on."""
    drives = summary.get("drives") or {}
    rows = summary.get("plays") or [
        play
        for drive in [*(drives.get("previous") or []), drives.get("current") or {}]
        for play in drive.get("plays") or []
    ]
    return list({str(play.get("id") or n): play for n, play in enumerate(rows)}.values())


def get_plays_near_timestamp(request_data: dict) -> dict:
    """Plays in the window ``[timestamp - window_seconds, timestamp]``.

    Fetches raw ESPN play-by-play, parses each play's UTC ``wallclock``, and
    returns those landing in the window ending at ``timestamp``. Used to find
    the play(s) responsible for a market move detected at ``timestamp``.

    Source selection: passing ``mock_file_path`` reads the plays embedded in
    the mock game file's timeline (no network); otherwise ``game_id`` selects
    a live fetch of the raw ESPN summary.

    Params:
        sport (str): Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        game_id (str): ESPN event ID (live branch; ignored with mock_file_path).
        timestamp (str): ISO 8601 UTC instant, e.g. '2026-06-30T18:07:00Z'.
        window_seconds (int): Look-back window before timestamp (default: 120).
        mock_file_path (str): Optional mock game JSON; selects the mock branch.
    """
    from datetime import timedelta

    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").lower()
    game_id = params.get("game_id")
    timestamp = params.get("timestamp")
    mock_file_path = params.get("mock_file_path")
    try:
        window_seconds = int(params.get("window_seconds") or 120)
    except (TypeError, ValueError):
        return _error("window_seconds must be an integer")

    if not sport:
        return _error("sport is required")
    if sport not in _ESPN_SPORT_PATHS:
        return _error(f"Unknown sport '{sport}'. Available: {', '.join(sorted(_ESPN_SPORT_PATHS))}")
    if not game_id and not mock_file_path:
        return _error("game_id is required (or pass mock_file_path for the mock branch)")
    if not timestamp:
        return _error("timestamp is required")
    if window_seconds <= 0:
        return _error("window_seconds must be positive")

    try:
        target = _parse_iso_utc(timestamp)
    except (ValueError, TypeError):
        return _error("timestamp must be ISO 8601 UTC, e.g. '2026-06-30T18:07:00Z'")

    window_start = target - timedelta(seconds=window_seconds)

    if mock_file_path:
        # Mock branch: the plays live inside the mock file's timeline ticks
        # (same raw-ESPN play shape the fixtures embed). No network.
        import json

        try:
            with open(mock_file_path, encoding="utf-8") as fh:
                game = json.load(fh)
        except FileNotFoundError:
            return _error(f"Mock file not found: {mock_file_path}")
        except (OSError, json.JSONDecodeError) as exc:
            return _error(f"Could not read mock file {mock_file_path}: {exc}")

        plays_raw = []
        seen_ids = set()
        for tick in game.get("timeline") or []:
            for p in tick.get("play_by_play") or []:
                pid = str(p.get("id", ""))
                if pid and pid in seen_ids:
                    continue
                seen_ids.add(pid)
                plays_raw.append(p)
        source = "mock-file"
        game_id = game_id or game.get("game_id", "")
    else:
        from sports_skills._espn_base import espn_summary

        try:
            data = espn_summary(_ESPN_SPORT_PATHS[sport], str(game_id))
        except Exception as exc:
            return _error(f"Failed to fetch play-by-play for {sport} game {game_id}: {exc}")
        if not data:
            return _error(f"No ESPN summary found for {sport} game {game_id}")

        plays_raw = _summary_plays(data)
        source = "espn-live"
    matched = []
    skipped_no_wallclock = 0
    for p in plays_raw:
        wc = p.get("wallclock")
        if not wc:
            skipped_no_wallclock += 1
            continue
        try:
            t = _parse_iso_utc(wc)
        except (ValueError, TypeError):
            skipped_no_wallclock += 1
            continue
        if window_start <= t <= target:
            matched.append(_extract_play(p))

    matched.sort(key=lambda x: x.get("wallclock", ""))

    return _success(
        {
            "sport": sport,
            "game_id": str(game_id),
            "source": source,
            "timestamp": timestamp,
            "window_seconds": window_seconds,
            "window_start": window_start.isoformat().replace("+00:00", "Z"),
            "window_end": target.isoformat().replace("+00:00", "Z"),
            "plays": matched,
            "count": len(matched),
            "total_plays": len(plays_raw),
            "plays_without_wallclock": skipped_no_wallclock,
        },
        f"Found {len(matched)} play(s) within {window_seconds}s before {timestamp}.",
    )


# ------------------------------------------------------------
# Kalshi game-winner market resolution (shared by get_live_tick
# and resolve_game_market)
# ------------------------------------------------------------

# Kalshi encodes the matchup in the event ticker's tail, e.g.
# "KXMLBGAME-26JUL171335TBBOSG1": date, an OPTIONAL US/Eastern HHMM time, then
# AWAYHOME team codes, then an optional Gn doubleheader suffix. Some series
# omit the time entirely (e.g. WNBA "KXWNBAGAME-26JUL17SEAIND"), so the HHMM
# group is optional; a time-less tail still yields the team pair for matching
# but no start time to disambiguate doubleheaders.
_KALSHI_EVENT_TAIL_RE = re.compile(r"^(\d{2})([A-Z]{3})(\d{2})(\d{4})?([A-Z]+?)(?:G(\d))?$")

# How far a Kalshi market's embedded start may sit from the ESPN game's start
# and still be considered the same game. Wide enough to absorb any same-day
# scheduling difference (including a doubleheader's second game, which is a
# separate candidate anyway), narrow enough to reject a different date.
_MAX_MARKET_START_SKEW = 12 * 3600  # seconds


def _parse_kalshi_event_tail(event_ticker: str):
    """Parse a game event ticker's tail into (start_utc, team_pair, game_num).

    Returns (None, None, None) when the tail doesn't match the dated game
    format, and (None, team_pair, game_num) for a time-less tail (the pair is
    still usable for matching, only start-time disambiguation is lost). The
    embedded time is US/Eastern (Kalshi's convention); it is converted to an
    aware UTC datetime.
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo

    tail = event_ticker.rsplit("-", 1)[-1] if "-" in event_ticker else event_ticker
    m = _KALSHI_EVENT_TAIL_RE.match(tail)
    if not m:
        return None, None, None
    yy, mon, dd, hhmm, pair, game_num = m.groups()
    month = _TICKER_MONTHS.get(mon)
    if month is None:
        return None, pair, game_num
    if hhmm is None:
        # Time-less ticker: keep the pair for matching, skip start-time parse.
        return None, pair, game_num
    try:
        start_et = datetime(
            2000 + int(yy),
            month,
            int(dd),
            int(hhmm[:2]),
            int(hhmm[2:]),
            tzinfo=ZoneInfo("America/New_York"),
        )
    except ValueError:
        return None, pair, game_num
    from datetime import timezone

    return start_et.astimezone(timezone.utc), pair, game_num


def _kalshi_game_search(
    series_ticker: str, query: str, status: str, limit: int = 200, report: dict | None = None
) -> list[dict]:
    """Search one Kalshi series for game markets. Thin seam for tests.

    ``report["gaps"]`` collects why the listing is not whole: a search that failed, or one read only in part.
    """
    from sports_skills.kalshi._connector import _find_markets

    # Every match: a cap would leave this game's market out and call a complete read partial.
    result = _find_markets(
        {
            "params": {
                "series_ticker": series_ticker,
                "query": query,
                "status": status,
                "limit": limit,
            }
        },
        cap=False,
    )
    _record_kalshi(result)
    gap = _kalshi_gap(result) if result.get("status") else result.get("message") or "Kalshi search failed"
    if gap and report is not None:
        report.setdefault("gaps", []).append(gap)
    if not result.get("status"):
        return []
    markets = (result.get("data") or {}).get("markets", [])
    return markets if isinstance(markets, list) else []


def _kalshi_closed_games(series_ticker: str, start_utc) -> list[dict]:
    """The markets of a series that closed within a day of a game's start, in one read. The settled list
    runs to many pages, and Kalshi refuses them (429) when several callers read it at once."""
    from sports_skills.kalshi._connector import get_markets

    start = int(start_utc.timestamp())
    window = {"series_ticker": series_ticker, "min_close_ts": start, "max_close_ts": start + 86400, "limit": 200}
    result = get_markets({"params": window})
    return result["data"]["markets"] if result.get("status") else []


def _unresolved(report: dict) -> None:
    """No market resolved; with a gap in the listing, say the market may be in the part not read."""
    if report.get("gaps"):
        report["reason"] = f"the Kalshi listing was read only in part: {'; '.join(dict.fromkeys(report['gaps']))}"
    return None


def _resolve_kalshi_game_market(
    sport: str,
    home: dict,
    away: dict,
    start_utc,
    statuses: tuple = ("open",),
    report: dict | None = None,
    names: dict | None = None,
    warnings: list | None = None,
    finished: bool = False,
) -> dict | None:
    """Find the Kalshi game-winner market for the HOME team of one ESPN game.

    A ``finished`` game is looked for first among the markets that closed around it.

    A college listing must also pass the board's verdict on ``names`` (the
    teams' ESPN names); each listing it refuses adds one line to ``warnings``.

    Resolution is structural, not fuzzy, because the real Kalshi payload
    defeats title matching twice over: (1) event titles are location-based
    ("Tampa Bay vs Boston"), so a query built from ESPN display names
    ("Tampa Bay Rays Boston Red Sox") never substring-matches; and (2) BOTH
    sides of a winner market share one title ("Tampa Bay vs Boston Winner?"),
    so the home side is only identifiable from the ticker suffix.

    Steps:
      1. Search the sport's KX<SPORT>GAME series with the home team's
         *location* as the keyword (matches Kalshi's location-based titles).
      2. Keep events whose ticker team-pair equals AWAY+HOME (ESPN abbrevs)
         or whose title contains both team locations (covers abbreviation
         divergences like ESPN CHW vs Kalshi CWS).
      3. If several remain (doubleheaders), pick the event whose embedded
         US/Eastern start time is closest to the ESPN start.
      4. The home side is the market whose ticker suffix ends the team pair
         (pair "TBBOS" ends with "BOS" → -BOS is the home market).

    Returns {ticker, event_ticker, title, status, yes_cents, market_start}
    for the home market, or None when no market resolves. When a search
    failed or read its listing only in part, only a market whose start is
    this game's start resolves; ``report["reason"]`` says why another did not.
    """
    report = {} if report is None else report
    game_series = _kalshi_game_series(sport)
    if not game_series:
        return None

    codes = _KALSHI_TEAM_CODES.get(sport, {})
    home_abbr, away_abbr = (
        codes.get(code, code) for code in (str(team.get("abbrev", "")).upper() for team in (home, away))
    )
    # ESPN's location for the Clippers is "LA"; Kalshi writes it out.
    home_loc, away_loc = (
        "los angeles" if place == "la" else place
        for place in (str(team.get("location", "")).lower() for team in (home, away))
    )
    espn_pair = f"{away_abbr}{home_abbr}"

    # Collect matching events across ALL requested statuses before choosing —
    # a doubleheader can split across statuses (game 1 settled, game 2 open),
    # and stopping at the first status that returns anything would pin every
    # lookup to the open game regardless of start time.
    if sport in _COLLEGE and names:
        return _college_home_market(sport, names, start_utc, statuses, warnings)
    events: dict[str, dict] = {}
    closed = _kalshi_closed_games(game_series, start_utc) if finished and start_utc else []
    closed = [m for m in closed if _parse_kalshi_event_tail(m.get("event_ticker", ""))[1] == espn_pair]
    for status in ("settled",) if closed else statuses:
        for m in closed or _kalshi_game_search(game_series, home_loc, status, report=report):
            et = m.get("event_ticker", "")
            ev = events.setdefault(et, {"event_ticker": et, "title": m.get("event_title", ""), "markets": []})
            ev["markets"].append(m)
    if not events:
        return _unresolved(report)

    # The day a Kalshi ticker carries is the game's venue day, as on the board.
    day = _venue_day(start_utc.isoformat()) if start_utc is not None else ""
    candidates = []
    for ev in events.values():
        start, pair, _game_num = _parse_kalshi_event_tail(ev["event_ticker"])
        listed_day = _kalshi_event_date_pair(ev["event_ticker"].rsplit("-", 1)[-1])[0]
        if day and listed_day and listed_day != day:
            continue
        title = str(ev["title"]).lower()
        pair_match = pair == espn_pair if pair else False
        title_match = bool(home_loc) and bool(away_loc) and home_loc in title and away_loc in title
        if not (pair_match or title_match):
            continue
        candidates.append((ev, start, pair, pair_match))

    # The team pair names the game. A title holding both places only stands in for codes
    # the pair does not settle (ESPN's CHW is Kalshi's CWS), never for another club's.
    if any(c[3] for c in candidates):
        candidates = [c for c in candidates if c[3]]
    else:
        candidates = [c for c in candidates if not _names_another_club(sport, c[0], (home, away))]
    candidates = [c[:3] for c in candidates]
    if not candidates:
        return _unresolved(report)

    # Drop candidates whose embedded start is a different day from the ESPN
    # game. The sort below only disambiguates when several candidates survive,
    # so a LONE candidate was previously accepted no matter how far off its
    # date was: asking for a finished game returned the same teams' NEXT game
    # (still the only open market), fusing that price with this game's ESPN
    # frame. Returning nothing is correct here — a clean "no market resolved"
    # beats a plausible tick built from two different games.
    # Time-less tails (start is None) can't be checked and are left in place,
    # so series without an embedded time still resolve.
    # A doubleheader game (Gn) is proven only by its exact start, as on the
    # board: without a start from ESPN it is never proven.
    candidates = [c for c in candidates if _game_number_proven(c[0]["event_ticker"], start_utc)]
    if start_utc is not None:
        candidates = [
            c for c in candidates if c[1] is None or abs((c[1] - start_utc).total_seconds()) <= _MAX_MARKET_START_SKEW
        ]
    if not candidates:
        return _unresolved(report)

    # Doubleheaders: two events share a team pair; the embedded start time
    # disambiguates. Events without a parseable start sort last.
    if len(candidates) > 1 and start_utc is not None:
        candidates.sort(key=lambda c: abs((c[1] - start_utc).total_seconds()) if c[1] else float("inf"))
    event, market_start, pair = candidates[0]
    # The pages not read may hold this game's own market: with a gap, only an exact start proves it.
    if report.get("gaps") and (market_start is None or market_start != start_utc):
        return _unresolved(report)

    # Home side by ticker-suffix structure (never by title — titles are
    # identical for both sides of a winner market).
    best = None
    best_score = 0
    for m in event["markets"]:
        ticker = str(m.get("ticker", ""))
        suffix = ticker.rsplit("-", 1)[-1].upper()
        score = 0
        if suffix == home_abbr:
            score += 2
        if pair and pair.endswith(suffix):
            score += 1
        if score > best_score:
            best, best_score = m, score
    if best is None:
        return _unresolved(report)

    # Prefer the live bid; fall back to last trade for thin or settled books.
    # _price_cents reads either the legacy integer-cent field or the newer
    # *_dollars string form and returns 0-100 cents — the same helper used by
    # get_market_price / get_live_tick — so the winner market keeps one unit
    # and a genuine 1c price is never mistaken for a 0-1 probability.
    from sports_skills.kalshi._connector import _price_cents

    yes_cents = float(_price_cents(best, "yes_bid") or _price_cents(best, "last_price") or 0.0)

    return {
        "ticker": best.get("ticker", ""),
        "event_ticker": event["event_ticker"],
        "title": best.get("title", ""),
        "status": best.get("status", ""),
        "yes_cents": round(yes_cents, 1),
        "market_start": market_start.isoformat().replace("+00:00", "Z") if market_start else None,
    }


def _league_teams(sport: str) -> list[dict]:
    """ESPN's teams of the league, as ``get_teams`` reads them (one cached read); ``[]`` when it cannot be read,
    or the league has no ESPN path here."""
    if sport not in _ESPN_SPORT_PATHS:
        return []
    return _espn_base._team_list(_espn_base.espn_request(_ESPN_SPORT_PATHS[sport], "teams", {"limit": 1000}))


def _names_another_club(sport: str, event: dict, teams: tuple) -> bool:
    """Whether a market of the listing is a club of the league other than the game's two.

    A code is read as ESPN writes it (Kalshi's CWS is ESPN's CHW); one that no club
    of ESPN's team list has, or a list that cannot be read, names no other club.
    """
    path = _ESPN_SPORT_PATHS.get(sport, "")
    aliases = _espn_base._TEAM_CODE_ALIASES.get(path, {})
    kalshi = {v: k for k, v in _KALSHI_TEAM_CODES.get(sport, {}).items()}

    def espn_code(code):
        code = kalshi.get(code.upper(), code).casefold()
        return aliases.get(code, code)

    own = {espn_code(str(team.get("abbrev", ""))) for team in teams}
    others = {espn_code(str(row.get("abbreviation") or "")) for row in _league_teams(sport)} - own
    codes = {espn_code(str(m.get("ticker", "")).rsplit("-", 1)[-1]) for m in event.get("markets") or []}
    return bool(codes & others)


def _college_home_market(sport: str, names: dict, start_utc, statuses: tuple, warnings: list | None) -> dict | None:
    """The resolver's college home market: the priced contract of the game's answer, read from its whole day."""
    from sports_skills.kalshi._connector import _price_cents

    start = start_utc.isoformat().replace("+00:00", "Z") if start_utc else ""
    identity = {side: dict(names[side]) for side in ("away", "home")}
    identity.update(start=start, start_utc=start_utc, dates=_calendar_days(start), venue_date=_venue_day(start))
    identity["event_id"] = str(names.get("event_id") or "")
    answer = _college_answer(sport, identity, statuses)
    if warnings is not None:
        warnings.extend(answer["refused"].values())
        if answer["error"]:
            warnings.append(f"Kalshi search failed: {answer['error']}")
    priced = _college_contracts(answer)
    if not priced:
        return None
    best, event = priced["home"], priced["event"]
    market_start = _parse_kalshi_event_tail(event["event_ticker"])[0]
    yes_cents = float(_price_cents(best, "yes_bid") or _price_cents(best, "last_price") or 0.0)
    return {
        "ticker": best.get("ticker", ""),
        "event_ticker": event["event_ticker"],
        "title": best.get("title", ""),
        "status": best.get("status", ""),
        "yes_cents": round(yes_cents, 1),
        "market_start": market_start.isoformat().replace("+00:00", "Z") if market_start else None,
    }


def _espn_game_frame(sport: str, event_id: str) -> tuple[dict | None, str]:
    """Read teams, clock, state, and start time from the raw ESPN summary header.

    Returns (frame, error_message); exactly one is set. The frame's team
    entries carry abbrev/name/location — location is what Kalshi titles use.
    """
    from sports_skills._espn_base import espn_summary

    try:
        summary = espn_summary(_ESPN_SPORT_PATHS[sport], str(event_id))
    except Exception as exc:
        return None, f"Failed to fetch ESPN summary for {sport} game {event_id}: {exc}"
    if not summary:
        return None, f"No ESPN summary found for {sport} game {event_id}"

    header = summary.get("header", {}) or {}
    competitions = header.get("competitions", []) or []
    comp = competitions[0] if competitions else {}

    teams: dict = {}
    names: dict = {}  # ESPN's names for the college verdict
    for c in comp.get("competitors", []) or []:
        team = c.get("team", {})
        if isinstance(team, list):
            team = team[0] if team else {}
        entry = {
            "abbrev": team.get("abbreviation", ""),
            "name": team.get("displayName", team.get("name", "")),
            "location": team.get("location", ""),
        }
        if c.get("homeAway") in ("home", "away"):
            teams[c["homeAway"]] = entry
            espn = {
                "name": entry["name"],
                "abbreviation": str(entry["abbrev"]).upper(),
                "location": entry["location"],
                "mascot": team.get("name", "") if "displayName" in team else "",
                "short_name": team.get("shortDisplayName", ""),
            }
            names[c["homeAway"]] = {**espn, "names": _team_names(espn)}

    if "home" not in teams or "away" not in teams:
        return None, f"Could not determine home/away teams from ESPN summary for {sport} game {event_id}"

    status_type = comp.get("status", {}).get("type", {})
    start_utc = None
    if comp.get("date"):
        try:
            start_utc = _parse_iso_utc(comp["date"])
        except (ValueError, TypeError):
            start_utc = None

    return (
        {
            "teams": teams,
            "game_clock": status_type.get("shortDetail", ""),
            "game_state": status_type.get("state", ""),
            "start_utc": start_utc,
            "names": {**names, "event_id": event_id},
        },
        "",
    )


@_one_kalshi_budget
@_kalshi_gap_scope
def resolve_game_market(request_data: dict) -> dict:
    """Resolve one ESPN game to its Kalshi game-winner market (home side).

    Used by the live tick (open markets) and by the finished-game replay
    runner, which needs the settled market's ticker to pull candlesticks.

    Params:
        sport (str): Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        event_id (str): ESPN event ID.
        status (str): 'open', 'settled', 'closed', or 'any' (default) —
            'any' tries open → settled → closed until one resolves.
    """
    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").lower()
    event_id = params.get("event_id")
    status = str(params.get("status") or "any").lower()

    if not sport:
        return _error("sport is required")
    if sport not in _ESPN_SPORT_PATHS:
        return _error(f"Unknown sport '{sport}'. Available: {', '.join(sorted(_ESPN_SPORT_PATHS))}")
    if not event_id:
        return _error("event_id is required")
    if status not in ("open", "settled", "closed", "any"):
        return _error("status must be 'open', 'settled', 'closed', or 'any'")

    frame, err = _espn_game_frame(sport, str(event_id))
    if frame is None:
        return _error(err)

    statuses = ("open", "settled", "closed") if status == "any" else (status,)
    found: dict = {}
    warnings: list[str] = []
    market = _resolve_kalshi_game_market(
        sport, frame["teams"]["home"], frame["teams"]["away"], frame["start_utc"], statuses, found, frame["names"], warnings,
        finished=frame["game_state"] == "post" and status in ("any", "settled"),
    )
    if market is None:
        home = frame["teams"]["home"]
        away = frame["teams"]["away"]
        return _error(
            f"No Kalshi game-winner market resolved for {away['name']} @ {home['name']} "
            f"(searched {_kalshi_game_series(sport) or '?'}, statuses {', '.join(statuses)})"
            + (f": {found['reason']}." if found.get("reason") else "."),
            {"warnings": warnings} if warnings else None,
        )

    return _success(
        {
            "sport": sport,
            "game_id": str(event_id),
            "teams": frame["teams"],
            "game_state": frame["game_state"],
            "game_clock": frame["game_clock"],
            "espn_start": frame["start_utc"].isoformat().replace("+00:00", "Z") if frame["start_utc"] else None,
            "kalshi_ticker": market["ticker"],
            "kalshi_event_ticker": market["event_ticker"],
            "market_status": market["status"],
            "market_start": market["market_start"],
            "home_yes_cents": market["yes_cents"],
            **({"warnings": warnings} if warnings else {}),
        },
        f"Resolved {sport} game {event_id} to Kalshi market {market['ticker']} "
        f"({market['status']}, home yes {market['yes_cents']}c).",
    )


@_one_kalshi_budget
@_kalshi_gap_scope
def get_live_tick(request_data: dict) -> dict:
    """Live market tick for an in-progress game — Kalshi home price + ESPN frame.

    Pulls teams and the current game clock from the ESPN summary and the home
    team's win-probability from Kalshi, and returns them in the SAME top-level
    shape as ``get_mock_tick`` so the watcher and explainer are unchanged — the
    one difference is the source-neutral price key ``home_price_cents`` (plus
    ``price_source`` and ``kalshi_ticker``) instead of the mock's
    ``polymarket_home_price_cents``. ``game_id`` is the ESPN event id so
    ``get_plays_near_timestamp`` can fetch plays for the same game.

    Params:
        sport (str): Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        event_id (str): ESPN event ID.
    """
    from datetime import datetime, timezone

    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").lower()
    event_id = params.get("event_id")

    if not sport:
        return _error("sport is required")
    if sport not in _ESPN_SPORT_PATHS:
        return _error(f"Unknown sport '{sport}'. Available: {', '.join(sorted(_ESPN_SPORT_PATHS))}")
    if not event_id:
        return _error("event_id is required")

    # Teams + game clock from the raw ESPN summary header (same source
    # get_plays_near_timestamp reads, so both functions agree on the game).
    frame, err = _espn_game_frame(sport, str(event_id))
    if frame is None:
        return _error(err)

    home = frame["teams"]["home"]
    away = frame["teams"]["away"]

    found: dict = {}
    warnings: list[str] = []
    market = _resolve_kalshi_game_market(sport, home, away, frame["start_utc"], ("open",), found, frame["names"], warnings)
    if market is None:
        return _error(
            f"No Kalshi game-winner market resolved for {away['name']} @ {home['name']} "
            f"(searched {_kalshi_game_series(sport) or '?'}, status open)"
            + (f": {found['reason']}." if found.get("reason") else "."),
            {"warnings": warnings} if warnings else None,
        )

    timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    # The returned teams keep the mock tick's {abbrev, name} entries.
    teams = {side: {"abbrev": t["abbrev"], "name": t["name"]} for side, t in frame["teams"].items()}

    data = {
        "sport": sport,
        "game_id": str(event_id),
        "teams": teams,
        "timestamp": timestamp,
        "game_clock": frame["game_clock"],
        "home_price_cents": market["yes_cents"],
        "price_source": "kalshi",
        "kalshi_ticker": market["ticker"],
    }
    if warnings:
        data["warnings"] = warnings
    return _success(
        data,
        f"Live tick for {away['name']} @ {home['name']} @ {market['yes_cents']}c home (kalshi {market['ticker']}).",
    )


# ------------------------------------------------------------
# Why a price moved: the swings beside the plays
# ------------------------------------------------------------

_SWING = 0.04  # the smallest turn, of 1, that counts as a swing
_SWINGS_SHOWN = 5
_SWING_PLAYS = 8
_PLAY_LAG = 60  # seconds a play's stamp and the price's reaction can be apart, either way
_FINE_WINDOW = 2 * 86400  # minute prices up to here, hourly for longer


def _whole_percent(price: float) -> int:
    return math.floor(price * 100 + 0.5 + 1e-9)


def _price_reading(point: tuple[int, float]) -> dict:
    return {"timestamp": point[0], "chance": f"{_whole_percent(point[1])}%"}


def _without_stray_prints(points: list[tuple[int, float]]) -> list[tuple[int, float]]:
    """A lone price far from two neighbours that agree is one odd trade, not a move."""
    return [
        point
        for n, point in enumerate(points)
        if not (
            0 < n < len(points) - 1
            and abs(points[n - 1][1] - points[n + 1][1]) < _SWING
            and min(abs(point[1] - points[n - 1][1]), abs(point[1] - points[n + 1][1])) >= 2 * _SWING
        )
    ]


def _swings(points: list[tuple[int, float]]) -> list[tuple[tuple[int, float], tuple[int, float]]]:
    """The legs between turning points: a leg ends where the price has come back by at least ``_SWING``."""
    legs: list = []
    if not points:
        return legs
    low = high = pivot = extreme = points[0]
    rising = None
    for point in points[1:]:
        if rising is None:
            low = point if point[1] <= low[1] else low
            high = point if point[1] >= high[1] else high
            if high[1] - low[1] >= _SWING - 1e-9:
                rising = high[0] > low[0]
                pivot, extreme = (low, high) if rising else (high, low)
            continue
        step = (point[1] - extreme[1]) * (1 if rising else -1)
        if step >= 0:
            extreme = point
        elif step <= -_SWING + 1e-9:
            legs.append((pivot, extreme))
            pivot, extreme, rising = extreme, point, not rising
    if rising is not None:
        legs.append((pivot, extreme))
    return legs


def _score_line(play: dict | None, codes: tuple[str, str]) -> str:
    away, home = (play["away_score"] or 0, play["home_score"] or 0) if play else (0, 0)
    return f"{codes[0]} {away}, {codes[1]} {home}"


def _swing_view(leg, plays: list[tuple[int, dict]], codes: tuple[str, str]) -> dict:
    (start, before), (end, after) = leg
    first, last = start - _PLAY_LAG, end + _PLAY_LAG
    during = [play for stamp, play in plays if first <= stamp <= last]
    earlier = [play for stamp, play in plays if stamp < first]
    shown = during
    if len(during) > _SWING_PLAYS:
        # A long swing: what scored, then the latest others that fit.
        scored = [play for play in during if play["scoring_play"]][-_SWING_PLAYS:]
        others = [play for play in during if not play["scoring_play"]]
        kept = scored + others[len(others) - (_SWING_PLAYS - len(scored)) :]
        shown = [play for play in during if any(play is one for one in kept)]
    return {
        "from": _price_reading(leg[0]),
        "to": _price_reading(leg[1]),
        "points": _whole_percent(after) - _whole_percent(before),
        **(
            {
                "score_before": _score_line(earlier[-1] if earlier else None, codes),
                "score_after": _score_line((during or earlier)[-1], codes),
            }
            if during or earlier
            else {}
        ),
        "plays": [
            {
                "clock": " ".join(filter(None, (play["game_clock"], play["period"]))),
                "text": play["text"] or play["type"],
                **({"scored": True} if play["scoring_play"] else {}),
            }
            for play in shown
        ],
        **({"plays_left_out": len(during) - len(shown)} if len(during) > len(shown) else {}),
    }


def _games_of_day(params: dict, finished: list[dict]) -> tuple[dict | None, list[dict], list[str], list[dict]]:
    """``_slate_contracts`` of a team's day. A US evening game is on the next day for a reader in Europe:
    with no game of the team on the date asked, the day before is read for one that starts on that date in UTC."""
    answer = _slate_contracts(params, finished)
    err, games, _, _ = answer
    try:
        day = datetime.strptime(str(params.get("date")), "%Y-%m-%d").date()
    except ValueError:
        return answer
    # The team's own games decide: "Texas" finds North Texas on the day, not the Longhorns the evening before.
    mine, done, _, unsure = _one_team(params["sport"], params["query"], params.get("date"), games, finished)
    if err or mine or done or unsure:
        return answer
    over: list[dict] = []
    err, games, warnings, skipped = _slate_contracts({**params, "date": str(day - timedelta(days=1))}, over)
    if err:
        return answer
    finished.extend(game for game in over if game["identity"]["start_utc"].date() == day)
    return None, [game for game in games if game["identity"]["start_utc"].date() == day], warnings, skipped


def _preview_side(summary: dict, team: dict, hurt: list[dict]) -> dict:
    """One team's half of a game page before the game: records, averages, form, leaders, injuries."""
    team_id = str(team.get("id"))

    def of_team(rows):
        return next((row for row in rows or [] if str((row.get("team") or row).get("id")) == team_id), {})

    competition = ((summary.get("header") or {}).get("competitions") or [{}])[0]
    records = of_team([{"team": {"id": side.get("id")}, **side} for side in competition.get("competitors") or []])
    form = []
    for event in of_team(summary.get("lastFiveGames")).get("events") or []:
        result = {"W": "beat", "L": "lost to"}.get(event.get("gameResult"), "drew with")
        opponent, place = (event.get("opponent") or {}).get("displayName", ""), "away" if event.get("atVs") == "@" else "home"
        form.append({"date": event.get("gameDate"), "game": f"{result} {opponent} {event.get('score')}, {place}"})
    leaders = [
        f"{row.get('displayName')}: {(top[0].get('athlete') or {}).get('displayName')}, {top[0].get('displayValue')}"
        for row in of_team(summary.get("leaders")).get("leaders") or []
        if (top := row.get("leaders"))
    ]
    return {
        "name": team.get("name"),
        "records": {row.get("type"): row.get("summary") or row.get("displayValue") for row in records.get("record") or []}
        or {"total": team.get("record")},
        "season": {
            row.get("label") or row.get("name"): row.get("displayValue")
            for row in of_team((summary.get("boxscore") or {}).get("teams")).get("statistics") or []
        },
        "last_games": form,
        "leaders": leaders,
        "injuries": [
            f"{row['name']} ({row['position']}): {row['status']}" + (f", {row['type']}" if row["type"] else "")
            for club in hurt
            if club["team_id"] == team_id
            for row in club["injuries"]
        ],
    }


def _preview_markets(game: dict) -> dict:
    """One game's winner market on each venue, and Kalshi's main spread and total, one market each."""
    sport, identity, contracts = game["identity"]["sport"], game["identity"], game.get("contracts") or {}
    kalshi, polymarket = [], []
    if event := (contracts.get("kalshi") or {}).get("event_ticker"):
        series, meeting = event.split("-", 1)
        kalshi = [row for row in _search_kalshi("", sport, series_ticker=series) if row["event_ticker"] == event]
        lines = get_game_lines(
            {"params": {"sport": sport, "query": identity["home"]["name"], "date": identity["venue_date"]}}
        )
        for row in (lines.get("data") or {}).get("kalshi") or []:
            main = (row.get("main_line") or {}).get("title")
            named = [market for market in row["markets"] if market["title"] == main]
            if named and row["event_ticker"].split("-", 1)[-1] == meeting:
                kalshi.append({**{key: row[key] for key in row if key != "main_line"}, "markets": named})
    if market_id := (contracts.get("polymarket") or {}).get("market_id"):
        rows = _search_polymarket(_matchup_query(identity), sport)
        polymarket = [row for row in rows if row["market_id"] == market_id][:1]
    return {"kalshi_markets": kalshi, "polymarket_markets": polymarket}


@_one_kalshi_budget
@_kalshi_gap_scope
def get_game_preview(request_data: dict) -> dict:
    """Everything a preview of one game needs, in one call.

    Both teams' records, season averages, last games, leaders and injuries, their earlier
    meetings this season, and its markets: the winner on each venue, the main spread and total.

    Params:
        sport (str): Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        query (str): One team, or both ("Timberwolves at Warriors").
        date (str): Optional YYYY-MM-DD, for a game that is not on the current slate.
    """
    from sports_skills._espn_base import espn_summary

    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").lower()
    query = str(params.get("query") or "").strip()
    date = params.get("date") or None
    if sport not in _ESPN_SPORT_PATHS:
        return _error(f"Unknown sport '{sport}'. Available: {', '.join(sorted(_ESPN_SPORT_PATHS))}")
    if not query or _nameless_side(sport, query) == query:
        # "???" or "!!" names no team, as "" does not.
        return _error("query is required: one of the two teams")
    if nameless := _nameless_side(sport, query):
        return _error(f"No team can be read from {nameless!r} in {query!r}: name each team, or only one.")
    finished: list[dict] = []
    err, games, warnings, _ = _games_of_day({"sport": sport, "query": query, "date": date}, finished)
    if err:
        return _error(err["message"])
    games, finished, _, unsure = _one_team(sport, query, date, games, finished)
    if unsure:
        return _error(unsure)
    if not games:
        if finished:
            return _error(f"{_matchup(finished[-1])} is over, so there is nothing to preview. For a later game pass its date.")
        return _error(f"No {sport.upper()} game of '{query}' on this slate. For another day pass its date.")
    game = games[0]
    identity = game["identity"]
    calls = [
        functools.partial(espn_summary, _ESPN_SPORT_PATHS[sport], str(game["event_id"])),
        functools.partial(_preview_markets, game),
    ]
    # The game page names five injured players a team at most; the league's report names them all.
    report = getattr(_load_sport_module(sport), "get_injuries", None)
    if report:
        calls.append(report)
    (summary, _), (markets, exc), *reports = _run_parallel(calls)
    notes = []
    hurt = ((reports[0][0] or {}).get("data") or {}).get("teams") if reports else None
    if hurt:
        notes.append("A player who is not in injuries is not confirmed healthy.")
    else:
        notes.append("No injury report could be read for this game, so nothing here says who is out.")
    if not summary:
        notes.append("The game page could not be read, so form, averages and earlier meetings are missing.")
        summary = {}
    if exc is not None or not any(markets.values()):
        notes.append(" ".join(["No market could be read for this game.", *(game.get("notes") or [])]))
        markets = {}
    meetings = []
    for series in summary.get("seasonseries") or []:
        for event in series.get("events") or []:
            if event.get("status") == "post" and not any(event.get("date") == one["date"] for one in meetings):
                sides = sorted(event.get("competitors") or [], key=lambda side: -(_finite(side.get("score")) or 0))
                score = ", ".join(f"{(side.get('team') or {}).get('displayName')} {side.get('score')}" for side in sides)
                meetings.append({"date": event.get("date"), "score": score})
    started = game.get("status") in _STARTED
    if started:
        notes.append("The game is under way, so its prices follow the score.")
    codes = (identity["away"]["abbreviation"], identity["home"]["abbreviation"])
    data = {
        "matchup": _matchup(game),
        "sport": sport,
        "event_id": game["event_id"],
        "start_time": game.get("start_time"),
        "status": game.get("status"),
        **({"score": f"{codes[0]} {game['away'].get('score')}, {codes[1]} {game['home'].get('score')}"} if started else {}),
        "venue": ((summary.get("gameInfo") or {}).get("venue") or {}).get("fullName"),
        "broadcasts": game.get("broadcasts") or [],
        **({"event_note": game["event_note"]} if game.get("event_note") else {}),
        "away": _preview_side(summary, game["away"], hurt or []),
        "home": _preview_side(summary, game["home"], hurt or []),
        "past_meetings": meetings,
        **{key: rows for key, rows in markets.items() if rows},
        "prices_read_at": _utc_now().isoformat(timespec="seconds"),
        "notes": notes,
    }
    return _success_partial(data, warnings, f"Preview of {_matchup(game)}")


def _side_ids(game: dict) -> dict:
    return {side: str((game.get(side) or {}).get("id") or "") for side in ("home", "away")}


def _one_team(sport: str, query: str, date, games: list[dict], finished: list[dict]) -> tuple:
    """``(games, finished, team id, why)``: the games of the one team the query names, or why it names several.

    The league's list is read as ``get_teams`` reads it: "Ohio State" is Ohio State, not every "State",
    and the games kept are its own (none, when it does not play). "New York" is either club, so a day
    both play is asked back. A name the list cannot place ("Indy Pacers", "Lakers vs Grizzlies") keeps
    the games found, unless they are of several teams it names.
    """
    path = _ESPN_SPORT_PATHS[sport]
    rows = _league_teams(sport)
    found, near = _espn_base.match_team(path, query, rows) if rows else (None, [])
    if found:
        mine = [[g for g in pool if str(found["id"]) in _side_ids(g).values()] for pool in (games, finished)]
        return *mine, str(found["id"]), ""
    fits = {}
    for game in games + finished:
        side = _side_named(query, game["identity"])
        sides = [side] if side else [s for s in ("home", "away") if _games_of(query, [{s: game[s]}], sport)]
        fits.update((_side_ids(game)[s], game[s].get("name")) for s in sides)
    if len(near) > 1:
        # The schedule was read already for the games found; this read comes from its cache.
        near_ids = {str(t["id"]) for t in near}
        for game in _fetch_schedule(sport, date or None):
            fits.update((i, game[s].get("name")) for s, i in _side_ids(game).items() if i in near_ids)
    fits.pop("", None)
    if len(fits) > 1:
        teams = ", ".join(sorted(map(str, fits.values())))
        return games, finished, "", f"'{query}' fits more than one {sport.upper()} team that plays: {teams}. Which one?"
    return games, finished, "", ""


@_one_kalshi_budget
@_kalshi_gap_scope
def explain_price_move(request_data: dict) -> dict:
    """Why a team's chance to win moved: each swing of its price, with the plays that happened during it.

    Finds the team's game and its winner market, reads the price minute by minute and the
    play-by-play, and lines them up. One call for "why did the Chiefs drop?".

    Params:
        sport (str): Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        query (str): The team whose price moved.
        venue (str): 'polymarket' (default) or 'kalshi'. The other is used when it lacks the game.
        since: Optional Unix timestamp or ISO 8601 where the move began. Default: the start of
            the game, or a day ago before it.
        date (str): Optional YYYY-MM-DD, for a game that is not on the current slate.
    """
    from sports_skills._espn_base import espn_summary

    params = request_data.get("params", {})
    sport = str(params.get("sport") or "").lower()
    query = str(params.get("query") or "").strip()
    venue = str(params.get("venue") or "polymarket").lower()
    if sport not in _ESPN_SPORT_PATHS:
        return _error(f"Unknown sport '{sport}'. Available: {', '.join(sorted(_ESPN_SPORT_PATHS))}")
    if not query:
        return _error("query is required: the team whose price moved")
    if venue not in ("kalshi", "polymarket"):
        return _error("venue must be 'kalshi' or 'polymarket'")
    try:
        since = _parse_at_time(params.get("since"))
    except ValueError:
        return _error("since must be a Unix timestamp or ISO 8601 datetime")

    finished: list[dict] = []
    err, games, warnings, _ = _games_of_day({"sport": sport, "query": query, "date": params.get("date")}, finished)
    if err:
        return _error(err["message"])
    games, finished, team_id, unsure = _one_team(sport, query, params.get("date"), games, finished)
    if unsure:
        return _error(unsure)
    over = not games
    if over and not finished:
        return _error(f"No {sport.upper()} game of '{query}' on this slate. For another day pass its date.")
    game = finished[-1] if over else next((g for g in games if g.get("status") in _STARTED), games[0])
    identity = game["identity"]
    side = next((s for s, i in _side_ids(game).items() if team_id and i == team_id), None)
    side = side or _side_named(query, identity) or next((s for s in ("home", "away") if _games_of(query, [{s: game[s]}], sport)), "home")
    contracts = game.get("contracts") or {}
    if over:
        # The venues list open markets only; Kalshi's settled one still has its prices.
        settled = resolve_game_market({"params": {"sport": sport, "event_id": game["event_id"]}})
        contracts = {"kalshi": {"home": settled["data"]["kalshi_ticker"]}} if settled.get("status") else {}
    names = {"kalshi": "Kalshi", "polymarket": "Polymarket"}
    notes = []
    if venue not in contracts:
        if not contracts:
            return _error(
                f"No winner market found for {_matchup(game)}. {' '.join(game.get('notes') or [])}".strip(),
                {"warnings": warnings} if warnings else None,
            )
        asked, venue = venue, next(iter(contracts))
        notes.append(f"{names[asked]} has no {'price history' if over else 'open market'} for this game here, so these are {names[venue]}'s prices.")
    contract = contracts[venue]
    flip = side not in contract  # only the home side of a finished game's market is known

    now = int(time.time())
    begins = int(identity["start_utc"].timestamp())
    started = over or game.get("status") in _STARTED
    # A start of only minutes ago is the time of the question, not of the move.
    since = since if since is not None and since < now - 900 else (begins - 600 if started else now - 86400)
    until = min(now, begins + 6 * 3600) if over else now
    source = {("token_id" if venue == "polymarket" else "ticker"): contract["home" if flip else side]}
    window = {"start_time": since, "end_time": until, "interval": "1m" if until - since <= _FINE_WINDOW else "1h"}
    calls = [functools.partial(get_price_history, {"params": {"venue": venue, **source, **window}})]
    if started:
        calls.append(functools.partial(espn_summary, _ESPN_SPORT_PATHS[sport], str(game["event_id"])))
    results = _run_parallel(calls)
    history, exc = results[0]
    if exc is not None or not history.get("status"):
        return _error(f"The price history could not be read: {exc or history.get('message')}")
    points = [(p["timestamp"], 1 - p["price"] if flip else p["price"]) for p in history["data"]["points"]]
    if not points:
        return _error(f"{names[venue]} has no prices for this game in that window.")
    points = _without_stray_prints(points)

    codes = (identity["away"]["abbreviation"], identity["home"]["abbreviation"])
    plays: list[tuple[int, dict]] = []
    if started:
        summary, exc = results[1]
        for row in _summary_plays(summary or {}):
            try:
                plays.append((int(_parse_iso_utc(row.get("wallclock")).timestamp()), _extract_play(row)))
            except (ValueError, TypeError):
                continue
        plays.sort(key=lambda play: play[0])
        if not plays:
            notes.append("The play-by-play could not be read, so nothing here says what caused a swing.")

    # Before the first play nothing on the field can have moved it.
    kickoff = min(begins, plays[0][0]) if plays else begins
    before = [point for point in points if point[0] <= kickoff]
    during = before[-1:] + [point for point in points if point[0] > kickoff] if started else []
    swings = [{**_swing_view(leg, [], codes), "before_the_game": True} for leg in _swings(before)]
    swings += [_swing_view(leg, plays, codes) for leg in _swings(during)]
    if len(swings) > _SWINGS_SHOWN:
        # The biggest ones and the latest, in the order they happened.
        biggest = sorted(swings[:-1], key=lambda swing: abs(swing["points"]), reverse=True)[: _SWINGS_SHOWN - 1]
        notes.append(f"{len(swings) - _SWINGS_SHOWN} smaller swings are left out.")
        swings = [swing for swing in swings if swing is swings[-1] or any(swing is one for one in biggest)]
    if not started:
        notes.append("The game has not started, so no play explains a move: look at news and injuries from that time.")
    if not swings:
        notes.append(f"The price never moved {_whole_percent(_SWING)} points or more in this window.")

    team = identity[side]["name"]
    first, last = _price_reading(points[0]), _price_reading(points[-1])
    data = {
        "matchup": _matchup(game),
        "event_id": game["event_id"],
        "status": game.get("status"),
        "status_detail": game.get("status_detail"),
        **({"score": f"{codes[0]} {game['away'].get('score')}, {codes[1]} {game['home'].get('score')}"} if started else {}),
        "team": team,
        "venue": venue,
        "from": first,
        **({"when_the_game_started": _price_reading(before[-1])} if started and before else {}),
        "last" if over else "now": last,
        "swings": swings,
        **({"note": " ".join(notes)} if notes else {}),
    }
    return _success_partial(
        data,
        warnings,
        f"{team} to win on {names[venue]}: {first['chance']} to {last['chance']}, with {len(swings)} swing(s).",
    )
