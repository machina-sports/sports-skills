"""A past week's college polls come from ESPN's core API (#159)."""

import importlib
import json
from pathlib import Path

import pytest

from sports_skills import _espn_base

# CFB 2025 week 5 from ESPN's core API (poll list, two polls trimmed to three
# ranks) and the site API's team list trimmed to the ranked teams.
FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "cfb_rankings_2025_week5.json").read_text())


@pytest.fixture
def served(monkeypatch):
    calls = []

    def fake_core(sport_path, resource_path, ttl=300):
        calls.append(("core", resource_path))
        if resource_path.endswith("/rankings"):
            return FIXTURE["listing"]
        return FIXTURE["polls"][resource_path]

    def fake_site(sport_path, resource="scoreboard", params=None, **kwargs):
        calls.append(("site", resource, params))
        return FIXTURE["teams"]

    monkeypatch.setattr(_espn_base, "espn_core_request", fake_core)
    monkeypatch.setattr(_espn_base, "espn_request", fake_site)
    return calls


@pytest.mark.parametrize("league", ["cfb", "cbb"])
def test_season_and_week_read_that_weeks_polls(served, league):
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    result = connector.get_rankings({"params": {"season": 2025, "week": 5}})
    assert (result["season"], result["week"]) == (2025, 5)
    ap = result["polls"][0]
    assert ap["name"] == "AP Top 25"
    first = ap["teams"][0]
    assert (first["rank"], first["team"], first["team_id"], first["record"]) == (1, "Ohio State", "194", "3-0")
    assert first["abbreviation"] == "OSU" and first["logo"].endswith("/194.png")
    assert served[0] == ("core", "seasons/2025/types/2/weeks/5/rankings")


def test_week_alone_still_uses_the_site_api(monkeypatch):
    connector = importlib.import_module("sports_skills.cfb._connector")
    calls = []

    def fake_site(sport_path, resource="scoreboard", params=None, **kwargs):
        calls.append(params)
        return {"rankings": []}

    monkeypatch.setattr(connector, "espn_request", fake_site)
    connector.get_rankings({"params": {"week": 3}})
    assert calls == [{"weeks": 3}]


def test_core_failure_is_returned(monkeypatch):
    monkeypatch.setattr(_espn_base, "espn_core_request", lambda *a, **k: {"error": True, "message": "HTTP 404"})
    result = importlib.import_module("sports_skills.cfb._connector").get_rankings({"params": {"season": 1900, "week": 5}})
    assert result == {"error": True, "message": "HTTP 404"}


def test_malformed_poll_links_are_skipped(monkeypatch):
    listing = {"items": [{}, {"$ref": "https://example.com/other"}]}
    monkeypatch.setattr(_espn_base, "espn_core_request", lambda *a, **k: listing)
    monkeypatch.setattr(_espn_base, "espn_request", lambda *a, **k: {"sports": []})
    assert _espn_base.espn_week_rankings("football/college-football", 2025, 5) == {"rankings": [], "week": 5}


# The site API's envelope for a past season: `latestWeek` is the current
# season's week, `requestedSeason` describes the polls returned.
PAST_SEASON = {
    "latestWeek": {"number": 4, "value": "4", "displayValue": "Week 4"},
    "requestedSeason": {
        "year": 2026,
        "type": {"type": 3, "name": "Postseason"},
        "week": {"number": 20, "value": "3", "displayValue": "Week 3"},
    },
    "weekCounts": [{"type": "2", "weekCount": 20}, {"type": "3", "weekCount": 2}],
    "rankings": [
        {
            "name": "AP Top 25",
            "date": "2026-04-07T07:00Z",
            "headline": "2026 NCAA Basketball Rankings - AP Top 25 Week 3",
            "occurrence": {"number": 20, "value": "3", "displayValue": "Week 3"},
            "season": {"year": 2026, "type": {"type": 3, "name": "Postseason"}},
            "ranks": [],
        }
    ],
}


@pytest.mark.parametrize("league", ["cfb", "cbb"])
def test_past_season_reports_the_polls_own_week_not_the_current_one(monkeypatch, league):
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    monkeypatch.setattr(connector, "espn_request", lambda *args, **kwargs: PAST_SEASON)
    result = connector.get_rankings({"params": {"season": 2026}})
    assert (result["season"], result["week"], result["week_label"]) == (2026, 3, "Week 3")
    assert (result["season_type"], result["regular_season_weeks"]) == ("Postseason", 20)
    poll = result["polls"][0]
    assert (poll["date"], poll["week_label"], poll["season_type"]) == ("2026-04-07T07:00Z", "Week 3", "Postseason")
    assert poll["headline"].endswith("AP Top 25 Week 3")


def test_a_requested_week_is_labelled_regular_season(served):
    connector = importlib.import_module("sports_skills.cbb._connector")
    result = connector.get_rankings({"params": {"season": 2025, "week": 5}})
    assert (result["week_label"], result["season_type"]) == ("Week 5", "Regular Season")
