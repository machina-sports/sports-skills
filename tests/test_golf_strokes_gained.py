"""Tests for the PGA Tour strokes-gained leaderboard (pgatour.com stat pages).

No network: `_http_fetch` returns a page whose Next.js data holds a small
leaderboard in pgatour.com's shape, and records the URL.
"""

import json

import pytest

from sports_skills.golf import _pgatour


def _player(rank, pid, name, avg, total, rounds):
    return {"__typename": "StatDetailsPlayer", "playerId": pid, "playerName": name, "country": "United States",
            "rank": rank, "stats": [{"statName": "Avg", "statValue": avg},
                                    {"statName": "Total SG:APP", "statValue": total},
                                    {"statName": "Measured Rounds", "statValue": rounds}]}


def _page(stat_type="YTD"):
    details = {"statType": stat_type, "year": "2026", "statTitle": "SG: Approach the Green",
               "lastProcessed": "Through the The RSM Classic, Nov 22",
               "rows": [_player(1, "36884", "Ben Kohles", "0.750", "40.510", "54"),
                        _player(2, "37455", "Si Woo Kim", "0.738", "61.234", "83"),
                        {"__typename": "StatDetailsBanner"}]}
    event = {**details, "statType": "EVENT", "rows": []}
    data = {"props": {"pageProps": {"dehydratedState": {"queries": [
        {"queryKey": ["tournament", {"id": "R2026493"}], "state": {"data": {}}},
        {"queryKey": ["statDetails", {"statId": "02568"}], "state": {"data": details}},
        {"queryKey": ["statDetails", {"statId": "02568", "eventQuery": {}}], "state": {"data": event}},
    ]}}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></html>'.encode()


@pytest.fixture
def served(monkeypatch):
    calls = []

    def fake_fetch(url, headers=None, rate_limiter=None, **kwargs):
        calls.append((url, headers))
        return _page(), None

    monkeypatch.setattr(_pgatour, "_http_fetch", fake_fetch)
    monkeypatch.setattr(_pgatour, "_cache_get", lambda key: None)
    monkeypatch.setattr(_pgatour, "_cache_set", lambda key, value, ttl=300: None)
    return calls


def test_approach_season_totals(served):
    out = _pgatour.get_strokes_gained({"params": {"stat": "approach", "sort_by": "total_sg_approach", "limit": 1}})
    url, headers = served[0]
    assert url == "https://www.pgatour.com/stats/detail/02568"
    assert "Python-urllib" not in headers["User-Agent"]
    assert out["players"] == [{"rank": 2, "player_id": "37455", "player": "Si Woo Kim", "country": "United States",
                               "avg": 0.738, "total_sg_approach": 61.234, "measured_rounds": 83}]
    assert out["through"] == "Through the The RSM Classic, Nov 22"
    assert out["total_rows"] == 2


def test_total_by_default_and_min_rounds(served):
    out = _pgatour.get_strokes_gained({"params": {"min_rounds": 60}})
    assert served[0][0].endswith("/02675")
    assert [r["player"] for r in out["players"]] == ["Si Woo Kim"]


def test_column_names():
    assert _pgatour._column("Total SG:T2G") == "total_sg_tee_to_green"
    assert _pgatour._column("Total SG:P") == "total_sg_putting"
    assert _pgatour._column("Measured Rounds") == "measured_rounds"


@pytest.mark.parametrize(("params", "message"), [
    ({"stat": "driving"}, "Invalid stat"),
    ({"min_rounds": "lots"}, "min_rounds must be a number"),
])
def test_refused_before_any_request(served, params, message):
    out = _pgatour.get_strokes_gained({"params": params})
    assert out["error"] is True and message in out["message"]
    assert served == []


def test_unknown_sort_column_is_an_error(served):
    out = _pgatour.get_strokes_gained({"params": {"sort_by": "driving_distance"}})
    assert out["error"] is True and "sort_by" in out["message"]


def test_a_page_without_the_table_is_an_error(monkeypatch):
    monkeypatch.setattr(_pgatour, "_http_fetch", lambda url, **kw: (b"<html>blocked</html>", None))
    monkeypatch.setattr(_pgatour, "_cache_get", lambda key: None)
    out = _pgatour.get_strokes_gained({"params": {}})
    assert out["error"] is True and "strokes-gained table" in out["message"]
