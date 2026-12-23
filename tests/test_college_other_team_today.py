"""A college's football and basketball schedules each say when the school's other team plays today.

"Que horas o Air Force joga hoje?" names no sport. On Dec 23, 2026 the basketball schedule was read, and the answer
was that Air Force did not play, on the day of its bowl.
"""

import datetime

import pytest

from sports_skills import _espn_base, cbb, cfb

NOW = datetime.datetime.now(datetime.timezone.utc)
OTHER = {cfb: "basketball/mens-college-basketball", cbb: "football/college-football"}


def game(event_id, days, *, teams=("9", "8"), neutral=False, note=None):
    date = (NOW + datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%MZ")
    final = days < 0
    status = {"name": "STATUS_FINAL" if final else "STATUS_SCHEDULED", "completed": final, "state": "post" if final else "pre"}
    sides = [
        {
            "homeAway": where,
            "team": {"id": team, "displayName": f"Team {team}"},
            **({"winner": where == "home", "score": {"value": points, "displayValue": str(points)}} if final else {}),
        }
        for where, team, points in zip(("home", "away"), teams, (20, 10))
    ]
    competition = {"date": date, "status": {"type": status}, "competitors": sides, "neutralSite": neutral}
    if note:
        competition["notes"] = [{"headline": note}]
    name = f"Team {teams[1]} at Team {teams[0]}"
    return {"id": event_id, "date": date, "name": name, "seasonType": {"id": "2"}, "competitions": [competition]}


@pytest.fixture
def espn(monkeypatch):
    """ESPN with one schedule and one scoreboard for each sport; ``espn.asked`` has the scoreboards read."""

    class Pages(dict):
        asked = []

    pages = Pages(schedule=[game("1", -3), game("2", 6)], scoreboard=[game("3", 0.1, neutral=True, note="Armed Forces Bowl")])
    pages.asked = []

    def request(sport_path, resource="scoreboard", params=None, max_retries=3, **_):
        if resource != "scoreboard":
            return {"team": {"id": "9", "displayName": "Team 9"}, "events": list(pages["schedule"])}
        pages.asked.append((sport_path, params))
        if isinstance(pages["scoreboard"], Exception):
            raise pages["scoreboard"]
        return pages["scoreboard"] if isinstance(pages["scoreboard"], dict) else {"events": list(pages["scoreboard"])}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    return pages


def schedule(module):
    result = module.get_team_schedule(team_id="9")
    assert result["status"] is True, result
    return result["data"]


@pytest.mark.parametrize("module, sport", [(cbb, "football"), (cfb, "basketball")])
def test_the_other_teams_game_today_is_named(espn, module, sport):
    other = schedule(module)["other_team_today"]
    assert other["sport"] == sport and other["name"] == "Team 8 vs Team 9"
    assert other["start_time"] == espn["scoreboard"][0]["date"] and other["status"] == "not_started"
    assert other["event_note"] == "Armed Forces Bowl"
    assert f"{sport} team" in other["note"]
    assert [path for path, _ in espn.asked] == [OTHER[module]]


@pytest.mark.parametrize("module", [cbb, cfb])
def test_the_day_is_the_one_in_the_us_until_late_at_night(espn, module):
    schedule(module)
    day = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=10)).strftime("%Y%m%d")
    assert espn.asked[0][1]["dates"] == day


@pytest.mark.parametrize("module", [cbb, cfb])
@pytest.mark.parametrize("page", [[], [game("4", 0.1, teams=("7", "8"))], {"error": True, "message": "down"}, TimeoutError()])
def test_nothing_is_said_without_such_a_game(espn, module, page):
    espn["scoreboard"] = page
    assert "other_team_today" not in schedule(module)


@pytest.mark.parametrize("module", [cbb, cfb])
def test_a_past_season_asks_nothing_about_today(espn, module):
    espn["schedule"] = [game("5", -400), game("6", -390)]
    schedule(module)
    assert espn.asked == []
