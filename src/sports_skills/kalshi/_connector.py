"""Kalshi prediction market API client — public read-only endpoints.

Wraps the Kalshi Trade API v2 for market data discovery.
No authentication required for public endpoints.
Uses stdlib only (urllib, json, threading).
"""

import contextlib
import contextvars
import itertools
import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

from sports_skills import _replay, _shared_cache, _tls
from sports_skills._espn_base import _summarize_http_error

# ============================================================
# Configuration
# ============================================================

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

# ============================================================
# Module-Level Cache (TTL-based)
# ============================================================

_cache = {}
_cache_lock = threading.Lock()


def _cache_get(key, wait=False):
    with _cache_lock:
        entry = _cache.get(key)
        if entry is not None:
            value, expiry = entry
            if time.monotonic() <= expiry:
                return value
            del _cache[key]
    # Each CLI call is a new process: fall back to the cache other processes filled.
    # With wait=True only one process fetches a missing key; the rest wait for it.
    if wait:
        return _shared_cache.get_or_wait(f"kalshi:{key}")
    return _shared_cache.get(f"kalshi:{key}")


def _cache_set(key, value, ttl=300):
    # Stored as is: the one caller, _request, owns this freshly decoded value and hands out copies.
    with _cache_lock:
        if len(_cache) > 500:
            now = time.monotonic()
            expired = [k for k, (_, exp) in _cache.items() if now > exp]
            for k in expired:
                del _cache[k]
        _cache[key] = (value, time.monotonic() + ttl)
    _shared_cache.put(f"kalshi:{key}", value, ttl)


# ============================================================
# Rate Limiter (Token Bucket)
# ============================================================


class _RateLimiter:
    def __init__(self, max_tokens=10, refill_rate=10.0):
        self.max_tokens = max_tokens
        self.tokens = max_tokens
        self.refill_rate = refill_rate
        self.last_refill = time.monotonic()
        self.lock = threading.Lock()

    def acquire(self):
        with self.lock:
            now = time.monotonic()
            elapsed = now - self.last_refill
            self.tokens = min(self.max_tokens, self.tokens + elapsed * self.refill_rate)
            self.last_refill = now
            if self.tokens >= 1:
                self.tokens -= 1
                return
        time.sleep(max(0, (1 - self.tokens) / self.refill_rate))
        self.acquire()


_rate_limiter = _RateLimiter(max_tokens=10, refill_rate=10.0)


# ============================================================
# HTTP Helpers
# ============================================================

_USER_AGENT = "sports-skills/0.1 (Python; stdlib)"


def _json_copy(value):
    """A copy of a decoded reply that shares no dict or list with it."""
    if type(value) is dict:
        return {key: _json_copy(item) for key, item in value.items()}
    if type(value) is list:
        return [_json_copy(item) for item in value]
    return value


def _cache_key(endpoint, params):
    return f"kalshi:{endpoint}:{json.dumps(params or {}, sort_keys=True)}"


#: The budget a request about to be sent is charged to (set by ``_request_page``).
_SEND_BUDGET = contextvars.ContextVar("kalshi_send_budget", default=None)
#: The pages being read now: cache key -> the ``_Flight`` reading it. A record lives
#: only while its request (and its retries) is under way; none outlives it.
_flights = {}
_flights_guard = threading.Lock()
#: The page keys this thread is reading now: a read of the same page from inside it
#: (a replay hook, a nested search) fetches directly instead of waiting on itself.
_leading = threading.local()

#: Seconds one transport attempt may take (``urlopen``'s timeout).
_TRANSPORT_TIMEOUT = 30
#: The pauses before each retry after a 429.
_RETRY_WAITS = (1, 2)
#: Longest a caller waits on another's read of the same page: one request and its
#: 429 retries. Past it the page counts as failed for that caller.
_FLIGHT_WAIT = _TRANSPORT_TIMEOUT * (1 + len(_RETRY_WAITS)) + sum(_RETRY_WAITS)

#: What ``_request`` returns when the budget it is charged to has no request left:
#: nothing was sent. Never a reply (a reply of ``null`` is a failed page).
_UNSENT = type("_Unsent", (), {"__repr__": lambda self: "<unsent>", "__bool__": lambda self: False})()


class _Flight:
    """One read of one page, and its outcome for every caller who waited on it."""

    _numbers = itertools.count()

    def __init__(self):
        self.done = threading.Event()
        #: Later reads of a page have higher numbers: an older outcome never overrides a newer one.
        self.number = next(self._numbers)
        self.result = None
        self.error = None
        #: The reader stopped because its own budget ran out: the page did not fail.
        self.unsent = False


def _settle(budget, key, flight):
    """Record ``flight``'s outcome for the call ``budget`` belongs to; under ``_flights_guard``.

    A failure is kept for the call's other reads of the page; a success clears it. Only
    the newest read counts: a caller that saw an older failure late does not undo a success.
    """
    if budget is None or flight.unsent or flight.error is not None:
        return
    if flight.number <= budget.settled.get(key, -1):
        return
    budget.settled[key] = flight.number
    if _check_error(flight.result):
        budget.failed[key] = flight.result
    else:
        budget.failed.pop(key, None)


def _request_page(endpoint, params, ttl, budget):
    """``_request`` for one page of a listing, or ``_UNSENT`` when ``budget`` has no request left.

    The budget counts requests sent (each retry after a 429 too), never replies read
    from the cache: a page this call, or another, already read is free. Callers that
    want a page while another reads it wait for that read and share its outcome, the
    reply or the failure, charged nothing; a caller arriving after it ended sends again.
    A reader that stopped on its own budget hands the page to a waiter that has some.
    Within one call, a page that failed is not sent again: the call's other reads of
    it get the same failure, unless the page has since been read (and cached).
    """
    return _share_page(_cache_key(endpoint, params), endpoint, params, ttl, budget)


def _share_page(key, endpoint, params, ttl, budget):
    leading = _leading.__dict__.setdefault("keys", set())
    if key in leading:  # this thread is reading the page already: read it, do not wait on itself
        return _send_page(endpoint, params, ttl, budget)
    deadline = time.monotonic() + _FLIGHT_WAIT  # the whole wait, across hand-overs
    while True:
        # One step: the call's failure, the cache, a read under way, else this caller reads.
        # Split, another reader of the call could fail the page in between and this one send again.
        with _flights_guard:
            failed = budget.failed.get(key) if budget is not None else None
            if failed is not None and _cache_get(key) is None:  # a page read since is read from the cache
                return _json_copy(failed)
            flight = _flights.get(key)
            lead = flight is None
            if lead:
                flight = _flights[key] = _Flight()
        if lead:
            leading.add(key)
            try:
                result = _send_page(endpoint, params, ttl, budget)
                flight.unsent = result is _UNSENT or (isinstance(result, dict) and bool(result.get("unsent_retry")))
                flight.result = result if result is _UNSENT else _json_copy(result)  # the waiters' own copy
                return result
            except BaseException as e:
                flight.error = e
                raise
            finally:
                leading.discard(key)
                try:
                    with _flights_guard:
                        if _flights.get(key) is flight:
                            del _flights[key]
                        _settle(budget, key, flight)
                except Exception as e:  # never strand the waiters: they get a failure at once
                    flight.result, flight.unsent = {"error": True, "message": f"Kalshi page not read: {e}"}, False
                finally:
                    flight.done.set()
        if not flight.done.wait(max(0.0, deadline - time.monotonic())):
            return {"error": True, "message": f"no reply within {_FLIGHT_WAIT} seconds"}
        if flight.error is not None:
            raise flight.error
        if not flight.unsent:
            with contextlib.suppress(Exception), _flights_guard:
                _settle(budget, key, flight)
            return _json_copy(flight.result)
        # The reader ran out of its own budget: this caller reads the page on its own.


def _send_page(endpoint, params, ttl, budget):
    token = _SEND_BUDGET.set(budget)
    try:
        return _request(endpoint, params=params, ttl=ttl)
    finally:
        _SEND_BUDGET.reset(token)


def _charge_send():
    """Spend one request of the budget a page read is charged to; False when none is left."""
    budget = _SEND_BUDGET.get()
    return budget is None or budget.take()


def _request(endpoint, params=None, ttl=120):
    """Make a GET request to the Kalshi API. Cached.

    Every caller gets its own copy: the cached reply (in memory, or the shared
    cache's one decoded object) is what the next caller reads.
    """
    cache_key = _cache_key(endpoint, params)
    cached = _cache_get(cache_key, wait=True)  # the one lookup: a miss here is a request sent
    if cached is not None:
        return _json_copy(cached)
    if not _charge_send():
        _shared_cache.release(f"kalshi:{cache_key}")
        return _UNSENT

    url = f"{BASE_URL}{endpoint}"
    if params:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)

    raw, err = _http_fetch(url)
    if err is not None:
        _shared_cache.release(f"kalshi:{cache_key}")
        return err
    try:
        # Kalshi's `updated_time` is its "last non-trading metadata update", weeks
        # old on a market that trades now: say so, or it reads as the quote's time.
        data = json.loads(raw.decode().replace('"updated_time":', '"metadata_updated_time":'))
    except Exception as e:
        _shared_cache.release(f"kalshi:{cache_key}")
        return {"error": True, "message": str(e)}
    if data is None:  # a reply of null is a page not read; it is never cached
        _shared_cache.release(f"kalshi:{cache_key}")
        return {"error": True, "message": "Kalshi sent an empty reply (null)"}
    _cache_set(cache_key, data, ttl=ttl)
    return _json_copy(data)


def _http_fetch(url):
    """GET honouring ``SPORTS_SKILLS_REPLAY`` (see ``_replay``).

    Returns (data_bytes, None) or (None, error_dict). In replay mode no network
    call or rate-limit wait happens.
    """
    return _replay.fetch(url, lambda: _live_http_fetch(url))


def _live_http_fetch(url, waits=_RETRY_WAITS):
    _rate_limiter.acquire()
    req = urllib.request.Request(url)
    req.add_header("User-Agent", _USER_AGENT)
    req.add_header("Accept", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=_TRANSPORT_TIMEOUT, context=_tls.shared_context()) as resp:
            return resp.read(), None
    except urllib.error.HTTPError as e:
        unsent_retry = False
        if e.code == 429 and waits:
            if _charge_send():
                # A sport is read as up to 13 lists in a row; Kalshi asks for a pause, not a refusal.
                time.sleep(waits[0])
                return _live_http_fetch(url, waits[1:])
            unsent_retry = True  # the budget, not the page, stopped the retry
        body = e.read().decode() if e.fp else ""
        return None, {
            "error": True,
            "status_code": e.code,
            "message": _summarize_http_error(e.code, url, body),
            **({"unsent_retry": True} if unsent_retry else {}),
        }
    except Exception as e:
        return None, {"error": True, "message": str(e)}


# ============================================================
# Response Helpers
# ============================================================


def _success(data, message=""):
    return {"status": True, "data": data, "message": message}


def _error(message, data=None):
    return {"status": False, "data": data, "message": message}


def _check_error(response):
    if isinstance(response, dict) and response.get("error"):
        msg = response.get("message")
        if not isinstance(msg, str) or not msg:  # null, a number: still an error, said as text
            msg = "Unknown error" if msg in (None, "") else str(msg)
        # Transport-level messages already name the status and host; only
        # annotate the ones that don't.
        if not msg.startswith("HTTP "):
            code = response.get("status_code", "unknown")
            msg = f"API error ({code}): {msg}"
        error = _error(msg)
        # Keep replay_miss/replay_error visible in the public error shape.
        for flag in ("replay_miss", "replay_error"):
            if response.get(flag):
                error[flag] = True
        return error
    return None


#: How far one listing is read: 25 pages of 200 events. A search past it says so.
_MAX_LISTING_PAGES = 25

#: Pages one public call may read, shared by all its lists and retries: 50 pages
#: of 200 events. What it leaves unread is named, as a listing past its bound is.
_SEARCH_PAGE_BUDGET = 50


class _PageBudget:
    """Pages left to one public call; its reads may run on several threads."""

    def __init__(self, pages):
        self.pages = pages
        self._lock = threading.Lock()
        #: Pages that failed for this call, cache key -> the failure: the call's other
        #: reads of the page (each game of a board) share it instead of sending again.
        #: It ends with the call: the next call sends the page again.
        self.failed = {}
        #: Cache key -> the number of the newest read of it this call has settled.
        self.settled = {}

    def take(self):
        """Spend one page; False when none is left."""
        with self._lock:
            if self.pages <= 0:
                return False
            self.pages -= 1
            return True


#: The budget of the public call under way (``one_page_budget``), shared by every read it causes.
_CALL_BUDGET = contextvars.ContextVar("kalshi_call_budget", default=None)


def _page_budget():
    """The budget of the call under way, or a new one for a call that is itself the public one."""
    return _CALL_BUDGET.get() or _PageBudget(_SEARCH_PAGE_BUDGET)


@contextlib.contextmanager
def one_page_budget():
    """Every Kalshi read inside spends one budget of ``_SEARCH_PAGE_BUDGET`` pages.

    For callers that read several lists to answer one question (a board, a scan).
    Nested, the outer budget holds. Threads started inside need the context copied.
    """
    if _CALL_BUDGET.get() is not None:
        yield
        return
    token = _CALL_BUDGET.set(_PageBudget(_SEARCH_PAGE_BUDGET))
    try:
        yield
    finally:
        _CALL_BUDGET.reset(token)


def _game_series_first(series_tickers):
    """Each game's winner list is read first: a budget that runs out cuts the futures and props."""
    return sorted(series_tickers, key=lambda name: not name.endswith("GAME"))


def _add_event(events, index, event):
    """Append ``event``, or fold its markets into the copy already kept: a page cursor
    Kalshi repeats or overlaps can serve one event twice, with different markets."""
    ticker = event.get("event_ticker", "")
    if not ticker or ticker not in index:  # an event with no ticker is never another's copy
        if ticker:
            index[ticker] = len(events)
        events.append(event)
        return
    kept = events[index[ticker]]
    # A market on both copies keeps the later one: the later page is the fresher read of its price.
    # A market with no ticker is never another's copy either: it is kept as listed.
    markets = event.get("markets") or []
    later = {m.get("ticker"): m for m in markets if m.get("ticker")}
    merged = [later.pop(m.get("ticker"), m) if m.get("ticker") else m for m in kept.get("markets") or []]
    unnamed = [m for m in markets if not m.get("ticker")]
    # A new object: the kept one is a page another search of this call reads too.
    events[index[ticker]] = {**kept, "markets": [*merged, *later.values(), *unnamed]}


def _fetch_events_paged(base_query, max_events, ttl=60, report=None, budget=None):
    """Collect `/events` pages, following Kalshi's cursor until exhaustion.

    Kalshi caps `/events` at 200 items per page; a single un-paged call
    silently drops the tail of any series with more events than one page —
    for date-ordered series that's the SOONEST games, the worst possible loss.

    Returns (events, error). When a later page fails, events holds the pages
    read before it and error says why the rest is missing. A 200 reply whose
    ``events`` is missing or not a list is a failed page, not an empty one.

    ``max_events=None`` reads the whole listing, up to ``_MAX_LISTING_PAGES``.
    ``budget`` (from ``_page_budget``) is shared by every listing of one public
    call: each page read spends one. A listing left unread (either bound, or a cursor
    Kalshi repeats) is named in ``report["cut"]``.
    """
    events = []
    cursor = ""
    seen = set()
    for _ in range(_MAX_LISTING_PAGES):
        if max_events is not None and len(events) >= max_events:
            break
        query = dict(base_query)
        query["limit"] = 200 if max_events is None else min(200, max_events - len(events))
        if cursor:
            query["cursor"] = cursor
        response = _request_page("/events", query, ttl, budget)
        if response is _UNSENT:
            _cut(report, f"not read past this call's budget of {_SEARCH_PAGE_BUDGET} requests ({len(events)} events)")
            break
        err = _check_error(response)
        if err:
            return events[:max_events], err
        listed = response.get("events") if isinstance(response, dict) else None
        if not isinstance(listed, list):  # a reply with no events list is a page not read, not an empty one
            return events[:max_events], _error("Kalshi sent an events page with no events list")
        if not all(isinstance(event, dict) for event in listed):
            return events[:max_events], _error("Kalshi sent an events page with an entry that is not an event")
        cursor = response.get("cursor")
        cursor = "" if cursor is None else cursor  # none: the last page
        if not isinstance(cursor, str):
            return events[:max_events], _error("Kalshi sent an events page whose cursor is not text")
        events.extend(listed)
        # An empty page that still carries a cursor is not the end: the next page may hold the match.
        if not cursor:
            break
        if cursor in seen:
            _cut(report, "Kalshi repeated a page cursor")
            break
        seen.add(cursor)
    else:
        if max_events is None or len(events) < max_events:
            _cut(report, f"stopped after {_MAX_LISTING_PAGES} pages ({len(events)} events)")
    return events[:max_events], None


def _cut(report, why):
    if report is not None:
        report["cut"] = why


# ============================================================
# Commands — Public Endpoints
# ============================================================


def get_exchange_status(request_data):
    """Get exchange status (trading active, maintenance windows).

    No params required.
    """
    try:
        response = _request("/exchange/status", ttl=30)
        err = _check_error(response)
        if err:
            return err
        return _success(response, "Exchange status retrieved")
    except Exception as e:
        return _error(f"Error fetching exchange status: {str(e)}")


def get_exchange_schedule(request_data):
    """Get exchange operating schedule.

    No params required.
    """
    try:
        response = _request("/exchange/schedule", ttl=3600)
        err = _check_error(response)
        if err:
            return err
        return _success(response, "Exchange schedule retrieved")
    except Exception as e:
        return _error(f"Error fetching exchange schedule: {str(e)}")


def get_series_list(request_data):
    """Get all available series (leagues, recurring event groups).

    Params:
        category (str): Filter by series category
        tags (str): Filter by tags
    """
    try:
        params = request_data.get("params", {})
        query = {}
        if params.get("category"):
            query["category"] = params["category"]
        if params.get("tags"):
            query["tags"] = params["tags"]

        response = _request("/series", params=query if query else None, ttl=600)
        err = _check_error(response)
        if err:
            return err

        series = response.get("series") or []
        return _success({"series": series, "count": len(series)}, f"Retrieved {len(series)} series")
    except Exception as e:
        return _error(f"Error fetching series list: {str(e)}")


def get_series(request_data):
    """Get details for a specific series.

    Params:
        series_ticker (str): Series ticker (required)
    """
    try:
        params = request_data.get("params", {})
        ticker = params.get("series_ticker", "")
        if not ticker:
            return _error("series_ticker is required")

        response = _request(f"/series/{ticker}", ttl=300)
        err = _check_error(response)
        if err:
            return err

        return _success(response.get("series", response), f"Retrieved series: {ticker}")
    except Exception as e:
        return _error(f"Error fetching series: {str(e)}")


def get_events(request_data):
    """Get events with optional filtering.

    Params:
        limit (int): Max results per page (default: 100, max: 200)
        cursor (str): Pagination cursor
        status (str): Filter by status ('open', 'closed', 'settled')
        series_ticker (str): Filter by series ticker
        with_nested_markets (bool): Include nested markets (default: False)
    """
    try:
        params = request_data.get("params", {})
        query = {
            "limit": min(int(params.get("limit", 100)), 200),
        }
        if params.get("cursor"):
            query["cursor"] = params["cursor"]
        if params.get("status"):
            query["status"] = params["status"]
        if params.get("series_ticker"):
            query["series_ticker"] = params["series_ticker"]
        if params.get("with_nested_markets"):
            query["with_nested_markets"] = "true"

        if query["limit"] <= 0:  # nothing asked for: nothing sent
            return _success({"events": [], "count": 0, "cursor": ""}, "Retrieved 0 events")
        response = _request("/events", params=query, ttl=60)
        err = _check_error(response)
        if err:
            return err

        events = response.get("events", [])
        return _success(
            {
                "events": events,
                "count": len(events),
                "cursor": response.get("cursor", ""),
            },
            f"Retrieved {len(events)} events",
        )
    except Exception as e:
        return _error(f"Error fetching events: {str(e)}")


def get_event(request_data):
    """Get details for a specific event.

    Params:
        event_ticker (str): Event ticker (required)
        with_nested_markets (bool): Include nested markets (default: False)
    """
    try:
        params = request_data.get("params", {})
        ticker = params.get("event_ticker", "")
        if not ticker:
            return _error("event_ticker is required")

        query = {}
        if params.get("with_nested_markets"):
            query["with_nested_markets"] = "true"

        response = _request(f"/events/{ticker}", params=query if query else None, ttl=60)
        err = _check_error(response)
        if err:
            return err

        return _success(
            {
                "event": response.get("event", {}),
                "markets": response.get("markets", []),
            },
            f"Retrieved event: {ticker}",
        )
    except Exception as e:
        return _error(f"Error fetching event: {str(e)}")


def get_markets(request_data):
    """Get markets with optional filtering.

    Params:
        limit (int): Max results (default: 100)
        cursor (str): Pagination cursor
        event_ticker (str): Filter by event
        series_ticker (str): Filter by series
        status (str): Filter by status ('unopened', 'open', 'closed', 'settled')
        tickers (str): Comma-separated market tickers
        min_close_ts, max_close_ts (int): Only markets that closed or close between these Unix times
    """
    try:
        params = request_data.get("params", {})
        query = {
            "limit": min(int(params.get("limit", 100)), 200),
            **{key: params[key] for key in ("min_close_ts", "max_close_ts") if params.get(key)},
        }
        if params.get("cursor"):
            query["cursor"] = params["cursor"]
        if params.get("event_ticker"):
            query["event_ticker"] = params["event_ticker"]
        if params.get("series_ticker"):
            query["series_ticker"] = params["series_ticker"]
        if params.get("status"):
            query["status"] = params["status"]
        if params.get("tickers"):
            query["tickers"] = params["tickers"]

        if query["limit"] <= 0:  # nothing asked for: nothing sent
            return _success({"markets": [], "count": 0, "cursor": ""}, "Retrieved 0 markets")
        response = _request("/markets", params=query, ttl=60)
        err = _check_error(response)
        if err:
            return err

        markets = response.get("markets", [])
        return _success(
            {
                "markets": markets,
                "count": len(markets),
                "cursor": response.get("cursor", ""),
            },
            f"Retrieved {len(markets)} markets",
        )
    except Exception as e:
        return _error(f"Error fetching markets: {str(e)}")


def get_market(request_data):
    """Get details for a specific market.

    Params:
        ticker (str): Market ticker (required)
    """
    try:
        params = request_data.get("params", {})
        ticker = params.get("ticker", "")
        if not ticker:
            return _error("ticker is required")

        response = _request(f"/markets/{ticker}", ttl=60)
        err = _check_error(response)
        if err:
            return err

        return _success(response.get("market", response), f"Retrieved market: {ticker}")
    except Exception as e:
        return _error(f"Error fetching market: {str(e)}")


def get_market_orderbook(request_data):
    """Get the order book (bid depth) for a specific market.

    Kalshi returns yes/no bid levels as dollar-string pairs under
    ``orderbook_fp`` (e.g. ``{"yes_dollars": [["0.1600", "42.55"], ...]}``);
    legacy integer-cent levels appear under ``orderbook`` when present.
    Both forms are returned untouched.

    Params:
        ticker (str): Market ticker (required)
        depth (int): Max price levels per side (optional)
    """
    try:
        params = request_data.get("params", {})
        ticker = params.get("ticker", "")
        if not ticker:
            return _error("ticker is required")

        query = {}
        if params.get("depth"):
            query["depth"] = int(params["depth"])

        response = _request(f"/markets/{ticker}/orderbook", params=query or None, ttl=15)
        err = _check_error(response)
        if err:
            return err

        orderbook = response.get("orderbook_fp") or response.get("orderbook") or {}
        return _success(
            {"ticker": ticker, "orderbook": orderbook},
            f"Retrieved order book: {ticker}",
        )
    except Exception as e:
        return _error(f"Error fetching order book: {str(e)}")


def market_orderbooks(tickers, read_at=None):
    """{ticker: order book}, up to 100 per request. A ticker whose request failed is absent.

    ``read_at``, if given, gets each ticker's epoch time its batch was answered.
    """
    books = {}
    for start in range(0, len(tickers), 100):
        response = _request("/markets/orderbooks", params={"tickers": tickers[start : start + 100]}, ttl=15)
        if _check_error(response):
            continue
        for entry in response.get("orderbooks") or []:
            books[entry.get("ticker")] = entry.get("orderbook_fp") or {}
            if read_at is not None:
                read_at[entry.get("ticker")] = time.time()
    return books


def get_trades(request_data):
    """Get recent trades with optional filtering.

    Params:
        limit (int): Max results (default: 100, max: 1000)
        cursor (str): Pagination cursor
        ticker (str): Filter by market ticker
        min_ts (int): Filter trades after this Unix timestamp
        max_ts (int): Filter trades before this Unix timestamp
    """
    try:
        params = request_data.get("params", {})
        query = {
            "limit": min(int(params.get("limit", 100)), 1000),
        }
        if params.get("cursor"):
            query["cursor"] = params["cursor"]
        if params.get("ticker"):
            query["ticker"] = params["ticker"]
        if params.get("min_ts"):
            query["min_ts"] = int(params["min_ts"])
        if params.get("max_ts"):
            query["max_ts"] = int(params["max_ts"])

        if query["limit"] <= 0:  # nothing asked for: nothing sent
            return _success({"trades": [], "count": 0, "cursor": ""}, "Retrieved 0 trades")
        response = _request("/markets/trades", params=query, ttl=30)
        err = _check_error(response)
        if err:
            return err

        trades = response.get("trades", [])
        return _success(
            {
                "trades": trades,
                "count": len(trades),
                "cursor": response.get("cursor", ""),
            },
            f"Retrieved {len(trades)} trades",
        )
    except Exception as e:
        return _error(f"Error fetching trades: {str(e)}")


def get_market_candlesticks(request_data):
    """Get candlestick (OHLC) data for a market.

    Params:
        series_ticker (str): Series ticker (required)
        ticker (str): Market ticker (required)
        start_ts (int): Start Unix timestamp (required)
        end_ts (int): End Unix timestamp (required)
        period_interval (int): Candlestick interval in minutes: 1, 60, or 1440 (required)
    """
    try:
        params = request_data.get("params", {})
        series_ticker = params.get("series_ticker", "")
        ticker = params.get("ticker", "")
        if not series_ticker or not ticker:
            return _error("series_ticker and ticker are required")

        start_ts = params.get("start_ts")
        end_ts = params.get("end_ts")
        period = params.get("period_interval")
        if not all([start_ts, end_ts, period]):
            return _error("start_ts, end_ts, and period_interval are required")

        query = {
            "start_ts": int(start_ts),
            "end_ts": int(end_ts),
            "period_interval": int(period),
        }

        response = _request(
            f"/series/{series_ticker}/markets/{ticker}/candlesticks",
            params=query,
            ttl=60,
        )
        err = _check_error(response)
        if err:
            return err

        candlesticks = response.get("candlesticks", [])
        return _success(
            {
                "ticker": ticker,
                "candlesticks": candlesticks,
                "count": len(candlesticks),
            },
            f"Retrieved {len(candlesticks)} candlesticks",
        )
    except Exception as e:
        return _error(f"Error fetching candlesticks: {str(e)}")


def get_sports_filters(request_data):
    """Get available sports filter categories (leagues, teams, etc.).

    No params required.
    """
    try:
        response = _request("/search/filters_by_sport", ttl=3600)
        err = _check_error(response)
        if err:
            return err
        return _success(response, "Sports filters retrieved")
    except Exception as e:
        return _error(f"Error fetching sports filters: {str(e)}")


# ============================================================
# Sport-aware convenience commands
# ============================================================

# Maps common sport codes to Kalshi series tickers.
# Each sport maps to a list of series tickers to query.
# Football leagues have multiple series per league (game, total, btts, spread, goal).
#
#: Each sport's series of players' own lines ("P.J. Washington: 15+ points") -> the words
#: that name what the line counts. The sport lists below take these series from here, so
#: a list cannot hold a player line this table does not know.
KALSHI_PLAYER_LINES = {
    "nfl": {"KXNFLTD": ("touchdowns", "touchdown", "td", "tds", "anytime", "scorer")},
    "nba": {
        "KXNBAPTS": ("points", "pts"),
        "KXNBAPRA": ("points", "rebounds", "assists", "pra"),
        "KXNBAREB": ("rebounds", "boards"),
        "KXNBAAST": ("assists",),
        "KXNBA3PT": ("threes", "three", "pointers", "3pt", "3s"),
    },
    "mlb": {"KXMLBHR": ("home", "runs", "homers", "homer", "hr", "hrs")},
    "nhl": {"KXNHLPTS": ("points",), "KXNHLGOAL": ("goals", "goal", "scorer", "anytime")},
    "wnba": {"KXWNBAPTS": ("points", "pts")},
    "epl": {"KXEPLGOAL": ("goals", "goal", "goalscorer", "scorer", "anytime")},
}
#: Player lines a sport's search does not list, read only by the markets player-props slate.
_PLAYER_LINES_READ_ALONE = {
    "KXNFLPASSYDS": ("passing", "yards"),
    "KXNFLPASSTDS": ("passing", "touchdowns", "touchdown", "tds"),
    "KXNFLRSHYDS": ("rushing", "yards"),
    "KXNFLRECYDS": ("receiving", "yards"),
    "KXNFLREC": ("receptions", "catches"),
}
KALSHI_SERIES = {
    # US sports — single series per sport
    "nfl": [
        "KXNFLGAME",
        "KXNFLSPREAD",
        "KXNFLTOTAL",
        "KXNFLTEAMTOTAL",
        *KALSHI_PLAYER_LINES["nfl"],
        "KXNFL1HWINNER",
        "KXNFL2HWINNER",
        "KXSB",  # Super Bowl winner
        "KXNFLAFCCHAMP",
        "KXNFLNFCCHAMP",
        "KXNFLMVP",
    ],
    "nba": [
        "KXNBA",
        "KXNBAGAME",
        "KXNBASPREAD",
        "KXNBATOTAL",
        "KXNBATEAMTOTAL",
        *KALSHI_PLAYER_LINES["nba"],
        "KXNBAEAST",
        "KXNBAWEST",
        "KXNBAMVP",
    ],
    "mlb": [
        "KXMLB",
        "KXMLBGAME",
        "KXMLBSPREAD",
        "KXMLBTOTAL",
        "KXMLBTEAMTOTAL",
        *KALSHI_PLAYER_LINES["mlb"],
        "KXMLB1H",
    ],
    "nhl": ["KXNHL", "KXNHLGAME", "KXNHLSPREAD", "KXNHLTOTAL", "KXNHLTEAMTOTAL", *KALSHI_PLAYER_LINES["nhl"]],
    "wnba": ["KXWNBA", "KXWNBAGAME", "KXWNBASPREAD", "KXWNBATOTAL", *KALSHI_PLAYER_LINES["wnba"]],
    "cfb": ["KXNCAAFGAME", "KXNCAAFSPREAD", "KXNCAAFTOTAL", "KXNCAAF"],
    "cbb": ["KXNCAAMBGAME", "KXNCAAMBSPREAD", "KXNCAAMBTOTAL", "KXMARMAD"],
    # Football — multiple series per league (game, total, btts, spread, goal)
    "epl": ["KXEPLGAME", "KXEPLTOTAL", "KXEPLBTTS", "KXEPLSPREAD", *KALSHI_PLAYER_LINES["epl"], "KXPREMIERLEAGUE"],
    "ucl": ["KXUCLGAME", "KXUCLTOTAL", "KXUCLBTTS", "KXUCL"],
    "laliga": ["KXLALIGAGAME", "KXLALIGATOTAL", "KXLALIGABTTS", "KXLALIGA"],
    "bundesliga": ["KXBUNDESLIGAGAME", "KXBUNDESLIGATOTAL", "KXBUNDESLIGABTTS", "KXBUNDESLIGA"],
    "seriea": ["KXSERIEAGAME", "KXSERIEATOTAL", "KXSERIEABTTS", "KXSERIEA"],
    "ligue1": ["KXLIGUE1GAME", "KXLIGUE1TOTAL", "KXLIGUE1BTTS", "KXLIGUE1"],
    "mls": ["KXMLSGAME", "KXMLSCUP"],
    # Esports (prediction markets — implied probabilities, NOT bookmaker odds)
    "cs2": ["KXCS2GAME"],
    "lol": ["KXLOLGAME"],
    "dota2": ["KXDOTA2GAME"],
    # Formula 1 — championship futures plus per-Grand-Prix race, qualifying
    # and sprint series (live-verified on /series?category=Sports, 2026-09).
    "f1": [
        "KXF1",  # drivers' champion
        "KXF1CONSTRUCTORS",  # constructors' champion
        "KXF1RACE",  # race winner
        "KXF1RACEPODIUM",  # podium finishers
        "KXF1TOP5",  # top 5 finishers
        "KXF1TOP10",  # top 10 finishers
        "KXF1FASTLAP",  # fastest lap
        "KXF1TOPCONSTRUCTOR",  # top constructor in the race
        "KXF1POLE",  # qualifying pole position
        "KXF1H2H",  # driver head-to-head
        "KXF1RACESPRINT",  # sprint race winner
        "KXF1SPRINTPOLE",  # sprint qualifying pole
    ],
    # FIFA World Cup 2026 — winner, match, group, and futures series. These
    # markets are NOT reachable via the no-sport /events page scan (that
    # returns one page of all Kalshi events); series tickers are the only path.
    "worldcup": [
        "KXMENWORLDCUP",  # tournament winner
        "KXWCGAME",  # match winners
        "KXWCGROUPQUAL",  # group qualification
        "KXWCGROUPORDER",  # group exact order
        "KXWCSTAGE",  # furthest stage advanced
        "KXWCHOSTSTAGE",  # furthest stage by a host nation
        "KXWCBESTHOST",  # best performing host nation
        "KXWCNOEURSA",  # winner outside Europe/South America
        "KXWCREGIONKO",  # region teams reaching knockout stage
        "KXWCEVERYTEAMGOAL",  # every team to score a goal
    ],
}


# "Football" without a league: each league's games and its champion.
_FOOTBALL = ("epl", "ucl", "laliga", "bundesliga", "seriea", "ligue1", "mls")
KALSHI_SERIES["football"] = [KALSHI_SERIES[code][i] for i in (0, -1) for code in _FOOTBALL]

_SPORT_NAMES = {
    "premierleague": "epl",
    "championsleague": "ucl",
    "soccer": "football",
    "collegefootball": "cfb",
    "ncaaf": "cfb",
    "collegebasketball": "cbb",
    "ncaab": "cbb",
    "fifaworldcup": "worldcup",
}


def _sport_code(name):
    """The KALSHI_SERIES key for a league however it is written ("serie-a", "La Liga"), else the name itself."""
    name = str(name or "").strip().lower()
    code = re.sub(r"[\s_-]+", "", name)
    code = _SPORT_NAMES.get(code, code)
    return code if code in KALSHI_SERIES else name


# cs2/lol live-verified 2026-07-01; dota2 verified via research. valorant/r6
# omitted until series tickers are confirmed via /series?category=Sports.
# Derived from KALSHI_SERIES so the tickers have a single source of truth.
ESPORTS_SERIES = {g: KALSHI_SERIES[g][0] for g in ("cs2", "lol", "dota2")}


def get_sports_config(request_data):
    """Get available sport codes and their Kalshi series tickers.

    Returns the mapping you can use with search_markets(sport=...) and
    get_todays_events(sport=...).

    No params required.
    """
    sports = [{"sport": code, "series_tickers": list(tickers)} for code, tickers in sorted(KALSHI_SERIES.items())]
    return _success(
        {"sports": sports, "count": len(sports)},
        f"Retrieved {len(sports)} sport configurations",
    )


def get_todays_events(request_data):
    """Get today's events (single-game markets) for a specific sport.

    Returns open events filtered by series ticker, with nested markets.

    Params:
        sport (str): Sport code (required) — 'nba', 'nfl', 'nhl', 'mlb',
            'wnba', 'cfb', 'cbb', 'epl', 'ucl', 'laliga', 'bundesliga',
            'seriea', 'ligue1', 'mls', 'worldcup', 'f1'.
        limit (int): Max events per series (default: 50, max: 1000), and cap
            on the merged event list. Each series is paged through in full
            (cursor-following), on one page budget as ``search_markets``; a
            list not read to the end is named in the message.
    """
    try:
        params = request_data.get("params", {})
        sport = str(params.get("sport") or "").lower()
        limit = min(int(params.get("limit", 50)), 1000)

        if not sport:
            available = ", ".join(sorted(KALSHI_SERIES.keys()))
            return _error(f"sport is required. Available: {available}")

        series_tickers = KALSHI_SERIES.get(sport)
        if not series_tickers:
            available = ", ".join(sorted(KALSHI_SERIES.keys()))
            return _error(f"Unknown sport '{sport}'. Available: {available}")

        # Query all series tickers for this sport and merge results
        all_events, failed_series, partial_series, errors, cut, last_err = _read_listings(series_tickers, "open", limit)

        # Kalshi's dollars migration dropped the legacy cent fields from nested
        # markets; re-inject them so the documented 0-100 price fields stay
        # readable. Into copies: the events are the cached reply a later search reads too.
        all_events = [
            {
                **event,
                "markets": [
                    {
                        **m,
                        "yes_bid": _price_cents(m, "yes_bid", exact=True),
                        "no_bid": _price_cents(m, "no_bid", exact=True),
                        "last_price": _price_cents(m, "last_price"),
                        "volume": _volume_units(m),
                    }
                    for m in event["markets"]
                ],
            }
            if event.get("markets")
            else event
            for event in all_events
        ]

        # Every series failed — surface the error instead of a success that looks like "no open events".
        if not all_events and last_err and len(failed_series) == len(series_tickers):
            return last_err

        # Some lists failed: what was read is returned, and the gap is said, as search_markets does.
        missing = _gap_note(failed_series, partial_series, errors, cut)
        if not all_events and last_err:
            # One list failed and the rest were cut: both are said, never the one error alone.
            return _error(
                f"No events in the lists that answered; {missing}",
                {"events": [], "count": 0, "sport": sport, **_gap_fields(failed_series, partial_series, errors, cut)},
            )
        return _success(
            {
                "events": all_events[:limit],
                "count": len(all_events[:limit]),
                "sport": sport,
                **_gap_fields(failed_series, partial_series, errors, cut),
            },
            f"Retrieved {len(all_events[:limit])} {sport.upper()} events"
            + (f"; the listing is incomplete, {missing}" if missing else ""),
        )

    except Exception as e:
        return _error(f"Error fetching today's events: {str(e)}")


def _failed_reasons(failed_series, partial_series, errors):
    """Each list that failed, with its own error: ["A failed: HTTP 429", "B (after its first page) failed: ..."]."""
    return [f"{name} failed: {errors[name]}" for name in failed_series] + [
        f"{name} (after its first page) failed: {errors[name]}" for name in partial_series
    ]


def _missing_lists(failed_series, partial_series, errors):
    return "; ".join(_failed_reasons(failed_series, partial_series, errors))


def _gap_fields(failed_series, partial_series, errors, cut):
    """The data fields that name every list not read whole (see ``search_markets``)."""
    return {
        **({"failed_series": failed_series} if failed_series else {}),
        **({"partial_series": partial_series} if partial_series else {}),
        **(
            {"failed_reasons": _failed_reasons(failed_series, partial_series, errors)}
            if failed_series or partial_series
            else {}
        ),
        **_cut_fields(cut),
    }


def _gap_note(failed_series, partial_series, errors, cut):
    """Every list not read whole, and why, in one sentence; '' when all were."""
    return "; ".join(filter(None, [_missing_lists(failed_series, partial_series, errors), *_cut_reasons(cut)]))


def _cut_reasons(cut):
    return [f"{name} {why}" for name, why in cut.items()]


def _cut_fields(cut):
    """``truncated_series`` names the lists not read to the end; ``truncated_reasons`` says why."""
    return {"truncated_series": list(cut), "truncated_reasons": _cut_reasons(cut)} if cut else {}


def _price_cents(market, key, *, exact=False):
    """Read a market price in cents, tolerating Kalshi's dollars migration.

    Kalshi's API moved from integer-cent fields (``yes_bid: 29``) to
    dollar-string fields (``yes_bid_dollars: "0.2900"``); nested market
    objects on /events now carry only the dollar form. Prefer the legacy
    cent field when present and non-zero, fall back to converting the
    dollar string back to cents so the compact record keeps its
    documented 0-100 unit. exact=True keeps the tenths of a cent Kalshi quotes
    near 0 and 100 (``"0.0660"`` is 6.6) instead of rounding them away.
    """
    value = market.get(key)
    if value not in (None, "", 0, "0"):
        if exact and (type(value) not in (int, float) or not 0 <= value <= 100):
            return 0
        return value
    raw = market.get(f"{key}_dollars")
    if raw not in (None, ""):
        try:
            if exact:
                dollars = Decimal(str(raw))
                if not dollars.is_finite() or not 0 <= dollars <= 1:
                    return 0
                cents = dollars * 100
                return int(cents) if cents == int(cents) else float(cents)
            return round(float(raw) * 100)
        except (InvalidOperation, TypeError, ValueError, OverflowError):
            pass
    return 0


def _volume_units(market):
    """Read market volume, tolerating the *_fp string-field migration."""
    value = market.get("volume")
    if value not in (None, "", 0, "0"):
        return value
    raw = market.get("volume_fp")
    if raw not in (None, ""):
        try:
            return float(raw)
        except (TypeError, ValueError):
            pass
    return 0


#: Kalshi titles games by city ("Buffalo vs Denver", "New York G vs Los Angeles R").
#: League -> Kalshi's name for each team -> the names people use, longest first.
KALSHI_TEAMS = {
    "nba": {
        "atlanta": ("hawks",),
        "boston": ("celtics",),
        "brooklyn": ("nets",),
        "charlotte": ("hornets",),
        "chicago": ("bulls",),
        "cleveland": ("cavaliers", "cavs"),
        "dallas": ("mavericks", "mavs"),
        "denver": ("nuggets",),
        "detroit": ("pistons",),
        "golden state": ("warriors",),
        "houston": ("rockets",),
        "indiana": ("pacers",),
        "los angeles c": ("clippers",),
        "los angeles l": ("lakers",),
        "memphis": ("grizzlies",),
        "miami": ("heat",),
        "milwaukee": ("bucks",),
        "minnesota": ("timberwolves", "wolves"),
        "new orleans": ("pelicans",),
        "new york": ("knicks",),
        "oklahoma city": ("thunder", "okc"),
        "orlando": ("magic",),
        "philadelphia": ("76ers", "sixers"),
        "phoenix": ("suns",),
        "portland": ("trail blazers", "blazers"),
        "sacramento": ("kings",),
        "san antonio": ("spurs",),
        "toronto": ("raptors",),
        "utah": ("jazz",),
        "washington": ("wizards",),
    },
    "nfl": {
        "arizona": ("cardinals",),
        "atlanta": ("falcons",),
        "baltimore": ("ravens",),
        "buffalo": ("bills",),
        "carolina": ("panthers",),
        "chicago": ("bears",),
        "cincinnati": ("bengals",),
        "cleveland": ("browns",),
        "dallas": ("cowboys",),
        "denver": ("broncos",),
        "detroit": ("lions",),
        "green bay": ("packers",),
        "houston": ("texans",),
        "indianapolis": ("colts",),
        "jacksonville": ("jaguars", "jags"),
        "kansas city": ("chiefs",),
        "las vegas": ("raiders",),
        "los angeles c": ("chargers",),
        "los angeles r": ("rams",),
        "miami": ("dolphins",),
        "minnesota": ("vikings",),
        "new england": ("patriots", "pats"),
        "new orleans": ("saints",),
        "new york g": ("giants",),
        "new york j": ("jets",),
        "philadelphia": ("eagles",),
        "pittsburgh": ("steelers",),
        "san francisco": ("49ers", "niners"),
        "seattle": ("seahawks",),
        "tampa bay": ("buccaneers", "bucs"),
        "tennessee": ("titans",),
        "washington": ("commanders",),
    },
    "nhl": {
        "anaheim": ("ducks",),
        "boston": ("bruins",),
        "buffalo": ("sabres",),
        "calgary": ("flames",),
        "carolina": ("hurricanes", "canes"),
        "chicago": ("blackhawks",),
        "colorado": ("avalanche", "avs"),
        "columbus": ("blue jackets",),
        "dallas": ("stars",),
        "detroit": ("red wings",),
        "edmonton": ("oilers",),
        "florida": ("panthers",),
        "los angeles": ("kings",),
        "minnesota": ("wild",),
        "montreal": ("canadiens", "habs"),
        "nashville": ("predators", "preds"),
        "new jersey": ("devils",),
        "new york i": ("islanders",),
        "new york r": ("rangers",),
        "ottawa": ("senators",),
        "philadelphia": ("flyers",),
        "pittsburgh": ("penguins", "pens"),
        "san jose": ("sharks",),
        "seattle": ("kraken",),
        "st. louis": ("blues",),
        "tampa bay": ("lightning",),
        "toronto": ("maple leafs", "leafs"),
        "utah": ("mammoth",),
        "vancouver": ("canucks",),
        "vegas": ("golden knights", "knights"),
        "washington": ("capitals", "caps"),
        "winnipeg": ("jets",),
    },
    "mlb": {
        "a's": ("athletics",),
        "arizona": ("diamondbacks", "d-backs"),
        "atlanta": ("braves",),
        "baltimore": ("orioles",),
        "boston": ("red sox",),
        "chicago c": ("cubs",),
        "chicago ws": ("white sox",),
        "cincinnati": ("reds",),
        "cleveland": ("guardians",),
        "colorado": ("rockies",),
        "detroit": ("tigers",),
        "houston": ("astros",),
        "kansas city": ("royals",),
        "los angeles a": ("angels",),
        "los angeles d": ("dodgers",),
        "miami": ("marlins",),
        "milwaukee": ("brewers",),
        "minnesota": ("twins",),
        "new york m": ("mets",),
        "new york y": ("yankees",),
        "philadelphia": ("phillies",),
        "pittsburgh": ("pirates",),
        "san diego": ("padres",),
        "san francisco": ("giants",),
        "seattle": ("mariners",),
        "st. louis": ("cardinals",),
        "tampa bay": ("rays",),
        "texas": ("rangers",),
        "toronto": ("blue jays", "jays"),
        "washington": ("nationals", "nats"),
    },
    "wnba": {
        "atlanta": ("dream",),
        "chicago": ("sky",),
        "dallas": ("wings",),
        "golden state": ("valkyries",),
        "houston": ("comets",),
        "indiana": ("fever",),
        "las vegas": ("aces",),
        "los angeles": ("sparks",),
        "minnesota": ("lynx",),
        "new york": ("liberty",),
        "phoenix": ("mercury",),
        "portland": ("fire",),
        "seattle": ("storm",),
        "toronto": ("tempo",),
        "washington": ("mystics",),
    },
}


#: What people call each league's title -> the words of Kalshi's title for it.
_TITLE_NAMES = {
    "nfl": ("super bowl", ["pro football champion", "pro football championship"]),
    "nba": ("finals", ["pro basketball champion", "pro basketball finals"]),
    "mlb": ("world series", ["pro baseball champion", "pro baseball championship"]),
    "nhl": ("stanley cup", ["stanley cup"]),
    "wnba": ("finals", ["pro basketball champion"]),
}


def _teams_in(query, sport):
    """(the accepted titles of each team or championship a query names, the rest of the query).

    A full name counts as the team, never as two words: Kalshi's "Buffalo vs Denver"
    has no "Bills" to match.
    """
    groups = []
    for name, nicknames in KALSHI_TEAMS.get(sport, {}).items():
        place = re.sub(r" (?:[a-z]|ws)$", "", name)
        for nickname in nicknames:
            pattern = rf"(?<!\w)(?:(?:{re.escape(place)}|la|ny)\s+)?{re.escape(nickname)}(?!\w)"
            query, named = re.subn(pattern, " ", query)
            if named:
                groups.append([name, *nicknames])
    if sport in KALSHI_TEAMS:
        query = re.sub(r"(?<!\w)(?:at|vs|v|the|odds|prices?|moneyline)(?!\w)", " ", query)
        popular, listed = _TITLE_NAMES[sport]
        if popular in query:
            # The champion market answers "who wins it": those words add nothing.
            query = re.sub(rf"{popular}|(?<!\w)(?:champions?|winner|win|{sport})(?!\w)", " ", query)
            groups.append(listed)
    return groups, query


def _plain(text):
    """Lower case without accents: people type "Luka Doncic", Kalshi lists "Luka Dončić"."""
    text = str(text or "").lower()
    if text.isascii():  # nearly every title, and a slate compares hundreds of thousands
        return text
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


#: Words of a question that name no team, player or event.
_EXTRA_WORDS = {
    *("a", "at", "for", "in", "on", "over", "the", "under", "v", "vs"),
    *("bowl", "game", "match", "today", "tomorrow", "tonight", "win"),
    *("line", "lines", "market", "markets", "moneyline", "odds", "price", "prices", "spread", "total"),
}
#: Every player line's series -> what it counts: a team is found by its game, never there.
_PLAYER_LINE_WORDS = {
    **{series: words for lines in KALSHI_PLAYER_LINES.values() for series, words in lines.items()},
    **_PLAYER_LINES_READ_ALONE,
}
_PLAYER_PROP_SERIES = frozenset(_PLAYER_LINE_WORDS)
#: What a player line counts: "Washington Wizards points" still names only a team.
_STAT_WORDS = {"player", "players", "prop", "props", *(w for words in _PLAYER_LINE_WORDS.values() for w in words)}
#: Words that name a kind of market -> the ends of the series tickers that list it. A
#: winner market is a game's, a match's, a fight's or a race's, as each sport's list names it.
_MARKET_KINDS = {"spread": ("SPREAD",), "total": ("TOTAL",), "moneyline": ("GAME", "MATCH", "FIGHT", "RACE")}


def _serves(series, kinds):
    """Whether a series ticker lists a market of one of ``kinds`` ("spread", ...)."""
    return any(series.endswith(_MARKET_KINDS[kind]) for kind in kinds)


def _kinds_asked(query, sport, series_tickers, named_series=False):
    """(the kinds of market a query binds the search to, kinds no listed series has, a note).

    A kind word binds whenever the sport's own list has a series of that kind, whatever
    that series returned. Only a title's "moneyline" ("Super Bowl moneyline": the champion's
    winner market) and a series the caller named (``named_series``) of another kind are
    read otherwise, and the note says so. A sport whose list is one series (cs2) is not a
    named series: it has no spread to read.
    """
    asked = tuple(dict.fromkeys(word for word in re.findall(r"\w+", query) if word in _MARKET_KINDS))
    notes = []
    title = _TITLE_NAMES.get(sport)
    if "moneyline" in asked and title and title[0] in query:
        asked = tuple(kind for kind in asked if kind != "moneyline")
        notes.append(f"'moneyline' read as the {title[0]} champion market")
    if not asked or not series_tickers:  # the global feed: each event by its own series
        return asked, (), "; ".join(notes)
    unlisted = tuple(kind for kind in asked if not any(_serves(name, (kind,)) for name in series_tickers))
    bound = tuple(kind for kind in asked if kind not in unlisted)
    if unlisted and not bound and named_series:
        # A series named by the caller is read as what it is.
        notes.append(f"{series_tickers[0]} lists no {' or '.join(unlisted)} market; read whole")
        return (), (), "; ".join(notes)
    return bound, unlisted, "; ".join(notes)


def _may_name(query, sport, kinds):
    """Whether the one kind word of ``query`` may be part of a name ("Total State"): it is
    still among other words to match. "Dallas spread moneyline" and "spread" alone bind."""
    words = set(re.findall(r"\w+", _teams_in(query, sport)[1])) - {sport}
    return len(kinds) == 1 and kinds[0] in words and bool(words - set(_MARKET_KINDS))


def _series_of(event):
    return str(event.get("event_ticker", "")).partition("-")[0]


def _league_series_of_kinds(query):
    """The football leagues' series of each kind ``query`` names ("Arsenal total": every
    league's total list); "football" alone lists only games and champions."""
    kinds = [word for word in re.findall(r"\w+", query) if word in _MARKET_KINDS]
    listed = set(KALSHI_SERIES["football"])
    return [
        series
        for code in _FOOTBALL
        for series in KALSHI_SERIES[code]
        if series not in listed and any(series.endswith(_MARKET_KINDS[kind]) for kind in kinds)
    ]


def search_markets(request_data):
    """Search Kalshi markets by sport and/or keyword.

    Params:
        sport (str): Sport code (e.g. 'nba', 'nfl', 'nhl', 'mlb', 'wnba',
            'cfb', 'cbb', 'epl', 'ucl', 'laliga', 'bundesliga', 'seriea',
            'ligue1', 'mls', 'worldcup', 'f1'). Resolves to series_ticker(s) automatically.
        query (str): Keyword to match in event/market titles.
        status (str): Market status filter (default: 'open').
        limit (int): Max markets returned, and without a query the max events
            fetched per series (default: 50, max: 1000). A query reads each
            series in full (cursor-following), so a multi-series sport like
            'worldcup' is not cut off at one page. A listing longer than
            ``_MAX_LISTING_PAGES`` pages is read that far, and one call sends at
            most ``_SEARCH_PAGE_BUDGET`` requests over all its series (a page
            already cached is free; a retry after a 429 counts).

    Every list not read whole is named in data, under fields that stay stable:
        ``truncated_series`` / ``truncated_reasons``: lists not read to the end, and why
        ("KXNBAGAME Kalshi repeated a page cursor").
        ``failed_series``: lists that failed; ``partial_series``: lists that failed after
        their first page (their first pages are kept); ``failed_reasons``: one sentence each.
    The message says the same after "the listing is incomplete, ". No match in such a
    read is an error whose data still carries ``markets: []`` and these fields.
    """
    return _find_markets(request_data)


def _find_markets(request_data, cap=True, asked=None, listing=None):
    """``search_markets``; ``cap=False`` reads every listing whole and returns every match.

    ``asked`` is what the first try made of the caller's query (the kinds of market it binds
    to, see ``_kinds_asked``); a retry with fewer words keeps it, so "spread" stays a spread.
    ``listing`` is what an earlier try of the same call read: a retry matches it again, never rereads.
    """
    try:
        params = request_data.get("params", {})
        sport = _sport_code(params.get("sport"))
        query = _plain(params.get("query"))
        status = params.get("status", "open")
        limit = min(int(params.get("limit", 50)), 1000)

        # Resolve sport to series_tickers list
        explicit_ticker = params.get("series_ticker")
        if explicit_ticker:
            series_tickers = [explicit_ticker]
        elif sport:
            series_tickers = KALSHI_SERIES.get(sport, [])
            if sport == "football":  # its list holds each league's games and champion only
                series_tickers = [*series_tickers, *_league_series_of_kinds((asked or {}).get("query", query))]
        else:
            series_tickers = []

        if cap and limit <= 0:  # nothing asked for: nothing sent
            return _success(
                {"markets": [], "count": 0, "query": query or None, "sport": sport or None}, "Found 0 markets"
            )
        if asked is None:
            kinds, unlisted, note = _kinds_asked(query, sport, series_tickers, bool(explicit_ticker))
            asked = {"query": query, "kinds": kinds, "note": note, "may_name": _may_name(query, sport, kinds)}
            if unlisted and not kinds:
                # "Arsenal Liverpool spread": the Champions League has no spread list to read.
                return _success(
                    {"markets": [], "count": 0, "query": query, "sport": sport or None, "kinds": list(unlisted)},
                    f"Found 0 markets; Kalshi lists no {' or '.join(unlisted)} market for {sport}",
                )
            if unlisted:
                asked["note"] = "; ".join(
                    filter(None, [note, f"Kalshi lists no {' or '.join(unlisted)} market for {sport}"])
                )
        kinds = asked["kinds"]
        if listing is None:
            listing = _read_listings(series_tickers, status, None if query or not cap else limit)
        all_events, failed_series, partial_series, errors, cut, last_err = listing
        # Every list failed — surface the error instead of a success that looks like "no markets".
        # When others answered, or were cut, the gap below names each.
        if not all_events and last_err and len(failed_series) == len(series_tickers or [None]):
            return last_err
        # Filter by query if provided
        all_markets = []
        # While one kind word is still among other words to match, it may be a name
        # ("Total State vs Wisconsin"): only a title that has it matches, in the lists of
        # that kind and the game-winner lists (where a team's name is). Otherwise it binds:
        # the lists of each kind asked for, matched on the other words.
        named_kind = _may_name(query, sport, kinds)
        for event in all_events:
            title = event.get("title", "")
            names = _row_names(event.get("markets") or [])
            series = str(event.get("event_ticker", "")).partition("-")[0]
            # "Dallas moneyline" asks for the game's winner market, whatever the titles say;
            # with no sport, each event is judged by its own series.
            if kinds and not _serves(series, kinds) and not (named_kind and _serves(series, ("moneyline",))):
                continue

            # Normalization for Kalshi's strict team names
            normalized_query = str(query or "").lower()
            norm_map = {
                **{n: [name, *names] for name, names in KALSHI_TEAMS["nba"].items() for n in names},
                # Kalshi names a season's winner "<year> Pro Basketball Champion".
                "championship": ["championship", "champion"],
                "champions": ["champions", "champion"],
                "title": ["title", "champion"],
                "winner": ["winner", "champion"],
            }

            if query and (not sport or set(re.findall(r"\w+", query)) - {sport}):
                # Cross-venue callers build "<away> <home>" queries ("Orioles
                # Rays") whose tokens are never contiguous in titles like
                # "Orioles vs Rays Winner?". Every original token remains
                # mandatory. Mascot aliases may supplement a token only when
                # they do not collapse into another token already in the query.
                token_groups, normalized_query = _teams_in(normalized_query, sport)
                query_tokens = re.findall(r"\w+", normalized_query)
                # The sport already picks the series, and Kalshi titles rarely
                # name the league ("Pro Basketball", not "NBA"): drop it.
                query_tokens = [t for t in query_tokens if t != sport] if sport else query_tokens
                if kinds and not named_kind:  # the kind picked the lists: it is not a word to match
                    query_tokens = [t for t in query_tokens if t not in kinds]
                # "Washington Wizards" names a team, never P.J. Washington's own line.
                team_only = bool(token_groups) and set(query_tokens) <= _STAT_WORDS
                query_token_set = set(query_tokens)
                for token in query_tokens:
                    alternatives = norm_map.get(token, [token])
                    other_tokens = query_token_set - {token}
                    safe_alternatives = [
                        alternative
                        for alternative in alternatives
                        if not set(re.findall(r"\w+", alternative)).issubset(other_tokens)
                    ]
                    token_groups.append(safe_alternatives or [token])

                def _matches(haystack):
                    def _contains(term):
                        return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", haystack) is not None

                    if kinds and not token_groups and not named_kind:  # "spread" alone: every one
                        return True
                    return bool(token_groups) and all(
                        any(_contains(term) for term in alternatives) for alternatives in token_groups
                    )

                # Check if the event title matches
                title_match = _matches(_plain(title))

                # Also check each market field independently. Joining title and
                # subtitle can fabricate a match from unrelated text surfaces.
                # A championship lists every team: keep the ones asked about.
                markets = event.get("markets", [])
                if not title_match:
                    # Every word in one field: the combined "title: runner" name is for display only.
                    markets = [
                        m
                        for m in markets
                        if not (team_only and series in _PLAYER_PROP_SERIES)
                        and any(_matches(_plain(m.get(field))) for field in ("title", "subtitle", "yes_sub_title"))
                    ]
            else:
                markets = event.get("markets", [])
            for m in markets:
                all_markets.append(
                    {
                        "ticker": m.get("ticker", ""),
                        "event_ticker": event.get("event_ticker", ""),
                        "title": names[id(m)],
                        "subtitle": m.get("subtitle", ""),
                        "event_title": title,
                        "yes_bid": _price_cents(m, "yes_bid", exact=True),
                        "no_bid": _price_cents(m, "no_bid", exact=True),
                        "last_price": _price_cents(m, "last_price"),
                        "volume": _volume_units(m),
                        "status": m.get("status", ""),
                    }
                )

        # "Oklahoma vs Wisconsin bowl game": no title has the last words. The lists are read already.
        # Filler goes first; "spread", "total" and "moneyline" then stay as the kind of series.
        words = query.split()
        named = [word for word in words if word.strip("?,.") not in _EXTRA_WORDS or word.strip("?,.") in _MARKET_KINDS]
        teams_only = " ".join(word for word in words if word.strip("?,.") not in _EXTRA_WORDS)
        if not all_markets and named and named != words:
            return _find_markets({"params": {**params, "query": " ".join(named)}}, cap, asked, listing)
        if not all_markets and teams_only and teams_only != query:
            return _find_markets({"params": {**params, "query": teams_only}}, cap, asked, listing)

        if kinds:
            # Only the lists of the kind asked for can hold an answer, or leave one out; with
            # no match, a game list too when the caller's words may name a team ("Total State").
            def bound(name):
                return (
                    name == "all events"
                    or _serves(name, kinds)
                    or (asked["may_name"] and not all_markets and _serves(name, ("moneyline",)))
                )

            failed_series = [name for name in failed_series if bound(name)]
            partial_series = [name for name in partial_series if bound(name)]
            errors = {name: why for name, why in errors.items() if bound(name)}
            cut = {name: why for name, why in cut.items() if bound(name)}

        # "0 markets" would say they do not exist; a list that failed, or was
        # not read to the end, cannot.
        missing = _gap_note(failed_series, partial_series, errors, cut)
        if missing and not all_markets:
            # Still an error; its data names the gap, so a caller can tell a cut from an outage.
            return _error(
                f"No match in the lists that answered; {missing}",
                {
                    "markets": [],
                    "count": 0,
                    "query": asked["query"] or None,
                    **({"kinds": list(kinds)} if kinds else {}),
                    **_gap_fields(failed_series, partial_series, errors, cut),
                },
            )

        shown = all_markets[:limit] if cap else all_markets
        message = f"Found {len(shown)} markets"
        # A query read the lists whole: say how many matches the limit left out.
        cut_matches = bool(query) and len(shown) < len(all_markets)
        if cut_matches:
            message += f" (the first {len(shown)} of {len(all_markets)} matches)"
        if missing:
            message += f"; the listing is incomplete, {missing}"
        if kinds and not shown and not series_tickers and not any(_serves(_series_of(e), kinds) for e in all_events):
            message += f"; no {' or '.join(kinds)} market among the events read"
        if asked["note"]:
            message += f"; {asked['note']}"
        return _success(
            {
                "markets": shown,
                "count": len(shown),
                # The caller's words: a retry that matched fewer says which, below.
                "query": asked["query"] or None,
                **({"matched_query": query} if query != asked["query"] else {}),
                **({"kinds": list(kinds)} if kinds else {}),
                **({"kind_note": asked["note"]} if asked["note"] else {}),
                "sport": sport or None,
                **_gap_fields(failed_series, partial_series, errors, cut),
                **({"matched": len(all_markets)} if cut_matches else {}),
            },
            message,
        )

    except Exception as e:
        return _error(f"Error searching markets: {str(e)}")


def _row_names(markets):
    """Each row's title, by ``id``. Rows that share one ("Who will win Hart Memorial Trophy?")
    also name whom each is for, so the name is shown and matched."""
    titles = [m.get("title", m.get("subtitle", "")) for m in markets]
    names = {}
    for m, name in zip(markets, titles):
        runner = m.get("yes_sub_title")
        if isinstance(name, str) and isinstance(runner, str) and runner and titles.count(name) > 1:
            name = f"{name.rstrip('?')}: {runner}"
        names[id(m)] = name
    return names


def _read_listings(series_tickers, status, read_to):
    """Read each series (or, with none, the global feed) on one page budget.

    Returns (events deduped by ticker, failed_series, partial_series, errors, cut, last_err).
    """
    names = [series_ticker or "all events" for series_ticker in series_tickers or [None]]
    read_events, errors, cut = {}, {}, {}  # each list's events; its own error; why it was not read to the end
    last_err = None
    budget = _page_budget()
    # Game lists are read first, so a budget that runs out cuts the futures and props;
    # the answer keeps the sport's own order, as a complete read always gave it.
    for series_ticker in _game_series_first(series_tickers) or [None]:
        name = series_ticker or "all events"
        event_query = {"status": status, "with_nested_markets": "true"}
        if series_ticker:
            event_query["series_ticker"] = series_ticker
        read = {}
        events, err = _fetch_events_paged(event_query, max_events=read_to, ttl=60, report=read, budget=budget)
        read_events[name] = events
        if read.get("cut"):
            cut[name] = read["cut"]
        if err:
            last_err = err
            errors[name] = err.get("message", "")
    all_events, index = [], {}
    for name in names:
        for event in read_events.get(name, []):
            _add_event(all_events, index, event)
    # partial: answered its first page, failed on a later one
    failed_series = [name for name in names if name in errors and not read_events.get(name)]
    partial_series = [name for name in names if name in errors and read_events.get(name)]
    cut = {name: cut[name] for name in names if name in cut}
    errors = {name: errors[name] for name in names if name in errors}
    return all_events, failed_series, partial_series, errors, cut, last_err


def _fetch_markets_paged(base_query, limit, report=None, budget=None):
    """Up to ``limit`` markets of `/markets`, read as ``_fetch_events_paged`` reads events:
    past an empty page that still carries a cursor, and a list left unread is named in
    ``report["cut"]``."""
    markets, cursor, seen = [], "", set()
    if limit <= 0:
        return markets, None
    for _ in range(_MAX_LISTING_PAGES):
        query = {**base_query, "limit": limit - len(markets)}
        if cursor:
            query["cursor"] = cursor
        response = _request_page("/markets", query, 60, budget)
        if response is _UNSENT:
            _cut(report, f"not read past this call's budget of {_SEARCH_PAGE_BUDGET} requests ({len(markets)} markets)")
            break
        err = _check_error(response)
        if err:
            return markets, err
        listed = response.get("markets") if isinstance(response, dict) else None
        if not isinstance(listed, list):  # a reply with no markets list is a page not read, not an empty one
            return markets[:limit], _error("Kalshi sent a markets page with no markets list")
        if not all(isinstance(market, dict) for market in listed):
            return markets[:limit], _error("Kalshi sent a markets page with an entry that is not a market")
        cursor = response.get("cursor")
        cursor = "" if cursor is None else cursor  # none: the last page
        if not isinstance(cursor, str):
            return markets[:limit], _error("Kalshi sent a markets page whose cursor is not text")
        markets.extend(listed)
        if len(markets) >= limit or not cursor:
            break
        if cursor in seen:
            _cut(report, "Kalshi repeated a page cursor")
            break
        seen.add(cursor)
    else:
        if len(markets) < limit:
            _cut(report, f"stopped after {_MAX_LISTING_PAGES} pages ({len(markets)} markets)")
    return markets[:limit], None


def get_esports_odds(request_data):
    """Esports match implied probabilities from Kalshi prediction markets.

    Reads live contract prices and derives decimal odds. Prices (yes_bid,
    yes_ask, last_price) are on Kalshi's 0-100 cent scale — same as every other
    kalshi command — read via the migration-tolerant _price_cents/_volume_units
    helpers so they work whether the API returns legacy cent fields or the newer
    *_dollars/*_fp string fields. implied_probability is the 0-1 form
    (last_price / 100). These are PREDICTION-MARKET prices, NOT bookmaker odds.

    Params:
        game (str): 'cs2', 'lol', or 'dota2' (default: all).
        status (str): Market status (default 'open').
        limit (int): Max markets per game (default 50, max 200).
    """
    try:
        params = request_data.get("params", {})
        game = str(params.get("game") or "").lower()
        status = params.get("status", "open")
        limit = min(int(params.get("limit", 50)), 200)

        if game and game not in ESPORTS_SERIES:
            return _error(f"Unknown game '{game}'. Available: {', '.join(ESPORTS_SERIES)}")
        series_tickers = [ESPORTS_SERIES[game]] if game else list(ESPORTS_SERIES.values())

        out = []
        failed_series, partial_series, errors, cut = [], [], {}, {}
        budget = _page_budget()
        for st in series_tickers:
            read = {}
            listed, err = _fetch_markets_paged({"series_ticker": st, "status": status}, limit, read, budget)
            if read.get("cut"):
                cut[st] = read["cut"]
            if err:
                # A list that failed is not a list with no markets: name it, as search_markets
                # does. One that failed after its first page keeps the pages read.
                (partial_series if listed else failed_series).append(st)
                errors[st] = err["message"]
            for m in listed:
                # Cents (0-100), migration-tolerant — consistent with search_markets.
                yes_bid = _price_cents(m, "yes_bid")
                yes_ask = _price_cents(m, "yes_ask")
                last_price = _price_cents(m, "last_price")
                # Prefer last trade; fall back to the bid/ask midpoint.
                implied_cents = last_price
                if not implied_cents and yes_bid and yes_ask:
                    implied_cents = round((yes_bid + yes_ask) / 2)
                # Guard against out-of-range/garbage prices before deriving odds.
                valid = 0 < implied_cents <= 100
                out.append(
                    {
                        "ticker": m.get("ticker", ""),
                        "event_ticker": m.get("event_ticker", ""),
                        "title": m.get("title", ""),
                        "yes_side": m.get("yes_sub_title", ""),
                        "no_side": m.get("no_sub_title", ""),
                        "yes_bid": yes_bid,
                        "yes_ask": yes_ask,
                        "last_price": last_price,
                        "implied_probability": round(implied_cents / 100, 4) if valid else None,
                        "decimal_odds": round(100 / implied_cents, 2) if valid else None,
                        "volume": _volume_units(m),
                        "open_interest": m.get("open_interest"),
                        "status": m.get("status", ""),
                    }
                )
        if len(failed_series) == len(series_tickers):
            return _error(f"Kalshi esports markets could not be read; {_missing_lists(failed_series, [], errors)}")
        missing = _gap_note(failed_series, partial_series, errors, cut)
        return _success(
            {
                "markets": out,
                "count": len(out),
                "game": game or "all",
                **_gap_fields(failed_series, partial_series, errors, cut),
            },
            f"Retrieved {len(out)} esports markets" + (f"; the listing is incomplete, {missing}" if missing else ""),
        )
    except Exception as e:
        return _error(f"Error fetching esports odds: {e}")
