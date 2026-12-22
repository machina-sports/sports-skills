"""Single-flight shared cache and the whole-answer odds cache."""

import os
import subprocess
import sys
import textwrap
import threading
import time
from datetime import datetime
from unittest.mock import patch

from sports_skills import _shared_cache
from sports_skills.markets import _connector as markets
from tests.test_market_evidence import NFL_SUMMARY, POLY_US_EVENT, _sport_module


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
        _shared_cache.release("k")

    t = threading.Thread(target=waiter)
    t.start()
    time.sleep(0.2)
    _shared_cache.release("k")  # the fetch failed: nothing stored
    t.join(3)
    assert not t.is_alive()
    assert taken == [None]  # the waiter fetches by itself, without waiting out the budget


def test_a_dead_process_claim_is_taken_over():
    script = textwrap.dedent(
        """
        import os
        from sports_skills import _shared_cache
        assert _shared_cache.get_or_wait("k", wait=5) is None
        assert os.path.exists(_shared_cache._lock_path("k"))
        os._exit(0)  # skip normal cleanup, as in a crash
        """
    )
    subprocess.run([sys.executable, "-c", script], check=True, timeout=10)
    started = time.monotonic()
    assert _shared_cache.get_or_wait("k", wait=5) is None
    _shared_cache.release("k")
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
            'markets:v4:compare_odds:{"event_id": "401", "sport": "nba"}', {"status": True, "data": {"x": 1}}, 60
        )
        assert markets.compare_odds({"params": {"sport": "nba", "event_id": "401"}})["data"] == {"x": 1}


def test_pasted_us_market_neither_reads_nor_seeds_ordinary_odds(monkeypatch):
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "60")
    provider = _sport_module()
    provider.get_game_summary.side_effect = lambda event_id: {
        "status": True,
        "data": {**NFL_SUMMARY, "game_info": {**NFL_SUMMARY["game_info"], "id": event_id}},
    }
    with (
        patch.object(markets, "_load_sport_module", return_value=provider),
        patch.object(markets, "_search_kalshi_game", return_value=[]),
        patch.object(markets, "_search_polymarket", return_value=[]),
        patch.object(markets, "_search_prophetx", return_value=[]),
        patch.object(markets, "_search_novig", return_value=[]),
    ):
        for event_id, pasted_first in (("401872947", False), ("401872948", True)):
            for pasted in (pasted_first, not pasted_first):
                params = {"sport": "nfl", "event_id": event_id}
                if pasted:
                    params["_polymarket_us_event"] = POLY_US_EVENT
                answer = markets.compare_odds({"params": params})
                assert answer["status"]
                assert bool(answer["data"]["polymarket_us_markets"]) is pasted


def test_partial_venue_errors_are_retried_then_success_is_cached(monkeypatch):
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "60")

    def unavailable(*args, report, **kwargs):
        markets._note(report, "error", "unavailable")
        return []

    with (
        patch.object(markets, "_load_sport_module", return_value=_sport_module()),
        patch.object(markets, "_search_kalshi_game", return_value=[]),
        patch.object(markets, "_search_polymarket", return_value=[]),
        patch.object(markets, "_search_prophetx", return_value=[]),
        patch.object(markets, "_search_novig", side_effect=unavailable, return_value=[]) as novig,
    ):
        req = {"params": {"sport": "nfl", "event_id": "401872947"}}
        partial = markets.compare_odds(req)
        assert partial["status"]
        assert partial["data"]["sources"]["novig"]["outcome"] == "error"
        novig.side_effect = None
        recovered = markets.compare_odds(req)
        assert recovered["data"]["sources"]["novig"]["outcome"] == "empty"
        assert markets.compare_odds(req) == recovered
        assert novig.call_count == 2


def test_schedule_outage_is_not_cached_as_a_day_without_games(monkeypatch):
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "60")
    with patch.object(markets, "_load_sport_module") as load:
        fetch = load.return_value.get_scoreboard
        fetch.side_effect = [OSError("offline"), {"status": False}, {"status": True, "data": {"events": []}}]
        req = {"params": {"sport": "nba", "date": "2026-12-22"}}
        assert markets.get_todays_markets(req)["data"]["warnings"]
        assert markets.get_todays_markets(req)["data"]["warnings"]
        assert "warnings" not in markets.get_todays_markets(req)["data"]
        assert "warnings" not in markets.get_todays_markets(req)["data"]
        assert fetch.call_count == 3


def test_slate_retries_silent_venue_failure(monkeypatch):
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "60")
    game = {"sport": "nba", "name": "Game", "home": {}, "away": {}}

    def unavailable(*args, report=None):
        markets._note(report, "error", "unavailable")
        return []

    with (
        patch.object(markets, "_fetch_all_schedules", side_effect=lambda *_: ([game], [])),
        patch.object(markets, "_search_kalshi", return_value=[]),
        patch.object(markets, "_search_polymarket", side_effect=unavailable, return_value=[]) as poly,
        patch.object(markets, "_search_prophetx", return_value=[]),
        patch.object(markets, "_search_novig", return_value=[]),
        patch.object(markets, "_search_gemini", return_value=[]),
    ):
        req = {"params": {"sport": "nba"}}
        assert markets.get_todays_markets(req)["data"]["warnings"] == ["Polymarket search failed for '': unavailable"]
        poly.side_effect = None
        assert "warnings" not in markets.get_todays_markets(req)["data"]
        assert "warnings" not in markets.get_todays_markets(req)["data"]
        assert poly.call_count == 2


def test_today_rolls_over_separately_from_explicit_date(monkeypatch):
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "60")
    with (
        patch.object(markets, "_fetch_all_schedules", return_value=([], [])) as fetch,
        patch.object(markets, "datetime") as clock,
    ):
        req = {"params": {"sport": "nba"}}
        clock.now.return_value = datetime(2026, 12, 10, 23, 59, 59)
        markets.get_todays_markets(req)
        markets.get_todays_markets(req)
        assert fetch.call_count == 1
        clock.now.return_value = datetime(2026, 12, 11)
        markets.get_todays_markets(req)
        markets.get_todays_markets({"params": {"sport": "nba", "date": "2026-12-11"}})
        assert fetch.call_count == 3


def test_cache_honors_argument_validation_and_exact_ids(monkeypatch):
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "60")
    with patch.object(markets, "_load_sport_module", return_value=None):
        _shared_cache.put('markets:v4:compare_odds:{"event_id": "abc", "sport": "nba"}', {"status": True, "data": {}}, 60)
        assert not markets.compare_odds({"params": {"sport": " nba ", "event_id": "abc"}})["status"]
        assert not markets.compare_odds({"params": {"sport": "nba", "event_id": "ABC"}})["status"]


def test_nonfinite_ttl_uses_default(monkeypatch):
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "inf")
    assert markets._odds_cache_seconds() == markets._DEFAULT_ODDS_CACHE_SECONDS


def test_never_replay_pre_validation_odds(monkeypatch):
    monkeypatch.setenv(markets.ODDS_CACHE_ENV, "60")
    for name in ("get_todays_markets", "compare_odds", "scan_ev", "scan_arbitrage", "smart_money"):
        _shared_cache.put(f'markets:{name}:{{"sport": "nhl"}}', {"status": True, "data": {"stale": True}}, 60)
        calls = []

        def read(req):
            calls.append(req)
            return {"status": True, "data": {"fresh": True}}

        cached = markets._odds_cached(name, ("sport",))(read)
        for _ in range(2):
            assert cached({"params": {"sport": "nhl"}})["data"] == {"fresh": True}
        assert len(calls) == 1


def test_a_caller_may_change_the_answer_it_got():
    """The stored answer is shared in memory; each caller gets its own copy."""
    calls = []

    @markets._odds_cached("copy_check", ("sport",))
    def lookup(request):
        calls.append(1)
        return {"status": True, "data": {"rows": [1]}}

    with patch.dict(os.environ, {"SPORTS_SKILLS_ODDS_CACHE_SECONDS": "60"}):
        lookup({"params": {"sport": "nba"}})
        lookup({"params": {"sport": "nba"}})["data"]["rows"].append(2)
        assert lookup({"params": {"sport": "nba"}})["data"]["rows"] == [1]
    assert len(calls) == 1
