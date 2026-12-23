"""A college's football and basketball schedules each name the school's other team's games of today and yesterday.

"Que horas o Air Force joga hoje?" names no sport. On Dec 23, 2026 the basketball schedule was read, and the answer
was that Air Force did not play, on the day of its bowl. "Did Ole Miss win last night?" was answered from football:
no game last night, although the basketball team had won.
"""

import datetime
import io
import json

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
    """ESPN with this team's schedule and the other team's; ``espn.asked`` has the reads of the other team's."""

    class Pages(dict):
        asked = []

    pages = Pages(schedule=[game("1", -3), game("2", 6)], other=[game("3", 0, neutral=True, note="Armed Forces Bowl")])
    pages.asked, own = [], []

    def request(sport_path, resource="scoreboard", params=None, max_retries=3, **_):
        own[:] = own or [sport_path]  # the team's own schedule is read first
        if resource == "teams/9/schedule" and sport_path != own[0]:
            pages.asked.append(sport_path)
            if isinstance(pages["other"], Exception):
                raise pages["other"]
            return pages["other"] if isinstance(pages["other"], dict) else {"events": list(pages["other"])}
        return {"team": {"id": "9", "displayName": "Team 9"}, "events": list(pages["schedule"])}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    return pages


def schedule(module):
    result = module.get_team_schedule(team_id="9")
    assert result["status"] is True, result
    return result["data"]


@pytest.mark.parametrize("module, sport", [(cbb, "football"), (cfb, "basketball")])
def test_the_other_teams_game_today_is_named(espn, module, sport):
    other = schedule(module)["other_team_games"]
    assert other["sport"] == sport and f"{sport} team" in other["note"]
    assert other["games"] == [
        {"name": "Team 8 vs Team 9", "start_time": espn["other"][0]["date"], "status": "not_started", "event_note": "Armed Forces Bowl"}
    ]
    assert espn.asked == [OTHER[module]]


@pytest.mark.parametrize("module", [cbb, cfb])
def test_yesterdays_game_has_its_result(espn, module):
    espn["other"] = [game("4", -4), game("5", -1), game("6", 1)]
    (played,) = schedule(module)["other_team_games"]["games"]
    assert played["start_time"] == espn["other"][1]["date"]
    assert (played["status"], played["result"]) == ("closed", "Team 9 beat Team 8 20-10")


@pytest.mark.parametrize("hour, listed", [(4, [20, 21]), (6, [21, 22])])
def test_the_day_turns_at_five_in_the_morning_eastern(espn, monkeypatch, hour, listed):
    """At 4 AM on the 22nd it is still the night of the 21st."""
    starts = {day: f"2026-12-{day + 1}T04:00Z" for day in (19, 20, 21, 22, 23)}  # 11 PM Eastern
    espn["other"] = [{**game(str(day), 1), "date": start} for day, start in starts.items()]
    espn["schedule"] = [{**game("1", 1), "date": "2026-12-29T00:00Z"}]
    now = datetime.datetime(2026, 12, 22, hour + 5, tzinfo=datetime.timezone.utc).timestamp()
    monkeypatch.setattr(_espn_base.time, "time", lambda: now)
    assert [row["start_time"] for row in schedule(cbb)["other_team_games"]["games"]] == [starts[day] for day in listed]


@pytest.mark.parametrize("module", [cbb, cfb])
@pytest.mark.parametrize("page", [[], [game("4", -5), game("5", 3)], {"error": True, "status_code": 400, "message": "no such team"}])
def test_nothing_is_said_without_such_a_game(espn, module, page):
    espn["other"] = page
    assert "other_team_games" not in schedule(module)


@pytest.mark.parametrize("module, sport", [(cbb, "football"), (cfb, "basketball")])
@pytest.mark.parametrize(
    "page",
    [
        {"error": True, "status_code": 500, "message": "down"},
        TimeoutError(),
        [{**game("4", -1), "competitions": []}],
        [{**game("4", -1), "competitions": [{"status": {"type": {"name": "STATUS_FINAL"}}}]}],
    ],
)
def test_games_that_could_not_be_read_are_not_a_day_without_a_game(espn, module, sport, page):
    espn["other"] = page
    data = schedule(module)
    assert data["last_game"] and data["other_team_games"]["games"] == []
    assert f"The {sport} games" in data["other_team_games"]["note"] and "could not be read" in data["other_team_games"]["note"]


def test_a_school_without_a_bowl_has_its_basketball_game(espn):
    """Its football page is empty in December."""
    espn["schedule"] = []
    assert schedule(cfb)["other_team_games"]["games"]


@pytest.mark.parametrize("module", [cbb, cfb])
def test_a_past_season_asks_nothing_about_today(espn, module):
    espn["schedule"] = [game("5", -400), game("6", -390)]
    schedule(module)
    assert espn.asked == []


class _Page(io.BytesIO):
    headers = {}
    status = 200


@pytest.mark.parametrize("module", [cbb, cfb])
def test_a_named_season_reads_nothing_of_the_other_sport(monkeypatch, module):
    """Air Force's empty 2025 basketball postseason was answered with today's bowl."""
    sent = []

    def urlopen(request, timeout=None, context=None):
        sent.append(request if isinstance(request, str) else request.full_url)
        return _Page(json.dumps({"season": {"year": 2026, "type": 3}, "team": {"id": "9"}, "events": []}).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(_espn_base, "_cache", {})
    data = module.get_team_schedule(team_id="9", season=2025, season_type="postseason")["data"]
    assert data["count"] == 0 and "other_team_games" not in data
    assert [url for url in sent if OTHER[module] in url] == []
    own = f"/sports/{OTHER[cbb if module is cfb else cfb]}/teams/9/schedule"
    assert len(sent) == 2 and all(own in url for url in sent), sent  # the season asked, and the team's last game now
