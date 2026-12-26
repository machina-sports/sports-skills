"""Tests for the NHL stats-site reports (api.nhle.com/stats/rest).

No network: `_request` is replaced by a fake that serves pages and records the
URLs, so the query building, paging and validation are checked directly.
"""

import json
import urllib.parse

import pytest

from sports_skills.nhl import _stats


def _query(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


@pytest.fixture
def pages(monkeypatch):
    """Serve `total` synthetic skater rows in 100-row pages; record each URL."""
    state = {"total": 250, "calls": []}

    def fake_request(url, ttl=600):
        state["calls"].append(url)
        q = _query(url)
        start, limit = int(q["start"]), int(q["limit"])
        rows = [
            {"playerId": i, "skaterFullName": f"Player {i}", "gamesPlayed": 70, "satPercentage": 0.6 - i / 1000}
            for i in range(start, min(start + limit, state["total"]))
        ]
        return {"data": rows, "total": state["total"]}

    monkeypatch.setattr(_stats, "_request", fake_request)
    return state


class TestQuery:
    def test_filters_go_to_the_api(self, pages):
        out = _stats.get_nhlstats_skater_report({"params": {
            "report": "percentages", "season": 2025, "min_games": 40, "position": "d", "team": "car", "limit": 5,
        }})
        assert out["count"] == 5
        q = _query(pages["calls"][0])
        assert pages["calls"][0].startswith("https://api.nhle.com/stats/rest/en/skater/percentages?")
        assert q["cayenneExp"] == 'seasonId=20252026 and gameTypeId=2 and positionCode="D" and teamAbbrevs="CAR"'
        assert q["factCayenneExp"] == "gamesPlayed>=40"
        assert json.loads(q["sort"]) == [{"property": "satPercentage", "direction": "DESC"}]
        assert out["filters"] == {"position": "D", "team": "CAR", "min_games": 40}

    def test_forwards_and_playoffs(self, pages):
        _stats.get_nhlstats_skater_report({"params": {"report": "scoringRates", "position": "F", "season_type": "playoffs"}})
        q = _query(pages["calls"][0])
        assert q["cayenneExp"] == 'seasonId=' + _stats._season_str(None) + ' and gameTypeId=3 and positionCode!="D"'
        assert json.loads(q["sort"])[0]["property"] == "pointsPer605v5"

    def test_report_name_is_case_insensitive(self, pages):
        out = _stats.get_nhlstats_skater_report({"params": {"report": "SCORINGRATES", "sort": "satPercentage"}})
        assert out["report"] == "scoringRates"


class TestPaging:
    def test_pages_until_the_limit(self, pages):
        out = _stats.get_nhlstats_skater_report({"params": {"report": "percentages", "limit": 150}})
        assert out["count"] == 150
        assert [int(_query(u)["start"]) for u in pages["calls"]] == [0, 100]
        assert out["rows"][0]["rank"] == 1 and out["rows"][-1]["rank"] == 150
        assert out["total"] == 250

    def test_stops_at_the_total(self, pages):
        out = _stats.get_nhlstats_skater_report({"params": {"report": "percentages", "limit": 1000}})
        assert out["count"] == 250
        assert len(pages["calls"]) == 3


class TestValidation:
    @pytest.mark.parametrize(("params", "message"), [
        ({"report": "corsi"}, "Invalid report"),
        ({"report": "percentages", "sort": "sat Percentage"}, "Invalid sort"),
        ({"report": "percentages", "direction": "up"}, "Invalid direction"),
        ({"report": "percentages", "position": "G"}, "Invalid position"),
        ({"report": "percentages", "team": 'CAR" or seasonId>0'}, "No single NHL team"),
        ({"report": "percentages", "limit": 5000}, "limit must be between"),
        ({"report": "percentages", "min_games": 0}, "min_games must be at least 1"),
        ({"report": "percentages", "season_type": "preseason"}, "Invalid season_type"),
    ])
    def test_refused_before_any_request(self, pages, params, message):
        out = _stats.get_nhlstats_skater_report({"params": params})
        assert out["error"] is True and message in out["message"]
        assert pages["calls"] == []

    def test_unknown_sort_column_lists_the_columns(self, pages):
        out = _stats.get_nhlstats_skater_report({"params": {"report": "percentages", "sort": "hits"}})
        assert out["error"] is True
        assert "has no column 'hits'" in out["message"] and "satPercentage" in out["message"]


class TestTeamReport:
    def test_team_report_url_and_default_sort(self, monkeypatch):
        calls = []

        def fake_request(url, ttl=600):
            calls.append(url)
            return {"data": [{"teamFullName": "Carolina Hurricanes", "satPct": 0.59125, "usatPct": 0.58926}], "total": 1}

        monkeypatch.setattr(_stats, "_request", fake_request)
        out = _stats.get_nhlstats_team_report({"params": {"report": "percentages", "season": 2025}})
        assert calls[0].startswith("https://api.nhle.com/stats/rest/en/team/percentages?")
        assert json.loads(_query(calls[0])["sort"])[0]["property"] == "satPct"
        assert out["rows"][0]["teamFullName"] == "Carolina Hurricanes"
        assert "position" not in out["filters"]


def test_a_refused_report_names_the_sources_that_answer(monkeypatch):
    def refuse(url, ttl=600):
        raise _stats._NhlStatsError("HTTP 400 from api.nhle.com: Unsupported request (SEASON)")

    monkeypatch.setattr(_stats, "_request", refuse)
    message = _stats.get_nhlstats_team_report({"params": {}})["message"]
    assert "get_team_rankings" in message and "faceoffLeaders" in message
