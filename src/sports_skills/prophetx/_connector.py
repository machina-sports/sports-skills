"""ProphetX betting exchange — public read-only market data endpoints.

Wraps the ProphetX public trade API for tournament/event/market discovery.
No authentication required; this module never sends credentials and only
issues GET requests. Uses stdlib only (urllib, json, threading).

This is the KEYLESS public surface — it is distinct from the authenticated
ProphetX Affiliate API (Machina connector, separate track). Do not add
Authorization headers or write operations here.

Upstream behavior verified live (2026-08-13, re-verified 2026-08-16):
- Envelope varies by endpoint: ``{"next": int, "data": {"tournaments": [...]}}``,
  ``{"next": "<epoch>_<id>", "data": [...]}`` (a bare list), ``{"data": {"markets":
  [...]}}`` with no ``next``, and a literal ``{}`` body for empty results.
- Errors: ``{"error": "<msg>", "error_code": <int>}`` with HTTP 400/404.
- ``selections`` on markets/marketLines are OPTIONAL: when a public order book
  is exposed they carry American odds, stake, and price levels; when the book
  is empty or suspended (common on in-play and low-activity markets) they come
  back ``[null, null]``. Availability varies per market — 2026-08-13 probes
  saw all-null selections on a live game, 2026-08-16 probes saw populated
  moneyline/spread/total books on pre-game markets. Always check the
  ``selections_available`` flag; normalize odds only when actually present,
  and never invent them.
- Event ``status`` values observed: ``not_started``, ``live``. End of
  pagination: ``next`` is null/absent on the final page.
- No rate-limit headers observed; throttle conservatively anyway (CloudFront +
  KrakenD in front; fail closed on 403).
"""

import json
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from sports_skills import _replay, _shared_cache

# ============================================================
# Configuration
# ============================================================

BASE_URL = "https://cash.api.prophetx.co/trade/public/api"

# Read-only guard: this module must never authenticate or write.
_ALLOWED_METHOD = "GET"

# Upstream default page size is 10; cursor pagination via `next`.
_PAGE_LIMIT = 50

# Bounded fan-out caps for composite commands (search/todays): these commands
# chain tournaments -> events -> markets, so caps keep request counts small.
_MAX_TOURNAMENT_PAGES = 4
_MAX_EVENT_PAGES_PER_TOURNAMENT = 3
_MAX_TOURNAMENTS_SCANNED = 12
# A league alias reads every tournament page: College Football and WNBA sit
# past the first 200 of ~480 tournaments.
_MAX_LEAGUE_TOURNAMENT_PAGES = 20
_MAX_MARKET_EVENTS = 5
# Which tournaments exist changes a few times a season; the list is nine pages.
_TOURNAMENTS_TTL = 3600
# Which futures and prop events a league has. Their prices are read separately, and kept 30 seconds.
_SIDE_EVENTS_TTL = 600

# Sport ids observed on /v1/tournaments (sport is a nested object per tournament).
SPORT_CODES = {
    "soccer": 1,
    "basketball": 2,
    "baseball": 3,
    "ice-hockey": 4,
    "tennis": 5,
    "american-football": 16,
}

# Friendly aliases -> canonical ProphetX sport codes.
SPORT_ALIASES = {
    "football": "american-football",
    "nfl": "american-football",
    "cfb": "american-football",
    "nba": "basketball",
    "wnba": "basketball",
    "cbb": "basketball",
    "mlb": "baseball",
    "nhl": "ice-hockey",
    "hockey": "ice-hockey",
    "epl": "soccer",
    "ucl": "soccer",
    "laliga": "soccer",
    "bundesliga": "soccer",
    "seriea": "soccer",
    "ligue1": "soccer",
    "mls": "soccer",
    "worldcup": "soccer",
    "atp": "tennis",
    "wta": "tennis",
}

# League aliases resolve to a whole sport (epl -> soccer). search_markets and
# get_todays_events keep only the tournaments whose name starts with the hint,
# as whole words: "serie a" takes "Serie A", not "Brazilian Serie A"; "nba"
# does not take "WNBA". Hints are ProphetX's tournament names.
LEAGUE_HINTS = {
    "epl": "premier league",
    "ucl": "uefa champions league",
    "laliga": "la liga",
    "bundesliga": "bundesliga",
    "seriea": "serie a",
    "ligue1": "ligue 1",
    "mls": "major league soccer",
    "worldcup": "world cup",
    "nfl": "nfl",
    "cfb": "college football",
    "nba": "nba",
    "wnba": "wnba",
    "cbb": "college basketball",
    "mlb": "mlb",
    "nhl": "nhl",
    "atp": "atp",
    "wta": "wta",
}

# Tournament ids of the leagues with a daily slate, so their games are one request instead of
# nine pages of tournaments first. Each event names its tournament, so a stale id is noticed.
LEAGUE_TOURNAMENTS = {"nfl": 31, "nba": 132, "nhl": 234, "mlb": 109, "wnba": 1600000176, "cfb": 27653, "cbb": 648}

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
        return _shared_cache.get_or_wait(f"prophetx:{key}")
    return _shared_cache.get(f"prophetx:{key}")


def _cache_set(key, value, ttl=300):
    with _cache_lock:
        if len(_cache) > 500:
            now = time.monotonic()
            expired = [k for k, (_, exp) in _cache.items() if now > exp]
            for k in expired:
                del _cache[k]
        _cache[key] = (value, time.monotonic() + ttl)
    _shared_cache.put(f"prophetx:{key}", value, ttl)


# ============================================================
# Rate Limiter (Token Bucket) — no published limits upstream. 2 req/s made one
# NBA lookup (~23 requests) spend ~6 s waiting with no 429 ever seen; 429s
# and 5xx are still retried with backoff below.
# ============================================================


class _RateLimiter:
    def __init__(self, max_tokens=4, refill_rate=2.0):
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


_rate_limiter = _RateLimiter(max_tokens=8, refill_rate=4.0)


# ============================================================
# HTTP Helpers
# ============================================================

_USER_AGENT = "sports-skills/0.1 (Python; stdlib)"

# Retry only transient statuses; 403 is treated as WAF/blocked -> fail closed.
_RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
_MAX_RETRIES = 2


def _request(endpoint, params=None, ttl=60):
    """Make a GET request to the ProphetX public API. Cached, throttled, retried.

    Returns parsed JSON on success, or ``{"error": True, "status_code": ...,
    "message": ...}`` on failure. Never raises; never sends credentials.
    """
    cache_key = f"prophetx:{endpoint}:{json.dumps(params or {}, sort_keys=True)}"
    cached = _cache_get(cache_key, wait=True)
    if cached is not None:
        return cached

    url = f"{BASE_URL}{endpoint}"
    if params:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)

    raw, err = _http_fetch(url)
    if err is not None:
        _shared_cache.release(f"prophetx:{cache_key}")
        return err
    try:
        data = json.loads(raw.decode())
    except (ValueError, UnicodeDecodeError) as parse_err:
        _shared_cache.release(f"prophetx:{cache_key}")
        return {"error": True, "message": f"Malformed JSON from upstream: {parse_err}"}
    _cache_set(cache_key, data, ttl=ttl)
    return data


def _http_fetch(url):
    """Public GET honouring ``SPORTS_SKILLS_REPLAY`` (see ``_replay``).

    Returns (data_bytes, None) or (None, error_dict). In replay mode no network
    call, rate-limit wait, or retry happens.
    """
    return _replay.fetch(url, lambda: _live_http_fetch(url))


def _live_http_fetch(url):
    last_error = None
    for attempt in range(_MAX_RETRIES + 1):
        _rate_limiter.acquire()
        req = urllib.request.Request(url, method=_ALLOWED_METHOD)
        req.add_header("User-Agent", _USER_AGENT)
        req.add_header("Accept", "application/json")

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read(), None
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode() if e.fp else ""
            except Exception:
                pass
            message = body or str(e.reason)
            try:
                parsed = json.loads(body) if body else {}
                if isinstance(parsed, dict) and parsed.get("error"):
                    message = f"{parsed.get('error')} (error_code={parsed.get('error_code')})"
            except ValueError:
                pass
            last_error = {"error": True, "status_code": e.code, "message": message}
            if e.code == 403:
                # WAF/blocked: fail closed immediately, do not hammer.
                last_error["message"] = f"Access blocked upstream (403). Not retrying. {message}"
                return None, last_error
            if e.code not in _RETRYABLE_STATUSES or attempt == _MAX_RETRIES:
                return None, last_error
            retry_after = e.headers.get("Retry-After") if e.headers else None
            _backoff(attempt, retry_after)
        except Exception as e:
            last_error = {"error": True, "message": str(e)}
            if attempt == _MAX_RETRIES:
                return None, last_error
            _backoff(attempt, None)

    return None, last_error or {"error": True, "message": "Request failed"}


def _backoff(attempt, retry_after):
    """Exponential backoff with jitter; honors Retry-After when parseable."""
    if retry_after:
        try:
            time.sleep(min(10.0, float(retry_after)))
            return
        except (TypeError, ValueError):
            pass
    time.sleep(min(10.0, (0.5 * (2**attempt)) + random.uniform(0, 0.25)))


# ============================================================
# Response Helpers
# ============================================================


def _success(data, message=""):
    return {"status": True, "data": data, "message": message}


def _error(message, data=None):
    return {"status": False, "data": data, "message": message}


def _check_error(response):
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


def _is_replay_failure(err):
    """A replay miss/corruption must fail the whole call: skipping it like a
    flaky page would return a silently shorter result than the recording."""
    return bool(err) and bool(err.get("replay_miss") or err.get("replay_error"))


def _unwrap(response, key):
    """Tolerate every observed envelope shape and return (items, next_cursor).

    Shapes seen live: ``{"data": {"<key>": [...]}}``, ``{"data": [...]}``,
    a literal ``{}`` for empty, plus schema drift where fields go missing.
    Returns ``(None, None)`` when the payload doesn't match any known shape
    (schema drift -> caller fails closed instead of mis-parsing).
    """
    if not isinstance(response, dict):
        return None, None
    next_cursor = response.get("next")
    data = response.get("data")
    if data is None:
        # Empty body `{}` observed for tournaments without events.
        return ([], next_cursor) if not response or "data" in response else (None, None)
    if isinstance(data, list):
        return data, next_cursor
    if isinstance(data, dict):
        items = data.get(key)
        if items is None:
            return [], next_cursor
        if isinstance(items, list):
            return items, next_cursor
        return None, None
    return None, None


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


# ============================================================
# Odds Helpers
# ============================================================


def _american_to_probability(odds):
    """Implied probability from American odds. Returns None when not derivable.

    American odds are always >= 100 in magnitude; upstream sometimes echoes the
    LINE in the ``odds`` field of alt-line selections (e.g. ``odds: 4.5`` with
    ``displayOdds: "+4.5"`` on a Run Line) — such values are not prices.
    """
    try:
        value = float(odds)
    except (TypeError, ValueError):
        return None
    if abs(value) < 100:
        return None
    if value > 0:
        return round(100.0 / (value + 100.0), 4)
    return round(-value / (-value + 100.0), 4)


def _normalize_selection(selection):
    """Normalize one order-book selection, preserving raw payload.

    Public responses frequently carry ``selections: [null, null]`` (empty
    book). When populated, odds/stake keys are extracted defensively and the
    full raw object is preserved — never invent fields that aren't there.
    Selections may arrive as a flat dict or a list of price levels.
    """
    if selection is None:
        return None
    if isinstance(selection, list):
        levels = [_normalize_selection(level) for level in selection]
        return [level for level in levels if level is not None] or None
    if not isinstance(selection, dict):
        return None
    odds = selection.get("odds")
    is_price = isinstance(odds, (int, float)) and abs(odds) >= 100
    normalized = {
        "odds_american": odds if is_price else None,
        "implied_probability": _american_to_probability(odds),
        "line_id": selection.get("line_id") or selection.get("lineID") or selection.get("lineId"),
        "stake": selection.get("stake"),
        "available_stake": selection.get("available_stake") or selection.get("availableStake"),
        "_raw": selection,
    }
    return normalized


# ============================================================
# Normalizers (provider-neutral fields + _raw)
# ============================================================


def _normalize_tournament(tournament):
    sport = tournament.get("sport") or {}
    category = tournament.get("category") or {}
    return {
        "id": tournament.get("id"),
        "name": tournament.get("name", ""),
        "sport": sport.get("name", ""),
        "sport_id": sport.get("id"),
        "category": category.get("name", ""),
        "source_url": f"{BASE_URL}/v1/tournaments",
        "_raw": tournament,
    }


def _normalize_event(event, tournament=None):
    competitors = []
    home_name = ""
    away_name = ""
    for competitor in event.get("competitors") or []:
        seq = competitor.get("seq")
        name = competitor.get("displayName") or competitor.get("name", "")
        competitors.append(
            {
                "id": competitor.get("id"),
                "name": name,
                "abbreviation": competitor.get("abbreviation", ""),
                "seq": seq,
                # Observed convention: seq 0 = home (matches venue), seq 1 = away.
                "home": seq == 0,
            }
        )
        if seq == 0:
            home_name = name
        elif seq == 1:
            away_name = name

    tournament_ref = event.get("tournament") or {}
    tournament_id = tournament_ref.get("id") or (tournament or {}).get("id")
    venue = event.get("venue") or {}
    return {
        "id": event.get("id"),
        "name": event.get("name", ""),
        "tournament_id": tournament_id,
        "tournament": tournament_ref.get("name") or (tournament or {}).get("name", ""),
        "scheduled": event.get("scheduled", ""),
        "status": event.get("status", ""),
        "home": home_name,
        "away": away_name,
        "competitors": competitors,
        "venue": venue.get("name", ""),
        "source_url": f"{BASE_URL}/v1/tournaments/{tournament_id}/events"
        if tournament_id
        else f"{BASE_URL}/v1/tournaments",
        "retrieved_at": _now_iso(),
        "_raw": event,
    }


def _normalize_outcome(outcome, selections=None):
    normalized = {
        "id": outcome.get("id"),
        "name": outcome.get("displayName") or outcome.get("name", ""),
        "competitor_id": outcome.get("competitorId"),
        "line": outcome.get("line"),
        "display_line": outcome.get("displayLine"),
        "line_id": outcome.get("lineID") or outcome.get("lineId"),
    }
    odds = outcome.get("odds")
    if isinstance(odds, (int, float)) and abs(odds) >= 100:
        normalized["odds_american"] = odds
        normalized["implied_probability"] = _american_to_probability(odds)
    if selections is not None:
        normalized["selections"] = selections
    return normalized


def _normalize_market(market, event_id=None, api_version="v1"):
    """Normalize a market from /v1 or /v2 event-markets payloads.

    ``market["id"]`` is the market-TYPE id (e.g. 219 = Moneyline on any event),
    not unique per event — ``market_key`` combines event and type for a stable
    per-event identity.
    """
    sport_event_id = market.get("sportEventId") or event_id
    raw_selections = market.get("selections")
    selections_by_index = []
    if isinstance(raw_selections, list):
        selections_by_index = [_normalize_selection(sel) for sel in raw_selections]

    outcomes = []
    for index, outcome in enumerate(market.get("outcomes") or []):
        selection = selections_by_index[index] if index < len(selections_by_index) else None
        outcomes.append(_normalize_outcome(outcome, selections=selection))

    market_lines = []
    for line in market.get("marketLines") or []:
        line_selections = line.get("selections")
        line_outcomes = []
        normalized_line_selections = []
        if isinstance(line_selections, list):
            normalized_line_selections = [_normalize_selection(sel) for sel in line_selections]
        for index, outcome in enumerate(line.get("outcomes") or []):
            selection = normalized_line_selections[index] if index < len(normalized_line_selections) else None
            line_outcomes.append(_normalize_outcome(outcome, selections=selection))
        market_lines.append(
            {
                "id": line.get("id"),
                "name": line.get("name", ""),
                "line": line.get("line"),
                # Upstream flags the PRIMARY line of a multi-line market
                # (e.g. the fixed run line / fixed total) as favourite.
                "favourite": bool(line.get("favourite")),
                "outcomes": line_outcomes,
                "_raw": line,
            }
        )

    has_selections = any(sel is not None for sel in selections_by_index) or any(
        outcome.get("selections") for line in market_lines for outcome in line["outcomes"]
    )

    return {
        "id": market.get("id"),
        "market_key": f"{sport_event_id}:{market.get('id')}",
        "event_id": sport_event_id,
        "name": market.get("name", ""),
        "type": market.get("type", ""),
        "subtype": market.get("subType", ""),
        "category": market.get("categoryName", ""),
        "status": market.get("status", ""),
        "total_stake": market.get("totalStake", 0),
        "outcomes": outcomes,
        "market_lines": market_lines,
        "selections_available": has_selections,
        "api_version": api_version,
        "source_url": f"{BASE_URL}/{api_version}/events/{sport_event_id}/markets",
        "retrieved_at": _now_iso(),
        "_raw": market,
    }


# ============================================================
# Paged fetch helpers
# ============================================================


def _fetch_tournaments_paged(max_items, ttl=_TOURNAMENTS_TTL, max_pages=_MAX_TOURNAMENT_PAGES, warnings=None):
    """Collect /v1/tournaments pages following the integer `next` cursor.

    Returns (tournaments, next_cursor, error): error only when the FIRST page
    fails; next_cursor lets callers resume past ``max_items``. A later page that
    fails keeps the pages read and adds a warning to ``warnings`` when given.
    """
    tournaments = []
    cursor = None
    for _ in range(max_pages):
        if len(tournaments) >= max_items:
            break
        params = {"limit": min(_PAGE_LIMIT, max_items - len(tournaments))}
        if cursor is not None:
            params["next"] = cursor
        response = _request("/v1/tournaments", params=params, ttl=ttl)
        err = _check_error(response)
        if err:
            if tournaments and not _is_replay_failure(err):
                _page_failed(warnings, "tournaments_page", "The tournament directory", cursor, err)
                return tournaments, cursor, None
            return [], None, err
        asked, (page, cursor) = cursor, _unwrap(response, "tournaments")
        if page is None:
            if tournaments:
                shape = _error("Unexpected tournaments payload shape (schema drift)")
                _page_failed(warnings, "tournaments_page", "The tournament directory", asked, shape)
                return tournaments, None, None
            return [], None, _error("Unexpected tournaments payload shape (schema drift)")
        tournaments.extend(page)
        if not cursor or not page:
            break
    return tournaments[:max_items], cursor, None


def _page_failed(warnings, stage, what, cursor, err, **extra):
    """Record that a page after the first failed: the rows before it are kept, but are not all."""
    if warnings is not None:
        message = f"{what} stopped at a failed page (next={cursor}): {err.get('message', '')}; the list is incomplete"
        warnings.append({"stage": stage, **extra, "message": message})


def _incomplete_note(warnings):
    if not warnings:
        return ""
    return f" ({len(warnings)} read{'' if len(warnings) == 1 else 's'} failed; results incomplete)"


def _fetch_events_paged(tournament_id, max_items, ttl=60, warnings=None):
    """Collect /v1/tournaments/{id}/events pages following the string cursor.

    A later page that fails keeps the pages read and adds a warning to ``warnings`` when given.
    """
    events = []
    cursor = None
    for _ in range(_MAX_EVENT_PAGES_PER_TOURNAMENT):
        if len(events) >= max_items:
            break
        params = {"limit": min(_PAGE_LIMIT, max_items - len(events))}
        if cursor:
            params["next"] = cursor
        response = _request(f"/v1/tournaments/{tournament_id}/events", params=params, ttl=ttl)
        err = _check_error(response)
        if err:
            if events and not _is_replay_failure(err):
                _page_failed(
                    warnings, "events_page", f"Events for tournament {tournament_id}", cursor, err, tournament_id=tournament_id
                )
                return events, None
            return [], err
        asked, (page, cursor) = cursor, _unwrap(response, "events")
        if page is None:
            if events:
                shape = _error("Unexpected events payload shape (schema drift)")
                _page_failed(warnings, "events_page", f"Events for tournament {tournament_id}", asked, shape, tournament_id=tournament_id)
                return events, None
            return [], _error("Unexpected events payload shape (schema drift)")
        rows = [e for e in page if isinstance(e, dict)]
        if len(rows) < len(page) and warnings is not None:
            skipped = len(page) - len(rows)
            message = f"Events for tournament {tournament_id}: {skipped} row(s) that are not events were skipped"
            warnings.append({"stage": "events_rows", "tournament_id": tournament_id, "message": message})
        events.extend(rows)
        if not cursor or not page:
            break
    return events[:max_items], None


def _fetch_event_markets(event_id, api_version="v1", ttl=30):
    """Fetch one event's markets; v2 falls back to v1 on failure.

    Returns (markets, used_version, error).
    """
    version = "v2" if str(api_version).lower() == "v2" else "v1"
    response = _request(f"/{version}/events/{event_id}/markets", ttl=ttl)
    err = _check_error(response)
    if _is_replay_failure(err):
        return None, version, err
    markets = None
    if not err:
        markets, _ = _unwrap(response, "markets")
    if (err or markets is None) and version == "v2":
        # Tested fallback: keep v1 compatibility when v2 errors or drifts.
        response = _request(f"/v1/events/{event_id}/markets", ttl=ttl)
        err = _check_error(response)
        if err:
            return None, "v1", err
        markets, _ = _unwrap(response, "markets")
        version = "v1"
    if err:
        return None, version, err
    if markets is None:
        return None, version, _error("Unexpected markets payload shape (schema drift)")
    return markets, version, None


def _resolve_sport(sport):
    """Resolve a sport code/alias to (canonical_code, sport_id). None when unknown."""
    if not sport:
        return None, None
    code = str(sport).strip().lower().replace("_", "-").replace(" ", "-")
    code = SPORT_ALIASES.get(code, code)
    sport_id = SPORT_CODES.get(code)
    if sport_id is None:
        return None, None
    return code, sport_id


def _league_hint(sport):
    """Tournament-name hint for a league alias ('epl' -> 'premier league')."""
    if not sport:
        return None
    code = str(sport).strip().lower().replace("_", "-").replace(" ", "-")
    return LEAGUE_HINTS.get(code)


def _scan_tournaments(sport, warnings=None):
    """(tournaments, error_response) to scan for ``sport``.

    A league alias resolves to its whole sport (nba -> basketball), so keep only
    the tournaments named for that league, read from every page. A sport code, or
    no sport, keeps the first 200 tournaments as before.
    """
    hint = _league_hint(sport)
    if not hint:
        params = {"limit": 200, "sport": sport} if sport else {"limit": 200}
        result = get_tournaments({"params": params})
        if not result.get("status"):
            return None, result
        if warnings is not None:
            warnings.extend(result["data"].get("warnings") or [])
        return result["data"]["tournaments"], None
    _, sport_id = _resolve_sport(sport)
    tournaments, _, err = _fetch_tournaments_paged(
        _MAX_LEAGUE_TOURNAMENT_PAGES * _PAGE_LIMIT, max_pages=_MAX_LEAGUE_TOURNAMENT_PAGES, warnings=warnings
    )
    if err:
        return None, err
    pattern = re.compile(rf"{re.escape(hint)}\b")
    league = [
        _normalize_tournament(t)
        for t in tournaments
        if (t.get("sport") or {}).get("id") == sport_id and pattern.match(str(t.get("name", "")).lower())
    ]
    # The league itself ("NBA") ahead of its side tournaments ("NBA Props"), inside the scan cap.
    return sorted(league, key=lambda t: t["name"].lower() != hint), None


def _league_only(sport, warnings=None):
    """(tournaments, error_response): the league itself, without its props and futures tournaments."""
    hint = _league_hint(sport)
    known = LEAGUE_TOURNAMENTS.get(str(sport).strip().lower())
    if known:
        events, err = _fetch_events_paged(known, _PAGE_LIMIT)
        # An empty list is not proof: a remembered id can go stale, so check the directory.
        if not err and events and all(str((e.get("tournament") or {}).get("name", "")).lower() == hint for e in events):
            return [_normalize_tournament({"id": known, "name": hint})], None
    tournaments, err = _scan_tournaments(sport, warnings)
    if err or not hint:
        return tournaments, err
    return [t for t in tournaments if t["name"].lower() == hint], None


def _names_both_sides(event, tokens):
    """Whether a query names both teams of an event, as in "Bengals Eagles"."""
    home, away = event["home"].lower(), event["away"].lower()
    return any(t in home for t in tokens) and any(t in away for t in tokens)


def _parse_scheduled(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


# ============================================================
# Commands — Public Endpoints
# ============================================================


def get_tournaments(request_data):
    """Get available tournaments (leagues/competitions).

    Params:
        limit (int): Max tournaments (default: 50; upstream page default is 10)
        sport (str): Filter by sport code ('soccer', 'tennis', 'basketball',
            'baseball', 'ice-hockey', 'american-football', or aliases like
            'nfl', 'mlb', 'nhl', 'epl')
        next (int): Pagination cursor from a previous response
    """
    try:
        params = request_data.get("params", {})
        limit = min(int(params.get("limit", 50)), 200)
        sport = params.get("sport")
        sport_id = None
        warnings = []
        if sport:
            code, sport_id = _resolve_sport(sport)
            if code is None:
                valid = sorted(set(SPORT_CODES) | set(SPORT_ALIASES))
                return _error(f"Unknown sport '{sport}'. Valid codes: {', '.join(valid)}")

        if params.get("next") is not None:
            response = _request(
                "/v1/tournaments",
                params={"limit": limit, "next": params["next"]},
                ttl=_TOURNAMENTS_TTL,
            )
            err = _check_error(response)
            if err:
                return err
            tournaments, cursor = _unwrap(response, "tournaments")
            if tournaments is None:
                return _error("Unexpected tournaments payload shape (schema drift)")
        else:
            tournaments, cursor, err = _fetch_tournaments_paged(limit, warnings=warnings)
            if err:
                return err

        if sport_id is not None:
            tournaments = [t for t in tournaments if (t.get("sport") or {}).get("id") == sport_id]

        normalized = [_normalize_tournament(t) for t in tournaments]
        data = {"tournaments": normalized, "count": len(normalized)}
        if cursor is not None:
            data["next"] = cursor
        if warnings:
            data["warnings"] = warnings
        return _success(data, f"Retrieved {len(normalized)} tournaments" + _incomplete_note(warnings))
    except Exception as e:
        return _error(f"Error fetching tournaments: {str(e)}")


def get_events(request_data):
    """Get events for a tournament.

    Params:
        tournament_id (int): Tournament ID (required)
        limit (int): Max events (default: 50)
        status (str): Client-side filter by event status (e.g. 'not_started')
    """
    try:
        params = request_data.get("params", {})
        tournament_id = params.get("tournament_id")
        if tournament_id in (None, ""):
            return _error("tournament_id is required")
        try:
            tournament_id = int(tournament_id)
        except (TypeError, ValueError):
            return _error(f"tournament_id must be an integer, got '{tournament_id}'")

        limit = min(int(params.get("limit", 50)), 200)
        warnings = []
        events, err = _fetch_events_paged(tournament_id, limit, warnings=warnings)
        if err:
            return err

        status = params.get("status")
        if status:
            events = [e for e in events if e.get("status") == status]

        normalized = [_normalize_event(e) for e in events]
        data = {"events": normalized, "count": len(normalized), "tournament_id": tournament_id}
        if warnings:
            data["warnings"] = warnings
        return _success(data, f"Retrieved {len(normalized)} events" + _incomplete_note(warnings))
    except Exception as e:
        return _error(f"Error fetching events: {str(e)}")


def get_markets(request_data):
    """Get markets for an event.

    Params:
        event_id (int): Event ID (required)
        api_version (str): 'v1' (default) or 'v2' (richer: subType, category,
            marketLines/alt lines, player props). v2 falls back to v1 on failure.
        market_type (str): Client-side filter by type (e.g. 'moneyline', 'spread', 'total')
    """
    try:
        params = request_data.get("params", {})
        event_id = params.get("event_id")
        if event_id in (None, ""):
            return _error("event_id is required")
        try:
            event_id = int(event_id)
        except (TypeError, ValueError):
            return _error(f"event_id must be an integer, got '{event_id}'")

        api_version = str(params.get("api_version", "v1")).lower()
        if api_version not in ("v1", "v2"):
            return _error("api_version must be 'v1' or 'v2'")

        markets, used_version, err = _fetch_event_markets(event_id, api_version)
        if err:
            return err

        market_type = params.get("market_type")
        if market_type:
            markets = [m for m in markets if m.get("type") == market_type]

        normalized = [_normalize_market(m, event_id=event_id, api_version=used_version) for m in markets]
        message = f"Retrieved {len(normalized)} markets"
        if used_version != api_version:
            message += f" (fell back from {api_version} to {used_version})"
        return _success(
            {
                "markets": normalized,
                "count": len(normalized),
                "event_id": event_id,
                "api_version": used_version,
            },
            message,
        )
    except Exception as e:
        return _error(f"Error fetching markets: {str(e)}")


def get_market(request_data):
    """Get one market from an event's markets payload.

    There is no per-market upstream endpoint — this filters the event-markets
    response by market id or market_key.

    Params:
        event_id (int): Event ID (required)
        market_id (str|int): Market id (e.g. 219) or market_key (e.g. '19742:219') (required)
        api_version (str): 'v1' (default) or 'v2'
    """
    try:
        params = request_data.get("params", {})
        event_id = params.get("event_id")
        market_id = params.get("market_id")
        if event_id in (None, ""):
            return _error("event_id is required")
        if market_id in (None, ""):
            return _error("market_id is required")
        try:
            event_id = int(event_id)
        except (TypeError, ValueError):
            return _error(f"event_id must be an integer, got '{event_id}'")

        result = get_markets(
            {
                "params": {
                    "event_id": event_id,
                    "api_version": params.get("api_version", "v1"),
                }
            }
        )
        if not result.get("status"):
            return result

        wanted = str(market_id)
        for market in result["data"]["markets"]:
            if str(market.get("id")) == wanted or market.get("market_key") == wanted:
                return _success(market, f"Retrieved market {wanted} for event {event_id}")
        return _error(f"Market '{wanted}' not found in event {event_id}")
    except Exception as e:
        return _error(f"Error fetching market: {str(e)}")


def search_markets(request_data):
    """Search markets by sport and/or keyword across upcoming events.

    Bounded fan-out: scans up to a handful of tournaments/events per call and
    fetches markets for the soonest matching events only.

    Params:
        query (str): Keyword matched against event name/competitors/tournament
        sport (str): Sport code or alias ('soccer', 'nfl', 'mlb', 'epl', ...)
        status (str): Market status filter — 'open' (default; matches upstream
            'active'/'open'), any raw upstream status value, or 'all' to disable
        limit (int): Max markets returned (default: 50)
        api_version (str): 'v1' (default) or 'v2'
        games_only (bool): Read only the league's own games (default: False)
    """
    try:
        params = request_data.get("params", {})
        query = (params.get("query") or "").strip().lower()
        # Token-AND matching: "Orioles Rays" must find "Baltimore Orioles at
        # Tampa Bay Rays" (compare_odds builds "<away> <home>" queries).
        query_tokens = query.split()
        sport = params.get("sport")
        status = params.get("status", "open")
        limit = min(int(params.get("limit", 50)), 200)
        api_version = str(params.get("api_version", "v1")).lower()

        scan_warnings = []
        tournaments, err = (
            _league_only(sport, scan_warnings) if params.get("games_only") else _scan_tournaments(sport, scan_warnings)
        )
        if err:
            return err
        if not tournaments and scan_warnings:
            # Only an unrelated directory page answered: nothing was read for the league asked.
            return _error(f"No tournament could be read: {scan_warnings[0]['message']}", {"warnings": scan_warnings})
        if query_tokens:
            # Rank query-name matches ahead of the scan cap so they are actually reached.
            tournaments = sorted(
                tournaments,
                key=lambda t: 0 if all(tok in t["name"].lower() for tok in query_tokens) else 1,
            )
        tournaments = tournaments[:_MAX_TOURNAMENTS_SCANNED]

        candidate_events = []
        first_error = None
        failed_tournaments = []
        read = 0
        league = _league_hint(sport)
        for tournament in tournaments:
            in_league = league is None or tournament["name"].lower() == league
            events, err = _fetch_events_paged(
                tournament["id"], _PAGE_LIMIT, ttl=60 if in_league else _SIDE_EVENTS_TTL, warnings=scan_warnings
            )
            if _is_replay_failure(err):
                return err
            if err:
                first_error = first_error or err
                failed_tournaments.append((tournament, err))
                continue
            read += 1
            for event in events:
                normalized = _normalize_event(event, tournament=tournament)
                haystack = " ".join(
                    [
                        normalized["name"],
                        normalized["tournament"],
                        normalized["home"],
                        normalized["away"],
                    ]
                ).lower()
                if query_tokens and not all(tok in haystack for tok in query_tokens):
                    continue
                candidate_events.append(normalized)
            # A game is listed by its league alone. Its side tournaments (props, futures, parlays)
            # are eleven more requests at the throttle's four a second.
            if league and in_league and any(
                _names_both_sides(e, query_tokens) for e in candidate_events
            ):
                break

        # A tournament whose events could not be read is unknown, not empty.
        tournament_warnings = scan_warnings + [
            {
                "stage": "tournament_events",
                "tournament_id": tournament["id"],
                "message": f"Events for tournament {tournament['name']} unavailable: {err.get('message', '')}",
            }
            for tournament, err in failed_tournaments
        ]
        if not candidate_events:
            if first_error and not read:
                return first_error
            data = {"markets": [], "count": 0, "events_scanned": 0}
            if tournament_warnings:
                data["warnings"] = tournament_warnings
            return _success(
                data,
                "No matching events found"
                + (f" ({len(tournament_warnings)} tournament reads failed; results incomplete)" if tournament_warnings else ""),
            )

        candidate_events.sort(key=lambda e: e.get("scheduled") or "9999")
        selected_events = candidate_events[:_MAX_MARKET_EVENTS]

        markets = []
        failed = []
        for event in selected_events:
            event_markets, used_version, err = _fetch_event_markets(event["id"], api_version)
            if _is_replay_failure(err):
                return err
            if err:
                failed.append((event, err))
                continue
            for market in event_markets:
                market_status = market.get("status")
                if status in ("open", "active"):
                    if market_status not in ("active", "open"):
                        continue
                elif status and status != "all" and market_status != status:
                    continue
                normalized = _normalize_market(market, event_id=event["id"], api_version=used_version)
                normalized["event_name"] = event["name"]
                normalized["event_scheduled"] = event["scheduled"]
                normalized["tournament"] = event["tournament"]
                markets.append(normalized)
                if len(markets) >= limit:
                    break
            if len(markets) >= limit:
                break

        # A failed market read is not an event without markets.
        if failed and not markets:
            return failed[0][1]
        data = {
            "markets": markets,
            "count": len(markets),
            "events_scanned": len(selected_events),
        }
        if failed or tournament_warnings:
            data["warnings"] = tournament_warnings + [
                {
                    "stage": "event_markets",
                    "event_id": event["id"],
                    "message": f"Markets for event {event['id']} unavailable: {err.get('message', '')}",
                }
                for event, err in failed
            ]
        return _success(
            data,
            f"Retrieved {len(markets)} markets across {len(selected_events)} events"
            + (f" ({len(failed)} event market reads failed; results incomplete)" if failed else "")
            + (f" ({len(tournament_warnings)} tournament reads failed; results incomplete)" if tournament_warnings else ""),
        )
    except Exception as e:
        return _error(f"Error searching markets: {str(e)}")


def get_todays_events(request_data):
    """Get today's events (UTC) across tournaments, optionally by sport.

    Params:
        sport (str): Sport code or alias ('soccer', 'nfl', 'mlb', 'epl', ...)
        limit (int): Max events (default: 50)
    """
    try:
        params = request_data.get("params", {})
        sport = params.get("sport")
        limit = min(int(params.get("limit", 50)), 200)

        warnings = []
        tournaments, err = _scan_tournaments(sport, warnings)
        if err:
            return err
        tournaments = tournaments[:_MAX_TOURNAMENTS_SCANNED]

        today = datetime.now(timezone.utc).date()
        events_today = []
        first_error = None
        scanned = 0
        for tournament in tournaments:
            events, err = _fetch_events_paged(tournament["id"], _PAGE_LIMIT, warnings=warnings)
            if _is_replay_failure(err):
                return err
            if err:
                first_error = first_error or err
                # A tournament that could not be read has unknown games today, not none.
                warnings.append(
                    {
                        "stage": "tournament_events",
                        "tournament_id": tournament["id"],
                        "message": f"Events for tournament {tournament['name']} unavailable: {err.get('message', '')}",
                    }
                )
                continue
            scanned += 1
            for event in events:
                scheduled = _parse_scheduled(event.get("scheduled"))
                if scheduled is None or scheduled.date() != today:
                    continue
                events_today.append(_normalize_event(event, tournament=tournament))

        if not events_today and first_error and scanned == 0:
            return first_error
        if scanned == 0 and warnings:
            # Only an unrelated directory page answered: no tournament's events were read.
            return _error(f"No tournament could be read: {warnings[0]['message']}", {"warnings": warnings})

        events_today.sort(key=lambda e: e.get("scheduled") or "")
        events_today = events_today[:limit]
        data = {"events": events_today, "count": len(events_today), "date": today.isoformat()}
        if warnings:
            data["warnings"] = warnings
        return _success(data, f"Retrieved {len(events_today)} events for {today.isoformat()}" + _incomplete_note(warnings))
    except Exception as e:
        return _error(f"Error fetching today's events: {str(e)}")


def get_sports_config(request_data):
    """Get available sport codes, aliases, and their live tournaments.

    Sport codes: 'soccer', 'tennis', 'basketball', 'baseball', 'ice-hockey',
    'american-football'. Aliases: 'nfl', 'nba', 'mlb', 'nhl', 'epl', 'mls', etc.

    No params required.
    """
    try:
        tournaments_result = get_tournaments({"params": {"limit": 200}})
        if not tournaments_result.get("status"):
            return tournaments_result

        by_sport = {}
        for tournament in tournaments_result["data"]["tournaments"]:
            sport_id = tournament.get("sport_id")
            code = next((c for c, sid in SPORT_CODES.items() if sid == sport_id), None)
            if code is None:
                code = (tournament.get("sport") or "unknown").lower().replace(" ", "-")
            entry = by_sport.setdefault(
                code,
                {"sport": code, "sport_id": sport_id, "name": tournament.get("sport", ""), "tournaments": []},
            )
            entry["tournaments"].append({"id": tournament["id"], "name": tournament["name"]})

        sports = sorted(by_sport.values(), key=lambda s: s["sport"])
        aliases = {alias: target for alias, target in sorted(SPORT_ALIASES.items())}
        return _success(
            {"sports": sports, "aliases": aliases, "count": len(sports)},
            f"Retrieved {len(sports)} sports",
        )
    except Exception as e:
        return _error(f"Error fetching sports config: {str(e)}")
