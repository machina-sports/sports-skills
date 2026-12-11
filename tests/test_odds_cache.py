"""Single-flight shared cache and the whole-answer odds cache."""

import os
import subprocess
import sys
import textwrap
import threading
import time
from unittest.mock import patch

from sports_skills import _shared_cache
from sports_skills.markets import _connector as markets


def test_one_fetcher_while_the_others_wait():
    fetches = []
    results = []
    start = threading.Barrier(4)

    def worker():
        start.wait()
        value = _shared_cache.get_or_wait("catalog", wait=5)
        if value is None:
            fetches.append(1)
            time.sleep(0.3)
            _shared_cache.put("catalog", {"events": [1]}, ttl=60)
            value = {"events": [1]}
        results.append(value)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(fetches) == 1
    assert results == [{"events": [1]}] * 4


def test_a_released_claim_lets_a_waiter_take_over():
    assert _shared_cache.get_or_wait("k", wait=5) is None  # this thread claims it
    taken = []

    def waiter():
        taken.append(_shared_cache.get_or_wait("k", wait=5))

    t = threading.Thread(target=waiter)
    t.start()
    time.sleep(0.2)
    _shared_cache.release("k")  # the fetch failed: nothing stored
    t.join(3)
    assert not t.is_alive()
    assert taken == [None]  # the waiter fetches by itself, without waiting out the budget


def test_a_dead_process_claim_is_taken_over(tmp_path):
    path = _shared_cache._lock_path("k")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    proc = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
    with open(path, "w") as fh:
        fh.write(f"{proc.stdout.strip()}:1")
    started = time.monotonic()
    assert _shared_cache.get_or_wait("k", wait=5) is None
    assert time.monotonic() - started < 1


def test_waiting_off(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE_WAIT", "0")
    assert _shared_cache.get_or_wait("k") is None
    assert not os.path.exists(_shared_cache._lock_path("k"))
    assert _shared_cache.get_or_wait("k") is None


def test_parallel_processes_fetch_a_venue_catalog_once(tmp_path):
    """Four CLI-like processes ask Kalshi for the same events page at once."""
    log = tmp_path / "fetches.log"
    script = textwrap.dedent(
        f"""
        import time
        from unittest.mock import patch
        from sports_skills.kalshi import _connector as kalshi

        def fetch(url):
            with open({str(log)!r}, "a") as fh:
                fh.write(url + "\\n")
            time.sleep(0.5)
            return b'{{"events": [1]}}', None

        with patch.object(kalshi, "_http_fetch", fetch):
            assert kalshi._request("/events", {{"series_ticker": "KXNBAGAME"}}) == {{"events": [1]}}
        """
    )
    env = dict(os.environ)
    procs = [subprocess.Popen([sys.executable, "-c", script], env=env) for _ in range(4)]
    assert [p.wait(30) for p in procs] == [0, 0, 0, 0]
    assert len(log.read_text().splitlines()) == 1


def test_compare_odds_answer_is_reused_and_failures_are_not(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    calls = []

    def answer(request_data):
        calls.append(request_data)
        return {"status": True, "data": {"n": len(calls)}}

    cached = markets._odds_cached("t_compare", ("sport", "event_id"))(answer)
    assert cached({"params": {"sport": "nba", "event_id": "1"}})["data"] == {"n": 1}
    assert cached({"params": {"sport": "NBA", "event_id": "1"}})["data"] == {"n": 1}
    assert cached({"params": {"sport": "nba", "event_id": "2"}})["data"] == {"n": 2}

    failing = markets._odds_cached("t_fail", ("sport",))(lambda r: calls.append(r) or {"status": False})
    failing({"params": {"sport": "nba"}})
    failing({"params": {"sport": "nba"}})
    assert len(calls) == 4


def test_compare_odds_cache_off(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    calls = []
    cached = markets._odds_cached("t_off", ("sport",))(lambda r: calls.append(r) or {"status": True})
    cached({"params": {"sport": "nba"}})
    cached({"params": {"sport": "nba"}})
    assert len(calls) == 2


def test_compare_odds_is_wrapped(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    with patch.object(markets, "_load_sport_module", side_effect=AssertionError("served from cache")):
        _shared_cache.put(
            'markets:compare_odds:{"event_id": "401", "sport": "nba"}', {"status": True, "data": {"x": 1}}, 60
        )
        assert markets.compare_odds({"params": {"sport": "nba", "event_id": "401"}})["data"] == {"x": 1}
