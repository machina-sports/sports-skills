"""A hockey game's top scorers count every goal and assist of its scoring plays, a goalie's too.

ESPN's goalie rows have no goals or assists column. Pittsburgh at Buffalo on Jan 17, 2025 (event 401688319): the
scoring plays of the same summary credit Alex Nedeljkovic, Pittsburgh's goalie, with an assist and an empty-net goal,
yet the tops named "Tied at 1" for goals and "Tied at 2" for points without him. A credit is a row's by the athlete
id the play carries: Carolina at the Islanders on Mar 19, 2024 (event 401560315) has a Sebastian Aho on each team.
The plays' goals must come to each team's score, a shootout winner's one goal more, or no scorer is named. The
summaries are ESPN's, cut to the fields read, and served at the real transport.
"""

import copy
import io
import json
from pathlib import Path

import pytest

from sports_skills import _espn_base, nhl

SUMMARY = "https://site.web.api.espn.com/apis/site/v2/sports/hockey/nhl/summary?event={}"
REPLIES = json.loads((Path(__file__).parent / "fixtures" / "hockey_tops_20261223.json").read_text())
GOALIE = "Alex Nedeljkovic"
WITHHELD = (
    "No top players for goals, assists, points: a player's row of ESPN's box score has no column for them, and its"
    " scoring plays do not give a count that agrees with the rest of the box score, so a player could be left out."
    " Do not name a leader for them from this summary."
)


class Page(io.BytesIO):
    headers = {}
    status = 200


@pytest.fixture
def summary(monkeypatch):
    """Pittsburgh at Buffalo's summary as ESPN sends it, which a test may edit before it is read.

    ``summary[2]`` holds the summaries of the other games, by event; ``summary[1]`` is every URL asked.
    """
    replies = {
        event: copy.deepcopy(REPLIES[SUMMARY.format(event)]) for event in ("401688319", "401560315", "401803369")
    }
    sent = []

    def urlopen(request, timeout=None, context=None):
        url = request if isinstance(request, str) else request.full_url
        sent.append(url)
        event = url.rsplit("=", 1)[1]
        assert url == SUMMARY.format(event)
        return Page(json.dumps(replies[event]).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.delenv("SPORTS_SKILLS_REPLAY", raising=False)
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(_espn_base, "_cache", {})
    return replies["401688319"], sent, replies


def _read(event="401688319"):
    result = nhl.get_game_summary(event_id=event)
    assert result["status"] is True
    return result["data"]


TOPS_401688319 = {
    "goals": {
        "game": "Tied at 1: Anthony Beauvillier (PIT), Cody Glass (PIT), Rickard Rakell (PIT), Bryan Rust (PIT),"
        " Alex Nedeljkovic (PIT), Zach Benson (BUF), Owen Power (BUF)",
        "by_team": {
            "Pittsburgh Penguins": "Tied at 1: Anthony Beauvillier, Cody Glass, Rickard Rakell, Bryan Rust, Alex Nedeljkovic",
            "Buffalo Sabres": "Tied at 1: Zach Benson, Owen Power",
        },
    },
    "assists": {
        "game": "Matt Grzelcyk (PIT), 2",
        "by_team": {
            "Pittsburgh Penguins": "Matt Grzelcyk, 2",
            "Buffalo Sabres": "Tied at 1: Zach Benson, Tage Thompson, Alex Tuch, Bowen Byram",
        },
    },
    "points": {
        "game": "Tied at 2: Cody Glass (PIT), Bryan Rust (PIT), Matt Grzelcyk (PIT), Alex Nedeljkovic (PIT),"
        " Zach Benson (BUF)",
        "by_team": {
            "Pittsburgh Penguins": "Tied at 2: Cody Glass, Bryan Rust, Matt Grzelcyk, Alex Nedeljkovic",
            "Buffalo Sabres": "Zach Benson, 2",
        },
    },
}


def test_a_goalies_goal_and_assist_count_as_the_scoring_plays_give_them(summary):
    data = _read()
    assert summary[1] == [SUMMARY.format("401688319")]
    assert [play["text"] for play in data["scoring_plays"] if GOALIE in play["text"]] == [
        "Cody Glass Goal (2) Snap Shot, assists: Philip Tomasino (5), Alex Nedeljkovic (1)",
        "Alex Nedeljkovic Goal (1) Wrist Shot, assists: none",
    ]
    assert data["player_tops"] == TOPS_401688319
    assert "player_tops_withheld" not in data


def test_a_goal_credited_to_no_player_of_the_box_score_names_no_scorer(summary):
    # The goalie's goal credited, with no athlete id, under a name the box score does not have: the plays' goals
    # then come to 4 of Pittsburgh's 5.
    play = next(play for play in summary[0]["plays"] if play["text"].startswith(GOALIE))
    del play["participants"][0]["athlete"]["id"]
    play["participants"][0]["athlete"]["displayName"] = "Alex Nedeljković"
    data = _read()
    assert "player_tops" not in data
    assert data["player_tops_withheld"] == SHORT.format("BUF 2 of 2, PIT 4 of 5")


SHORT = (
    "No top players for goals, assists, points: the goals of ESPN's scoring plays in this summary ({}) do not come"
    " to its score, so a goal and who was credited for it could be left out. Do not name a leader for them from"
    " this summary."
)


def _read_assists():
    return {
        "game": "Matt Grzelcyk (PIT), 2",
        "by_team": {
            "Pittsburgh Penguins": "Matt Grzelcyk, 2",
            "Buffalo Sabres": "Tied at 1: Zach Benson, Tage Thompson, Alex Tuch, Bowen Byram",
        },
    }


OWEN_POWER = next(
    p["athlete"]["id"]
    for play in REPLIES[SUMMARY.format("401688319")]["plays"]
    for p in play.get("participants") or []
    if p["athlete"]["displayName"] == "Owen Power"
)


def test_scoring_plays_that_disagree_with_the_box_score_leave_the_tops_out(summary):
    # One of Owen Power's goals in the plays, none in his row: the counts are not of the same game.
    play = next(play for play in summary[0]["plays"] if play["text"].startswith("Zach Benson Goal"))
    play["participants"][0]["athlete"].update(id=OWEN_POWER, displayName="Owen Power")
    data = _read()
    assert data["player_tops"] == {"assists": _read_assists()}
    assert data["player_tops_withheld"] == WITHHELD.replace("goals, assists, points", "goals, points")


def test_a_summary_without_its_plays_names_no_top_scorer(summary):
    del summary[0]["plays"]
    data = _read()
    assert "player_tops" not in data
    assert data["player_tops_withheld"] == WITHHELD


def test_a_summary_without_its_plays_athlete_ids_counts_a_name_only_one_player_has(summary):
    for play in summary[0]["plays"]:
        for person in play.get("participants") or []:
            person["athlete"].pop("id", None)
    for table in (t for side in summary[0]["boxscore"]["players"] for t in side["statistics"]):
        for athlete in table["athletes"]:
            athlete["athlete"].pop("id", None)
    assert _read()["player_tops"] == TOPS_401688319


#: Carolina at the Islanders on Mar 19, 2024 (event 401560315): each team has a Sebastian Aho.
AHO_TOPS = {
    "goals": {
        "game": "Seth Jarvis (CAR), 2",
        "by_team": {"Carolina Hurricanes": "Seth Jarvis, 2", "New York Islanders": "Kyle Palmieri, 1"},
    },
    "assists": {
        "game": "Tied at 2: Jake Guentzel (CAR), Brady Skjei (CAR)",
        "by_team": {
            "Carolina Hurricanes": "Tied at 2: Jake Guentzel, Brady Skjei",
            "New York Islanders": "Tied at 1: Bo Horvat, Brock Nelson",
        },
    },
    "points": {
        "game": "Jake Guentzel (CAR), 3",
        "by_team": {
            "Carolina Hurricanes": "Jake Guentzel, 3",
            "New York Islanders": "Tied at 1: Bo Horvat, Brock Nelson, Kyle Palmieri",
        },
    },
}


def test_two_players_of_one_name_are_told_apart_by_athlete_id(summary):
    data = _read("401560315")
    assert data["player_tops"] == AHO_TOPS
    assert "player_tops_withheld" not in data


def test_a_name_two_players_have_is_no_ones_without_an_athlete_id(summary):
    for play in summary[2]["401560315"]["plays"]:
        for person in play.get("participants") or []:
            if person["athlete"]["displayName"] == "Sebastian Aho":
                del person["athlete"]["id"]
    data = _read("401560315")
    assert data["player_tops"] == {"goals": AHO_TOPS["goals"]}
    assert data["player_tops_withheld"] == WITHHELD.replace("goals, assists, points", "assists, points")


def test_an_assist_whose_athlete_id_no_row_has_leaves_the_assists_out(summary):
    # The goalie's assist credited to an athlete id that is no one's of this box score, under his own name.
    play = next(play for play in summary[0]["plays"] if play["text"].startswith("Cody Glass Goal"))
    next(p for p in play["participants"] if p["athlete"]["displayName"] == GOALIE)["athlete"]["id"] = "1"
    data = _read()
    assert data["player_tops"] == {"goals": TOPS_401688319["goals"]}
    assert data["player_tops_withheld"] == WITHHELD.replace("goals, assists, points", "assists, points")


def test_plays_behind_the_score_name_no_scorer(summary):
    # The summary of a game in play whose last goal is in its score and not yet in its plays.
    plays = summary[0]["plays"]
    del plays[max(i for i, play in enumerate(plays) if play.get("scoringPlay"))]
    summary[0]["header"]["competitions"][0]["status"]["type"].update(
        state="in", completed=False, name="STATUS_IN_PROGRESS"
    )
    data = _read()
    assert "player_tops" not in data
    assert data["player_tops_withheld"] == SHORT.format("BUF 2 of 2, PIT 4 of 5")


def test_a_shootout_is_no_goal_or_assist_of_the_tops(summary):
    # Pittsburgh at Carolina on Mar 10, 2026 (event 401803369), 5-4 Carolina in a shootout: ESPN's shootout
    # attempts are "Goal" plays of period 5, shown as "SO", and Carolina's score has the shootout's goal.
    data = _read("401803369")
    assert [play["period"] for play in summary[2]["401803369"]["plays"] if play.get("scoringPlay")][-1] == {
        "number": 5,
        "displayValue": "SO",
    }
    assert data["player_tops"] == {
        "goals": {
            "game": "Bryan Rust (PIT), 2",
            "by_team": {
                "Pittsburgh Penguins": "Bryan Rust, 2",
                "Carolina Hurricanes": "Tied at 1: Mark Jankowski, Seth Jarvis, Logan Stankoven, Alexander Nikishin",
            },
        },
        "assists": {
            "game": "Tied at 2: Egor Chinakhov (PIT), Erik Karlsson (PIT)",
            "by_team": {
                "Pittsburgh Penguins": "Tied at 2: Egor Chinakhov, Erik Karlsson",
                "Carolina Hurricanes": "Tied at 1: Sebastian Aho, Jackson Blake, William Carrier, Nikolaj Ehlers,"
                " Andrei Svechnikov, Alexander Nikishin, Mike Reilly",
            },
        },
        "points": {
            "game": "Bryan Rust (PIT), 3",
            "by_team": {"Pittsburgh Penguins": "Bryan Rust, 3", "Carolina Hurricanes": "Alexander Nikishin, 2"},
        },
    }
    assert "player_tops_withheld" not in data


def test_a_goal_of_a_second_overtime_counts(summary):
    # A playoff game's fifth period is its second overtime, not a shootout: its goals are goals.
    for play in summary[0]["plays"]:
        if play["text"].startswith(GOALIE):
            play["period"] = {"number": 5, "displayValue": "2nd OT"}
    data = _read()
    assert data["player_tops"] == TOPS_401688319
    assert "player_tops_withheld" not in data
