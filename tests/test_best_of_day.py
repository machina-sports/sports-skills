"""A day's scoreboard says who led the day, from every game's own leaders."""

import pytest

from sports_skills import cbb, cfb, nba, nfl, nhl, wnba


def _side(where, abbr, score, leaders):
    """``leaders`` is ``{category: [(player, value), ...]}``, as ESPN lists them: the team's best first."""
    return {
        "homeAway": where,
        "score": str(score),
        "team": {"id": abbr, "displayName": f"Team {abbr}", "abbreviation": abbr},
        "leaders": [
            {"name": name, "leaders": [{"displayValue": str(v), "value": float(v), "athlete": {"displayName": p}} for p, v in best]}
            for name, best in leaders.items()
        ],
    }


def _game(away, home, state="post", featured=()):
    status = {"type": {"state": state, "completed": state == "post", "name": "STATUS_FINAL"}}
    goalies = [
        {"name": role, "athlete": {"displayName": p}, "team": {"id": team}, "statistics": [{"name": "saves", "displayValue": str(n)}]}
        for role, p, team, n in featured
    ]
    return {
        "id": away["team"]["id"] + home["team"]["id"],
        "date": "2026-12-22T00:00Z",
        "status": status,
        "competitions": [{"status": {**status, "featuredAthletes": goalies}, "competitors": [home, away]}],
    }


def _basket(where, abbr, score, points, rebounds, assists):
    # ESPN's own rating line is no category of the day.
    return _side(where, abbr, score, {"points": [points], "rebounds": [rebounds], "assists": [assists], "rating": [points]})


NIGHT = [
    _game(
        _basket("away", "CHI", 122, ("Powell", 40), ("Giddey", 10), ("Giddey", 14)),
        _basket("home", "MIA", 128, ("Giannis", 24), ("Larsson", 10), ("Mitchell", 9)),
    ),
    _game(
        _basket("away", "PHX", 119, ("Booker", 40), ("Ighodaro", 9), ("Booker", 7)),
        _basket("home", "MIN", 113, ("Ball", 39), ("Gobert", 14), ("Ball", 7)),
    ),
    _game(
        _basket("away", "DEN", 126, ("Hachimura", 23), ("Jones", 11), ("Jokic", 12)),
        _basket("home", "LAC", 88, ("Gordon", 13), ("Dick", 11), ("Pickett", 5)),
    ),
]


@pytest.fixture
def board(monkeypatch):
    # Who is level with a hockey leader is read from the NHL: tests/test_nhl_level_teammates.py.
    monkeypatch.setattr("sports_skills.nhl._stats._http_fetch", lambda *a, **k: (None, {"error": True}))

    def show(module, events):
        for path in (f"sports_skills.{module.__name__.rsplit('.', 1)[1]}._connector.espn_request",):
            monkeypatch.setattr(path, lambda *a, **k: {"events": events, "leagues": [], "day": {"date": "2026-12-21"}})
        return module.get_scoreboard(date="2026-12-21")["data"]

    return show


@pytest.mark.parametrize("module", [nba, wnba, cbb])
def test_the_best_of_the_day_is_taken_from_every_game(board, module):
    """"Most assists last night" read some of the box scores: Jokic with 12, when Giddey had 14."""
    best = board(module, NIGHT)["best_of_day"]
    assert best["points"] == [{"player": "Powell", "team": "Team CHI", "value": 40}, {"player": "Booker", "team": "Team PHX", "value": 40}]
    assert best["rebounds"] == [{"player": "Gobert", "team": "Team MIN", "value": 14}]
    assert best["assists"] == [{"player": "Giddey", "team": "Team CHI", "value": 14}]
    assert "rating" not in best
    assert best["games"] == "all 3 games listed, all final"


def test_the_biggest_win_and_the_closest_game_are_worked_out(board):
    """A list of 65 games was read in part: a 68-point win was named the biggest of a day with one by 75."""
    best = board(nba, NIGHT)["best_of_day"]
    assert best["biggest_win"] == [{"game": "Team DEN 126, Team LAC 88", "by": 38}]
    assert best["closest_game"] == [{"game": "Team MIA 128, Team CHI 122", "by": 6}, {"game": "Team PHX 119, Team MIN 113", "by": 6}]


def test_a_day_still_being_played_says_so_and_counts_no_unfinished_win(board):
    live = _game(
        _basket("away", "IND", 60, ("Nesmith", 12), ("Zubac", 9), ("Nembhard", 9)),
        _basket("home", "LAL", 101, ("Doncic", 41), ("Kessler", 20), ("Doncic", 7)),
        state="in",
    )
    waiting = _game(_basket("away", "UTA", 0, ("A", 31), ("B", 12), ("C", 9)), _basket("home", "NYK", 0, ("D", 28), ("E", 11), ("F", 8)), state="pre")
    best = board(nba, [*NIGHT, live, waiting])["best_of_day"]
    assert best["games"] == "so far: 3 of 5 games listed are final, 1 being played, 1 not started"
    assert best["points"] == [{"player": "Doncic", "team": "Team LAL", "value": 41}]
    assert best["biggest_win"][0]["by"] == 38


def test_hockey_adds_goals_and_the_goalies_saves(board):
    night = [
        _game(
            _side("away", "STL", 7, {"goals": [("Buchnevich", 1), ("McMichael", 1)], "assists": [("Buchnevich", 2)], "points": [("Buchnevich", 3)]}),
            _side("home", "FLA", 5, {"goals": [("Tkachuk", 1)], "assists": [("Bennett", 2)], "points": [("Tkachuk", 2)]}),
            featured=[("winningGoalie", "Binnington", "STL", 34), ("losingGoalie", "Markstrom", "FLA", 22), ("firstStar", "McMichael", "STL", 0)],
        ),
        _game(
            _side("away", "CAR", 1, {"goals": [("Jarvis", 1)], "assists": [("Aho", 1)], "points": [("Jarvis", 1)]}),
            _side("home", "VGK", 4, {"goals": [("Marner", 2), ("Stone", 1)], "assists": [("Dowd", 1)], "points": [("Marner", 2)]}),
            featured=[("winningGoalie", "Hill", "VGK", 34), ("firstStar", "Hill", "VGK", 34)],
        ),
    ]
    best = board(nhl, night)["best_of_day"]
    assert best["goals"] == [{"player": "Marner", "team": "Team VGK", "value": 2}]
    assert best["points"] == [{"player": "Buchnevich", "team": "Team STL", "value": 3}]
    assert best["saves"] == [{"player": "Binnington", "team": "Team STL", "value": 34}, {"player": "Hill", "team": "Team VGK", "value": 34}]


def test_level_teammates_can_be_missing_and_the_result_says_so(board):
    """Each team lists one player a category: two teammates had the most rebounds of a day, and one was named."""
    night = [
        _game(
            _side("away", "CAR", 1, {"goals": [("Jarvis", 1)], "assists": [("Aho", 1)], "points": [("Jarvis", 1)]}),
            _side("home", "VGK", 4, {"goals": [("Marner", 2), ("Stone", 1)], "assists": [("Dowd", 1)], "points": [("Marner", 2)]}),
        )
    ]
    assert board(nhl, night)["best_of_day"]["note"] == (
        "Each game lists one player a team for points and assists; a teammate level with that player in that game is not listed."
    )
    assert board(nba, NIGHT)["best_of_day"]["note"] == (
        "Each game lists one player a team for points, rebounds and assists; a teammate level with that player in that game is not listed."
    )


def test_the_note_names_only_the_categories_the_answer_has(board):
    """A 1-0 shootout has no goal scorer: its day was told "Points, rebounds and assists" were cut short."""
    shootout = [
        _game(
            _side("away", "SEA", 0, {}),
            _side("home", "NYI", 1, {}),
            featured=[("winningGoalie", "Sorokin", "NYI", 29), ("losingGoalie", "Daccord", "SEA", 34)],
        )
    ]
    best = board(nhl, shootout)["best_of_day"]
    assert best["saves"] == [{"player": "Daccord", "team": "Team SEA", "value": 34}]
    assert "note" not in best
    goals_only = [_game(_side("away", "CAR", 1, {"goals": [("Jarvis", 1)]}), _side("home", "VGK", 4, {"goals": [("Marner", 2)]}))]
    assert "note" not in board(nhl, goals_only)["best_of_day"]


def test_a_team_playing_twice_in_a_day_can_have_two_leaders(board):
    """An all-star day: two teammates had 4 assists in two games, and both were listed under a note saying one was."""
    day = [
        _game(
            _basket("away", "STR", 40, ("Booker", 12), ("Mobley", 6), ("Booker", 4)),
            _basket("home", "WLD", 35, ("Edwards", 11), ("Wemby", 7), ("Murray", 3)),
        ),
        _game(
            _basket("away", "STR", 38, ("Cunningham", 10), ("Mobley", 5), ("Cunningham", 4)),
            _basket("home", "USA", 36, ("Brown", 9), ("Duren", 6), ("Brunson", 2)),
        ),
    ]
    best = board(nba, day)["best_of_day"]
    assert best["assists"] == [
        {"player": "Booker", "team": "Team STR", "value": 4},
        {"player": "Cunningham", "team": "Team STR", "value": 4},
    ]
    assert best["note"] == (
        "Each game lists one player a team for points, rebounds and assists; "
        "a teammate level with that player in that game is not listed."
    )


def test_one_category_is_named_alone(board):
    """A game being played with one unassisted goal has points but no assists."""
    live = [_game(_side("away", "CAR", 1, {"goals": [("Jarvis", 1)], "points": [("Jarvis", 1)]}), _side("home", "VGK", 0, {}), state="in")]
    assert board(nhl, live)["best_of_day"]["note"] == (
        "Each game lists one player a team for points; a teammate level with that player in that game is not listed."
    )


def _hockey_night(state):
    return [
        _game(
            _side("away", "LAK", 2, {"goals": [("Kopitar", 1)], "assists": [("Kempe", 1)], "points": [("Kopitar", 1)]}),
            _side("home", "CAR", 3, {"goals": [("Aho", 1)], "assists": [("Jarvis", 2)], "points": [("Jarvis", 2)]}),
            featured=[("winningGoalie", "Andersen", "CAR", 25), ("losingGoalie", "Forsberg", "LAK", 31)],
        ),
        _game(
            _side("away", "BOS", 5, {"goals": [("Geekie", 2)], "assists": [("Pastrnak", 2)], "points": [("Geekie", 3)]}),
            _side("home", "TBL", 6, {"goals": [("Point", 1)], "assists": [("Kucherov", 3)], "points": [("Kucherov", 4)]}),
            state=state,
            featured=[("winningGoalie", "Vasilevskiy", "TBL", 20), ("losingGoalie", "Swayman", "BOS", 41)] if state == "post" else (),
        ),
    ]


def test_saves_while_a_game_is_played_say_they_count_finished_games(board):
    """Goalies are named only once a game ends: 31 saves were called the day's most while one being played had 41."""
    best = board(nhl, _hockey_night("in"))["best_of_day"]
    assert best["games"] == "so far: 1 of 2 games listed are final, 1 being played, 0 not started"
    assert best["saves"] == [{"player": "Forsberg", "team": "Team LAK", "value": 31}]
    assert best["points"] == [{"player": "Kucherov", "team": "Team TBL", "value": 4}]
    assert best["note"] == (
        "Each game lists one player a team for points and assists; a teammate level with that player in that game is not listed. "
        "Saves count finished games only."
    )
    final = board(nhl, _hockey_night("post"))["best_of_day"]
    assert final["saves"] == [{"player": "Swayman", "team": "Team BOS", "value": 41}]
    assert "Saves" not in final["note"]


def test_a_college_day_says_which_day_it_is(board, monkeypatch):
    """"The closest game yesterday" was answered from tonight's games: the list did not say which day it was."""
    assert board(cbb, NIGHT)["day"] == "2026-12-21"
    monkeypatch.setattr("sports_skills.cbb._connector.espn_request", lambda *a, **k: {"events": NIGHT, "leagues": []})
    assert cbb.get_scoreboard(date="2026-12-20")["data"]["day"] == "2026-12-20"
    # Without a date the page gives the end of its day in New York, which is the next day in UTC.
    page = {"events": NIGHT, "leagues": [], "eventsDate": {"date": "2026-12-23T04:59Z"}}
    monkeypatch.setattr("sports_skills.cbb._connector.espn_request", lambda *a, **k: page)
    assert cbb.get_scoreboard()["data"]["day"] == "2026-12-22"


def test_a_long_tie_is_cut_and_counted(board):
    night = [
        _game(_side("away", f"A{i}", 1, {"goals": [(f"Away {i}", 1)]}), _side("home", f"H{i}", 0, {"goals": []})) for i in range(9)
    ]
    goals = board(nhl, night)["best_of_day"]["goals"]
    assert [row.get("player") for row in goals[:6]] == [f"Away {i}" for i in range(6)]
    assert goals[6:] == [{"others_level": 3}]


def test_a_number_that_cannot_be_read_never_costs_the_scoreboard(board):
    odd = _game(
        _side("away", "CAR", "-", {"goals": [("Jarvis", 1)]}),
        _side("home", "VGK", 4, {"goals": [("Marner", 2)]}),
        featured=[("winningGoalie", "Hill", "VGK", "--"), ("losingGoalie", "Bussi", "CAR", 21)],
    )
    odd["competitions"][0]["competitors"][0]["leaders"][0]["leaders"][0]["value"] = None
    data = board(nhl, [odd])
    assert data["count"] == 1
    best = data["best_of_day"]
    assert best["saves"] == [{"player": "Bussi", "team": "Team CAR", "value": 21}]
    assert "biggest_win" not in best


def test_a_postponed_game_and_a_cut_list_are_not_the_whole_day(board, monkeypatch):
    off = _game(_basket("away", "UTA", 0, ("A", 31), ("B", 12), ("C", 9)), _basket("home", "NYK", 0, ("D", 28), ("E", 11), ("F", 8)))
    off["competitions"][0]["status"]["type"]["completed"] = off["status"]["type"]["completed"] = False
    assert board(nba, [*NIGHT, off])["best_of_day"]["games"] == "all 3 games listed, all final"
    board(cbb, NIGHT)
    # Callers ask for up to 200 games: a list shorter than its limit is whole.
    assert "best_of_day" in cbb.get_scoreboard(date="2026-12-21", limit=200)["data"]
    assert "best_of_day" not in cbb.get_scoreboard(date="2026-12-21", limit=3)["data"]


def test_a_day_with_no_game_begun_has_no_best(board):
    waiting = _game(_basket("away", "UTA", 0, ("A", 31), ("B", 12), ("C", 9)), _basket("home", "NYK", 0, ("D", 28), ("E", 11), ("F", 8)), state="pre")
    assert "best_of_day" not in board(nba, [waiting])
    assert "best_of_day" not in board(nba, [])


@pytest.mark.parametrize("module", [nfl, cfb])
def test_a_football_day_says_which_day_it_is_even_without_a_game(monkeypatch, module):
    """"Who scored the most points in the NFL last night?" read the empty list of the day after: "No NFL games"."""
    name = module.__name__.rsplit(".", 1)[1]
    monkeypatch.setattr(f"sports_skills.{name}._connector.espn_request", lambda *a, **k: {"events": [], "leagues": []})
    assert module.get_scoreboard(date="2026-12-22")["data"]["day"] == "2026-12-22"
    # Without a date the list is a week, not a day.
    assert "day" not in module.get_scoreboard()["data"]
