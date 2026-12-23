"""A college football team's last and next game are read over the whole season, bowls included.

ESPN gives a team's schedule in parts. On Dec 23, 2026 "regular" ended with Air Force's game of Nov 27 and said
that it had no next game, on the day of its bowl; the page without a season type had only the bowl.
"""

import datetime

import pytest

from sports_skills import _espn_base, cfb

NOW = datetime.datetime.now(datetime.timezone.utc)


def game(event_id, days, season_type, *, final):
    date = (NOW + datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%MZ")

    def side(home_away, team, score):
        won = {"winner": score == "20", "score": {"value": float(score), "displayValue": score}} if final else {}
        return {"homeAway": home_away, "team": {"id": team, "displayName": f"Team {team}"}, **won}

    status = {"name": "STATUS_FINAL" if final else "STATUS_SCHEDULED", "completed": final, "state": "post" if final else "pre"}
    return {
        "id": event_id,
        "date": date,
        "name": f"game {event_id}",
        "seasonType": {"id": season_type},
        "competitions": [
            {"date": date, "status": {"type": status}, "competitors": [side("home", "9", "20"), side("away", "8", "10")]}
        ],
    }


REGULAR = [game("1", -110, "2", final=True), game("2", -26, "2", final=True)]
BOWL_TODAY = [game("3", 0.2, "3", final=False)]
BOWL_PLAYED = [game("3", -5, "3", final=True)]
ERROR = {"error": True, "message": "ESPN is not answering"}


@pytest.fixture
def espn(monkeypatch):
    """ESPN's pages by season type; ``None`` is the page without one. The types asked are in ``espn.asked``."""

    class Pages(dict):
        asked = []

    pages = Pages({"2": REGULAR, "3": BOWL_TODAY, None: BOWL_TODAY})
    pages.asked = []

    def request(sport_path, resource="scoreboard", params=None, max_retries=3, **_):
        if sport_path != "football/college-football":
            return {"events": []}  # The school's basketball team: not one of this schedule's pages.
        code = (params or {}).get("seasontype")
        pages.asked.append(code)
        page = pages[code]
        return page if isinstance(page, dict) else {"team": {"id": "9", "displayName": "Team 9"}, "events": list(page)}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    return pages


def schedule(**params):
    result = cfb.get_team_schedule(team_id="9", season=2026, **params)
    assert result["status"] is True, result
    data = result["data"]
    return data, *((data[key] or {}).get("id") for key in ("last_game", "next_game"))


@pytest.mark.parametrize("params", [{}, {"season_type": ""}, {"season_type": "regular"}, {"season_type": "2"}, {"season_type": 2}])
def test_the_bowl_is_the_next_game_and_the_regular_season_has_the_last(espn, params):
    data, last, following = schedule(**params)
    assert (last, following) == ("2", "3")
    assert "No game from" in data["days_off"]


@pytest.mark.parametrize("params", [{}, {"season_type": "regular"}])
def test_a_bowl_already_played_is_the_last_game(espn, params):
    espn["3"] = espn[None] = BOWL_PLAYED
    assert schedule(**params)[1:] == ("3", None)


def test_the_games_listed_are_still_the_part_asked(espn):
    data, *_ = schedule(season_type="regular")
    assert [event["id"] for event in data["events"]] == ["1", "2"] and data["count"] == 2
    data, *_ = schedule()
    assert [event["id"] for event in data["events"]] == ["3"] and data["count"] == 1


def test_a_team_without_a_bowl_has_its_last_game(espn):
    espn["3"] = espn[None] = []
    assert schedule()[1:] == ("2", None)
    assert schedule(season_type="regular")[1:] == ("2", None)


def test_nothing_more_is_read_in_the_regular_season(espn):
    espn["2"] = espn[None] = [*REGULAR, game("4", 7, "2", final=False)]
    assert schedule()[1:] == ("2", "4")
    assert schedule(season_type="regular")[1:] == ("2", "4")
    assert espn.asked == [None, "2"]


def test_nothing_more_is_read_before_the_season(espn):
    espn["2"] = espn[None] = [game("5", 30, "2", final=False)]
    assert schedule()[1:] == (None, "5")
    assert schedule(season_type="regular")[1:] == (None, "5")
    assert espn.asked == [None, "2"]


@pytest.mark.parametrize("params", [{}, {"season_type": "regular"}])
def test_a_past_season_ended_with_its_bowl(espn, params):
    espn["2"] = espn[None] = [game("6", -390, "2", final=True)]
    espn["3"] = [game("7", -355, "3", final=True)]
    assert schedule(**params)[1:] == ("7", None)


def test_the_part_named_postseason_stands_alone(espn):
    assert schedule(season_type="postseason")[1:] == (None, "3")
    assert espn.asked == ["3"]


@pytest.mark.parametrize("params", [{}, {"season_type": "regular"}])
def test_a_part_that_cannot_be_read_names_no_last_or_next_game(espn, params):
    espn["2" if not params else "3"] = ERROR
    data, last, following = schedule(**params)
    assert (last, following, data["days_off"]) == (None, None, None)
    assert data["events"] and "could not be read" in data["warnings"][0]
