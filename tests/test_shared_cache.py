"""The cross-process response cache: each CLI call is a new process."""

import json
import os
import time
from unittest.mock import patch

from sports_skills import _shared_cache


def test_round_trip_and_expiry(monkeypatch):
    _shared_cache.put("k", {"a": [1, 2]}, ttl=60)
    assert _shared_cache.get("k") == {"a": [1, 2]}
    assert _shared_cache.get("other") is None
    real_time = time.time
    monkeypatch.setattr(_shared_cache.time, "time", lambda: real_time() + 61)
    assert _shared_cache.get("k") is None


def test_files_are_private_and_under_the_cache_home(tmp_path, monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path / "shared"))
    _shared_cache.put("k", 1, ttl=60)
    names = os.listdir(tmp_path / "shared")
    assert len(names) == 1 and names[0].endswith(".json")
    assert (os.stat(tmp_path / "shared").st_mode & 0o777) == 0o700
    assert (os.stat(tmp_path / "shared" / names[0]).st_mode & 0o077) == 0
    with open(tmp_path / "shared" / names[0]) as fh:
        assert json.load(fh)["key"] == "k"


def test_off_switch_and_replay_modes_bypass_it(monkeypatch):
    _shared_cache.put("k", 1, ttl=60)
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    assert _shared_cache.get("k") is None
    monkeypatch.delenv("SPORTS_SKILLS_SHARED_CACHE")
    for mode in ("record", "replay", "fill"):
        monkeypatch.setenv("SPORTS_SKILLS_REPLAY", mode)
        assert _shared_cache.get("k") is None
        _shared_cache.put("m", 1, ttl=60)
    monkeypatch.delenv("SPORTS_SKILLS_REPLAY")
    assert _shared_cache.get("k") == 1
    assert _shared_cache.get("m") is None


def test_unserializable_or_unwritable_values_are_a_quiet_miss(tmp_path, monkeypatch):
    _shared_cache.put("k", object(), ttl=60)
    assert _shared_cache.get("k") is None
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(blocker / "sub"))
    _shared_cache.put("k", 1, ttl=60)
    assert _shared_cache.get("k") is None


def test_a_new_process_reads_what_the_last_one_fetched():
    """Kalshi: an empty in-memory cache (a new process) is served from disk, with no request."""
    from sports_skills.kalshi import _connector as kalshi

    calls = []

    def fetch(url):
        calls.append(url)
        return b'{"events": [1]}', None

    with patch.object(kalshi, "_http_fetch", fetch):
        assert kalshi._request("/events", {"series_ticker": "KXNBAGAME"}) == {"events": [1]}
        kalshi._cache.clear()
        assert kalshi._request("/events", {"series_ticker": "KXNBAGAME"}) == {"events": [1]}
    assert len(calls) == 1


def test_novig_keeps_the_original_retrieval_time_across_processes():
    from sports_skills.novig import _connector as novig

    calls = []

    def fetch(url, live):
        calls.append(url)
        return b'{"ok": true}', None

    with patch.object(novig._replay, "fetch", fetch):
        first, second = {}, {}
        assert novig._get("/catalog/markets", {"q": "x"}, ttl=30, meta=first) == {"ok": True}
        novig._cache.clear()
        assert novig._get("/catalog/markets", {"q": "x"}, ttl=30, meta=second) == {"ok": True}
    assert len(calls) == 1
    assert second["retrieved_at"] == first["retrieved_at"]


def test_gemini_reads_the_shared_copy():
    from sports_skills.gemini import _connector as gemini

    calls = []

    def fetch(url, live):
        calls.append(url)
        return b'{"ok": 1}', None

    with patch.object(gemini._replay, "fetch", fetch):
        assert gemini._get("/v1/x", ttl=30) == {"ok": 1}
        gemini._cache.clear()
        assert gemini._get("/v1/x", ttl=30) == {"ok": 1}
    assert len(calls) == 1


def test_sweep_drops_expired_then_oldest_over_the_size_cap(tmp_path, monkeypatch):
    directory = tmp_path / "shared"
    monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(directory))
    monkeypatch.setattr(_shared_cache, "_MAX_BYTES", 250)
    monkeypatch.setattr(_shared_cache.random, "random", lambda: 1.0)  # no sweep while filling
    now = time.time()
    for i, key in enumerate(["a", "b", "c", "d"]):
        _shared_cache.put(key, "x" * 60, ttl=60)
        os.utime(_shared_cache._path(key), (now - 100 + i, now - 100 + i))
    stale = _shared_cache._path("a")
    os.utime(stale, (now - 2 * 3600, now - 2 * 3600))
    _shared_cache._sweep(str(directory))
    assert _shared_cache.get("a") is None  # older than the max age
    left = [k for k in "bcd" if _shared_cache.get(k) is not None]
    assert left[-1] == "d" and len(left) < 3  # oldest went first until under the cap


def test_timed_out_thread_cannot_release_another_fetchers_claim():
    from concurrent.futures import ThreadPoolExecutor

    def timeout_and_fail():
        assert _shared_cache.get_or_wait("catalog", wait=0.01) is None
        _shared_cache.release("catalog")

    assert _shared_cache.get_or_wait("catalog", wait=1) is None
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(timeout_and_fail).result()
            assert not pool.submit(_shared_cache._claim, "catalog").result()
    finally:
        _shared_cache.release("catalog")


def test_bad_claim_file_cannot_break_a_fetch(tmp_path, monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
    with open(_shared_cache._lock_path("k"), "wb") as fh:
        fh.write(b"\xff")
    assert _shared_cache.get_or_wait("k", wait=1) is None
    _shared_cache.release("k")


def test_sweep_preserves_active_claims(tmp_path, monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
    assert _shared_cache.get_or_wait("k", wait=1) is None
    path = _shared_cache._lock_path("k")
    try:
        os.utime(path, (0, 0))
        _shared_cache._sweep(str(tmp_path))
        assert os.path.exists(path)
    finally:
        _shared_cache.release("k")


def test_invalid_wait_cannot_make_a_waiter_block_forever(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE_WAIT", "inf")
    assert _shared_cache.wait_seconds() == _shared_cache._DEFAULT_WAIT_SECONDS


def test_a_stored_response_is_decoded_once_per_process(monkeypatch):
    """A slate of 87 games asked for the same venue listing 87 times and decoded it from disk each time: 2.5 s."""
    decoded = []
    load = json.load
    monkeypatch.setattr(_shared_cache.json, "load", lambda fh: decoded.append(1) or load(fh))
    _shared_cache.put("listing", {"events": [1]}, ttl=60)
    assert [_shared_cache.get("listing") for _ in range(5)] == [{"events": [1]}] * 5
    assert len(decoded) == 1
    _shared_cache.put("listing", {"events": [2]}, ttl=60)
    assert _shared_cache.get("listing") == {"events": [2]}, "another write is read"
    now = time.time()
    monkeypatch.setattr(_shared_cache.time, "time", lambda: now + 61)
    assert _shared_cache.get("listing") is None, "it still expires"
