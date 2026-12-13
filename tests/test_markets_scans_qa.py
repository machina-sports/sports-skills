"""Review findings Q-01..Q-06 on PR #364, as regression tests.

Copied from the independent review's /tmp/qa_pr364/test_qa_pr364.py and run against
the same recorded fixture as test_markets_scans.py; changes to the originals are noted inline.
"""

import copy
import importlib.util
import math
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from sports_skills.markets import _connector as M

_spec = importlib.util.spec_from_file_location("scans", Path(__file__).parent / "test_markets_scans.py")
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)


@pytest.fixture(autouse=True)
def nocache(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")


def kalshi_taker_fee(p):  # Kalshi published general taker fee, rounded up to the cent (stricter than centicent)
    return math.ceil(round(0.07 * p * (1 - p) * 100, 6)) / 100


def test_q01_default_scan_ev_shows_kalshi_edge_that_its_own_fee_erases():
    rows = S._run(M.scan_ev, {"sport": "nba"})["data"]["opportunities"]
    for r in rows:
        if r["venue"] == "kalshi":
            assert r["edge"] > kalshi_taker_fee(r["ask"]), r


def test_q02_sub_tick_noise_is_listed_as_opportunity():
    fx = copy.deepcopy(S.FIXTURE)
    # Changed from 0.486: with the Q-01 fee that ask already nets a negative edge, so the case
    # would pass without a minimum. 0.47 nets 0.00435, a positive edge under one point.
    fx["books"][S.POLY_HOME]["asks"][0]["price"] = 0.47
    rows = [r for r in S._run(M.scan_ev, {"sport": "nba"}, fx)["data"]["opportunities"] if r["venue"] == "polymarket"]
    assert all(r["edge"] >= 0.005 for r in rows), rows
    loose = S._run(M.scan_ev, {"sport": "nba", "min_edge": 0}, fx)["data"]["opportunities"]
    assert [r["venue"] for r in loose] == ["polymarket"]  # the edge exists; only the minimum hides it


def test_q03_cached_arbitrage_reports_stale_quote_as_fresh(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    fx = copy.deepcopy(S.FIXTURE)
    fx["books"][S.POLY_AWAY]["asks"][0]["price"] = 0.50
    first = S._run(M.scan_arbitrage, {"sport": "nba"}, fx)["data"]["opportunities"][0]
    later = M._utc_now() + timedelta(seconds=50)
    with patch.object(M, "_utc_now", return_value=later):
        again = S._run(M.scan_arbitrage, {"sport": "nba"}, fx)["data"]["opportunities"][0]
    real_age = (later - datetime.fromisoformat(again["legs"][0]["fetched_at"])).total_seconds()
    assert again["quote_age_seconds"] >= real_age - 1, (
        first["quote_age_seconds"],
        again["quote_age_seconds"],
        again["legs"][0]["fetched_at"],
    )
    assert again["legs"][0]["fetched_at"] == first["legs"][0]["fetched_at"]  # added: the second answer came from cache


def test_q04_poly_sell_notional_is_not_what_the_other_side_paid():
    fx = copy.deepcopy(S.FIXTURE)
    t = copy.deepcopy(fx["polymarket_trades"]["data"][0])
    t.update(side="SELL", token_id=S.POLY_HOME, size=1100, price=0.95, outcome="Pacers")
    fx["polymarket_trades"]["data"] = [t]
    # Changed: the original asserted volume_usd == 55 at the default min_usd while its own comment
    # says that trade is under min_usd and not counted. Both halves are asserted here.
    venues = S._run(M.smart_money, {"sport": "nba"}, fx)["data"]["games"][0]["venues"]
    assert "polymarket" not in venues  # $55 < $1,000: not counted, like the same trade as a Kalshi NO taker
    away = S._run(M.smart_money, {"sport": "nba", "min_usd": 50}, fx)["data"]["games"][0]
    away = away["venues"]["polymarket"]["sides"]["away"]
    assert away["volume_usd"] == pytest.approx(55, abs=1), away


@pytest.mark.parametrize("status", ["postponed", "suspended", "cancelled", "delayed"])
def test_q05_arbitrage_on_a_game_that_may_not_be_played(status):
    fx = copy.deepcopy(S.FIXTURE)
    fx["game"]["status"] = status
    fx["books"][S.POLY_AWAY]["asks"][0]["price"] = 0.50
    assert S._run(M.scan_arbitrage, {"sport": "nba"}, fx)["data"]["opportunities"] == []


@pytest.mark.parametrize("status", ["not_started", "live", "halftime"])
def test_q05_control_scheduled_or_in_play_game_is_still_scanned(status):  # added
    fx = copy.deepcopy(S.FIXTURE)
    fx["game"]["status"] = status
    fx["books"][S.POLY_AWAY]["asks"][0]["price"] = 0.50
    assert len(S._run(M.scan_arbitrage, {"sport": "nba"}, fx)["data"]["opportunities"]) == 1


def test_q06_error_path_has_no_disclaimer():
    r = S._run(M.scan_ev, {"sport": "nba", "fee_per_contract": -1})
    assert "not betting" in str(r)


def test_ctrl_espn_down_is_partial_not_crash():
    with patch.object(M, "_fetch_schedule", side_effect=lambda s, d, w=None: (w.append("ESPN 429"), [])[1]):
        r = M.scan_ev({"params": {"sport": "nba"}})
    assert r["status"] is True and r["data"]["count"] == 0 and r["data"]["warnings"] and r["data"]["disclaimer"]


def test_ctrl_kalshi_429_on_trades_drops_venue():
    fx = copy.deepcopy(S.FIXTURE)
    # Changed: the original patched get_trades in a block that exited before the call, so it
    # tested nothing. With no recorded trades, _run's get_trades answers HTTP 429 for every contract.
    fx["kalshi_trades"] = {}
    r = S._run(M.smart_money, {"sport": "nba"}, fx)
    assert r["status"] is True
    venues = r["data"]["games"][0]["venues"]
    assert "kalshi" not in venues and "polymarket" in venues
