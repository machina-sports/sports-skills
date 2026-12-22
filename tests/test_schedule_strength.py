"""get_schedule_strength: every team's remaining schedule, ranked by its opponents' records."""

import pytest

from sports_skills import _schedule_strength, nba, nfl, nhl
from sports_skills.cli import _INT_PARAMS, _REGISTRY

NOW = 1798034400.0  # Dec 23, 2026, 9:00 AM Eastern

BILLS, PATS, JETS, SAINTS, FALCONS = "2", "17", "20", "18", "1"
NAMES = {
    BILLS: ("Buffalo Bills", "BUF"),
    PATS: ("New England Patriots", "NE"),
    JETS: ("New York Jets", "NYJ"),
    SAINTS: ("New Orleans Saints", "NO"),
    FALCONS: ("Atlanta Falcons", "ATL"),
}


def _row(team, wins, losses, division, **extra):
    name, abbreviation = NAMES[team]
    return {
        "team": {"id": team, "name": name, "abbreviation": abbreviation},
        "wins": str(wins),
        "losses": str(losses),
        "division": division,
        **extra,
    }


def _standings(season_type="regular", ties="0"):
    return {
        "season": 2026,
        "season_type": season_type,
        "season_status": "in_progress",
        "groups": [
            {
                "conference": "American Football Conference",
                "entries": [
                    _row(BILLS, 12, 2, "AFC East", ties=ties),
                    _row(PATS, 8, 6, "AFC East", ties="0"),
                    _row(JETS, 3, 11, "AFC East", ties="0"),
                ],
            },
            {
                "conference": "National Football Conference",
                "entries": [
                    _row(SAINTS, 6, 8, "NFC South", ties="0"),
                    _row(FALCONS, 4, 10, "NFC South", ties="0"),
                ],
            },
        ],
    }


def _game(away, home, date="2026-12-27T18:00Z", state="pre", kind=2, status="STATUS_SCHEDULED"):
    return {
        "date": date,
        "season": {"year": 2026, "type": kind},
        "competitions": [
            {
                "date": date,
                "status": {"type": {"state": state, "name": status}},
                "competitors": [
                    {"homeAway": "home", "team": {"id": home}},
                    {"homeAway": "away", "team": {"id": away}},
                ],
            }
        ],
    }


@pytest.fixture
def served(monkeypatch):
    asked = []

    def serve(months, standings=None):
        def request(sport_path, resource, params=None, **_):
            asked.append((sport_path, resource, params["dates"]))
            answer = months.get(params["dates"], [])
            return answer if isinstance(answer, dict) else {"events": answer}

        monkeypatch.setattr(_schedule_strength, "espn_request", request)
        monkeypatch.setattr(_schedule_strength, "_now", lambda: NOW)
        for module in (nfl, nba, nhl):
            monkeypatch.setattr(module, "_get_standings", lambda _request: standings or _standings())
        return asked

    return serve


WEEKS = {
    "202612": [
        _game(PATS, BILLS, state="post"),
        _game(JETS, PATS),
        _game(SAINTS, FALCONS, date="2026-12-31T18:00Z"),
    ],
    "202701": [_game(BILLS, JETS, date="2027-01-03T18:00Z"), _game(FALCONS, PATS, date="2027-01-10T05:00Z")],
}


def _by_team(data):
    return {team["team"]: team for team in data["teams"]}


def test_teams_are_ranked_by_the_combined_record_of_the_opponents_they_still_play(served):
    served(WEEKS)
    data = nfl.get_schedule_strength()["data"]
    assert [(t["rank"], t["team"], t["opponents_record"], t["opponents_win_pct"]) for t in data["teams"]] == [
        (1, "New York Jets", "20-8", 0.714),
        (2, "Atlanta Falcons", "14-14", 0.5),
        (3, "New Orleans Saints", "4-10", 0.286),
        (4, "New England Patriots", "7-21", 0.25),
        (5, "Buffalo Bills", "3-11", 0.214),
    ]


def test_a_team_row_names_its_games_left_and_opponents(served):
    served(WEEKS)
    jets = _by_team(nfl.get_schedule_strength()["data"])["New York Jets"]
    assert jets["record"] == "3-11"
    assert (jets["games_left"], jets["home_games"], jets["away_games"]) == (2, 1, 1)
    assert jets["opponents"] == ["at New England Patriots (8-6)", "vs Buffalo Bills (12-2)"]


def test_the_hardest_and_easiest_are_said_in_words(served):
    served(WEEKS)
    data = nfl.get_schedule_strength()["data"]
    assert data["hardest"] == "New York Jets: remaining opponents are 20-8 combined (.714)"
    assert data["easiest"] == "Buffalo Bills: remaining opponents are 3-11 combined (.214)"


def test_a_tie_names_every_team_in_it(served):
    served({"202612": [_game(BILLS, PATS), _game(JETS, PATS), _game(FALCONS, SAINTS)]})
    data = nfl.get_schedule_strength(conference="AFC")["data"]
    assert [t["rank"] for t in data["teams"]] == [1, 1, 3]
    assert data["hardest"] == (
        "Buffalo Bills and New York Jets, tied: remaining opponents are 8-6 combined (.571)"
    )


@pytest.mark.parametrize(
    "group, teams",
    [
        ("NFC", {"New Orleans Saints", "Atlanta Falcons"}),
        ("national football conference", {"New Orleans Saints", "Atlanta Falcons"}),
        ("AFC East", {"Buffalo Bills", "New England Patriots", "New York Jets"}),
    ],
)
def test_a_group_ranks_only_its_own_teams(served, group, teams):
    served(WEEKS)
    data = nfl.get_schedule_strength(conference=group)["data"]
    assert set(_by_team(data)) == teams
    assert data["teams"][0]["rank"] == 1


def test_an_unknown_group_lists_the_ones_there_are(served):
    served(WEEKS)
    answer = nfl.get_schedule_strength(conference="East")
    assert answer["status"] is False
    assert "AFC East" in answer["message"] and "American Football Conference" in answer["message"]


def test_every_month_is_read_until_one_has_no_regular_season_game(served):
    asked = served({**WEEKS, "202702": [_game(BILLS, SAINTS, date="2027-02-10T00:00Z", kind=3)]})
    data = nfl.get_schedule_strength()["data"]
    assert [month for _, _, month in asked] == ["202612", "202701", "202702"]
    assert sum(t["games_left"] for t in data["teams"]) == 8


def test_an_empty_rest_of_this_month_does_not_end_the_season(served):
    served({"202612": [_game(PATS, BILLS, state="post")], "202701": WEEKS["202701"]})
    assert len(nfl.get_schedule_strength()["data"]["teams"]) == 4


def test_postponed_games_without_a_new_date_are_not_counted(served):
    served({"202612": [_game(BILLS, PATS, status="STATUS_POSTPONED"), _game(JETS, PATS)]})
    assert set(_by_team(nfl.get_schedule_strength()["data"])) == {"New York Jets", "New England Patriots"}


def test_a_failed_month_is_an_error_and_not_a_partial_ranking(served):
    served({"202612": WEEKS["202612"], "202701": {"error": True, "message": "ESPN returned 500"}})
    answer = nfl.get_schedule_strength()
    assert answer["status"] is False
    assert "ESPN returned 500" in answer["message"]


def test_no_games_left_says_so(served):
    served({"202612": [_game(PATS, BILLS, state="post")]})
    data = nfl.get_schedule_strength()["data"]
    assert data["teams"] == []
    assert data["note"] == "No regular-season games are left to rank."


def test_ties_count_as_half_a_win(served):
    served({"202612": [_game(JETS, BILLS)]}, _standings(ties="1"))
    jets = _by_team(nfl.get_schedule_strength()["data"])["New York Jets"]
    assert (jets["opponents_record"], jets["opponents_win_pct"]) == ("12-2-1", 0.833)


def test_nhl_opponents_are_measured_by_points(served):
    standings = _standings()
    for group in standings["groups"]:
        for row in group["entries"]:
            row.pop("ties")
            row["overtime_losses"] = "2"
    served({"202612": [_game(JETS, BILLS)]}, standings)
    jets = _by_team(nhl.get_schedule_strength()["data"])["New York Jets"]
    assert (jets["opponents_record"], jets["opponents_points_pct"]) == ("12-2-2", 0.812)


def test_a_long_schedule_leaves_the_opponents_out(served):
    served({"202612": [_game(JETS, BILLS, date=f"2026-12-{day}T00:00Z") for day in range(24, 31)]})
    jets = _by_team(nba.get_schedule_strength()["data"])["New York Jets"]
    assert jets["games_left"] == 7
    assert "opponents" not in jets


def test_back_to_backs_left_are_counted_by_the_eastern_day(served):
    served(
        {
            "202612": [
                _game(JETS, BILLS, date="2026-12-24T03:30Z"),  # 10:30 PM on the 23rd
                _game(JETS, PATS, date="2026-12-25T00:00Z"),  # 7 PM on the 24th
                _game(JETS, SAINTS, date="2026-12-26T00:00Z"),  # and on the 25th: a second one
                _game(BILLS, PATS, date="2026-12-31T00:00Z"),
            ],
            "202701": [_game(PATS, JETS, date="2027-01-01T00:00Z")],
        }
    )
    data = nba.get_schedule_strength()["data"]
    counts = {team["team"]: team["back_to_backs_left"] for team in data["teams"]}
    assert counts == {
        "New York Jets": 2,
        "New England Patriots": 1,
        "Buffalo Bills": 0,
        "New Orleans Saints": 0,
    }
    assert data["most_back_to_backs"] == "New York Jets: 2"
    assert data["fewest_back_to_backs"] == "Buffalo Bills and New Orleans Saints, tied: 0"


def test_back_to_backs_name_everyone_in_a_tie(served):
    games = [_game(JETS, BILLS, date=f"2026-12-{day}T00:00Z") for day in (28, 29)]
    served({"202612": [*games, _game(SAINTS, FALCONS)]})
    assert nhl.get_schedule_strength()["data"]["most_back_to_backs"] == "Buffalo Bills and New York Jets, tied: 1"


@pytest.mark.parametrize("module", [nba, nhl])
def test_the_first_line_names_back_to_backs(module):
    # An agent reads only the first line when it picks a command.
    assert "back-to-backs left" in module.get_schedule_strength.__doc__.splitlines()[0]


def test_a_football_schedule_has_no_back_to_backs(served):
    served(WEEKS)
    data = nfl.get_schedule_strength()["data"]
    assert "most_back_to_backs" not in data
    assert all("back_to_backs_left" not in team for team in data["teams"])


@pytest.mark.parametrize("sport", ["nfl", "nba", "nhl"])
def test_the_command_line_has_it(sport):
    assert _REGISTRY[sport]["get_schedule_strength"] == {"optional": ["conference"]}


def test_the_conference_is_text_on_the_command_line():
    # "group" is a number for college standings, which made a model send 1 for "AFC".
    assert "conference" not in _INT_PARAMS
