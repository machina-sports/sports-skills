"""ESPN's day page has one player a team for points and assists: a teammate level with the day's best was left out."""

import json

import pytest

from sports_skills import nhl

LA, MIN = "Los Angeles Kings", "Minnesota Wild"


def _espn(points, assists, score, state="post"):
    """One game; ``points`` and ``assists`` are ``{team: (player, value)}``, as ESPN lists them."""
    def side(where, team, score):
        best = {"points": points[team], "assists": assists[team]}
        return {
            "homeAway": where, "score": str(score), "team": {"id": team, "displayName": team},
            "leaders": [{"name": name, "leaders": [{"value": float(v), "athlete": {"displayName": p}}]} for name, (p, v) in best.items()],
        }

    status = {"type": {"state": state, "completed": state == "post"}}
    return {"events": [{"id": "1", "date": "2026-12-23T01:00Z", "status": status,
                        "competitions": [{"status": status, "competitors": [side("home", MIN, score[1]), side("away", LA, score[0])]}]}]}


def _goal(team, scorer, *helpers, period="REG"):
    """As the NHL lists a goal: the scorer's whole name, and an initial for who assisted."""
    def short(name):
        return {"default": f"{name[0]}. {name.split(' ', 1)[1]}"}

    first, last = scorer.split(" ", 1)
    return {"periodDescriptor": {"periodType": period}, "playerId": scorer, "teamAbbrev": team, "name": short(scorer),
            "firstName": {"default": first}, "lastName": {"default": last},
            "assists": [{"playerId": name, "name": short(name)} for name in helpers]}


GOALS = [
    _goal("LAK", "Adrian Kempe", "Artemi Panarin", "Alex Laferriere"),
    _goal("LAK", "Adrian Kempe", "Artemi Panarin", "Alex Laferriere"),
    _goal("LAK", "Alex Laferriere", "Adrian Kempe", "Artemi Panarin"),
    _goal("LAK", "Artemi Panarin", "Alex Laferriere", "Erik Haula"),
    _goal("MIN", "Quinn Hughes", "Zach Bogosian"),
]
POINTS = {LA: ("Artemi Panarin", 4), MIN: ("Quinn Hughes", 1)}
ASSISTS = {LA: ("Artemi Panarin", 3), MIN: ("Zach Bogosian", 1)}
PANARIN, LAFERRIERE = {"player": "Artemi Panarin", "team": LA}, {"player": "Alex Laferriere", "team": LA}


@pytest.fixture
def night(monkeypatch):
    asked = []

    def show(goals, points=POINTS, assists=ASSISTS, score=(4, 1), state="post", date="2026-12-22", club="Kings"):
        def fetch(url, **kwargs):
            asked.append(url)
            if goals is None:
                return None, {"error": True, "message": "timed out"}
            teams = {"awayTeam": {"abbrev": "LAK", "name": {"default": club}}, "homeTeam": {"abbrev": "MIN", "name": {"default": "Wild"}}}
            return json.dumps({"games": [{**teams, "goals": goals}]}).encode(), None

        monkeypatch.setattr("sports_skills.nhl._stats._http_fetch", fetch)
        monkeypatch.setattr("sports_skills.nhl._stats._cache_get", lambda key: None)
        monkeypatch.setattr("sports_skills.nhl._connector.espn_request", lambda *a, **k: _espn(points, assists, score, state))
        return nhl.get_scoreboard(date=date)["data"].get("best_of_day", {})

    show.asked = asked
    return show


def test_a_teammate_level_with_the_days_best_is_named(night):
    """"Panarin had the most assists, with 3" on a night Laferriere had 3 too."""
    best = night(GOALS)
    assert best["points"] == [{**PANARIN, "value": 4}, {**LAFERRIERE, "value": 4}]
    assert best["assists"] == [{**PANARIN, "value": 3}, {**LAFERRIERE, "value": 3}]
    assert "note" not in best
    assert night.asked == ["https://api-web.nhle.com/v1/score/2026-12-22"]


def test_who_only_assisted_has_the_name_the_nhl_gives(night):
    goals = [_goal("LAK", "Adrian Kempe", "Artemi Panarin", "Erik Haula")]
    best = night(goals, {LA: ("Adrian Kempe", 1), MIN: ("Quinn Hughes", 0)}, {LA: ("Artemi Panarin", 1), MIN: ("Quinn Hughes", 0)}, (1, 0))
    assert best["assists"] == [{**PANARIN, "value": 1}, {"player": "E. Haula", "team": LA, "value": 1}]


def test_a_goal_of_the_shootout_is_no_point(night):
    goals = [*GOALS, _goal("LAK", "Alex Laferriere", period="SO")]
    # The winner of a shootout has one goal more in the score.
    assert night(goals, score=(5, 1))["points"] == [{**PANARIN, "value": 4}, {**LAFERRIERE, "value": 4}]


@pytest.mark.parametrize("goals", [
    None,  # the NHL could not be read
    GOALS[:3],  # it is behind ESPN: Panarin leads in assists there too, without Laferriere's third
    [*GOALS, _goal("LAK", "Adrian Kempe"), _goal("LAK", "Adrian Kempe")],  # ESPN is behind: Kempe has five
])
def test_a_page_that_does_not_agree_with_espn_changes_nothing(night, goals):
    best = night(goals)
    assert best["points"] == [{**PANARIN, "value": 4}]
    assert best["assists"] == [{**PANARIN, "value": 3}]
    assert best["note"].startswith("Each game lists one player a team for points and assists;")


def test_one_category_that_agrees_is_filled_and_the_other_keeps_its_note(night):
    best = night(GOALS, points={LA: ("Adrian Kempe", 5), MIN: ("Quinn Hughes", 1)})
    assert best["points"] == [{"player": "Adrian Kempe", "team": LA, "value": 5}]
    assert best["assists"] == [{**PANARIN, "value": 3}, {**LAFERRIERE, "value": 3}]
    assert best["note"] == "Each game lists one player a team for points; a teammate level with that player in that game is not listed."


@pytest.mark.parametrize("odd", [{"club": "Los Angeles"}, {"score": ("-", 1)}])
def test_a_page_that_cannot_be_matched_never_costs_the_scoreboard(night, odd):
    assert night(GOALS, **odd)["points"] == [{**PANARIN, "value": 4}]


def test_a_day_that_has_not_started_asks_the_nhl_nothing(night):
    assert night(GOALS, state="pre") == {}
    assert night.asked == []
