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
