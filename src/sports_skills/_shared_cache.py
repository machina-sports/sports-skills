"""A short-lived response cache shared by every process on the machine.

Each CLI call is a new process, so a connector's in-memory cache never serves
a second call: an agent that asks for odds on thirteen games re-reads the same
venue catalogs thirteen times, and pays the venue's rate-limit waits each
time. This cache keeps parsed responses on disk for the same TTL the in-memory
cache already uses, so the next process starts warm.

* Location: ``$SPORTS_SKILLS_CACHE_DIR``, else ``$XDG_CACHE_HOME/sports-skills/shared``,
  else ``~/.cache/sports-skills/shared``. Directory 0700, files 0600.
* ``SPORTS_SKILLS_SHARED_CACHE=off`` turns it off.
* It is never used while ``SPORTS_SKILLS_REPLAY`` is active, so recording and
  replaying always reach the network layer they are meant to capture.
* Writes are atomic (temp file + rename); a read that fails for any reason is
  a miss. Nothing here ever raises into a connector.
* Single flight: ``get_or_wait`` lets one process fetch a missing key while
  the others wait for it (``SPORTS_SKILLS_SHARED_CACHE_WAIT`` seconds, default
  8; 0 turns waiting off). Thirteen parallel ``compare_odds`` calls on a cold
  machine otherwise fetch the same venue catalog thirteen times and queue on
  the venue's rate limit. A waiter that runs out of time fetches by itself, so
  waiting never fails a call; a claim whose process is gone is taken over.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import random
import tempfile
import threading
import time

from sports_skills import _replay

ENABLE_ENV = "SPORTS_SKILLS_SHARED_CACHE"
DIR_ENV = "SPORTS_SKILLS_CACHE_DIR"
WAIT_ENV = "SPORTS_SKILLS_SHARED_CACHE_WAIT"
_DEFAULT_WAIT_SECONDS = 8.0
_POLL_SECONDS = 0.1

# Entries are swept now and then: expired ones go, and the oldest go while the
# directory holds more than the size cap (venue catalogs are a few MB a slate).
_MAX_AGE_SECONDS = 3600
_MAX_BYTES = 64 * 1024 * 1024
_SWEEP_CHANCE = 0.05


def enabled() -> bool:
    if (os.environ.get(ENABLE_ENV) or "").strip().lower() in {"off", "0", "false", "no"}:
        return False
    return _replay.mode() == _replay.OFF


def _directory() -> str:
    explicit = (os.environ.get(DIR_ENV) or "").strip()
    if explicit:
        return explicit
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "sports-skills", "shared")


def _path(key: str) -> str:
    return os.path.join(_directory(), hashlib.sha256(key.encode("utf-8")).hexdigest() + ".json")


def get(key: str):
    """The value stored under ``key`` if it has not expired, else None."""
    if not enabled():
        return None
    path = _path(key)
    try:
        with open(path, encoding="utf-8") as fh:
            entry = json.load(fh)
        if entry.get("key") != key:
            return None
        if time.time() >= float(entry["expires_at"]):
            try:
                os.unlink(path)
            except OSError:
                pass
            return None
        return entry["value"]
    except Exception:
        return None


def put(key: str, value, ttl: float) -> None:
    """Store ``value`` (JSON-serializable) under ``key`` for ``ttl`` seconds.

    Storing a key also lets go of this process's claim on it, if any.
    """
    try:
        _put(key, value, ttl)
    finally:
        release(key)


def _put(key: str, value, ttl: float) -> None:
    if ttl <= 0 or not enabled():
        return
    directory = _directory()
    try:
        payload = json.dumps({"key": key, "expires_at": time.time() + ttl, "value": value}, separators=(",", ":"))
        os.makedirs(directory, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp, _path(key))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception:
        return
    if random.random() < _SWEEP_CHANCE:
        _sweep(directory)


def _sweep(directory: str) -> None:
    cutoff = time.time() - _MAX_AGE_SECONDS
    try:
        names = os.listdir(directory)
    except OSError:
        return
    kept = []
    for name in names:
        path = os.path.join(directory, name)
        try:
            info = os.stat(path)
            if info.st_mtime < cutoff:
                os.unlink(path)
            else:
                kept.append((info.st_mtime, info.st_size, path))
        except OSError:
            continue
    total = sum(size for _, size, _ in kept)
    for _, size, path in sorted(kept):
        if total <= _MAX_BYTES:
            break
        try:
            os.unlink(path)
            total -= size
        except OSError:
            continue


# ------------------------------------------------------------------
# Single flight across processes
# ------------------------------------------------------------------

_claims: set[str] = set()
_claims_lock = threading.Lock()


def wait_seconds() -> float:
    raw = (os.environ.get(WAIT_ENV) or "").strip()
    if not raw:
        return _DEFAULT_WAIT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return _DEFAULT_WAIT_SECONDS
    return value if value >= 0 else _DEFAULT_WAIT_SECONDS


def _lock_path(key: str) -> str:
    return _path(key)[: -len(".json")] + ".lock"


def _owner() -> str:
    return f"{os.getpid()}:{threading.get_ident()}"


def _claim(key: str) -> bool:
    """Take the right to fetch ``key``. True if this caller should fetch it.

    The claim file is written whole under a temporary name and hard-linked into
    place, which fails if a claim exists: no one can ever read a half-written
    claim (an empty owner) and wrongly call it stale.
    """
    path = _lock_path(key)
    directory = _directory()
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".claim-")
    except OSError:
        return True  # no usable cache directory: just fetch
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(_owner())
        for _ in range(2):
            try:
                os.link(tmp, path)
            except FileExistsError:
                if not _stale(path):
                    return False
                try:
                    os.unlink(path)
                except OSError:
                    pass
                continue
            except OSError:
                return True  # no hard links here: fetch without a claim
            with _claims_lock:
                _claims.add(key)
            return True
        return False
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _stale(path: str) -> bool:
    """A claim is stale when its process is gone, when it is this very thread's
    own abandoned claim, or when it is older than the wait."""
    try:
        with open(path, encoding="utf-8") as fh:
            owner = fh.read().strip()
        age = time.time() - os.stat(path).st_mtime
    except OSError:
        return True
    if age > max(wait_seconds(), 1.0):
        return True
    if owner == _owner():
        return True
    pid_text = owner.split(":", 1)[0]
    try:
        pid = int(pid_text)
    except ValueError:
        return True
    if pid == os.getpid():
        return False  # another thread of this process is fetching it
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def release(key: str) -> None:
    """Let go of this process's claim on ``key`` (after a failed fetch, say)."""
    with _claims_lock:
        if key not in _claims:
            return
        _claims.discard(key)
    path = _lock_path(key)
    try:
        with open(path, encoding="utf-8") as fh:
            owner = fh.read().strip()
        if owner.split(":", 1)[0] == str(os.getpid()):
            os.unlink(path)
    except OSError:
        pass


@atexit.register
def _release_all() -> None:
    with _claims_lock:
        keys = list(_claims)
    for key in keys:
        release(key)


def _recheck(key: str):
    """After a claim: the key may have been stored, and its claim dropped, in
    between our miss and our claim. Serve it then, instead of fetching again."""
    value = get(key)
    if value is not None:
        release(key)
    return value


def get_or_wait(key: str, wait: float | None = None):
    """Like ``get``, but on a miss only one caller fetches.

    Returns the cached value, or None when the caller should fetch the key
    itself and then ``put`` it (or ``release`` it if the fetch failed). When
    another process is already fetching the key, this waits up to ``wait``
    seconds for its result before telling the caller to fetch anyway.
    """
    value = get(key)
    if value is not None or not enabled():
        return value
    budget = wait_seconds() if wait is None else max(0.0, wait)
    if budget <= 0:
        return None
    if _claim(key):
        return _recheck(key)
    deadline = time.monotonic() + budget
    while time.monotonic() < deadline:
        time.sleep(_POLL_SECONDS)
        value = get(key)
        if value is not None:
            return value
        if not os.path.exists(_lock_path(key)):
            # The fetcher is done: it stored the key (just read again) or gave up.
            if _claim(key):
                return _recheck(key)
    return get(key)
