from __future__ import annotations

import contextlib
import csv
import functools
import gzip
import io
import json
import logging
import os
import re
import socket
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from contextvars import ContextVar
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sports_skills import _replay
from sports_skills._espn_base import (
    _HOST_FALLBACK_CODES,
    _SITE_API_HOSTS,
    _as_dict,
    _request_deadline,
    _summarize_http_error,
    epoch_seconds,
    espn_player_game_log,
    incomplete_page,
    merge_schedule_pages,
    normalize_odds,
    normalize_team_schedule,
    plain_score,
    play_began,
    schedule_bookends,
)
from sports_skills._espn_base import _USER_AGENT as _SHARED_USER_AGENT
from sports_skills._premium import UPGRADE_MARKER

logger = logging.getLogger("sports_skills.football")


# ============================================================
# Configuration & League Mappings
# ============================================================

LEAGUES = {
    "premier-league": {
        "espn": "eng.1",
        "espn_id": "700",
        "fduk": "E0",
        "clubelo": "ENG",
        "understat": "EPL",
        "fpl": True,
        "transfermarkt": "premier-league",
        "openfootball": {"file": "en.1", "season_format": "aug", "timezone": "Europe/London"},
        "name": "Premier League",
        "country": "England",
    },
    "la-liga": {
        "espn": "esp.1",
        "espn_id": "740",
        "fduk": "SP1",
        "clubelo": "ESP",
        "understat": "La_Liga",
        "fpl": None,
        "transfermarkt": "laliga",
        "openfootball": {"file": "es.1", "season_format": "aug", "timezone": "Europe/Madrid"},
        "name": "La Liga",
        "country": "Spain",
    },
    "bundesliga": {
        "espn": "ger.1",
        "espn_id": "720",
        "fduk": "D1",
        "clubelo": "GER",
        "understat": "Bundesliga",
        "fpl": None,
        "transfermarkt": "1-bundesliga",
        "openfootball": {"file": "de.1", "season_format": "aug", "timezone": "Europe/Berlin"},
        "name": "Bundesliga",
        "country": "Germany",
    },
    "serie-a": {
        "espn": "ita.1",
        "espn_id": "730",
        "fduk": "I1",
        "clubelo": "ITA",
        "understat": "Serie_A",
        "fpl": None,
        "transfermarkt": "serie-a",
        "openfootball": {"file": "it.1", "season_format": "aug", "timezone": "Europe/Rome"},
        "name": "Serie A",
        "country": "Italy",
    },
    "serie-b": {
        "espn": "ita.2",
        "espn_id": "3931",
        "fduk": "I2",
        "clubelo": "ITA",
        "understat": None,  # Understat has no Serie B
        "fpl": None,
        "transfermarkt": "serie-b",
        "openfootball": {"file": "it.2", "season_format": "aug", "timezone": "Europe/Rome"},
        "name": "Serie B",
        "country": "Italy",
    },
    "ligue-1": {
        "espn": "fra.1",
        "espn_id": "710",
        "fduk": "F1",
        "clubelo": "FRA",
        "understat": "Ligue_1",
        "fpl": None,
        "transfermarkt": "ligue-1",
        "openfootball": {"file": "fr.1", "season_format": "aug", "timezone": "Europe/Paris"},
        "name": "Ligue 1",
        "country": "France",
    },
    "championship": {
        "espn": "eng.2",
        "espn_id": "3914",
        "fduk": "E1",
        "clubelo": "ENG",
        "understat": None,
        "fpl": None,
        "transfermarkt": "championship",
        "openfootball": {"file": "en.2", "season_format": "aug", "timezone": "Europe/London"},
        "name": "Championship",
        "country": "England",
    },
    "eredivisie": {
        "espn": "ned.1",
        "espn_id": "725",
        "fduk": "N1",
        "clubelo": "NED",
        "understat": None,
        "fpl": None,
        "transfermarkt": "eredivisie",
        "openfootball": {"file": "nl.1", "season_format": "aug", "timezone": "Europe/Amsterdam"},
        "name": "Eredivisie",
        "country": "Netherlands",
    },
    "primeira-liga": {
        "espn": "por.1",
        "espn_id": "715",
        "fduk": "P1",
        "clubelo": "POR",
        "understat": None,
        "fpl": None,
        "transfermarkt": "primeira-liga",
        "openfootball": {"file": "pt.1", "season_format": "aug", "timezone": "Europe/Lisbon"},
        "name": "Primeira Liga",
        "country": "Portugal",
    },
    "serie-a-brazil": {
        "espn": "bra.1",
        "espn_id": "630",
        "understat": None,
        "fpl": None,
        "transfermarkt": "campeonato-brasileiro-serie-a",
        "openfootball": {"file": "br.1", "season_format": "jan", "timezone": "America/Sao_Paulo"},
        "name": "Serie A Brazil",
        "country": "Brazil",
    },
    "mls": {
        "espn": "usa.1",
        "espn_id": "770",
        "understat": None,
        "fpl": None,
        "transfermarkt": "major-league-soccer",
        "openfootball": {"file": "mls", "season_format": "jan", "timezone": "America/New_York"},
        "name": "MLS",
        "country": "USA",
    },
    # ---- Additional men's leagues ----
    "liga-mx": {
        "espn": "mex.1",
        "espn_id": "760",
        "understat": None,
        "fpl": None,
        "transfermarkt": "liga-mx",
        # football-data.co.uk "extra leagues" file (new/MEX.csv), not mmz4281.
        "fduk": "MEX",
        "season_format": "jan",
        "name": "Liga MX",
        "country": "Mexico",
    },
    "liga-argentina": {
        "espn": "arg.1",
        "espn_id": "745",
        "understat": None,
        "fpl": None,
        "transfermarkt": "superliga",
        "season_format": "jan",
        "name": "Liga Profesional Argentina",
        "country": "Argentina",
    },
    "scottish-premiership": {
        "espn": "sco.1",
        "espn_id": "735",
        "fduk": "SC0",
        "clubelo": "SCO",
        "understat": None,
        "fpl": None,
        "transfermarkt": "scottish-premiership",
        "name": "Scottish Premiership",
        "country": "Scotland",
    },
    "belgian-pro-league": {
        "espn": "bel.1",
        "espn_id": "3901",
        "fduk": "B1",
        "clubelo": "BEL",
        "understat": None,
        "fpl": None,
        "transfermarkt": "jupiler-pro-league",
        "name": "Belgian Pro League",
        "country": "Belgium",
    },
    "super-lig": {
        "espn": "tur.1",
        "espn_id": "3946",
        "fduk": "T1",
        "clubelo": "TUR",
        "understat": None,
        "fpl": None,
        "transfermarkt": "super-lig",
        "name": "Turkish Super Lig",
        "country": "Turkey",
    },
    "russian-premier-league": {
        "espn": "rus.1",
        "espn_id": "3939",
        "understat": None,  # Understat dropped RFPL — no xG data
        "fpl": None,
        "transfermarkt": "premier-liga",
        "clubelo": "RUS",
        "name": "Russian Premier League",
        "country": "Russia",
    },
    "j-league": {
        "espn": "jpn.1",
        "espn_id": "750",
        "understat": None,
        "fpl": None,
        "transfermarkt": "j1-league",
        "season_format": "jan",
        "name": "J.League",
        "country": "Japan",
    },
    "a-league": {
        "espn": "aus.1",
        "espn_id": "3906",
        "understat": None,
        "fpl": None,
        "transfermarkt": "a-league-men",
        "name": "A-League Men",
        "country": "Australia",
    },
    # ---- Women's leagues ----
    "nwsl": {
        "espn": "usa.nwsl",
        "espn_id": "8301",
        "understat": None,
        "fpl": None,
        "transfermarkt": "nwsl",
        "season_format": "jan",
        "name": "NWSL",
        "country": "USA",
    },
    "wsl": {
        "espn": "eng.w.1",
        "espn_id": "8097",
        "understat": None,
        "fpl": None,
        "transfermarkt": "womens-super-league",
        "name": "Women's Super League",
        "country": "England",
    },
    "liga-f": {
        "espn": "esp.w.1",
        "espn_id": "20956",
        "understat": None,
        "fpl": None,
        "transfermarkt": "liga-f",
        "name": "Liga F",
        "country": "Spain",
    },
    "premiere-ligue-feminine": {
        "espn": "fra.w.1",
        "espn_id": "20955",
        "understat": None,
        "fpl": None,
        "transfermarkt": "premiere-ligue",
        "name": "Premiere Ligue",
        "country": "France",
    },
    "a-league-women": {
        "espn": "aus.w.1",
        "espn_id": "18992",
        "understat": None,
        "fpl": None,
        "transfermarkt": "a-league-women",
        "name": "A-League Women",
        "country": "Australia",
    },
    "womens-champions-league": {
        "espn": "uefa.wchampions",
        "espn_id": "19483",
        "understat": None,
        "fpl": None,
        "transfermarkt": None,
        "name": "UEFA Women's Champions League",
        "country": "Europe",
    },
    "womens-world-cup": {
        "espn": "fifa.wwc",
        "espn_id": "795",
        "understat": None,
        "fpl": None,
        "transfermarkt": None,
        "name": "FIFA Women's World Cup",
        "country": "International",
    },
    # ---- European & international competitions ----
    "champions-league": {
        "espn": "uefa.champions",
        "espn_id": "775",
        "understat": None,
        "fpl": None,
        "transfermarkt": None,
        "name": "Champions League",
        "country": "Europe",
    },
    "europa-league": {
        "espn": "uefa.europa",
        "espn_id": "776",
        "understat": None,
        "fpl": None,
        "transfermarkt": None,
        "name": "Europa League",
        "country": "Europe",
    },
    "conference-league": {
        "espn": "uefa.europa.conf",
        "espn_id": "20296",
        "understat": None,
        "fpl": None,
        "transfermarkt": None,
        "name": "Conference League",
        "country": "Europe",
    },
    "european-championship": {
        "espn": "uefa.euro",
        "espn_id": "781",
        "understat": None,
        "fpl": None,
        "transfermarkt": None,
        "name": "European Championship",
        "country": "Europe",
    },
    "copa-libertadores": {
        "espn": "conmebol.libertadores",
        "espn_id": "783",
        "understat": None,
        "fpl": None,
        "transfermarkt": None,
        "name": "Copa Libertadores",
        "country": "South America",
    },
    "world-cup": {
        "espn": "fifa.world",
        "espn_id": "606",
        "understat": None,
        "fpl": None,
        "transfermarkt": None,
        "name": "FIFA World Cup",
        "country": "International",
    },
    "international-friendly": {
        "espn": "fifa.friendly",
        "espn_id": "3922",
        "understat": None,
        "fpl": None,
        "transfermarkt": None,
        "name": "International Friendly",
        "country": "International",
    },
}

ESPN_TO_SLUG = {v["espn"]: k for k, v in LEAGUES.items() if v.get("espn")}
_DOMESTIC_LEAGUES = {
    league["espn"]
    for league in LEAGUES.values()
    if league.get("espn") and league["country"] not in ("Europe", "South America", "International")
}

STATUS_MAP = {
    "SCHEDULED": "not_started",
    "TIMED": "not_started",
    "IN_PLAY": "live",
    "PAUSED": "halftime",
    "FINISHED": "closed",
    "POSTPONED": "postponed",
    "SUSPENDED": "suspended",
    "CANCELLED": "cancelled",
    "AWARDED": "closed",
    "LIVE": "live",
}

ESPN_STATUS_MAP = {
    "STATUS_SCHEDULED": "not_started",
    "STATUS_IN_PROGRESS": "live",
    "STATUS_HALFTIME": "halftime",
    "STATUS_FINAL": "closed",
    "STATUS_FULL_TIME": "closed",
    "STATUS_FINAL_AET": "closed",
    "STATUS_FINAL_PEN": "closed",
    "STATUS_POSTPONED": "postponed",
    "STATUS_CANCELED": "cancelled",
    "STATUS_SUSPENDED": "suspended",
    "STATUS_FIRST_HALF": "1st_half",
    "STATUS_SECOND_HALF": "2nd_half",
    "STATUS_END_PERIOD": "halftime",
    "STATUS_SHOOTOUT": "live",
}


# ============================================================
# Module-Level Cache (TTL-based)
# ============================================================

_cache = {}
_cache_lock = threading.Lock()


def _cache_get(key):
    with _cache_lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        value, expiry = entry
        if time.monotonic() > expiry:
            del _cache[key]
            return None
        return value


def _cache_set(key, value, ttl=300):
    with _cache_lock:
        if len(_cache) > 500:
            now = time.monotonic()
            expired = [k for k, (_, exp) in _cache.items() if now > exp]
            for k in expired:
                del _cache[k]
        _cache[key] = (value, time.monotonic() + ttl)


# ============================================================
# Rate Limiters (Token Bucket)
# ============================================================


class _RateLimiter:
    def __init__(self, max_tokens=9, refill_rate=9.0 / 60.0):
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
        delay = max(0, (1 - self.tokens) / self.refill_rate)
        deadline = _request_deadline.get()
        if deadline is not None and time.monotonic() + delay >= deadline:
            raise TimeoutError("rate limit exceeds remaining budget")
        time.sleep(delay)
        self.acquire()

    def try_acquire(self):
        """Take a token if one is there now, without waiting: whether one was taken."""
        with self.lock:
            now = time.monotonic()
            self.tokens = min(self.max_tokens, self.tokens + (now - self.last_refill) * self.refill_rate)
            self.last_refill = now
            if self.tokens >= 1:
                self.tokens -= 1
                return True
            return False


_espn_rate_limiter = _RateLimiter(max_tokens=2, refill_rate=2.0)
_understat_rate_limiter = _RateLimiter(max_tokens=1, refill_rate=0.5)
_fpl_rate_limiter = _RateLimiter(max_tokens=10, refill_rate=10.0 / 60.0)
_tm_rate_limiter = _RateLimiter(max_tokens=2, refill_rate=2.0 / 60.0)


# ============================================================
# HTTP Helpers — Retry, Error Handling, Request Functions
# ============================================================

# Shared with _espn_base so the ESPN User-Agent is defined in one place.
_USER_AGENT = _SHARED_USER_AGENT

# HTTP status codes worth retrying (transient server/infra errors)
_RETRYABLE_CODES = {429, 500, 502, 503, 504}

# Default retry config
_MAX_RETRIES = 2  # up to 2 retries (3 total attempts)
_RETRY_BASE_DELAY = 1.0  # 1s, 2s (exponential)
_RETRY_MAX_DELAY = 4.0  # cap delay at 4s
_FIRST_TRY_TIMEOUT = 3  # seconds to connect and get the reply's headers on a first ESPN try
_DEFAULT_TIMEOUT = 30  # seconds, when the caller does not name a limit
#: Default ``timeout``: tells "no limit named" apart from an explicit ``timeout=30``.
_UNSET = object()


def _is_retryable(exc):
    """Check if an exception is worth retrying (transient failures only)."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in _RETRYABLE_CODES
    # Timeouts, connection resets, DNS failures — all transient
    if isinstance(exc, (urllib.error.URLError, OSError, TimeoutError)):
        return True
    return False


def _is_timeout(exc):
    """True for a read or connect that ran out of time (not a reset, DNS failure or HTTP error)."""
    if isinstance(exc, urllib.error.URLError):  # an HTTPError's reason is its text
        exc = exc.reason
    return isinstance(exc, (TimeoutError, socket.timeout))  # the same class from Python 3.10


def _allow_full_read(resp, timeout):
    """Give the rest of a reply that has started the full ``timeout`` per read; False if not possible."""
    sock = getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None)
    try:
        sock.settimeout(timeout)
    except (AttributeError, OSError, ValueError, TypeError):
        return False
    return True


def _http_fetch(
    url,
    headers=None,
    rate_limiter=None,
    timeout=_UNSET,
    max_retries=_MAX_RETRIES,
    decode_gzip=False,
):
    """HTTP fetch honouring ``SPORTS_SKILLS_REPLAY`` (see ``_replay``).

    Returns (data_bytes, None) on success or (None, error_dict) on failure.
    In replay mode no network call, rate-limit wait, or retry happens.
    """
    return _replay.fetch(
        url,
        lambda: _live_http_fetch(
            url,
            headers=headers,
            rate_limiter=rate_limiter,
            timeout=timeout,
            max_retries=max_retries,
            decode_gzip=decode_gzip,
        ),
    )


def _live_http_fetch(
    url,
    headers=None,
    rate_limiter=None,
    timeout=_UNSET,
    max_retries=_MAX_RETRIES,
    decode_gzip=False,
):
    """Core HTTP fetch with retry + exponential backoff.

    Returns (data_bytes, None) on success or (None, error_dict) on failure.
    Only retries on transient errors (5xx, 429, timeouts, connection errors).
    Client errors (4xx except 429) fail immediately.
    An ESPN read that gets no reply within three seconds is asked again at once:
    ESPN usually starts answering in a tenth of a second. A reply that has started
    is read to the end with the full limit, so a large or slow page is not asked twice.
    A caller that names its own ``timeout`` (even 30) expects a slow page, and keeps it.
    Inside ``espn_with_deadline`` there is one try, cut off at the deadline, as for ESPN's other reads.
    """
    deadline = _request_deadline.get()
    if deadline is not None:
        max_retries = 0
    quick_first_try = rate_limiter is _espn_rate_limiter and timeout is _UNSET and max_retries > 0
    if timeout is _UNSET:
        timeout = _DEFAULT_TIMEOUT
    last_error = None
    for attempt in range(1 + max_retries):
        if rate_limiter:
            rate_limiter.acquire()
        if deadline is not None:
            timeout = min(timeout, deadline - time.monotonic())
            if timeout <= 0:
                raise TimeoutError("read budget exhausted")
        # Only the wait for the reply to start is short; see _allow_full_read.
        short = quick_first_try and attempt == 0
        limit = _FIRST_TRY_TIMEOUT if short else timeout
        req = urllib.request.Request(url)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=limit) as resp:
                if short:
                    short = not _allow_full_read(resp, timeout)
                raw = resp.read()
                if decode_gzip and resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return raw, None
        except urllib.error.HTTPError as e:
            error = e
            body = ""
            try:
                body = e.read().decode() if e.fp else ""
            except Exception:
                pass
            last_error = {
                "error": True,
                "status_code": e.code,
                "message": _summarize_http_error(e.code, url, body),
            }
            if not _is_retryable(e):
                # Client error (400, 401, 403, 404) — don't retry
                logger.debug("HTTP %d (non-retryable) for %s", e.code, url)
                return None, last_error
            logger.debug(
                "HTTP %d (retryable, attempt %d/%d) for %s",
                e.code,
                attempt + 1,
                1 + max_retries,
                url,
            )
        except Exception as e:
            error = e
            last_error = {"error": True, "message": str(e)}
            if not _is_retryable(e):
                logger.debug("Non-retryable error for %s: %s", url, e)
                return None, last_error
            logger.debug(
                "Retryable error (attempt %d/%d) for %s: %s",
                attempt + 1,
                1 + max_retries,
                url,
                e,
            )

        # Exponential backoff before retry
        if short and _is_timeout(error):
            continue
        if attempt < max_retries:
            delay = min(_RETRY_BASE_DELAY * (2**attempt), _RETRY_MAX_DELAY)
            # Extra backoff for 429 rate limits
            if isinstance(last_error, dict) and last_error.get("status_code") == 429:
                delay = min(delay * 2, _RETRY_MAX_DELAY * 2)
            time.sleep(delay)

    if max_retries > 0:
        logger.warning(
            "All %d attempts failed for %s: %s",
            1 + max_retries,
            url,
            last_error.get("message", ""),
        )
    else:
        logger.debug("Request failed for %s: %s", url, last_error.get("message", ""))
    return None, last_error


def _espn_request(
    league_slug, resource="scoreboard", params=None, max_retries=_MAX_RETRIES
):
    """ESPN public API (no auth required). Rate-limited, cached.

    Set max_retries=0 for exploratory requests (e.g. probing multiple leagues).
    """
    cache_key = (
        f"espn:{league_slug}:{resource}:{json.dumps(params or {}, sort_keys=True)}"
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    query = "?" + urllib.parse.urlencode(params) if params else ""
    headers = {"User-Agent": _USER_AGENT}
    err = None
    for host in _SITE_API_HOSTS:
        url = f"https://{host}/apis/site/v2/sports/soccer/{league_slug}/{resource}{query}"
        raw, err = _http_fetch(
            url, headers=headers, rate_limiter=_espn_rate_limiter, max_retries=max_retries
        )
        if err:
            if err.get("status_code") in _HOST_FALLBACK_CODES:
                logger.debug(
                    "HTTP %s from %s; trying mirror host", err.get("status_code"), host
                )
                continue
            return err
        try:
            data = json.loads(raw.decode())
            _cache_set(cache_key, data, ttl=120)
            return data
        except (json.JSONDecodeError, ValueError):
            return {"error": True, "message": "ESPN returned invalid JSON"}
    return err


def _espn_web_request(league_slug, resource, params=None):
    """ESPN web API (standings, season lists). Different host from site API."""
    cache_key = (
        f"espn_web:{league_slug}:{resource}:{json.dumps(params or {}, sort_keys=True)}"
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    url = (
        f"https://site.web.api.espn.com/apis/v2/sports/soccer/{league_slug}/{resource}"
    )
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(url, headers=headers, rate_limiter=_espn_rate_limiter)
    if err:
        return err
    try:
        data = json.loads(raw.decode())
        _cache_set(cache_key, data, ttl=300)
        return data
    except (json.JSONDecodeError, ValueError):
        return {"error": True, "message": "ESPN web API returned invalid JSON"}


def _espn_summary(league_slug, event_id, max_retries=_MAX_RETRIES):
    """ESPN match summary endpoint (rich data: stats, lineups, player stats).

    Returns parsed JSON dict on success, None on failure.
    Set max_retries=0 for exploratory requests (e.g. probing multiple leagues).
    """
    if not league_slug or not event_id:
        return None
    cache_key = f"espn_summary:{league_slug}:{event_id}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    url = (
        f"https://site.web.api.espn.com/apis/site/v2/sports/soccer"
        f"/{league_slug}/summary?event={event_id}"
    )
    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(
        url, headers=headers, rate_limiter=_espn_rate_limiter, max_retries=max_retries
    )
    if err:
        logger.debug(
            "ESPN summary failed for %s/%s: %s",
            league_slug,
            event_id,
            err.get("message", ""),
        )
        _cache_set(cache_key, {}, ttl=60)
        return None
    try:
        data = json.loads(raw.decode())
        _cache_set(cache_key, data, ttl=300)
        return data
    except (json.JSONDecodeError, ValueError):
        _cache_set(cache_key, {}, ttl=60)
        return None


def _understat_html(url):
    """Fetch Understat HTML page (for embedded match_info parsing).

    Returns HTML string on success, None on failure.
    """
    cache_key = f"ustat_html:{url}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(url, headers=headers, rate_limiter=_understat_rate_limiter)
    if err:
        logger.debug("Understat HTML failed for %s: %s", url, err.get("message", ""))
        _cache_set(cache_key, "", ttl=60)
        return None
    try:
        html = raw.decode()
        _cache_set(cache_key, html, ttl=600)
        return html
    except Exception:
        _cache_set(cache_key, "", ttl=60)
        return None


def _understat_api(path, ttl=300):
    """Fetch JSON from Understat AJAX API (requires X-Requested-With header).

    Returns parsed JSON on success, None on failure.
    """
    cache_key = f"ustat_api:{path}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    url = f"https://understat.com{path}"
    headers = {
        "User-Agent": _USER_AGENT,
        "X-Requested-With": "XMLHttpRequest",
        "Accept-Encoding": "gzip, deflate",
    }
    raw, err = _http_fetch(
        url, headers=headers, rate_limiter=_understat_rate_limiter, decode_gzip=True
    )
    if err:
        logger.debug("Understat API failed for %s: %s", path, err.get("message", ""))
        _cache_set(cache_key, "", ttl=60)
        return None
    try:
        data = json.loads(raw.decode())
        _cache_set(cache_key, data, ttl=ttl)
        return data
    except (json.JSONDecodeError, ValueError):
        _cache_set(cache_key, "", ttl=60)
        return None


def _fpl_request(endpoint, ttl=300):
    """FPL API (fantasy.premierleague.com). No auth, cached, rate-limited.

    Returns parsed JSON on success, None on failure.
    """
    cache_key = f"fpl:{endpoint}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    url = f"https://fantasy.premierleague.com/api{endpoint}"
    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(url, headers=headers, rate_limiter=_fpl_rate_limiter)
    if err:
        logger.debug("FPL request failed for %s: %s", endpoint, err.get("message", ""))
        _cache_set(cache_key, "", ttl=60)
        return None
    try:
        data = json.loads(raw.decode())
        _cache_set(cache_key, data, ttl=ttl)
        return data
    except (json.JSONDecodeError, ValueError):
        _cache_set(cache_key, "", ttl=60)
        return None


def _tm_request(endpoint, ttl=3600):
    """Transfermarkt ceapi (no auth, JSON). Cached, conservative rate limit.

    Returns parsed JSON on success, None on failure.
    """
    cache_key = f"tm:{endpoint}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    url = f"https://www.transfermarkt.com{endpoint}"
    headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    raw, err = _http_fetch(url, headers=headers, rate_limiter=_tm_rate_limiter)
    if err:
        logger.debug(
            "Transfermarkt request failed for %s: %s", endpoint, err.get("message", "")
        )
        _cache_set(cache_key, "", ttl=60)
        return None
    try:
        data = json.loads(raw.decode())
        _cache_set(cache_key, data, ttl=ttl)
        return data
    except (json.JSONDecodeError, ValueError):
        _cache_set(cache_key, "", ttl=60)
        return None


# ============================================================
# Season Detection (ESPN-based, with date fallback)
# ============================================================


def _estimate_current_season(slug, league):
    """Estimate the current season from the system date when ESPN is unavailable.

    Calendar-year leagues (season_format "jan"): Brazil, MLS, J-League, etc.
      → season year = current year (season runs ~Jan-Dec).
    European leagues (season_format "aug"): EPL, La Liga, Bundesliga, etc.
      → season year = current year if month >= 8, else previous year
        (season runs ~Aug of year N to May/Jun of year N+1).
    Tournaments without openfootball config (Champions League, World Cup, etc.)
      → same "aug" heuristic as European leagues.
    """
    now = datetime.utcnow()
    of_cfg = league.get("openfootball") or {}
    season_format = league.get("season_format") or of_cfg.get("season_format", "aug")

    if season_format == "jan":
        year = now.year
    else:
        year = now.year if now.month >= 8 else now.year - 1

    name = league.get("name", slug)
    if season_format == "jan":
        display = f"{year} {name}"
        start = f"{year}-01-01T00:00Z"
        end = f"{year}-12-31T23:59Z"
    else:
        display = f"{year}-{str(year + 1)[-2:]} {name}"
        start = f"{year}-08-01T00:00Z"
        end = f"{year + 1}-06-30T23:59Z"

    return {
        "year": year,
        "start_date": start,
        "end_date": end,
        "display_name": display,
        "calendar": [],
        "slug": slug,
        "estimated": True,
    }


# Each CLI call is a new process, so the in-memory cache never reaches the next tool
# call. Detected seasons also go to disk, following the cricsheet/sleeper convention.
_SEASON_DISK_TTL = 3600  # same lifetime as the in-memory entry


def _season_cache_path(espn_slug):
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "sports-skills", "football", f"season-{espn_slug}.json")


_SEASON_STR_FIELDS = ("start_date", "end_date", "display_name", "slug")


def _is_valid_disk_season(season):
    """True only for the exact normalized shape ``_detect_current_season`` builds from ESPN."""
    if not isinstance(season, dict) or set(season) != {"year", "calendar", *_SEASON_STR_FIELDS}:
        return False
    year = season["year"]
    if not isinstance(year, int) or isinstance(year, bool):
        return False
    if not isinstance(season["calendar"], list):
        return False
    return all(isinstance(season[k], str) for k in _SEASON_STR_FIELDS)


def _read_disk_season(espn_slug):
    """``(season, seconds_left)`` detected from ESPN within the TTL, or None.

    Missing, unreadable, corrupt, malformed, future-dated and expired files are all misses.
    """
    try:
        with open(_season_cache_path(espn_slug), encoding="utf-8") as f:
            record = json.load(f)
        age = time.time() - record["fetched_at"]
        season = record["season"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not _is_valid_disk_season(season) or not 0 <= age < _SEASON_DISK_TTL:
        return None
    return season, _SEASON_DISK_TTL - age


def _write_disk_season(espn_slug, season):
    """Best effort: written to a temporary file and renamed, so readers never see a partial file."""
    path = _season_cache_path(espn_slug)
    tmp = None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".season.", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"fetched_at": time.time(), "season": season}, f)
        os.replace(tmp, path)
    except OSError:
        logger.debug("could not write season cache %s", path, exc_info=True)
        if tmp is not None:
            with contextlib.suppress(OSError):
                os.remove(tmp)


def _detect_current_season(slug, espn_slug):
    """Detect current season year/dates for a league using ESPN scoreboard.

    Falls back to date-based estimation when ESPN is unavailable so that
    callers always receive usable season data.
    """
    if not espn_slug:
        return None
    cache_key = f"season_detect:{espn_slug}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    use_disk = _replay.mode() == _replay.OFF
    if use_disk:
        on_disk = _read_disk_season(espn_slug)
        if on_disk is not None:
            season, seconds_left = on_disk
            _cache_set(cache_key, season, ttl=seconds_left)
            return season

    league = LEAGUES.get(slug) or {}
    data = _espn_request(espn_slug, "scoreboard")

    if data.get("error"):
        fallback = _estimate_current_season(slug, league)
        _cache_set(cache_key, fallback, ttl=300)
        return fallback

    leagues = data.get("leagues", [])
    if not leagues:
        fallback = _estimate_current_season(slug, league)
        _cache_set(cache_key, fallback, ttl=300)
        return fallback

    league_info = leagues[0]
    season = league_info.get("season", {})
    if not season:
        fallback = _estimate_current_season(slug, league)
        _cache_set(cache_key, fallback, ttl=300)
        return fallback

    result = {
        "year": season.get("year"),
        "start_date": season.get("startDate", ""),
        "end_date": season.get("endDate", ""),
        "display_name": season.get("displayName", ""),
        "calendar": league_info.get("calendar", []),
        "slug": slug,
    }
    _cache_set(cache_key, result, ttl=3600)
    if use_disk and _is_valid_disk_season(result):
        _write_disk_season(espn_slug, result)
    return result


def _resolve_espn_event(event_id, params):
    """Resolve event ID to (espn_league_slug, espn_event_id) tuple.

    Tries multiple strategies to determine which ESPN league the event belongs to.
    """
    eid = _resolve_event_id(event_id)
    # 1. Explicit league hint
    league_slug = (
        params.get("league_slug")
        or params.get("command_attribute", {}).get("league_slug", "")
        or params.get("competition_id")
        or params.get("command_attribute", {}).get("competition_id", "")
    )
    if league_slug:
        league, slug = _resolve_competition(league_slug)
        if league and league.get("espn"):
            return league["espn"], eid
    # 2. Extract from season_id
    season_id = params.get("season_id") or params.get("command_attribute", {}).get(
        "season_id", ""
    )
    if season_id:
        league, slug, year = _resolve_season(season_id)
        if league and league.get("espn"):
            return league["espn"], eid
    # 3. From event_value context (workflow pipelines pass this)
    event_value = params.get("event_value", {})
    comp_id = event_value.get("sport:competition", {}).get("@id", "")
    if comp_id:
        comp_slug = comp_id.replace("urn:machina:competition:", "")
        league = LEAGUES.get(comp_slug)
        if league and league.get("espn"):
            return league["espn"], eid
    # 4. Try all leagues as last resort (skip retries when probing)
    for slug, league in LEAGUES.items():
        espn_slug = league.get("espn")
        if not espn_slug:
            continue
        summary = _espn_summary(espn_slug, eid, max_retries=0)
        if summary and summary.get("header"):
            # Use actual league from response, not the probed slug
            real_espn = (
                summary.get("header", {}).get("league", {}).get("slug", espn_slug)
            )
            resolved = ESPN_TO_SLUG.get(real_espn)
            if resolved and LEAGUES.get(resolved, {}).get("espn"):
                real_espn = LEAGUES[resolved]["espn"]
                # ESPN serves any event under any league path, so this probe
                # already holds the real league's summary: cache it under that
                # league so callers don't fetch (and record) it a second time.
                if real_espn != espn_slug:
                    _cache_set(f"espn_summary:{real_espn}:{eid}", summary, ttl=300)
                return real_espn, eid
            return espn_slug, eid
    return None, eid


# ============================================================
# openfootball/football.json Fallback
# ============================================================

_OPENFOOTBALL_BASE = (
    "https://raw.githubusercontent.com/openfootball/football.json/master"
)


def _openfootball_season_path(league, year):
    """Build the GitHub raw URL path for an openfootball season file."""
    of = league.get("openfootball")
    if not of:
        return None
    file_name = of["file"]
    if of["season_format"] == "aug":
        # European leagues: {year}-{YY}/xx.1.json  (e.g. 2025-26)
        return (
            f"{_OPENFOOTBALL_BASE}/{year}-{(int(year) + 1) % 100:02d}/{file_name}.json"
        )
    else:
        # Calendar-year leagues (MLS, Brazil): {year}/xx.json
        return f"{_OPENFOOTBALL_BASE}/{year}/{file_name}.json"


def _openfootball_fetch(slug, year):
    """Fetch and cache openfootball data for a league season."""
    league = LEAGUES.get(slug)
    if not league:
        return None
    url = _openfootball_season_path(league, year)
    if not url:
        return None
    cache_key = f"openfootball:{slug}:{year}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    raw, err = _replay.fetch(url, lambda: _live_openfootball_fetch(url))
    if err is not None:
        if err.get("replay_miss") or err.get("replay_error"):
            # Callers treat None as "no openfootball file" and answer anyway;
            # a replay gap must fail the command instead (_replay_fails_closed).
            raise _replay.ReplayFailure(err)
        _cache_set(cache_key, "", ttl=300)
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        _cache_set(cache_key, "", ttl=300)
        return None
    _cache_set(cache_key, data, ttl=3600)
    return data


def _live_openfootball_fetch(url):
    """Live GET for ``_replay.fetch``: (data_bytes, None) or (None, error_dict)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "sports-skills/0.2"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.read(), None
    except urllib.error.HTTPError as e:
        return None, {"error": True, "status_code": e.code, "message": f"HTTP {e.code}"}
    except Exception as e:
        return None, {"error": True, "message": str(e)}


def _replay_fails_closed(fn):
    """Return a replay miss/corruption raised by ``_openfootball_fetch`` as the
    command's error instead of letting it escape."""

    @functools.wraps(fn)
    def wrapper(request_data):
        try:
            return fn(request_data)
        except _replay.ReplayFailure as exc:
            return exc.error

    return wrapper



def _openfootball_ft(match):
    """Extract the full-time score pair from an openfootball match.

    openfootball is inconsistent: ``score`` is usually ``{"ft": [h, a]}`` but
    some seasons ship a bare ``[h, a]`` list (en.1 2025-26 has 27 of them), and
    unplayed matches omit it entirely. Returns ``[]`` when no usable pair
    exists so every consumer shares one shape check.
    """
    score = match.get("score")
    if isinstance(score, dict):
        ft = score.get("ft") or []
    elif isinstance(score, list):
        ft = score
    else:
        ft = []
    return ft if isinstance(ft, list) else []


def _openfootball_start(date_str, time_str, tz_name):
    """Return ``(start_time, start_ts)`` for an openfootball date and kickoff time.

    openfootball gives the kickoff in the league's local time with no offset
    (checked against ESPN: capital-city time for each European league and
    Brazil, US Eastern for MLS). ``tz_name`` is that zone, from the league's
    ``openfootball`` config. Without a usable zone the local time is returned
    with no ``Z``, since it isn't UTC, and no timestamp.
    """
    if not (date_str and time_str):
        return date_str, None
    try:
        local = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
        zone = ZoneInfo(tz_name) if tz_name else None
    except (ValueError, ZoneInfoNotFoundError):
        zone = None
    if zone is None:
        return f"{date_str}T{time_str}:00", None
    instant = local.replace(tzinfo=zone).astimezone(timezone.utc)
    return instant.strftime("%Y-%m-%dT%H:%M:%SZ"), int(instant.timestamp())


def _normalize_openfootball_match(match, slug, year):
    """Normalize an openfootball match to Machina event format."""
    league = LEAGUES.get(slug, {})
    ft = _openfootball_ft(match)
    has_score = len(ft) == 2
    status = "closed" if has_score else "not_started"
    date_str = match.get("date", "")
    time_str = match.get("time", "")
    tz_name = (league.get("openfootball") or {}).get("timezone")
    start_time, start_ts = _openfootball_start(date_str, time_str, tz_name)
    return {
        "id": "",
        "status": status,
        "start_time": start_time,
        "start_ts": start_ts,
        "matchday": None,
        "round": "",
        "round_name": match.get("round", ""),
        "competition": {"id": slug, "name": league.get("name", "")},
        "season": {"id": f"{slug}-{year}", "name": str(year), "year": str(year)},
        "venue": {"id": "", "name": "", "city": "", "country": ""},
        "competitors": [
            {
                "team": {
                    "id": "",
                    "name": match.get("team1", ""),
                    "short_name": "",
                    "abbreviation": "",
                },
                "qualifier": "home",
                "score": ft[0] if has_score else 0,
            },
            {
                "team": {
                    "id": "",
                    "name": match.get("team2", ""),
                    "short_name": "",
                    "abbreviation": "",
                },
                "qualifier": "away",
                "score": ft[1] if has_score else 0,
            },
        ],
        "scores": {
            "home": ft[0] if has_score else 0,
            "away": ft[1] if has_score else 0,
        },
        "source": "openfootball",
    }


def _openfootball_get_schedule(slug, year):
    """Get full season schedule from openfootball as normalized events."""
    data = _openfootball_fetch(slug, year)
    if not data:
        return []
    return [
        _normalize_openfootball_match(m, slug, year) for m in data.get("matches", [])
    ]


def _openfootball_get_teams(slug, year):
    """Extract unique team names from openfootball season data."""
    data = _openfootball_fetch(slug, year)
    if not data:
        return []
    seen = set()
    teams = []
    for m in data.get("matches", []):
        for key in ("team1", "team2"):
            name = m.get(key, "")
            if name and name not in seen:
                seen.add(name)
                teams.append(
                    {
                        "id": "",
                        "name": name,
                        "short_name": name,
                        "abbreviation": "",
                        "crest": "",
                        "country": "",
                        "country_code": "",
                        "venue": "",
                        "founded": None,
                        "colors": "",
                        "website": "",
                    }
                )
    teams.sort(key=lambda t: t["name"])
    return teams


def _openfootball_get_standings(slug, year):
    """Compute standings from openfootball results."""
    data = _openfootball_fetch(slug, year)
    if not data:
        return []
    table = {}
    for m in data.get("matches", []):
        ft = _openfootball_ft(m)
        if len(ft) != 2:
            continue
        t1, t2 = m.get("team1", ""), m.get("team2", "")
        for team in (t1, t2):
            if team and team not in table:
                table[team] = {
                    "played": 0,
                    "won": 0,
                    "drawn": 0,
                    "lost": 0,
                    "goals_for": 0,
                    "goals_against": 0,
                    "points": 0,
                }
        if t1 and t2:
            g1, g2 = ft[0], ft[1]
            table[t1]["played"] += 1
            table[t2]["played"] += 1
            table[t1]["goals_for"] += g1
            table[t1]["goals_against"] += g2
            table[t2]["goals_for"] += g2
            table[t2]["goals_against"] += g1
            if g1 > g2:
                table[t1]["won"] += 1
                table[t1]["points"] += 3
                table[t2]["lost"] += 1
            elif g2 > g1:
                table[t2]["won"] += 1
                table[t2]["points"] += 3
                table[t1]["lost"] += 1
            else:
                table[t1]["drawn"] += 1
                table[t1]["points"] += 1
                table[t2]["drawn"] += 1
                table[t2]["points"] += 1
    entries = []
    for name, s in table.items():
        s["goal_difference"] = s["goals_for"] - s["goals_against"]
        entries.append({"team": {"id": "", "name": name}, **s})
    entries.sort(key=lambda e: (-e["points"], -e["goal_difference"], -e["goals_for"]))
    for i, e in enumerate(entries):
        e["position"] = i + 1
    return entries


# ============================================================
# Understat HTML Parsing
# ============================================================


def _decode_understat_json(raw):
    """Decode Understat's hex-escaped JSON (\\xNN sequences)."""
    try:
        decoded = re.sub(
            r"\\x([0-9a-fA-F]{2})",
            lambda m: chr(int(m.group(1), 16)),
            raw,
        )
        return json.loads(decoded)
    except (json.JSONDecodeError, ValueError):
        return None


def _extract_understat_var(html, var_name):
    """Extract a JSON.parse('...') variable from Understat HTML."""
    pattern = r"var\s+" + re.escape(var_name) + r"\s*=\s*JSON\.parse\('(.+?)'\)"
    match = re.search(pattern, html, re.DOTALL)
    if not match:
        return None
    return _decode_understat_json(match.group(1))


# ============================================================
# Team Name Matching (fuzzy cross-source)
# ============================================================


def _normalize_name(name):
    """Normalize team name for comparison."""
    n = name.lower().strip()
    n = n.replace("-", " ")
    n = n.replace(".", "")
    n = n.replace("'", "").replace("’", "")
    for token in [" fc", " cf", " sc", " ac", "fc ", "sc ", " afc", " ssc"]:
        n = n.replace(token, " ")
    for old, new in [
        ("á", "a"),
        ("à", "a"),
        ("â", "a"),
        ("ã", "a"),
        ("é", "e"),
        ("è", "e"),
        ("ê", "e"),
        ("í", "i"),
        ("ì", "i"),
        ("ó", "o"),
        ("ò", "o"),
        ("ô", "o"),
        ("õ", "o"),
        ("ú", "u"),
        ("ù", "u"),
        ("ü", "u"),
        ("ñ", "n"),
        ("ç", "c"),
        ("ö", "o"),
        ("ä", "a"),
        ("ß", "ss"),
    ]:
        n = n.replace(old, new)
    return " ".join(n.split())


_ABBREV = {
    "man": "manchester",
    "utd": "united",
    "spurs": "tottenham",
    "wolves": "wolverhampton",
    "nottm": "nottingham",
    "sheff": "sheffield",
    "inter": "internazionale",
    "barca": "barcelona",
    "psg": "paris",
    "gladbach": "monchengladbach",
    "atletico": "atletico",
}

# Per-provider name overrides (the "exceptions only" table).
#
# We resolve free-source team labels to ESPN teams by fuzzy matching
# (`_teams_match` + `_ABBREV` above). That handles the large majority. This table
# holds ONLY the residue fuzzy matching gets wrong for a given provider — e.g.
# senior-vs-senior collisions like ClubElo's "Paris SG" vs "Paris FC", where the
# ESPN name "Paris Saint-Germain" is ambiguous. It maps a normalized ESPN name
# (via `_normalize_name`) to the provider's EXACT label.
#
# This is deliberately NOT a full team database — that would go stale every
# season (promotions, renames) and break the skill's zero-config promise. Add an
# entry only when a real, observed miss requires it; add a new provider key when
# another source needs its own exceptions. The drift-guard tests
# (`TestClubEloDriftGuard`, `TestFdukDriftGuard`) fail loudly if a known club
# stops resolving.
#
# Keys are `_normalize_name` output, so e.g. "Paris FC" is keyed "paris" (the
# normalizer strips the " fc" token). `TestProviderOverrideKeys` enforces that.
_PROVIDER_NAME_OVERRIDES = {
    "clubelo": {
        "paris saint germain": "Paris SG",
        "paris": "Paris FC",
    },
    # football-data.co.uk labels are short and often English exonyms or
    # abbreviations that share no word with the ESPN display name — "FC Koln",
    # "M'gladbach", "Ein Frankfurt", "Sp Lisbon", "Buyuksehyr". Fuzzy matching
    # cannot bridge those, so H2H silently returned zero meetings. Every entry
    # below is an observed miss (ESPN team list vs the division's CSVs).
    "fduk": {
        # England
        "queens park rangers": "QPR",
        "sheffield wednesday": "Sheffield Weds",
        # Spain
        "athletic club": "Ath Bilbao",
        "atletico madrid": "Ath Madrid",
        "deportivo": "La Coruna",
        "espanyol": "Espanol",
        # Germany
        "borussia monchengladbach": "M'gladbach",
        "cologne": "FC Koln",
        "eintracht frankfurt": "Ein Frankfurt",
        # France ("Paris SG" vs "Paris FC" is also a same-city collision)
        "paris saint germain": "Paris SG",
        "stade rennais": "Rennes",
        # Netherlands
        "fortuna sittard": "For Sittard",
        # Portugal
        "sporting cp": "Sp Lisbon",
        # Scotland
        "heart of midlothian": "Hearts",
        # Belgium
        "sint truidense": "St Truiden",
        # Turkey
        "amed sfk": "Amedspor",
        "istanbul basaksehir": "Buyuksehyr",
        # Mexico ("Leon" is otherwise ambiguous with the defunct Leones Negros)
        "leon": "Club Leon",
        "atletico de san luis": "Atl. San Luis",
    },
}

# Explicit identity-preserving provider renames. Unlike fuzzy inference, these
# aliases may be used across seasons without merging distinct same-city clubs.
_FDUK_HISTORICAL_ALIASES = {
    "waasland beveren": {"Waasland-Beveren", "Beveren"},
    "beveren": {"Waasland-Beveren", "Beveren"},
}

# These normalized names have real provider-label collisions. If their exact
# label is absent, fail closed rather than returning the same-city rival.
_FDUK_EXACT_ONLY_NAMES = {"dundee", "dundee united", "paris"}


def _expand_abbrev(words):
    """Expand common abbreviations in a word set."""
    expanded = set()
    for w in words:
        expanded.add(w)
        if w in _ABBREV:
            expanded.add(_ABBREV[w])
    return expanded


def _contains_at_word_start(haystack, needle):
    """True when ``needle`` occurs in ``haystack`` starting at a word boundary."""
    if not needle:
        return False
    return re.search(r"(?<!\w)" + re.escape(needle.strip()), haystack) is not None


def _teams_match(name1, name2):
    """Check if two team names likely refer to the same team."""
    if not name1 or not name2:
        return False
    n1 = _normalize_name(name1)
    n2 = _normalize_name(name2)
    if n1 == n2:
        return True
    # Containment must start at a word boundary: "inter" still matches
    # "internazionale", but "remo" no longer matches "cremonese".
    if _contains_at_word_start(n2, n1) or _contains_at_word_start(n1, n2):
        return True
    words1 = _expand_abbrev(set(w for w in n1.split() if len(w) > 2))
    words2 = _expand_abbrev(set(w for w in n2.split() if len(w) > 2))
    if words1 and words2:
        overlap = words1 & words2
        min_size = min(
            len(set(w for w in n1.split() if len(w) > 2)),
            len(set(w for w in n2.split() if len(w) > 2)),
        )
        if min_size > 0 and len(overlap) >= min_size:
            return True
    return False


# ============================================================
# Cross-Source Event Resolution
# ============================================================


def _understat_season_matches(understat_league, season_year):
    """A season's match index from Understat's AJAX API, or None when Understat
    did not answer with data (unreachable, or serving its maintenance page)."""
    season_key = f"ustat_dates:{understat_league}:{season_year}"
    matches = _cache_get(season_key)
    if matches is None:
        league_data = _understat_api(
            f"/getLeagueData/{understat_league}/{season_year}", ttl=3600
        )
        if not league_data:
            return None
        matches = league_data.get("dates", [])
        _cache_set(season_key, matches, ttl=3600)
    return matches


def _find_understat_match_id(match_info):
    """Find Understat match ID by matching date + home team name via AJAX API."""
    understat_league = match_info.get("understat_league")
    if not understat_league:
        return None
    date_str = match_info.get("date", "")
    home_team = match_info.get("home_team", "")
    season_year = match_info.get("season_year", "")
    if not date_str or not home_team or not season_year:
        return None
    cache_key = f"ustat_mid:{understat_league}:{date_str}:{_normalize_name(home_team)}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    matches = _understat_season_matches(understat_league, season_year)
    if matches is None:
        # Understat did not answer: not the same as the match being absent.
        return None
    for m in matches:
        m_date = m.get("datetime", "")[:10]
        m_home = m.get("h", {}).get("title", "")
        if m_date == date_str and _teams_match(home_team, m_home):
            mid = str(m.get("id", ""))
            _cache_set(cache_key, mid, ttl=86400)
            return mid
    _cache_set(cache_key, "", ttl=3600)
    return None


def _get_understat_match(match_id):
    """Fetch Understat match data (shots, rosters, match_info) via AJAX API."""
    if not match_id:
        return None
    cache_key = f"ustat_match:{match_id}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    # Fetch shots + rosters via AJAX API
    api_data = _understat_api(f"/getMatchData/{match_id}", ttl=300)
    shots = (
        api_data.get("shots", {"h": [], "a": []}) if api_data else {"h": [], "a": []}
    )
    rosters = (
        api_data.get("rosters", {"h": {}, "a": {}}) if api_data else {"h": {}, "a": {}}
    )
    # Fetch match_info from HTML page (still embedded as JSON.parse)
    match_info = None
    html = _understat_html(f"https://understat.com/match/{match_id}")
    if html:
        match_info = _extract_understat_var(html, "match_info")
    data = {
        "shots": shots,
        "rosters": rosters,
        "match_info": match_info or {},
    }
    is_finished = match_info.get("isResult", False) if match_info else False
    _cache_set(cache_key, data, ttl=86400 if is_finished else 300)
    return data


# ============================================================
# ID Resolvers
# ============================================================


def _resolve_competition(competition_id):
    if not competition_id:
        return None, None
    cid = str(competition_id)
    if cid.startswith("urn:machina:competition:"):
        slug = cid.replace("urn:machina:competition:", "")
        return LEAGUES.get(slug), slug
    if cid in LEAGUES:
        return LEAGUES[cid], cid
    for slug, league in LEAGUES.items():
        if league.get("espn") == cid:
            return league, slug
    return None, cid


def _resolve_season(season_id):
    if not season_id:
        return None, None, None
    sid = str(season_id)
    if sid.startswith("urn:machina:season:"):
        sid = sid.replace("urn:machina:season:", "")
    parts = sid.rsplit("-", 1)
    if len(parts) == 2 and parts[1].isdigit():
        slug = parts[0]
        year = int(parts[1])
        league = LEAGUES.get(slug)
        if league:
            return league, slug, year
    for slug, league in LEAGUES.items():
        if sid.startswith(slug):
            remainder = sid[len(slug) :].lstrip("-")
            if remainder.isdigit():
                return league, slug, int(remainder)
    return None, sid, None


def _resolve_team_id(team_id, *, params=None):
    """Resolve a `team_id` param to an ESPN numeric id.

    Strict callers pass an already-resolved numeric id (or the
    `urn:machina:team:<id>` form). The Factory agent path however
    frequently passes a team NAME ("Barcelona", "Lakers", "FC
    Barcelona") because that's what the user typed in the headline
    and the agent hard-codes it into the workflow call without
    doing a `search_team` lookup first. Without resolution, the
    downstream ESPN call fails with `Missing team_id` silently and
    the deployed frontend shows blank cells.

    To unblock the common case without forcing every caller to
    chain a search, we accept a non-numeric `team_id` and do an
    internal `search_team` against the same `competition_id` /
    `league_slug` the caller already passed (if any). The first
    match wins. Costs one extra HTTP roundtrip but only on the
    "name was passed" path — numeric ids short-circuit.
    """
    if not team_id:
        return None
    tid = str(team_id).strip()
    if not tid:
        return None
    if tid.startswith("urn:machina:team:"):
        tid = tid.replace("urn:machina:team:", "")
    # Strict numeric id → ESPN team id. Return as-is.
    if tid.isdigit():
        return tid
    # Best-effort name-based resolution. Pulled in lazily to avoid
    # a forward-reference dance — search_team is defined later in
    # this module but in scope by call time.
    try:
        search_params = {"query": tid}
        if params:
            comp = (
                params.get("competition_id")
                or params.get("league_slug")
                or (params.get("command_attribute") or {}).get("competition_id")
                or (params.get("command_attribute") or {}).get("league_slug")
            )
            # An unknown competition would find no team at all.
            if _resolve_competition(comp)[0]:
                search_params["competition_id"] = comp
        results = search_team({"params": search_params})  # noqa: F821
        if isinstance(results, dict):
            matches = results.get("results") or []
            if matches:
                team_obj = matches[0].get("team") or {}
                resolved = team_obj.get("id") or team_obj.get("team_id")
                if resolved:
                    return str(resolved)
    except Exception:  # noqa: BLE001
        # Search itself failed — fall through and return the raw
        # name. Caller's ESPN request will fail and return a
        # consistent "no events" payload, which is still better
        # than crashing on an unrelated exception.
        pass
    return tid


def _resolve_event_id(event_id):
    if not event_id:
        return None
    eid = str(event_id)
    if eid.startswith("urn:machina:event:"):
        eid = eid.replace("urn:machina:event:", "")
    if eid.startswith("urn:machina:sport_event:"):
        eid = eid.replace("urn:machina:sport_event:", "")
    return eid


def _resolve_player_id(player_id):
    if not player_id:
        return None
    pid = str(player_id)
    if pid.startswith("urn:machina:player:"):
        pid = pid.replace("urn:machina:player:", "")
    return pid


# ============================================================
# Helpers
# ============================================================


def _slugify(name):
    return name.lower().replace(" ", "-").replace(".", "").replace("'", "")


# ============================================================
# ESPN Summary Normalizers
# ============================================================


def _espn_home_away_map(summary):
    """Build team_id → homeAway mapping from ESPN summary header."""
    header = summary.get("header", {})
    comps = header.get("competitions", [{}])
    competitors = comps[0].get("competitors", []) if comps else []
    return {c.get("id", ""): c.get("homeAway", "") for c in competitors}


def _espn_league_code(league_slug):
    """Return ESPN's league code for a sports-skills slug; pass ESPN codes through."""
    if not league_slug:
        return "eng.1"
    league = LEAGUES.get(str(league_slug))
    if league and league.get("espn"):
        return league["espn"]
    return str(league_slug)


def _map_espn_event_type(text):
    """Map ESPN event type text to normalized type."""
    t = text.lower()
    if "own goal" in t:
        return "own_goal"
    if "penalty" in t and ("goal" in t or "scored" in t):
        return "penalty_goal"
    if "penalty" in t and ("miss" in t or "saved" in t):
        return "penalty_missed"
    if "goal" in t:
        return "goal"
    if "yellow" in t and "red" in t:
        return "yellow_red_card"
    if "red" in t:
        return "red_card"
    if "yellow" in t:
        return "yellow_card"
    if "substitution" in t:
        return "substitution"
    return t or "unknown"


def _normalize_espn_summary_statistics(summary):
    """Extract team statistics from ESPN summary boxscore."""
    ha_map = _espn_home_away_map(summary)
    teams = []
    # ESPN sends a stub ``boxscore: {"teams": [...]}`` for soccer even pre-game,
    # but coerce a possible null defensively so ``.get`` can't raise on None.
    boxscore = summary.get("boxscore") or {}
    for team_data in boxscore.get("teams", []):
        team = team_data.get("team", {})
        team_id = team.get("id", "")
        stats_raw = team_data.get("statistics", [])
        # A present stat can carry ``displayValue: null``; normalise it to "0" so the
        # derived fields below never see ``None``.
        sd = {}
        for s in stats_raw:
            value = s.get("displayValue", "0")
            sd[s.get("name", "")] = "0" if value is None else value

        def pick(*names, default="0"):
            # ESPN's soccer boxscore uses ``totalShots``/``accuratePasses``/``totalTackles``/
            # ``blockedShots`` in every league we have seen; the older aliases are kept in
            # case a feed still emits them.
            for name in names:
                if name in sd:
                    return sd[name]
            return default

        def to_int(value):
            try:
                return int(float(str(value)))
            except (TypeError, ValueError):
                return None

        shots_total = pick("totalShots", "shotsTotal")
        shots_on_target = pick("shotsOnTarget")
        shots_blocked = pick("blockedShots", "shotsBlocked")
        shots_off_target = pick("shotsOffTarget", default=None)
        if shots_off_target is None:
            # ESPN's ``totalShots`` counts on-target + blocked + off-target attempts, so the
            # off-target remainder must subtract both (eng.1 event 740629: 16 total, 4 on
            # target, 5 blocked -> 7 off target).
            total = to_int(shots_total)
            if total is None:
                shots_off_target = "0"
            else:
                shots_off_target = str(max(0, total - (to_int(shots_on_target) or 0) - (to_int(shots_blocked) or 0)))
        teams.append(
            {
                "team": {
                    "id": team_id,
                    "name": team.get("displayName", ""),
                    "abbreviation": team.get("abbreviation", ""),
                },
                "qualifier": ha_map.get(team_id, ""),
                "statistics": {
                    "ball_possession": pick("possessionPct"),
                    "shots_total": shots_total,
                    "shots_on_target": shots_on_target,
                    "shots_off_target": shots_off_target,
                    "shots_blocked": shots_blocked,
                    "shot_pct": pick("shotPct"),
                    "corner_kicks": pick("wonCorners"),
                    "free_kicks": "0",
                    "fouls": pick("foulsCommitted"),
                    "offsides": pick("offsides"),
                    "yellow_cards": pick("yellowCards"),
                    "red_cards": pick("redCards"),
                    "passes_total": pick("totalPasses"),
                    "passes_accurate": pick("accuratePasses", "completedPasses"),
                    "pass_pct": pick("passPct"),
                    "long_balls_total": pick("totalLongBalls"),
                    "long_balls_accurate": pick("accurateLongBalls"),
                    "crosses": pick("totalCrosses"),
                    "crosses_accurate": pick("accurateCrosses"),
                    "tackles": pick("totalTackles", "tackles"),
                    "tackles_effective": pick("effectiveTackles"),
                    "tackle_pct": pick("tacklePct"),
                    "interceptions": pick("interceptions"),
                    "clearances": pick("totalClearance"),
                    "clearances_effective": pick("effectiveClearance"),
                    "penalty_kick_shots": pick("penaltyKickShots"),
                    "penalty_kick_goals": pick("penaltyKickGoals"),
                    "goalkeeper_saves": pick("saves"),
                },
            }
        )
    return teams


def _normalize_espn_summary_timeline(summary):
    """Extract timeline events from ESPN summary."""
    timeline = []
    events = summary.get("keyEvents", [])
    if not events:
        header = summary.get("header", {})
        comps = header.get("competitions", [{}])
        events = comps[0].get("details", []) if comps else []
    for ev in events:
        type_obj = ev.get("type", {})
        type_text = (
            type_obj.get("text", "") if isinstance(type_obj, dict) else str(type_obj)
        )
        mapped_type = _map_espn_event_type(type_text)
        clock = ev.get("clock", {})
        minute_raw = clock.get("displayValue", "0'").replace("'", "").replace("+", " ")
        try:
            minute = int(minute_raw.split()[0]) if minute_raw.strip() else 0
        except ValueError:
            minute = 0
        # Stoppage time: ESPN's "45'+3'" keeps 45 as minute and 3 as added_time.
        try:
            parts = minute_raw.split()
            added_time = int(parts[1]) if len(parts) > 1 else 0
        except ValueError:
            added_time = 0
        team_data = ev.get("team", {})
        athletes = ev.get("athletesInvolved") or []
        if not athletes:
            # Fallback: ESPN uses participants[].athlete for some leagues
            participants = ev.get("participants") or []
            athletes = [
                p.get("athlete") or {} for p in participants if p.get("athlete")
            ]
        entry = {
            "id": str(ev.get("id", ev.get("sequenceNumber", ""))),
            "type": mapped_type,
            "minute": minute,
            "added_time": added_time,
            "period": _as_dict(ev.get("period")).get("number", ""),
            "datetime": ev.get("wallclock") or "",
            "team": {
                "id": team_data.get("id", ""),
                "name": team_data.get("displayName", team_data.get("name", "")),
            }
            if team_data
            else None,
            "player": {
                "id": athletes[0].get("id", "") if athletes else "",
                "name": athletes[0].get("displayName", "") if athletes else "",
            }
            if athletes
            else None,
        }
        if mapped_type == "goal":
            finish = type_text.partition(" - ")[2]
            if finish:
                entry["finish"] = finish
            # Preserve provider coordinates, not inferred metres or tracking.
            x, y = ev.get("fieldPositionX"), ev.get("fieldPositionY")
            if all(type(v) in (int, float) and 0 <= v <= 1 for v in (x, y)) and (x or y):
                entry["field_position"] = {"x": x, "y": y}
            # A second participant alone does not establish an assist.
            credit = str(ev.get("text") or "").partition("Assisted by ")[2]
            for athlete in athletes[1:]:
                name = athlete.get("displayName")
                if not isinstance(name, str) or not name:
                    continue
                if credit == name or credit.startswith((name + " with ", name + ".")):
                    entry["assist"] = {"id": athlete.get("id", ""), "name": name}
                    break
        if mapped_type == "substitution" and len(athletes) > 1:
            entry["player_in"] = {
                "id": athletes[0].get("id", ""),
                "name": athletes[0].get("displayName", ""),
            }
            entry["player_out"] = {
                "id": athletes[1].get("id", ""),
                "name": athletes[1].get("displayName", ""),
            }
        timeline.append(entry)
    timeline.sort(key=lambda e: e["minute"])
    return timeline


def _normalize_espn_summary_lineups(summary):
    """Extract lineup/formation data from ESPN summary."""
    ha_map = _espn_home_away_map(summary)
    formations = {}
    # Coerce a possible null boxscore defensively (see _normalize_espn_summary_statistics).
    boxscore = summary.get("boxscore") or {}
    for f in boxscore.get("form") or []:
        tid = f.get("team", {}).get("id", "")
        formations[tid] = f.get("formationSummary", "")
    lineups = []
    for roster in summary.get("rosters", []):
        team = roster.get("team", {})
        team_id = team.get("id", "")
        starting, bench = [], []
        for p in roster.get("roster", []):
            athlete = p.get("athlete", {})
            pos = p.get("position", {})
            jersey = p.get("jersey", "")
            info = {
                "id": athlete.get("id", ""),
                "name": athlete.get("displayName", ""),
                "position": pos.get("name", ""),
                "shirt_number": int(jersey) if jersey and jersey.isdigit() else None,
            }
            (starting if p.get("starter") else bench).append(info)
        if starting or bench:
            lineups.append(
                {
                    "team": {
                        "id": team_id,
                        "name": team.get("displayName", ""),
                        "abbreviation": team.get("abbreviation", ""),
                    },
                    "qualifier": ha_map.get(team_id, ""),
                    # ESPN now leaves boxscore.form empty and sends the formation on the roster.
                    "formation": formations.get(team_id, "") or roster.get("formation", ""),
                    "starting": starting,
                    "bench": bench,
                }
            )
    return lineups


def _substitution_minute(roster_entry):
    """Minute of the player's substitution, e.g. 60 from "60'" or 90 from "90'+2'".

    ESPN leaves subMinute unset and puts the clock on the substitution play.
    Plays whose clock is missing, null or unreadable are skipped, and the first
    readable substitution clock in ESPN's play order wins. A player who was both
    subbed in and subbed out therefore gets the minute of the earlier listed
    substitution (normally the entry); the later one is not reported here.
    Stoppage time is dropped: "90'+2'" gives 90.
    """
    for play in roster_entry.get("plays") or []:
        play = _as_dict(play)
        if not play.get("substitution"):
            continue
        clock = _as_dict(play.get("clock")).get("displayValue")
        if not isinstance(clock, str):
            continue
        minute = clock.split("'")[0].strip()
        if minute.isdigit():
            return int(minute)
    return None


def _normalize_espn_summary_players(summary):
    """Extract player-level statistics from ESPN summary rosters."""
    ha_map = _espn_home_away_map(summary)
    teams = []
    for roster in summary.get("rosters", []):
        team = roster.get("team", {})
        team_id = team.get("id", "")
        players = []
        for p in roster.get("roster", []):
            athlete = p.get("athlete", {})
            pos = p.get("position", {})
            stats = p.get("stats", [])
            jersey = p.get("jersey", "")
            stat_dict = {}
            for s in stats:
                stat_dict[s.get("name", "")] = s.get(
                    "value", s.get("displayValue", "0")
                )
            # An explicit subMinute (including 0) wins; missing, null or blank
            # falls back to the substitution play's clock.
            sub_minute = p.get("subMinute")
            if sub_minute is None or (isinstance(sub_minute, str) and not sub_minute.strip()):
                sub_minute = _substitution_minute(p)
            players.append(
                {
                    "id": athlete.get("id", ""),
                    "name": athlete.get("displayName", ""),
                    "short_name": athlete.get("shortName", ""),
                    "position": pos.get("name", ""),
                    "position_abbreviation": pos.get("abbreviation", ""),
                    "shirt_number": jersey,
                    "starter": p.get("starter", False),
                    "subbed_in": p.get("subbedIn", False),
                    "subbed_out": p.get("subbedOut", False),
                    "sub_minute": sub_minute,
                    "statistics": stat_dict,
                }
            )
        if players:
            teams.append(
                {
                    "team": {
                        "id": team_id,
                        "name": team.get("displayName", ""),
                        "abbreviation": team.get("abbreviation", ""),
                    },
                    "qualifier": ha_map.get(team_id, ""),
                    "players": players,
                }
            )
    return teams


# ============================================================
# Understat Normalizers
# ============================================================


def _normalize_understat_xg(shots_data, match_info_data):
    """Normalize Understat shot-level xG data."""
    home_shots = shots_data.get("h", [])
    away_shots = shots_data.get("a", [])
    home_xg = sum(float(s.get("xG", 0)) for s in home_shots)
    away_xg = sum(float(s.get("xG", 0)) for s in away_shots)
    # Fallback to match_info xG totals when no shot-level data
    if not home_shots and not away_shots and match_info_data:
        home_xg = float(match_info_data.get("h_xg", 0))
        away_xg = float(match_info_data.get("a_xg", 0))
    teams = []
    if match_info_data:
        # match_info uses flat keys: team_h/team_a for names, h/a for team IDs
        for side, qualifier in [("h", "home"), ("a", "away")]:
            teams.append(
                {
                    "team": {
                        "id": str(match_info_data.get(side, "")),
                        "name": match_info_data.get(f"team_{side}", ""),
                    },
                    "qualifier": qualifier,
                    "xg": round(home_xg if side == "h" else away_xg, 3),
                }
            )
    shots = []
    for shot in sorted(home_shots + away_shots, key=lambda s: int(s.get("minute", 0))):
        shots.append(
            {
                "id": shot.get("id", ""),
                "minute": int(shot.get("minute", 0)),
                "result": shot.get("result", ""),
                "xg": round(float(shot.get("xG", 0)), 4),
                "player": {
                    "id": shot.get("player_id", ""),
                    "name": shot.get("player", ""),
                },
                "assist": shot.get("player_assisted", ""),
                "situation": shot.get("situation", ""),
                "shot_type": shot.get("shotType", ""),
                "last_action": shot.get("lastAction", ""),
                "coordinates": {
                    "x": float(shot.get("X", 0)),
                    "y": float(shot.get("Y", 0)),
                },
                "qualifier": "home" if shot.get("h_a") == "h" else "away",
            }
        )
    return {"teams": teams, "shots": shots}


def _normalize_understat_players(rosters_data, match_info_data):
    """Normalize Understat player-level xG data."""
    teams = []
    for side, qualifier in [("h", "home"), ("a", "away")]:
        # match_info uses flat keys: h/a for team IDs, team_h/team_a for names
        team_id = str(match_info_data.get(side, "")) if match_info_data else ""
        team_name = match_info_data.get(f"team_{side}", "") if match_info_data else ""
        roster = rosters_data.get(side, {})
        players = []
        for pid, p in roster.items():
            players.append(
                {
                    "id": p.get("player_id", pid),
                    "name": p.get("player", ""),
                    "position_order": int(p.get("positionOrder", 99)),
                    "minutes": int(p.get("time", 0)),
                    "goals": int(p.get("goals", 0)),
                    "own_goals": int(p.get("own_goals", 0)),
                    "assists": int(p.get("assists", 0)),
                    "shots": int(p.get("shots", 0)),
                    "key_passes": int(p.get("key_passes", 0)),
                    "xg": round(float(p.get("xG", 0)), 3),
                    "xa": round(float(p.get("xA", 0)), 3),
                    "xg_chain": round(float(p.get("xGChain", 0)), 3),
                    "xg_buildup": round(float(p.get("xGBuildup", 0)), 3),
                    "yellow_card": int(p.get("yellow_card", 0)),
                    "red_card": int(p.get("red_card", 0)),
                }
            )
        players.sort(key=lambda x: x["position_order"])
        if players:
            teams.append(
                {
                    "team": {
                        "id": team_id,
                        "name": team_name,
                    },
                    "qualifier": qualifier,
                    "players": players,
                }
            )
    return teams


# ============================================================
# ESPN Event & Standings Normalizers
# ============================================================


def _parse_espn_score(score):
    """Parse ESPN score (can be string, int, or $ref dict)."""
    if isinstance(score, dict):
        return int(float(score.get("value", score.get("displayValue", 0))))
    try:
        return int(score) if score is not None else 0
    except (ValueError, TypeError):
        return 0


def _espn_shootout(home, away):
    """Penalty shootout goals for each side, or None when there was no shootout."""
    goals = {}
    for side, row in (("home", home), ("away", away)):
        value = row.get("shootoutScore", _as_dict(row.get("score")).get("shootoutScore"))
        if value is None:
            return None
        goals[side] = int(value)
    return goals


def _espn_round_name(espn_event, comp):
    """The round a match belongs to, such as "Final" or "Group H"; "" for a league match."""
    if week := _as_dict(espn_event.get("week")).get("text"):
        return week
    # "FIFA World Cup, Final" on a day's matches; team schedules have it as the season type.
    _, _, name = (comp.get("altGameNote") or "").partition(",")
    season_type = _as_dict(espn_event.get("seasonType")).get("name") or ""
    return name.strip() or ("" if season_type[:4].isdigit() else season_type)


def _normalize_espn_event(espn_event, league_slug=""):
    """Normalize ESPN scoreboard event to Machina event format."""
    comp = espn_event.get("competitions", [{}])[0]
    competitors = comp.get("competitors", [])
    home = next((c for c in competitors if c.get("homeAway") == "home"), {})
    away = next((c for c in competitors if c.get("homeAway") == "away"), {})
    status_type = comp.get("status", {}).get("type", {}).get("name", "")
    season = espn_event.get("season", {})
    season_year = str(season.get("year", ""))
    hs = _parse_espn_score(home.get("score"))
    as_ = _parse_espn_score(away.get("score"))
    venue = comp.get("venue", {})
    shootout = _espn_shootout(home, away)
    # On the teams too: a reader who takes the teams and the score only would report a draw.
    decided = {side: {"shootout_score": n} for side, n in (shootout or {}).items()}
    # A shootout still being taken has no winner, even with one side ahead.
    if shootout and ESPN_STATUS_MAP.get(status_type) == "closed" and shootout["home"] != shootout["away"]:
        best = max(shootout.values())
        for side, n in shootout.items():
            decided[side]["winner"] = n == best
    decided = decided or {"home": {}, "away": {}}
    return {
        "id": str(espn_event.get("id", "")),
        "status": ESPN_STATUS_MAP.get(status_type, "not_started"),
        "start_time": comp.get("date", espn_event.get("date", "")),
        "matchday": None,
        "round": "",
        "round_name": _espn_round_name(espn_event, comp),
        "competition": {
            "id": league_slug,
            "name": LEAGUES.get(league_slug, {}).get("name", ""),
        },
        "season": {
            "id": f"{league_slug}-{season_year}" if season_year else "",
            "name": season_year,
            "year": season_year,
        },
        "venue": {
            "id": str(venue.get("id", "")),
            "name": venue.get("fullName", ""),
            "city": venue.get("address", {}).get("city", ""),
            "country": venue.get("address", {}).get("country", ""),
        },
        "competitors": [
            {
                "team": {
                    "id": str(home.get("team", {}).get("id", "")),
                    "name": home.get("team", {}).get("displayName", ""),
                    "short_name": home.get("team", {}).get("shortDisplayName", ""),
                    "abbreviation": home.get("team", {}).get("abbreviation", ""),
                },
                "qualifier": "home",
                "score": hs,
                **decided["home"],
            },
            {
                "team": {
                    "id": str(away.get("team", {}).get("id", "")),
                    "name": away.get("team", {}).get("displayName", ""),
                    "short_name": away.get("team", {}).get("shortDisplayName", ""),
                    "abbreviation": away.get("team", {}).get("abbreviation", ""),
                },
                "qualifier": "away",
                "score": as_,
                **decided["away"],
            },
        ],
        "scores": {
            "home": hs,
            "away": as_,
        },
        # Level after extra time: ``scores`` alone would read as a draw.
        **({"shootout": shootout} if shootout else {}),
        "odds": normalize_odds(comp.get("odds", [])),
        "referees": [],
    }


def _normalize_espn_standings(espn_data, league_slug=""):
    """Normalize ESPN standings response to Machina format."""
    groups = []
    for child in espn_data.get("children", []):
        standings = child.get("standings", {})
        entries = []
        for entry in standings.get("entries", []):
            team = entry.get("team", {})
            sd = {s.get("name", ""): s.get("value", 0) for s in entry.get("stats", [])}
            entries.append(
                {
                    "position": int(sd.get("rank", 0)),
                    "team": {
                        "id": str(team.get("id", "")),
                        "name": team.get("displayName", ""),
                        "short_name": team.get("shortDisplayName", ""),
                        "abbreviation": team.get("abbreviation", ""),
                        "crest": team.get("logos", [{}])[0].get("href", "")
                        if team.get("logos")
                        else "",
                    },
                    "played": int(sd.get("gamesPlayed", 0)),
                    "won": int(sd.get("wins", 0)),
                    "drawn": int(sd.get("ties", 0)),
                    "lost": int(sd.get("losses", 0)),
                    "goals_for": int(sd.get("pointsFor", 0)),
                    "goals_against": int(sd.get("pointsAgainst", 0)),
                    "goal_difference": int(sd.get("pointDifferential", 0)),
                    "points": int(sd.get("points", 0)),
                    "form": "",
                }
            )
        groups.append(
            {
                "name": child.get("name", "TOTAL"),
                "type": "TOTAL",
                "entries": entries,
            }
        )
    return groups


def _parse_espn_roster(espn_league, team_id):
    """Fetch and parse roster from ESPN ``/teams/{id}/roster`` endpoint.

    Returns a list of player dicts with ``espn_athlete_id``.  Falls back to
    an empty list on any failure so callers never break.
    """
    data = _espn_request(espn_league, f"teams/{team_id}/roster", max_retries=0)
    if not data or data.get("error"):
        return []
    athletes = data.get("athletes", [])
    players = []
    for ath in athletes:
        # Flat format: each element is an athlete dict
        if isinstance(ath, dict) and ath.get("id"):
            pos = ath.get("position", {})
            players.append(
                {
                    "id": str(ath.get("id", "")),
                    "name": ath.get("displayName", ath.get("fullName", "")),
                    "position": pos.get("abbreviation", pos.get("name", ""))
                    if isinstance(pos, dict)
                    else str(pos),
                    "shirt_number": ath.get("jersey", ""),
                    "age": ath.get("age"),
                    "nationality": ath.get("citizenship", ""),
                    "espn_athlete_id": str(ath.get("id", "")),
                }
            )
    return players


def _normalize_espn_team(espn_team):
    """Normalize ESPN team object to Machina format."""
    return {
        "id": str(espn_team.get("id", "")),
        "name": espn_team.get("displayName", ""),
        "short_name": espn_team.get("shortDisplayName", ""),
        "abbreviation": espn_team.get("abbreviation", ""),
        "crest": espn_team.get("logos", [{}])[0].get("href", "")
        if espn_team.get("logos")
        else "",
        "country": "",
        "country_code": "",
        "venue": "",
        "founded": None,
        "colors": "",
        "website": "",
    }


# ============================================================
# Match Context (ESPN-based, for cross-source resolution)
# ============================================================


def _get_match_context(espn_league, espn_event_id, summary=None):
    """Build match context from ESPN for cross-source resolution (no fd needed)."""
    if not summary:
        summary = _espn_summary(espn_league, espn_event_id)
    if not summary:
        return None
    header = summary.get("header", {})
    comps = header.get("competitions", [{}])
    comp = comps[0] if comps else {}
    competitors = comp.get("competitors", [])
    home = next((c for c in competitors if c.get("homeAway") == "home"), {})
    away = next((c for c in competitors if c.get("homeAway") == "away"), {})
    slug = ESPN_TO_SLUG.get(espn_league, "")
    league_info = LEAGUES.get(slug, {})
    return {
        "slug": slug,
        "espn_league": espn_league,
        "understat_league": league_info.get("understat"),
        "date": comp.get("date", "")[:10],
        "home_team": home.get("team", {}).get("displayName", ""),
        "away_team": away.get("team", {}).get("displayName", ""),
        "season_year": str(header.get("season", {}).get("year", "")),
    }


# ============================================================
# FPL Helpers (Fantasy Premier League API)
# ============================================================

_FPL_POSITION_MAP = {1: "Goalkeeper", 2: "Defender", 3: "Midfielder", 4: "Forward"}
_FPL_STATUS_MAP = {
    "a": "available",
    "d": "doubtful",
    "i": "injured",
    "s": "suspended",
    "u": "unavailable",
    "n": "not_in_squad",
}


def _map_fpl_position(element_type):
    return _FPL_POSITION_MAP.get(element_type, "Unknown")


def _map_fpl_injury_status(fpl_status):
    return _FPL_STATUS_MAP.get(fpl_status, fpl_status)


def _get_fpl_bootstrap():
    """Fetch FPL bootstrap-static (all players/teams/gameweeks). Cached 15min."""
    return _fpl_request("/bootstrap-static/", ttl=900)


def _build_fpl_team_map(bootstrap):
    """Build {team_id: team_data} from FPL bootstrap teams array."""
    if not bootstrap:
        return {}
    return {t["id"]: t for t in bootstrap.get("teams", [])}


def _normalize_fpl_player_enrichment(fpl_player):
    """Extract enrichment fields from FPL player data."""
    return {
        "fpl_id": fpl_player.get("id"),
        "code": fpl_player.get("code"),
        "web_name": fpl_player.get("web_name", ""),
        "status": _map_fpl_injury_status(fpl_player.get("status", "a")),
        "news": fpl_player.get("news", ""),
        "chance_of_playing_this_round": fpl_player.get("chance_of_playing_this_round"),
        "chance_of_playing_next_round": fpl_player.get("chance_of_playing_next_round"),
        "form": fpl_player.get("form", "0.0"),
        "now_cost": fpl_player.get("now_cost"),
        "selected_by_percent": fpl_player.get("selected_by_percent", "0.0"),
        "total_points": fpl_player.get("total_points", 0),
        "points_per_game": fpl_player.get("points_per_game", "0.0"),
        "expected_goals": fpl_player.get("expected_goals", "0.00"),
        "expected_assists": fpl_player.get("expected_assists", "0.00"),
        "expected_goal_involvements": fpl_player.get(
            "expected_goal_involvements", "0.00"
        ),
        "expected_goals_conceded": fpl_player.get("expected_goals_conceded", "0.00"),
        "ict_index": fpl_player.get("ict_index", "0.0"),
        "influence": fpl_player.get("influence", "0.0"),
        "creativity": fpl_player.get("creativity", "0.0"),
        "threat": fpl_player.get("threat", "0.0"),
        "minutes": fpl_player.get("minutes", 0),
        "goals_scored": fpl_player.get("goals_scored", 0),
        "assists": fpl_player.get("assists", 0),
        "clean_sheets": fpl_player.get("clean_sheets", 0),
        "penalties_order": fpl_player.get("penalties_order"),
        "corners_and_indirect_freekicks_order": fpl_player.get(
            "corners_and_indirect_freekicks_order"
        ),
        "direct_freekicks_order": fpl_player.get("direct_freekicks_order"),
    }


def _normalize_fpl_player_as_profile(fpl_player, team_map=None):
    """Convert FPL player to Machina player profile format."""
    if team_map is None:
        bootstrap = _get_fpl_bootstrap()
        team_map = _build_fpl_team_map(bootstrap) if bootstrap else {}
    team = team_map.get(fpl_player.get("team"), {})
    return {
        "id": str(fpl_player.get("code", fpl_player.get("id", ""))),
        "name": f"{fpl_player.get('first_name', '')} {fpl_player.get('second_name', '')}".strip(),
        "first_name": fpl_player.get("first_name", ""),
        "last_name": fpl_player.get("second_name", ""),
        "date_of_birth": "",
        "nationality": "",
        "position": _map_fpl_position(fpl_player.get("element_type")),
        "shirt_number": fpl_player.get("squad_number"),
        "team": {
            "id": str(team.get("code", team.get("id", ""))),
            "name": team.get("name", ""),
        },
    }


def _enrich_team_players_fpl(players):
    """Enrich player list with FPL data (in-place). Matches by name."""
    bootstrap = _get_fpl_bootstrap()
    if not bootstrap:
        return
    fpl_by_name = {}
    for p in bootstrap.get("elements", []):
        full_name = f"{p.get('first_name', '')} {p.get('second_name', '')}".strip()
        web_name = p.get("web_name", "")
        if full_name:
            fpl_by_name[full_name.lower()] = p
        if web_name:
            fpl_by_name[web_name.lower()] = p
    for player in players:
        pname = player.get("name", "").lower()
        fpl_p = fpl_by_name.get(pname)
        if not fpl_p:
            for fname, fp in fpl_by_name.items():
                if _teams_match(pname, fname):
                    fpl_p = fp
                    break
        if fpl_p:
            player["fpl_data"] = _normalize_fpl_player_enrichment(fpl_p)


def _build_missing_players_from_fpl(bootstrap, season_id):
    """Build missing players list from FPL bootstrap data grouped by team."""
    team_map = _build_fpl_team_map(bootstrap)
    missing_by_team = {}
    for player in bootstrap.get("elements", []):
        status = player.get("status", "a")
        if status in ("d", "i", "s", "u", "n"):
            team_id = player.get("team")
            team_info = team_map.get(team_id, {})
            team_name = team_info.get("name", "Unknown")
            if team_name not in missing_by_team:
                missing_by_team[team_name] = {
                    "team": {
                        "id": str(team_info.get("code", team_id)),
                        "name": team_name,
                        "short_name": team_info.get("short_name", ""),
                    },
                    "players": [],
                }
            missing_by_team[team_name]["players"].append(
                {
                    "id": str(player.get("code", player.get("id", ""))),
                    "name": f"{player.get('first_name', '')} {player.get('second_name', '')}".strip(),
                    "web_name": player.get("web_name", ""),
                    "position": _map_fpl_position(player.get("element_type")),
                    "status": _map_fpl_injury_status(status),
                    "news": player.get("news", ""),
                    "chance_of_playing_this_round": player.get(
                        "chance_of_playing_this_round"
                    ),
                    "chance_of_playing_next_round": player.get(
                        "chance_of_playing_next_round"
                    ),
                    "news_added": player.get("news_added", ""),
                }
            )
    teams = sorted(missing_by_team.values(), key=lambda t: t["team"]["name"])
    return {"season_id": season_id, "teams": teams}


def _fpl_season_year(bootstrap):
    """Start year of the season FPL's bootstrap describes (GW1 deadline), or None."""
    events = (bootstrap or {}).get("events") or []
    deadline = str((events[0] or {}).get("deadline_time") or "") if events else ""
    return int(deadline[:4]) if deadline[:4].isdigit() else None


def _build_leaders_from_fpl(bootstrap):
    """Build top scorers list from FPL bootstrap (sorted by goals desc)."""
    team_map = _build_fpl_team_map(bootstrap)
    scorers = []
    for p in bootstrap.get("elements", []):
        goals = p.get("goals_scored", 0)
        if goals > 0:
            team = team_map.get(p.get("team"), {})
            scorers.append(
                {
                    "player": {
                        "id": str(p.get("code", p.get("id", ""))),
                        "name": f"{p.get('first_name', '')} {p.get('second_name', '')}".strip(),
                        "first_name": p.get("first_name", ""),
                        "last_name": p.get("second_name", ""),
                        "nationality": "",
                        "position": _map_fpl_position(p.get("element_type")),
                        "date_of_birth": "",
                    },
                    "team": {
                        "id": str(team.get("code", team.get("id", ""))),
                        "name": team.get("name", ""),
                        "short_name": team.get("short_name", ""),
                        "abbreviation": team.get("short_name", ""),
                        "crest": "",
                    },
                    "goals": goals,
                    "assists": p.get("assists", 0),
                    "penalties": 0,
                    "played_matches": p.get("starts", 0),
                }
            )
    scorers.sort(key=lambda s: (-s["goals"], -s["assists"]))
    return scorers[:30]


def _build_leaders_from_espn(data, stat_name):
    """One ESPN season leaderboard ("goalsLeaders" or "assistsLeaders"), in ESPN's order."""
    for stat in data.get("stats") or []:
        if stat.get("name") != stat_name:
            continue
        leaders = []
        for entry in stat.get("leaders") or []:
            athlete = entry.get("athlete") or {}
            team = athlete.get("team") or {}
            totals = {s.get("name"): s.get("value") for s in athlete.get("statistics") or []}
            leaders.append(
                {
                    "player": {"id": str(athlete.get("id", "")), "name": athlete.get("displayName", "")},
                    "team": {
                        "id": str(team.get("id", "")),
                        "name": team.get("displayName", ""),
                        "abbreviation": team.get("abbreviation", ""),
                    },
                    "goals": int(totals.get("totalGoals") or 0),
                    "assists": int(totals.get("goalAssists") or 0),
                    "played_matches": int(totals.get("appearances") or 0),
                }
            )
        return leaders
    return []


# ============================================================
# Transfermarkt Helpers (ceapi)
# ============================================================


def _tm_market_value(tm_player_id):
    """Fetch market value development for a Transfermarkt player ID. Cached 24hr."""
    if not tm_player_id:
        return None
    return _tm_request(f"/ceapi/marketValueDevelopment/graph/{tm_player_id}", ttl=86400)


def _tm_transfer_history(tm_player_id):
    """Fetch transfer history for a Transfermarkt player ID. Cached 24hr."""
    if not tm_player_id:
        return None
    return _tm_request(f"/ceapi/transferHistory/list/{tm_player_id}", ttl=86400)


def _resolve_tm_player_id(params):
    """Resolve Transfermarkt player ID from explicit params."""
    return (
        str(
            params.get("tm_player_id")
            or params.get("command_attribute", {}).get("tm_player_id", "")
        )
        or None
    )


def _normalize_tm_market_value(entry):
    """Normalize a single Transfermarkt market value data point."""
    return {
        "value": entry.get("y", 0),
        "currency": "EUR",
        "date": entry.get("datum_mw", ""),
        "formatted": entry.get("mw", ""),
        "age": entry.get("age", ""),
        "club": entry.get("verein", ""),
    }


def _normalize_tm_transfer(transfer, tm_player_id=""):
    """Normalize a Transfermarkt transfer record."""
    from_club = (
        transfer.get("from", {}) if isinstance(transfer.get("from"), dict) else {}
    )
    to_club = transfer.get("to", {}) if isinstance(transfer.get("to"), dict) else {}
    return {
        "player_tm_id": tm_player_id,
        "date": transfer.get("dateUnformatted", transfer.get("date", "")),
        "season": transfer.get("season", ""),
        "from_team": {
            "name": from_club.get("clubName", ""),
            "image": from_club.get("clubImage", from_club.get("clubEmblem-1x", "")),
        },
        "to_team": {
            "name": to_club.get("clubName", ""),
            "image": to_club.get("clubImage", to_club.get("clubEmblem-1x", "")),
        },
        "fee": transfer.get("fee", ""),
        "market_value": transfer.get("marketValue", ""),
    }


# ============================================================
# Command Functions (20 total)
# ESPN primary, openfootball fallback
# ============================================================


def get_current_season(request_data):
    """Detect current season for a competition using ESPN.

    Falls back to date-based estimation when ESPN is unavailable.
    """
    params = request_data.get("params", {})
    competition_id = params.get("competition_id") or params.get(
        "command_attribute", {}
    ).get("competition_id", "")
    league, slug = _resolve_competition(competition_id)
    if not league:
        return {"error": True, "message": f"Unknown competition: {competition_id}"}
    espn_slug = league.get("espn")
    if not espn_slug:
        return {
            "error": True,
            "message": f"No ESPN coverage for {slug}",
            UPGRADE_MARKER: "licensed_data",
        }
    season = _detect_current_season(slug, espn_slug)
    if not season:
        return {"error": True, "message": "Could not detect current season"}
    result = {
        "competition": {"id": slug, "name": league["name"]},
        "season": {
            "id": f"{slug}-{season['year']}",
            "name": season["display_name"],
            "year": str(season["year"]),
            "start_date": season["start_date"],
            "end_date": season["end_date"],
        },
        "calendar_dates": len(season.get("calendar", [])),
    }
    if season.get("estimated"):
        result["estimated"] = True
    return result


def get_competitions(request_data):
    """List available competitions.

    No request is made: detecting every league's current season took one ESPN
    request per league. get_current_season answers that for one competition.
    """
    competitions = [
        {
            "id": slug,
            "name": league["name"],
            "category": {"id": _slugify(league["country"]), "name": league["country"]},
            "type": "LEAGUE",
        }
        for slug, league in LEAGUES.items()
    ]
    return {"competitions": competitions}


def get_competition_seasons(request_data):
    """Get available seasons for a competition."""
    params = request_data.get("params", {})
    competition_id = params.get("competition_id") or params.get(
        "command_attribute", {}
    ).get("competition_id", "")
    league, slug = _resolve_competition(competition_id)
    if not league:
        return {
            "competition": {},
            "seasons": [],
            "error": True,
            "message": f"Unknown competition: {competition_id}",
        }
    comp_info = {
        "id": slug,
        "name": league["name"],
        "category": {"id": _slugify(league["country"]), "name": league["country"]},
        "type": "LEAGUE",
    }
    espn_slug = league.get("espn")
    if not espn_slug:
        return {
            "competition": comp_info,
            "seasons": [],
            "message": "No ESPN coverage for this competition",
            UPGRADE_MARKER: "licensed_data",
        }
    data = _espn_web_request(espn_slug, "standings")
    if data.get("error"):
        season = _detect_current_season(slug, espn_slug)
        if season:
            return {
                "competition": comp_info,
                "seasons": [
                    {
                        "id": f"{slug}-{season['year']}",
                        "name": season["display_name"],
                        "year": str(season["year"]),
                        "start_date": season["start_date"],
                        "end_date": season["end_date"],
                        "current_matchday": None,
                    }
                ],
            }
        return {"competition": comp_info, "seasons": []}
    seasons = []
    for s in data.get("seasons", []):
        year = str(s.get("year", ""))
        seasons.append(
            {
                "id": f"{slug}-{year}",
                "name": s.get("displayName", year),
                "year": year,
                "start_date": s.get("startDate", ""),
                "end_date": s.get("endDate", ""),
                "current_matchday": None,
            }
        )
    return {"competition": comp_info, "seasons": seasons}


# Events asked for in one scoreboard read. A full page may have been cut off.
_ESPN_SCOREBOARD_LIMIT = 1000


def _espn_scoreboard_all(espn_slug, dates):
    """Every event for ``dates`` (a year or a day), or None when the read fails or may be cut off."""
    data = _espn_request(
        espn_slug, "scoreboard", {"dates": dates, "limit": str(_ESPN_SCOREBOARD_LIMIT)}
    )
    if not isinstance(data, dict) or data.get("error") or incomplete_page(data):
        return None
    events = data["events"]
    if len(events) >= _ESPN_SCOREBOARD_LIMIT:
        return None
    if not events and not data.get("leagues"):
        # ESPN's page for a day with no games still names its league; a page without one says nothing.
        return None
    return events


def _espn_season_by_year(espn_slug, slug, year):
    """A season's matches from the two calendar years it can span, oldest first.

    Two requests instead of two per team. Empty when either year is unusable,
    including a year with no games, so the caller reads each team instead.
    """
    matches = {}
    for calendar_year in (int(year), int(year) + 1):
        events = _espn_scoreboard_all(espn_slug, str(calendar_year))
        if not events:
            return []
        for e in events:
            if e.get("id") and str((e.get("season") or {}).get("year")) == str(year):
                matches[e["id"]] = _normalize_espn_event(e, slug)
    return sorted(matches.values(), key=lambda e: e.get("start_time", ""))


@_replay_fails_closed
def get_season_schedule(request_data):
    """Get full season match schedule."""
    params = request_data.get("params", {})
    season_id = params.get("season_id") or params.get("command_attribute", {}).get(
        "season_id", ""
    )
    league, slug, year = _resolve_season(season_id)
    if not league or not year:
        return {
            "schedules": [],
            "error": True,
            "message": f"Unknown season: {season_id}",
        }
    espn_slug = league.get("espn")
    if not espn_slug:
        return {
            "schedules": [],
            "message": "No ESPN coverage for this competition",
            UPGRADE_MARKER: "licensed_data",
        }
    standings_data = _espn_web_request(espn_slug, "standings", {"season": str(year)})
    team_ids = []
    if not standings_data.get("error"):
        for child in standings_data.get("children", []):
            for entry in child.get("standings", {}).get("entries", []):
                tid = entry.get("team", {}).get("id")
                if tid:
                    team_ids.append(str(tid))
    if not team_ids:
        # No standings for this season (historical or unstarted). Try the
        # openfootball file for the requested year first — falling back to
        # today's scoreboard here would label current fixtures as the
        # requested season's schedule.
        of_data = _openfootball_fetch(slug, year)
        if of_data:
            return {
                "schedules": [
                    _normalize_openfootball_match(m, slug, year)
                    for m in of_data.get("matches", [])
                ],
                "source": "openfootball",
            }
        return {
            "schedules": [],
            "message": (
                f"No schedule found for {season_id!r} — ESPN has no standings or "
                "team list for this season and no openfootball fallback file "
                "exists (openfootball covers roughly 2010s-present for its 10 "
                "leagues)."
            ),
        }
    season_events = _espn_season_by_year(espn_slug, slug, year)
    if season_events:
        return {"schedules": season_events}
    all_events = {}
    expected_total = len(team_ids) * (len(team_ids) - 1)
    for tid in team_ids:
        data = _espn_request(espn_slug, f"teams/{tid}/schedule", {"season": str(year)})
        if not data.get("error"):
            for e in data.get("events", []):
                eid = e.get("id", "")
                if eid and eid not in all_events:
                    all_events[eid] = _normalize_espn_event(e, slug)
        if len(all_events) >= expected_total:
            break
    # Upcoming fixtures need fixture=true, which ignores `season` and answers
    # for the current season. Results were collected first, so a played match
    # is never replaced by a stale fixture copy. A fixture is kept only with
    # positive season evidence that matches: an unknown season must not leak
    # into a historical schedule.
    for tid in team_ids:
        if len(all_events) >= expected_total:
            break
        data = _espn_request(
            espn_slug, f"teams/{tid}/schedule", {"season": str(year), "fixture": "true"}
        )
        if data.get("error"):
            continue
        feed_season = (data.get("requestedSeason") or {}).get("year")
        if feed_season and str(feed_season) != str(year):
            break  # every team's fixture feed is the same other season
        for e in data.get("events", []):
            eid = e.get("id", "")
            if not eid or eid in all_events:
                continue
            seasons = [s for s in (feed_season, (e.get("season") or {}).get("year")) if s]
            if seasons and all(str(s) == str(year) for s in seasons):
                all_events[eid] = _normalize_espn_event(e, slug)
    if all_events:
        return {
            "schedules": sorted(
                all_events.values(), key=lambda e: e.get("start_time", "")
            )
        }
    # openfootball fallback
    of_events = _openfootball_get_schedule(slug, year)
    if of_events:
        return {"schedules": of_events, "source": "openfootball"}
    return {
        "schedules": [],
        "message": (
            f"No schedule found for {season_id!r} — ESPN has nothing for this "
            "season and no openfootball fallback file exists (openfootball "
            "covers roughly 2010s-present for its 10 leagues)."
        ),
    }


@_replay_fails_closed
def get_season_standings(request_data):
    """Get season standings."""
    params = request_data.get("params", {})
    season_id = params.get("season_id") or params.get("command_attribute", {}).get(
        "season_id", ""
    )
    league, slug, year = _resolve_season(season_id)
    if not league:
        return {
            "standings": [],
            "error": True,
            "message": f"Unknown season: {season_id}",
        }
    espn_slug = league.get("espn")
    if not espn_slug:
        return {
            "standings": [],
            "message": "No ESPN coverage for this competition",
            UPGRADE_MARKER: "licensed_data",
        }
    espn_params = {"season": str(year)} if year else {}
    data = _espn_web_request(espn_slug, "standings", espn_params)
    if not data.get("error"):
        standings = _normalize_espn_standings(data, slug)
        if standings:
            return {"standings": standings}
    # openfootball fallback: compute standings from results
    of_entries = _openfootball_get_standings(slug, year)
    if of_entries:
        league_name = league.get("name", "")
        return {
            "standings": [{"group": league_name, "entries": of_entries}],
            "source": "openfootball",
        }
    return {
        "standings": [],
        "message": (
            f"No standings found for {season_id!r} — ESPN has nothing for this "
            "season and no openfootball fallback file exists (openfootball "
            "covers roughly 2010s-present for its 10 leagues)."
        ),
    }


def get_season_leaders(request_data):
    """Get top scorers/leaders: FPL for the Premier League season in progress, ESPN otherwise."""
    params = request_data.get("params", {})
    season_id = params.get("season_id") or params.get("command_attribute", {}).get(
        "season_id", ""
    )
    league, slug, year = _resolve_season(season_id)
    if not league:
        return {"leaders": [], "error": True, "message": f"Unknown season: {season_id}"}
    # FPL (PL only)
    if league.get("fpl"):
        bootstrap = _get_fpl_bootstrap()
        fpl_year = _fpl_season_year(bootstrap)
        # FPL only carries the season in progress; serving it for another
        # season_id would silently answer the wrong season.
        if bootstrap and not (year and fpl_year and year != fpl_year):
            leaders = _build_leaders_from_fpl(bootstrap)
            if leaders:
                return {"leaders": leaders, "source": "fpl"}
    # Every other league and season: ESPN's season leaderboards (top 50 each).
    espn_slug = league.get("espn")
    if espn_slug:
        data = _espn_request(espn_slug, "statistics", {"season": str(year)} if year else None)
        leaders = _build_leaders_from_espn(data, "goalsLeaders")
        if leaders:
            return {
                "leaders": leaders,
                "assist_leaders": _build_leaders_from_espn(data, "assistsLeaders"),
                "source": "espn",
            }
    return {"leaders": [], "message": f"No season leaders available for {season_id}"}


@_replay_fails_closed
def get_season_teams(request_data):
    """Get teams in a season."""
    params = request_data.get("params", {})
    season_id = params.get("season_id") or params.get("command_attribute", {}).get(
        "season_id", ""
    )
    league, slug, year = _resolve_season(season_id)
    if not league:
        return {"teams": [], "error": True, "message": f"Unknown season: {season_id}"}
    espn_slug = league.get("espn")
    if not espn_slug:
        return {
            "teams": [],
            "message": "No ESPN coverage for this competition",
            UPGRADE_MARKER: "licensed_data",
        }
    data = _espn_web_request(
        espn_slug, "standings", {"season": str(year)} if year else {}
    )
    if data.get("error"):
        return {"teams": []}
    teams = []
    seen = set()
    for child in data.get("children", []):
        for entry in child.get("standings", {}).get("entries", []):
            team = entry.get("team", {})
            tid = str(team.get("id", ""))
            if tid and tid not in seen:
                seen.add(tid)
                teams.append(_normalize_espn_team(team))
    if teams:
        return {"teams": teams}
    # openfootball fallback: extract team names from match data
    of_teams = _openfootball_get_teams(slug, year)
    if of_teams:
        return {"teams": of_teams, "source": "openfootball"}
    return {"teams": []}


def _is_womens_league(espn_slug):
    """True for ESPN slugs such as eng.w.1, uefa.wchampions, fifa.wwc, fifa.wworldq.uefa and usa.nwsl.

    Not fifa.world or fifa.worldq.uefa: a women's slug has a "w" before "world".
    """
    return bool(re.search(
        r"\.w(\.|$|champions|wc|world|euro)|\.(nwsl|shebelieves)|womens|femenin", espn_slug or ""))


def _espn_team_search_items(query):
    """ESPN's team search for a name: (items, None), or (None, the reason) when it can't be read.

    The same request and reply check as ``_espn_search_teams``, which stays
    self-contained, keeping the reason a search failed.
    """
    raw, err = _http_fetch(
        "https://site.api.espn.com/apis/common/v3/search"
        f"?query={urllib.parse.quote_plus(query)}&type=team&sport=soccer&limit=10",
        headers={"User-Agent": _USER_AGENT},
        rate_limiter=_espn_rate_limiter,
        max_retries=1,
    )
    if err:
        return None, err.get("message") or "request failed"
    try:
        reply = json.loads(raw.decode())
    except (AttributeError, json.JSONDecodeError, ValueError):
        return None, "invalid JSON"
    items = reply.get("items") if isinstance(reply, dict) else None

    def well_formed(item):
        if not isinstance(item, dict) or item.get("id") in (None, ""):
            return False
        if not isinstance(item.get("displayName"), str) or not item["displayName"]:
            return False
        if not all(isinstance(item.get(k, ""), str) for k in ("abbreviation", "defaultLeagueSlug")):
            return False
        logos = item.get("logos")
        return not logos or (isinstance(logos, list) and isinstance(logos[0], dict))

    # A reply in another shape is not an empty result. Only a well-formed
    # empty list means no team matched.
    if not isinstance(items, list) or not all(map(well_formed, items)):
        return None, "a reply in an unexpected shape"
    return items, None


def _fold_team_name(name):
    """A name compared without case, accents or surrounding spaces."""
    letters = unicodedata.normalize("NFKD", name.strip().casefold()) if isinstance(name, str) else ""
    return "".join(ch for ch in letters if not unicodedata.combining(ch))


#: A youth or reserve side: "Tottenham Hotspur U21", "LAFC 2".
_YOUTH_SIDE = re.compile(r"\b(?:U-?\d\d|II|B|2)$")


#: Words that name a team's side, not the team: "Arsenal Women", "Barcelona Femení", "Willem II".
_GENDER_WORDS = frozenset({"women", "womens", "ladies", "femenino", "femenina", "femeni", "feminin", "feminine",
                           "feminines", "femminile", "frauen", "damen", "vrouwen", "wfc", "lfc", "girls"})
_SIDE_WORDS = _GENDER_WORDS | {"youth", "reserves", "jong", "b", "ii"} | {f"u{n}" for n in range(17, 24)}


def _word_list(value):
    """A name's whole words in order, folded, with "U-21" read as "u21" ("BSC Young Boys" has no "b")."""
    folded = re.sub(r"\bu[- ]?(\d\d)\b", r"u\1", _fold_team_name(value)) if isinstance(value, str) else ""
    return re.findall(r"[^\W_]+", re.sub(r"[.'’]", "", folded))


def _name_words(value):
    return set(_word_list(value))


def _side_words(value):
    """The side words in a name; a leading "B" is a club's initial ("B. Dortmund"), not a B side."""
    words = _word_list(value)
    return set(words[1:] if words[:1] == ["b"] else words) & _SIDE_WORDS


def _schedule_team(team_id, competition_id, league_slug):
    """get_team_schedule's team: (ESPN id, note), or (None, error) for a name it can't settle.

    An id passes through. A name is looked up in the named competition's team list when
    one is given, otherwise in ESPN's team search, where a club's or country's women's
    side gives way to its men's side. A shared name ("Liverpool") or a short one
    ("Tottenham") is taken when one team clearly fits, and the note says which and what
    else it can mean. A name that fits several ("Inter") is an error whose message lists
    the candidates (name, id, league), so the caller can pass an id; a search that
    failed says so rather than that no team exists.
    """
    tid = str(team_id or "").strip()
    if tid.startswith("urn:machina:team:"):
        tid = tid.replace("urn:machina:team:", "")
    if not tid or tid.isdigit():
        return tid, None
    name = tid  # what is looked up: in a women's competition, without its gender words ("PSG Women")
    scope = next((s for s in (competition_id, league_slug) if s and _resolve_competition(s)[0]), "")
    where = f" in {_resolve_competition(scope)[1]}" if scope else ""
    if scope:
        league, slug = _resolve_competition(scope)
        if _is_womens_league(league["espn"]):
            name = " ".join(w for w in tid.split() if not _name_words(w) or not _name_words(w) <= _GENDER_WORDS)
            if not name:
                return None, {"team": {}, "events": [], "error": True, "message": f"No soccer team found for '{tid}'{where}."}
        data = _espn_request(league["espn"], "teams")

        def listed(value):
            return value if isinstance(value, list) else []

        teams = [
            _as_dict(row.get("team"))
            for sport in listed(_as_dict(data).get("sports")) for lg in listed(_as_dict(sport).get("leagues"))
            for row in listed(_as_dict(lg).get("teams")) if isinstance(row, dict)
        ]
        found = [{"id": str(t.get("id", "")), "name": t.get("displayName", ""), "league": slug, "raw": t}
                 for t in teams if t.get("id")]
        # Only a reply that lists teams can say a team is not among them.
        if not found:
            failed = _as_dict(data).get("error") and _as_dict(data).get("message") or "a reply in an unexpected shape"
            return None, {"team": {}, "events": [], "error": True,
                          "message": f"Could not read the teams{where} to find '{tid}': {failed}"}
        near = [t for t in found if _teams_match(name, t["name"])]
    else:
        items, failed = _espn_team_search_items(tid)
        if items is None:
            return None, {"team": {}, "events": [], "error": True,
                          "message": f"Could not search ESPN for the team '{tid}' ({failed}). Pass its ESPN team id, or try again."}
        found = [{"id": str(i["id"]), "name": i["displayName"],
                  "league": _resolve_competition(i.get("defaultLeagueSlug"))[1] or i.get("defaultLeagueSlug", ""),
                  "womens": _is_womens_league(i.get("defaultLeagueSlug", "")), "raw": i} for i in items]
        near = found
    fields = ("displayName", "shortDisplayName", "name", "location", "abbreviation")
    wanted = _fold_team_name(name)
    exact = [t for t in found if wanted in {_fold_team_name(t["raw"].get(k)) for k in fields}]

    def listing(teams):
        return ", ".join(f"{t['name']} ({t['id']}, {t['league']})" for t in teams)

    mens = [t for t in exact if not t.get("womens")]
    if mens and len(mens) < len(exact):
        womens = listing([t for t in exact if t.get("womens")])
        note = f"'{tid}' is taken as the men's team; the women's team is {womens}."
    else:
        mens, note = mens or exact, None
    if len(mens) == 1:
        return mens[0]["id"], note or (f"'{tid}' is read as {listing(mens)}." if name != tid else None)
    # Several share the name, or it is a short form ("Tottenham"): senior men's sides whose name fits, and
    # of those the only one in a competition we cover. A shared exact name in none we cover is ESPN's first.
    senior = mens or [t for t in near if not t.get("womens") and not _YOUTH_SIDE.search(t["name"])]
    fits = mens or [t for t in senior if _teams_match(name, t["name"])] or senior
    covered = [t for t in fits if _resolve_competition(t["league"])[0]]
    # An exact name shared in two we cover ("Santos") is not settled. In a competition's list a near name
    # that still says a side is not the senior side the near match finds ("Arsenal Women", "Real Sociedad
    # B"); from ESPN's search a near name is taken only in one we cover.
    if mens:
        chosen = covered[0] if len(covered) == 1 else None if covered else mens[0]
    elif scope:
        chosen = None if _side_words(name) else fits[0] if len(fits) == 1 else covered[0] if len(covered) == 1 else None
    else:
        chosen = covered[0] if len(covered) == 1 else None
    if chosen:
        others = [t for t in (exact or near) if t is not chosen]
        note = f"'{tid}' is read as {listing([chosen])}." + (f" Others it can mean: {listing(others)}." if others else "")
        return chosen["id"], note
    candidates = [{"id": t["id"], "name": t["name"], "league": t["league"]} for t in (exact or near)]
    if not candidates:
        message = f"No soccer team found for '{tid}'{where}."
    else:
        listed = "; ".join(f"{c['name']} ({c['id']}, {c['league']})" for c in candidates)
        lead = f"Several teams are named '{tid}'" if len(exact) > 1 else f"No team is named exactly '{tid}'"
        message = f"{lead}{where}: {listed}. Pass one's id as team_id."
    return None, {"team": {}, "events": [], "error": True, "message": message}


def _espn_search_teams(query):
    """Teams for a name or nickname from one ESPN search, or None when it can't be read.

    Reading every league instead takes a request per league, about 16 s. An
    exact name or abbreviation goes first and leaves out unrelated names.
    Without one, ESPN's order stands: it knows nicknames that spelling can't match.
    """
    raw, err = _http_fetch(
        "https://site.api.espn.com/apis/common/v3/search"
        f"?query={urllib.parse.quote_plus(query)}&type=team&sport=soccer&limit=10",
        headers={"User-Agent": _USER_AGENT},
        rate_limiter=_espn_rate_limiter,
        max_retries=1,
    )
    if err:
        return None
    try:
        items = json.loads(raw.decode()).get("items")
    except (AttributeError, json.JSONDecodeError, ValueError):
        return None

    def well_formed(item):
        if not isinstance(item, dict) or item.get("id") in (None, ""):
            return False
        if not isinstance(item.get("displayName"), str) or not item["displayName"]:
            return False
        if not all(isinstance(item.get(k, ""), str) for k in ("abbreviation", "defaultLeagueSlug")):
            return False
        logos = item.get("logos")
        return not logos or (isinstance(logos, list) and isinstance(logos[0], dict))

    # An error or a reply in another shape is not an empty result: read the
    # leagues instead. Only a well-formed empty list means no team matched.
    if not isinstance(items, list) or not all(map(well_formed, items)):
        return None

    def folded(name):
        letters = unicodedata.normalize("NFKD", name.strip().casefold())
        return "".join(ch for ch in letters if not unicodedata.combining(ch))

    def exact(item):
        names = (item.get("displayName", ""), item.get("abbreviation", ""))
        return folded(query) in map(folded, names)

    if any(map(exact, items)):
        items = [i for i in items if exact(i) or _teams_match(query, i.get("displayName", ""))]
        # A club's men's and women's sides can share a name: men's first, both kept.
        items.sort(key=lambda i: (not exact(i), _is_womens_league(i.get("defaultLeagueSlug", ""))))
    results = []
    for item in items:
        league, slug = _resolve_competition(item.get("defaultLeagueSlug"))
        season = _detect_current_season(slug, league["espn"]) if league else None
        year = str(season["year"]) if season else ""
        results.append(
            {
                "team": _normalize_espn_team(item),
                "competition": {"id": slug or "", "name": league["name"] if league else ""},
                "season": {"id": f"{slug}-{year}" if year else "", "year": year},
            }
        )
    return results


@_replay_fails_closed
def search_team(request_data):
    """Search for a team by name across all leagues (or a specific one)."""
    params = request_data.get("params", {})
    query = params.get("query") or params.get("command_attribute", {}).get("query", "")
    if not query:
        return {"results": [], "error": True, "message": "Missing query"}
    competition_id = params.get("competition_id") or params.get(
        "command_attribute", {}
    ).get("competition_id", "")
    leagues_to_search = []
    if competition_id:
        league, slug = _resolve_competition(competition_id)
        if league:
            leagues_to_search.append((slug, league))
        else:
            return {
                "results": [],
                "error": True,
                "message": f"Unknown competition: {competition_id}",
            }
    else:
        found = _espn_search_teams(query)
        if found is not None:
            return {"results": found}
        leagues_to_search = list(LEAGUES.items())
    results = []
    for slug, league in leagues_to_search:
        espn_slug = league.get("espn")
        if not espn_slug:
            continue
        season = _detect_current_season(slug, espn_slug)
        if not season:
            continue
        year = season["year"]
        season_id = f"{slug}-{year}"
        teams_data = get_season_teams(
            {
                "params": {
                    "season_id": season_id,
                    **{k: v for k, v in params.items() if k.startswith("fd_")},
                }
            }
        )
        if teams_data.get("replay_miss") or teams_data.get("replay_error"):
            return teams_data
        for team in teams_data.get("teams", []):
            team_name = team.get("name", "")
            if _teams_match(query, team_name):
                results.append(
                    {
                        "team": team,
                        "competition": {"id": slug, "name": league["name"]},
                        "season": {"id": season_id, "year": str(year)},
                    }
                )
    return {"results": results}


def get_team_profile(request_data):
    """Get team profile with squad/roster. FPL enrichment for PL teams."""
    params = request_data.get("params", {})
    team_id = params.get("team_id") or params.get("command_attribute", {}).get(
        "team_id", ""
    )
    tid = _resolve_team_id(team_id, params=params)
    if not tid:
        return {"team": {}, "players": [], "error": True, "message": "Missing team_id"}
    league_slug = params.get("league_slug") or params.get("command_attribute", {}).get(
        "league_slug", ""
    )
    result = None
    if not result:
        leagues_to_try = []
        if league_slug:
            league, _ = _resolve_competition(league_slug)
            if league and league.get("espn"):
                leagues_to_try.append(league["espn"])
        if not leagues_to_try:
            leagues_to_try = [lg["espn"] for lg in LEAGUES.values() if lg.get("espn")]
        # Skip retries when probing multiple leagues (ESPN returns 500 for wrong league)
        probe_retries = 0 if len(leagues_to_try) > 1 else _MAX_RETRIES
        for espn_slug in leagues_to_try:
            data = _espn_request(espn_slug, f"teams/{tid}", max_retries=probe_retries)
            if data.get("error"):
                continue
            team_data = data.get("team", data)
            if team_data.get("id") or team_data.get("displayName"):
                # Use the team's actual league for roster (ESPN resolves IDs globally)
                roster_slug = (
                    team_data.get("leagueAbbrev")
                    or (team_data.get("defaultLeague") or {}).get("slug")
                    or espn_slug
                )
                result = {
                    "team": _normalize_espn_team(team_data),
                    "players": _parse_espn_roster(roster_slug, tid),
                    "manager": {},
                    "venue": {
                        "id": "",
                        "name": team_data.get("venue", {}).get("fullName", "")
                        if isinstance(team_data.get("venue"), dict)
                        else "",
                    },
                }
                break
    if not result:
        return {"team": {}, "players": [], "error": True, "message": "Team not found"}
    # FPL enrichment for PL teams
    if league_slug == "premier-league" and result.get("players"):
        _enrich_team_players_fpl(result["players"])
    elif not league_slug and result.get("players"):
        # Auto-detect PL by checking team name against FPL bootstrap
        bootstrap = _get_fpl_bootstrap()
        if bootstrap:
            team_name = result.get("team", {}).get("name", "")
            for fpl_team in bootstrap.get("teams", []):
                if _teams_match(team_name, fpl_team.get("name", "")):
                    _enrich_team_players_fpl(result["players"])
                    break
    return result


#: Set by a caller that needs to know, for each match ``get_daily_schedule`` returns, where it came from and
#: which scores ESPN actually sent: the returned events default a missing score to 0. A list, or None.
daily_schedule_notes: ContextVar[list | None] = ContextVar("daily_schedule_notes", default=None)


def _espn_match_id(espn_event):
    """The match's id as text, or "" when it has none."""
    value = espn_event.get("id") if isinstance(espn_event, dict) else None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    return str(value).strip()


def _complete_espn_match(espn_event):
    """Whether a scoreboard row names its match and exactly two named teams, one home and one away."""
    if not _espn_match_id(espn_event):
        return False
    competitions = espn_event.get("competitions")
    if not isinstance(competitions, list) or not competitions or not isinstance(competitions[0], dict):
        return False
    competitors = competitions[0].get("competitors")
    if not isinstance(competitors, list):
        return False
    sides = []
    for row in competitors:
        name = _as_dict(_as_dict(row).get("team")).get("displayName")
        if not isinstance(name, str) or not name.strip():
            return False
        sides.append(row.get("homeAway"))
    return sides in (["home", "away"], ["away", "home"])


def _espn_match_teams(espn_event):
    """Who plays when: two rows with the same id that differ here are two different matches."""
    comp = espn_event["competitions"][0]
    return comp.get("date", espn_event.get("date")), sorted(
        (row["homeAway"], str(_as_dict(row.get("team")).get("id")), row["team"]["displayName"].strip())
        for row in comp["competitors"]
    )


def _espn_match_note(espn_event):
    """Where a match came from, the scores ESPN sent, and its ESPN state."""
    comp = espn_event["competitions"][0]
    status = _as_dict(comp.get("status") or espn_event.get("status"))
    sides = {row.get("homeAway"): row for row in comp["competitors"] if isinstance(row.get("homeAway"), str)}
    return {
        "source": "espn",
        "scores": {side: plain_score(_as_dict(sides.get(side)).get("score")) for side in ("home", "away")},
        "started": play_began(espn_event),
        "espn_status": _as_dict(status.get("type")).get("name") or "",
        "espn_state": _as_dict(status.get("type")).get("state") or "",
    }


@_replay_fails_closed
def get_daily_schedule(request_data):
    """Get all matches for a specific date across all leagues."""
    params = request_data.get("params", {})
    date = params.get("date") or params.get("command_attribute", {}).get("date", "")
    if not date:
        date = datetime.utcnow().strftime("%Y-%m-%d")
    date_key = date.replace("-", "")
    events = []
    seen = {}
    attempted = 0
    failed = []
    incomplete = []
    rejected = False
    notes = daily_schedule_notes.get()
    if notes is not None:
        del notes[:]
    idle = []
    last_message = ""
    combined = {}
    everything = _espn_scoreboard_all("all", date_key)
    for e in everything or []:
        uid = e.get("uid") if isinstance(e, dict) else None
        league_id = re.search(r"~l:(\d+)", uid) if isinstance(uid, str) else None
        if not league_id:
            # A row that cannot be filed under a league would be lost: read each league instead.
            everything = None
            break
        # Leagues this package does not cover are ignored below.
        combined.setdefault(league_id.group(1), []).append(e)
    for slug, league in LEAGUES.items():
        espn_slug = league.get("espn")
        if not espn_slug:
            continue
        attempted += 1
        if everything is not None:
            data = {"events": combined.get(league["espn_id"], [])}
        else:
            data = _espn_request(espn_slug, "scoreboard", {"dates": date_key})
        if not isinstance(data, dict):
            # Valid JSON that is not a page, such as [].
            failed.append(slug)
            last_message = "ESPN sent a page that is not a scoreboard"
            continue
        if data.get("error"):
            failed.append(slug)
            last_message = data.get("message", "") or last_message
            continue
        rows = data.get("events")
        # A cut-off page, or one without a list of matches, is not the whole day.
        broken = everything is None and incomplete_page(data)
        rows = rows if isinstance(rows, list) else []
        if not rows and not broken:
            idle.append(league["name"])
        for e in rows:
            if not _complete_espn_match(e):
                # A match without an id, or without one named home and one named away team: left out.
                broken = rejected = True
                continue
            eid = _espn_match_id(e)
            if eid in seen:
                # The same match listed twice is one match; two matches under one id are a broken list.
                broken = broken or seen[eid] != _espn_match_teams(e)
                continue
            try:
                event, note = _normalize_espn_event(e, slug), _espn_match_note(e)
            except (AttributeError, TypeError, ValueError, KeyError, OverflowError):
                # A field of the wrong shape, such as a status or venue that is not an object.
                broken = rejected = True
                continue
            seen[eid] = _espn_match_teams(e)
            events.append(event)
            if notes is not None:
                notes.append(note)
        if broken:
            incomplete.append(slug)
    gaps = (
        [f"{len(incomplete)} of {attempted} competitions sent an incomplete list "
         f"({', '.join(incomplete[:5])}{', …' if len(incomplete) > 5 else ''})"]
        if incomplete else []
    )  # fmt: skip
    if events or rejected:
        # ESPN sent matches, if only ones it could not use: the day is not empty, and needs no fallback.
        result = {"date": date, "events": events, "competitions_without_a_match": idle}
        if failed:
            result["partial"] = True
            result["warnings"] = [
                f"{len(failed)} of {attempted} competitions unavailable "
                f"({', '.join(failed[:5])}{', …' if len(failed) > 5 else ''}): {last_message}"
            ]
        if gaps:
            result["partial"] = True
            result["warnings"] = result.get("warnings", []) + gaps
        return result
    # openfootball fallback: scan all leagues for matches on this date
    for slug, league in LEAGUES.items():
        of = league.get("openfootball")
        if not of:
            continue
        # Determine which year to use based on date
        d_year = int(date[:4])
        if of["season_format"] == "aug":
            # European: season spans Aug Y to May Y+1
            d_month = int(date[5:7])
            year = str(d_year - 1) if d_month < 7 else str(d_year)
        else:
            year = str(d_year)
        data = _openfootball_fetch(slug, year)
        if not data:
            continue
        for m in data.get("matches", []):
            if m.get("date") == date:
                events.append(_normalize_openfootball_match(m, slug, year))
                if notes is not None:
                    notes.append({"source": "openfootball"})
                if league["name"] in idle:
                    idle.remove(league["name"])
    result = {"date": date, "events": events, "competitions_without_a_match": idle}
    if failed:
        # The openfootball fallback covers fewer competitions than ESPN, so a
        # caller needs to know this answer is narrower than a normal one.
        result["partial"] = True
        served = (
            "served from the openfootball fallback, which covers fewer competitions"
            if events
            else "the openfootball fallback, which covers fewer competitions, returned no match on this date either"
        )
        result["warnings"] = [f"{len(failed)} of {attempted} ESPN competitions unavailable ({last_message}); {served}"]
    if gaps:
        result["partial"] = True
        result["warnings"] = result.get("warnings", []) + gaps
    return result


# --- Event Details (ESPN summary primary) ---


def get_event_summary(request_data):
    """Get match summary with basic info and scores."""
    params = request_data.get("params", {})
    event_id = params.get("event_id") or params.get("command_attribute", {}).get(
        "event_id", ""
    )
    eid = _resolve_event_id(event_id)
    if not eid:
        return {
            "event": {},
            "statistics": {},
            "error": True,
            "message": "Missing event_id",
        }
    # ESPN primary
    espn_league, espn_eid = _resolve_espn_event(eid, params)
    if espn_league:
        summary = _espn_summary(espn_league, espn_eid)
        if summary and summary.get("header"):
            slug = ESPN_TO_SLUG.get(espn_league, "")
            header = summary["header"]
            comps = header.get("competitions", [{}])
            comp = dict(comps[0]) if comps else {}
            # The summary header has no venue; ESPN sends it in gameInfo.
            if not comp.get("venue"):
                comp["venue"] = (summary.get("gameInfo") or {}).get("venue") or {}
            event_data = {
                "id": espn_eid,
                "competitions": [comp],
                "season": header.get("season", {}),
                "date": comp.get("date", ""),
                "week": header.get("week", {}),
            }
            event = _normalize_espn_event(event_data, slug)
            return {"event": event, "statistics": {}}
    return {
        "event": {},
        "statistics": {},
        "error": True,
        "message": "Could not resolve event",
    }


def get_event_lineups(request_data):
    """Get match lineups from ESPN summary."""
    params = request_data.get("params", {})
    event_id = params.get("event_id") or params.get("command_attribute", {}).get(
        "event_id", ""
    )
    eid = _resolve_event_id(event_id)
    if not eid:
        return {"lineups": [], "error": True, "message": "Missing event_id"}
    # ESPN primary
    espn_league, espn_eid = _resolve_espn_event(eid, params)
    if espn_league:
        summary = _espn_summary(espn_league, espn_eid)
        if summary:
            lineups = _normalize_espn_summary_lineups(summary)
            if lineups:
                return {"lineups": lineups}
    return {"lineups": []}


def get_event_statistics(request_data):
    """Get match team statistics from ESPN summary."""
    params = request_data.get("params", {})
    event_id = params.get("event_id") or params.get("command_attribute", {}).get(
        "event_id", ""
    )
    eid = _resolve_event_id(event_id)
    if not eid:
        return {"teams": [], "error": True, "message": "Missing event_id"}
    espn_league, espn_eid = _resolve_espn_event(eid, params)
    if espn_league:
        summary = _espn_summary(espn_league, espn_eid)
        if summary:
            teams = _normalize_espn_summary_statistics(summary)
            if teams:
                return {"teams": teams}
    return {"teams": []}


def get_event_timeline(request_data):
    """Get match timeline/key events from ESPN summary."""
    params = request_data.get("params", {})
    event_id = params.get("event_id") or params.get("command_attribute", {}).get(
        "event_id", ""
    )
    eid = _resolve_event_id(event_id)
    if not eid:
        return {"timeline": [], "error": True, "message": "Missing event_id"}
    espn_league, espn_eid = _resolve_espn_event(eid, params)
    if espn_league:
        summary = _espn_summary(espn_league, espn_eid)
        if summary:
            timeline = _normalize_espn_summary_timeline(summary)
            if timeline:
                return {"timeline": timeline}
    return {"timeline": []}


def _normalize_espn_schedule_row(row, read_from):
    """A team schedule row, named for the competition it was played in."""
    espn_league = _as_dict(row.get("league")) or {"slug": read_from}
    league, slug = _resolve_competition(espn_league.get("slug"))
    event = _normalize_espn_event(row, slug or "")
    if not league:
        event["competition"]["name"] = espn_league.get("name", "")
    return event


def get_team_schedule(request_data):
    """Get a team's schedule in every competition (or a specific one)."""
    params = request_data.get("params", {})
    team_id = params.get("team_id") or params.get("command_attribute", {}).get(
        "team_id", ""
    )
    competition_id = params.get("competition_id") or params.get(
        "command_attribute", {}
    ).get("competition_id", "")
    league_slug = params.get("league_slug") or params.get("command_attribute", {}).get(
        "league_slug", ""
    )
    season_year = params.get("season_year") or params.get("command_attribute", {}).get(
        "season_year", ""
    )
    tid, name_note = str(team_id or "").strip(), None
    if tid and not tid.replace("urn:machina:team:", "").isdigit():
        tid, name_note = _schedule_team(tid, competition_id, league_slug)
        if isinstance(name_note, dict):
            return name_note
    tid = _resolve_team_id(tid, params=params)
    if not tid:
        return {"team": {}, "events": [], "error": True, "message": "Missing team_id"}
    # "all" is ESPN's feed of every competition, cups and friendlies included.
    espn_slug = "all"
    for wanted in (league_slug, competition_id):
        league, _ = _resolve_competition(wanted)
        if league and league.get("espn"):
            espn_slug = league["espn"]
            break

    def read(**query):
        data = _espn_request(espn_slug, f"teams/{tid}/schedule", query)
        return data if isinstance(data, dict) else {"error": True, "message": "Unreadable team schedule"}

    espn_params = {"season": str(season_year)} if season_year else {}
    data = read(**espn_params)
    if data.get("error"):
        return data
    fixture_data = read(**espn_params, fixture="true")
    partial = bool(fixture_data.get("error"))
    fixture_season = _as_dict(fixture_data.get("requestedSeason")).get("year")
    if not season_year and fixture_season:
        # Between seasons, or halves of one, ESPN returns no results unless asked for a season.
        for year in (int(fixture_season), int(fixture_season) - 1):
            if data.get("events"):
                break
            data = read(season=str(year))
            if data.get("error"):
                return data
    pages = [data]
    # fixture=true can ignore a historical season filter.
    if not partial and not (season_year and fixture_season and str(fixture_season) != str(season_year)):
        pages.append(fixture_data)
    if not any(page.get("events") for page in pages):
        result = {
            "team": {},
            "events": [],
            "message": "Team schedule not found",
            "last_game": None,
            "next_game": None,
            "days_off": None,
        }
        if name_note:
            result["name_note"] = name_note
        if partial:
            result["coverage"] = {"completeness": "partial", "reason": "Upcoming fixtures unavailable."}
        return result

    def games(pages, season):
        # Rows filed under different years are expected only when no season was named.
        raw = merge_schedule_pages(pages, tid, season, mixed_seasons=not season)
        checked = normalize_team_schedule(
            raw, tid, "soccer", lambda row: _normalize_espn_schedule_row(row, espn_slug)
        )
        rows = checked.get("events") or []
        for wanted in (league_slug, competition_id):
            if wanted:
                _, comp_slug = _resolve_competition(wanted)
                rows = [e for e in rows if e["competition"]["id"] == comp_slug]
        return checked, sorted(rows, key=lambda e: e.get("start_time", ""))

    checked, events = games(pages, season_year)
    if checked.get("error"):
        return checked
    if not events and checked["events"]:
        for wanted in (league_slug, competition_id):
            if wanted and not _resolve_competition(wanted)[0]:
                message = f"Unknown competition: {wanted}."
                if espn_slug == "all":
                    plays_in = ", ".join(sorted({e["competition"]["id"] for e in checked["events"]}))
                    message += f" This team plays in: {plays_in}."
                return {"team": {}, "events": [], "error": True, "message": message}
    # A named season that is over still has a next game, in the season after it.
    following = []
    if season_year and not partial and fixture_season and str(int(fixture_season) - 1) == str(season_year):
        following = games([fixture_data], None)[1]
    team_data = {}
    if events:
        for comp in events[0]["competitors"]:
            if comp.get("team", {}).get("id") == tid:
                team_data = comp["team"]
                break
    result = {
        "team": team_data,
        "events": events,
        **schedule_bookends([] if partial else events + following),
    }
    if league_slug or competition_id:
        # The days between two league games can hold a cup game.
        note = "One competition's games only. Leave the competition out for the team's last or next game in any of them."
        result = {"note": note, **result, "days_off": None}
        if espn_slug != "all" and not season_year and not partial:
            every = _as_dict(_espn_request("all", f"teams/{tid}/schedule", {"fixture": "true"}, max_retries=0))
            rows = normalize_team_schedule(
                every, tid, "soccer", lambda row: _normalize_espn_schedule_row(row, "all")
            ).get("events")
            sooner, here = schedule_bookends(rows)["next_game"], result["next_game"]
            if sooner and (not here or (
                sooner["id"] != here["id"] and epoch_seconds(sooner["start_time"]) < epoch_seconds(here["start_time"])
            )):
                # The list of all games can also have a game of this competition that its own list lacks.
                asked = {_resolve_competition(wanted)[1] for wanted in (league_slug, competition_id) if wanted}
                where = "" if sooner["competition"]["id"] in asked else " in another"
                result["note"] = "One competition's games only. The team " + {
                    "not_started": f"plays sooner{where}: next_game_any_competition is its next game.",
                    "suspended": f"has a suspended game{where}: next_game_any_competition is that game.",
                }.get(sooner["status"], f"has a game under way{where}: next_game_any_competition is that game.")
                result["next_game_any_competition"] = sooner
    if name_note:
        result["name_note"] = name_note
    if partial:
        result["coverage"] = {"completeness": "partial", "reason": "Upcoming fixtures unavailable."}
    return result


# ============================================================
# Head-to-head (football-data.co.uk, free CSV — European domestic leagues)
# ============================================================

_FDUK_H2H_COVERAGE = (
    "Premier League, Championship, La Liga, Serie A, Serie B, Bundesliga, Ligue 1, "
    "Eredivisie, Primeira Liga, Scottish Premiership, Belgian Pro League, "
    "Turkish Super Lig, Liga MX"
)

# football-data.co.uk publishes its "extra leagues" differently from the
# European divisions: one all-seasons file per country at new/<CODE>.csv, with
# `Season` ("2026/2027"), `Home`/`Away` and `HG`/`AG`/`Res` columns instead of a
# per-season mmz4281 file with `HomeTeam`/`AwayTeam`/`FTHG`/`FTAG`/`FTR`. Each
# season is sliced out and re-emitted in the mmz4281 shape, so head-to-head and
# local Elo read it unchanged. Only split-season leagues ("YYYY/YYYY") belong
# here, because the slice is keyed by the same two-year season code.
# `season_start_month` is when that league's season turns over (Liga MX opens
# its Apertura in July, a month before the European default of August).
_FDUK_EXTRA_DIVS = {
    "MEX": {"season_start_month": 7},
}
_FDUK_EXTRA_COLUMNS = ("Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR")


def _fduk_season_kwargs(div):
    """Season-code options for a division (its turnover month, if not August)."""
    extra = _FDUK_EXTRA_DIVS.get(div)
    return {"start_month": extra["season_start_month"]} if extra else {}


def _fduk_int(x):
    """Parse a football-data.co.uk numeric cell to int, or None when blank/invalid."""
    if x is None:
        return None
    s = str(x).strip()
    if not s:
        return None
    try:
        return int(float(s))
    except (ValueError, TypeError):
        return None


def _fduk_date_iso(s):
    """Convert a football-data.co.uk date (DD/MM/YYYY or DD/MM/YY) to ISO YYYY-MM-DD."""
    s = (s or "").strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def _fduk_season_codes(max_seasons, as_of=None, start_month=8):
    """Return (season_code, is_current) newest-first, e.g. ('2526', True).

    Season codes are the football-data.co.uk `mmz4281` format: the last two
    digits of each of the two calendar years. Football starts in August, so
    before August the current season is the one that began the previous year.
    `start_month` overrides that turnover for leagues that start earlier (Liga
    MX, July).

    `as_of` (a datetime) walks back from a past date instead of today, so a
    historical request sees the seasons that had actually been played by then.
    `is_current` is then relative to `as_of`, not to today.
    """
    now = as_of or datetime.now()
    base = now.year if now.month >= start_month else now.year - 1
    codes = []
    for i in range(max(1, max_seasons)):
        y = base - i
        if y < 1993:  # football-data.co.uk coverage does not go earlier
            break
        codes.append((f"{y % 100:02d}{(y + 1) % 100:02d}", i == 0))
    return codes


def _fduk_extra_fetch_all(div):
    """Fetch a football-data.co.uk extra-league file (new/<div>.csv) as text, or ''."""
    cache_key = f"fduk_extra:{div}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    raw, err = _http_fetch(
        f"https://www.football-data.co.uk/new/{div}.csv",
        headers={"User-Agent": "Mozilla/5.0 (sports-skills)"},
        max_retries=1,
    )
    if err or not raw:
        _cache_set(cache_key, "", ttl=3600)
        return ""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    # One file carries the season in progress, so it changes after each matchday.
    _cache_set(cache_key, text, ttl=3600)
    return text


def _fduk_extra_season_code(season):
    """'2026/2027' -> '2627'; anything else (calendar-year seasons) -> None."""
    m = re.fullmatch(r"\s*(\d{4})\s*/\s*(\d{4})\s*", season or "")
    if not m:
        return None
    return f"{int(m.group(1)) % 100:02d}{int(m.group(2)) % 100:02d}"


def _fduk_extra_season_csv(text, code):
    """Slice one season out of an extra-league file, in the mmz4281 CSV shape.

    Returns '' when the season is absent, so callers treat it exactly like a
    missing mmz4281 season file.
    """
    if not text:
        return ""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    wrote_header = False
    for row in csv.DictReader(io.StringIO(text)):
        if _fduk_extra_season_code(row.get("Season")) != code:
            continue
        if not wrote_header:
            writer.writerow(_FDUK_EXTRA_COLUMNS)
            wrote_header = True
        writer.writerow(
            [
                (row.get("Date") or "").strip(),
                (row.get("Home") or "").strip(),
                (row.get("Away") or "").strip(),
                (row.get("HG") or "").strip(),
                (row.get("AG") or "").strip(),
                (row.get("Res") or "").strip(),
            ]
        )
    return out.getvalue()


def _fduk_fetch_season(div, code, is_current):
    """Fetch one football-data.co.uk division-season CSV as text (cached), or ''."""
    if div in _FDUK_EXTRA_DIVS:
        return _fduk_extra_season_csv(_fduk_extra_fetch_all(div), code)
    cache_key = f"fduk:{div}:{code}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    url = f"https://www.football-data.co.uk/mmz4281/{code}/{div}.csv"
    raw, err = _http_fetch(
        url, headers={"User-Agent": "Mozilla/5.0 (sports-skills)"}, max_retries=1
    )
    if err or not raw:
        _cache_set(cache_key, "", ttl=3600)
        return ""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    # Past seasons are static; the current season is still being played.
    _cache_set(cache_key, text, ttl=3600 if is_current else 604800)
    return text


def _fduk_labels_from_csv(text):
    """The distinct team labels appearing in one division-season CSV."""
    labels = set()
    if not text:
        return labels
    for row in csv.DictReader(io.StringIO(text)):
        for key in ("HomeTeam", "AwayTeam"):
            label = (row.get(key) or "").strip()
            if label:
                labels.add(label)
    return labels


def _fduk_resolve_label(espn_name, labels):
    """Resolve an ESPN team name to one exact football-data.co.uk label.

    `labels` is the pool to resolve against — every label the division shows in
    the seasons being searched. Returns (label, method), mirroring
    `_clubelo_resolve`: the override map first, then fuzzy matching, and
    (None, reason) rather than a guess when nothing matches or several do.
    Resolving the name once against the whole pool — instead of fuzzy-matching
    row by row — is what keeps same-city pairs ("Dundee"/"Dundee United",
    "Paris SG"/"Paris FC") apart.

    An override is authoritative: if its target is absent from the pool the club
    simply did not play in that division, and falling back to fuzzy matching
    would hand back the very rival the override exists to exclude.
    """
    norm = _normalize_name(espn_name)
    override = _PROVIDER_NAME_OVERRIDES["fduk"].get(norm)
    if override:
        return (override, "override") if override in labels else (None, "not_found")
    exact = [label for label in labels if _normalize_name(label) == norm]
    if len(exact) == 1:
        return exact[0], "exact"
    if norm in _FDUK_EXACT_ONLY_NAMES:
        return None, "not_found"
    cands = sorted(label for label in labels if _teams_match(espn_name, label))
    if not cands:
        return None, "not_found"
    if len(cands) == 1:
        return cands[0], "fuzzy"
    return None, "ambiguous:" + "|".join(cands)


def _fduk_meetings_from_csv(text, name1, name2, slug=""):
    """Parse a football-data.co.uk CSV and return meetings between two teams.

    Pure function over CSV text (no network). Both ESPN names are resolved to
    the CSV's exact labels first (see `_fduk_resolve_label`), because
    football-data.co.uk uses short labels (e.g. "Man City", "Nott'm Forest")
    that differ from ESPN's full names.
    """
    labels = _fduk_labels_from_csv(text)
    label1, _ = _fduk_resolve_label(name1, labels)
    label2, _ = _fduk_resolve_label(name2, labels)
    if not label1 or not label2:
        return []
    return _fduk_meetings_for_labels(text, label1, label2, slug)


def _fduk_meetings_for_labels(text, label1, label2, slug=""):
    """Return the played meetings between two exact football-data.co.uk labels."""
    if not text:
        return []
    meetings = []
    league_name = LEAGUES.get(slug, {}).get("name", "")
    for row in csv.DictReader(io.StringIO(text)):
        home = (row.get("HomeTeam") or "").strip()
        away = (row.get("AwayTeam") or "").strip()
        date = (row.get("Date") or "").strip()
        if not home or not away or not date:
            continue
        direct = home == label1 and away == label2
        reverse = home == label2 and away == label1
        if not (direct or reverse):
            continue
        hg = _fduk_int(row.get("FTHG"))
        ag = _fduk_int(row.get("FTAG"))
        if hg is None or ag is None:
            continue  # fixture not played / void row
        ftr = (row.get("FTR") or "").strip().upper()
        meeting = {
            "date": _fduk_date_iso(date),
            "competition": {"id": slug, "name": league_name},
            "home_team": {"name": home},
            "away_team": {"name": away},
            "home_score": hg,
            "away_score": ag,
            "result": ftr or ("H" if hg > ag else "A" if ag > hg else "D"),
        }
        stats = {}
        for out_key, in_key in [
            ("home_shots", "HS"),
            ("away_shots", "AS"),
            ("home_shots_on_target", "HST"),
            ("away_shots_on_target", "AST"),
            ("home_corners", "HC"),
            ("away_corners", "AC"),
        ]:
            v = _fduk_int(row.get(in_key))
            if v is not None:
                stats[out_key] = v
        if stats:
            meeting["stats"] = stats
        meetings.append(meeting)
    return meetings


def _fduk_head_to_head(div, name1, name2, max_seasons, slug=""):
    """Collect meetings between two teams across recent seasons, newest-first.

    Returns (meetings, resolution, seasons) where `resolution` is one status dict per
    team, so callers can tell "this club never matched a football-data.co.uk
    label" apart from "these two clubs genuinely never met". `seasons` says for each
    season code, newest first, whether it could be read.

    Names are anchored against the union of every fetched season's labels. Only
    explicit, observed provider renames are retained as historical aliases; fuzzy
    cross-season inference would conflate distinct same-city clubs such as
    "Dundee" and "Dundee United" or "Paris SG" and "Paris FC".
    """
    seasons = []
    read = {}
    for code, is_current in _fduk_season_codes(max_seasons, **_fduk_season_kwargs(div)):
        text = _fduk_fetch_season(div, code, is_current)
        read[code] = bool(text)
        if text:
            seasons.append(text)
    season_labels = [_fduk_labels_from_csv(text) for text in seasons]
    labels = set().union(*season_labels) if season_labels else set()
    resolved = []
    for name in (name1, name2):
        label, method = _fduk_resolve_label(name, labels)
        matched_labels = {label} if label else set()
        if label:
            historical = _FDUK_HISTORICAL_ALIASES.get(_normalize_name(name), set())
            matched_labels.update(historical & labels)
        resolved.append(
            {
                "name": name,
                "resolved": bool(label),
                "matched_as": label,
                "labels": matched_labels,
                "reason": None if label else method,
            }
        )
    meetings = []
    if resolved[0]["resolved"] and resolved[1]["resolved"]:
        for text, labels_in_season in zip(seasons, season_labels):
            label1 = next(iter(resolved[0]["labels"] & labels_in_season), None)
            label2 = next(iter(resolved[1]["labels"] & labels_in_season), None)
            if not label1 or not label2:
                continue
            meetings.extend(_fduk_meetings_for_labels(text, label1, label2, slug))
        meetings.sort(key=lambda m: m["date"], reverse=True)
    return meetings, resolved, read


def _fduk_scope_note(league_name, seasons):
    """Which matches a head-to-head counts. Nineteen league meetings in ten seasons were called the total."""
    def name(code):
        start = int(code[:2])
        return f"{(1900 if start >= 93 else 2000) + start}-{code[2:]}"

    read = [name(code) for code, ok in seasons.items() if ok]
    if not read:
        return None
    span = f"the season {read[0]}" if len(read) == 1 else f"the {len(read)} seasons read from {read[-1]} to {read[0]}"
    missing = [name(code) for code, ok in seasons.items() if not ok]
    return (
        f"{league_name} matches only, in {span}. "
        "Cups, continental matches and other seasons are not counted: this is not the all-time record."
        + (f" No results could be read for {', '.join(missing)}, so any meetings then are missing." if missing else "")
    )


# ============================================================
# Local Elo (computed from football-data.co.uk results — no external service)
# ============================================================
#
# ClubElo is a single point of failure: when api.clubelo.com is slow or down,
# `get_team_strength` and `get_match_forecast` lose their only input. The
# division-season CSVs already fetched for head-to-head carry every result of
# every season, which is the same raw material ClubElo derives its ratings
# from — so we can compute a rating ourselves and keep working offline of them.
#
# This is NOT a reimplementation of ClubElo and the numbers are not comparable
# to theirs. Ratings are anchored per division and only the GAP between two of
# them is meaningful: the update is zero-sum, but promoted clubs enter below par
# and relegated clubs leave with their rating, so the pool mean drifts somewhat
# under `_ELO_START` rather than sitting on it. A Bundesliga 1600 therefore says
# nothing about a Premier League 1600, and cross-division comparisons are
# refused rather than guessed.

_ELO_START = 1500.0
# Promoted clubs enter below the division mean — starting them at par would
# hand a newcomer the average top-flight rating on day one.
_ELO_NEWCOMER = 1435.0
_ELO_K = 20.0
_ELO_HOME_ADVANTAGE = 65.0
# Between seasons, pull every rating back toward the mean: squads turn over and
# the pool itself churns as clubs are promoted and relegated out of the CSV.
_ELO_SEASON_REGRESSION = 0.85
# Outcome calibration buckets, in Elo points of (home + home advantage) - away.
_ELO_BUCKET = 50
_ELO_BUCKET_MAX = 400
# Below this many observations a bucket is too thin to quote empirically.
_ELO_MIN_BUCKET_SAMPLE = 30


def _fduk_canonical_labels():
    """Map each provider label in a rename group to one representative.

    football-data.co.uk renames a club between seasons (Beveren ->
    Waasland-Beveren). Rating those as two clubs would split a single history
    in half, so the Elo walk folds every label of a group onto one key. Only
    `_FDUK_HISTORICAL_ALIASES` is used: those are identity-preserving renames,
    unlike fuzzy matches, which must never merge same-city rivals.
    """
    canonical = {}
    for labels in _FDUK_HISTORICAL_ALIASES.values():
        # Deterministic representative, so ratings keys are stable per run.
        representative = sorted(labels)[-1]
        for label in labels:
            canonical[label] = representative
    return canonical


def _elo_goal_multiplier(goal_diff):
    """Weight a result by margin (World Football Elo's standard multiplier)."""
    margin = abs(goal_diff)
    if margin <= 1:
        return 1.0
    if margin == 2:
        return 1.5
    return (11.0 + margin) / 8.0


def _elo_expected(rating_home, rating_away):
    """Expected score for the home side, home advantage already applied."""
    return 1.0 / (1.0 + 10.0 ** ((rating_away - rating_home) / 400.0))


def _fduk_results_from_csv(text):
    """Every played match in one division-season CSV as (date, home, away, hg, ag)."""
    results = []
    if not text:
        return results
    for row in csv.DictReader(io.StringIO(text)):
        home = (row.get("HomeTeam") or "").strip()
        away = (row.get("AwayTeam") or "").strip()
        date = (row.get("Date") or "").strip()
        if not home or not away or not date:
            continue
        hg, ag = _fduk_int(row.get("FTHG")), _fduk_int(row.get("FTAG"))
        if hg is None or ag is None:
            continue  # fixture not played / void row
        results.append((_fduk_date_iso(date), home, away, hg, ag))
    results.sort(key=lambda r: r[0])
    return results


def _local_elo_table(div, max_seasons=10, as_of_iso=None):
    """Compute Elo ratings for one division from its recent season CSVs.

    Walks the seasons oldest-first so ratings carry forward, regressing toward
    the mean at each season boundary. Returns a dict with `ratings` (label ->
    rating), `games` (label -> matches counted), `outcomes` (Elo-gap bucket ->
    [home, draw, away] counts, used to quote win/draw/loss empirically),
    `matches`, `seasons` and `as_of`. Cached — the walk costs one CSV fetch per
    season, and only the current season's file changes.

    `as_of_iso` (YYYY-MM-DD) rates the division AS IT STOOD on that date: both
    the seasons walked and the matches inside them stop there. Without it the
    table would answer a 2020 question with 2026 ratings.
    """
    today = datetime.now().strftime("%Y-%m-%d")
    as_of_iso = as_of_iso or today
    is_live = as_of_iso >= today
    cache_key = f"local_elo:{div}:{max_seasons}:{as_of_iso}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    horizon = None if is_live else datetime.strptime(as_of_iso, "%Y-%m-%d")
    canonical = _fduk_canonical_labels()
    ratings, games, outcomes = {}, {}, {}
    matches, last_date = 0, ""
    seasons_used = 0
    current_labels = set()
    season_codes = _fduk_season_codes(max_seasons, horizon, **_fduk_season_kwargs(div))
    for code, is_current in reversed(list(season_codes)):
        # A past season's file is static; only today's gains rows.
        text = _fduk_fetch_season(div, code, is_current and is_live)
        results = [
            (date, canonical.get(home, home), canonical.get(away, away), hg, ag)
            for date, home, away, hg, ag in _fduk_results_from_csv(text)
            if date <= as_of_iso
        ]
        if not results:
            continue
        seasons_used += 1
        # Only the season expected for the requested date defines membership.
        # Prior-season ratings remain useful when that season is unavailable,
        # but its clubs must not be presented as current.
        if is_current:
            current_labels = {r[1] for r in results} | {r[2] for r in results}
        for label in ratings:
            ratings[label] = _ELO_START + _ELO_SEASON_REGRESSION * (
                ratings[label] - _ELO_START
            )
        for date, home, away, hg, ag in results:
            rh = ratings.setdefault(home, _ELO_NEWCOMER)
            ra = ratings.setdefault(away, _ELO_NEWCOMER)
            gap = (rh + _ELO_HOME_ADVANTAGE) - ra
            bucket = max(
                -_ELO_BUCKET_MAX,
                min(_ELO_BUCKET_MAX, int(round(gap / _ELO_BUCKET)) * _ELO_BUCKET),
            )
            tally = outcomes.setdefault(bucket, [0, 0, 0])
            tally[0 if hg > ag else 1 if hg == ag else 2] += 1
            expected = _elo_expected(rh + _ELO_HOME_ADVANTAGE, ra)
            actual = 1.0 if hg > ag else 0.5 if hg == ag else 0.0
            delta = _ELO_K * _elo_goal_multiplier(hg - ag) * (actual - expected)
            ratings[home] = rh + delta
            ratings[away] = ra - delta  # zero-sum: the division mean holds
            games[home] = games.get(home, 0) + 1
            games[away] = games.get(away, 0) + 1
            matches += 1
            last_date = max(last_date, date)
    table = {
        "ratings": {k: round(v, 1) for k, v in ratings.items()},
        "games": games,
        "outcomes": outcomes,
        "matches": matches,
        "seasons": seasons_used,
        "as_of": last_date,
        "div": div,
        "current_labels": sorted(current_labels),
    }
    # The live table's CSV gains rows as matches are played; a historical one
    # is settled and can be held far longer.
    _cache_set(cache_key, table, ttl=3600 if is_live else 2592000)
    return table


def _local_elo_outcome_probs(gap, table):
    """Empirical home/draw/away probabilities for an Elo gap, or None.

    Read off the division's own history rather than assumed from the rating: a
    league's draw rate is a property of the league, not of the Elo formula.
    Pools neighbouring buckets until the sample is large enough to quote.
    """
    outcomes = table.get("outcomes") or {}
    if not outcomes:
        return None
    center = max(
        -_ELO_BUCKET_MAX,
        min(_ELO_BUCKET_MAX, int(round(gap / _ELO_BUCKET)) * _ELO_BUCKET),
    )
    totals = [0, 0, 0]
    for spread in range(0, (2 * _ELO_BUCKET_MAX // _ELO_BUCKET) + 1):
        for bucket in {center - spread * _ELO_BUCKET, center + spread * _ELO_BUCKET}:
            tally = outcomes.get(bucket)
            if tally:
                totals = [t + c for t, c in zip(totals, tally)]
        if sum(totals) >= _ELO_MIN_BUCKET_SAMPLE:
            break
    n = sum(totals)
    if n < _ELO_MIN_BUCKET_SAMPLE:
        return None
    return {
        "home_win": round(totals[0] / n, 4),
        "draw": round(totals[1] / n, 4),
        "away_win": round(totals[2] / n, 4),
        "sample": n,
    }


def _local_elo_entry(meta, max_seasons=10, as_of_iso=None):
    """Build a local-Elo strength entry for one resolved ESPN team."""
    name = meta.get("name", "")
    slug = meta.get("slug")
    div = LEAGUES.get(slug, {}).get("fduk")
    if not div:
        return {"name": name, "resolved": False, "reason": "league_not_covered"}, None
    table = _local_elo_table(div, max_seasons, as_of_iso)
    if not table["ratings"]:
        return {"name": name, "resolved": False, "reason": "no_results_available"}, table
    rated = set(table["ratings"])
    # A renamed club is rated under one canonical label; prefer it directly so
    # resolution does not depend on the old and new names matching fuzzily.
    alias = _FDUK_HISTORICAL_ALIASES.get(_normalize_name(name), set()) & rated
    if alias:
        label, method = sorted(alias)[-1], "alias"
    else:
        label, method = _fduk_resolve_label(name, rated)
    if not label:
        return {"name": name, "resolved": False, "reason": method}, table
    current = table.get("current_labels") or []
    ranked = sorted(current, key=lambda lab: -table["ratings"].get(lab, _ELO_NEWCOMER))
    entry = {
        "name": name,
        "resolved": True,
        "matched_as": label,
        "elo": table["ratings"][label],
        # Rank is among the division's CURRENT members; a club that has since
        # been relegated out of the window is rated but not ranked.
        "division_rank": ranked.index(label) + 1 if label in ranked else None,
        "division_size": len(ranked),
        "games": table["games"].get(label, 0),
        "as_of": table["as_of"],
        "div": div,
    }
    return entry, table


def _resolve_espn_team_meta(tid, league_hint=None):
    """Resolve an ESPN team id to {name, slug} by probing ESPN team endpoints."""
    cache_key = f"espn_team_meta:{tid}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached or None
    leagues_to_try = []
    if league_hint:
        lg, _ = _resolve_competition(league_hint)
        if lg and lg.get("espn"):
            leagues_to_try.append(lg["espn"])
    if not leagues_to_try:
        leagues_to_try = [lg["espn"] for lg in LEAGUES.values() if lg.get("espn")]
    # ESPN returns 500 for a wrong league, so don't burn retries while probing.
    probe_retries = 0 if len(leagues_to_try) > 1 else _MAX_RETRIES
    for espn_slug in leagues_to_try:
        data = _espn_request(espn_slug, f"teams/{tid}", max_retries=probe_retries)
        if data.get("error"):
            continue
        team_data = data.get("team", data)
        if team_data.get("id") or team_data.get("displayName"):
            resolved_espn = (
                team_data.get("leagueAbbrev")
                or (team_data.get("defaultLeague") or {}).get("slug")
                or espn_slug
            )
            slug = ESPN_TO_SLUG.get(resolved_espn) or ESPN_TO_SLUG.get(espn_slug)
            meta = {"name": team_data.get("displayName", ""), "slug": slug}
            _cache_set(cache_key, meta, ttl=86400)  # team identity is stable
            return meta
    _cache_set(cache_key, "", ttl=300)  # brief negative cache
    return None


def get_head_to_head(request_data):
    """Head-to-head history between two teams via football-data.co.uk (free CSV).

    Covers European domestic leagues only. ESPN remains the fixture authority;
    this endpoint fills historical results that ESPN does not expose.
    """
    params = request_data.get("params", {})
    ca = params.get("command_attribute", {}) or {}
    team_id = params.get("team_id") or ca.get("team_id", "")
    team_id_2 = params.get("team_id_2") or ca.get("team_id_2", "")
    league_slug = params.get("league_slug") or ca.get("league_slug", "")
    if league_slug:
        # Accept the same aliases as other endpoints (ESPN codes, urn form).
        _, league_slug = _resolve_competition(league_slug)
    tid1 = _resolve_team_id(team_id, params=params)
    tid2 = _resolve_team_id(
        team_id_2,
        params={
            "team_id": team_id_2,
            **({"league_slug": league_slug} if league_slug else {}),
        },
    )
    if not tid1 or not tid2:
        return {
            "teams": [],
            "events": [],
            "error": True,
            "message": "Missing team_id or team_id_2",
        }
    meta1 = _resolve_espn_team_meta(tid1, league_slug)
    meta2 = _resolve_espn_team_meta(tid2, league_slug)
    if not meta1 or not meta2:
        return {
            "teams": [],
            "events": [],
            "message": "Could not resolve one or both teams",
        }
    name1, name2 = meta1["name"], meta2["name"]
    teams = [{"id": tid1, "name": name1}, {"id": tid2, "name": name2}]
    slug = league_slug or meta1.get("slug") or meta2.get("slug")
    league = LEAGUES.get(slug, {})
    div = league.get("fduk")
    if not div:
        return {
            "teams": teams,
            "events": [],
            "message": (
                f"Head-to-head history not available for "
                f"{league.get('name') or slug or 'this league'}. "
                f"Free H2H covers European domestic leagues: {_FDUK_H2H_COVERAGE}. "
                "Alternative: use get_team_schedule for both teams and compare."
            ),
        }
    max_seasons = _fduk_int(params.get("max_seasons") or ca.get("max_seasons")) or 10
    max_seasons = max(1, min(max_seasons, 34))
    meetings, resolution, seasons = _fduk_head_to_head(div, name1, name2, max_seasons, slug)
    for team, res in zip(teams, resolution):
        team["resolved"] = res["resolved"]
        if res["resolved"]:
            team["matched_as"] = res["matched_as"]
        else:
            team["reason"] = res["reason"]
    t1_wins = t2_wins = draws = t1_goals = t2_goals = 0
    for m in meetings:
        hg, ag = m["home_score"], m["away_score"]
        if m["home_team"]["name"] in resolution[0]["labels"]:
            t1_goals += hg
            t2_goals += ag
            t1_here, t2_here = hg, ag
        else:
            t1_goals += ag
            t2_goals += hg
            t1_here, t2_here = ag, hg
        if t1_here > t2_here:
            t1_wins += 1
        elif t2_here > t1_here:
            t2_wins += 1
        else:
            draws += 1
    result = {
        "teams": teams,
        "competition": {"id": slug, "name": league.get("name", "")},
        "events": meetings,
        "summary": {
            "note": _fduk_scope_note(league.get("name", slug), seasons),
            "total_meetings": len(meetings),
            "team1": {"id": tid1, "name": name1, "wins": t1_wins, "goals": t1_goals},
            "team2": {"id": tid2, "name": name2, "wins": t2_wins, "goals": t2_goals},
            "draws": draws,
        },
        "source": "football-data.co.uk",
    }
    unresolved = [r for r in resolution if not r["resolved"]]
    if unresolved:
        # Distinct from "they never met": we could not tie the club to a
        # football-data.co.uk label at all, so we know nothing either way.
        who = ", ".join(f"{r['name']} ({r['reason']})" for r in unresolved)
        result["message"] = (
            f"Could not match {who} to a football-data.co.uk team label in the "
            f"{league.get('name', slug)} over the last {max_seasons} seasons. This is "
            "a name-resolution gap, not evidence that the clubs never met — the club "
            "may simply have played in another division in that window. "
            "Alternative: use get_team_schedule for both teams and compare."
        )
    elif not meetings:
        result["message"] = (
            f"No head-to-head meetings found for {name1} vs {name2} in the "
            f"{league.get('name', slug)} over the last {max_seasons} seasons "
            "(the two clubs may not have shared a division)."
        )
    return result


# ============================================================
# Team strength (ClubElo, free CSV — European clubs)
# ============================================================

def _clubelo_is_reserve(club):
    """True for ClubElo reserve/B teams (e.g. 'Sociedad B', 'Bayern II')."""
    last = _normalize_name(club).split()[-1:] or [""]
    return last[0] in {"b", "ii"}


def _clubelo_fetch_snapshot(date_iso):
    """Fetch the ClubElo all-clubs snapshot for a date as CSV text (cached), or ''."""
    cache_key = f"clubelo:{date_iso}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    raw, err = _http_fetch(
        f"http://api.clubelo.com/{date_iso}",
        headers={"User-Agent": "Mozilla/5.0 (sports-skills)"},
        max_retries=1,
    )
    if err or not raw:
        _cache_set(cache_key, "", ttl=3600)
        return ""
    text = raw.decode("utf-8-sig", errors="replace")
    # A past date's ratings are fixed; today's are refreshed ~daily.
    is_today = date_iso >= datetime.now().strftime("%Y-%m-%d")
    _cache_set(cache_key, text, ttl=21600 if is_today else 2592000)
    return text


def _clubelo_resolve(espn_name, country, rows):
    """Resolve an ESPN team name to a ClubElo snapshot row.

    Returns (row, method). Country-scoped fuzzy match, dropping reserve teams,
    with an override map for known collisions. Returns (None, reason) rather
    than guessing when resolution is not confident.
    """
    norm = _normalize_name(espn_name)
    pool = [r for r in rows if r.get("Country") == country] if country else rows
    override = _PROVIDER_NAME_OVERRIDES["clubelo"].get(norm)
    if override:
        hit = next((r for r in pool if r.get("Club") == override), None)
        if hit:
            return hit, "override"
    cands = [r for r in pool if _teams_match(espn_name, r.get("Club", ""))]
    if not cands:
        return None, "not_found"
    if len(cands) > 1:
        non_reserve = [r for r in cands if not _clubelo_is_reserve(r.get("Club", ""))]
        if non_reserve:
            cands = non_reserve
    if len(cands) == 1:
        return cands[0], "fuzzy"
    exact = [r for r in cands if _normalize_name(r.get("Club", "")) == norm]
    if len(exact) == 1:
        return exact[0], "exact"
    return None, "ambiguous:" + "|".join(r.get("Club", "") for r in cands)


def _clubelo_entry(meta, rows):
    """Build a strength entry for one resolved ESPN team, or an unresolved marker."""
    slug = meta.get("slug")
    country = LEAGUES.get(slug, {}).get("clubelo")
    if not country:
        return {"name": meta.get("name", ""), "resolved": False, "reason": "league_not_covered"}
    row, method = _clubelo_resolve(meta.get("name", ""), country, rows)
    if not row:
        return {"name": meta.get("name", ""), "resolved": False, "reason": method}
    try:
        elo = round(float(row["Elo"]), 1)
    except (ValueError, TypeError, KeyError):
        elo = None
    return {
        "name": meta.get("name", ""),
        "resolved": True,
        "matched_as": row.get("Club", ""),
        "elo": elo,
        "rank": _fduk_int(row.get("Rank")),
        "country": row.get("Country", ""),
        "level": _fduk_int(row.get("Level")),
        "as_of": row.get("From", ""),
    }


def _local_elo_strength(metas, date_iso, max_seasons, clubelo_covers=True):
    """`get_team_strength` result built from local Elo instead of ClubElo.

    Mirrors the ClubElo response shape so callers need no special case, but
    always reports `source: "local-elo"` — the ratings are computed here, not
    fetched, and the two scales must not be mixed. Because each division is
    rated independently, a comparison across divisions is refused.

    `clubelo_covers=False` means local Elo is the primary source because
    ClubElo has no data for these leagues (Liga MX), not an outage fallback.
    """
    if clubelo_covers:
        why = "ClubElo ratings are temporarily unavailable."
        lead = "ClubElo was unavailable; these ratings are"
    else:
        why = "ClubElo does not cover this league; local Elo is the primary source."
        lead = "ClubElo does not cover this league, so these ratings are"
    pairs = [_local_elo_entry(m, max_seasons, date_iso) for m in metas]
    entries = [e for e, _ in pairs]
    tables = [t for _, t in pairs]
    result = {
        "date": date_iso,
        "teams": entries,
        "source": "local-elo",
        "method": (
            f"Elo over the {max_seasons} football-data.co.uk seasons up to "
            f"{date_iso} (K={_ELO_K:g}, home advantage {_ELO_HOME_ADVANTAGE:g}, "
            f"season regression {_ELO_SEASON_REGRESSION:g})"
        ),
        "fallback_reason": why,
    }
    stale_tables = [
        table
        for table in tables
        if table and table.get("ratings") and not table.get("current_labels")
    ]
    stale_notice = None
    if stale_tables:
        is_live = date_iso >= datetime.now().strftime("%Y-%m-%d")
        period = (
            "Current-season results"
            if is_live
            else f"Results for the season containing {date_iso}"
        )
        stale_notice = (
            f"{period} are unavailable from football-data.co.uk, so these "
            "retained prior-season ratings are stale; current division membership "
            "and rank are not reported."
        )
    resolved = [e for e in entries if e["resolved"]]
    if len(entries) == 2 and len(resolved) == 2:
        if entries[0]["div"] != entries[1]["div"]:
            result["message"] = (
                f"{entries[0]['name']} and {entries[1]['name']} are rated in "
                "different divisions. Local Elo is anchored per division, so the "
                "two ratings are not comparable — no favourite is reported. "
                "ClubElo's cross-league scale is the right tool here; retry when "
                "it is reachable."
            )
            if stale_notice:
                result["message"] = f"{stale_notice} {result['message']}"
            return result
        diff = round(entries[0]["elo"] - entries[1]["elo"], 1)
        result["elo_difference"] = diff
        result["favorite"] = (
            entries[0]["name"] if diff > 0 else entries[1]["name"] if diff < 0 else "even"
        )
        # Probabilities are quoted with entries[0] at home, which is the only
        # reading an Elo gap plus a home advantage supports.
        probs = _local_elo_outcome_probs(diff + _ELO_HOME_ADVANTAGE, tables[0])
        if probs:
            result["outcome_probabilities"] = dict(
                probs, note=f"{entries[0]['name']} at home, empirical for this Elo gap"
            )
    unresolved = [e for e in entries if not e["resolved"]]
    if unresolved:
        names = ", ".join(e["name"] for e in unresolved)
        if all(e.get("reason") == "league_not_covered" for e in unresolved):
            result["message"] = (
                f"Local Elo does not cover {names}'s league — it is built from the "
                f"football-data.co.uk divisions: {_FDUK_H2H_COVERAGE}."
            )
        elif all(e.get("reason") == "no_results_available" for e in unresolved):
            # Both providers down at once. Say so plainly: this is an outage,
            # not a statement about the clubs or their names.
            result["message"] = (
                "ClubElo was unavailable and no football-data.co.uk results could "
                f"be fetched for {names}, so no rating could be computed at all. "
                "Both sources are unreachable — retry later."
            )
        else:
            result["message"] = (
                f"Could not match {names} to a football-data.co.uk team label. This "
                "is a name-resolution gap, not a statement about the club's "
                "strength; a club promoted into the division mid-window may have "
                "too little history to rate."
            )
    elif not result.get("message"):
        result["message"] = (
            f"{lead} computed locally from "
            "football-data.co.uk results played up to the requested date. The "
            "scale is division-local and NOT comparable to ClubElo — only the gap "
            "between two ratings in the same division is meaningful. Check "
            "`games`: a recently promoted club may be rated off very little "
            "history, and each entry's `as_of` is the last match actually counted."
        )
    if stale_notice:
        result["message"] = f"{stale_notice} {result['message']}"
    return result


def get_team_strength(request_data):
    """Team strength (ClubElo Elo rating) for one team, or an Elo comparison of two.

    Free ClubElo snapshot; European clubs only. A strength/fixture-difficulty
    control, not an official result. Names are matched against ClubElo's labels;
    unresolved teams are reported rather than guessed.
    """
    params = request_data.get("params", {})
    ca = params.get("command_attribute", {}) or {}
    team_id = params.get("team_id") or ca.get("team_id", "")
    team_id_2 = params.get("team_id_2") or ca.get("team_id_2", "")
    league_slug = params.get("league_slug") or ca.get("league_slug", "")
    date_iso = params.get("date") or ca.get("date", "") or datetime.now().strftime(
        "%Y-%m-%d"
    )
    # Only consulted by the local-Elo fallback; ClubElo serves a dated snapshot.
    max_seasons = _fduk_int(params.get("max_seasons") or ca.get("max_seasons")) or 10
    max_seasons = max(1, min(max_seasons, 34))
    try:
        datetime.strptime(date_iso, "%Y-%m-%d")
    except (ValueError, TypeError):
        return {
            "teams": [],
            "error": True,
            "message": f"Invalid date '{date_iso}' — use YYYY-MM-DD.",
        }
    tid1 = _resolve_team_id(team_id, params=params)
    if not tid1:
        return {"teams": [], "error": True, "message": "Missing team_id"}
    meta1 = _resolve_espn_team_meta(tid1, league_slug)
    if not meta1:
        return {"teams": [], "message": "Could not resolve team"}
    metas = [meta1]
    tid2 = _resolve_team_id(team_id_2, params={"team_id": team_id_2}) if team_id_2 else None
    if team_id_2 and not tid2:
        return {"teams": [], "error": True, "message": "Could not resolve team_id_2"}
    if tid2:
        meta2 = _resolve_espn_team_meta(tid2, league_slug)
        if not meta2:
            return {"teams": [], "message": "Could not resolve team_id_2"}
        metas.append(meta2)
    leagues = [LEAGUES.get(m.get("slug"), {}) for m in metas]
    if all(lg.get("fduk") and not lg.get("clubelo") for lg in leagues):
        # ClubElo is European-only, so asking it would only ever answer
        # "league not covered". Rate these clubs locally from the start.
        return _local_elo_strength(metas, date_iso, max_seasons, clubelo_covers=False)
    rows = list(csv.DictReader(io.StringIO(_clubelo_fetch_snapshot(date_iso))))
    if not rows:
        # ClubElo unreachable — fall back to ratings computed from the
        # football-data.co.uk results we already fetch. Clearly labelled: the
        # scale is division-local and not comparable to ClubElo's.
        return _local_elo_strength(metas, date_iso, max_seasons)
    entries = [_clubelo_entry(m, rows) for m in metas]
    result = {"date": date_iso, "teams": entries, "source": "clubelo"}
    if (
        len(entries) == 2
        and entries[0]["resolved"]
        and entries[1]["resolved"]
        and entries[0]["elo"] is not None
        and entries[1]["elo"] is not None
    ):
        diff = round(entries[0]["elo"] - entries[1]["elo"], 1)
        result["elo_difference"] = diff
        result["favorite"] = (
            entries[0]["name"]
            if diff > 0
            else entries[1]["name"]
            if diff < 0
            else "even"
        )
    unresolved = [e for e in entries if not e["resolved"]]
    if unresolved:
        names = ", ".join(e["name"] for e in unresolved)
        if all(e.get("reason") == "league_not_covered" for e in unresolved):
            result["message"] = (
                f"ClubElo does not cover {names}'s league — European clubs only."
            )
        else:
            result["message"] = (
                f"Could not resolve on ClubElo: {names}. Note current-date snapshots "
                "can be incomplete in the off-season — pass an in-season `date` for "
                "fuller coverage."
            )
    return result


def _clubelo_fetch_fixtures():
    """Fetch the ClubElo upcoming-fixtures forecast CSV as text (cached), or ''."""
    cache_key = "clubelo:fixtures"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    raw, err = _http_fetch(
        "http://api.clubelo.com/Fixtures",
        headers={"User-Agent": "Mozilla/5.0 (sports-skills)"},
        max_retries=1,
    )
    if err or not raw:
        _cache_set(cache_key, "", ttl=3600)
        return ""
    text = raw.decode("utf-8-sig", errors="replace")
    _cache_set(cache_key, text, ttl=3600)
    return text


def _clubelo_fixture_probs(row):
    """Derive (win, draw, loss) home-perspective probs + top scorelines from a
    ClubElo fixtures row's goal-difference and scoreline columns."""

    def f(col):
        try:
            return float(row.get(col) or 0)
        except (ValueError, TypeError):
            return 0.0

    p_home = f("GD>5") + sum(f(f"GD={i}") for i in range(1, 6))
    p_draw = f("GD=0")
    p_away = f("GD<-5") + sum(f(f"GD=-{i}") for i in range(1, 6))
    scorelines = [
        {"score": c[2:], "prob": round(f(c), 4)}
        for c in row
        if c.startswith("R:") and f(c) > 0
    ]
    scorelines.sort(key=lambda s: s["prob"], reverse=True)
    return round(p_home, 4), round(p_draw, 4), round(p_away, 4), scorelines[:3]


def get_match_forecast(request_data):
    """ClubElo win/draw/loss + scoreline forecast for a team's upcoming fixtures.

    Free ClubElo `/Fixtures` model output (no key). ClubElo forecasts only about a
    week ahead, so results are empty between matchdays or in the off-season. Pass
    `team_id_2` to filter to a specific opponent. European clubs only.
    """
    params = request_data.get("params", {})
    ca = params.get("command_attribute", {}) or {}
    team_id = params.get("team_id") or ca.get("team_id", "")
    team_id_2 = params.get("team_id_2") or ca.get("team_id_2", "")
    league_slug = params.get("league_slug") or ca.get("league_slug", "")
    tid1 = _resolve_team_id(team_id, params=params)
    if not tid1:
        return {"team": {}, "fixtures": [], "error": True, "message": "Missing team_id"}
    meta1 = _resolve_espn_team_meta(tid1, league_slug)
    if not meta1:
        return {"team": {}, "fixtures": [], "message": "Could not resolve team"}
    name1 = meta1["name"]
    name2 = None
    tid2 = _resolve_team_id(team_id_2, params={"team_id": team_id_2}) if team_id_2 else None
    # An opponent that can't be resolved must not silently widen the filter to
    # every upcoming fixture — the caller asked for one specific matchup.
    if team_id_2 and not tid2:
        return {
            "team": {"id": tid1, "name": name1},
            "fixtures": [],
            "error": True,
            "message": "Could not resolve team_id_2",
        }
    if tid2:
        meta2 = _resolve_espn_team_meta(tid2, league_slug)
        if not meta2:
            return {
                "team": {"id": tid1, "name": name1},
                "fixtures": [],
                "message": "Could not resolve team_id_2",
            }
        name2 = meta2["name"]
    rows = list(csv.DictReader(io.StringIO(_clubelo_fetch_fixtures())))
    fixtures = []
    for row in rows:
        home, away = row.get("Home", ""), row.get("Away", "")
        t1_home = _teams_match(name1, home)
        t1_away = _teams_match(name1, away)
        if not (t1_home or t1_away):
            continue
        if name2 and not _teams_match(name2, away if t1_home else home):
            continue
        p_home, p_draw, p_away, scls = _clubelo_fixture_probs(row)
        side = "home" if t1_home else "away"
        fixtures.append(
            {
                "date": row.get("Date", ""),
                "competition": row.get("Country", ""),
                "home_team": {"name": home},
                "away_team": {"name": away},
                "team_side": side,
                "win_prob": p_home if side == "home" else p_away,
                "draw_prob": p_draw,
                "loss_prob": p_away if side == "home" else p_home,
                "likely_scorelines": scls,
            }
        )
    fixtures.sort(key=lambda x: x["date"])
    result = {
        "team": {"id": tid1, "name": name1},
        "fixtures": fixtures,
        "source": "clubelo",
    }
    if name2:
        result["opponent"] = {"id": tid2, "name": name2}
    if not fixtures:
        league1 = LEAGUES.get(meta1.get("slug"), {})
        if league1.get("fduk") and not league1.get("clubelo"):
            # e.g. Liga MX: ClubElo will never list it, but local Elo can.
            result["message"] = (
                f"ClubElo does not forecast {league1.get('name', 'this league')}. "
                "For win/draw/loss probabilities use get_team_strength with the "
                "home side as team_id and the away side as team_id_2 (local Elo, "
                "empirical outcome rates)."
            )
        else:
            result["message"] = (
                f"No ClubElo-forecast fixtures for {name1} in the coming days "
                "(ClubElo forecasts about a week ahead; the league may be between "
                "matchdays or off-season)."
            )
    return result


# --- Enrichment (Understat + ESPN) ---


def get_event_xg(request_data):
    """Get expected goals (xG) data from Understat (5 top leagues)."""
    params = request_data.get("params", {})
    event_id = params.get("event_id") or params.get("command_attribute", {}).get(
        "event_id", ""
    )
    eid = _resolve_event_id(event_id)
    if not eid:
        return {
            "event_id": event_id,
            "teams": [],
            "shots": [],
            "error": True,
            "message": "Missing event_id",
        }
    # Build match context from ESPN
    match_ctx = None
    espn_league, espn_eid = _resolve_espn_event(eid, params)
    if espn_league:
        summary = _espn_summary(espn_league, espn_eid)
        if summary:
            match_ctx = _get_match_context(espn_league, espn_eid, summary)
    if not match_ctx:
        return {
            "event_id": event_id,
            "teams": [],
            "shots": [],
            "message": "Could not resolve match",
        }
    if not match_ctx.get("understat_league"):
        return {
            "event_id": event_id,
            "teams": [],
            "shots": [],
            "message": (
                f"xG data not available for {match_ctx.get('slug', 'this league')}. "
                "Understat covers: EPL, La Liga, Bundesliga, Serie A, Ligue 1"
            ),
            UPGRADE_MARKER: "licensed_data",
        }
    understat_id = _find_understat_match_id(match_ctx)
    if not understat_id:
        season_year = match_ctx.get("season_year", "")
        unavailable = bool(season_year) and (
            _understat_season_matches(match_ctx["understat_league"], season_year) is None
        )
        return {
            "event_id": event_id,
            "teams": [],
            "shots": [],
            "message": (
                "Understat is not answering right now (unreachable or down for maintenance), so xG for "
                "this match could not be looked up. This says nothing about whether the match has xG; "
                "try again later."
                if unavailable
                else "Match not found on Understat"
            ),
        }
    udata = _get_understat_match(understat_id)
    if not udata:
        return {
            "event_id": event_id,
            "teams": [],
            "shots": [],
            "message": "Could not fetch Understat data",
        }
    result = _normalize_understat_xg(udata["shots"], udata["match_info"])
    result["event_id"] = event_id
    result["source"] = "understat"
    return result


def get_event_players_statistics(request_data):
    """Get player-level match statistics from ESPN + Understat xG."""
    params = request_data.get("params", {})
    event_id = params.get("event_id") or params.get("command_attribute", {}).get(
        "event_id", ""
    )
    eid = _resolve_event_id(event_id)
    if not eid:
        return {
            "event_id": event_id,
            "teams": [],
            "error": True,
            "message": "Missing event_id",
        }
    # ESPN primary for player stats
    espn_league, espn_eid = _resolve_espn_event(eid, params)
    summary = None
    if espn_league:
        summary = _espn_summary(espn_league, espn_eid)
    if summary:
        teams = _normalize_espn_summary_players(summary)
        if teams:
            # Enrich with Understat xG if available
            match_ctx = _get_match_context(espn_league, espn_eid, summary)
            if match_ctx and match_ctx.get("understat_league"):
                understat_id = _find_understat_match_id(match_ctx)
                if understat_id:
                    udata = _get_understat_match(understat_id)
                    if udata:
                        uteams = _normalize_understat_players(
                            udata["rosters"], udata["match_info"]
                        )
                        _merge_understat_player_xg(teams, uteams)
            return {"event_id": event_id, "teams": teams}
    return {
        "event_id": event_id,
        "teams": [],
        "message": "Player statistics not available",
    }


def _merge_understat_player_xg(espn_teams, ustat_teams):
    """Merge Understat xG data into ESPN player statistics (in-place)."""
    for espn_t in espn_teams:
        qualifier = espn_t.get("qualifier", "")
        ustat_t = next(
            (u for u in ustat_teams if u.get("qualifier") == qualifier), None
        )
        if not ustat_t:
            continue
        ustat_players = {p["name"].lower(): p for p in ustat_t.get("players", [])}
        for ep in espn_t.get("players", []):
            ep_name = ep.get("name", "").lower()
            up = ustat_players.get(ep_name)
            if not up:
                for uname, upl in ustat_players.items():
                    if _teams_match(ep_name, uname):
                        up = upl
                        break
            if up:
                ep["statistics"]["xg"] = str(up.get("xg", 0))
                ep["statistics"]["xa"] = str(up.get("xa", 0))
                ep["statistics"]["xg_chain"] = str(up.get("xg_chain", 0))
                ep["statistics"]["xg_buildup"] = str(up.get("xg_buildup", 0))
                ep["statistics"]["key_passes"] = str(up.get("key_passes", 0))


def get_missing_players(request_data):
    """Get injured/missing/doubtful players. FPL source for PL."""
    params = request_data.get("params", {})
    season_id = params.get("season_id") or params.get("command_attribute", {}).get(
        "season_id", ""
    )
    league, slug, year = _resolve_season(season_id)
    if not league:
        return {
            "season_id": season_id,
            "teams": [],
            "error": True,
            "message": f"Unknown season: {season_id}",
        }
    # FPL path (PL only)
    if league.get("fpl"):
        bootstrap = _get_fpl_bootstrap()
        if bootstrap:
            return _build_missing_players_from_fpl(bootstrap, season_id)
    return {
        "season_id": season_id,
        "teams": [],
        "message": "Missing player data only available for Premier League (via FPL)",
        UPGRADE_MARKER: "licensed_data",
    }


def get_season_transfers(request_data):
    """Get season transfers. Transfermarkt ceapi when tm_player_ids provided."""
    params = request_data.get("params", {})
    season_id = params.get("season_id") or params.get("command_attribute", {}).get(
        "season_id", ""
    )
    tm_player_ids = params.get("tm_player_ids") or params.get(
        "command_attribute", {}
    ).get("tm_player_ids", [])
    if not tm_player_ids:
        return {
            "season_id": season_id,
            "transfers": [],
            "message": "Transfers require tm_player_ids parameter (list of Transfermarkt player IDs)",
        }
    league, slug, year = _resolve_season(season_id)
    all_transfers = []
    for tm_id in tm_player_ids[:50]:
        history = _tm_transfer_history(str(tm_id))
        if not history:
            continue
        transfers_raw = history.get("transfers", history.get("transferHistory", []))
        if isinstance(transfers_raw, list):
            for t in transfers_raw:
                normalized = _normalize_tm_transfer(t, str(tm_id))
                if year and normalized.get("date"):
                    try:
                        t_year = int(normalized["date"][:4])
                        if abs(t_year - year) > 1:
                            continue
                    except (ValueError, TypeError):
                        pass
                all_transfers.append(normalized)
    return {"season_id": season_id, "transfers": all_transfers}


def get_player_profile(request_data):
    """Get player profile. FPL for PL, Transfermarkt enrichment."""
    params = request_data.get("params", {})
    player_id = params.get("player_id") or params.get("command_attribute", {}).get(
        "player_id", ""
    )
    fpl_id = params.get("fpl_id") or params.get("command_attribute", {}).get(
        "fpl_id", ""
    )
    pid = _resolve_player_id(player_id)
    player = {}
    # FPL enrichment
    if fpl_id:
        bootstrap = _get_fpl_bootstrap()
        if bootstrap:
            for fp in bootstrap.get("elements", []):
                if str(fp.get("id")) == str(fpl_id) or str(fp.get("code")) == str(
                    fpl_id
                ):
                    if not player:
                        player = _normalize_fpl_player_as_profile(fp)
                    player["fpl_data"] = _normalize_fpl_player_enrichment(fp)
                    break
    elif not player and pid:
        # Try to find in FPL by matching code (FPL code == PL player code)
        bootstrap = _get_fpl_bootstrap()
        if bootstrap:
            for fp in bootstrap.get("elements", []):
                if str(fp.get("code")) == str(pid):
                    player = _normalize_fpl_player_as_profile(fp)
                    player["fpl_data"] = _normalize_fpl_player_enrichment(fp)
                    break
    # ESPN profile fallback — when player_id (ESPN athlete ID) is provided
    if not player and pid:
        _espn_profile_slugs = [
            "eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "bra.1", "usa.1",
            "ned.1", "por.1", "mex.1", "arg.1", "eng.2", "ita.2", "sco.1", "bel.1",
        ]
        for slug in _espn_profile_slugs:
            url = (
                f"https://site.api.espn.com/apis/common/v3/sports/soccer"
                f"/{slug}/athletes/{pid}"
            )
            raw, err = _http_fetch(
                url, headers={"User-Agent": _USER_AGENT},
                rate_limiter=_espn_rate_limiter, max_retries=0,
            )
            if err:
                continue
            try:
                data = json.loads(raw.decode())
            except (json.JSONDecodeError, ValueError):
                continue
            ath = data.get("athlete", {})
            if ath.get("id"):
                pos = ath.get("position", {})
                team_info = ath.get("team", {})
                player = {
                    "id": str(ath.get("id", "")),
                    "espn_athlete_id": str(ath.get("id", "")),
                    "name": ath.get("displayName", ath.get("fullName", "")),
                    "first_name": ath.get("firstName", ""),
                    "last_name": ath.get("fullName", "").split()[-1]
                    if ath.get("fullName")
                    else "",
                    "position": pos.get("displayName", pos.get("name", ""))
                    if isinstance(pos, dict)
                    else str(pos),
                    "shirt_number": ath.get("jersey", ""),
                    "age": ath.get("age"),
                    "nationality": ath.get("citizenship", ""),
                    "height": ath.get("displayHeight", ""),
                    "weight": ath.get("displayWeight", ""),
                    "team": team_info.get("displayName", ""),
                    "team_id": str(team_info.get("id", "")),
                    # ESPN serves a player under any league's address and names their own.
                    "league": _as_dict(data.get("league")).get("slug") or None,
                    "league_name": _as_dict(data.get("league")).get("name", ""),
                    "photo": ath.get("headshot", {}).get("href", "")
                    if isinstance(ath.get("headshot"), dict)
                    else "",
                }
                break
    # Transfermarkt enrichment
    tm_id = _resolve_tm_player_id(params)
    if tm_id:
        mv_data = _tm_market_value(tm_id)
        if mv_data and isinstance(mv_data, dict):
            mv_list = mv_data.get("list", mv_data.get("marketValueDevelopment", []))
            if isinstance(mv_list, list) and mv_list:
                player["market_value"] = _normalize_tm_market_value(mv_list[-1])
                player["market_value_history"] = [
                    _normalize_tm_market_value(entry) for entry in mv_list
                ]
        th_data = _tm_transfer_history(tm_id)
        if th_data and isinstance(th_data, dict):
            th_list = th_data.get("transfers", th_data.get("transferHistory", []))
            if isinstance(th_list, list) and th_list:
                player["transfer_history"] = [
                    _normalize_tm_transfer(t, tm_id) for t in th_list
                ]
    if not player:
        return {
            "player": {},
            "message": "Player not found. Provide player_id, fpl_id, or tm_player_id.",
        }
    return {"player": player}


def _stat_number(value):
    """ESPN's ``"9"`` / ``9.0`` / ``"0.4"`` -> 9 / 9 / 0.4; anything else unchanged."""
    if isinstance(value, bool):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return int(number) if number.is_integer() else number


#: Stats ``league_totals`` keeps from ESPN's core athlete statistics, by ESPN name.
_LEAGUE_TOTAL_STATS = (
    "appearances",
    "starts",
    "subIns",
    "subOuts",
    "minutes",
    "totalGoals",
    "goalAssists",
    "totalShots",
    "shotsOnTarget",
    "penaltyKickGoals",
    "headedGoals",
    "shotAssists",
    "totalPasses",
    "accuratePasses",
    "foulsCommitted",
    "foulsSuffered",
    "offsides",
    "yellowCards",
    "redCards",
)


def _season_totals(statistics):
    """Per-competition totals from the overview's ``statistics.splits``, plus their sum."""
    statistics = _as_dict(statistics)
    names = statistics.get("names") or []
    competitions = []
    all_competitions = {}
    for split in statistics.get("splits") or []:
        split = _as_dict(split)
        stats = {name: _stat_number(value) for name, value in zip(names, split.get("stats") or [])}
        competitions.append(
            {
                "competition": split.get("displayName", ""),
                "league": split.get("leagueSlug", ""),
                "team_id": str(split.get("teamId", "")),
                "stats": stats,
            }
        )
        for name, value in stats.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                all_competitions[name] = all_competitions.get(name, 0) + value
    return {
        "stat_names": list(names),
        "stat_display_names": list(statistics.get("displayNames") or []),
        "competitions": competitions,
        "all_competitions": all_competitions,
    }


def _league_totals(player_id, league, season):
    """One league season's totals from ESPN's core athlete statistics -> (totals, warning)."""
    url = (
        f"https://sports.core.api.espn.com/v2/sports/soccer/leagues/{league}"
        f"/seasons/{season}/types/1/athletes/{player_id}/statistics"
    )
    raw, err = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter)
    if err:
        return None, f"league_totals unavailable: ESPN has no {league} {season} statistics for this player ({err.get('message', 'request failed')})."
    try:
        data = json.loads(raw.decode())
    except (json.JSONDecodeError, ValueError):
        return None, "league_totals unavailable: ESPN returned invalid JSON."
    found = {}
    for category in _as_dict(_as_dict(data).get("splits")).get("categories") or []:
        for stat in _as_dict(category).get("stats") or []:
            stat = _as_dict(stat)
            if stat.get("name") in _LEAGUE_TOTAL_STATS and stat.get("name") not in found:
                found[stat["name"]] = _stat_number(stat.get("value"))
    if not found:
        return None, f"league_totals unavailable: ESPN's {league} {season} statistics for this player are empty."
    return {"league": league, "season": season, "stats": {n: found[n] for n in _LEAGUE_TOTAL_STATS if n in found}}, None


def _is_domestic_league(code):
    """ESPN also lists national divisions outside our directory, such as ksa.1."""
    if not isinstance(code, str):
        return False
    if code in _DOMESTIC_LEAGUES:
        return True
    if code.partition(".")[0] in ("afc", "caf", "ofc", "uefa", "fifa", "concacaf", "conmebol"):
        return False
    return re.fullmatch(r"[a-z]{3}(?:\.w)?\.[1-9]\d*", code) is not None


def _player_league(player_id, overview, competitions):
    """Prefer a current domestic league or club to the order of the season splits."""
    # The overview usually only names each split's team. The profile names the current
    # club and league independently of the league used in the URL.
    url = f"https://site.api.espn.com/apis/common/v3/sports/soccer/eng.1/athletes/{player_id}"
    raw, err = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter, max_retries=0)
    profile = {}
    if not err and raw:
        try:
            profile = _as_dict(json.loads(raw))
        except ValueError:
            pass  # A failed profile lookup still leaves the overview's splits.
    current = _as_dict(profile.get("league")).get("slug")
    if _is_domestic_league(current):
        return current, None
    team = _as_dict(_as_dict(profile.get("athlete")).get("team")).get("id")
    if not team:
        fallback = _as_dict(overview.get("league")).get("slug")
        if _is_domestic_league(fallback):
            return fallback, None
    leagues = []
    team_leagues = []
    for split in competitions:
        code = split["league"]
        if not _is_domestic_league(code):
            continue
        if code not in leagues:
            leagues.append(code)
        if team and split["team_id"] == str(team) and code not in team_leagues:
            team_leagues.append(code)
    if team and leagues and not team_leagues:
        return None, f"No domestic split matched the current team. ESPN lists {', '.join(leagues)} for other clubs."
    if team_leagues:
        leagues = team_leagues
    if not leagues:
        return None, None
    if len(leagues) > 1:
        return None, f"Current league unclear. ESPN lists {', '.join(leagues)}. Pass league_slug to select a league."
    if not profile:
        return leagues[0], f"Profile unavailable. Using the only domestic league in ESPN's overview: {leagues[0]}."
    return leagues[0], None


def get_player_season_stats(request_data):
    """A player's season: totals per competition, league totals, and the last ~5 matches.

    From ESPN's athlete overview: ``season_totals`` (each competition's starts,
    goals, assists, shots, cards and fouls this season, and their sum across all
    competitions) and ``matches`` (ESPN's "Last 5 Matches" across competitions, each
    with its date, competition and opponent). From ESPN's core statistics:
    ``league_totals`` for the requested league's current season (appearances,
    starts, sub-ins, minutes, goals, assists, shots...); if that read fails the
    call still answers, with a warning. ``league_slug`` accepts the sports-skills
    slug (``serie-a-brazil``) or ESPN's code (``bra.1``); without it the player's own
    domestic league is read.
    """
    params = request_data.get("params", {})
    player_id = params.get("player_id") or params.get("command_attribute", {}).get(
        "player_id", ""
    )
    asked_league = str(params.get("league_slug") or params.get("command_attribute", {}).get("league_slug") or "").strip()

    if not player_id:
        return {"error": True, "message": "player_id is required (ESPN athlete ID)"}

    # Every other command takes the sports-skills league slug (``serie-a-brazil``); the
    # ESPN overview URL needs ESPN's own code (``bra.1``). Accept both.
    league_slug = _espn_league_code(asked_league or "eng.1")

    cache_key = f"football_player_season:{player_id}:{league_slug if asked_league else 'own'}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    url = (
        f"https://site.web.api.espn.com/apis/common/v3/sports/soccer"
        f"/{league_slug}/athletes/{player_id}/overview"
    )
    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(url, headers=headers, rate_limiter=_espn_rate_limiter)
    if err:
        return err

    try:
        data = json.loads(raw.decode())
    except (json.JSONDecodeError, ValueError):
        return {"error": True, "message": "ESPN returned invalid JSON"}
    if not isinstance(data, dict):
        return {"error": True, "message": "ESPN returned an unreadable player overview"}

    season_totals = _season_totals(data.get("statistics"))
    warnings = []
    if not asked_league:
        league_slug, warning = _player_league(player_id, data, season_totals["competitions"])
        if warning:
            warnings.append(warning)
    # The league's split is named for its season ("2026 Futebol Brasileiro",
    # "2025-26 English Premier League"); ESPN's core API files it under the first year.
    season = None
    for competition in season_totals["competitions"]:
        found = re.match(r"(\d{4})", competition["competition"] or "")
        if league_slug and competition["league"] == league_slug and found:
            season = int(found.group(1))
            break
    if season is None:
        league_totals = None
        listed = ", ".join(c["competition"] or "" for c in season_totals["competitions"]) or "none"
        reason = f"the player has no {league_slug} season" if league_slug else "no domestic league identified"
        warnings.append(
            f"league_totals unavailable: {reason} in ESPN's overview. "
            f"Competitions listed: {listed}."
        )
    else:
        league_totals, warning = _league_totals(player_id, league_slug, season)
        if warning:
            warnings.append(warning)

    # Parse gameLog from overview
    game_log = _as_dict(data.get("gameLog"))
    stats_blocks = game_log.get("statistics")
    if not stats_blocks or not isinstance(stats_blocks, list):
        result = {
            "player_id": str(player_id),
            "league": league_slug,
            "matches": [],
            "season_totals": season_totals,
            "league_totals": league_totals,
            "message": "No recent matches available for this player.",
        }
        if warnings:
            result["warnings"] = warnings
        return result

    stat_block = _as_dict(stats_blocks[0])
    labels = stat_block.get("labels") or []
    names = stat_block.get("names") or []
    display_names = stat_block.get("displayNames") or []

    # Build per-match entries
    matches = []
    events_data = stat_block.get("events") or []
    events_meta = _as_dict(game_log.get("events"))

    for ev in events_data if isinstance(events_data, list) else []:
        ev = _as_dict(ev)
        event_id = str(ev.get("eventId", ""))
        stats_raw = ev.get("stats") or []

        # Map stats to named keys
        stats = {}
        for i, val in enumerate(stats_raw):
            key = names[i] if i < len(names) else (labels[i] if i < len(labels) else f"stat_{i}")
            stats[key] = val

        match_entry = {"event_id": event_id, "stats": stats}

        # Add event metadata (date, competition, opponent, links) if available
        meta = _as_dict(events_meta.get(event_id))
        if meta:
            opponent = _as_dict(meta.get("opponent"))
            home = meta.get("homeTeamId") is not None and meta.get("homeTeamId") != opponent.get("id")
            match_entry.update(
                {
                    "game_date": meta.get("gameDate", ""),
                    "competition": meta.get("leagueName") or meta.get("leagueShortName") or "",
                    "opponent": opponent.get("abbreviation", ""),
                    "opponent_name": opponent.get("displayName", ""),
                    "home_away": "home" if home else "away",
                    "result": meta.get("gameResult", ""),
                    "score": meta.get("score", ""),
                }
            )
            for link in meta.get("links") or []:
                link = _as_dict(link)
                if "summary" in (link.get("rel") or []):
                    match_entry["link"] = link.get("href", "")
                    break

        matches.append(match_entry)

    result = {
        "player_id": str(player_id),
        "league": league_slug,
        "stat_columns": labels,
        "stat_names": names,
        "stat_display_names": display_names,
        "matches": matches,
        "count": len(matches),
        "season_totals": season_totals,
        "league_totals": league_totals,
    }
    if warnings:
        result["warnings"] = warnings
    else:
        _cache_set(cache_key, result, ttl=600)
    return result


# ============================================================
# Player Search (Transfermarkt + ESPN)
# ============================================================


def _tm_search_players(query, limit=5):
    """Search Transfermarkt quick-search page for players.

    Returns a list of dicts with tm_player_id, name, position, club, etc.
    Parses the HTML search results page (no JSON API available for search).
    """
    import html as html_mod

    if not _tm_rate_limiter.try_acquire():
        # Two reads a minute are allowed. The ESPN results stand on their own, so never wait 30 seconds:
        # the read keeps the token it took here, and is not tried again, which would need another.
        return []
    encoded_query = urllib.parse.quote_plus(query)
    url = (
        f"https://www.transfermarkt.com/schnellsuche/ergebnis/"
        f"schnellsuche?query={encoded_query}"
    )
    raw, err = _http_fetch(
        url,
        headers={"User-Agent": _USER_AGENT, "Accept": "text/html"},
        max_retries=0,
    )
    if err or not raw:
        logger.debug("TM search failed for %r: %s", query, err)
        return []

    page = raw.decode("utf-8", errors="replace")

    results = []
    # Each player row has an inline-table with player link + club,
    # followed by a <td> with the position.
    for m in re.finditer(
        r'<table class="inline-table">(.*?)</table>\s*</td>\s*<td[^>]*>([^<]*)</td>',
        page,
        re.DOTALL,
    ):
        block = m.group(1)
        position = m.group(2).strip()

        player_link = re.search(
            r'href="/([^"]+)/profil/spieler/(\d+)"[^>]*>([^<]+)</a>', block
        )
        if not player_link:
            continue
        slug, tm_id, name = player_link.groups()
        name = html_mod.unescape(name.strip())

        club_link = re.search(
            r'<a title="([^"]+)" href="/[^"]+/startseite/verein/(\d+)">', block
        )
        club_name = html_mod.unescape(club_link.group(1)) if club_link else ""
        club_id = club_link.group(2) if club_link else ""

        results.append(
            {
                "name": name,
                "tm_player_id": tm_id,
                "position": position,
                "club": club_name,
                "tm_club_id": club_id,
            }
        )
        if len(results) >= limit:
            break

    return results


def _espn_search_players(query, limit=5):
    """Search ESPN for football/soccer players by name.

    Returns a list of dicts with espn_athlete_id, name, league, team info.
    """
    encoded_query = urllib.parse.quote_plus(query)
    url = (
        f"https://site.api.espn.com/apis/common/v3/search"
        f"?query={encoded_query}&type=player&sport=soccer&limit={limit}"
    )
    raw, err = _http_fetch(
        url,
        headers={"User-Agent": _USER_AGENT},
        rate_limiter=_espn_rate_limiter,
        max_retries=1,
    )
    if err or not raw:
        logger.debug("ESPN search failed for %r: %s", query, err)
        return []

    try:
        data = json.loads(raw.decode())
    except (json.JSONDecodeError, ValueError):
        return []

    results = []
    for item in data.get("items", []):
        if item.get("type") != "player":
            continue
        league_rels = item.get("leagueRelationships", [])
        league_slug = ""
        league_name = ""
        if league_rels:
            core = league_rels[0].get("core", {})
            league_slug = core.get("slug", "")
            league_name = core.get("displayName", "")
        results.append(
            {
                "espn_athlete_id": item.get("id", ""),
                "name": item.get("displayName", ""),
                "league": league_slug,
                "league_name": league_name,
            }
        )
        if len(results) >= limit:
            break

    return results


def search_player(request_data):
    """Search for a football player by name.

    Searches Transfermarkt and ESPN simultaneously to return player IDs
    that can be used with get_player_profile and get_season_transfers.
    """
    params = request_data.get("params", {})
    query = params.get("query") or params.get("command_attribute", {}).get("query", "")
    if not query:
        return {"results": [], "error": True, "message": "Missing query"}
    limit = 5

    # Search both sources
    tm_results = _tm_search_players(query, limit=limit)
    espn_results = _espn_search_players(query, limit=limit)

    # Merge: pair TM and ESPN results by name similarity
    merged = []
    used_espn = set()

    for tm in tm_results:
        entry = {
            "name": tm["name"],
            "tm_player_id": tm["tm_player_id"],
            "position": tm["position"],
            "club": tm["club"],
            "tm_club_id": tm["tm_club_id"],
            "espn_athlete_id": "",
            "league": "",
            "league_name": "",
        }
        # Try to match with an ESPN result
        tm_lower = _normalize_name(tm["name"])
        for i, espn in enumerate(espn_results):
            if i in used_espn:
                continue
            espn_lower = _normalize_name(espn["name"])
            if tm_lower == espn_lower or tm_lower in espn_lower or espn_lower in tm_lower:
                entry["espn_athlete_id"] = espn["espn_athlete_id"]
                entry["league"] = espn["league"]
                entry["league_name"] = espn["league_name"]
                used_espn.add(i)
                break
        merged.append(entry)

    # Add unmatched ESPN results
    for i, espn in enumerate(espn_results):
        if i in used_espn:
            continue
        merged.append(
            {
                "name": espn["name"],
                "tm_player_id": "",
                "position": "",
                "club": "",
                "tm_club_id": "",
                "espn_athlete_id": espn["espn_athlete_id"],
                "league": espn["league"],
                "league_name": espn["league_name"],
            }
        )

    return {"results": merged[:limit]}


def get_player_game_log(request_data):
    """One player's matches in one league and season, from ESPN's athlete gamelog.

    Unlike get_player_season_stats (season totals and ESPN's last ~5 matches
    across competitions), the league is required and every one of that league's
    matches is returned, each dated. Never defaults to a league.
    """
    params = dict(request_data.get("params", {}))
    league_slug = str(params.pop("league_slug", None) or "").strip()
    if not league_slug:
        return {
            "error": True,
            "message": "league_slug is required: the sports-skills slug (premier-league) or ESPN's code (usa.1).",
        }
    league = _espn_league_code(league_slug)
    # ESPN splits a soccer season across two logs (with and without ?season=):
    # espn_player_game_log reads both and keeps only this league's matches.
    return espn_player_game_log(f"soccer/{league}", params, league=league)
