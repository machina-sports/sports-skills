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
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import tempfile
import time

from sports_skills import _replay

ENABLE_ENV = "SPORTS_SKILLS_SHARED_CACHE"
DIR_ENV = "SPORTS_SKILLS_CACHE_DIR"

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
    """Store ``value`` (JSON-serializable) under ``key`` for ``ttl`` seconds."""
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
