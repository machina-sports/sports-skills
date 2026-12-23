"""Who has the most in a basketball or hockey game, and on each team, with everyone level named.

ESPN's own list of a game's leaders names one player a team, whoever is level with them.
"""

import importlib

import pytest

HOME, AWAY = ("27", "Washington Wizards", "WSH"), ("28", "Toronto Raptors", "TOR")


def _tops(league, tables, completed=True, plays=None, scores=None):
    """The ``player_tops`` of a summary. ``tables`` is ``{team id: [(labels, {player: stats}), ...]}``.

    ``scores`` is ``{team id: score}``, each team's 1 if not given.
    """
    sides = [(HOME, "home"), (AWAY, "away")]
    summary = {
        "header": {
            "competitions": [
                {
                    "status": {"type": {"completed": completed}},
                    "competitors": [
                        {"team": {"id": i, "displayName": name, "abbreviation": code}, "homeAway": side, "score": (scores or {}).get(i, "1")}
                        for (i, name, code), side in sides
                    ],
                }
            ]
        },
        "boxscore": {
            "teams": [{"team": {"id": i, "displayName": name, "abbreviation": code}} for (i, name, code), _ in sides],
            "players": [
                {
                    "team": {"id": i},
                    "statistics": [
                        {
                            "labels": labels,
                            "athletes": [
                                {"athlete": {"displayName": name}, "stats": stats, "didNotPlay": not stats}
                                for name, stats in players.items()
                            ],
                        }
                        for labels, players in groups
                    ],
                }
                for i, groups in tables.items()
            ],
        },
    }
    if plays is not None:
        summary["plays"] = plays
    return importlib.import_module(f"sports_skills.{league}._connector")._normalize_game_summary(summary).get("player_tops")


LINE = ["MIN", "PTS", "REB", "AST"]
NIGHT = {
    "27": [(LINE, {"AJ Dybantsa": ["36", "23", "5", "2"], "Trae Young": ["34", "23", "3", "11"], "Out Hurt": []})],
    "28": [(LINE, {"Immanuel Quickley": ["38", "23", "4", "6"], "Scottie Barnes": ["37", "19", "11", "6"]})],
}


@pytest.mark.parametrize("league", ["nba", "wnba", "cbb"])
def test_everyone_level_is_named_in_the_game_and_on_each_team(league):
    assert _tops(league, NIGHT) == {
        "points": {
            "game": "Tied at 23: AJ Dybantsa (WSH), Trae Young (WSH), Immanuel Quickley (TOR)",
            "by_team": {"Washington Wizards": "Tied at 23: AJ Dybantsa, Trae Young", "Toronto Raptors": "Immanuel Quickley, 23"},
        },
        "rebounds": {
            "game": "Scottie Barnes (TOR), 11",
            "by_team": {"Washington Wizards": "AJ Dybantsa, 5", "Toronto Raptors": "Scottie Barnes, 11"},
        },
        "assists": {
            "game": "Trae Young (WSH), 11",
            "by_team": {"Washington Wizards": "Trae Young, 11", "Toronto Raptors": "Tied at 6: Immanuel Quickley, Scottie Barnes"},
        },
    }


def test_hockey_points_are_goals_and_assists_of_every_table():
    skaters = ["G", "A", "S"]
    tops = _tops("nhl", {
        "27": [(skaters, {"Jake Guentzel": ["1", "0", "4"]}), (skaters, {"John Carlson": ["0", "1", "2"]}), (["SA", "SV"], {"A Goalie": ["30", "29"]})],
        "28": [(skaters, {"Pius Suter": ["0", "0", "1"]})],
    }, plays=[{
        "scoringPlay": True, "type": {"text": "Goal"}, "period": {"number": 1, "displayValue": "1st"},
        "participants": [
            {"athlete": {"displayName": "Jake Guentzel"}, "type": "scorer"},
            {"athlete": {"displayName": "John Carlson"}, "type": "assister"},
        ],
    }], scores={"27": "1", "28": "0"})  # fmt: skip
    # A team without a goal has no top scorer: nobody "leads" it with 0.
    assert tops == {
        "goals": {"game": "Jake Guentzel (WSH), 1", "by_team": {"Washington Wizards": "Jake Guentzel, 1"}},
        "assists": {"game": "John Carlson (WSH), 1", "by_team": {"Washington Wizards": "John Carlson, 1"}},
        "points": {
            "game": "Tied at 1: Jake Guentzel (WSH), John Carlson (WSH)",
            "by_team": {"Washington Wizards": "Tied at 1: Jake Guentzel, John Carlson"},
        },
    }


def test_a_game_being_played_says_so_far_and_one_not_begun_says_nothing():
    assert _tops("nba", NIGHT, completed=False)["rebounds"]["game"] == "Scottie Barnes (TOR), 11 so far"
    assert _tops("nba", {}, completed=False) is None
    assert _tops("nba", {"27": [(LINE, {"AJ Dybantsa": ["0", "0", "0", "0"]})]}, completed=False) is None


def test_the_lines_come_before_the_box_score():
    module = importlib.import_module("sports_skills.nba._connector")
    keys = list(module._normalize_game_summary({
        "header": {"competitions": [{"status": {"type": {"completed": True}}}]},
        "boxscore": {
            "teams": [{"team": {"id": "27", "displayName": "Washington Wizards", "abbreviation": "WSH"}}],
            "players": [{"team": {"id": "27"}, "statistics": [{"labels": LINE, "athletes": [{"athlete": {"displayName": "Trae Young"}, "stats": ["34", "23", "3", "11"]}]}]}],
        },
    }))  # fmt: skip
    assert keys.index("player_tops") < keys.index("boxscore")
