"""Who scored the most points in a football game.

The box score has a points column for kickers only, so a kicker with 11 points
was named as the top scorer over a running back with two touchdowns.
"""

import pytest

from sports_skills.cfb._connector import _normalize_game_summary as cfb_summary
from sports_skills.nfl._connector import _normalize_game_summary as nfl_summary

HOME, AWAY = "12", "17"


def _summary(home_score, away_score, plays, players=None):
    """A summary as ESPN sends it. ``plays`` is (team id, text); ``players`` is {team id: names in the box score}."""
    sides = [(HOME, "Kansas City Chiefs", "KC", "home", home_score), (AWAY, "New England Patriots", "NE", "away", away_score)]
    return {
        "header": {
            "competitions": [
                {
                    "competitors": [
                        {"team": {"id": i, "displayName": n, "abbreviation": a}, "homeAway": side, "score": str(score)}
                        for i, n, a, side, score in sides
                    ]
                }
            ]
        },
        "boxscore": {
            "teams": [{"team": {"id": i, "displayName": n, "abbreviation": a}} for i, n, a, _, _ in sides],
            "players": [
                {
                    "team": {"id": i},
                    "statistics": [
                        {"name": "rushing", "labels": ["CAR"], "athletes": [{"athlete": {"displayName": name}, "stats": ["1"]}]}
                        for name in names
                    ],
                }
                for i, names in (players or {}).items()
            ],
        },
        "scoringPlays": [{"id": str(n), "text": text, "team": {"id": team}} for n, (team, text) in enumerate(plays)],
    }


def _points(*args, normalize=nfl_summary, **kwargs):
    return normalize(_summary(*args, **kwargs))["player_points"]


def _table(points):
    return {row["player"]: row["points"] for row in points["players"]}


# Chiefs 20, Patriots 23 on December 21, 2026.
MONDAY = [
    (AWAY, "Eli Raridon 49 Yd pass from Tommy DeVito (Andy Borregales Kick)"),
    (HOME, "Kenneth Walker III 2 Yd Rush (Justin Tucker Kick)"),
    (AWAY, "Andy Borregales 45 Yd Field Goal"),
    (HOME, "Kenneth Walker III 10 Yd Rush (Justin Tucker Kick)"),
    (AWAY, "Andy Borregales 35 Yd Field Goal "),
    (HOME, "Justin Tucker 27 Yd Field Goal"),
    (HOME, "Justin Tucker 48 Yd Field Goal"),
    (AWAY, "Andy Borregales 56 Yd Field Goal "),
    (AWAY, "Hunter Henry 9 Yd pass from Tommy DeVito (Andy Borregales Kick)"),
]


@pytest.mark.parametrize("normalize", [nfl_summary, cfb_summary])
def test_two_touchdowns_beat_a_kicker_with_eleven(normalize):
    points = _points(20, 23, MONDAY, normalize=normalize)
    assert points["most"] == "Kenneth Walker III (KC), 12 points"
    assert points["players"] == [
        {"player": "Kenneth Walker III", "team": "KC", "points": 12, "from": "2 touchdowns"},
        {"player": "Andy Borregales", "team": "NE", "points": 11, "from": "3 field goals, 2 extra points"},
        {"player": "Justin Tucker", "team": "KC", "points": 8, "from": "2 field goals, 2 extra points"},
        {"player": "Eli Raridon", "team": "NE", "points": 6, "from": "1 touchdown"},
        {"player": "Hunter Henry", "team": "NE", "points": 6, "from": "1 touchdown"},
    ]
    assert "not the passer" in points["note"]
    assert "not the PTS column of the kicking table, which can be off" in points["note"]


def test_the_table_comes_before_the_box_score():
    keys = list(nfl_summary(_summary(20, 23, MONDAY)))
    assert keys.index("player_points") < keys.index("boxscore")


def test_a_tie_names_every_player_level_at_the_top():
    points = _points(7, 7, [(HOME, "Travis Kelce 5 Yd pass from Patrick Mahomes (Justin Tucker Kick)"), (AWAY, "Hunter Henry 9 Yd Run (Andy Borregales Kick)")])
    assert points["most"] == "Tied at 6 points: Travis Kelce (KC), Hunter Henry (NE)"


# Rams 30, Cowboys 23 on December 20, 2026: five Rams level behind Dak Prescott's 18.
FIVE_LEVEL = [
    (HOME, "Blake Corum 1 Yd Rush (Brandon McManus Kick)"),
    (HOME, "Xavier Smith 5 Yd pass from Matthew Stafford (Brandon McManus Kick)"),
    (HOME, "Kyren Williams 3 Yd Rush (Brandon McManus Kick)"),
    (HOME, "Konata Mumpfield 9 Yd pass from Matthew Stafford (Brandon McManus Kick)"),
    (AWAY, "Dak Prescott 1 Yd Rush (Brandon Aubrey Kick)"),
    (AWAY, "Dak Prescott 2 Yd Rush (Brandon Aubrey Kick)"),
]


@pytest.mark.parametrize("normalize", [nfl_summary, cfb_summary])
def test_each_teams_top_scorers_are_one_line_with_everyone_level_named(normalize):
    """Four of nine answers left one of the five Rams out."""

    points = _points(28, 14, FIVE_LEVEL, normalize=normalize)
    assert points["most"] == "Dak Prescott (NE), 12 points"
    assert points["most_by_team"] == {
        "Kansas City Chiefs": "Tied at 6 points: Blake Corum, Xavier Smith, Kyren Williams, Konata Mumpfield",
        "New England Patriots": "Dak Prescott, 12 points",
    }


def test_a_kicker_level_with_the_scorers_is_named_too():
    plays = [(HOME, "Blake Corum 1 Yd Rush (Brandon McManus Kick)"), (HOME, "Brandon McManus 30 Yd Field Goal")]
    plays += [(HOME, "Kyren Williams 3 Yd Rush (Brandon McManus Kick)"), (HOME, "Xavier Smith 3 Yd Rush (Brandon McManus Kick)")]
    points = _points(24, 0, plays)
    assert points["most_by_team"] == {"Kansas City Chiefs": "Tied at 6 points: Blake Corum, Brandon McManus, Kyren Williams, Xavier Smith"}


@pytest.mark.parametrize("normalize", [nfl_summary, cfb_summary])
def test_a_game_that_is_not_over_says_so_far(normalize):
    def points(completed, home, away, plays):
        summary = _summary(home, away, plays)
        summary["header"]["competitions"][0]["status"] = {"type": {"name": "STATUS_HALFTIME", "completed": completed}}
        return normalize(summary)["player_points"]

    halftime = points(False, 14, 10, MONDAY[:4])
    assert halftime["most"] == "Kenneth Walker III (KC), 12 points so far"
    assert halftime["note"].endswith("The game is not over: these are the points so far.")
    assert points(False, 7, 7, MONDAY[:2])["most"] == "Tied at 6 points so far: Eli Raridon (NE), Kenneth Walker III (KC)"
    assert points(False, 7, 7, MONDAY[:2])["most_by_team"]["New England Patriots"] == "Eli Raridon, 6 points so far"
    assert "so far" not in str(points(True, 20, 23, MONDAY))


def test_a_scorer_named_after_the_fumble_before_him():
    # Texans 40, Cardinals 20 on December 14, 2025: the whole sentence was given as the player's name.
    play = [(HOME, "C.J. Stroud Aborted Snap C.J. Stroud Fumble Woody Marks 1 Yd Fumble Recovery (Ka'imi Fairbairn Kick)")]
    assert _points(7, 0, play, {HOME: ["C.J. Stroud", "Woody Marks"]})["most"] == "Woody Marks (KC), 6 points"
    assert _points(7, 0, play, {HOME: ["C.J. Stroud"]})["players"] == []


def test_a_two_point_conversion_is_for_the_player_who_scores_it():
    points = _points(
        14,
        8,
        [
            (HOME, "Tony Pollard 1 Yd Rush (Cam Ward Run for Two-Point Conversion)"),
            (HOME, "Tony Pollard 3 Yd Rush (Two-Point Pass Conversion Failed)"),
            (AWAY, "Hunter Henry 9 Yd pass from Tommy DeVito (Tommy DeVito Pass to Eli Raridon for Two-Point Conversion)"),
        ],
    )
    assert _table(points) == {"Tony Pollard": 12, "Hunter Henry": 6, "Cam Ward": 2, "Eli Raridon": 2}
    assert points["players"][2]["from"] == "1 two-point conversion"


def test_college_overtime_conversions_are_plays_of_their_own():
    points = _points(2, 0, [(HOME, "Bryce Underwood Pass to Jalen Hoffman for Two-Point Conversion")], normalize=cfb_summary)
    assert _table(points) == {"Jalen Hoffman": 2}


@pytest.mark.parametrize(
    ("text", "scorer"),
    [
        ("Demetrius Knight Jr. 27 Yd Fumble Return (Evan McPherson Kick)", "Demetrius Knight Jr."),
        ("J.J. O'Neal 47 Yd Interception Return (Evan McPherson Kick)", "J.J. O'Neal"),
        ("Aiden Flora 66 Yd Punt Return (Evan McPherson Kick)", "Aiden Flora"),
        ("Joshua Franklin 92 Yd Kickoff Return (Evan McPherson Kick)", "Joshua Franklin"),
        ("Gracen Halton Fumble Recovery in End Zone (Evan McPherson Kick)", "Gracen Halton"),
        ("Kam Franklin 0 Yd Fumble Recovery (Evan McPherson Kick)", "Kam Franklin"),
        ("Kenny Moore II 3 Yd return of blocked punt. (Evan McPherson Kick)", "Kenny Moore II"),
        ("Donte Jackson 54 Yd Return of Blocked Field Goal (Evan McPherson Kick)", "Donte Jackson"),
        ("Jacory Croskey-Merritt -1 Yd Run (Evan McPherson Kick).", "Jacory Croskey-Merritt"),
        ("Brock Purdy complete pass to Mike Evans for 2 yards, lateral to Deebo Samuel for 80 yards (Evan McPherson Kick)", "Deebo Samuel"),
    ],
)
def test_every_kind_of_touchdown_goes_to_the_player_who_scored_it(text, scorer):
    assert _table(_points(7, 0, [(HOME, text)])) == {scorer: 6, "Evan McPherson": 1}


def test_touchdowns_of_different_kinds_are_added_up():
    points = _points(
        18,
        0,
        [
            (HOME, "Rashid Shaheed 12 Yd Run (Justin Tucker PAT failed)"),
            (HOME, "Rashid Shaheed 40 Yd pass from Sam Darnold (Justin Tucker PAT blocked)"),
            (HOME, "Rashid Shaheed 88 Yd Punt Return (Two-Point Run Conversion Failed)"),
        ],
    )
    assert points["most"] == "Rashid Shaheed (KC), 18 points"
    assert points["players"][0]["from"] == "3 touchdowns"


@pytest.mark.parametrize(
    "text",
    [
        "Team Safety",
        "Demetrius Knight Jr. Safety",
        "Daniel Jones Sacked by Will Anderson Jr. For 7 Yd Loss for Safety",
        "Jared Goff Sacked by Za'Darius Smith in the endzone for Safety",
    ],
)
def test_the_points_of_a_safety_stay_with_the_team(text):
    points = _points(5, 0, [(HOME, text), (HOME, "Justin Tucker 27 Yd Field Goal")])
    assert _table(points) == {"Justin Tucker": 3}
    assert "KC's 2 points from a safety are the team's" in points["note"]


def test_a_defensive_conversion_counts_for_the_defender():
    points = _points(6, 2, [(HOME, "Tony Pollard 1 Yd Rush (Justin Tucker PAT blocked)"), (AWAY, "Zyon McCollum Defensive PAT Conversion")])
    assert points["players"][1] == {"player": "Zyon McCollum", "team": "NE", "points": 2, "from": "1 two-point conversion"}


def test_an_initial_is_the_player_of_that_name_in_the_box_score():
    plays = [
        (HOME, "Jahmyr Gibbs 12 Yd Run (Jake Bates Kick)"),
        (HOME, "(No Huddle) J.Gibbs up the middle for 1 yard, TOUCHDOWN. J.Bates extra point is GOOD, Center-H.Hatten, Holder-J.Fox."),
        (AWAY, "D. Hill Jr. run for 7 yds, for a TD (R. Graziano KICK)"),
        (AWAY, "Dy. Raiola pass to M. Hampton for 17 yds, for a TD (R. Graziano KICK)"),
    ]
    players = {HOME: ["Jahmyr Gibbs", "Jake Bates"], AWAY: ["Darrell Hill Jr.", "Marcus Hampton", "Rocco Graziano", "Dylan Raiola"]}
    points = _points(14, 14, plays, players=players, normalize=cfb_summary)
    assert _table(points) == {"Jahmyr Gibbs": 12, "Darrell Hill Jr.": 6, "Marcus Hampton": 6, "Jake Bates": 2, "Rocco Graziano": 2}


@pytest.mark.parametrize(("in_play", "in_box"), [("Deebo Samuel", "Deebo Samuel Sr."), ("Matthew Hibner", "Matt Hibner"), ("TJ Pride", "T.J. Pride"), ("Elliot Arnold", "Elliott Arnold")])
def test_one_player_written_two_ways_is_one_player(in_play, in_box):
    plays = [(HOME, f"{in_play} 12 Yd Run (Jake Bates Kick)"), (HOME, f"{in_box} 80 Yd pass from Brock Purdy (Jake Bates Kick)")]
    assert _table(_points(14, 0, plays, players={HOME: [in_box, "Jake Bates", "Brock Purdy"]})) == {in_box: 12, "Jake Bates": 2}


def test_a_full_name_that_is_not_in_the_box_score_stays_as_it_is():
    # A player whose only catch was the conversion has no row there, and is not the other player of that last name.
    plays = [(HOME, "Tony Pollard 1 Yd Rush (Cam Ward Pass to Marcus Smith for Two-Point Conversion)")]
    assert _table(_points(8, 0, plays, players={HOME: ["Tony Pollard", "Cam Ward", "Jaylin Smith"]})) == {"Tony Pollard": 6, "Marcus Smith": 2}


def test_an_initial_that_fits_two_players_is_not_guessed():
    points = _points(7, 0, [(HOME, "J. Smith run for 7 yds, for a TD (Jake Bates Kick)")], players={HOME: ["Jaylin Smith", "Jordan Smith", "Jake Bates"]})
    assert points["players"] == [] and "most" not in points
    assert "Don't name a top scorer" in points["note"]


@pytest.mark.parametrize(
    ("home", "plays"),
    [
        (14, [(HOME, "Tony Pollard 1 Yd Rush (Justin Tucker Kick)")]),  # a play is missing
        (7, [(HOME, "Something ESPN never wrote before")]),
        (7, [(HOME, "")]),
        (7, []),
    ],
)
def test_points_that_do_not_add_up_name_nobody(home, plays):
    points = _points(home, 0, plays)
    assert points["players"] == [] and "most" not in points
    assert points["note"].startswith("Points by player could not be worked out in full")


def test_no_points_yet():
    assert _points(0, 0, []) == {"players": [], "note": "No points scored yet."}
