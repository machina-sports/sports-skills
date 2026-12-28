import gzip
import hashlib
import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date as _date
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sports_skills import _replay, _shared_cache, _tls
from sports_skills._two_way_book import MAX_BOOK_SPREAD, buy_prices

# ============================================================
# Configuration
# ============================================================

GAMMA_BASE_URL = "https://gamma-api.polymarket.com"
CLOB_BASE_URL = "https://clob.polymarket.com"
# Polymarket US is a separate venue with its own public, keyless read API.
US_GATEWAY_BASE_URL = "https://gateway.polymarket.us"
US_WEB_BASE_URL = "https://polymarket.us"
# Data API v2 (public trade feed); v1 was retired on 2026-11-02.
DATA_BASE_URL = "https://data-api.polymarket.com"
GLOBAL_WEB_BASE_URL = "https://polymarket.com"

# Sports tag ID on Polymarket
SPORTS_TAG_ID = 1

# Common sport-related tags for filtering
SPORT_TAGS = {
    "sports": 1,
    "basketball": 28,
    "nba": 28,
}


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
        return _shared_cache.get_or_wait(f"polymarket:{key}")
    return _shared_cache.get(f"polymarket:{key}")


def _cache_set(key, value, ttl=300):
    with _cache_lock:
        if len(_cache) > 500:
            now = time.monotonic()
            expired = [k for k, (_, exp) in _cache.items() if now > exp]
            for k in expired:
                del _cache[k]
        _cache[key] = (value, time.monotonic() + ttl)
    _shared_cache.put(f"polymarket:{key}", value, ttl)


# ============================================================
# Rate Limiters (Token Bucket)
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


# Gamma API: 300 req/10s for /markets, 500 req/10s for /events
_gamma_rate_limiter = _RateLimiter(max_tokens=25, refill_rate=25.0)
# CLOB API: 1500 req/10s for price endpoints
_clob_rate_limiter = _RateLimiter(max_tokens=50, refill_rate=50.0)
# Polymarket US public gateway: stay well under its shared 25 req/s budget.
_us_rate_limiter = _RateLimiter(max_tokens=10, refill_rate=10.0)
_data_rate_limiter = _RateLimiter(max_tokens=10, refill_rate=10.0)


# ============================================================
# HTTP Helpers
# ============================================================

# Polymarket requires its own User-Agent — keep it separate from the ESPN one.
_USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


def _cached_read(api, base_url, limiter, endpoint, params, ttl, body=None):
    """A public read through the cache. Never raises; an error dict for a failed read.

    A cached entry is checked against the read's shape too: one of another shape (kept by an
    older version, or by another process) is dropped and read again, not served or refused forever.
    """
    url = f"{base_url}{endpoint}"
    if params:
        clean_params = {k: v for k, v in params.items() if v is not None and v != ""}
        if clean_params:
            url += "?" + urllib.parse.urlencode(clean_params, doseq=True)
    cache_key = f"{api}:{endpoint}:{json.dumps(body or params or {}, sort_keys=True)}"
    cached = _cache_get(cache_key, wait=True)
    if cached is not None and _shape_error(api, endpoint, cached) is None:
        return cached
    # Not cached, or cached in another shape: read again (a good reply replaces the stale entry).
    return _get_json(url, limiter, cache_key, ttl, body, read=(api, endpoint))


def _gamma_request(endpoint, params=None, ttl=120):
    """Gamma API request (public, no auth). Cached."""
    return _cached_read("gamma", GAMMA_BASE_URL, _gamma_rate_limiter, endpoint, params, ttl)


def _clob_request(endpoint, params=None, ttl=30, body=None):
    """CLOB API request (public reads, no auth). Cached with shorter TTL. ``body`` is what a batch read asks for."""
    return _cached_read("clob", CLOB_BASE_URL, _clob_rate_limiter, endpoint, params, ttl, body)


def _us_request(endpoint, params=None, ttl=60):
    """Polymarket US public gateway request (no auth). Cached."""
    return _cached_read("us", US_GATEWAY_BASE_URL, _us_rate_limiter, endpoint, params, ttl)


def _data_request(endpoint, params=None, ttl=30):
    """Data API v2 request (public reads, no auth). Cached."""
    return _cached_read("data", DATA_BASE_URL, _data_rate_limiter, endpoint, params, ttl)


# ============================================================
# Response Shapes
# ============================================================
# Every public read states the shape it expects. A reply of another shape (a decoded error
# document, a maintenance page, schema drift) is a failed read: it is returned as the same
# error object a 503 gives and is never cached, so it cannot be read as "no markets" or a 0 price.


_DECIMAL = re.compile(r"\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\s*")


def _exact(value):
    """The exact value of a JSON number or a plain decimal string, else None. Never raises.

    ``True``/``False``, ``NaN``, ``Infinity`` and strings such as ``"0.5_0"`` are not numbers.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        if not _DECIMAL.fullmatch(value):
            return None
    elif not isinstance(value, (int, float)):
        return None
    try:
        exact = Decimal(value.strip() if isinstance(value, str) else value)
    except (InvalidOperation, ValueError, TypeError):
        return None
    return exact if exact.is_finite() else None


def _number(value):
    """A finite float from a JSON number or a plain decimal string, else None (also for one too large for a float)."""
    exact = _exact(value)
    if exact is None:
        return None
    number = float(exact)
    return number if math.isfinite(number) else None


def _shown(exact):
    """The float shown for an exact value, or None when it is not that value's float.

    A value too small for a float (``"1e-400"``) would show as 0 while it is not 0, so it is refused;
    a zero is always shown as ``0.0``, never ``-0.0``.
    """
    number = float(exact)
    if not math.isfinite(number) or (number == 0) != (exact == 0):
        return None
    return number + 0.0


def _unit(value, zero_ok=True):
    """The one reader for every Polymarket price: a float in [0, 1] (in (0, 1] without ``zero_ok``), else None.

    The range is checked on the exact value and on the float that will be shown, so ``"1.0000000000000001"``
    and ``"-1e-400"`` are outside it rather than rounded to 1.0 and -0.0, and ``"1e-400"`` is not shown as 0.
    """
    exact = _exact(value)
    if exact is None or exact < 0 or exact > 1 or (exact == 0 and not zero_ok):
        return None
    return _shown(exact)


def _size(value):
    """A size or amount: a number of at least 0, the sign read on the exact value, else None."""
    exact = _exact(value)
    if exact is None or exact < 0:
        return None
    return _shown(exact)


def _in_unit(value, zero_ok=False):
    return _unit(value, zero_ok=zero_ok) is not None


def _rows(key, row_ok, what):
    """A list whose every row passes ``row_ok``, or (when ``key``) an object with such a list under ``key``."""

    def ok(d):
        if key and isinstance(d, dict):
            d = d.get(key)
        return isinstance(d, list) and all(row_ok(row) for row in d)

    return (f"a list of {what}" + (f" (or an object with a '{key}' list of them)" if key else ""), ok)


def _ident(value):
    """A usable id: non-empty text or an integer (not a boolean)."""
    return (isinstance(value, str) and bool(value.strip())) or (isinstance(value, int) and not isinstance(value, bool))


def _has_any(*keys):
    return lambda row: isinstance(row, dict) and any(_ident(row.get(k)) for k in keys)


def _absent(row, key):
    return row.get(key) is None


def _list_of(row, key, item_ok, optional=True):
    """``row[key]`` is a list whose items pass ``item_ok``; absent is fine when ``optional`` (a null is not)."""
    if optional and key not in row:
        return True
    value = row.get(key)
    return isinstance(value, list) and all(map(item_ok, value))


def _prices(value):
    """Gamma ``outcomePrices``: absent, or a list (or JSON text of one) of prices. A supplied but bad price is refused."""
    if value is None or value == "":
        return True
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return False
    return isinstance(value, list) and all(_unit(price) is not None for price in value)


def _market_row(row):
    return (
        _has_any("id", "conditionId", "slug")(row)
        and _prices(row.get("outcomePrices"))
        and (_absent(row, "events") or _list_of(row, "events", lambda e: isinstance(e, dict)))
    )


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _market_detail(row):
    """A market detail: a market row carrying what its readers use (its question or its condition id).

    An error document that happens to carry an ``id`` (``{"id": ..., "code": 503, "message": ...}``) has neither.
    """
    return _market_row(row) and (_text(row.get("question")) or _ident(row.get("conditionId")))


def _event_row(row):
    return (
        _has_any("id", "slug")(row)
        and _list_of(row, "markets", _market_row)
        and _list_of(row, "tags", lambda t: isinstance(t, (dict, str)))
    )


def _level(row):
    """A book level: a price in [0, 1] and a size that is a number of at least 0 (a size of 0 is no depth)."""
    size = _size(row.get("size")) if isinstance(row, dict) else None
    return isinstance(row, dict) and _unit(row.get("price")) is not None and size is not None


def _book(d):
    return isinstance(d, dict) and all(isinstance(d.get(side), list) and all(map(_level, d[side])) for side in ("bids", "asks"))


def _object(key_ok, what):
    return (what, lambda d: isinstance(d, dict) and key_ok(d))


def _priced(key, zero_ok=False):
    """A price field: a finite number in (0, 1] (or [0, 1] with ``zero_ok``). A missing or non-numeric price, a boolean, NaN or one outside the range is not a price."""
    span = "[0, 1]" if zero_ok else "(0, 1]"
    return _object(lambda d: _in_unit(d.get(key), zero_ok=zero_ok), f"an object with a '{key}' price in {span}")


def _touches(d):
    return all(isinstance(row, dict) and all(_in_unit(row.get(side), zero_ok=True) for side in row) for row in d.values())


def _point(row):
    return isinstance(row, dict) and _number(row.get("timestamp")) is not None and _in_unit(row.get("price"), zero_ok=True)


def _quote_ok(quote):
    """A US quote, ``{value, currency}`` or a bare price: absent is no quote; supplied, it must be a price."""
    if quote is None:
        return True
    return _quote_value(quote) is not None


def _quotes_ok(row, *keys):
    return all(_quote_ok(row.get(key)) for key in keys)


def _us_event_row(row):
    return _has_any("id", "slug")(row) and _list_of(
        row, "markets", lambda m: isinstance(m, dict) and _quotes_ok(m, "bestBidQuote", "bestAskQuote")
    )


def _trade_row(row):
    return (
        isinstance(row, dict)
        and isinstance(row.get("side"), str)
        and _unit(row.get("price")) is not None
        and _size(row.get("size")) is not None
    )


_SPORT_FIELDS = ("series", "tags", "ordering")


def _sport_field(value):
    return isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool))


def _sport_row(row):
    """A /sports row: a non-blank code, and its series, tags and ordering (when sent) as text or a number."""
    return isinstance(row, dict) and _text(row.get("sport")) and all(_sport_field(row.get(k, "")) for k in _SPORT_FIELDS)


def _sports(d):
    # Polymarket always lists its sports: an empty list is a broken reply, not "no sports".
    return isinstance(d, list) and bool(d) and all(map(_sport_row, d))


def _market_types(d):
    types = d.get("marketTypes") if isinstance(d, dict) else d
    return isinstance(types, list) and all(isinstance(t, str) and t for t in types)


_SHAPES = (
    ("gamma", re.compile(r"/markets"), _rows("markets", _market_row, "markets with an id or slug")),
    ("gamma", re.compile(r"/events"), _rows("events", _event_row, "events with an id or slug")),
    ("gamma", re.compile(r"/series"), _rows("series", _has_any("id"), "series with an id")),
    # A search that finds nothing sends its page and no events.
    (
        "gamma",
        re.compile(r"/public-search"),
        _object(lambda d: isinstance(d.get("pagination"), dict) and _list_of(d, "events", _event_row), "a page of events with an id or slug"),
    ),
    ("gamma", re.compile(r"/sports"), ("a non-empty list of sports with a code", _sports)),
    ("gamma", re.compile(r"/sports/market-types"), ("a list (or an object with a 'marketTypes' list) of type names", _market_types)),
    ("gamma", re.compile(r"/markets/[^/]+"), _object(_market_detail, "a market with an id or slug and its question or condition id")),
    ("gamma", re.compile(r"/events/[^/]+"), _object(_event_row, "an event with an id or slug")),
    ("clob", re.compile(r"/midpoint"), _priced("mid")),
    # A midpoint of 0 is no market; a side or last-trade price of 0 is still a price.
    ("clob", re.compile(r"/price"), _priced("price", zero_ok=True)),
    ("clob", re.compile(r"/prices"), _object(_touches, "an object of 'BUY' and 'SELL' prices by token")),
    ("clob", re.compile(r"/last-trade-price"), _priced("price", zero_ok=True)),
    ("clob", re.compile(r"/books"), _rows(None, lambda row: _book(row) and _has_any("asset_id")(row), "order books with an asset id")),
    ("clob", re.compile(r"/book"), ("an order book with 'bids' and 'asks' levels", _book)),
    (
        "us",
        re.compile(r"/v1/markets/[^/]+/bbo"),
        _object(
            lambda d: isinstance(d.get("marketData"), dict) and _quotes_ok(d["marketData"], "bestBid", "bestAsk", "lastTradePx"),
            "an object with a 'marketData' object of prices",
        ),
    ),
    ("us", re.compile(r"/v1/events"), _object(lambda d: _list_of(d, "events", _us_event_row, optional=False), "an object with an 'events' list")),
    ("data", re.compile(r"/v2/prices-history"), _object(lambda d: _list_of(d, "data", _point, optional=False), "an object with a 'data' list of price points")),
    ("data", re.compile(r"/v2/trades"), _object(lambda d: _list_of(d, "data", _trade_row, optional=False), "an object with a 'data' list of trades")),
)


def _shape_error(api, endpoint, data):
    """None for a reply of the expected shape, else the error a failed read gives."""
    if isinstance(data, dict) and data.get("error"):
        return data
    for name, pattern, (expected, ok) in _SHAPES:
        if name == api and pattern.fullmatch(endpoint):
            try:
                fits = ok(data)
            except Exception:
                fits = False
            if fits:
                return None
            return {"error": True, "status_code": "unexpected reply", "message": f"Polymarket {endpoint} did not return {expected}"}
    return {"error": True, "status_code": "unexpected reply", "message": f"No expected shape is known for Polymarket {endpoint}"}


def _read(api, request, endpoint, kwargs):
    response = request(endpoint, **kwargs)
    return _shape_error(api, endpoint, response) or response


def _gamma(endpoint, **kwargs):
    """A Gamma read checked against the shape it should have (see _SHAPES)."""
    return _read("gamma", _gamma_request, endpoint, kwargs)


def _clob(endpoint, **kwargs):
    """A CLOB read checked against the shape it should have (see _SHAPES)."""
    return _read("clob", _clob_request, endpoint, kwargs)


def _us(endpoint, **kwargs):
    """A Polymarket US read checked against the shape it should have (see _SHAPES)."""
    return _read("us", _us_request, endpoint, kwargs)


def _data(endpoint, **kwargs):
    """A Data API read checked against the shape it should have (see _SHAPES)."""
    return _read("data", _data_request, endpoint, kwargs)


def _get_json(url, rate_limiter, cache_key, ttl, body=None, read=None):
    """The decoded reply, cached; or an error dict. Never raises, and never keeps the shared-cache claim.

    The caller claimed ``polymarket:{cache_key}`` in the shared cache; it is released here
    unless the reply was kept (keeping it releases the claim).
    """
    kept = False
    try:
        raw, err = _http_fetch(url, rate_limiter, json.dumps(body).encode() if body else None)
        if err is not None:
            return err
        try:
            data = json.loads(raw.decode())
        except Exception as e:
            return {"error": True, "message": str(e)}
        # Checked before caching: a reply of the wrong shape is not kept for the next call.
        shape = _shape_error(*read, data) if read else None
        if shape:
            return shape
        _cache_set(cache_key, data, ttl=ttl)
        kept = True
        return data
    except Exception as e:
        return {"error": True, "message": f"Polymarket read failed: {e}"}
    finally:
        if not kept:
            _shared_cache.release(f"polymarket:{cache_key}")


def _http_fetch(url, rate_limiter, body=None, **options):
    """Public read honouring ``SPORTS_SKILLS_REPLAY`` (see ``_replay``).

    Returns (data_bytes, None) or (None, error_dict). In replay mode no network
    call or rate-limit wait happens. Authenticated trading calls go through
    ``_cli`` / py_clob_client_v2 and are never recorded or replayed.
    """
    if body is None:
        return _replay.fetch(url, lambda: _live_http_fetch(url, rate_limiter))
    recorded = f"{url}#{hashlib.sha256(body).hexdigest()}"
    return _replay.fetch(recorded, lambda: _live_http_fetch(url, rate_limiter, body, **options))


def _live_http_fetch(url, rate_limiter, body=None, timeout=30):
    rate_limiter.acquire()
    req = urllib.request.Request(url, data=body)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", _USER_AGENT)
    req.add_header("Accept", "application/json")
    # Gamma serves /events pages with limit above 50 compressed only.
    req.add_header("Accept-Encoding", "gzip")

    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_tls.shared_context()) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            return raw, None
    except urllib.error.HTTPError as e:
        body = e.read().decode() if e.fp else ""
        return None, {"error": True, "status_code": e.code, "message": body}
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
    """Check if a response is an error. Returns error dict or None."""
    if isinstance(response, dict) and response.get("error"):
        code = response.get("status_code", "unknown")
        msg = response.get("message", "Unknown error")
        error = _error(f"API error ({code}): {msg}")
        # Keep replay_miss/replay_error visible in the public error shape.
        for flag in ("replay_miss", "replay_error"):
            if response.get(flag):
                error[flag] = True
        return error
    return None


# ============================================================
# Market Normalization
# ============================================================


def _parse_json_field(value):
    """Parse a field that may be a JSON string or already a list."""
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
        except (json.JSONDecodeError, TypeError):
            pass
    if isinstance(value, list):
        return value
    return []


def _listed_buy_prices(market, outcomes):
    """``buy_prices`` from an open two-way listing's own quotes, which are its first outcome's."""
    if len(outcomes) != 2 or market.get("active") is not True or market.get("closed") is not False:
        return None
    return buy_prices(_unit(market.get("bestBid")), _unit(market.get("bestAsk")))


def _normalize_market(market):
    """Normalize a Gamma API market response to a consistent format.

    An outcome's ``price`` is Gamma's, the middle of the book. ``buy_price`` is what a buyer pays; without
    a price to buy at (``buy_prices``) the outcomes have none.
    """
    # Extract CLOB token IDs for price lookups — fields may be JSON strings
    clob_token_ids = _parse_json_field(market.get("clobTokenIds", []))
    outcomes = _parse_json_field(market.get("outcomes", []))
    outcome_prices = _parse_json_field(market.get("outcomePrices", []))

    # Parse outcome prices to floats
    # The same price reader as every other Polymarket price (a bad one was refused with the reply).
    parsed_prices = [_unit(p) for p in outcome_prices]

    buy_prices = _listed_buy_prices(market, outcomes)

    # Build outcomes list
    normalized_outcomes = []
    for i, outcome in enumerate(outcomes):
        entry = {"name": outcome}
        if i < len(parsed_prices) and parsed_prices[i] is not None:
            entry["price"] = round(parsed_prices[i], 4)
        if buy_prices:
            entry["buy_price"] = buy_prices[i]
        if i < len(clob_token_ids):
            entry["clob_token_id"] = clob_token_ids[i]
        normalized_outcomes.append(entry)

    return {
        "id": market.get("id", ""),
        "question": market.get("question", ""),
        "description": market.get("description", ""),
        "slug": market.get("slug", ""),
        "status": "active"
        if market.get("active") and not market.get("closed")
        else "closed"
        if market.get("closed")
        else "inactive",
        "outcomes": normalized_outcomes,
        "volume": _safe_float(market.get("volume")),
        "volume_24h": _safe_float(market.get("volume24hr")),
        "liquidity": _safe_float(market.get("liquidity")),
        "competitive": market.get("competitive", 0),
        "spread": _safe_float(market.get("spread")),
        "start_date": market.get("startDate", ""),
        "end_date": market.get("endDate", ""),
        "created_at": market.get("createdAt", ""),
        "updated_at": market.get("updatedAt", ""),
        # When these prices were true: the listing's own time, until ``_price_from_books`` reads the book.
        "price_at": market.get("updatedAt", ""),
        "event_id": market.get("events", [{}])[0].get("id", "") if market.get("events") else "",
        "sports_market_type": market.get("sportsMarketType", ""),
        "game_id": market.get("gameId", ""),
        "game_start_time": market.get("gameStartTime") or "",
        # Only real provider booleans; a missing flag stays None (unknown).
        "accepting_orders": _bool_or_none(market.get("acceptingOrders")),
        "enable_order_book": _bool_or_none(market.get("enableOrderBook")),
        "clob_token_ids": clob_token_ids,
        "tags": [t.get("label", "") if isinstance(t, dict) else t for t in (market.get("tags") or [])],
    }


#: Markets of one ``/prices`` request (it takes 500 rows, two for each market), and of one listing.
_MARKETS_PER_READ = 250
_MARKETS_PRICED = 1000
#: Seconds a listing waits for its books, in all.
_BOOKS_WAIT = 3


def _book_touches(token_ids):
    """({token: {"BUY": best bid, "SELL": best ask}}, the time of the reply), or None for a failed read.

    A token without an order book is absent. Never cached, so the time is the prices' own, and never
    slow: a listing has a price to fall back on.
    """
    rows = [{"token_id": token_id, "side": side} for token_id in token_ids for side in ("BUY", "SELL")]
    try:
        raw, err = _http_fetch(f"{CLOB_BASE_URL}/prices", _clob_rate_limiter, json.dumps(rows).encode(), timeout=2)
        touches = None if err else json.loads(raw.decode())
    except Exception:
        return None
    if touches is None or _shape_error("clob", "/prices", touches):
        return None
    return touches, datetime.now(timezone.utc).isoformat(timespec="seconds")


def _within(seconds, reads):
    """What each read returned, in order: None for one not done in ``seconds``, counted for them all.

    A request's own timeout starts over with every byte. A thread still waiting after ``seconds``
    neither changes the answer nor keeps the process open.
    """
    done = {}

    def run(i):
        done[i] = reads[i]()

    threads = [threading.Thread(target=run, args=(i,), daemon=True) for i in range(len(reads))]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + seconds
    for thread in threads:
        thread.join(max(0, deadline - time.monotonic()))
    return [done.get(i) for i in range(len(reads))]


def _price_from_books(markets):
    """Price a listing's open two-way markets from their order books as they are now, in place.

    Gamma's copy of a price can be minutes old. ``price`` becomes the middle of the book, ``buy_price`` what
    a buyer pays and ``price_at`` the time of the read. A book without a price to buy at (``buy_prices``)
    leaves no ``buy_price``. One more than ``MAX_BOOK_SPREAD`` wide, or a failed read, leaves the listed
    prices, with the listing's own ``spread`` and ``price_at``. A book read gives ``spread`` too.
    """
    two_way = [m for m in markets if m["status"] == "active" and len(m["outcomes"]) == 2 and m["clob_token_ids"]]
    two_way = two_way[:_MARKETS_PRICED]
    parts = [two_way[i : i + _MARKETS_PER_READ] for i in range(0, len(two_way), _MARKETS_PER_READ)]
    reads = _within(_BOOKS_WAIT, [lambda part=part: _book_touches([m["clob_token_ids"][0] for m in part]) for part in parts])
    for part, read in zip(parts, reads):
        if read is None:
            continue
        touches, read_at = read
        for market in part:
            touch = touches.get(market["clob_token_ids"][0]) or {}
            bid, ask = _unit(touch.get("BUY")), _unit(touch.get("SELL"))
            prices = buy_prices(bid, ask)
            for outcome in market["outcomes"]:
                outcome.pop("buy_price", None)
            # A side nobody quotes reads 0 or 1. Close to the other side, it is a line already decided.
            if None in (bid, ask) or not 0 <= round(ask - bid, 6) <= MAX_BOOK_SPREAD:
                continue
            middle = round((bid + ask) / 2, 4)
            # The book's own width, from the same read as its prices and of the same time.
            market["spread"] = round(ask - bid, 4)
            for outcome, price in zip(market["outcomes"], (middle, round(1 - middle, 4))):
                outcome["price"] = price
            for outcome, buy_price in zip(market["outcomes"], prices or ()):
                outcome["buy_price"] = buy_price
            market["price_at"] = read_at


def _normalize_event(event):
    """Normalize a Gamma API event response."""
    markets = event.get("markets") or []

    return {
        "id": event.get("id", ""),
        "title": event.get("title", ""),
        "description": event.get("description", ""),
        "slug": event.get("slug", ""),
        "status": "active"
        if event.get("active") and not event.get("closed")
        else "closed"
        if event.get("closed")
        else "inactive",
        # startDate is the listing time; startTime is the game kickoff.
        "start_date": event.get("startDate", ""),
        "end_date": event.get("endDate", ""),
        "game_start_time": event.get("startTime") or "",
        "created_at": event.get("createdAt", ""),
        "updated_at": event.get("updatedAt", ""),
        "volume": _safe_float(event.get("volume")),
        "liquidity": _safe_float(event.get("liquidity")),
        "competitive": event.get("competitive", 0),
        "market_count": len(markets),
        "markets": [_normalize_market(m) for m in markets] if markets else [],
        "tags": [t.get("label", "") if isinstance(t, dict) else t for t in event.get("tags", [])],
        "series_id": event.get("seriesId", ""),
    }


def _safe_float(value, default=0.0):
    """Safely convert a value to float. A zero is shown as ``0.0``, never ``-0.0``."""
    if value is None:
        return default
    try:
        return float(value) + 0.0
    except (ValueError, TypeError):
        return default


def _bool_or_none(value):
    return value if isinstance(value, bool) else None


# ============================================================
# Commands
# ============================================================


def get_sports_markets(request_data):
    """Get active sports prediction markets with optional filtering.

    Params:
        limit (int): Max results per page (default: 50, max: 100)
        offset (int): Pagination offset (default: 0)
        sports_market_types (str): Filter by type (e.g. 'moneyline', 'spreads', 'totals')
        game_id (str): Filter by specific game
        active (bool): Only active markets (default: True)
        closed (bool): Include closed markets (default: False)
        order (str): Sort field (default: 'volume')
        ascending (bool): Sort ascending (default: False)
    """
    try:
        params = request_data.get("params", {})

        query = {
            "tag_id": params.get("tag_id", SPORTS_TAG_ID),
            "limit": min(int(params.get("limit", 50)), 100),
            "offset": int(params.get("offset", 0)),
            "active": str(params.get("active", True)).lower(),
            "closed": str(params.get("closed", False)).lower(),
            "order": params.get("order", "volume"),
            "ascending": str(params.get("ascending", False)).lower(),
        }

        # Optional filters
        if params.get("sports_market_types"):
            query["sports_market_types"] = params["sports_market_types"]
        if params.get("game_id"):
            query["game_id"] = params["game_id"]

        response = _gamma("/markets", params=query)
        err = _check_error(response)
        if err:
            return err

        # Response is a list of markets
        markets = response if isinstance(response, list) else response.get("markets", response)
        if not isinstance(markets, list):
            markets = []

        normalized = [_normalize_market(m) for m in markets]
        _price_from_books(normalized)

        return _success(
            {
                "markets": normalized,
                "count": len(normalized),
                "offset": query["offset"],
            },
            f"Retrieved {len(normalized)} sports markets",
        )

    except Exception as e:
        return _error(f"Error fetching sports markets: {str(e)}")


def get_sports_events(request_data):
    """Get sports events (each event groups related markets).

    Params:
        limit (int): Max results (default: 50, max: 100)
        offset (int): Pagination offset (default: 0)
        active (bool): Only active events (default: True)
        closed (bool): Include closed events (default: False)
        order (str): Sort field (default: 'volume')
        ascending (bool): Sort ascending (default: False)
        series_id (str): Filter by series (league) ID
        sport (str): Sport code resolved to its league series via get_sports_config()
            (e.g. 'nba', 'ucl'). No date filtering: future fixtures are kept.
    """
    try:
        params = request_data.get("params", {})
        sport = str(params.get("sport") or "").lower()

        query = {
            "tag_id": params.get("tag_id", SPORTS_TAG_ID),
            "limit": min(int(params.get("limit", 50)), 100),
            "offset": int(params.get("offset", 0)),
            "active": str(params.get("active", True)).lower(),
            "closed": str(params.get("closed", False)).lower(),
            "order": params.get("order", "volume"),
            "ascending": str(params.get("ascending", False)).lower(),
        }

        if params.get("series_id"):
            query["series_id"] = params["series_id"]

        if sport:
            config = _get_sports_config()
            series_id = config.get(sport, {}).get("series")
            # Never widen a league listing to every sport.
            if not series_id:
                return _unresolved_sport(sport, config) or _error(f"Could not resolve Polymarket sport '{sport}' to a series; see get_sports_config()")
            if query.get("series_id") and str(query["series_id"]) != str(series_id):
                return _error(f"series_id {query['series_id']!r} does not match sport '{sport}' ({series_id})")
            query["series_id"] = series_id
            # The league series is the scope; only an explicit tag_id narrows it further.
            if "tag_id" not in params:
                del query["tag_id"]

        response = _gamma("/events", params=query)
        err = _check_error(response)
        if err:
            return err

        events = response.get("events") if isinstance(response, dict) else response
        if not _valid_event_page(events):
            return _error("Unexpected Polymarket /events response")

        normalized = [_normalize_event(e) for e in events]
        _price_from_books([m for e in normalized for m in e["markets"]])

        data = {"events": normalized, "count": len(normalized), "offset": query["offset"]}
        if sport:
            data["sport"] = sport
        return _success(data, f"Retrieved {len(normalized)} sports events")

    except Exception as e:
        return _error(f"Error fetching sports events: {str(e)}")


def get_series(request_data):
    """Get all series (leagues, recurring event groups).

    Params:
        limit (int): Max results (default: 100)
        offset (int): Pagination offset (default: 0)
    """
    try:
        params = request_data.get("params", {})

        query = {
            "limit": min(int(params.get("limit", 100)), 200),
            "offset": int(params.get("offset", 0)),
        }

        response = _gamma("/series", params=query, ttl=600)
        err = _check_error(response)
        if err:
            return err

        series_list = response if isinstance(response, list) else response.get("series", response)
        if not isinstance(series_list, list):
            series_list = []

        normalized = []
        for s in series_list:
            normalized.append(
                {
                    "id": s.get("id", ""),
                    "title": s.get("title", ""),
                    "slug": s.get("slug", ""),
                    "description": s.get("description", ""),
                    "image": s.get("image", ""),
                    "created_at": s.get("createdAt", ""),
                    "updated_at": s.get("updatedAt", ""),
                }
            )

        return _success(
            {"series": normalized, "count": len(normalized)},
            f"Retrieved {len(normalized)} series",
        )

    except Exception as e:
        return _error(f"Error fetching series: {str(e)}")


def get_market_details(request_data):
    """Get detailed information for a specific market.

    Params:
        market_id (str): Market ID (numeric)
        slug (str): Market slug (alternative to ID)
    """
    try:
        params = request_data.get("params", {})
        market_id = params.get("market_id", "")
        slug = params.get("slug", "")

        if not market_id and not slug:
            return _error("Either market_id or slug is required")

        endpoint = f"/markets/{slug}" if slug else f"/markets/{market_id}"
        response = _gamma(endpoint, ttl=60)
        err = _check_error(response)
        if err:
            return err

        if not response or (isinstance(response, dict) and not response.get("id")):
            return _error(f"Market not found: {market_id or slug}")

        normalized = _normalize_market(response)
        _price_from_books([normalized])

        return _success(normalized, f"Retrieved market: {normalized.get('question', '')}")

    except Exception as e:
        return _error(f"Error fetching market details: {str(e)}")


def get_event_details(request_data):
    """Get detailed information for a specific event (includes nested markets).

    Params:
        event_id (str): Event ID (numeric)
        slug (str): Event slug (alternative to ID)
    """
    try:
        params = request_data.get("params", {})
        event_id = params.get("event_id", "")
        slug = params.get("slug", "")

        if not event_id and not slug:
            return _error("Either event_id or slug is required")

        if slug:
            # Gamma resolves slugs via query param, not path (the path
            # segment must be a numeric id).
            response = _gamma("/events", params={"slug": slug}, ttl=60)
            if isinstance(response, list):
                response = response[0] if response else {}
        else:
            response = _gamma(f"/events/{event_id}", ttl=60)
        err = _check_error(response)
        if err:
            return err

        if not response or (isinstance(response, dict) and not response.get("id")):
            return _error(f"Event not found: {event_id or slug}")

        normalized = _normalize_event(response)
        _price_from_books(normalized["markets"])

        return _success(normalized, f"Retrieved event: {normalized.get('title', '')}")

    except Exception as e:
        return _error(f"Error fetching event details: {str(e)}")


def get_market_prices(request_data):
    """Get current prices for one or more markets from the CLOB API.

    Params:
        token_id (str): Single CLOB token ID
        token_ids (list): Multiple CLOB token IDs (batch)
    """
    try:
        params = request_data.get("params", {})
        token_id = params.get("token_id", "")
        token_ids = params.get("token_ids", [])

        if not token_id and not token_ids:
            return _error("Either token_id or token_ids is required")

        if token_id and not token_ids:
            # Single price lookup
            midpoint = _clob("/midpoint", params={"token_id": token_id})
            err = _check_error(midpoint)
            if err:
                return err

            buy_price = _clob("/price", params={"token_id": token_id, "side": "BUY"})
            sell_price = _clob("/price", params={"token_id": token_id, "side": "SELL"})

            price_data = {
                "token_id": token_id,
                "midpoint": _safe_float(midpoint.get("mid")),
                "buy_price": _safe_float(buy_price.get("price")) if not _check_error(buy_price) else None,
                "sell_price": _safe_float(sell_price.get("price")) if not _check_error(sell_price) else None,
            }

            return _success(price_data, "Price data retrieved")

        else:
            # Batch price lookup
            prices, failed = [], []
            for tid in token_ids[:20]:  # Cap at 20 to avoid rate limits
                midpoint = _clob("/midpoint", params={"token_id": tid})
                err = _check_error(midpoint)
                if err:
                    failed.append({"token_id": tid, "message": err["message"]})
                    continue
                prices.append(
                    {
                        "token_id": tid,
                        "midpoint": _safe_float(midpoint.get("mid")),
                    }
                )
            # A token whose read failed has an unknown price, not none: say which.
            if failed and not prices:
                return _error(f"Price reads failed for every token: {failed[0]['message']}", {"failed": failed})
            data = {"prices": prices, "count": len(prices)}
            if failed:
                data["warnings"] = failed
            return _success(
                data,
                f"Retrieved prices for {len(prices)} tokens"
                + (f" ({len(failed)} token reads failed; results incomplete)" if failed else ""),
            )

    except Exception as e:
        return _error(f"Error fetching market prices: {str(e)}")


def _depth(levels):
    """Book levels with a price and a positive size, as floats."""
    depth = []
    for level in levels:
        price = _unit(level.get("price")) if isinstance(level, dict) else None
        size = _size(level.get("size")) if isinstance(level, dict) else None
        if price is not None and size is not None and size > 0:
            depth.append({"price": price, "size": size})
    return depth


def _order_book(token_id, response):
    """One CLOB book, best price first."""
    bids = response.get("bids", [])
    asks = response.get("asks", [])

    # The CLOB returns price levels with the BEST price at the END of
    # each array (bids ascending, asks descending). Never assume order:
    # best bid is the highest bid, best ask is the lowest ask. Returned
    # arrays are sorted best-first so consumers reading [0] get the touch.
    # A level without a positive size is no depth: it neither sets the touch nor counts.
    norm_bids = sorted(_depth(bids), key=lambda level: level["price"], reverse=True)
    norm_asks = sorted(_depth(asks), key=lambda level: level["price"])
    best_bid = norm_bids[0]["price"] if norm_bids else 0
    best_ask = norm_asks[0]["price"] if norm_asks else 0
    spread = round(best_ask - best_bid, 4) if best_bid and best_ask else None

    return {
        "token_id": token_id,
        "bids": norm_bids,
        "asks": norm_asks,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread": spread,
        "bid_depth": len(norm_bids),
        "ask_depth": len(norm_asks),
        # When the CLOB stamped this book (epoch milliseconds, as sent); absent if it did not.
        "timestamp": response.get("timestamp"),
    }


def market_orderbooks(token_ids, read_at=None):
    """{token id: order book}, up to 100 per request. A token whose request failed, or without a book, is absent.

    ``read_at``, if given, gets each token's epoch time its batch was answered.
    """
    books = {}
    for start in range(0, len(token_ids), 100):
        response = _clob("/books", body=[{"token_id": token_id} for token_id in token_ids[start : start + 100]])
        if _check_error(response):
            continue
        for entry in response:
            books[entry.get("asset_id")] = _order_book(entry.get("asset_id"), entry)
            if read_at is not None:
                read_at[entry.get("asset_id")] = time.time()
    return books


def get_order_book(request_data):
    """Get the full order book for a market from the CLOB API.

    Params:
        token_id (str): CLOB token ID (required)
    """
    try:
        params = request_data.get("params", {})
        token_id = params.get("token_id", "")

        if not token_id:
            return _error("token_id is required")

        response = _clob("/book", params={"token_id": token_id})
        err = _check_error(response)
        if err:
            return err

        book = _order_book(token_id, response)
        return _success(book, f"Order book retrieved ({book['bid_depth']} bids, {book['ask_depth']} asks)")

    except Exception as e:
        return _error(f"Error fetching order book: {str(e)}")


def get_sports_market_types(request_data):
    """Get all valid sports market types (moneyline, spreads, totals, props, etc.).

    No params required.
    """
    try:
        response = _gamma("/sports/market-types", ttl=3600)
        err = _check_error(response)
        if err:
            return err

        return _success(response, "Sports market types retrieved")

    except Exception as e:
        return _error(f"Error fetching sports market types: {str(e)}")


#: Seconds a search waits for Polymarket's own, in all.
_SEARCH_WAIT = 4
#: Markets of one event listed before the next event's.
_MARKETS_PER_EVENT = 10
#: Tags of many leagues: sports, basketball, cricket, soccer and games.
_SHARED_TAGS = frozenset({"1", "28", "517", "100350", "100639"})
#: Words for the outcome, which Polymarket often names otherwise: its "Super Bowl winner" is "Pro Football: 2027 Champion".
_WINNER_WORDS = frozenset(("win", "wins", "winner", "winners", "title"))
_OUTCOME_WORDS = _WINNER_WORDS | {"champion", "odds", "price", "prices", "market", "markets", "future", "futures"}


def _venue_search(query, sport):
    """(open sports markets that Polymarket's own search names, a line on their events, why a read failed).

    Only what has every word of ``query`` in its question or its event's title, slug or tags: the search
    also returns loose matches. The most traded event comes first, and an event's favorites. A market
    quoted more than ``MAX_BOOK_SPREAD`` wide has no real price: its event is named, and it is left out.
    """
    champion = " ".join("champion" if word in _WINNER_WORDS else word for word in query.split())
    core = " ".join(word for word in query.split() if word not in _OUTCOME_WORDS)
    queries = list(dict.fromkeys([query, champion, core if " " in core else query]))
    reads = [
        lambda q=q: _gamma("/public-search", params={"q": q, "limit_per_type": 20, "events_status": "active"}, ttl=60)
        for q in queries
    ]
    config, *replies = _within(_SEARCH_WAIT, [_get_sports_config, *reads])
    config = config or {}
    tags = {tag for code in ([sport] if sport else config) for tag in str(config.get(code, {}).get("tags") or "").split(",") if tag}
    tags = (tags - _SHARED_TAGS if sport else tags) or {str(SPORTS_TAG_ID)}

    failure, events = "", {}
    for reply in replies:
        if reply is None:
            failure = f"no answer in {_SEARCH_WAIT} seconds"
        elif _check_error(reply):
            failure = _check_error(reply)["message"]
        else:
            events.update((event.get("id") or event.get("slug"), event) for event in reply.get("events", []))

    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    rows, priced, unpriced = [], [], []
    for event in sorted(events.values(), key=lambda e: -_safe_float(e.get("volume"))):
        labels = [tag for tag in event.get("tags", []) if isinstance(tag, dict)]
        if tags.isdisjoint(str(tag.get("id")) for tag in labels):
            continue
        about = " ".join(str(text or "") for text in (event.get("title"), event.get("slug"), *(tag.get("slug") for tag in labels)))
        found = [
            m
            for m in event.get("markets", [])
            if m.get("active") is True
            and _market_not_known_unavailable(m)
            and (m.get("endDate") or yesterday)[:10] >= yesterday
            and any(_query_matches(q, f"{about} {m.get('question')}") for q in queries)
        ]
        bids = {id(m): _unit(m.get("bestBid")) or 0 for m in found}
        quoted = [m for m in found if round((_unit(m.get("bestAsk")) or 1) - bids[id(m)], 6) <= MAX_BOOK_SPREAD]
        quoted.sort(key=lambda m: -(_unit((_parse_json_field(m.get("outcomePrices")) or [0])[0]) or 0))
        # A game's winner before its other lines: there can be dozens, the most lopsided first.
        quoted.sort(key=lambda m: m.get("sportsMarketType") != "moneyline")
        rows += [(n // _MARKETS_PER_EVENT, m) for n, m in enumerate(quoted)]
        title = str(event.get("title") or "").strip()
        if quoted:
            priced.append(f"{title} ({len(quoted)})")
        if len(found) > len(quoted):
            top, note = max(found, key=lambda m: bids[id(m)]), ""
            if quoted and top not in quoted and len(priced) == 1 and not unpriced:  # the most traded event
                note = (
                    f", and the highest bid there is for one of them: {top.get('groupItemTitle') or top.get('question')},"
                    f" {bids[id(top)] * 100:g}¢ bid and {(_unit(top.get('bestAsk')) or 1) * 100:g}¢ asked,"
                    " so say that there is no clear favorite"
                )
            unpriced.append(f"{title} ({len(found) - len(quoted)}{note})")
    rows.sort(key=lambda row: row[0])
    line = ""
    for names, what in (
        (priced, f"Polymarket's own search has {len(rows)} with a real price"),
        (unpriced, "Open, with nobody really pricing them yet"),
    ):
        if names:
            line += f". {what}: {'; '.join(names[:8])}" + (f"; and {len(names) - 8} more" if len(names) > 8 else "")
    return [m for _, m in rows], line, failure


def search_markets(request_data):
    """Find sports markets by keyword, sport, or market type.

    Searches the /markets endpoint directly (returns single-game markets)
    and optionally filters by sport (league series) via the /sports config.
    When fewer than ``limit`` markets on those lists have the keyword in their
    name, asks Polymarket's own search too, which knows futures.

    Params:
        query (str): Keyword to match in market questions/slugs or event titles
        sport (str): Sport code to filter by league (e.g. 'nba', 'epl', 'nfl',
            'nhl', 'mlb', 'bun', 'fl1', 'sea', 'ucl', 'mls', 'atp', 'wta').
            Resolves to the correct series_id automatically.
        sports_market_types (str): Filter by type (e.g. 'moneyline', 'spreads', 'totals')
        tag_id (int): Tag ID (default: 1 = Sports)
        limit (int): Max results (default: 20, max: 100)
        lists_only (bool): Never ask Polymarket's own search (default: False)
    """
    try:
        params = request_data.get("params", {})
        query = " ".join(str(params.get("query") or "").lower().split())
        sport = str(params.get("sport") or "").lower()
        limit = min(int(params.get("limit", 20)), 100)
        smt = params.get("sports_market_types", "")

        # If sport is specified, resolve to series_id and search via events
        series_id = params.get("series_id")
        if sport and not series_id:
            config = _get_sports_config()
            series_id = config.get(sport, {}).get("series")
            if not series_id:
                # Never widen a league search to every sport.
                return _unresolved_sport(sport, config) or _error(f"Could not resolve Polymarket sport '{sport}' to a series; see get_sports_config()")

        all_markets = []
        seen_ids = set()
        # Reads that failed beside others: what the others found is kept, and the gap is said.
        failed_reads, attempted = [], 0
        # The markets whose own or whose event's name has the query, not only the event's description.
        named = []

        def _add(m, event=None):
            # An open event can hold closed markets: each market's own flags
            # decide, and only real booleans count.
            if m.get("active") is True and m.get("closed") is not True and m.get("id", "") not in seen_ids:
                seen_ids.add(m.get("id", ""))
                all_markets.append(_normalize_market(m))
                if query and _text_match_market(query, {**m, "events": [event]} if event else m):
                    named.append(m)

        # Strategy 1: If we have a series_id (from sport param), query events for that league.
        # Order by VOLUME, not startDate: many Polymarket events carry placeholder
        # start dates (e.g. World Cup moneyline events show an April date for a June
        # game), so startDate-desc sorting buries the liquid 1X2 winner markets past
        # the 100-event limit, leaving only props. Volume-desc surfaces the tradeable
        # markets first.
        if series_id:
            event_params = {
                "series_id": series_id,
                "limit": 100,
                "active": "true",
                "closed": "false",
                "order": "volume",
                "ascending": "false",
            }
            response = _gamma("/events", params=event_params, ttl=60)
            # Sole source for a league search: a provider error is not "no markets".
            err = _check_error(response)
            if err:
                return err
            attempted += 1
            events = response if isinstance(response, list) else response.get("events", response)
            if isinstance(events, list):
                for e in events:
                    if query and not _text_match(query, e):
                        continue
                    markets = e.get("markets", [])
                    if smt:
                        markets = [m for m in markets if m.get("sportsMarketType", "") == smt]
                    for m in markets:
                        _add(m, e)

        # Strategy 2: Query /markets directly (returns single-game markets by volume).
        # Unscoped by league, so it never refills a league-filtered search.
        if not series_id and len(all_markets) < limit:
            market_params = {
                "tag_id": params.get("tag_id", SPORTS_TAG_ID),
                "limit": 100,
                "active": "true",
                "closed": "false",
                "order": "volume",
                "ascending": "false",
            }
            if smt:
                market_params["sports_market_types"] = smt

            attempted += 1
            response = _gamma("/markets", params=market_params, ttl=60)
            err = _check_error(response)
            if err:
                failed_reads.append({"stage": "markets", "message": err["message"]})
            else:
                markets = response if isinstance(response, list) else response.get("markets", response)
                if isinstance(markets, list):
                    for m in markets:
                        if query and not _text_match_market(query, m):
                            continue
                        _add(m)

        # Strategy 3: If query provided but no sport, also search /events by volume
        # to find single-game events by name (volume-desc, not startDate — placeholder
        # start dates otherwise bury liquid winner markets; see Strategy 1).
        if query and not series_id and len(all_markets) < limit:
            event_params = {
                "tag_id": params.get("tag_id", SPORTS_TAG_ID),
                "limit": 100,
                "active": "true",
                "closed": "false",
                "order": "volume",
                "ascending": "false",
            }
            attempted += 1
            response = _gamma("/events", params=event_params, ttl=60)
            err = _check_error(response)
            if err:
                failed_reads.append({"stage": "events", "message": err["message"]})
            else:
                events = response if isinstance(response, list) else response.get("events", response)
                if isinstance(events, list):
                    for e in events:
                        if not _text_match(query, e):
                            continue
                        markets = e.get("markets", [])
                        if smt:
                            markets = [m for m in markets if m.get("sportsMarketType", "") == smt]
                        for m in markets:
                            _add(m, e)

        if attempted and len(failed_reads) == attempted:
            # Every read failed: that is an outage, not "no markets".
            return _error("Polymarket search failed: " + "; ".join(f"{f['stage']}: {f['message']}" for f in failed_reads))
        venue_line = ""
        every_sport = not params.get("series_id") and str(params.get("tag_id") or SPORTS_TAG_ID) == str(SPORTS_TAG_ID)
        # A full list of futures is only some of them, in no order: the favorite can be missing.
        futures = not any(m.get("sportsMarketType") for m in named)
        if query and (len(named) < limit or futures) and not smt and every_sport and not params.get("lists_only"):
            attempted += 1
            found, venue_line, failure = _venue_search(query, sport)
            if failure:
                failed_reads.append({"stage": "search", "message": failure})
            ids = {m.get("id", "") for m in found}
            all_markets = [_normalize_market(m) for m in found] + [m for m in all_markets if m["id"] not in ids]
        if query and not all_markets and not failed_reads and not venue_line:
            venue_line = f": no open sports market named '{query}' was found on Polymarket. Say that you could not find one, not that there is none"
        _price_from_books(all_markets[:limit])
        data = {
            "markets": all_markets[:limit],
            "count": len(all_markets[:limit]),
            "query": query or "(all sports)",
            "sport": sport or None,
        }
        if failed_reads:
            data["warnings"] = failed_reads
        return _success(
            data,
            f"Found {len(all_markets[:limit])} markets{venue_line}"
            + (f" ({len(failed_reads)} of {attempted} reads failed; results incomplete)" if failed_reads else ""),
        )

    except Exception as e:
        return _error(f"Error searching markets: {str(e)}")


def _query_matches(query, haystack):
    """Contiguous match, or token-AND for multi-word queries.

    Cross-venue callers build "<away> <home>" queries ("Orioles Rays") whose
    tokens are never contiguous in titles like "Orioles vs. Rays" — every
    token must appear, but not adjacently.

    Apostrophes are dropped on both sides: titles use a curly one ("2026
    Men’s US Open Winner") and slugs none ("2026-mens-us-open"), so a
    typed "Men's" otherwise matches neither.
    """
    query = re.sub(r"['’‘`]", "", str(query or "").lower())
    haystack = re.sub(r"['’‘`]", "", str(haystack or "").lower())
    if re.search(rf"(?<!\w){re.escape(query)}(?!\w)", haystack):
        return True
    tokens = query.split()
    return len(tokens) > 1 and all(re.search(rf"(?<!\w){re.escape(token)}(?!\w)", haystack) for token in tokens)


def _text_match(query, event):
    """Check if query matches event title, description, or slug."""
    q = query.lower()
    fields = [event.get("title"), event.get("description"), event.get("slug")]
    return any(_query_matches(q, field) for field in fields if field)


def _text_match_market(query, market):
    """Check if query matches market question, slug, or parent event title."""
    q = query.lower()
    fields = [market.get("question"), market.get("slug")]
    for event in market.get("events") or []:
        fields.extend([event.get("title"), event.get("slug")])
    return any(_query_matches(q, field) for field in fields if field)


def get_sports_config(request_data):
    """Get available sports and their series IDs for filtering.

    Returns a mapping of sport codes to their metadata (series_id, tags).
    Use the sport code with search_markets(sport='nba') or get_todays_events(sport='epl').

    No params required.
    """
    try:
        config = _get_sports_config()
        if not config:
            cause = getattr(config, "failure", None)
            return _error("Failed to fetch sports configuration" + (f": {cause}" if cause else ""))

        sports = []
        for code, info in sorted(config.items()):
            sports.append(
                {
                    "sport": code,
                    "series_id": info.get("series", ""),
                    "tags": info.get("tags", ""),
                }
            )

        return _success(
            {"sports": sports, "count": len(sports)},
            f"Retrieved {len(sports)} sport configurations",
        )

    except Exception as e:
        return _error(f"Error fetching sports config: {str(e)}")


class _UnreadConfig(dict):
    """The empty mapping from a /sports read that failed, carrying why: an outage is not an unknown sport."""

    def __init__(self, failure):
        super().__init__()
        self.failure = failure


def _unresolved_sport(sport, config):
    """The error for a sport with no series: the failed /sports read when there was one."""
    failure = getattr(config, "failure", None)
    if failure:
        return _error(f"Could not read Polymarket's sports list to resolve '{sport}': {failure}")
    return None


def _get_sports_config():
    """Fetch and cache the /sports endpoint mapping sport→series. A failed read is not cached."""
    cache_key = "sports_config"
    cached = _cache_get(cache_key)
    # The derived mapping is checked like a raw entry: one that is empty or of another shape is built again.
    if _sports_config_ok(cached):
        return cached

    response = _gamma("/sports", ttl=3600)
    err = _check_error(response)
    if err or not isinstance(response, list):
        return _UnreadConfig(err["message"] if err else "Unexpected Polymarket /sports response")
    config = {}
    for s in response:
        code = s.get("sport", "")
        if code:
            config[code] = {
                "series": s.get("series", ""),
                "tags": s.get("tags", ""),
                "ordering": s.get("ordering", ""),
            }
    _cache_set(cache_key, config, ttl=3600)
    return config


def _sports_config_ok(config):
    """A derived config holds what a /sports reply that passed its check gives: non-blank codes and their fields."""
    return (
        isinstance(config, dict)
        and bool(config)
        and all(
            _text(code) and isinstance(v, dict) and all(_sport_field(v.get(k)) for k in _SPORT_FIELDS)
            for code, v in config.items()
        )
    )


_KICKOFF_RE = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(Z|[+-]\d{2}(?::?\d{2})?)")
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# compact=True keeps identity, kickoff, status, order flags and token IDs; no descriptions.
_COMPACT_EVENT_KEYS = ("id", "title", "slug", "status", "game_start_time", "start_date", "end_date")
_COMPACT_EVENT_KEYS += ("series_id", "market_count", "markets")
_COMPACT_MARKET_KEYS = ("id", "question", "slug", "status", "sports_market_type", "game_id", "game_start_time")
_COMPACT_MARKET_KEYS += ("end_date", "accepting_orders", "enable_order_book", "outcomes", "price_at", "clob_token_ids")


def _parse_kickoff(value):
    """Offset-aware datetime from a Gamma timestamp, else None.

    Accepts '2026-10-30T00:00:00Z' (event startTime) and '2026-10-30 00:00:00+00'
    (market gameStartTime); both are rewritten to a +HH:MM offset that
    Python 3.9 fromisoformat understands. A naive timestamp is unknown, not UTC.
    """
    match = _KICKOFF_RE.fullmatch(value.strip()) if isinstance(value, str) else None
    if not match:
        return None
    day, clock, offset = match.groups()
    if offset == "Z":
        offset = "+00:00"
    elif len(offset) == 3:
        offset += ":00"
    elif ":" not in offset:
        offset = f"{offset[:3]}:{offset[3:]}"
    try:
        return datetime.fromisoformat(f"{day}T{clock}{offset}")
    except ValueError:
        return None


def _event_kickoff(event):
    """(kickoff, raw value) for an event, or (None, "") when it is unknown.

    event.startTime is authoritative. Without it, the nested markets'
    gameStartTime is used only when every present value parses and agrees.
    Listing startDate, endDate and the bare eventDate are never used.
    """
    raw = event.get("startTime")
    if raw not in (None, ""):
        kickoff = _parse_kickoff(raw)
        return (kickoff, raw) if kickoff else (None, "")
    found = {}
    for market in event.get("markets") or []:
        value = market.get("gameStartTime")
        if value in (None, ""):
            continue
        kickoff = _parse_kickoff(value)
        if kickoff is None:
            return None, ""
        found.setdefault(kickoff, value)
    if len(found) == 1:
        return next(iter(found.items()))
    return None, ""


def _market_not_known_unavailable(market):
    """Drop markets the provider marks closed, inactive or not accepting orders.

    An open event does not make its markets tradable; a missing flag is
    unknown and kept (reported as None), never assumed True.
    """
    return (
        market.get("closed") is not True
        and market.get("active") is not False
        and market.get("acceptingOrders") is not False
    )


def _valid_event_page(events):
    return isinstance(events, list) and all(
        isinstance(e, dict)
        and (e.get("markets") is None or isinstance(e["markets"], list))
        and all(isinstance(m, dict) for m in e.get("markets") or [])
        for e in events
    )


def get_todays_events(request_data):
    """Get one sport's games kicking off on a calendar date (default: today, UTC).

    Reads ONE provider page (limit/offset, volume-desc) and keeps events whose
    kickoff (event startTime, else consistent market gameStartTime) falls on
    ``date`` in ``timezone``. Nested markets known to be closed, inactive or
    not accepting orders are dropped. Outcome prices are Gamma indicative
    prices, not executable quotes — use the CLOB order book for bid/ask.

    Coverage metadata: ``scanned`` rows read, ``truncated``/``next_offset`` when
    the page was full, ``unknown_start`` events with no usable kickoff, and
    ``unknown_market_state`` IDs with missing state/data, and ``complete`` only
    when this single page proves the date's full listing and market states.

    Params:
        sport (str): Sport code (required) — e.g. 'nba', 'epl', 'nfl', 'nhl',
            'mlb', 'bun', 'fl1', 'sea', 'ucl', 'mls', 'atp', 'wta', 'lal'.
        limit (int): Provider page size (default: 50, max: 100).
        offset (int): Events to skip, for paging past a full page (default: 0).
        date (str): Calendar date YYYY-MM-DD (default: today in ``timezone``).
        timezone (str): IANA zone for ``date`` (default: 'UTC').
        sports_market_types (str): Keep only this exact market type (e.g. 'moneyline').
        compact (bool): Summary fields only, no descriptions (default: False).
    """
    try:
        params = request_data.get("params", {})
        offset = params.get("offset", 0)
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _error(f"offset must be a non-negative integer, got {offset!r}")
        limit = params.get("limit", 50)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return _error(f"limit must be a positive integer, got {limit!r}")
        limit = min(limit, 100)
        sport = str(params.get("sport") or "").lower()

        tz_name = params.get("timezone") or "UTC"
        try:
            zone = ZoneInfo(tz_name) if isinstance(tz_name, str) else None
        except (ZoneInfoNotFoundError, ValueError, OSError):
            zone = None
        if zone is None:
            return _error(f"timezone must be an IANA zone name (e.g. 'UTC', 'America/New_York'), got {tz_name!r}")

        day = params.get("date")
        if day in (None, ""):
            day = datetime.now(zone).date()
        else:
            try:
                if not isinstance(day, str) or not _ISO_DATE_RE.fullmatch(day):
                    raise ValueError
                day = _date.fromisoformat(day)
            except ValueError:
                return _error(f"date must be YYYY-MM-DD, got {params.get('date')!r}")

        compact = params.get("compact", False)
        if not isinstance(compact, bool):
            return _error(f"compact must be a boolean, got {compact!r}")
        market_type = params.get("sports_market_types")
        if market_type is not None and not isinstance(market_type, str):
            return _error("sports_market_types must be a market type string")
        market_type = market_type or ""

        if not sport:
            return _error(
                "sport is required. Use get_sports_config() to see available sport codes "
                "(e.g. 'nba', 'epl', 'nfl', 'nhl', 'mlb', 'bun', 'fl1', 'ucl', 'mls')."
            )

        config = _get_sports_config()
        series_id = config.get(sport, {}).get("series")
        if not series_id:
            unread = _unresolved_sport(sport, config)
            if unread:
                return unread
            available = ", ".join(sorted(config.keys()))
            return _error(f"Unknown sport '{sport}'. Available: {available}")

        # Order by VOLUME, not startDate: Polymarket events often carry placeholder
        # start dates (a World Cup 1X2 event for a June game shows an April date), so
        # startDate-desc sorting buries the liquid winner markets past the limit and
        # returns only prop events. Volume-desc surfaces the real tradeable games.
        event_params = {
            "series_id": series_id,
            "limit": limit,
            "active": "true",
            "closed": "false",
            "order": "volume",
            "ascending": "false",
        }
        if offset:
            event_params["offset"] = offset

        response = _gamma("/events", params=event_params, ttl=60)
        err = _check_error(response)
        if err:
            return err

        events = response.get("events") if isinstance(response, dict) else response
        # A malformed page is a provider failure, never an empty day.
        if not _valid_event_page(events):
            return _error(f"Unexpected Polymarket /events response for '{sport}'")

        day_events, unknown_start, unknown_market_state = [], [], []
        for event in events:
            kickoff, raw_kickoff = _event_kickoff(event)
            if kickoff is None:
                unknown_start.append(str(event.get("id") or event.get("slug") or ""))
                continue
            if kickoff.astimezone(zone).date() != day:
                continue
            if event.get("markets") is None:
                unknown_market_state.append(str(event.get("id") or event.get("slug") or ""))
            markets = [m for m in event.get("markets") or [] if _market_not_known_unavailable(m)]
            if market_type:
                markets = [m for m in markets if m.get("sportsMarketType") == market_type]
            # The event stays even when no market survives: the game is on the date.
            normalized = _normalize_event({**event, "markets": markets})
            normalized["game_start_time"] = raw_kickoff
            for raw, market in zip(markets, normalized["markets"]):
                if not isinstance(raw.get("active"), bool) or not isinstance(raw.get("closed"), bool):
                    market["status"] = "unknown"
                if not all(
                    isinstance(raw.get(key), bool) for key in ("active", "closed", "acceptingOrders", "enableOrderBook")
                ):
                    unknown_market_state.append(str(raw.get("id") or raw.get("slug") or ""))
            day_events.append(normalized)

        _price_from_books([m for e in day_events for m in e["markets"]])
        if compact:
            for event in day_events:
                event["markets"] = [{k: m[k] for k in _COMPACT_MARKET_KEYS if k in m} for m in event["markets"]]
            day_events = [{k: e[k] for k in _COMPACT_EVENT_KEYS if k in e} for e in day_events]

        # A full page may hide more rows; skipped rows and unknown kickoffs were not checked.
        truncated = len(events) >= limit
        return _success(
            {
                "events": day_events,
                "count": len(day_events),
                "sport": sport,
                "date": day.isoformat(),
                "timezone": tz_name,
                "offset": offset,
                "scanned": len(events),
                "next_offset": offset + len(events) if truncated else None,
                "truncated": truncated,
                "unknown_start": unknown_start,
                "unknown_market_state": unknown_market_state,
                "complete": not truncated and offset == 0 and not unknown_start and not unknown_market_state,
            },
            f"Retrieved {len(day_events)} {sport.upper()} events on {day.isoformat()} ({tz_name})",
        )

    except Exception as e:
        return _error(f"Error fetching today's events: {str(e)}")


# The widest start-to-end window the price history takes, and the finest point size (seconds) of
# each preset. "max" takes 600 too, but then silently starts 30 days ago: only 12-hour points
# reach a market's first day.
_HISTORY_MAX_SPAN = 15 * 86400
_HISTORY_MIN_BUCKET = {"1w": 300, "1m": 600, "max": 43200}


def _no_market_has(token_id) -> bool:
    """Whether Gamma says that no market, open or closed, has the token id; a failed read says nothing.

    Gamma lists open markets by default and closed ones with ``closed=true`` only, and refuses
    an id that cannot be a token (422).
    """
    for closed in ("false", "true"):
        reply = _gamma("/markets", params={"clob_token_ids": token_id, "closed": closed})
        if isinstance(reply, dict) and reply.get("error"):
            return reply.get("status_code") == 422
        if (reply.get("markets") if isinstance(reply, dict) else reply) != []:
            return False
    return True


def get_price_history(request_data):
    """Get historical price data for a market over time via the Data API.

    Params:
        token_id (str): CLOB token ID (required)
        interval (str): Time range - "1d", "1w", "1m", "max" (default: "max").
            Ignored when start_time, end_time or as_of is given.
        fidelity (int): Resolution of data points in minutes (default: 120). "max" has
            12-hour points at the finest, and a window months ago can have only coarser ones.
        start_time (int): Optional Unix seconds.
        end_time (int): Optional Unix seconds, at most 15 days after start_time.
        as_of (int): Optional Unix seconds: only the last price at or before that time.
    """
    try:
        params = request_data.get("params", {})
        token_id = params.get("token_id", "")

        if not token_id:
            return _error("token_id is required")

        start_time = params.get("start_time")
        end_time = params.get("end_time")
        as_of = params.get("as_of")
        query = {"token_id": token_id}
        if as_of is not None:
            query["as_of"] = int(as_of)
        else:
            finest = 60
            if start_time is None and end_time is None:
                query["interval"] = params.get("interval", "max")
                finest = _HISTORY_MIN_BUCKET.get(query["interval"], finest)
            else:
                # An end is refused without a start.
                query["start"] = int(start_time) if start_time is not None else int(end_time) - _HISTORY_MAX_SPAN
                if end_time is not None:
                    query["end"] = int(end_time)
            query["bucket_seconds"] = min(max(int(params.get("fidelity", 120)) * 60, finest), 86400)

        response = _data("/v2/prices-history", params=query, ttl=60)
        if "bucket_seconds" in query and not response.get("error") and not response["data"]:
            # Fine points are kept for weeks only. Without a size the provider gives the finest it still has.
            coarser = {key: value for key, value in query.items() if key != "bucket_seconds"}
            response = _data("/v2/prices-history", params=coarser, ttl=60)
        err = _check_error(response)
        if err:
            return err

        history = [{"t": row["timestamp"], "p": row["price"]} for row in response["data"]]
        # The Data API sends an empty list for any id: only a market's token is a market with no trades here.
        if not history and _no_market_has(token_id):
            return _error(f"No Polymarket market has the token id '{token_id}'. Take it from a market's clob_token_ids.")
        return _success(
            {"history": history, "count": len(history), "token_id": token_id},
            f"Retrieved {len(history)} price data points",
        )

    except Exception as e:
        return _error(f"Error fetching price history: {str(e)}")


def get_last_trade_price(request_data):
    """Get the most recent trade price for a market via CLOB API.

    Params:
        token_id (str): CLOB token ID (required)
    """
    try:
        params = request_data.get("params", {})
        token_id = params.get("token_id", "")

        if not token_id:
            return _error("token_id is required")

        response = _clob("/last-trade-price", params={"token_id": token_id}, ttl=15)
        err = _check_error(response)
        if err:
            return err

        price = _safe_float(response.get("price"))
        return _success(
            {
                "token_id": token_id,
                "price": price,
                "side": response.get("side", ""),
            },
            # A zero is shown as 0.0, never -0.0; any other price as sent.
            f"Last trade price: {price if price == 0 else response.get('price', 'N/A')}",
        )

    except Exception as e:
        return _error(f"Error fetching last trade price: {str(e)}")


def get_esports_events(request_data):
    """Esports prediction markets on Polymarket (implied probabilities via outcome prices).

    Params:
        query (str): Optional keyword filter (e.g. 'LoL', 'CS2', team name).
        limit (int): Max events (default 30, max 100).
        closed (bool): Include closed events (default False).
    """
    try:
        params = request_data.get("params", {})
        query = str(params.get("query") or "").lower()
        q = {
            "tag_slug": "esports",
            "closed": str(params.get("closed", False)).lower(),
            "limit": min(int(params.get("limit", 30)), 100),
            "order": "volume",
            "ascending": "false",
        }
        response = _gamma("/events", params=q, ttl=60)
        err = _check_error(response)
        if err:
            return err
        events = response if isinstance(response, list) else response.get("events", response)
        if not isinstance(events, list):
            events = []
        # Skip non-dict entries so one malformed element can't abort the batch.
        normalized = [_normalize_event(e) for e in events if isinstance(e, dict)]
        if query:
            normalized = [
                e for e in normalized if query in e.get("title", "").lower() or query in e.get("slug", "").lower()
            ]
        _price_from_books([m for e in normalized for m in e["markets"]])
        return _success(
            {"events": normalized, "count": len(normalized)},
            f"Retrieved {len(normalized)} esports events",
        )
    except Exception as e:
        return _error(f"Error fetching esports events: {str(e)}")


# ============================================================
# Polymarket US contract resolver
# ============================================================

# Two venues' kickoffs for the same game should agree; allow for small
# listing differences but not a different fixture with a reused slug.
_US_KICKOFF_TOLERANCE_SECONDS = 6 * 3600


def _game_id(value):
    """Provider game IDs as a comparable string, or "" when absent."""
    if value is None or isinstance(value, bool):
        return ""
    text = str(value).strip()
    return "" if text in ("", "0") else text


def _status_of(item):
    if item.get("closed"):
        return "closed"
    if item.get("active"):
        return "active"
    return "inactive"


def _quote_value(quote):
    """A US ``{value, currency}`` quote as a float in [0, 1], else None."""
    if isinstance(quote, dict):
        quote = quote.get("value")
    return _unit(quote)


def _price(value):
    return None if value is None else round(value, 4)


def _us_side(name, team, side, bid, ask):
    mid = (bid + ask) / 2 if bid is not None and ask is not None else None
    return {
        "name": name,
        "team": team,
        "side": side,
        "bid": _price(bid),
        "ask": _price(ask),
        "mid": _price(mid),
        "implied_probability": _price(mid),
    }


def _us_sides(market, bid, ask):
    """Both outcomes of a US market from the long side's best bid and ask.

    A US market is one instrument with one order book, quoted on the long
    side. The short side is the mirror of that book: its bid is 1 - long ask
    and its ask is 1 - long bid.
    """
    sides = [s for s in market.get("marketSides") or [] if isinstance(s, dict)]
    long_side = next((s for s in sides if s.get("long") is True), None)
    short_side = next((s for s in sides if s.get("long") is False), None)
    outcomes = [str(name) for name in _parse_json_field(market.get("outcomes", []))]

    def label(side, index):
        if side and side.get("description"):
            return str(side["description"])
        return outcomes[index] if len(outcomes) > index else ""

    def team(side):
        team = (side or {}).get("team") or {}
        return team.get("name") or ""

    short_bid = 1 - ask if ask is not None else None
    short_ask = 1 - bid if bid is not None else None
    return [
        _us_side(label(long_side, 0), team(long_side), "long", bid, ask),
        _us_side(label(short_side, 1), team(short_side), "short", short_bid, short_ask),
    ]


def _us_bbo(market_slug):
    """Live best bid/offer for a US market, or an error dict. Short cache."""
    slug = urllib.parse.quote(market_slug, safe="")
    response = _us(f"/v1/markets/{slug}/bbo", ttl=5)
    if isinstance(response, dict) and response.get("error"):
        return None, response
    data = response.get("marketData") if isinstance(response, dict) else None
    if not isinstance(data, dict):
        return None, {"error": True, "message": "Unexpected Polymarket US BBO response"}
    return data, None


def _normalize_us_market(market, live_prices=False):
    # US outcomePrices change meaning by endpoint (bid/ask on /v1/events,
    # per-side buy prices on /v1/market/slug), so prices come from the long
    # side's best bid and ask instead.
    slug = market.get("slug", "")
    bid = _quote_value(market.get("bestBidQuote"))
    ask = _quote_value(market.get("bestAskQuote"))
    result = {
        "id": str(market.get("id", "")),
        "slug": slug,
        "question": market.get("question", ""),
        "market_type": market.get("marketType", ""),
        "sports_market_type": market.get("sportsMarketType", ""),
        "status": _status_of(market),
        "price_source": "catalog",
    }

    if live_prices and slug:
        bbo, err = _us_bbo(slug)
        if err:
            result["price_error"] = err.get("message", "Polymarket US BBO request failed")
        else:
            bid = _quote_value(bbo.get("bestBid"))
            ask = _quote_value(bbo.get("bestAsk"))
            sample = bbo.get("lastPriceSample") or {}
            result["price_source"] = "live_bbo"
            result["live"] = {
                "state": bbo.get("state") or "",
                "last_trade_price": _quote_value(bbo.get("lastTradePx")),
                "bid_shares": _float_or_none(bbo.get("bidShares")),
                "ask_shares": _float_or_none(bbo.get("askShares")),
                "shares_traded": _float_or_none(bbo.get("sharesTraded")),
                "open_interest": _float_or_none(bbo.get("openInterest")),
                "quoted_at": sample.get("ts") or "",
            }

    sides = _us_sides(market, bid, ask)
    result["outcomes"] = [side["name"] for side in sides]
    result["sides"] = sides
    return result


def _float_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalize_us_event(event, live_prices=False):
    markets = [m for m in event.get("markets") or [] if isinstance(m, dict)]
    moneyline = [
        _normalize_us_market(m, live_prices=live_prices) for m in markets if m.get("marketType") == "moneyline"
    ]
    slug = event.get("slug", "")
    return {
        "id": str(event.get("id", "")),
        "slug": slug,
        "title": event.get("title", ""),
        "game_id": _game_id(event.get("gameId")),
        "game_start_time": event.get("startTime") or "",
        "status": _status_of(event),
        "url": f"{US_WEB_BASE_URL}/event/{slug}" if slug else "",
        "market_count": len(markets),
        "moneyline_markets": moneyline,
    }


def _global_event_summary(event):
    slug = event.get("slug", "")
    return {
        "id": str(event.get("id", "")),
        "slug": slug,
        "title": event.get("title", ""),
        "game_id": _game_id(event.get("gameId")),
        "game_start_time": event.get("startTime") or "",
        "status": _status_of(event),
        "url": f"{GLOBAL_WEB_BASE_URL}/event/{slug}" if slug else "",
    }


def _us_events(params):
    """US events for a filter, or an error dict. Never treats an outage as 'no match'."""
    response = _us("/v1/events", params=params, ttl=60)
    if isinstance(response, dict) and response.get("error"):
        return None, response
    events = response.get("events") if isinstance(response, dict) else None
    if not isinstance(events, list):
        return None, {"error": True, "message": "Unexpected Polymarket US events response"}
    return [e for e in events if isinstance(e, dict)], None


def _kickoffs_agree(global_event, us_event):
    """True/False when both kickoffs parse, None when either is unknown."""
    a = _parse_kickoff(global_event.get("startTime"))
    b = _parse_kickoff(us_event.get("startTime"))
    if a is None or b is None:
        return None
    return abs((a - b).total_seconds()) <= _US_KICKOFF_TOLERANCE_SECONDS


def _load_global_event(params):
    """(raw Gamma event, error result) from event_id / event_slug / market_slug."""
    event_id = str(params.get("event_id") or "").strip()
    event_slug = str(params.get("event_slug") or "").strip()
    market_slug = str(params.get("market_slug") or "").strip()

    if market_slug and not (event_id or event_slug):
        response = _gamma("/markets", params={"slug": market_slug}, ttl=60)
        err = _check_error(response)
        if err:
            return None, err
        market = response[0] if isinstance(response, list) and response else None
        events = (market or {}).get("events") or []
        if not market or not events or not isinstance(events[0], dict):
            return None, _error(f"Global market not found or has no event: {market_slug}")
        event_slug = events[0].get("slug") or ""
        event_id = "" if event_slug else str(events[0].get("id") or "")

    if event_slug:
        response = _gamma("/events", params={"slug": event_slug}, ttl=60)
        if isinstance(response, list):
            response = response[0] if response else {}
    elif event_id:
        response = _gamma(f"/events/{event_id}", ttl=60)
    else:
        return None, _error("One of event_slug, event_id or market_slug is required")

    err = _check_error(response)
    if err:
        return None, err
    if not isinstance(response, dict) or not response.get("id"):
        return None, _error(f"Global event not found: {event_slug or event_id}")
    return response, None


def resolve_us_market(request_data):
    """Find the Polymarket US event that corresponds to a global Polymarket event.

    Only confirmed matches are returned:
      1. ``game_id``: a US event with the same provider game ID.
      2. ``slug``: a US event with the same slug, whose game ID (when both
         venues report one) agrees and whose kickoff (when both report one)
         is within 6 hours.
    Anything else is ``matched: false``. Titles are never fuzzy-matched, so a
    missing match means "no confirmed US contract", not "none exists".
    A Polymarket US API failure is returned as an error, never as no match.

    Params:
        event_slug (str): Global event slug (e.g. 'nba-lal-nop-2026-12-02').
        event_id (str): Global event ID (alternative to event_slug).
        market_slug (str): Global market slug; its parent event is resolved.
        live_prices (bool): Read each moneyline market's live best bid/offer
            from the US gateway instead of the cached catalog quote
            (default: False).
    """
    try:
        params = request_data.get("params", {})
        live_prices = _bool_or_none(params.get("live_prices")) is True
        global_event, err = _load_global_event(params)
        if err:
            return err
        summary = _global_event_summary(global_event)

        def result(us_event, method, reason):
            data = {
                "matched": us_event is not None,
                "match_method": method,
                "reason": reason,
                "global_event": summary,
                "us_event": _normalize_us_event(us_event, live_prices) if us_event is not None else None,
            }
            return _success(data, reason)

        game_id = summary["game_id"]
        if game_id:
            events, err = _us_events({"gameId": game_id, "limit": 10})
            if err:
                return _check_error(err)
            same_game = [e for e in events if _game_id(e.get("gameId")) == game_id]
            if len(same_game) > 1:
                exact = [e for e in same_game if e.get("slug") == summary["slug"]]
                same_game = exact or same_game
            if len(same_game) == 1:
                return result(same_game[0], "game_id", f"Matched Polymarket US event by game ID {game_id}")
            if len(same_game) > 1:
                slugs = ", ".join(sorted(e.get("slug", "") for e in same_game))
                return result(None, None, f"Ambiguous: several Polymarket US events share game ID {game_id} ({slugs})")

        slug = summary["slug"]
        if slug:
            events, err = _us_events({"slug": slug, "limit": 10})
            if err:
                return _check_error(err)
            same_slug = [e for e in events if e.get("slug") == slug]
            if len(same_slug) == 1:
                us_event = same_slug[0]
                us_game_id = _game_id(us_event.get("gameId"))
                if game_id and us_game_id and us_game_id != game_id:
                    return result(None, None, f"Slug {slug} exists on Polymarket US but for a different game")
                if _kickoffs_agree(global_event, us_event) is False:
                    return result(None, None, f"Slug {slug} exists on Polymarket US but the kickoff times disagree")
                return result(us_event, "slug", f"Matched Polymarket US event by slug {slug}")

        return result(None, None, "No confirmed Polymarket US event for this global event")

    except Exception as e:
        return _error(f"Error resolving Polymarket US market: {str(e)}")
