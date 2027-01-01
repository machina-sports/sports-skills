"""Shared ESPN HTTP infrastructure for US sports modules.

Provides caching, rate limiting, retry logic, and parameterized
ESPN API request functions. Used by nfl, nba, nhl, mlb, wnba modules.
"""

from __future__ import annotations

import collections
import datetime
import functools
import gzip
import html
import json
import logging
import math
import os
import queue
import re
import socket
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from contextvars import ContextVar, copy_context
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from zoneinfo import ZoneInfo

from sports_skills import _replay, _tls
from sports_skills._shaping import ShapingError, shape_rows

logger = logging.getLogger("sports_skills._espn_base")


# ============================================================
# ESPN Status Map (common across all US sports)
# ============================================================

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
    "STATUS_END_PERIOD": "period_break",
    "STATUS_DELAYED": "delayed",
    "STATUS_RAIN_DELAY": "delayed",
    "STATUS_FIRST_HALF": "1st_half",
    "STATUS_SECOND_HALF": "2nd_half",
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
# Rate Limiter (Token Bucket)
# ============================================================

_request_deadline = ContextVar("espn_request_deadline", default=None)

#: When a schedule or scoreboard in progress has to be done, however many pages it reads. See ``within_schedule_time``.
_schedule_deadline = ContextVar("espn_schedule_deadline", default=None)
_SCHEDULE_SECONDS = 12


def within_schedule_time(read):
    """Give a connector's team schedule, or its schedule or scoreboard of a day, twelve seconds in all.

    Each read has its own limits, three seconds and then twice thirty: with ESPN hanging, one schedule took 66 seconds.
    A read is still asked again, with what is left of the time.
    """

    @functools.wraps(read)
    def limited(request_data):
        token = _schedule_deadline.set(time.monotonic() + _SCHEDULE_SECONDS)
        try:
            return read(request_data)
        finally:
            _schedule_deadline.reset(token)

    return limited



def espn_with_deadline(deadline, read, *args, **kwargs):
    """Bound one worker's nested ESPN requests without changing other callers."""
    if time.monotonic() >= deadline:
        raise TimeoutError("ESPN read budget exhausted")
    token = _request_deadline.set(deadline)
    try:
        return read(*args, **kwargs)
    finally:
        _request_deadline.reset(token)


class RateLimiter:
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
            raise TimeoutError("ESPN rate limit exceeds remaining budget")
        time.sleep(delay)
        self.acquire()


# One day's scoreboards of every league are read at once; a longer run of reads stays at two a second.
_espn_rate_limiter = RateLimiter(max_tokens=8, refill_rate=2.0)


# ============================================================
# HTTP Helpers — Retry, Error Handling
# ============================================================


def _default_user_agent():
    """Build the outbound User-Agent for ESPN requests.

    The interpreter version is derived rather than hardcoded so the string never
    misreports the client. Operators can override it via
    ``SPORTS_SKILLS_USER_AGENT`` without waiting on a release.
    """
    override = os.environ.get("SPORTS_SKILLS_USER_AGENT")
    if override:
        return override
    try:
        pkg_version = _pkg_version("sports-skills")
    except PackageNotFoundError:
        pkg_version = "dev"
    return (
        f"Python-urllib/{sys.version_info.major}.{sys.version_info.minor}"
        f" (+sports-skills/{pkg_version}; https://github.com/machina-sports/sports-skills)"
    )


_USER_AGENT = _default_user_agent()

_RETRYABLE_CODES = {429, 500, 502, 503, 504}

# Both hosts serve the identical /apis/site/v2/sports/... surface — same paths,
# same query semantics, same response shape — so the second is a drop-in mirror
# when the first refuses a request.
_SITE_API_HOSTS = ("site.api.espn.com", "site.web.api.espn.com")

# Status codes where a different host may still serve the request. A 404 is not
# included: a missing resource is missing on every host.
_HOST_FALLBACK_CODES = {401, 403, 451}

_MAX_RETRIES = 2
_RETRY_BASE_DELAY = 1.0
_RETRY_MAX_DELAY = 4.0
_FIRST_TRY_TIMEOUT = 3  # seconds to connect and get the reply's headers on a first ESPN try
_DEFAULT_TIMEOUT = 30  # seconds, when the caller does not name a limit
#: Default ``timeout``: tells "no limit named" apart from an explicit ``timeout=30``.
_UNSET = object()


def _unwrap_json_error(text):
    """Pull the human-readable sentence out of a JSON error envelope.

    Upstream 4xx bodies are JSON like ``{"error":{"message":"No stats found.",
    "code":404}}``. Handed to an agent verbatim that reads as data rather than as
    a failure, so lift the message out and drop the wrapper.
    """
    if not text.lstrip().startswith(("{", "[")):
        return None
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None
    seen = payload
    for _ in range(4):
        if isinstance(seen, list):
            seen = seen[0] if seen else None
        if not isinstance(seen, dict):
            break
        for key in ("message", "detail", "error_description", "reason"):
            value = seen.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        seen = seen.get("error") or seen.get("errors")
    return None


def _summarize_http_error(code, url, body):
    """Collapse an upstream error body into one informative line.

    Upstream error responses are HTML pages. Passing them through as ``message``
    is useless to a calling agent, so reduce them to the status, the host, the
    page title, and any provider reference id worth quoting in a support report.
    """
    host = urllib.parse.urlsplit(url).netloc or "upstream"
    text = html.unescape((body or "").strip())
    if not text:
        return f"HTTP {code} from {host}"
    head = text[:200].lstrip().lower()
    if not (head.startswith(("<!doctype", "<html")) or "<html" in head):
        detail = _unwrap_json_error(text)
        return f"HTTP {code} from {host}: {detail}" if detail else text[:300]
    parts = [f"HTTP {code} from {host}"]
    title = re.search(r"<title>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    if title and title.group(1).strip():
        parts.append(title.group(1).strip())
    ref = re.search(r"Reference\s*#\s*([\w.-]+)", text)
    if ref:
        parts.append(f"reference {ref.group(1)}")
    return " — ".join(parts)


def _is_retryable(exc):
    """Check if an exception is worth retrying (transient failures only)."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in _RETRYABLE_CODES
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
    ssl_context=None,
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
            ssl_context=ssl_context,
        ),
    )


def _live_http_fetch(
    url,
    headers=None,
    rate_limiter=None,
    timeout=_UNSET,
    max_retries=_MAX_RETRIES,
    decode_gzip=False,
    ssl_context=None,
):
    """Core HTTP fetch with retry + exponential backoff.

    Returns (data_bytes, None) on success or (None, error_dict) on failure.
    Only retries on transient errors (5xx, 429, timeouts, connection errors).
    Client errors (4xx except 429) fail immediately.
    An ESPN read that gets no reply within three seconds is asked again at once:
    ESPN usually starts answering in a tenth of a second. A reply that has started
    is read to the end with the full limit, so a large or slow page is not asked twice.
    A caller that names its own ``timeout`` (even 30) expects a slow page, and keeps it.
    """
    deadline = _request_deadline.get()
    if deadline is not None:
        max_retries = 0
    schedule_deadline = _schedule_deadline.get()
    out_of_time = {"error": True, "message": f"ESPN did not answer within {_SCHEDULE_SECONDS} seconds"}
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
                raise TimeoutError("ESPN read budget exhausted")
        if schedule_deadline is not None:
            timeout = min(timeout, schedule_deadline - time.monotonic())
            if timeout <= 0:
                return None, out_of_time
        # Only the wait for the reply to start is short; see _allow_full_read.
        short = quick_first_try and attempt == 0
        limit = min(_FIRST_TRY_TIMEOUT, timeout) if short else timeout
        req = urllib.request.Request(url)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=limit, context=ssl_context or _tls.shared_context()) as resp:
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

        if short and _is_timeout(error):
            continue
        if attempt < max_retries:
            delay = min(_RETRY_BASE_DELAY * (2**attempt), _RETRY_MAX_DELAY)
            if isinstance(last_error, dict) and last_error.get("status_code") == 429:
                delay = min(delay * 2, _RETRY_MAX_DELAY * 2)
            if schedule_deadline is not None and time.monotonic() + delay >= schedule_deadline:
                return None, out_of_time if _is_timeout(error) else last_error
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


# ============================================================
# ESPN API Request Functions (parameterized by sport)
# ============================================================


#: Set to a list by a caller that needs the scoreboard pages as ESPN sent them, before normalizing: a
#: normalized event defaults a missing score to "0". Each scoreboard page read is appended.
scoreboard_pages = ContextVar("espn_scoreboard_pages", default=None)


_PLAIN_SCORE = re.compile(r"[0-9]+")


def plain_score(value):
    """A score as its whole-number text, or None when ESPN sent none: left out, blank, or not a plain number.

    ``{"value": 7}`` and ``{"displayValue": "7"}`` are 7; ``"N/A"``, ``"2.0"``, ``[]`` and ``False`` are none.
    """
    if isinstance(value, dict):
        value = value.get("displayValue") if value.get("displayValue") is not None else value.get("value")
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value) if value >= 0 else None
    if isinstance(value, str) and _PLAIN_SCORE.fullmatch(value.strip()):
        return value.strip()
    return None


def play_began(event):
    """Whether an ESPN scoreboard event says play began: a period under way, or a period's score on the board."""
    comps = event.get("competitions") if isinstance(event, dict) else None
    comp = comps[0] if isinstance(comps, list) and comps and isinstance(comps[0], dict) else {}
    status = comp.get("status") if isinstance(comp.get("status"), dict) else (event or {}).get("status")
    period = status.get("period") if isinstance(status, dict) else None
    if isinstance(period, (int, float)) and not isinstance(period, bool) and period > 0:
        return True
    sides = comp.get("competitors") if isinstance(comp.get("competitors"), list) else []
    return any(isinstance(side, dict) and side.get("linescores") for side in sides)


def _keep_scoreboard(resource, data):
    pages = scoreboard_pages.get()
    if pages is not None and resource == "scoreboard" and isinstance(data, dict):
        pages.append(data)


def espn_request(sport_path, resource="scoreboard", params=None, max_retries=_MAX_RETRIES, *, cache=True):
    """ESPN public site API request. Rate-limited and cached.

    Args:
        sport_path: e.g. "football/nfl", "basketball/nba", "hockey/nhl"
        resource: API resource, e.g. "scoreboard", "teams", "teams/12/roster"
        params: Optional query parameters dict.
        max_retries: Set to 0 for exploratory/probing requests.
        cache: Set to False when decoded JSON alone does not establish a usable response.
    """
    cache_key = f"espn:{sport_path}:{resource}:{json.dumps(params or {}, sort_keys=True)}"
    cached = _cache_get(cache_key) if cache else None
    if cached is not None:
        _keep_scoreboard(resource, cached)
        return cached
    query = "?" + urllib.parse.urlencode(params) if params else ""
    headers = {"User-Agent": _USER_AGENT}
    err = None
    for host in _SITE_API_HOSTS:
        url = f"https://{host}/apis/site/v2/sports/{sport_path}/{resource}{query}"
        raw, err = _http_fetch(url, headers=headers, rate_limiter=_espn_rate_limiter, max_retries=max_retries)
        if err:
            # Only worth another host when this one refused to serve us at all.
            # A 404 means the resource genuinely does not exist anywhere.
            if err.get("status_code") in _HOST_FALLBACK_CODES:
                logger.debug("HTTP %s from %s; trying mirror host", err.get("status_code"), host)
                continue
            return err
        try:
            data = json.loads(raw.decode())
            if cache:
                _cache_set(cache_key, data, ttl=120)
            _keep_scoreboard(resource, data)
            return data
        except (json.JSONDecodeError, ValueError):
            return {"error": True, "message": "ESPN returned invalid JSON"}
    return err


#: ``season_type`` values accepted by team schedules -> ESPN ``seasontype`` codes.
_SCHEDULE_SEASON_TYPES = {
    "preseason": ("1",),
    "1": ("1",),
    "regular": ("2",),
    "2": ("2",),
    "postseason": ("3",),
    "playoffs": ("3",),
    "3": ("3",),
    "playin": ("5",),
    "play-in": ("5",),
    "5": ("5",),
}


def espn_team_schedule(sport_path, team_id, season=None, season_type=None, all_types=("2", "3")):
    """ESPN team schedule, optionally for a given season type.

    ESPN's ``teams/{id}/schedule`` returns regular-season games only unless
    ``seasontype=3`` is sent, so playoff/bowl/tournament games are missed.
    ``season_type`` is ``regular``, ``postseason`` (alias ``playoffs``),
    ``preseason``, ``playin`` (NBA play-in, ESPN type 5), ``all`` (the
    ``all_types`` codes, merged in date order) or an ESPN code 1/2/3/5.
    Omitted, the request is unchanged (no ``seasontype``). Returns the raw ESPN
    payload with ``events`` merged across season types, or an error dict.
    """
    params = {}
    if season:
        params["season"] = season
    if season_type is None or season_type == "":
        codes = (None,)
    else:
        key = str(season_type).strip().lower()
        codes = tuple(all_types) if key == "all" else _SCHEDULE_SEASON_TYPES.get(key)
        if codes is None:
            return {
                "error": True,
                "message": (
                    f"Unknown season_type '{season_type}'. Use one of: "
                    "regular, postseason, preseason, playin, all (or ESPN codes 1, 2, 3, 5)."
                ),
            }
    pages = []
    for code in codes:
        req = dict(params)
        if code:
            req["seasontype"] = code
        data = espn_request(sport_path, f"teams/{team_id}/schedule", req or None)
        if isinstance(data, dict) and data.get("error"):
            return data
        pages.append(data)
    return merge_schedule_pages(pages, team_id, season, codes)


def _schedule_id(value):
    if type(value) not in (str, int) or not str(value).strip():
        raise ValueError("Missing event or team identity")
    return str(value)


def merge_schedule_pages(pages, team_id, season=None, codes=(), mixed_seasons=False):
    """Merge independent schedule reads. Do not let an earlier row mask a conflicting result.

    ``mixed_seasons`` accepts rows filed under different years, as when results
    are from one season and fixtures from the next. A named ``season`` still
    has to be the one the provider answered for.
    """
    rows = {}
    phases = {_STANDINGS_SEASON_TYPES[code] for code in codes if code}
    observed_year = season
    try:
        for page in pages:
            if isinstance(page, dict) and page.get("error"):
                return page
            if incomplete_page(page):
                raise ValueError
            if str(page.get("team", {}).get("id", team_id)) != str(team_id):
                raise ValueError
            if not isinstance(page.get("season", {}), dict):
                raise ValueError
            # The top-level season may mean this year even for historical requests.
            requested = (page.get("requestedSeason") or {}).get("year")
            if observed_year and requested and str(requested) != str(observed_year):
                raise ValueError
            if not mixed_seasons:
                observed_year = observed_year or requested
            seen = set()
            for event in page["events"]:
                key = _schedule_id(event["id"])
                event_season = event.get("season")
                if not mixed_seasons and isinstance(event_season, dict) and event_season.get("year"):
                    if observed_year and str(event_season["year"]) != str(observed_year):
                        raise ValueError
                    observed_year = event_season["year"]
                phase = event_season_type(event)
                if phases and phase and phase not in phases:
                    raise ValueError
                # Exact overlap between phases is safe. Duplicate rows within
                # a phase or a changed result across phases are ambiguous.
                if key in seen or (key in rows and rows[key] != event):
                    raise ValueError
                seen.add(key)
                rows[key] = event
        events = list(rows.values())
        if len(pages) > 1:
            events.sort(key=lambda e: e.get("date") or "")
        return {**pages[0], "events": events}
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError):
        return {"error": True, "message": "Incomplete or conflicting team schedule. Cannot verify the requested games."}


def _final_score(value):
    """A final score is an integer. Missing, fractional and contradictory fields are not zero."""
    if isinstance(value, dict):
        scores = {_final_score(value[key]) for key in ("value", "displayValue") if key in value}
        if len(scores) != 1:
            raise ValueError
        return scores.pop()
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    if type(value) in (int, float) and value >= 0 and int(value) == value:
        return int(value)
    raise ValueError


def _verify_participants(competitors, team_id):
    if not isinstance(competitors, list) or len(competitors) != 2:
        raise ValueError
    ids = set()
    for row in competitors:
        identity = _schedule_id(row["team"]["id"])
        if _schedule_id(row.get("id", identity)) != identity:
            raise ValueError
        ids.add(identity)
    if len(ids) != 2 or str(team_id) not in ids:
        raise ValueError
    if any("homeAway" in row for row in competitors):
        if {row.get("homeAway") for row in competitors} != {"home", "away"}:
            raise ValueError


def final_scores(competitors, team_id):
    """Both teams' scores by identity, independent of provider ordering and home/away order."""
    _verify_participants(competitors, team_id)
    return {str(row["team"]["id"]): _final_score(row["score"]) for row in competitors}


def _verify_winners(sides, scores):
    for row in sides:
        score = scores[str(row["team"]["id"])]
        if "winner" in row and row["winner"] is not (score > min(scores.values())):
            raise ValueError


def _verified_schedule_event(raw, team_id, sport_path, normalize):
    (competition,) = raw["competitions"]
    if _schedule_id(competition.get("id", raw["id"])) != str(raw["id"]):
        raise ValueError
    status = competition.get("status", raw.get("status", {})).get("type", {})
    name = status.get("name")
    sides = competition.get("competitors", [])
    if not isinstance(sides, list) or (not name and (sides or status)):
        raise ValueError
    phase = ESPN_STATUS_MAP.get(name)
    if name and not phase:
        raise ValueError
    closed = phase == "closed"
    for evidence in (status, raw.get("status", {}).get("type", {})):
        if "name" in evidence and ESPN_STATUS_MAP.get(evidence["name"]) != phase:
            raise ValueError
        if "completed" in evidence and evidence["completed"] is not closed:
            raise ValueError
        # ESPN files a postponed or canceled game under "post", though it was not played.
        called_off = phase in ("postponed", "cancelled")
        if "state" in evidence and (evidence["state"] == "post") != closed and not called_off:
            raise ValueError
    if phase and not closed:
        _verify_participants(sides, team_id)
    if phase and sport_path == "soccer" and {side["homeAway"] for side in sides} != {"home", "away"}:
        raise ValueError
    if closed:
        scores = final_scores(sides, team_id)
        if "date" in competition and "date" in raw and epoch_seconds(competition["date"]) != epoch_seconds(raw["date"]):
            raise ValueError
        # Draws and shutouts can be legitimate. A basketball final or an
        # NHL result after overtime cannot be tied. Do not impose this on soccer.
        if (sport_path.startswith("basketball/") or sport_path == "hockey/nhl") and len(set(scores.values())) == 1:
            raise ValueError
        if sport_path != "soccer":
            _verify_winners(sides, scores)
        # Do not let a score object without displayValue normalize to a fictitious 0.
        sides = [
            {
                **row,
                "score": str(scores[str(row["team"]["id"])]),
                # A soccer penalty shootout is carried inside the score object.
                **(
                    {"shootoutScore": row["score"]["shootoutScore"]}
                    if sport_path == "soccer" and isinstance(row.get("score"), dict) and "shootoutScore" in row["score"]
                    else {}
                ),
            }
            for row in sides
        ]
        raw = {**raw, "competitions": [{**competition, "competitors": sides}]}
    elif phase in ("postponed", "cancelled"):
        # ESPN sends 0-0 for a game that was not played. It is not a score.
        sides = [{key: value for key, value in row.items() if key != "score"} for row in sides]
        raw = {**raw, "competitions": [{**competition, "competitors": sides}]}
    event = normalize(raw)
    if not name:
        # ESPN can send empty, unclassified schedule slots. They cannot
        # establish the last or next game or be skipped in an exact window.
        event["status"] = "unknown"
    if closed and (event["status"] != "closed" or epoch_seconds(event.get("start_time")) is None):
        raise ValueError
    note = event_note(competition)
    return {**event, "event_note": note} if note else event


def normalize_team_schedule(data, team_id, sport_path, normalize):
    """Validate every row before returning a schedule or deriving its bookends."""
    if data.get("error"):
        return data
    try:
        events = [_verified_schedule_event(row, team_id, sport_path, normalize) for row in data["events"]]
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError):
        return {"error": True, "message": "Cannot verify an event in this team schedule."}
    return {**data, "events": events}


def latest_completed_games(schedule, team_id, limit):
    """Take an exact window of verified finals, never substitute an older row for an unknown one."""
    if (
        schedule["team"]["id"] != team_id
        or schedule.get("coverage", {}).get("completeness") == "partial"
        or schedule.get("count", len(schedule["events"])) != len(schedule["events"])
    ):
        raise ValueError
    ids = set()
    starts = set()
    finals = []
    for event in schedule["events"]:
        event_id = event["id"]
        if not isinstance(event_id, str) or not event_id.isdecimal() or event_id in ids:
            raise ValueError
        ids.add(event_id)
        if event["status"] not in ESPN_STATUS_MAP.values():
            raise ValueError
        if event["status"] != "closed":
            continue
        start = event["start_ts"]
        if type(start) is not int or start in starts:
            raise ValueError
        starts.add(start)
        finals.append(event)
    return sorted(finals, key=lambda event: event["start_ts"], reverse=True)[:limit]


def verify_final_summary(summary, event, team_id):
    """Reject contradictory final-game evidence before combining a schedule and a box score."""
    header = summary["header"]
    (competition,) = header["competitions"]
    status = competition["status"]["type"]
    if (
        _schedule_id(header["id"]) != event["id"]
        or _schedule_id(competition.get("id", header["id"])) != event["id"]
        or status.get("completed") is not True
        or status.get("state", "post") != "post"
        or ESPN_STATUS_MAP.get(status.get("name", "STATUS_FINAL")) != "closed"
    ):
        raise ValueError
    scores = final_scores(event["competitors"], team_id)
    if final_scores(competition["competitors"], team_id) != scores:
        raise ValueError
    _verify_winners(competition["competitors"], scores)
    for evidence in (summary, header):
        status = evidence.get("status", {}).get("type", {})
        if (
            status.get("completed", True) is not True
            or status.get("state", "post") != "post"
            or ESPN_STATUS_MAP.get(status.get("name", "STATUS_FINAL")) != "closed"
        ):
            raise ValueError
    if "date" in competition and epoch_seconds(competition["date"]) != event["start_ts"]:
        raise ValueError
    return scores


def _only_at(pick, pairs):
    """The event at the latest or earliest start, or None when two share that start."""
    edge = pick((stamp for stamp, _ in pairs), default=None)
    found = [event for stamp, event in pairs if stamp == edge]
    return found[0] if len(found) == 1 else None


#: ESPN gives a school one team id for both sports: each one's other sport and its path.
_OTHER_COLLEGE_SPORT = {
    "basketball/mens-college-basketball": ("football", "football/college-football"),
    "football/college-football": ("basketball", "basketball/mens-college-basketball"),
}

#: The names that two leagues have, each with ESPN's path and team id.
_NAMESAKES = [
    (("Sacramento Kings", "basketball/nba", "23"), ("Los Angeles Kings", "hockey/nhl", "8")),
    (("Carolina Panthers", "football/nfl", "29"), ("Florida Panthers", "hockey/nhl", "26")),
    (("New York Jets", "football/nfl", "20"), ("Winnipeg Jets", "hockey/nhl", "28")),
    (("New York Rangers", "hockey/nhl", "13"), ("Texas Rangers", "baseball/mlb", "13")),
    (("Arizona Cardinals", "football/nfl", "22"), ("St. Louis Cardinals", "baseball/mlb", "24")),
    (("New York Giants", "football/nfl", "19"), ("San Francisco Giants", "baseball/mlb", "26")),
]


def _espn_day(seconds):
    """The Eastern day of a game or of now: ESPN's last games end long after midnight there."""
    return datetime.datetime.fromtimestamp(seconds - 5 * 3600, ZoneInfo("America/New_York")).date()


def _result_in_words(competition):
    """"A beat B 85-56" or "A and B tied 20-20" for a finished game, else ""."""
    if ESPN_STATUS_MAP.get(competition.get("status", {}).get("type", {}).get("name")) != "closed":
        return ""
    first, second = sorted(competition["competitors"], key=lambda side: side.get("winner") is not True)
    names, scores = ([side[key][text] for side in (first, second)] for key, text in (("team", "displayName"), ("score", "displayValue")))
    if first.get("winner") is True:
        return f"{names[0]} beat {names[1]} {scores[0]}-{scores[1]}"
    return f"{names[0]} and {names[1]} tied {scores[0]}-{scores[1]}" if scores[0] == scores[1] else ""


def other_team_games(sport_path, team_id, events):
    """``{"other_team_games": {...}}``: what the same school's football or basketball team, or the team of the same name
    in another league, plays today and played yesterday, or ``{}``.

    A question that names a school and no sport is answered from one schedule. "Does Air Force play today?" got a "no"
    from the basketball schedule on the day of its bowl, and "Did Ole Miss win last night?" one from the football
    schedule after a basketball win. "Did the Kings win last night?" got Sacramento's day off, and Los Angeles had won.
    A read that fails is named, so that it is not taken for a day without a game.
    """
    if sport_path in _OTHER_COLLEGE_SPORT:
        sport, path = _OTHER_COLLEGE_SPORT[sport_path]
        other_id, who = team_id, {"sport": sport}
        about = f"What the school's {sport} team plays today or played yesterday. This schedule is not about it: when the "
        about += "question names no sport, answer with this too."
        failed = f"The {sport} games the school plays today or played yesterday could not be read: when the question "
        failed += "names no sport, say so, and not that the school has or had no game."
    else:
        pair = next((pair for pair in _NAMESAKES if (sport_path, str(team_id)) in (side[1:] for side in pair)), None)
        if not pair:
            return {}
        name, path, other_id = next(side for side in pair if side[1] != sport_path)
        league, shared = path.split("/")[1].upper(), name.split()[-1]
        who = {"sport": league, "team": f"the {name} ({league})"}
        about = f"What {who['team']} play today or played yesterday. This schedule is not about them: when the question "
        about += f'says only "{shared}", answer with this too.'
        failed = f"The games of {who['team']} today or yesterday could not be read: when the question says only "
        failed += f'"{shared}", say so, and not that the {shared} have or had no game.'
    now = time.time()
    if events and not any(event["start_ts"] and abs(event["start_ts"] - now) < 200 * 86400 for event in events):
        return {}  # A past season. A football team without a bowl has an empty page in December.
    unread = {"other_team_games": {"note": failed, **who, "games": []}}
    try:
        # Without a season ESPN sends the part of the year being played, bowls and tournaments included.
        page = espn_with_deadline(time.monotonic() + 3, espn_request, path, f"teams/{other_id}/schedule", max_retries=0)
    except TimeoutError:
        return unread
    if page.get("error"):
        # ESPN answers 400 or 404 for a school without a team in the other sport.
        return {} if page.get("status_code") in (400, 404) else unread

    games = []
    try:
        for event in page.get("events") or []:
            start = epoch_seconds(event.get("date"))
            if start is None or not 0 <= (_espn_day(now) - _espn_day(start)).days <= 1:
                continue
            competition = event["competitions"][0]
            name = competition.get("status", {}).get("type", {}).get("name", "")
            row = {"name": game_name(event, competition), "start_time": event["date"], "status": ESPN_STATUS_MAP.get(name, name)}
            if _result_in_words(competition):
                row["result"] = _result_in_words(competition)
            if event_note(competition):
                row["event_note"] = event_note(competition)
            games.append(row)
    except (AttributeError, IndexError, KeyError, TypeError):
        return unread  # An odd row of the other sport must not cost this schedule.
    if not games:
        return {}
    return {"other_team_games": {"note": about, **who, "games": games}}


def _days_off(last, nxt):
    """The days without a game between two games ("No game on Mon, Dec 21. ..."), or None."""
    if not last or not nxt or nxt.get("status") != "not_started":
        return None
    eastern = ZoneInfo("America/New_York")
    played, plays = (
        datetime.datetime.fromtimestamp(epoch_seconds(game["start_time"]), eastern).date() for game in (last, nxt)
    )
    gap = (plays - played).days - 1
    if gap < 1:
        return None

    def named(date):
        return f"{date:%a}, {date:%b} {date.day}" + (f", {date.year}" if played.year != plays.year else "")

    first, final = named(played + datetime.timedelta(days=1)), named(plays - datetime.timedelta(days=1))
    off = f"on {first}" if gap == 1 else f"on {first} or {final}" if gap == 2 else f"from {first} to {final}"
    return f"No game {off}. Last game: {named(played)}. Next game: {named(plays)}."


def _playoff_series(events):
    """Games won by each side in each playoff series, from names like "NBA Finals - Game 5".

    A series is the games of the same two teams, as ESPN can label one series two ways
    ("AL Wild Card - Game 1", "ALWC - Game 2"). It is left out unless every game the two
    have finished since its first game is numbered, 1 to n, with one winner each, and no
    other pairing uses one of its labels. Regular-season, postponed and canceled games are not read.
    """
    pairs, labels = {}, {}
    for event in events:
        if event.get("status") in ("postponed", "cancelled"):  # not played, and may have no date
            continue
        if event.get("season_type") == "regular":  # "Doubleheader - Game 1"
            continue
        pair = frozenset(str(_as_dict(_as_dict(side).get("team")).get("id")) for side in event.get("competitors") or [])
        named = re.fullmatch(r"(.+?) - game (\d+)(?: - makeup from .+)?", event.get("event_note") or "", re.IGNORECASE)
        pairs.setdefault(pair, []).append((int(named[2]) if named else 0, named and named[1], event))
        if named:
            labels.setdefault(named[1].casefold(), set()).add(pair)
    found = []
    for pair, games in pairs.items():
        numbered = sorted((number, epoch_seconds(event["start_time"]), name) for number, name, event in games if number)
        if not numbered:
            continue
        _, opened, name = numbered[0]
        played = [(number, event) for number, _, event in games
                  if event["status"] == "closed" and epoch_seconds(event["start_time"]) >= opened]
        won = {}
        for _, event in played:
            for side in event["competitors"]:
                won[side["team"]["name"]] = won.get(side["team"]["name"], 0) + (side.get("winner") is True)
        # An unnumbered or missing game, a third team or a game without one winner: the count would be wrong.
        if (
            played
            and sorted(number for number, _ in played) == list(range(1, len(played) + 1))
            and all(sum(side.get("winner") is True for side in event["competitors"]) == 1 for _, event in played)
            and len(pair) == len(won) == 2
            and all(len(labels[label.casefold()]) == 1 for number, label, _ in games if number)
        ):
            games_won = dict(sorted(won.items(), key=lambda row: -row[1]))
            found.append((opened, {"round": name, "games_won": games_won}))
    return [series for _, series in sorted(found, key=lambda row: row[0])]


def schedule_bookends(events):
    """The team's latest finished game and its next one, from normalized events.

    A season schedule lists games oldest first, so an agent reading "the last
    game" off the top of the list gets the season opener. These two fields
    name the right rows: ``last_game`` is the finished game with the latest
    start, ``next_game`` the earliest game not yet finished (live counts).
    Either is None when there is no such game, or when two games share its start.
    ``days_off`` says in words which days between the two have no game.
    ``playoff_series``, only when there is one, has the games each side won.
    """
    finished = []
    upcoming = []
    for event in events or []:
        if not isinstance(event, dict):
            return {"last_game": None, "next_game": None, "days_off": None}
        start = epoch_seconds(event.get("start_time"))
        status = event.get("status")
        if status in ("postponed", "cancelled"):
            continue
        if start is None or status not in ESPN_STATUS_MAP.values():
            return {"last_game": None, "next_game": None, "days_off": None}
        if status == "closed":
            finished.append((start, event))
        else:
            upcoming.append((start, event))
    last = _only_at(max, finished)
    nxt = _only_at(min, upcoming)
    series = _playoff_series(events or [])
    return {
        "last_game": last,
        "next_game": nxt,
        "days_off": _days_off(last, nxt),
        **({"playoff_series": series} if series else {}),
    }


def season_bookends(sport_path, normalize, events, team_id, season, season_type, all_types=("2", "3")):
    """``schedule_bookends`` of the whole season, from the part of it asked for.

    The regular season alone said that a team had no next game on the day of its bowl, and that a champion's last game
    was in September. During the bowls ESPN's page without a season type has the bowl only, or nothing. Another part
    named is taken at its word.
    """
    ends = schedule_bookends(events)
    asked = str(season_type or "").strip().lower()
    in_season = ends["next_game"] and any(event["season_type"] != "postseason" for event in events)
    if asked not in ("", "regular", "2") or in_season:
        return ends
    whole = normalize_team_schedule(
        espn_team_schedule(sport_path, team_id, season, "all", all_types), team_id, sport_path, normalize
    )
    if whole.get("error"):
        return {
            **schedule_bookends([]),
            "warnings": [
                f"The rest of the season could not be read, so the last and next game are not known: {whole.get('message')}"
            ],
        }
    return schedule_bookends(whole["events"])


def article_team_ids(article, sport_id):
    """ESPN team IDs tagged on a news article for one league.

    Team identity lives in ``categories[]`` entries of ``type == "team"``, as
    ``teamId`` or ``team.id``. Tags from another sport are skipped, since team
    ids collide across leagues.
    """
    ids = set()
    for category in article.get("categories") or []:
        if not isinstance(category, dict) or category.get("type") != "team":
            continue
        if category.get("sportId") not in (None, sport_id):
            continue
        team = category.get("team") if isinstance(category.get("team"), dict) else {}
        for value in (category.get("teamId"), team.get("id")):
            if value not in (None, ""):
                ids.add(str(value))
    return ids


def news_query(team_id, limit):
    """``(params, error)`` for ESPN's news feed, which gives 6 articles unless asked for more."""
    params = {"team": team_id} if team_id else {}
    if limit not in (None, ""):
        try:
            count = int(limit)
        except (TypeError, ValueError):
            count = 0
        if count < 1 or isinstance(limit, bool):
            return None, {"error": True, "message": f"Invalid limit {limit!r}: use a positive whole number."}
        params["limit"] = min(count, 50)
    return params or None, None


def espn_news(sport_path, sport_id, team_id, normalize, limit=None):
    """League news, or one team's news from the league feed.

    ``teams/<id>/news`` answers ``{}``, which reads as "no news about this
    team". The league feed takes ``?team=<id>`` and tags each article with the
    teams it covers, so keep the articles tagged with this team.
    """
    team_id, unknown = espn_team_id(sport_path, team_id) if team_id not in (None, "") else (None, None)
    if unknown:
        return unknown
    query, bad_limit = news_query(team_id, limit)
    if bad_limit:
        return bad_limit
    data = espn_request(sport_path, "news", params=query)
    if not isinstance(data, dict):
        return {"error": True, "message": "ESPN news returned an unexpected payload"}
    if data.get("error"):
        return data

    raw_articles = data.get("articles") or []
    matched = raw_articles
    if team_id:
        matched = [a for a in raw_articles if isinstance(a, dict) and team_id in article_team_ids(a, sport_id)]

    articles = normalize({"articles": matched})
    result = {"articles": articles, "count": len(articles)}
    if team_id:
        result["team_id"] = team_id
    return result


def espn_web_request(sport_path, resource, params=None, *, timeout=_UNSET, max_retries=_MAX_RETRIES):
    """ESPN web API (standings, season lists). Different host from site API.

    Args:
        sport_path: e.g. "football/nfl", "basketball/nba"
        resource: API resource, e.g. "standings"
        params: Optional query parameters dict.
        timeout: Seconds per attempt (30 when not given).
        max_retries: Retries on transient errors; 0 for an optional extra request.
    """
    cache_key = f"espn_web:{sport_path}:{resource}:{json.dumps(params or {}, sort_keys=True)}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    url = f"https://site.web.api.espn.com/apis/v2/sports/{sport_path}/{resource}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(
        url, headers=headers, rate_limiter=_espn_rate_limiter, timeout=timeout, max_retries=max_retries
    )
    if err:
        return err
    try:
        data = json.loads(raw.decode())
        _cache_set(cache_key, data, ttl=300)
        return data
    except (json.JSONDecodeError, ValueError):
        return {"error": True, "message": "ESPN web API returned invalid JSON"}


def espn_fitt_request(sport_path, resource, params=None):
    """ESPN FITT API request (BPI/power index data). Rate-limited and cached.

    Uses a different URL path from the standard site API:
    https://site.web.api.espn.com/apis/fitt/v3/sports/{sport_path}/{resource}

    Args:
        sport_path: e.g. "basketball/mens-college-basketball"
        resource: API resource, e.g. "powerindex"
        params: Optional query parameters dict.
    """
    cache_key = f"espn_fitt:{sport_path}:{resource}:{json.dumps(params or {}, sort_keys=True)}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    url = f"https://site.web.api.espn.com/apis/fitt/v3/sports/{sport_path}/{resource}"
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
        return {"error": True, "message": "ESPN FITT API returned invalid JSON"}


#: ``season_type`` values accepted by ``espn_player_game_log``.
_GAME_LOG_SEASON_TYPES = ("regular", "postseason", "preseason", "playin", "all")

#: ESPN's numeric ``seasontype`` codes, which the team schedule accepts too.
_GAME_LOG_SEASON_TYPE_ALIASES = {
    "1": "preseason",
    "2": "regular",
    "3": "postseason",
    "5": "playin",
}

#: Columns ``fields`` always keeps on a game-log row.
GAME_LOG_IDENTITY = ("game_id", "game_date", "competition", "team_abbreviation", "opponent")


def _game_log_season_type(display_name):
    """ESPN's season group name -> season_type.

    ``"2025 Postseason"`` and soccer's ``"Eastern Conference Playoffs - Round One"``
    -> postseason; NBA's ``"2024-25 Play In Regular Season"`` -> playin, so the
    play-in tournament is not counted as regular-season games; a cup inside a
    league's log (``"2026 NWSL Challenge Cup"``) -> other; ``"2024-25 Season"``,
    ``"Regular Season"`` and a league named for its season (``"2026-27 English
    Women's Super League"``) -> regular.
    """
    name = str(display_name or "")
    if "Play In" in name or "Play-In" in name:
        return "playin"
    if "Postseason" in name or "Playoff" in name:
        return "postseason"
    if "Preseason" in name:
        return "preseason"
    if name.endswith("Season"):
        return "regular"
    if any(word in name for word in ("Cup", "Challenge", "Shield", "Trophy", "Tournament")):
        return "other"
    return "regular" if name else "other"


#: ESPN files these leagues' seasons under the year they end (2026 for 2025-26).
_END_YEAR_SEASON_SPORTS = ("basketball/", "hockey/")

_SPANNING_SEASON = re.compile(r"^(\d{4})\s*[-/]\s*(\d{2}|\d{4})$")


def _game_log_season(value, sport_path):
    """A game log ``season`` as ESPN's year, or None when it is not a season.

    Takes a year (``2025``) or a span (``"2025-26"``, ``"2025/2026"``). A span
    becomes the end year where ESPN files seasons that way (basketball, hockey)
    and the start year elsewhere (NFL, college football, soccer).
    """
    text = str(value).strip()
    if isinstance(value, bool):
        return None
    if text.isdigit():
        return int(text)
    match = _SPANNING_SEASON.match(text)
    if not match:
        return None
    start = int(match.group(1))
    tail = match.group(2)
    end = int(tail) if len(tail) == 4 else (start // 100) * 100 + int(tail)
    if end < start:
        end += 100
    if end != start + 1:
        return None
    return end if sport_path.startswith(_END_YEAR_SEASON_SPORTS) else start


def _season_span_label(season, sport_path):
    """``"2025-26"`` for an end-year league's season ``2026``; ``""`` where seasons do not span."""
    text = str(season or "").strip()
    # WNBA game logs use a single calendar year, even though the path is basketball.
    if sport_path == "basketball/wnba" or not sport_path.startswith(_END_YEAR_SEASON_SPORTS):
        return ""
    if not re.fullmatch(r"\d{4}", text):
        return ""
    end = int(text)
    return f"{end - 1}-{end % 100:02d}"


def _start_year_season_note(requested, sport_path):
    """A note when a bare year could mean two seasons, or ``""``.

    ESPN files basketball and hockey seasons under the year they end, while
    NBA.com (the get_nbastats_* tools) and most people count by the year they
    start. In December 2026, ``season=2026`` therefore means last season
    (2025-26) here and the current one (2026-27) there: a full, plausible game
    log for the wrong season. Only that one value is ambiguous, so only it gets
    the note; a span such as ``"2026-27"`` never does.
    """
    label = _season_span_label(requested, sport_path)
    if not label:
        return ""
    current_end = _end_year_season()
    if int(requested) != current_end - 1:
        return ""
    current = _season_span_label(current_end, sport_path)
    return (
        f"season={current_end - 1} is the {label} season here: ESPN counts seasons by the year they end."
        f' For the current {current} season pass season="{current}" (or {current_end}, or omit it).'
    )


def _last_game_now(sport_path, team_id):
    """The last finished game of the part of the year being played, as one sentence, or "".

    ESPN's page can have another part: the regular season alone would hide a playoff game that came after it.
    """
    if not team_id:
        return ""
    try:
        page = espn_with_deadline(time.monotonic() + 3, espn_request, sport_path, f"teams/{team_id}/schedule", max_retries=0)
        now, shown = ([_as_dict(page.get(key)).get(field) for field in ("year", "type")] for key in ("season", "requestedSeason"))
        if now != shown or now[1] not in (2, 3):
            return ""
        games = [(epoch_seconds(event["date"]), event["competitions"][0]) for event in page.get("events") or []]
        played = [row for row in games if ESPN_STATUS_MAP.get(row[1]["status"]["type"]["name"]) == "closed"]
        if not played:
            return ""
        start, game = max(played, key=lambda row: row[0])
        result = _result_in_words(game)
        if not result:
            return ""  # The latest game has no winner: do not name the one before it.
    except (AttributeError, IndexError, KeyError, TimeoutError, TypeError, ValueError):
        return ""  # It is one more fact beside the schedule, and must not cost it.
    day, name = _espn_day(start), event_note(game)
    return f" The team's last game is not here: {result} on {day:%B} {day.day}, {day.year}{f' ({name})' if name else ''}."


def past_season_note(requested, sport_path, page):
    """``{"season_note": ...}`` for a team schedule of a past season, or ``{}``. ``page`` is ESPN's reply, its games normalized.

    For the season before this one see ``_start_year_season_note``. An older one is often a guess of the caller's:
    "Who scored for the Packers against the Dolphins?" was answered with their game of two years before. The team's last
    game is named, because "their bowl win" was answered with last season's beside a note that only said which season it is.
    """
    if not _start_year_season_note(requested, sport_path):
        season_now = _as_dict(page.get("season"))  # the season being played, whichever one was asked for
        now = season_now.get("year")
        if not isinstance(now, int) or not str(requested).isdigit() or int(requested) >= now:
            return {}
        past, current = (_season_span_label(year, sport_path) or year for year in (requested, now))
        # ESPN turns to the new year months before its first game. 2 is the regular season and 3 the postseason.
        # After a preseason game came the season's: the last one of a preseason page is not the team's last.
        finished = any(game.get("status") == "closed" and game.get("season_type") != "preseason" for game in page.get("events") or [])
        latest = "" if not finished or int(requested) < now - 1 or season_now.get("type") in (2, 3) else (
            " If that season has no finished game yet, the team's last game is the one here."
        )
        return {
            "season_note": f"Only games of the {past} season are here. The season now is {current}."
            f"{_last_game_now(sport_path, _as_dict(page.get('team')).get('id'))}"
            f" A question that names no season is about {current}: ask again with season={now}.{latest}"
        }
    current = _end_year_season()
    return {
        "season_note": f"season={requested} is the {season_span(requested)} season: ESPN counts seasons by the year they end. "
        f"No game of the {season_span(current)} season is here. For today, a team's last or next game, ask again with no season."
    }


def past_league_season_note(requested, sport_path):
    """``past_season_note`` for the games of a whole league, whose page names only the season asked for.

    "Who led Washington in points in their bowl win?" was answered with Washington State's bowl of the year before,
    from a list of the bowls of 2025 that did not say they were last season's.
    """
    try:
        page = espn_with_deadline(time.monotonic() + 3, espn_request, sport_path, "scoreboard", max_retries=0)
    except TimeoutError:
        return {}
    return past_season_note(requested, sport_path, {"season": page.get("season")})


def _fetch_game_log(sport_path, player_id, season):
    """ESPN's athlete gamelog payload for one season (or ESPN's default) -> (data, error)."""
    url = f"https://site.web.api.espn.com/apis/common/v3/sports/{sport_path}/athletes/{player_id}/gamelog"
    if season is not None:
        url += "?" + urllib.parse.urlencode({"season": season})
    data = _cache_get(url)
    if data is None:
        raw, err = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter)
        if err:
            if err.get("status_code") == 404:
                message = f"ESPN has no player {player_id} here. Get ESPN athlete ids from get_team_roster."
                if sport_path == "basketball/nba":
                    message += (
                        " find_nba_player and the get_nbastats_* tools use NBA.com ids, which ESPN does not know:"
                        " with an NBA.com id, call get_nbastats_game_log(player=<id or name>) instead."
                    )
                return None, {"error": True, "message": message}
            return None, err
        try:
            data = json.loads(raw.decode())
        except (json.JSONDecodeError, ValueError):
            return None, {"error": True, "message": "ESPN gamelog returned invalid JSON"}
        _cache_set(url, data, ttl=300)
    return _as_dict(data), None


def _game_log_named_season(data):
    """The season a gamelog payload says it holds (``"2026"``), or ``""``."""
    seasons = [f for f in data.get("filters") or [] if _as_dict(f).get("name") == "season"]
    return _as_dict(seasons[0]).get("value", "") if seasons else ""


def _event_league_code(event):
    """ESPN's league code (``bra.1``) from a gamelog event's links, or ``""``.

    The event's ``leagueAbbreviation`` is a name (``"Brazil Serie A"``); the code is
    only in its app link (``...showGame?...&leagueAbbrev=bra.1&...``).
    """
    for link in event.get("links") or []:
        match = re.search(r"[?&]leagueAbbrev=([^&]+)", str(_as_dict(link).get("href") or ""))
        if match:
            return urllib.parse.unquote(match.group(1))
    return ""


def _game_log_rows(data, season_type, league=None):
    """Rows of one gamelog payload. With ``league``, events of another league are left out."""
    names = data.get("names") if isinstance(data.get("names"), list) else []
    events = _as_dict(data.get("events"))
    games = []
    for group in data.get("seasonTypes") or []:
        group_type = _game_log_season_type(_as_dict(group).get("displayName"))
        if season_type != "all" and group_type != season_type:
            continue
        for category in _as_dict(group).get("categories") or []:
            for line in _as_dict(category).get("events") or []:
                event = _as_dict(events.get(str(_as_dict(line).get("eventId"))))
                if not event:
                    continue
                if league is not None:
                    code = _event_league_code(event)
                    if code and code != league:
                        continue
                opponent = _as_dict(event.get("opponent"))
                home = event.get("homeTeamId") is not None and event.get("homeTeamId") != opponent.get("id")
                ours, theirs = (
                    (event.get("homeTeamScore"), event.get("awayTeamScore"))
                    if home
                    else (event.get("awayTeamScore"), event.get("homeTeamScore"))
                )
                stats = line.get("stats") if isinstance(line.get("stats"), list) else []
                row = {
                    "game_id": str(event.get("id", "")),
                    "game_date": event.get("gameDate", ""),
                    # A soccer log can mix league and cup matches: each row says which.
                    "competition": event.get("leagueName") or event.get("leagueShortName") or "",
                    "team_abbreviation": _as_dict(event.get("team")).get("abbreviation", ""),
                    "opponent": opponent.get("abbreviation", ""),
                    "opponent_id": str(opponent.get("id", "")),
                    "opponent_name": opponent.get("displayName", ""),
                    "home_away": "home" if home else "away",
                    "result": event.get("gameResult", ""),
                    "team_score": ours,
                    "opponent_score": theirs,
                    "season_type": group_type,
                    "note": event.get("eventNote", ""),
                    "stats": dict(zip(names, stats)),
                }
                if league is not None:
                    # ESPN lists an unused substitute's match with every stat at 0.
                    row["empty_stat_line"] = bool(stats) and all(str(v).strip() in ("0", "0.0", "") for v in stats)
                games.append(row)
    return games


def _game_log_columns(data):
    """Keep the provider's column names and groups for matching box scores."""
    names, labels, display = (data.get(key) for key in ("names", "labels", "displayNames"))
    if not all(isinstance(v, list) for v in (names, labels, display)):
        return {}
    if not names or len(names) != len(labels) or len(names) != len(display):
        return {}
    groups = []
    categories = data.get("categories") or []
    if not isinstance(categories, list):
        return {}
    for category in categories:
        size = _as_dict(category).get("count")
        if type(size) is not int or not 0 <= size <= len(names) - len(groups):
            return {}
        groups.extend([category.get("name")] * size)
    if groups and len(groups) != len(names):
        return {}
    return {
        key: {"label": labels[i], "display": display[i], "category": groups[i] if groups else None}
        for i, key in enumerate(names)
        if isinstance(key, str) and names.count(key) == 1 and isinstance(labels[i], str) and isinstance(display[i], str)
    }


def espn_player_game_log(sport_path, params, league=None):
    """``player_game_log`` with the player's name, which ESPN's gamelog leaves out."""
    result = player_game_log(sport_path, params, league)
    return result if result.get("error") else name_subject(result, "player", sport_path, result["player_id"])


def player_game_log(sport_path, params, league=None):
    """One player's season, game by game, from ESPN's athlete gamelog.

    One request: ``site.web.api.espn.com/apis/common/v3/sports/{sport_path}/athletes/{id}/gamelog``.
    Each row has the game, the opponent, home/away, the result and score from the
    player's side, and ``stats`` keyed by ESPN's stat names. The stat columns are
    ESPN's for the player (a college quarterback has passing and rushing), so they
    differ by sport and position. Rows are oldest first; ``sort_by``, ``descending``,
    ``limit`` and ``fields`` shape them.

    ``league`` (soccer: ESPN's code, ``bra.1``) reads two logs, because ESPN splits a
    soccer season between them: the log without a season (a Brazilian player's Serie
    A matches, or only an NWSL player's Challenge Cup match) and ``season=N`` (only
    that player's Libertadores matches, or the NWSL player's 28 league matches). N is
    the season asked for, or the one the season-less log names. The events are merged
    by id and only ``league``'s matches are kept. Each row then carries
    ``empty_stat_line``: every stat is 0, which is how ESPN lists a match the player
    sat on the bench for.
    """
    player_id = str(params.get("player_id") or "").strip()
    if not player_id.isdigit():
        return {"error": True, "message": "player_id is required: ESPN's numeric athlete id, from get_team_roster."}
    season = params.get("season")
    if season not in (None, ""):
        parsed = _game_log_season(season, sport_path)
        if parsed is None:
            return {"error": True, "message": f"Invalid season {season!r}: use a year such as 2025."}
        season = parsed
    else:
        season = None
    season_type = str(params.get("season_type") or "regular").strip().lower()
    season_type = _GAME_LOG_SEASON_TYPE_ALIASES.get(season_type, season_type)
    if season_type not in _GAME_LOG_SEASON_TYPES:
        return {
            "error": True,
            "message": (
                f"Invalid season_type {params.get('season_type')!r}. Valid values: {', '.join(_GAME_LOG_SEASON_TYPES)}"
                " (or ESPN's codes 1-3, 5). Omit it for the regular season."
            ),
        }

    if league is None:
        data, err = _fetch_game_log(sport_path, player_id, season)
        if err:
            return err
        games = _game_log_rows(data, season_type)
        named = _game_log_named_season(data)
    else:
        current, err = _fetch_game_log(sport_path, player_id, None)
        if err and season is None:
            return err
        named = _game_log_named_season(current or {})
        if season is None and str(named).isdigit():
            season = int(named)
        payloads = []
        if season is not None:
            data, err = _fetch_game_log(sport_path, player_id, season)
            if err:
                return err
            payloads.append(data)
        if current is not None and (season is None or str(named) == str(season)):
            payloads.append(current)
        games, seen = [], set()
        for payload in payloads:
            for row in _game_log_rows(payload, season_type, league=league):
                if row["game_id"] not in seen:
                    seen.add(row["game_id"])
                    games.append(row)
    games.sort(key=lambda g: (g["game_date"], g["game_id"]))
    unused = sum(1 for g in games if g.get("empty_stat_line"))

    try:
        games, shaping = shape_rows(games, params, identity=GAME_LOG_IDENTITY, nested="stats")
    except ShapingError as exc:
        return {"error": True, "message": str(exc)}
    result = {
        "player_id": player_id,
        "season": season if season is not None else named,
        "season_type": season_type,
        "games": games,
        "count": len(games),
        **shaping,
    }
    if league is None and not params.get("fields"):
        columns = _game_log_columns(data)
        if columns:
            result["stat_columns"] = columns
    label = _season_span_label(result["season"], sport_path)
    if label:
        result["season_label"] = label
    warnings = []
    note = _start_year_season_note(params.get("season"), sport_path)
    if note:
        warnings.append(note)
    if not result["games"]:
        warnings.append(f"no {season_type} games for player {player_id} in this season")
    if unused:
        warnings.append(
            f"{unused} match(es) have every stat at 0 (empty_stat_line): ESPN lists a match the player"
            " sat out on the bench this way, so they are likely not appearances."
        )
    if warnings:
        result["warnings"] = warnings
    return result


#: Seconds to cache the summary of a game in progress. A drive can finish inside
#: the five minutes we cache a finished game for, so a live summary must expire
#: fast enough for a poller to see the drive while it is still being played.
_LIVE_SUMMARY_TTL = 10

#: Key ``espn_summary`` stamps on each payload with the UTC time we received it.
SUMMARY_RETRIEVED_AT_KEY = "_retrieved_at"


def summary_game_state(summary_data):
    """ESPN's ``pre`` / ``in`` / ``post`` state for a summary, or None when absent."""
    competitions = _as_dict(_as_dict(summary_data).get("header")).get("competitions")
    if not isinstance(competitions, list) or not competitions or not isinstance(competitions[0], dict):
        return None
    state = _as_dict(_as_dict(competitions[0].get("status")).get("type")).get("state")
    return state or None


def espn_summary(sport_path, event_id, max_retries=_MAX_RETRIES):
    """ESPN game summary endpoint (box score, stats, play-by-play summary).

    Args:
        sport_path: e.g. "football/nfl", "basketball/nba"
        event_id: ESPN event ID.
        max_retries: Set to 0 for exploratory requests.

    Returns parsed JSON dict on success, None on failure. The dict carries
    ``SUMMARY_RETRIEVED_AT_KEY``: when we received it, not when anything in it happened.
    A game in progress is cached for ``_LIVE_SUMMARY_TTL`` seconds instead of five minutes.
    """
    if not event_id:
        return None
    cache_key = f"espn_summary:{sport_path}:{event_id}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None
    url = f"https://site.web.api.espn.com/apis/site/v2/sports/{sport_path}/summary?event={event_id}"
    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(url, headers=headers, rate_limiter=_espn_rate_limiter, max_retries=max_retries)
    if err:
        logger.debug(
            "ESPN summary failed for %s/%s: %s",
            sport_path,
            event_id,
            err.get("message", ""),
        )
        # A caller's short budget must not cache a miss for unrelated reads.
        if _request_deadline.get() is None:
            _cache_set(cache_key, {}, ttl=60)
        return None
    try:
        data = json.loads(raw.decode())
    except (json.JSONDecodeError, ValueError):
        _cache_set(cache_key, {}, ttl=60)
        return None
    if not isinstance(data, dict):
        _cache_set(cache_key, {}, ttl=60)
        return None
    data[SUMMARY_RETRIEVED_AT_KEY] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ttl = _LIVE_SUMMARY_TTL if summary_game_state(data) == "in" else 300
    _cache_set(cache_key, data, ttl=ttl)
    return data


# ============================================================
# Athlete $ref resolver (shared across NHL, MLB, WNBA, NBA)
# ============================================================


def normalize_score(score):
    """Competitor score as ESPN's string.

    Scoreboards send ``"27"``; ``teams/{id}/schedule`` sends
    ``{"value": 27.0, "displayValue": "27"}``. Both come back as ``"27"``.
    """
    if isinstance(score, dict):
        if score.get("displayValue") not in (None, ""):
            return score["displayValue"]
        value = score.get("value")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value:
            return str(value) if isinstance(value, int) or not value.is_integer() else str(int(value))
        return None  # a score object without a value is no score, not 0
    return score


def competitor_record(competitor):
    """Competitor's overall record as ESPN's string, or ``""``.

    Scoreboards send ``records: [{"summary": "9-3"}, ...]``; ``teams/{id}/schedule``
    sends ``record: [{"displayValue": "1-0"}, ...]``. The overall record is first
    in both.
    """
    records = competitor.get("records") or competitor.get("record") or []
    if isinstance(records, str):
        return records
    if not isinstance(records, list) or not records or not isinstance(records[0], dict):
        return ""
    first = records[0]
    return first.get("summary") or first.get("displayValue", "")


def team_logo(team):
    """Team logo URL: scoreboards send ``logo``; summaries and team schedules send ``logos[].href``."""
    if team.get("logo"):
        return team["logo"]
    logos = team.get("logos")
    if isinstance(logos, list) and logos and isinstance(logos[0], dict):
        return logos[0].get("href", "")
    return ""


def incomplete_page(page):
    """Detect declared truncation before normalizing away schedule metadata."""
    if not isinstance(page, dict) or not isinstance(page.get("events"), list):
        return True
    count = len(page["events"])
    coverage = page.get("coverage") or {}
    if not isinstance(coverage, dict):
        return True
    if str(coverage.get("completeness", "")).lower() in ("partial", "incomplete", "truncated"):
        return True
    for obj in (page, coverage):
        if obj.get("complete") is False or any(
            obj.get(key) for key in ("partial", "truncated", "hasMore", "has_more", "nextPage", "next_page", "warnings")
        ):
            return True
        for key, expected in (("pageCount", 1), ("pageIndex", 1), ("totalCount", count), ("count", count)):
            if key in obj and str(obj[key]) != str(expected):
                return True
    return False


def scoreboard_coverage(page):
    """Preserve incomplete pages and contradictory states in normalized scoreboards."""
    if incomplete_page(page):
        return {"partial": True}
    for event in page["events"]:
        competitions = event.get("competitions") or []
        if len(competitions) != 1:
            return {"partial": True}
        comp = competitions[0]
        status = (comp.get("status") or event.get("status") or {}).get("type") or {}
        if status.get("name") in ("STATUS_SCHEDULED", "STATUS_IN_PROGRESS", "STATUS_HALFTIME",
                                  "STATUS_END_PERIOD", "STATUS_FIRST_HALF", "STATUS_SECOND_HALF"):
            for item in (event, comp):
                state = (item.get("status") or {}).get("type") or {}
                if state.get("completed") or state.get("state") == "post":
                    return {"partial": True}
    return {}


_BEST_SHOWN = 6


def _whole(value):
    """``40`` from "40" or 40.0; None for a number that cannot be read."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def best_of_day(page, fill=None):
    """``{"best_of_day": {...}}``: who led the day in each category, and its widest and closest finals.

    Each game lists its teams' best players, so the best of those is the best of the day; a reader
    who opened some of the box scores named 12 assists as the most of a night with a 14. ``{}``
    before the first game starts, or when the page is incomplete. ``fill`` adds the players ESPN leaves
    out and returns the categories that are complete then.
    """
    if scoreboard_coverage(page):
        return {}
    marks, finals, states = {}, [], []
    for event in page["events"]:
        comp = event["competitions"][0]
        status = comp.get("status") or event.get("status") or {}
        kind = status.get("type") or {}
        state = kind.get("state")
        if state == "post" and not kind.get("completed"):
            continue  # postponed or cancelled
        states.append(state)
        if state not in ("in", "post"):
            continue  # a game to come lists its teams' season leaders
        sides = comp.get("competitors") or []
        # Whole names: "SDST" was read as San Diego State. It is South Dakota State.
        names = {str(side["team"].get("id", "")): side["team"].get("displayName", "") for side in sides if side.get("team")}
        for side in sides:
            team = (side.get("team") or {}).get("displayName", "")
            for group in side.get("leaders") or []:
                if group.get("name") in ("points", "rebounds", "assists", "goals"):
                    for row in group.get("leaders") or []:
                        marks.setdefault(group["name"], []).append((row.get("value"), row.get("athlete"), team))
        for star in status.get("featuredAthletes") or []:
            if star.get("name") in ("winningGoalie", "losingGoalie"):
                saves = next((x.get("displayValue") for x in star.get("statistics") or [] if x.get("name") == "saves"), None)
                marks.setdefault("saves", []).append((saves, star.get("athlete"), names.get(str((star.get("team") or {}).get("id")), "")))
        scores = [(_whole(side.get("score")), (side.get("team") or {}).get("displayName", "")) for side in sides]
        if state == "post" and len(scores) == 2 and None not in (scores[0][0], scores[1][0]):
            (high, winner), (low, loser) = sorted(scores, reverse=True)
            finals.append((high - low, f"{winner} {high}, {loser} {low}"))
    best = {}
    for name, rows in marks.items():
        rows = [(_whole(value), (who or {}).get("displayName", ""), team) for value, who, team in rows]
        top = max((value for value, _, _ in rows if value is not None), default=0)
        if top:
            best[name] = [{"player": who, "team": team, "value": value} for value, who, team in rows if value == top]
    complete = fill(best) if fill and best else ()
    for name, pick in (("biggest_win", max), ("closest_game", min)):
        if finals:
            by = pick(margin for margin, _ in finals)
            best[name] = [{"game": game, "by": margin} for margin, game in finals if margin == by]
    if not best:
        return {}
    for name, rows in best.items():
        if len(rows) > _BEST_SHOWN:
            best[name] = [*rows[:_BEST_SHOWN], {"others_level": len(rows) - _BEST_SHOWN}]
    final, live = states.count("post"), states.count("in")
    games = (
        f"all {final} games listed, all final"
        if final == len(states)
        else f"so far: {final} of {len(states)} games listed are final, {live} being played, {len(states) - final - live} not started"
    )
    notes = []
    # ESPN lists one player a team in each game for these, and every scorer for goals. Two teammates had 14
    # rebounds, and one was named. A hockey night before its first goal has no goals key, so the
    # categories are named from the answer, never from the sport.
    single = [name for name in ("points", "rebounds", "assists") if name in best and name not in complete]
    if single:
        listed = single[0] if len(single) == 1 else ", ".join(single[:-1]) + " and " + single[-1]
        notes.append(f"Each game lists one player a team for {listed}; a teammate level with that player in that game is not listed.")
    # Only a finished game names its goalies: 31 saves were the day's most while a goalie being
    # played had 41.
    if "saves" in best and final < len(states):
        notes.append("Saves count finished games only.")
    return {"best_of_day": {"games": games, **({"note": " ".join(notes)} if notes else {}), **best}}


def scoreboard_season(data):
    """Scoreboard season as ``{"year", "type"}``.

    ESPN sends a top-level ``season`` (``{"year": 2026, "type": 2}``) only for
    the current slate; for an explicit date it is only in ``leagues[0].season``,
    where ``type`` is an object.
    """
    season = data.get("season")
    if isinstance(season, dict) and season:
        return {"year": season.get("year", ""), "type": season.get("type", "")}
    leagues = data.get("leagues")
    league_season = (
        leagues[0].get("season") if isinstance(leagues, list) and leagues and isinstance(leagues[0], dict) else None
    )
    if not isinstance(league_season, dict):
        return {"year": "", "type": ""}
    season_type = league_season.get("type", "")
    if isinstance(season_type, dict):
        season_type = season_type.get("type", "")
    return {"year": league_season.get("year", ""), "type": season_type}


def broadcast_names(competition):
    """Broadcast names for a competition.

    Scoreboards send ``broadcasts: [{"names": ["ESPN"]}]``; ``teams/{id}/schedule``
    sends ``broadcasts: [{"media": {"shortName": "ESPN"}}]``.
    """
    names = []
    for b in competition.get("broadcasts", []):
        if b.get("names"):
            names.extend(b["names"])
        elif (b.get("media") or {}).get("shortName"):
            names.append(b["media"]["shortName"])
    return names


def game_name(espn_event, competition):
    """ESPN's name of a game. ESPN writes "Pelicans at Spurs" for their game in Paris too: on neutral ground it is "vs"."""
    name = espn_event.get("name", "")
    return name.replace(" at ", " vs ", 1) if competition.get("neutralSite") is True else name


def event_note(competition):
    """What the game is, e.g. "College Football Playoff Quarterfinal at the Vrbo Fiesta Bowl"; "" for most games."""
    return next((note["headline"] for note in competition.get("notes") or [] if note.get("headline")), "")


def season_span(year):
    """The name of a season known by the year it ends: 2026 is "2025-26"."""
    return f"{int(year) - 1}-{int(year) % 100:02d}"


def normalize_odds(odds_list):
    """Normalize ESPN odds data from a competition into a structured format.

    ESPN scoreboard endpoints return DraftKings odds with moneyline, spread,
    and total (over/under) including opening and closing lines. This function
    extracts all available data instead of just the summary string.

    Args:
        odds_list: The ``comp.get("odds", [])`` array from an ESPN competition.

    Returns:
        A dict with structured odds if data is present, or ``None`` if the
        odds list is empty or contains no usable data.
    """
    if not odds_list:
        return None

    o = odds_list[0]  # ESPN provides one provider (DraftKings)
    if o is None:
        return None

    ml = o.get("moneyline", {})
    ps = o.get("pointSpread", {})
    tot = o.get("total", {})
    home_odds = o.get("homeTeamOdds", {})
    away_odds = o.get("awayTeamOdds", {})

    # Determine favorite
    favorite = None
    if home_odds.get("favorite"):
        favorite = "home"
    elif away_odds.get("favorite"):
        favorite = "away"

    result = {
        "provider": o.get("provider", {}).get("name", ""),
        "details": o.get("details", ""),
        "spread": o.get("spread", ""),
        "over_under": o.get("overUnder", ""),
        "favorite": favorite,
    }

    # Moneyline (closing lines) — includes draw for soccer 3-way markets
    if ml:
        result["moneyline"] = {
            "home": ml.get("home", {}).get("close", {}).get("odds", ""),
            "away": ml.get("away", {}).get("close", {}).get("odds", ""),
        }
        draw_ml = ml.get("draw", {}).get("close", {}).get("odds", "")
        if draw_ml:
            result["moneyline"]["draw"] = draw_ml

    # Spread with juice (closing lines)
    if ps:
        result["spread_line"] = {
            "home": {
                "line": ps.get("home", {}).get("close", {}).get("line", ""),
                "odds": ps.get("home", {}).get("close", {}).get("odds", ""),
            },
            "away": {
                "line": ps.get("away", {}).get("close", {}).get("line", ""),
                "odds": ps.get("away", {}).get("close", {}).get("odds", ""),
            },
        }

    # Total (over/under with juice, closing lines)
    if tot:
        result["total"] = {
            "over": {
                "line": tot.get("over", {}).get("close", {}).get("line", ""),
                "odds": tot.get("over", {}).get("close", {}).get("odds", ""),
            },
            "under": {
                "line": tot.get("under", {}).get("close", {}).get("line", ""),
                "odds": tot.get("under", {}).get("close", {}).get("odds", ""),
            },
        }

    # Opening lines (line movement)
    open_ml_home = ml.get("home", {}).get("open", {}).get("odds", "")
    open_ml_away = ml.get("away", {}).get("open", {}).get("odds", "")
    open_ml_draw = ml.get("draw", {}).get("open", {}).get("odds", "")
    open_spread_home = ps.get("home", {}).get("open", {}).get("line", "")
    open_spread_away = ps.get("away", {}).get("open", {}).get("line", "")
    open_total_over = tot.get("over", {}).get("open", {}).get("line", "")

    if any([open_ml_home, open_ml_away, open_spread_home, open_total_over]):
        result["open"] = {}
        if open_ml_home or open_ml_away:
            open_ml = {"home": open_ml_home, "away": open_ml_away}
            if open_ml_draw:
                open_ml["draw"] = open_ml_draw
            result["open"]["moneyline"] = open_ml
        if open_spread_home or open_spread_away:
            result["open"]["spread"] = {
                "home": open_spread_home,
                "away": open_spread_away,
            }
        if open_total_over:
            result["open"]["total"] = open_total_over

    # "home -2.5" is easily read as the other team's line, so the teams are named.
    movement = []
    for side, team_odds in (("away", away_odds), ("home", home_odds)):
        name = _dig(team_odds, "team", "displayName")
        moved = [
            f"{label} opened {opened}, latest {latest}"
            for label, opened, latest in (
                ("spread", _dig(ps, side, "open", "line"), _dig(ps, side, "close", "line")),
                ("moneyline", _dig(ml, side, "open", "odds"), _dig(ml, side, "close", "odds")),
            )
            if opened and latest
        ]
        if name and moved:
            movement.append(f"{name}: {'; '.join(moved)}.")
    if movement:
        result["line_movement"] = " ".join(movement)

    return result


def _american_odds(value):
    """Parse an ESPN American price ("-298", "+240", -298) to a number."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip().replace("+", "")
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    if number != number or number in (float("inf"), float("-inf")) or number == 0:
        return None
    return int(number) if float(number).is_integer() else number


def _dig(container, *keys):
    """Walk optional nested containers; a missing or wrong-shaped level is None.

    Every pickcenter container is optional and ESPN publishes the absent ones
    as ``null`` rather than omitting them, so ``{"moneyline": null}`` and
    ``{"moneyline": {"home": null}}`` are both ordinary payloads. Reading them
    positionally would raise on a game that simply has no published line.
    """
    for key in keys:
        if not isinstance(container, dict):
            return None
        container = container.get(key)
    return container


# Where a pickcenter entry carries a home/away moneyline pair, best first.
# Closing/current lines beat the opening line, which only moves in when the
# provider published nothing newer.
_MONEYLINE_LEVELS = (
    ("close", lambda e: (_dig(e, "moneyline", "home", "close", "odds"), _dig(e, "moneyline", "away", "close", "odds"))),
    ("current", lambda e: (_dig(e, "homeTeamOdds", "moneyLine"), _dig(e, "awayTeamOdds", "moneyLine"))),
    ("open", lambda e: (_dig(e, "moneyline", "home", "open", "odds"), _dig(e, "moneyline", "away", "open", "odds"))),
)


def normalize_summary_odds(summary_data):
    """Home/away moneyline from an ESPN summary's ``pickcenter`` block.

    Scoreboard events carry ``competitions[].odds``; the summary endpoint
    carries ``pickcenter`` instead, which ``normalize_odds`` never sees. Both
    sides always come from ONE provider entry — stitching a home price from one
    bookmaker onto an away price from another fabricates a market that nobody
    quotes. Providers are tried in ESPN's own ``priority`` order.

    Returns ``{provider, provider_id, home_odds, away_odds, line, captured_at,
    source}`` or ``None`` when no provider publishes a complete pair. ESPN
    stamps pickcenter with no capture time, so ``captured_at`` is always None
    rather than an invented "now".
    """
    entries = (summary_data or {}).get("pickcenter") or []
    if not isinstance(entries, list):
        return None

    ordered = sorted(
        (e for e in entries if isinstance(e, dict)),
        key=lambda e: _american_odds(_dig(e, "provider", "priority")) or 99,
    )
    for entry in ordered:
        for line, read in _MONEYLINE_LEVELS:
            home, away = read(entry)
            home_odds = _american_odds(home)
            away_odds = _american_odds(away)
            if home_odds is None or away_odds is None:
                continue
            provider = _dig(entry, "provider") or {}
            if not isinstance(provider, dict):
                provider = {}
            return {
                "provider": provider.get("name", ""),
                "provider_id": str(provider.get("id", "")),
                "home_odds": home_odds,
                "away_odds": away_odds,
                "line": line,
                "captured_at": None,
                "source": "espn_pickcenter",
            }
    return None


def _resolve_athlete_ref(ref_url: str) -> dict:
    """Follow an ESPN athlete $ref URL and return name + athlete_id.

    ESPN's core leaders API returns athlete data as a $ref link rather than
    inline. This helper fetches the ref and extracts the name and ID, with
    caching so repeated calls for the same athlete are free.

    Returns {"name": str, "id": str}. Empty strings on failure.
    """
    if not ref_url:
        return {"name": "", "id": ""}

    # Extract ID directly from URL (e.g. .../athletes/12345)
    athlete_id = ""
    match = re.search(r"/athletes/(\d+)", ref_url)
    if match:
        athlete_id = match.group(1)

    cache_key = f"athlete_ref:{ref_url}"
    cached = _cache_get(cache_key)
    if cached is not None:
        # Migrate: old cache entries are bare strings
        if isinstance(cached, str):
            return {"name": cached, "id": athlete_id}
        return cached

    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(ref_url, headers=headers, timeout=5)
    if err:
        result = {"name": "", "id": athlete_id}
        _cache_set(cache_key, result, ttl=60)
        return result

    try:
        data = json.loads(raw.decode())
        name = data.get("displayName") or data.get("fullName") or ""
        if not athlete_id:
            athlete_id = str(data.get("id", ""))
        result = {"name": name, "id": athlete_id}
        _cache_set(cache_key, result, ttl=3600)
        return result
    except (json.JSONDecodeError, ValueError):
        result = {"name": "", "id": athlete_id}
        _cache_set(cache_key, result, ttl=60)
        return result


# ============================================================
# Core API support (team/player stats, futures)
# ============================================================

CORE_LEAGUE_MAP = {
    "football/nfl": ("football", "nfl"),
    "basketball/nba": ("basketball", "nba"),
    "basketball/wnba": ("basketball", "wnba"),
    "hockey/nhl": ("hockey", "nhl"),
    "baseball/mlb": ("baseball", "mlb"),
    "football/college-football": ("football", "college-football"),
    "basketball/mens-college-basketball": ("basketball", "mens-college-basketball"),
}


def epoch_seconds(iso):
    """Epoch seconds for an ISO-8601 instant with an offset (``"2025-09-27T02:15:00Z"``).

    ``None`` when the value is empty, unparseable or has no offset.
    """
    if not iso:
        return None
    try:
        instant = datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if instant.tzinfo is None:
        return None
    return int(instant.timestamp())


def _current_year():
    """Return the current year (UTC)."""
    return datetime.datetime.utcnow().year


def _end_year_season():
    """Return the current season for leagues ESPN names by the year they end.

    ESPN calls the NBA, NHL and college basketball 2026-27 season ``2027``.
    The NBA and NHL open in October and college basketball in November. From
    October 1 the default targets the season ending next year, before October
    the one ending this year, so the target can precede opening night. Only
    callers going through fetch_season step back a year, and only when ESPN
    returns an error; an empty successful payload is returned as is.
    """
    now = datetime.datetime.utcnow()
    return now.year + 1 if now.month >= 10 else now.year


def fill_team_divisions(groups, division_data):
    """Set ``division`` on each standings entry from a ``level=3`` standings payload.

    ESPN's default standings are conference tables with no division; with
    ``level=3`` each conference nests its divisions. Only the entries change,
    so the groups keep their conference shape and order. A team missing from
    ``division_data`` (or an error dict) gets its group's division, else ``""``.
    """
    divisions = {}
    for conference in division_data.get("children", []):
        for division in conference.get("children", []):
            for entry in division.get("standings", {}).get("entries", []):
                divisions[str(entry.get("team", {}).get("id", ""))] = division.get("name", "")
    for group in groups:
        for entry in group["entries"]:
            entry["division"] = group.get("division") or divisions.get(entry["team"]["id"], "")


_STANDINGS_SEASON_TYPES = {"1": "preseason", "2": "regular", "3": "postseason", "4": "offseason", "5": "playin"}


def event_season_type(espn_event):
    """``preseason`` / ``regular`` / ``postseason`` / ``playin`` for an ESPN event.

    Team schedules carry ``seasonType``; scoreboards carry ``season.type``.
    ``""`` when neither is present.
    """
    season_type, season = espn_event.get("seasonType"), espn_event.get("season")
    code = season_type.get("id") if isinstance(season_type, dict) else season_type
    if not code and isinstance(season, dict):
        code = season.get("type")
    return _STANDINGS_SEASON_TYPES.get(str(code or ""), "")


def _now():
    """Current time as epoch seconds (a seam for tests)."""
    return time.time()


def _tables(data):
    """Every standings table of an ESPN standings payload, outermost first.

    The root carries its own table when ESPN is filtered to one conference
    (college ``group=``); otherwise tables sit under ``children`` (and, with
    ``level=3``, their children).
    """
    tables = []
    nodes = [data]
    while nodes:
        node = nodes.pop(0)
        if not isinstance(node, dict):
            continue
        if isinstance(node.get("standings"), dict) and node["standings"]:
            tables.append(node["standings"])
        nodes.extend(node.get("children") or [])
    return tables


def _standings_table(data):
    """The first standings table of an ESPN standings payload (``{}`` if none)."""
    for child in data.get("children") or []:
        if isinstance(child, dict) and child.get("standings"):
            return child["standings"]
    return data.get("standings") or {}


def standings_season(data):
    """Season, season type and season status of an ESPN standings payload.

    The standings tables say which season and season type their rows describe;
    the top-level ``season`` is ESPN's *current* season, which can differ (MLB
    reports 2027 over 2026 tables in the offseason). ``season_status`` compares
    now with that season's regular-season dates: ``not_started``,
    ``in_progress`` or ``complete`` (``""`` when ESPN sends no dates).
    """
    table = _standings_table(data)
    year = table.get("season") or (data.get("season") or {}).get("year", "")
    season_type = _STANDINGS_SEASON_TYPES.get(str(table.get("seasonType", "")), "")
    status = ""
    for entry in data.get("seasons") or []:
        if not isinstance(entry, dict) or entry.get("year") != year:
            continue
        for kind in entry.get("types") or []:
            if not isinstance(kind, dict) or str(kind.get("id")) != "2":
                continue
            start, end = epoch_seconds(kind.get("startDate")), epoch_seconds(kind.get("endDate"))
            now = _now()
            if start and now < start:
                status = "not_started"
            elif end and now >= end:
                status = "complete"
            elif start:
                status = "in_progress"
    return {"season": year, "season_type": season_type, "season_status": status}


def _record(stats):
    """``(wins, losses)`` of a standings row, or ``None`` when it has neither.

    CFB rows have no ``losses`` stat, only the ``overall`` record ("12-2").
    """
    try:
        if "wins" in stats and "losses" in stats:
            return float(stats["wins"].get("value") or 0), float(stats["losses"].get("value") or 0)
        overall = str((stats.get("overall") or {}).get("displayValue", ""))
        wins, losses = overall.split("-")[:2]
        return float(wins), float(losses)
    except (AttributeError, TypeError, ValueError):
        return None


def _no_games_played(data):
    """True when every standings row has zero wins and zero losses."""
    rows = [e for table in _tables(data) for e in (table.get("entries") or []) if isinstance(e, dict)]
    if not rows:
        return False
    for entry in rows:
        # CBB repeats "wins"/"losses" for each split (home, road, vs. conference);
        # the first pair is the season total.
        stats = {}
        for s in entry.get("stats") or []:
            if isinstance(s, dict):
                stats.setdefault(s.get("name"), s)
        if _record(stats) != (0, 0):
            return False
    return True


def default_standings_season(data, requested, load):
    """Fall back to the last season with standings when none was requested.

    Between seasons ESPN's default standings are the upcoming season: a table
    of zeros, or preseason records. When the caller named no season and that
    season has no regular-season games yet (ESPN's dates say it has not
    started, the table is preseason, or no team has a win or a loss),
    ``load(year)`` fetches the prior season, which is kept only if it really
    is that season.

    Returns ``(data, defaulted_from)``; ``defaulted_from`` is the season that
    was skipped, or ``None`` when ``data`` is unchanged.
    """
    if requested not in (None, ""):
        return data, None
    info = standings_season(data)
    year = info["season"]
    if not isinstance(year, int):
        return data, None
    upcoming = (
        info["season_status"] == "not_started"
        or info["season_type"] == "preseason"
        or (info["season_status"] != "complete" and _no_games_played(data))
    )
    if not upcoming:
        return data, None
    prior = load(year - 1)
    if not isinstance(prior, dict) or prior.get("error") or standings_season(prior)["season"] != year - 1:
        return data, None
    return prior, year


def playoff_race(data):
    """``{"playoff_race": {"Clinched Division": [names], ...}}`` from an ESPN standings table, or ``{}``.

    ESPN's letter alone does not say it: "x" is a division title in MLB and a playoff berth in the WNBA.
    """
    race = {}
    for child in data.get("children") or []:
        for what, teams in playoff_race(child).get("playoff_race", {}).items():
            race.setdefault(what, []).extend(teams)
    for entry in (data.get("standings") or {}).get("entries") or []:
        for stat in entry.get("stats") or []:
            if stat.get("name") == "clincher" and stat.get("displayValue") and stat.get("description"):
                race.setdefault(stat["description"], []).append((entry.get("team") or {}).get("displayName", ""))
    return {"playoff_race": race} if race else {}


def standings_fields(data, requested, defaulted_from):
    """``season``/``season_type``/``season_status`` (and the default note) for a response."""
    info = standings_season(data)
    if requested not in (None, ""):
        try:
            info["season"] = int(requested)
        except (TypeError, ValueError):
            info["season"] = requested
        shown = _standings_table(data).get("season")
        if isinstance(shown, int) and isinstance(info["season"], int) and shown < info["season"]:
            # Asked for a season to come, ESPN answers with the current table.
            info["note"] = f"ESPN has no {info['season']} standings yet: these are the {shown} season's."
            info["season"] = shown
    if defaulted_from:
        info["defaulted_from"] = defaulted_from
        info["note"] = (
            f"The {defaulted_from} standings have no regular-season games yet; returned {info['season']}. "
            f"Pass season={defaulted_from} for the upcoming season's table."
        )
    return info


def fetch_season(loader, season_year, explicit):
    """Fetch a season-scoped resource, stepping back a year for an implied season.

    A season derived from the calendar (rather than requested by the caller) can
    point at a year ESPN does not serve yet. When the season was implied and the
    loader returns an error dict, retry the prior year and report the
    substitution. A successful payload, even an empty one, is returned as is;
    when the caller named a season, its error is returned untouched rather than
    answering about a different year.

    Args:
        loader: callable taking a year and returning an ESPN response dict.
        season_year: the season to try first.
        explicit: True when the caller supplied the season.

    Returns:
        ``(data, season_used, note)`` where note is None unless a year was
        substituted.
    """
    data = loader(season_year)
    if explicit or not isinstance(data, dict) or not data.get("error"):
        return data, season_year, None
    prior = season_year - 1
    fallback = loader(prior)
    if not isinstance(fallback, dict) or fallback.get("error"):
        return data, season_year, None
    note = f"season {season_year} has no data yet; returned {prior}. Pass the season explicitly to query {season_year}."
    logger.debug("season %s empty; fell back to %s", season_year, prior)
    return fallback, prior, note


_TEAM_REF = re.compile(r"/sports/([^/?]+)/leagues/([^/?]+)/(?:seasons/\d+/)?teams/(\d+)")


def _league_team_names(sport, league):
    """``{team_id: displayName}`` for a league from one site-API teams request (cached)."""
    cache_key = f"league_team_names:{sport}/{league}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    url = f"https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/teams?limit=1000"
    raw, err = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter, max_retries=0)
    names = {}
    if not err:
        try:
            data = json.loads(raw.decode())
            for sport_entry in data.get("sports", []):
                for league_entry in sport_entry.get("leagues", []):
                    for entry in league_entry.get("teams", []):
                        team = entry.get("team", {}) if isinstance(entry, dict) else {}
                        if team.get("id") and team.get("displayName"):
                            names[str(team["id"])] = team["displayName"]
        except (json.JSONDecodeError, ValueError, AttributeError):
            names = {}
    _cache_set(cache_key, names, ttl=3600 if names else 60)
    return names


def espn_team_id(sport_path, team):
    """``(id, None)`` for a team's ESPN id, abbreviation or name, else ``(None, error)``.

    ESPN's schedule takes "SF", but its rows carry only the id, so the games could not be checked.
    A short code the list does not settle is passed to ESPN as given.
    """
    text = str(team).strip()
    if text.isdigit():
        return text, None
    if isinstance(team, (bool, float)) or re.search(r"[/?#]", text):
        return None, {"error": True, "message": f"Invalid team {team!r}: give a name, an abbreviation or an id."}
    row, error = espn_team(sport_path, text)
    if row:
        return row["id"], None
    return (text, None) if error.pop("unknown") and text.isalpha() and len(text) <= 4 else (None, error)


def espn_team_code(sport_path, team):
    """``(abbreviation, None)`` for a team's code or name, for a source that knows teams by their code only.

    A code of up to three letters is kept: the source may have teams ESPN's list no longer has.
    """
    text = str(team).strip()
    if text.isalpha() and len(text) <= 3 and "".join(_team_words(text)) not in _TEAM_NICKNAMES.get(sport_path, {}):
        return _TEAM_CODE_ALIASES.get(sport_path, {}).get(text.casefold(), text).upper(), None
    row, error = espn_team(sport_path, text)
    if row:
        return str(row["abbreviation"]).upper(), None
    return (text.upper(), None) if error.pop("unknown") and text.isalpha() and len(text) <= 4 else (None, error)


def espn_team(sport_path, text):
    """``(row of ESPN's team list, None)``, else ``(None, error)``; ``error["unknown"]``: no team there has the name."""
    label = _LEAGUE_LABELS.get(sport_path) or sport_path.split("/")[-1].upper()
    data = espn_request(sport_path, "teams", {"limit": 1000})
    rows = [] if isinstance(data, dict) and data.get("error") else _team_list(data)
    if not rows:
        reason = f" ({data['message']})" if isinstance(data, dict) and data.get("message") else ""
        return None, {"error": True, "message": f"ESPN's {label} team list could not be read{reason}.", "unknown": True}
    found, near = match_team(sport_path, text, rows)
    if found:
        return found, None
    message = f"No single {label} team is called '{text}'."
    if near:
        message += " It can mean " + ", ".join(f"{t.get('displayName')} ({t['id']})" for t in near[:8]) + "."
    return None, {"error": True, "message": f"{message} Use the full name, or the id from get_teams.", "unknown": not near}


def match_team(sport_path, text, rows, partial=True):
    """``(row, [])`` for the one team that ``text`` names, else ``(None, the teams it can mean)``.

    ``rows`` have ESPN's team fields. A code comes first, then a name ("49ers", "San Francisco"), then what fans
    say ("Niners"), then part of a name ("Blazers"). Part of a college's name is not enough to pick it, nor
    anyone's with ``partial=False``.
    """
    code = str(text).strip().casefold()
    code = _TEAM_CODE_ALIASES.get(sport_path, {}).get(code, code)
    words = _team_words(text)
    said = _team_words(_TEAM_NICKNAMES.get(sport_path, {}).get("".join(words)))

    def called(name, spelled):
        fields = ("displayName", "shortDisplayName", "name", "location")
        return [t for t in rows if name and spelled(name) in {spelled(_team_words(t.get(field))) for field in fields}]

    def within(name):
        return [t for t in rows if name and f" {' '.join(name)} " in f" {' '.join(_team_words(t.get('displayName')))} "]

    coded = [t for t in rows if str(t.get("abbreviation") or "").casefold() == code]
    part = within(words)
    # A row with only the full name (a schedule's team) still has the nickname's team in it.
    near = coded or called(words, tuple) or called(words, "".join) or called(said, tuple) or within(said)
    if len({t["id"] for t in near}) == 1:
        return near[0], []
    if not near and len(part) == 1 and partial and sport_path not in _OTHER_COLLEGE_SPORT:
        return part[0], []
    return None, near or part


#: One spelling for what is written in several ways: "St. John's", "Saint Johns"; "Ohio St", "Ohio State"; "LA", "Los Angeles".
_TEAM_WORDS = {"saint": "st", "state": "st", "the": ""}


@functools.lru_cache(maxsize=16384)
def _team_words(name):
    """The words of a team's name without case, accents and punctuation: "San José State" -> ("san", "jose", "st")."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", str(name or "").casefold()) if not unicodedata.combining(c))
    plain = re.sub(r"[^a-z0-9]+", " ", re.sub(r"[.'’‘ʻ`]", "", plain).replace("&", " and "))
    plain = re.sub(r"\bnew york\b", "ny", re.sub(r"\blos angeles\b", "la", plain))
    return tuple(word for word in (_TEAM_WORDS.get(w, w) for w in plain.split()) if word)


def _team_list(data):
    """The rows of ESPN's ``teams`` reply that carry an id (as a string); ``[]`` when it cannot be read."""
    try:
        entries = [entry for sport in data["sports"] for league in sport["leagues"] for entry in league["teams"]]
    except (KeyError, TypeError):
        return []
    teams = [entry.get("team") for entry in entries if isinstance(entry, dict)]
    return [{**t, "id": str(t["id"])} for t in teams if isinstance(t, dict) and t.get("id")]


_LEAGUE_LABELS = {"football/college-football": "CFB", "basketball/mens-college-basketball": "CBB"}
#: Codes that other sources write, and ESPN's own.
_TEAM_CODE_ALIASES = {
    "basketball/nba": {"gsw": "gs", "nyk": "ny", "sas": "sa", "nop": "no", "was": "wsh", "pho": "phx", "uta": "utah", "brk": "bkn", "cho": "cha"},
    "hockey/nhl": {"lak": "la", "njd": "nj", "sjs": "sj", "tbl": "tb", "uta": "utah", "mon": "mtl", "was": "wsh", "veg": "vgk"},
    "baseball/mlb": {"kcr": "kc", "sdp": "sd", "sfg": "sf", "tbr": "tb", "az": "ari", "cws": "chw", "oak": "ath", "was": "wsh"},
    "football/nfl": {
        "gbp": "gb", "gnb": "gb", "kcc": "kc", "kan": "kc", "lvr": "lv", "nos": "no", "nor": "no", "nwe": "ne", "sfo": "sf", "tam": "tb",
        "was": "wsh", "jac": "jax",
    },
    "basketball/wnba": {"lva": "lv", "nyl": "ny", "las": "la", "gsv": "gs", "was": "wsh", "pho": "phx"},
}
#: What fans and headlines call a team when no part of its name says it. ESPN's list has none of these.
_TEAM_NICKNAMES = {
    "football/nfl": {
        "niners": "49ers", "fortyniners": "49ers", "pats": "Patriots", "jags": "Jaguars", "bucs": "Buccaneers", "vikes": "Vikings",
        "commies": "Commanders", "fins": "Dolphins", "phins": "Dolphins", "philly": "Eagles", "hawks": "Seahawks", "cards": "Cardinals",
    },
    "basketball/nba": {
        "sixers": "76ers", "philly": "76ers", "cavs": "Cavaliers", "mavs": "Mavericks", "wolves": "Timberwolves", "twolves": "Timberwolves",
        "dubs": "Warriors", "clips": "Clippers", "wiz": "Wizards", "pels": "Pelicans", "grizz": "Grizzlies", "celts": "Celtics",
        "knickerbockers": "Knicks", "okcthunder": "Thunder",
    },
    "basketball/wnba": {"valks": "Valkyries"},
    "hockey/nhl": {
        "habs": "Canadiens", "pens": "Penguins", "caps": "Capitals", "bolts": "Lightning", "avs": "Avalanche", "canes": "Hurricanes",
        "preds": "Predators", "sens": "Senators", "isles": "Islanders", "hawks": "Blackhawks", "nucks": "Canucks", "philly": "Flyers",
    },
    "baseball/mlb": {
        "dbacks": "Diamondbacks", "yanks": "Yankees", "cards": "Cardinals", "nats": "Nationals", "phils": "Phillies", "philly": "Phillies",
        "os": "Orioles", "as": "Athletics", "oaklandas": "Athletics", "oaklandathletics": "Athletics", "ms": "Mariners", "cubbies": "Cubs",
        "stros": "Astros", "bucs": "Pirates", "buccos": "Pirates", "halos": "Angels", "pads": "Padres",
    },
    "football/college-football": {"bama": "Alabama", "mizzou": "Missouri", "vandy": "Vanderbilt"},
    "basketball/mens-college-basketball": {
        "bama": "Alabama", "mizzou": "Missouri", "vandy": "Vanderbilt", "zags": "Gonzaga", "cuse": "Syracuse", "nova": "Villanova",
    },
}


def _resolve_team_ref(ref_url: str) -> str:
    """Follow an ESPN team $ref URL and return the team's displayName.

    Same pattern as ``_resolve_athlete_ref`` but for team references. A
    futures market lists every team, so the name comes from the league's team
    list (one request for all of them) before falling back to the ref itself.
    Returns empty string on any failure (safe fallback).
    """
    if not ref_url:
        return ""

    cache_key = f"team_ref:{ref_url}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    match = _TEAM_REF.search(ref_url)
    if match:
        name = _league_team_names(match.group(1), match.group(2)).get(match.group(3), "")
        if name:
            _cache_set(cache_key, name, ttl=3600)
            return name

    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(ref_url, headers=headers, timeout=5)
    if err:
        _cache_set(cache_key, "", ttl=60)
        return ""

    try:
        data = json.loads(raw.decode())
        name = data.get("displayName") or data.get("name") or ""
        _cache_set(cache_key, name, ttl=3600)
        return name
    except (json.JSONDecodeError, ValueError):
        _cache_set(cache_key, "", ttl=60)
        return ""


def espn_core_request(sport_path, resource_path, ttl=300):
    """ESPN Core API request. Rate-limited and cached.

    Args:
        sport_path: e.g. "football/nfl", "basketball/nba"
        resource_path: Path after the league, e.g. "seasons/2025/futures"
        ttl: Cache TTL in seconds.
    """
    mapping = CORE_LEAGUE_MAP.get(sport_path)
    if not mapping:
        return {"error": True, "message": f"Unknown sport path for core API: {sport_path}"}
    sport, league = mapping

    cache_key = f"espn_core:{sport}:{league}:{resource_path}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    url = f"https://sports.core.api.espn.com/v2/sports/{sport}/leagues/{league}/{resource_path}"
    headers = {"User-Agent": _USER_AGENT}
    raw, err = _http_fetch(url, headers=headers, rate_limiter=_espn_rate_limiter)
    if err:
        return err
    try:
        data = json.loads(raw.decode())
        _cache_set(cache_key, data, ttl=ttl)
        return data
    except (json.JSONDecodeError, ValueError):
        return {"error": True, "message": "ESPN core API returned invalid JSON"}


def name_subject(result, kind, sport_path, subject_id):
    """``result`` with the team or player it is about first: ``{"team": {"id", "name"}, ...}``.

    Two results that named only an id had their figures swapped in a comparison. A
    name that cannot be read is left out; it never fails the result.
    """
    sport, league = CORE_LEAGUE_MAP.get(sport_path) or sport_path.split("/", 1)
    folder = {"team": "teams", "player": "athletes"}[kind]
    url = f"https://sports.core.api.espn.com/v2/sports/{sport}/leagues/{league}/{folder}/{subject_id}"
    name = _resolve_athlete_ref(url)["name"]
    return {kind: {"id": str(subject_id), "name": name}, **result} if name else result


def _core_path(ref_url):
    """The path after ``/leagues/<league>/`` of a core API ``$ref`` URL (``""`` if none)."""
    parts = str(ref_url or "").split("/leagues/", 1)
    if len(parts) < 2 or "/" not in parts[1]:
        return ""
    return parts[1].split("/", 1)[1].split("?", 1)[0]


def espn_poll_labels(ranking):
    """When one poll was published and which week of which season phase it is."""
    occurrence = ranking.get("occurrence") or {}
    season_type = (ranking.get("season") or {}).get("type") or {}
    return {
        "date": ranking.get("date", ""),
        "headline": ranking.get("headline", ""),
        "week_label": occurrence.get("displayValue", ""),
        "season_type": season_type.get("name", "") if isinstance(season_type, dict) else "",
    }


def espn_rankings_week(data):
    """The week the returned polls belong to, and how many regular-season weeks have a poll.

    ``latestWeek`` is the current season's week whatever season was asked for;
    ``requestedSeason`` describes the polls actually returned (for a past
    season, its last poll: the postseason one). A week read through
    ``espn_week_rankings`` is always a regular-season week.
    """
    if data.get("week"):
        return {
            "week": data["week"],
            "week_label": f"Week {data['week']}",
            "season_type": "Regular Season",
            "regular_season_weeks": None,
        }
    requested = data.get("requestedSeason") or {}
    week = requested.get("week") or data.get("latestWeek") or {}
    value = str(week.get("value") or week.get("number") or "")
    regular = [c.get("weekCount") for c in data.get("weekCounts") or [] if str(c.get("type")) == "2"]
    return {
        "week": int(value) if value.isdigit() else value,
        "week_label": week.get("displayValue", ""),
        "season_type": (requested.get("type") or {}).get("name", ""),
        "regular_season_weeks": regular[0] if regular else None,
    }


def espn_week_rankings(sport_path, season, week):
    """The polls of one regular-season week of a past or current season.

    The site API's ``rankings`` ignores the season once a week is given (it
    returns that week of the current season), so the week is read from the core
    API instead: one request for the poll list, one per poll, and one for the
    team list the polls' team links are resolved against. Returns the site
    API's shape (``{"rankings": [...]}``) so the league normalizers apply.
    """
    listing = espn_core_request(sport_path, f"seasons/{season}/types/2/weeks/{week}/rankings", ttl=3600)
    if listing.get("error"):
        return listing
    teams_data = espn_request(sport_path, "teams", {"limit": 1000})
    if teams_data.get("error"):
        return teams_data
    teams = {}
    for sport in teams_data.get("sports", []):
        for league in sport.get("leagues", []):
            for wrapper in league.get("teams", []):
                team = wrapper.get("team", {})
                logo = (team.get("logos") or [{}])[0].get("href", "")
                teams[str(team.get("id", ""))] = {**team, "logo": team.get("logo") or logo}
    rankings = []
    for item in listing.get("items") or []:
        path = _core_path((item or {}).get("$ref"))
        if not path:
            continue
        poll = espn_core_request(sport_path, path, ttl=3600)
        if poll.get("error"):
            return poll
        ranks = []
        for rank in poll.get("ranks") or []:
            ref = str((rank.get("team") or {}).get("$ref", ""))
            team_id = ref.split("/teams/")[-1].split("?")[0] if "/teams/" in ref else ""
            ranks.append(
                {
                    **rank,
                    "team": teams.get(team_id, {"id": team_id}),
                    "recordSummary": (rank.get("record") or {}).get("summary", ""),
                }
            )
        rankings.append({**poll, "ranks": ranks})
    return {"rankings": rankings, "week": int(week)}


# ============================================================
# Shared Normalizers — Injuries, Transactions, Stats, Futures, Depth Charts
# ============================================================


def _as_dict(value):
    """``value`` when it is a dict, else ``{}`` (ESPN sends null for absent objects)."""
    return value if isinstance(value, dict) else {}


_ATHLETE_LINK_ID = re.compile(r"/player/(?:\w+/)?_/id/(\d+)(?:/|$)")


def _injured_athlete_id(athlete):
    """ESPN's ``athlete.id``, else the id in the athlete's player-page links.

    The injuries feed sends no ``athlete.id``; each player's ESPN links
    carry it as ``.../player/_/id/<id>/<slug>`` or ``.../player/_/id/<id>``.
    """
    if athlete.get("id") not in (None, ""):
        return athlete["id"]
    links = athlete.get("links")
    for link in links if isinstance(links, list) else []:
        match = _ATHLETE_LINK_ID.search(str(_as_dict(link).get("href", "")))
        if match:
            return match.group(1)
    return None


def normalize_injuries(data):
    """Normalize ESPN injuries response (shared across all US sports).

    Input: full response from ``espn_request(SPORT_PATH, "injuries")``.

    ``athlete_id`` is ESPN's own athlete id (as a string) or None; a record
    without one is ``unresolved``. Names are never hashed or fuzzily joined
    into an id.
    """
    teams = []
    records = native = 0
    team_entries = _as_dict(data).get("injuries")
    for team_entry in team_entries if isinstance(team_entries, list) else []:
        if not isinstance(team_entry, dict):
            continue
        injuries = []
        injury_entries = team_entry.get("injuries")
        for inj in injury_entries if isinstance(injury_entries, list) else []:
            if not isinstance(inj, dict):
                continue
            # ESPN's NFL report lists players cleared to play as "Active"
            # (about 600 a week); they are not injuries.
            if inj.get("status") == "Active":
                continue
            athlete = _as_dict(inj.get("athlete"))
            details = _as_dict(inj.get("details"))
            inj_type = _as_dict(inj.get("type"))
            athlete_id = _injured_athlete_id(athlete)
            athlete_id = str(athlete_id) if type(athlete_id) in (str, int) else None
            if not athlete_id or athlete_id != athlete_id.strip():
                athlete_id = None
            injuries.append(
                {
                    "name": athlete.get("displayName", ""),
                    "position": _as_dict(athlete.get("position")).get("abbreviation", ""),
                    "status": inj.get("status", ""),
                    # ESPN's top-level ``type`` is the status again ("out"); the
                    # injury itself ("Ankle") is ``details.type``.
                    "type": details.get("type") or inj_type.get("description", inj_type.get("name", "")),
                    "detail": details.get("detail", ""),
                    "side": details.get("side", ""),
                    "return_date": details.get("returnDate", ""),
                    # When ESPN last updated this entry, so a caller can tell new from old.
                    "reported_at": inj.get("date") or "",
                    "athlete_id": athlete_id,
                    "identity_status": "provider-native" if athlete_id else "unresolved",
                    "id_namespace": "espn" if athlete_id else None,
                }
            )
            records += 1
            native += athlete_id is not None
        teams.append(
            {
                "team": team_entry.get("displayName", ""),
                "team_id": str(team_entry.get("id", "")),
                "injuries": injuries,
                "count": len(injuries),
            }
        )
    return {
        "return_date_note": "return_date is ESPN's estimate, often only the team's next game; no return is confirmed.",
        "teams": teams,
        "count": len(teams),
        "identity_summary": {"records": records, "provider_native": native, "unresolved": records - native},
        "caveats": [
            "A player absent from this report is not confirmed healthy; it lists only what ESPN publishes.",
            "Records without athlete_id are unresolved and are not matched to other sources by name.",
        ],
    }


def normalize_transactions(data):
    """Normalize ESPN transactions response (shared across all US sports).

    Input: full response from ``espn_request(SPORT_PATH, "transactions")``.
    """
    transactions = []
    for txn in data.get("transactions", []):
        team = txn.get("team", {})
        transactions.append(
            {
                "date": txn.get("date", ""),
                "team": team.get("displayName", ""),
                "team_abbreviation": team.get("abbreviation", ""),
                "description": txn.get("description", ""),
            }
        )
    return {"transactions": transactions, "count": len(transactions)}


def normalize_core_stats(data):
    """Normalize ESPN core API team/player statistics.

    Input: parsed JSON from the core API statistics endpoint.
    Works for both team and player stats — same structure.
    """
    splits = data.get("splits", {})
    categories = []
    for cat in splits.get("categories", []):
        stats = []
        for stat in cat.get("stats", []):
            entry = {
                "name": stat.get("name", ""),
                "display_name": stat.get("displayName", ""),
                "abbreviation": stat.get("abbreviation", ""),
                "value": stat.get("value"),
                "display_value": stat.get("displayValue", ""),
            }
            if "rank" in stat:
                entry["rank"] = stat["rank"]
                entry["rank_display"] = stat.get("rankDisplayValue", "")
            if "perGameValue" in stat:
                entry["per_game"] = stat["perGameValue"]
                entry["per_game_display"] = stat.get("perGameDisplayValue", "")
            stats.append(entry)
        categories.append(
            {
                "name": cat.get("displayName", cat.get("name", "")),
                "stats": stats,
            }
        )
    return {"categories": categories, "count": len(categories)}


_BASKETBALL_KEY_STATS = (
    "avgPoints", "fieldGoalPct", "threePointPct", "freeThrowPct", "effectiveFGPct",
    "avgRebounds", "avgAssists", "avgTurnovers", "avgSteals", "avgBlocks",
)
_FOOTBALL_KEY_STATS = (
    "totalPointsPerGame", "netYardsPerGame", "netPassingYardsPerGame", "rushingYardsPerGame", "completionPct",
    "QBRating", "thirdDownConvPct", "redzoneTouchdownPct", ("Defense", "sacks"),
    "totalGiveaways", "totalTakeaways", "turnOverDifferential",
)
# The numbers a team is compared by. A name two categories share is given with its category.
_TEAM_KEY_STATS = {
    "basketball": _BASKETBALL_KEY_STATS,
    "football": _FOOTBALL_KEY_STATS,
    "hockey": (
        "avgGoals", "avgGoalsAgainst", "powerPlayPct", "penaltyKillPct",
        "avgShots", "avgShotsAgainst", "savePct", "faceoffPercent",
    ),
    "baseball": (
        "runs", "homeRuns", "avg", "onBasePct", "slugAvg", "OPS", "stolenBases",
        "ERA", "WHIP", "strikeoutsPerNineInnings", "opponentAvg", "errors",
    ),
}


# Checked against every team's value: these leagues' ranks do rank the league. The NBA's were up to 24
# places off the order of its 30 teams, and college ranks run past the size of the top division.
_RANKED_LEAGUES = {"football/nfl", "hockey/nhl", "baseball/mlb", "basketball/wnba"}
# First in giveaways is the worst team, and strikeouts per nine had ranks past 600 in a league of 30.
_MISLEADING_RANKS = {"totalGiveaways", "strikeoutsPerNineInnings"}


_LEADERS_SECONDS = 3.0
# What a team's season leaders are named for: (name, ESPN's group of players, its stat).
_LEADER_STATS = {
    "basketball": [(name, "game", name) for name in ("points", "rebounds", "assists")],
    "hockey": [(name, "team", name) for name in ("points", "goals", "assists")],
    "football": [
        ("points", "scoring", "totalPoints"), ("passing_yards", "passing", "passingYards"),
        ("rushing_yards", "rushing", "rushingYards"), ("receiving_yards", "receiving", "receivingYards"),
    ],
    "baseball": [
        ("home_runs", "batting", "homeRuns"), ("runs_batted_in", "batting", "RBIs"), ("hits", "batting", "hits"),
        ("pitching_wins", "pitching", "wins"), ("pitching_strikeouts", "pitching", "strikeouts"), ("saves", "pitching", "saves"),
    ],
}


def season_leaders(sport_path, team_id, season, season_type=2, seconds=_LEADERS_SECONDS):
    """Who leads a team over a whole season; None when that cannot be read.

    "Who leads the Lakers in points this season?" was answered with the sum of their last ten games, led by
    Reaves: he has 25.4 a game to Doncic's 36.5. Basketball goes by the average per game, the others by totals.
    """
    if str(season_type) not in ("2", "3"):
        return None
    found = queue.Queue()
    # A page that trickles in never times out, and Python waits at exit for a pool's threads, not for a daemon.
    read = functools.partial(copy_context().run, _read_season_leaders, sport_path, team_id, season, season_type, seconds)
    threading.Thread(target=lambda: found.put(read()), daemon=True).start()
    try:
        return found.get(timeout=seconds)
    except queue.Empty:
        return None


def _read_season_leaders(sport_path, team_id, season, season_type, seconds):
    sport, college = sport_path.split("/")[0], "college" in sport_path
    try:
        page = espn_with_deadline(
            time.monotonic() + seconds, espn_request, sport_path, f"teams/{team_id}/athletes/statistics",
            {"season": season, "seasontype": season_type}, max_retries=0,
        )
        # A postseason that has not begun comes back as the regular season. A college team's page is its whole
        # season, whichever part is asked for.
        shown = page["requestedSeason"]
        if shown["year"] != int(season) or not (college or shown["type"] == int(season_type)):
            return None
        groups = {group["name"]: group["leaders"] for group in page["results"]}
        leaders, others = {}, []
        for name, group, stat in _LEADER_STATS[sport]:
            ranked = []
            for row in groups.get(group, []):
                stats = {s["name"]: s for part in row["statistics"] for s in part["stats"]}
                total = int(stats[stat]["value"])
                games = int((stats.get("gamesPlayed") or stats["games"])["value"])
                average = stats[f"avg{stat.capitalize()}"] if sport == "basketball" else None
                per_game = {"per_game": float(average["displayValue"])} if average else {}
                ranked.append((average["value"] if average else total,
                               {"player": row["athlete"]["displayName"], **per_game, "total": total, "games": games}))
            ranked = sorted((pair for pair in ranked if pair[0] > 0), key=lambda pair: pair[0], reverse=True)
            if not ranked:
                continue
            third = ranked[:3][-1][0]
            leaders[name] = [row for value, row in ranked if value >= third][:6]
            # A star with four games leads per game, and somebody with thirty has the most points.
            first, most = ranked[0][1], max(row["total"] for _, row in ranked)
            if most > first["total"]:
                tops = "; ".join(f"{row['player']}, {most} in {row['games']}" for _, row in ranked if row["total"] == most)
                others.append(f" In {name} {first['player']} leads per game, in {first['games']} game{'s' * (first['games'] != 1)}, "
                              f"but the most in total: {tops}.")
        if not leaders:
            return None
        if college:
            part = "season, bowls included" if sport == "football" else "season, tournaments included"
        else:
            part = "postseason" if int(season_type) == 3 else "regular season"
        ends = sport_path.startswith(_END_YEAR_SEASON_SPORTS) and sport_path != "basketball/wnba"
        note = "By average per game, the usual measure: say that it is per game." if sport == "basketball" else "Season totals."
        note += " Only games for this team count, and a player may have left it since."
        return {"season": f"{season_span(season) if ends else season} {part}", "note": note + "".join(others) + " Then name both, with their games." * bool(others), **leaders}
    except Exception:  # noqa: BLE001 — an addition to an answer that stands without it
        return None


def normalize_team_stats(data, sport_path):
    """``normalize_core_stats`` with a team's main numbers first, as ``{"key_stats": {label: "30.5 (1st)"}}``."""
    result = normalize_core_stats(data)
    found = {}
    for category in result["categories"]:
        for stat in category["stats"]:
            if sport_path == "basketball/nba":
                stat.pop("rank", None)
                stat.pop("rank_display", None)
            if stat["name"].endswith("Pct") and not stat["value"]:
                continue  # ESPN sends 0 for a percentage it does not have.
            shown = stat["display_value"]
            if stat.get("rank_display") and sport_path in _RANKED_LEAGUES and stat["name"] not in _MISLEADING_RANKS:
                shown += f" ({stat['rank_display']})"
            found.setdefault(stat["name"], (stat["display_name"], shown))
            found[category["name"], stat["name"]] = (f"{category['name']} {stat['display_name']}", shown)
    wanted = _TEAM_KEY_STATS.get(sport_path.split("/")[0], ())
    key_stats = dict(found[name] for name in wanted if name in found)
    return {"key_stats": key_stats, **result} if key_stats else result


def _future_group_priority(group):
    provider = group.get("provider")
    priority = provider.get("priority") if isinstance(provider, dict) else None
    try:
        priority = float(priority)
    except (TypeError, ValueError):
        return math.inf
    return priority if math.isfinite(priority) else math.inf


def _preferred_future_group(item):
    """Return the one usable sportsbook group a futures market reports.

    ESPN returns a group per sportsbook, and a market carrying two of them
    lists every competitor twice at different prices. The lowest finite
    numeric `priority` wins; numeric strings are accepted, while missing or
    invalid priorities sort last. Original response order breaks all ties.
    Groups without mapping-shaped book entries cannot be selected.
    """
    candidates = []
    for index, group in enumerate(item.get("futures", []) or []):
        if not isinstance(group, dict):
            continue
        books = group.get("books")
        if not isinstance(books, list) or not any(isinstance(book, dict) for book in books):
            continue
        candidates.append((index, group))
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda candidate: (_future_group_priority(candidate[1]), candidate[0]),
    )[1]


def normalize_futures(data, limit=25):
    """Normalize ESPN core API futures response.

    Resolves athlete/team $ref links for each book entry.

    Args:
        data: Parsed JSON from the core API futures endpoint.
        limit: Max entries per futures market.
    """
    futures = []
    for item in data.get("items", []):
        entries = []
        future_group = _preferred_future_group(item)
        if future_group is not None:
            usable_books = [book for book in future_group["books"] if isinstance(book, dict)]
            for book in usable_books[:limit]:
                athlete_ref = book.get("athlete", {})
                team_ref = book.get("team", {})
                name = ""
                athlete_id = ""
                if isinstance(athlete_ref, dict) and athlete_ref.get("$ref"):
                    resolved = _resolve_athlete_ref(athlete_ref["$ref"])
                    name = resolved["name"]
                    athlete_id = resolved["id"]
                elif isinstance(team_ref, dict) and team_ref.get("$ref"):
                    name = _resolve_team_ref(team_ref["$ref"])
                entry = {
                    "name": name,
                    "value": book.get("value", ""),
                }
                if athlete_id:
                    entry["id"] = athlete_id
                entries.append(entry)
        market = {
            "id": item.get("id", ""),
            "name": item.get("displayName", item.get("name", "")),
            "entries": entries,
            "count": len(entries),
        }
        provider = future_group.get("provider") if future_group else None
        provider_name = provider.get("name", "") if isinstance(provider, dict) else ""
        if provider_name:
            market["provider"] = provider_name
        futures.append(market)
    return {"futures": futures, "count": len(futures)}


def normalize_depth_chart(data):
    """Normalize ESPN depth chart response (shared across NFL, NBA, MLB).

    Input: full response from ``espn_request(SPORT_PATH, "teams/{id}/depthcharts")``.
    """
    charts = []
    for chart in data.get("depthchart", []):
        positions = []
        for pos_key, pos_data in chart.get("positions", {}).items():
            pos_info = pos_data.get("position", {})
            athletes = []
            for i, ath in enumerate(pos_data.get("athletes", [])):
                athletes.append(
                    {
                        "depth": i + 1,
                        "id": str(ath.get("id", "")),
                        "name": ath.get("displayName", ""),
                    }
                )
            positions.append(
                {
                    "key": pos_key,
                    "name": pos_info.get("displayName", pos_info.get("name", pos_key)),
                    "abbreviation": pos_info.get("abbreviation", pos_key.upper()),
                    "athletes": athletes,
                }
            )
        charts.append(
            {
                "name": chart.get("name", ""),
                "positions": positions,
                "count": len(positions),
            }
        )
    team = _as_dict(data.get("team"))
    named = {"team": {"id": str(team.get("id", "")), "name": team["displayName"]}} if team.get("displayName") else {}
    return {**named, "charts": charts, "count": len(charts)}


def normalize_boxscore(boxscore):
    """Normalize an ESPN summary box score into per-team aggregates + player tables.

    ESPN splits the box score into two parallel arrays:

    - ``boxscore["teams"][]``   — flat team-aggregate stats, each entry shaped
      ``{"name": ..., "label": ..., "displayValue": ...}`` with **no athletes**.
    - ``boxscore["players"][]`` — the per-player stat tables, each with a
      ``statistics`` group carrying ``labels`` and an ``athletes`` list.

    Player rows live ONLY under ``players``. Earlier code read ``athletes`` from
    ``teams`` (which never has them) and always produced an empty box score while
    silently discarding the team ``displayValue`` totals. This helper reads both
    sub-trees and matches them by team id.

    Returns a list of per-team dicts: ``team``, ``team_stats`` (label -> value),
    and ``statistics`` (player stat groups with populated ``athletes``).
    """
    # ESPN may send ``"boxscore": null`` (e.g. not-yet-started games); guard so
    # the normalizer degrades to an empty box score instead of raising.
    boxscore = boxscore or {}
    teams = boxscore.get("teams", [])
    players_by_team = {}
    for pt in boxscore.get("players", []):
        tid = str(pt.get("team", {}).get("id", ""))
        if tid:
            players_by_team[tid] = pt

    result = []
    for bt in teams:
        team = bt.get("team", {})
        tid = str(team.get("id", ""))

        # Team-aggregate stats: a flat displayValue list, except MLB, which
        # groups them ({"name": "batting", "stats": [...]}). Grouped stats are
        # keyed by ESPN's name: abbreviations repeat (fielding "PO" is both
        # putouts and pickoffs).
        team_stats = {}
        for s in bt.get("statistics", []):
            label = s.get("label") or s.get("name", "")
            if not label:
                continue
            if isinstance(s.get("stats"), list):
                team_stats[label] = {
                    stat.get("name", ""): stat.get("displayValue", "") for stat in s["stats"] if isinstance(stat, dict)
                }
            else:
                team_stats[label] = s.get("displayValue", "")

        # Per-player stat tables (from the parallel "players" array)
        statistics = []
        for stat_group in players_by_team.get(tid, {}).get("statistics", []):
            # ESPN labels the NHL shootout-goals column "SOG", which reads as
            # shots on goal (that column is "S"); use its key instead.
            labels = list(stat_group.get("labels", []))
            for i, key in enumerate(stat_group.get("keys", [])[: len(labels)]):
                if (labels[i], key) == ("SOG", "shootoutGoals"):
                    labels[i] = key
            athletes_stats = []
            for ath in stat_group.get("athletes", []):
                athlete = ath.get("athlete", {})
                athletes_stats.append(
                    {
                        "name": athlete.get("displayName", ""),
                        "jersey": athlete.get("jersey", ""),
                        "position": athlete.get("position", {}).get("abbreviation", ""),
                        "starter": ath.get("starter", False),
                        "did_not_play": ath.get("didNotPlay", False),
                        "stats": dict(zip(labels, ath.get("stats", []))),
                    }
                )
            totals = stat_group.get("totals", [])
            statistics.append(
                {
                    # MLB names its tables in "type" (batting, pitching), not "name".
                    "category": stat_group.get("name") or stat_group.get("type", ""),
                    "labels": labels,
                    "athletes": athletes_stats,
                    "totals": dict(zip(labels, totals)) if totals else {},
                }
            )

        result.append(
            {
                "team": {
                    "id": tid,
                    "name": team.get("displayName", ""),
                    "abbreviation": team.get("abbreviation", ""),
                },
                "team_stats": team_stats,
                "statistics": statistics,
            }
        )
    return result


def normalize_scoring_plays(summary_data, competitors=None):
    """Normalize scoring plays from an ESPN game summary.

    Prefers the curated top-level ``scoringPlays`` array (present for some sports,
    e.g. football/soccer). When it is absent — as it is for NBA, NHL, MLB, and
    college basketball summaries — derives scoring plays from the ``plays`` array
    by filtering on the ``scoringPlay`` flag. Both code paths emit the same shape,
    so consumers no longer get a silently-empty list for sports ESPN doesn't curate.

    ``competitors`` is the connector's normalized competitors list (each entry
    shaped ``{"team": {"id", "name", "abbreviation"}, ...}``). It backfills team
    identity for plays-derived entries, which carry only ``team.id``. Building the
    lookup here keeps the per-connector call sites free of duplicated glue.
    """
    # Guard against ESPN sending ``null`` for the whole summary or the plays list
    # (e.g. not-yet-started games) so we degrade to an empty list, never raise.
    summary_data = summary_data or {}
    team_lookup = {}
    for c in competitors or []:
        team = c.get("team", {})
        tid = str(team.get("id", ""))
        if tid:
            team_lookup[tid] = {
                "name": team.get("name", ""),
                "abbreviation": team.get("abbreviation", ""),
            }
    source = summary_data.get("scoringPlays")
    if not source:
        source = [p for p in (summary_data.get("plays") or []) if p.get("scoringPlay")]

    # The curated football list has no wall-clock time; the same play inside its drive does.
    drive_times = {}
    drives = summary_data.get("drives") or {}
    for drive in [*(drives.get("previous") or []), drives.get("current") or {}]:
        for play in drive.get("plays") or []:
            if play.get("id") and play.get("wallclock"):
                drive_times[str(play["id"])] = play["wallclock"]

    scoring_plays = []
    for sp in source:
        team = sp.get("team", {})
        tid = str(team.get("id", ""))
        info = team_lookup.get(tid, {})
        scoring_plays.append(
            {
                "period": sp.get("period", {}).get("number", ""),
                "clock": sp.get("clock", {}).get("displayValue", ""),
                "wallclock": sp.get("wallclock") or drive_times.get(str(sp.get("id", "")), ""),
                "type": sp.get("type", {}).get("text", ""),
                "text": sp.get("text", ""),
                "team": {
                    "id": tid,
                    "name": team.get("displayName") or team.get("name") or info.get("name", ""),
                    "abbreviation": team.get("abbreviation") or info.get("abbreviation", ""),
                },
                # What this play was worth. The running score can be off for a few plays while a shot is reviewed.
                "score_value": sp.get("scoreValue", ""),
                "home_score": sp.get("homeScore", ""),
                "away_score": sp.get("awayScore", ""),
            }
        )
    return scoring_plays


# Who scored, in the words ESPN uses for a football scoring play: "Eli Raridon 49 Yd pass from Tommy DeVito (Andy Borregales Kick)".
_FB_NAME = r"(?P<name>[A-Z][^()]*?)"
_FB_FIELD_GOAL = re.compile(rf"^{_FB_NAME} \d+ Yds? Field Goal$", re.I)
_FB_SAFETY = re.compile(r"\bSafety$", re.I)
_FB_CONVERSION = re.compile(
    rf"(?:^{_FB_NAME} Defensive PAT Conversion|\bPass to (?P<catch>[A-Z][^()]*?) for Two-Point Conversion|^(?P<run>[A-Z][^()]*?) (?:Run|Rush) for Two-Point Conversion)$",
    re.I,
)
_FB_TOUCHDOWNS = [
    re.compile(pattern, re.I)
    for pattern in (
        rf"\blateral to {_FB_NAME} for -?\d+ (?:yds?|yards?)$",
        rf"\bpass to {_FB_NAME} for -?\d+ yds?, for a TD$",
        rf"^{_FB_NAME} run for -?\d+ yds?, for a TD$",
        rf"^{_FB_NAME} -?\d+ Yds? (?:pass from [^()]+|Run|Rush|(?:Interception|Fumble|Punt|Kickoff) Return|Fumble Recovery|Return of Blocked (?:Punt|Field Goal))$",
        rf"^{_FB_NAME} Fumble Recovery in End Zone$",
        rf"^(?:\([^()]*\) )?{_FB_NAME} (?:up|left|right) [^()]* TOUCHDOWN$",
    )
]
_FB_KICK = re.compile(rf"^{_FB_NAME} (?:Kick|extra point is GOOD\b.*)$", re.I)
_FB_NO_EXTRA = re.compile(r"(?:failed|blocked)$", re.I)
_FB_INITIAL = re.compile(r"[A-Z][a-z]?\. ?(?![A-Z]\.)")
_FB_SUFFIX = re.compile(r" (?:Jr\.?|Sr\.?|II|III|IV|V)$")
_FB_KINDS = (("touchdown", 6), ("field goal", 3), ("two-point conversion", 2), ("extra point", 1))


def _football_play_points(text):
    """``[(player, kind)]`` for one scoring play (player None: a safety), or None when the words are not known here."""
    text = " ".join(str(text or "").split())
    # A play written out in full gives the kick as a sentence of its own.
    long_kick = re.search(r"TOUCHDOWN\. (.+? extra point is GOOD\b.*)$", text)
    if long_kick:
        text = f"{text[: long_kick.start()]}TOUCHDOWN ({long_kick.group(1)})"
    text = text.rstrip(". ")
    extras = []
    while match := re.search(r"\.? ?\(([^()]*)\)$", text):
        extras.append(match.group(1).strip())
        text = text[: match.start()].rstrip(". ")
    conversion = _FB_CONVERSION.search(text)
    if conversion and not extras:
        return [(next(name for name in conversion.groups() if name), "two-point conversion")]
    if _FB_SAFETY.search(text) and not extras:
        return [(None, "safety")]
    if (kick := _FB_FIELD_GOAL.match(text)) and not extras:
        return [(kick["name"], "field goal")]
    scorer = next((match["name"] for pattern in _FB_TOUCHDOWNS if (match := pattern.search(text))), None)
    if scorer is None:
        return None
    points = [(scorer, "touchdown")]
    # A kick taken again is written twice: the last one counts.
    if extras and not _FB_NO_EXTRA.search(extras[0]):
        if conversion := _FB_CONVERSION.search(extras[0]):
            points.append((next(name for name in conversion.groups() if name), "two-point conversion"))
        elif kick := _FB_KICK.match(extras[0]):
            points.append((kick["name"], "extra point"))
        else:
            return None
    return points


def football_player_points(scoring_plays, competitors, boxscore, live=False):
    """Every player's points in a football game, and who has the most.

    The box score has a points column for kickers only, so the top scorer has to be worked out from the scoring
    plays. They must add up to both teams' scores: a play that is missing or not understood names nobody.
    ``live``: the game is not over, so the points are those so far.
    """
    short = {c["team"]["id"]: c["team"]["abbreviation"] or c["team"]["name"] for c in competitors}
    scores = {}
    for c in competitors:
        try:
            scores[c["team"]["id"]] = int(c["score"])
        except (TypeError, ValueError):
            scores[c["team"]["id"]] = 0
    if not scoring_plays and not any(scores.values()):
        return {"players": [], "note": "No points scored yet."}
    unknown = {
        "players": [],
        "note": "Points by player could not be worked out in full for this game: ESPN's scoring plays do not add up to the "
        "score. The box score's points column is for kickers only. Don't name a top scorer from it.",
    }
    names = {
        side["team"]["id"]: {row["name"] for table in side["statistics"] for row in table["athletes"] if row["name"]}
        for side in boxscore
    }

    def parts(name):
        first, _, last = name.replace(".", ". ", 1).partition(" ") if _FB_INITIAL.match(name) else name.partition(" ")
        return first.replace(".", ""), _FB_SUFFIX.sub("", last.strip())

    def full_name(name, team):
        # "J.Gibbs", "Dy. Raiola" or "Deebo Samuel" for "Deebo Samuel Sr.": the one player in the box score it fits.
        roster = names.get(team, ())
        if name in roster:
            return name
        first, last = parts(name)
        fits = [n for n, (f, l) in ((n, parts(n)) for n in roster) if l == last and (f.startswith(first) or first.startswith(f))]
        if len(fits) == 1:
            return fits[0]
        # "C.J. Stroud Aborted Snap C.J. Stroud Fumble Woody Marks": the scorer is the last one named.
        if last_named := [n for n in roster if name.endswith(f" {n}")]:
            return max(last_named, key=len)
        return None if _FB_INITIAL.match(name) or re.search(r"\b(?:Fumble|Snap)\b", name) else name

    totals, kinds, safeties = collections.Counter(), collections.defaultdict(collections.Counter), collections.Counter()
    worth = dict(_FB_KINDS)
    for play in scoring_plays:
        team = play["team"]["id"]
        points = _football_play_points(play["text"])
        if team not in scores or points is None:
            return unknown
        for name, kind in points:
            if name is None:
                safeties[team] += 2
                continue
            name = full_name(name, team)
            if name is None:
                return unknown
            kinds[name, team][kind] += 1
            totals[team] += worth[kind]
    if any(totals[team] + safeties[team] != score for team, score in scores.items()):
        return unknown
    rows = [
        {
            "player": name,
            "team": short[team],
            "points": sum(worth[kind] * times for kind, times in scored.items()),
            "from": ", ".join(f"{scored[kind]} {kind}{'s' if scored[kind] > 1 else ''}" for kind, _ in _FB_KINDS if scored[kind]),
        }
        for (name, team), scored in kinds.items()
    ]
    rows.sort(key=lambda row: -row["points"])
    # ESPN's PTS is off by one now and then: 6 for a kicker with one field goal and four extra points.
    note = (
        "Every player with points, worked out from the scoring plays, which add up to the score: a touchdown is 6 for the player "
        "who scores it, not the passer. Use these points, not the PTS column of the kicking table, which can be off."
    )
    for team, points in safeties.items():
        note += f" {short[team]}'s {points} points from a safety are the team's, not a player's."
    so_far = " so far" if live else ""
    if live:
        note += " The game is not over: these are the points so far."
    result = {"players": rows, "note": note}

    if rows:
        # A line per team as well: read off the table, a tie of five lost one of its names in four answers of nine.
        whole = {short[c["team"]["id"]]: c["team"]["name"] or c["team"]["abbreviation"] for c in competitors}
        most = _most_lines([(row["player"], row["team"], row["points"]) for row in rows], whole, f" points{so_far}")
        result = {"most": most["game"], "most_by_team": most["by_team"], **result}
    return result


def _most_lines(rows, teams, unit):
    """Who has the most in a game and on each team, as lines that name everyone level.

    ``rows`` is ``[(player, team code, number), ...]`` and ``teams`` is ``{team code: whole name}``.
    """

    def line(rows, coded):
        top = max(number for _, _, number in rows)
        names = [f"{player} ({team})" if coded else player for player, team, number in rows if number == top]
        return f"{names[0]}, {top}{unit}" if len(names) == 1 else f"Tied at {top}{unit}: {', '.join(names)}"

    own = {name: [row for row in rows if row[1] == code] for code, name in teams.items()}
    return {"game": line(rows, True), "by_team": {name: line(theirs, False) for name, theirs in own.items() if theirs}}


#: What a game's top players are named for, and the box score columns that add up to it.
_TOPS = {
    "basketball": {"points": ("PTS",), "rebounds": ("REB",), "assists": ("AST",)},
    "hockey": {"goals": ("G",), "assists": ("A",), "points": ("G", "A")},
}


#: The box score column of each credit of a scoring play, where a box score has its own count of them.
_PLAY_CREDITS = {"hockey": {"scorer": "G", "assister": "A"}}


def _box_ids(summary):
    """``{(team id, table, row): athlete id}`` of ESPN's box score, in the order ``normalize_boxscore`` keeps."""
    ids = {}
    for side in _as_dict(_as_dict(summary).get("boxscore")).get("players") or []:
        side = _as_dict(side)
        team = str(_as_dict(side.get("team")).get("id", ""))
        for t, table in enumerate(side.get("statistics") or []):
            for r, row in enumerate(_as_dict(table).get("athletes") or []):
                if athlete := str(_as_dict(_as_dict(row).get("athlete")).get("id") or ""):
                    ids[(team, t, r)] = athlete
    return ids


def _play_credits(sport, summary, boxscore):
    """``(credits, unmatched, short)`` of a game's scoring plays, shootout goals aside.

    ``credits`` is ``Counter({(row key, column): number})``, a row's key its athlete id or, without one, its name;
    ``unmatched`` counts the credits of each column that name no one row of the box score: a credit is a row's by
    the athlete id the play carries, else by a name only one row has. ``short`` says how the goals of the plays fall
    short of, or exceed, the score of the same summary; a shootout winner's score has one goal no play credits.
    ``None`` without a list of plays.
    """
    summary = _as_dict(summary)
    plays = summary.get("plays")
    if not isinstance(plays, list):
        return None
    ids = _box_ids(summary)
    names, by_name, teams = collections.Counter(), {}, {}
    for side in boxscore:
        for t, table in enumerate(side["statistics"]):
            for r, row in enumerate(table["athletes"]):
                key = ids.get((side["team"]["id"], t, r)) or ("name", row["name"])
                names[row["name"]] += 1
                by_name[row["name"]] = key
                teams[key] = side["team"]["id"]
    credits, unmatched, goals, shootout = collections.Counter(), collections.Counter(), collections.Counter(), False
    for play in plays:
        play = _as_dict(play)
        # ESPN's shootout attempts are plays of the period it shows as "SO"; each goal of one is a "Goal".
        if _as_dict(play.get("period")).get("displayValue") == "SO":
            shootout = True
            continue
        if play.get("scoringPlay") is not True:
            continue
        for person in play.get("participants") or []:
            person = _as_dict(person)
            column = _PLAY_CREDITS[sport].get(person.get("type"))
            if not column:
                continue
            athlete = _as_dict(person.get("athlete"))
            name = athlete.get("displayName", "")
            key = str(athlete["id"]) if athlete.get("id") else by_name.get(name) if names[name] == 1 else None
            if key not in teams:
                unmatched[column] += 1
                continue
            credits[(key, column)] += 1
            if column == "G":
                goals[teams[key]] += 1
    comp = _as_dict((_as_dict(summary.get("header")).get("competitions") or [{}])[0])
    sides, even = [], True
    for competitor in comp.get("competitors") or []:
        competitor = _as_dict(competitor)
        team = _as_dict(competitor.get("team"))
        number, scored = _whole(competitor.get("score")), goals[str(team.get("id", ""))]
        own = None if number is None else number - (shootout and competitor.get("winner") is True)
        even = even and own == scored
        sides.append(f"{team.get('abbreviation') or team.get('displayName') or '?'} {scored} of {'?' if own is None else own}")
    return credits, unmatched, "" if sides and even else ", ".join(sides) or "no score"


def player_tops(sport, boxscore, live=False, summary=None):
    """``{"player_tops": {...}}``: who has the most in a basketball or hockey game and on each team, everyone level named.

    ESPN's own leaders name one player a team, whoever is level. ``{}`` before anyone has any.
    A hockey row without a goals or assists column (a goalie's) counts the credits of the scoring plays of
    ``summary``, ESPN's summary of the game. A category is left out, and named in ``player_tops_withheld``, when its
    box score and plays disagree, a credit is no one row's, or the plays' goals do not come to the score.
    """
    teams = {side["team"]["abbreviation"] or side["team"]["name"]: side["team"]["name"] for side in boxscore}
    read = _play_credits(sport, summary, boxscore) if sport in _PLAY_CREDITS else None
    credits, unmatched, short = read or (None, collections.Counter(), "")
    ids = _box_ids(summary) if read else {}
    tops, withheld = {}, []
    for name, columns in _TOPS[sport].items():
        rows, disagree = [], bool(short) or any(unmatched[column] for column in columns)
        for side in boxscore:
            code = side["team"]["abbreviation"] or side["team"]["name"]
            for t, table in enumerate(side["statistics"]):
                for r, row in enumerate(table["athletes"]):
                    number = 0
                    for column in columns:
                        if sport not in _PLAY_CREDITS:
                            number += _whole(row["stats"].get(column)) or 0
                        elif credits is None:
                            disagree = disagree or column not in row["stats"]
                            number += _whole(row["stats"].get(column)) or 0
                        else:
                            credited = credits[(ids.get((side["team"]["id"], t, r)) or ("name", row["name"]), column)]
                            if column in row["stats"]:
                                disagree = disagree or (_whole(row["stats"][column]) or 0) != credited
                            number += credited
                    if number:
                        rows.append((row["name"], code, number))
        if disagree:
            withheld.append(name)
        elif rows:
            tops[name] = _most_lines(rows, teams, " so far" if live else "")
    out = {"player_tops": tops} if tops else {}
    if withheld and short:
        out["player_tops_withheld"] = (
            f"No top players for {', '.join(withheld)}: the goals of ESPN's scoring plays in this summary ({short})"
            " do not come to its score, so a goal and who was credited for it could be left out. Do not name a leader"
            " for them from this summary."
        )
    elif withheld:
        out["player_tops_withheld"] = (
            f"No top players for {', '.join(withheld)}: a player's row of ESPN's box score has no column for them, and"
            " its scoring plays do not give a count that agrees with the rest of the box score, so a player could be"
            " left out. Do not name a leader for them from this summary."
        )
    return out


def _int_or_none(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _football_situation(raw):
    """Down, distance and field position at one end of a play, or None when ESPN sent none.

    Missing values stay None: a kickoff has no down, and 0 is a real distance.
    """
    raw = _as_dict(raw)
    if not raw:
        return None
    team_id = _as_dict(raw.get("team")).get("id")
    return {
        "down": raw.get("down"),
        "distance": raw.get("distance"),
        "yard_line": raw.get("yardLine"),
        "yards_to_endzone": raw.get("yardsToEndzone"),
        "down_distance_text": raw.get("downDistanceText") or None,
        "possession_text": raw.get("possessionText") or None,
        "team_id": str(team_id) if team_id not in (None, "") else None,
    }


def _football_play(p):
    play_type = _as_dict(p.get("type"))
    play_id = p.get("id")
    return {
        "id": str(play_id) if play_id not in (None, "") else "",
        "sequence_number": _int_or_none(p.get("sequenceNumber")),
        "text": p.get("text", ""),
        "type": play_type.get("text", ""),
        "period": _as_dict(p.get("period")).get("number", ""),
        "clock": _as_dict(p.get("clock")).get("displayValue", ""),
        "home_score": p.get("homeScore", ""),
        "away_score": p.get("awayScore", ""),
        "scoring_play": p.get("scoringPlay", False),
        "yards": p.get("statYardage", 0),
        "is_turnover": p.get("isTurnover", False),
        "is_penalty": p.get("isPenalty"),
        "start": _football_situation(p.get("start")),
        "end": _football_situation(p.get("end")),
        # ESPN's own times. ``wallclock`` is when the play happened at the stadium and
        # ``modified`` when ESPN last revised the record; neither is when we received it.
        "wallclock": p.get("wallclock") or None,
        "modified": p.get("modified") or None,
    }


def _football_drive(d, plays, is_current):
    team = _as_dict(d.get("team"))
    start = _as_dict(d.get("start"))
    end = _as_dict(d.get("end"))
    return {
        "id": str(d.get("id", "")),
        "is_current": is_current,
        "description": d.get("description", ""),
        "team": {
            "id": str(team.get("id", "")),
            "name": team.get("displayName", team.get("name", "")),
            "abbreviation": team.get("abbreviation", ""),
        },
        "result": d.get("displayResult", d.get("result", "")),
        "is_score": d.get("isScore", False),
        "yards": d.get("yards", 0),
        "plays_count": d.get("offensivePlays", len(plays)),
        "time_elapsed": _as_dict(d.get("timeElapsed")).get("displayValue", ""),
        "start": {
            "period": _as_dict(start.get("period")).get("number", ""),
            "clock": _as_dict(start.get("clock")).get("displayValue", ""),
            "yard_line": start.get("yardLine", ""),
            "text": start.get("text", ""),
        },
        "end": {
            "period": _as_dict(end.get("period")).get("number", ""),
            "clock": _as_dict(end.get("clock")).get("displayValue", ""),
            "yard_line": end.get("yardLine", ""),
        },
        "plays": plays,
    }


def _fresher(new, old):
    """True when ``new`` is the copy of one play to keep over ``old``.

    ESPN revises a play in place (tacklers added, yardage corrected) and bumps
    ``modified``. A copy without ``modified``, or a tie, goes to the later sighting,
    which for a repeated drive is ``drives.current``.
    """
    if new["modified"] and old["modified"]:
        return new["modified"] >= old["modified"]
    return True


def normalize_football_drives(summary_data):
    """Normalize drive-by-drive play-by-play from an ESPN football summary (NFL, CFB).

    ESPN splits drives between ``drives.previous`` (a list) and ``drives.current``
    (one drive object, present only while a game is in progress). A live feed may
    carry the drive in progress in ``current`` only, or repeat it as the last entry
    of ``previous``, sometimes with fresher text in one copy. Drives merge by drive
    ID and plays by play ID; descriptions and clocks are never used to match. The
    drive in progress is flagged ``is_current``.
    """
    drives_raw = _as_dict(_as_dict(summary_data).get("drives"))
    previous = drives_raw.get("previous")
    sources = [(d, False) for d in previous if isinstance(d, dict)] if isinstance(previous, list) else []
    current = drives_raw.get("current")
    current_id = None
    if isinstance(current, dict) and current:
        sources.append((current, True))
        if current.get("id") not in (None, ""):
            current_id = str(current["id"])

    merged = {}  # key -> {"raw": latest drive object, "plays": {play_id: play}, "order": [...]}
    drive_order = []
    for index, (raw, is_current) in enumerate(sources):
        drive_id = raw.get("id")
        key = str(drive_id) if drive_id not in (None, "") else f"#{index}"
        entry = merged.get(key)
        if entry is None:
            entry = merged[key] = {"raw": raw, "plays": {}, "order": []}
            drive_order.append(key)
        elif is_current:
            # The drive in progress: its own object holds the live totals.
            entry["raw"] = raw
        for play_index, raw_play in enumerate(raw.get("plays") or []):
            if not isinstance(raw_play, dict):
                continue
            play = _football_play(raw_play)
            play_key = play["id"] or f"#{index}.{play_index}"
            old = entry["plays"].get(play_key)
            if old is None:
                entry["order"].append(play_key)
                entry["plays"][play_key] = play
            elif _fresher(play, old):
                entry["plays"][play_key] = play

    # A play ID sits in one drive only. Should ESPN list it under two, keep it
    # in the later drive, which is the newer placement.
    seen_plays = set()
    drives = []
    for key in reversed(drive_order):
        entry = merged[key]
        plays = [entry["plays"][k] for k in entry["order"] if k not in seen_plays]
        seen_plays.update(entry["order"])
        sequence = [p["sequence_number"] for p in plays]
        if None not in sequence:
            plays.sort(key=lambda p: p["sequence_number"])
        drive_id = str(entry["raw"].get("id", ""))
        drives.append(_football_drive(entry["raw"], plays, drive_id == current_id and current_id is not None))
    drives.reverse()

    return {
        "drives": drives,
        "count": len(drives),
        "current_drive_id": current_id,
        "game_state": summary_game_state(summary_data),
        "retrieved_at": _as_dict(summary_data).get(SUMMARY_RETRIEVED_AT_KEY),
    }


def leaders_limit(params):
    """``(limit, error)`` for get_leaders: leaders per category, default 10.

    ESPN's core leaders name each athlete only by ``$ref``, one request per
    athlete: 25-50 per category is about 250 requests for the NFL, 10 about 100.
    """
    limit = params.get("limit")
    if limit in (None, ""):
        return 10, None
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 0
    if limit < 1:
        return None, {"error": True, "message": f"Invalid limit {params['limit']!r}: use a positive whole number."}
    return limit, None


def _leader_decimals(category, number):
    """Use the same precision for ESPN's field name and its human-readable label."""
    key = re.sub(r"[^a-z]", "", category.lower())
    if key in ("era", "gaa", "whip", "earnedrunaverage", "goalsagainstaverage") or key.startswith("walksplushitsper"):
        return 2
    if key in (
        "battingaverage", "onbasepercentage", "sluggingpercentage", "onbaseplusslugging", "ops", "savepercentage"
    ):
        return 3
    if key in ("passerrating", "totalqbr", "qbr") or key.endswith(("pergame", "perreception", "percarry")):
        return 1
    if "per" in key and key.endswith("attempt"):
        return 1
    # Preserve fractional rates such as 0.456 without padding half-counts.
    if 0 < number < 1 and key not in ("blocks", "sacks"):
        return 3
    return None


def _leader_value(category, raw, display=""):
    """36.4 points, 0.316 at the plate, a 1.80 ERA: the decimals each number is known by."""
    if isinstance(raw, bool):
        return display
    try:
        number = float(raw)
    except (ValueError, TypeError, OverflowError):
        return display
    if not math.isfinite(number):
        return display
    decimals = _leader_decimals(category, number)
    # Honor ESPN's rounding at the displayed precision, but not a whole
    # batting line or a rounded integer count (13.5 sacks can read "14").
    if isinstance(display, str) and re.fullmatch(r"[+-]?\d*\.\d+", display):
        places = len(display.partition(".")[2])
        published = float(display)
        # The source can be float32: 9.95 can arrive as 9.949999809265137.
        tolerance = 0.5 * 10**-places + abs(number) * 2**-24
        if decimals in (None, places) and abs(published - number) <= tolerance:
            return f"{published:.{places}f}"
    if decimals is None:
        if number.is_integer():
            return str(int(number))
        decimals = 1
    return f"{number:.{decimals}f}"


def _resolve_leaders(categories: list, limit=None) -> list:
    """Normalize a list of ESPN core API leader categories.

    Handles the $ref athlete pattern and sport-agnostic value extraction.
    Returns a list of dicts with name, category, displayName, value, rank.
    ``limit`` keeps the first N leaders of each category (and resolves only those).
    """
    result = []
    for cat in categories:
        leaders_list = []
        leaders = cat.get("leaders", [])
        for position, leader in enumerate(leaders[:limit] if limit else leaders, 1):
            athlete = leader.get("athlete", {})
            if isinstance(athlete, dict):
                ref_url = athlete.get("$ref", "")
                name = athlete.get("displayName") or athlete.get("fullName") or ""
                athlete_id = str(athlete.get("id", ""))
                if (not name or not athlete_id) and ref_url:
                    resolved = _resolve_athlete_ref(ref_url)
                    if not name:
                        name = resolved["name"]
                    if not athlete_id:
                        athlete_id = resolved["id"]
            else:
                name = ""
                athlete_id = ""

            value = _leader_value(
                cat.get("displayName") or cat.get("name") or "", leader.get("value"), leader.get("displayValue") or ""
            )

            leaders_list.append(
                {
                    # ESPN's core leaders carry no rank; the list is in rank order.
                    "rank": leader.get("rank") or position,
                    "id": athlete_id,
                    "name": name,
                    "value": value,
                }
            )
        result.append(
            {
                "name": cat.get("displayName", cat.get("name", "")),
                "leaders": leaders_list,
            }
        )
    return result
