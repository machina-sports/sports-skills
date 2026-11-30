"""Tests for college football season leaders (ESPN statistics API, by division).

No network: `_http_fetch` is replaced by a fake that returns a small payload in
the statistics API's shape and records the URL.
"""

import json
import urllib.parse

import pytest

from sports_skills.cfb import _connector


@pytest.fixture
def served(monkeypatch):
    calls = []
    payload = {
        "categories": [{"name": "rushing", "names": ["rushingAttempts", "rushingYards", "rushingTouchdowns"]}],
        "athletes": [
            {"athlete": {"id": "1", "displayName": "Cam Cook", "teamShortName": "JVST", "position": {"abbreviation": "RB"}},
             "categories": [{"name": "rushing", "values": [295.0, 1659.0, 16.0]}]},
            {"athlete": {"id": "2", "displayName": "Ahmad Hardy", "teamShortName": "MIZ", "position": {"abbreviation": "RB"}},
             "categories": [{"name": "rushing", "values": [256.0, 1649.0, 16.0]}]},
        ],
    }

    def fake_fetch(url, headers=None, rate_limiter=None, **kwargs):
        calls.append(url)
        return json.dumps(payload).encode(), None

    monkeypatch.setattr(_connector, "_http_fetch", fake_fetch)
    monkeypatch.setattr(_connector, "_cache_get", lambda key: None)
    monkeypatch.setattr(_connector, "_cache_set", lambda key, value, ttl=300: None)
    return calls


def _query(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


def test_fbs_rushing_leaders_by_default(served):
    out = _connector.get_leaders({"params": {"season": 2025}})
    q = _query(served[0])
    assert served[0].startswith("https://site.web.api.espn.com/apis/common/v3/sports/football/college-football/statistics/byathlete?")
    assert (q["group"], q["category"], q["sort"], q["seasontype"]) == ("80", "offense:rushing", "rushing.rushingYards:desc", "2")
    assert [(r["player"], r["value"]) for r in out["leaders"]] == [("Cam Cook", 1659.0), ("Ahmad Hardy", 1649.0)]
    assert out["leaders"][0]["stats"]["rushingTouchdowns"] == 16.0
    assert out["division"] == "fbs"


def test_fcs_and_postseason(served):
    _connector.get_leaders({"params": {"season": 2025, "division": "fcs", "season_type": "postseason", "sort": "rushingTouchdowns"}})
    q = _query(served[0])
    assert (q["group"], q["seasontype"], q["sort"]) == ("81", "3", "rushing.rushingTouchdowns:desc")


@pytest.mark.parametrize(("params", "message"), [
    ({"category": "kicking"}, "Invalid category"),
    ({"division": "d2"}, "Invalid division"),
    ({"sort": "passingYards"}, "Invalid sort"),
    ({"limit": 500}, "limit must be between"),
])
def test_refused_before_any_request(served, params, message):
    out = _connector.get_leaders({"params": params})
    assert out["error"] is True and message in out["message"]
    assert served == []
