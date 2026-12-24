"""A schedule or a day's scoreboard gives up after twelve seconds in all, however many ESPN pages it reads.

Each read had its own limits: three seconds, thirty, and thirty again. With ESPN hanging, one schedule took 66 seconds.
"""

import datetime
import io
import json
import urllib.parse

import pytest

from sports_skills import _espn_base, cbb, cfb, mlb, nba, nfl, nhl, wnba
from tests.test_college_other_team_games import game

ALL = [nfl, cfb, nba, cbb, nhl, mlb, wnba]
YEAR = datetime.datetime.now(datetime.timezone.utc).year


@pytest.fixture
def espn(monkeypatch):
    """ESPN on a clock of its own. ``answers(path, query)`` is a page, or None for a read that hangs."""
    state = {"now": 1000.0, "reads": [], "answers": lambda path, query: None}

    class Page(io.BytesIO):
        headers = {}

    def urlopen(request, timeout=None, context=None):
        url = urllib.parse.urlsplit(request.full_url)
        state["reads"].append(url.path.split("/sports/")[1] + (f"?{url.query}" if url.query else ""))
        page = state["answers"](url.path, dict(urllib.parse.parse_qsl(url.query)))
        if page is None:
            state["now"] += timeout
            raise TimeoutError("timed out")
        state["now"] += 0.1
        return Page(json.dumps(page).encode())

    def sleep(seconds):
        state["now"] += seconds

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.monotonic", lambda: state["now"])
    monkeypatch.setattr("time.sleep", sleep)
    monkeypatch.setattr(_espn_base, "_cache_get", lambda key: None)
    monkeypatch.setattr(_espn_base, "_cache_set", lambda *_, **__: None)
    monkeypatch.setattr(type(_espn_base._espn_rate_limiter), "acquire", lambda _self: None)
    return state


def page(events):
    return {"team": {"id": "9", "displayName": "Team 9"}, "events": events}


@pytest.mark.parametrize("module", ALL)
def test_a_schedule_gives_up_after_twelve_seconds(espn, module):
    result = module.get_team_schedule(team_id="9", season=YEAR)
    assert result["status"] is False
    assert result["message"] == "ESPN did not answer within 12 seconds"
    assert espn["now"] == pytest.approx(1012.0)
    assert len(espn["reads"]) == 2, "three seconds, then what is left"


@pytest.mark.parametrize("name", ["get_schedule", "get_scoreboard"])
@pytest.mark.parametrize("module", ALL)
def test_a_leagues_day_gives_up_after_twelve_seconds_too(espn, module, name):
    result = getattr(module, name)()
    assert result["status"] is False
    assert result["message"] == "ESPN did not answer within 12 seconds"
    assert espn["now"] == pytest.approx(1012.0)


@pytest.mark.parametrize("name", ["get_schedule", "get_scoreboard"])
@pytest.mark.parametrize("module", ALL)
def test_a_leagues_day_that_starts_slowly_is_asked_again(espn, module, name):
    espn["answers"] = lambda path, query: {"events": []} if len(espn["reads"]) > 1 else None
    assert getattr(module, name)()["status"] is True
    assert espn["now"] < 1005


@pytest.mark.parametrize("module", ALL)
def test_one_slow_start_is_still_asked_again(espn, module):
    espn["answers"] = lambda path, query: page([game("1", -3), game("2", 6)]) if len(espn["reads"]) > 1 else None
    result = module.get_team_schedule(team_id="9", season=YEAR)
    assert result["status"] is True and result["data"]["last_game"]["id"] == "1"
    assert espn["now"] < 1005


def test_the_other_teams_page_that_hangs_costs_three_seconds_and_not_the_schedule(espn):
    espn["answers"] = lambda path, query: None if "football" in path else page([game("1", -3), game("2", 6)])
    data = cbb.get_team_schedule(team_id="9")["data"]
    assert data["last_game"]["id"] == "1" and data["other_team_games"]["games"] == []
    assert espn["now"] == pytest.approx(1003.1)


def test_the_rest_of_the_season_that_hangs_leaves_the_games_that_were_read(espn):
    espn["answers"] = lambda path, query: None if "seasontype" in query else page([game("1", -3)])
    data = mlb.get_team_schedule(team_id="9", season=YEAR)["data"]
    assert [row["id"] for row in data["events"]] == ["1"] and data["last_game"] is None
    assert data["warnings"][0].endswith("the last and next game are not known: ESPN did not answer within 12 seconds")
    assert espn["now"] == pytest.approx(1012.0)


def test_other_reads_keep_their_limits(espn):
    assert _espn_base.espn_request("basketball/nba", "teams")["error"] is True
    assert espn["now"] == pytest.approx(1000 + 3 + 30 + 2 + 30)
