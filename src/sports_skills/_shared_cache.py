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

import errno
import hashlib
import json
import math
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


# Entries this process has decoded, by file. A slate asks for one venue listing once
# per game, and decoding a few MB of JSON for each of 87 games took longer than the network.
_decoded: dict[str, tuple[tuple, dict]] = {}
_decoded_lock = threading.Lock()
_MAX_DECODED = 64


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
    """The value stored under ``key`` if it has not expired, else None.

    Callers share one decoded value, as they do with a connector's in-memory cache: do not change it.
    """
    if not enabled():
        return None
    path = _path(key)
    try:
        with open(path, encoding="utf-8") as fh, _decoded_lock:
            info = os.fstat(fh.fileno())
            stamp = (info.st_ino, info.st_mtime_ns, info.st_size)
            held = _decoded.get(path)
            if held and held[0] == stamp:
                entry = held[1]
            else:
                entry = json.load(fh)
                if len(_decoded) >= _MAX_DECODED:
                    _decoded.clear()
                _decoded[path] = (stamp, entry)
        if entry.get("key") != key:
            return None
        # A concurrent put may already have replaced the file. Leave removal to the sweep.
        expires = float(entry["expires_at"])
        if not math.isfinite(expires) or time.time() >= expires:
            return None
        return entry["value"]
    except Exception:
        return None


def put(key: str, value, ttl: float) -> None:
    """Store ``value`` (JSON-serializable) under ``key`` for ``ttl`` seconds.

    Storing a key also lets go of the calling thread's claim on it, if any.
    """
    try:
        _put(key, value, ttl)
    finally:
        release(key)


def forget(key: str) -> None:
    """Drop ``key``'s stored value, if any: a reply its reader found unusable is not served again."""
    if not enabled():
        return
    try:
        os.unlink(_path(key))
    except OSError:
        pass


def _put(key: str, value, ttl: float) -> None:
    if ttl <= 0 or not math.isfinite(ttl) or not enabled():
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
        if not name.endswith(".json"):
            continue
        path = os.path.join(directory, name)
        try:
            info = os.stat(path)
            if info.st_mtime < cutoff:
                os.unlink(path)
            elif not name.startswith(".tmp-"):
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

# Only the caller that acquired a lock may release it. A timed-out thread
# can still fetch and call put/release without disturbing the original owner.
_claims = threading.local()
if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=lambda: _claims.__dict__.clear())


def wait_seconds() -> float:
    raw = (os.environ.get(WAIT_ENV) or "").strip()
    if not raw:
        return _DEFAULT_WAIT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return _DEFAULT_WAIT_SECONDS
    return value if math.isfinite(value) and value >= 0 else _DEFAULT_WAIT_SECONDS


def _lock_path(key: str) -> str:
    return _path(key)[: -len(".json")] + ".lock"


def _claim(key: str) -> bool:
    """Return False only when another fetcher holds the key. Fail open on IO errors."""
    path = _lock_path(key)
    held = _claims.__dict__
    if path in held:
        return True
    try:
        os.makedirs(_directory(), mode=0o700, exist_ok=True)
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_TEMPORARY", 0)
        lock = os.fdopen(os.open(path, flags, 0o600), "r+b")
    except OSError:
        return True
    try:
        # Kernel locks disappear on process exit, even after a crash. No PID
        # probing or age limit that could evict a slow but active fetcher.
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # A previous owner may have unlinked the file between open and flock.
            if not os.path.samestat(os.fstat(lock.fileno()), os.stat(path)):
                return False
        held[path] = lock
        return True
    except OSError as exc:
        return exc.errno not in (errno.EAGAIN, errno.EACCES, errno.ENOENT)
    except ImportError:
        return True
    finally:
        if path not in held:
            lock.close()


def release(key: str) -> None:
    """Drop only the calling thread's claim, after either success or failure."""
    path = _lock_path(key)
    lock = _claims.__dict__.pop(path, None)
    if lock is None:
        return
    try:
        with lock:
            # Unlink while exclusively locked. Windows deletes on last close.
            if os.name != "nt" and os.path.samestat(os.fstat(lock.fileno()), os.stat(path)):
                os.unlink(path)
    except OSError:
        pass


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
    if budget <= 0 or not math.isfinite(budget):
        return None
    deadline = time.monotonic() + budget
    while not _claim(key):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return get(key)
        time.sleep(min(remaining, _POLL_SECONDS))
        value = get(key)
        if value is not None:
            return value
    return _recheck(key)
