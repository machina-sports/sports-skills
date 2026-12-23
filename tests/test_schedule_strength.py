"""get_schedule_strength: every team's remaining schedule, ranked by its opponents' records."""

import json
from copy import deepcopy
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from sports_skills import _espn_base, _schedule_strength, nba, nfl, nhl
from sports_skills.cli import _INT_PARAMS, _REGISTRY

NOW = 1798034400.0  # Dec 23, 2026, 9:00 AM Eastern
FIXTURES = Path(__file__).parent / "fixtures"
CONFERENCES = json.loads((FIXTURES / "nfl_standings_2025.json").read_text())
DIVISIONS = json.loads((FIXTURES / "nfl_standings_level3_2025.json").read_text())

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


def _game(away, home, date="2026-12-27T18:00Z", state="pre", kind=2, status=None):
    status = status or {"pre": "STATUS_SCHEDULED", "in": "STATUS_IN_PROGRESS", "post": "STATUS_FINAL"}[state]
    details = {"state": state, "name": status, "completed": status == "STATUS_FINAL"}
    return {
        "id": f"{away}-{home}-{date}",
        "status": {"type": details.copy()},
        "date": date,
        "season": {"year": 2026, "type": kind},
        "competitions": [
            {
                "type": {"id": "1", "abbreviation": "STD"},
                "date": date,
                "status": {"type": details.copy()},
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
            assert params["limit"] == 500
            asked.append((sport_path, resource, params["dates"]))
            answer = months.get(params["dates"], [])
            if isinstance(answer, tuple):
                answer = list(answer)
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
    assert "No confirmed regular-season games" in data["note"]
    assert "later months were assumed empty" in data["note"]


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
    assert data["most_back_to_backs"] == "New York Jets: 2; next New England Patriots: 1"
    assert data["fewest_back_to_backs"] == "Buffalo Bills and New Orleans Saints, tied: 0; next New England Patriots: 1"


def test_back_to_backs_name_everyone_in_a_tie(served):
    games = [_game(JETS, BILLS, date=f"2026-12-{day}T00:00Z") for day in (28, 29)]
    served({"202612": [*games, _game(SAINTS, FALCONS)]})
    data = nhl.get_schedule_strength()["data"]
    assert data["most_back_to_backs"] == "Buffalo Bills and New York Jets, tied: 1; next Atlanta Falcons and New Orleans Saints, tied: 0"


def test_back_to_backs_name_no_one_after_a_tie_of_all(served):
    served({"202612": [_game(JETS, BILLS)]})
    assert nba.get_schedule_strength()["data"]["most_back_to_backs"] == "Buffalo Bills and New York Jets, tied: 0"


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


@pytest.mark.parametrize("league", [
    {"calendar": ["2026-12-27T07:00Z", "2027-02-10T07:00Z"]},
    {"calendar": [{"label": "Preseason", "endDate": "2026-12-01T07:59Z"},
                  {"label": "Regular Season", "endDate": "2027-02-10T07:59Z"},
                  {"label": "Postseason", "endDate": "2027-03-10T07:59Z"}]},
    {"season": {"endDate": "2027-02-10T07:59Z"}},
    {"seasons": [{"type": 2, "endDate": "2027-03-01T02:00Z"}], "calendar": ["2027-06-20T07:00Z"]},
    {"calendar": [{"type": {"id": "2"}, "endDate": "2027-03-01T02:00Z"}]},
    {"calendar": [{"value": "2", "endDate": "2027-02-28T02:00Z"}]},
])
def test_calendar_bridges_an_empty_month(served, league):
    calls = served({
        "202612": {"leagues": [league], "events": [_game(BILLS, JETS)]},
        "202702": [_game(BILLS, JETS, "2027-02-09T22:00Z")],
    })
    data = nba.get_schedule_strength()["data"]
    assert [month for _, _, month in calls] == ["202612", "202701", "202702"]
    assert data["complete"] and data["teams"][0]["games_left"] == 2


def test_bounded_scan_discloses_its_limit(served):
    months = ["202612", *(f"2027{month:02d}" for month in range(1, 10))]
    calls = served({month: [dict(_game(JETS, PATS), id=month)] for month in months})
    data = nba.get_schedule_strength()["data"]
    assert len(calls) == 9 and calls[-1][-1] == "202708"
    assert not data["complete"] and "scan limit" in data["note"]


def test_published_end_beyond_twelve_months_reports_the_limit(served):
    calls = served({"202612": {"leagues": [{"calendar": ["2028-01-31"]}], "events": []}})
    result = nfl.get_schedule_strength()
    assert len(calls) == 12 and calls[-1][-1] == "202711"
    assert not result["status"] and "202711: reached the scan limit" in result["message"]


@pytest.mark.parametrize("league", [
    {"calendar": ["2026-06-30"]},
    {"season": {"year": 2025, "endDate": "2026-12-31"}},
])
def test_unusable_calendar_cannot_confirm_an_empty_schedule(served, league):
    calls = served({"202612": {"leagues": [league], "events": []}})
    result = nba.get_schedule_strength()
    assert [month for _, _, month in calls] == ["202612", "202701"]
    assert not result["data"]["complete"] and "later months were assumed empty" in result["message"]


@pytest.mark.parametrize("marker", [
    {"events": None}, {"events": {}}, {"hasMore": True}, {"partial": True}, {"truncated": True},
    {"pageCount": 2}, {"warnings": ["missing"]}, {"totalCount": 2}, {"coverage": {"completeness": "partial"}},
])
def test_incomplete_month_cannot_be_ranked(served, marker):
    served({"202612": {"events": [_game(BILLS, PATS)], **marker}})
    answer = nfl.get_schedule_strength()
    assert not answer["status"] and "202612" in answer["message"]


@pytest.mark.parametrize("count", [499, 500])
def test_limit_is_exclusive(served, count):
    served({"202612": {"events": [dict(_game(BILLS, PATS), id=str(i)) for i in range(count)],
                       "leagues": [{"calendar": ["2026-12-31"]}]}})
    answer = nfl.get_schedule_strength()
    assert answer["status"] is (count < 500)
    if count < 500:
        assert answer["data"]["teams"][0]["games_left"] == count
    else:
        assert "202612" in answer["message"]


@pytest.mark.parametrize("month", ["202612", "202701"])
def test_duplicate_is_counted_once_and_named(served, month):
    months = {"202612": [_game(BILLS, PATS)]}
    months.setdefault(month, []).append(_game(BILLS, PATS))
    served(months)
    data = nfl.get_schedule_strength()["data"]
    assert data["teams"][0]["games_left"] == 1
    assert not data["complete"] and month in data["warnings"][0] and "duplicate" in data["warnings"][0]


@pytest.mark.parametrize("event", [
    None, {}, _game("999", PATS), _game(BILLS, "999"), _game(BILLS, PATS, "TBD"),
    _game(BILLS, BILLS), dict(_game(BILLS, PATS), date=None),
    dict(_game(BILLS, PATS), date="2026-12-27T19:00Z"),
    dict(_game(BILLS, PATS), status={"type": {"state": "pre", "name": "STATUS_SCHEDULED", "completed": True}}),
    dict(_game(BILLS, PATS), season={"year": 2027, "type": 2}),
    dict(_game(BILLS, PATS), status={"type": {"state": "post", "name": "STATUS_FINAL"}}),
    dict(_game(BILLS, PATS), status={"type": {"state": "in", "name": "STATUS_SCHEDULED"}}),
    dict(_game(BILLS, PATS), status=None), _game(BILLS, PATS, status="STATUS_TBD"),
])
def test_uncertain_game_named_not_counted(served, event):
    served({"202612": [event, _game(JETS, PATS)]})
    answer = nba.get_schedule_strength()
    data = answer["data"]
    assert not data["complete"] and "Incomplete" in answer["message"]
    assert "202612" in data["warnings"][0]
    assert ((event or {}).get("id") or "row 1") in data["warnings"][0]
    assert sum(t["games_left"] for t in data["teams"]) == 2


@pytest.mark.parametrize("changes", [{"state": "in"}, {"status": "STATUS_CANCELED"},
                                     {"status": "STATUS_CANCELLED"}, {"kind": 1}, {"kind": 3},
                                     {"kind": 4}, {"kind": 5}])
def test_only_scheduled_regular_games_count(served, changes):
    served({"202612": _december(_game(BILLS, PATS, **changes))})
    result = nfl.get_schedule_strength()
    assert result["status"] and result["data"]["complete"] and not result["data"]["teams"]
    assert not result["message"] and not result["data"].get("warnings")


def _december(*events):
    return {"leagues": [{"calendar": ["2026-12-31"]}], "events": list(events)}


@pytest.mark.parametrize("status", ["STATUS_SCHEDULED", "STATUS_DELAYED", "STATUS_RAIN_DELAY"])
def test_pre_status_outweighs_a_listed_start_that_has_passed(served, status):
    game = _game(BILLS, PATS, "2026-12-23T13:59Z", status=status)
    served({"202612": _december(game)})
    result = nfl.get_schedule_strength()
    assert result["status"] and result["data"]["complete"] and result["data"]["count"] == 2


def test_unconfirmed_time_explained_once_for_back_to_backs(served):
    games = [_game(BILLS, PATS, f"2026-12-{day}T05:00Z") for day in (27, 28)]
    for game in games:
        game["competitions"][0]["timeValid"] = False
    served({"202612": _december(*games)})
    data = nba.get_schedule_strength()["data"]
    assert data["note"].count("times are unconfirmed") == 1
    assert data["teams"][0]["games_left"] == 2 and data["complete"]


def test_past_postponements_do_not_establish_whether_a_makeup_is_scheduled(served):
    games = [
        _game(BILLS, home, "2026-12-10T18:00Z", state=state, status="STATUS_POSTPONED")
        for home, state in [(PATS, "pre"), (JETS, "post")]
    ]
    served({"202612": _december(*games, _game(PATS, JETS))})
    result = nfl.get_schedule_strength()
    assert result["status"] and result["data"]["count"] == 2 and result["data"]["complete"]
    assert not result["message"] and "2 postponed games; makeup dates count once listed." in result["data"]["note"]


@pytest.mark.parametrize("only", [True, False])
def test_future_postponements_warn_once_even_without_any_confirmed_games(served, only):
    games = [_game(BILLS, PATS, status="STATUS_POSTPONED")]
    if not only:
        games.extend([_game(JETS, PATS, state="post", status="STATUS_POSTPONED"), _game(SAINTS, FALCONS)])
    served({"202612": _december(*games)})
    result = nfl.get_schedule_strength()
    data = result["data"]
    assert result["status"] is not only and not data["complete"]
    assert data["count"] == (0 if only else 2)
    count = "1 postponed game" if only else "2 postponed games"
    assert data["warnings"] == [f"{count} with a future start excluded from games left."]


@pytest.mark.parametrize("date", ["2026-12-23T14:00Z", "2026-12-23T13:59Z"])
def test_postponement_at_or_just_before_now_is_not_future(served, date):
    original = _game(BILLS, PATS, date, status="STATUS_POSTPONED")
    served({"202612": _december(original, _game(JETS, PATS))})
    answer = nfl.get_schedule_strength()
    assert answer["status"] and answer["data"]["complete"] and not answer["message"]


def test_postponement_requires_a_date(served):
    bad = _game(BILLS, PATS, "TBD", status="STATUS_POSTPONED")
    served({"202612": _december(bad)})
    answer = nfl.get_schedule_strength()
    assert not answer["status"] and "start time" in answer["message"]


def test_past_postponement_does_not_make_a_corrupt_schedule_usable(served):
    past = _game(BILLS, PATS, "2026-12-10T18:00Z", status="STATUS_POSTPONED")
    served({"202612": _december(past, None)})
    result = nfl.get_schedule_strength()
    assert not result["status"] and not result["data"]["complete"] and "row 2" in result["message"]


@pytest.mark.parametrize("kind", [{"id": "39"}, {"abbreviation": "CC"}])
def test_either_competition_identifier_can_exclude_a_cup_final(served, kind):
    game = _game(BILLS, PATS)
    game["competitions"][0]["type"] = kind
    served({"202612": _december(game)})
    result = nba.get_schedule_strength()
    assert result["status"] and not result["data"]["teams"] and result["data"]["complete"]


def test_missing_competition_type_is_not_an_exhibition(served):
    game = _game(BILLS, PATS)
    del game["competitions"][0]["type"]
    served({"202612": _december(game)})
    result = nba.get_schedule_strength()
    assert not result["status"] and "1 issue)" in result["message"] and "missing competition type" in result["message"]


@pytest.mark.parametrize("status", ["STATUS_CANCELED", "STATUS_POSTPONED"])
def test_competition_status_alone_can_rule_out_a_game(served, status):
    game = _game(BILLS, PATS, "2026-12-10T18:00Z")
    game["competitions"][0]["status"]["type"]["name"] = status
    served({"202612": _december(game)})
    result = nfl.get_schedule_strength()
    assert result["status"] and result["data"]["complete"] and not result["data"]["teams"]
    assert ("1 postponed game;" in result["data"]["note"]) == (status == "STATUS_POSTPONED")


def test_unconfirmed_times_apply_only_to_teams_in_the_result(served):
    other = _game(SAINTS, FALCONS)
    other["competitions"][0]["timeValid"] = False
    served({"202612": _december(_game(BILLS, PATS), other)})
    assert "times are unconfirmed" not in nba.get_schedule_strength(conference="AFC")["data"]["note"]


@pytest.mark.parametrize("state, name", [
    ("post", "STATUS_SUSPENDED"), ("post", "STATUS_SCHEDULED"), ("post", "STATUS_DELAYED"), ("post", "STATUS_TBD"),
    ("in", "STATUS_SUSPENDED"), ("in", "STATUS_FINAL"), ("in", "STATUS_SCHEDULED"), ("in", "STATUS_TBD"),
    ("in", "STATUS_CANCELED"), ("in", "STATUS_CANCELLED"), ("in", "unknown"), ("in", "STATUS_UNKNOWN"),
    ("in", "STATUS_"), ("in", "   "),
])
def test_matching_unfinished_statuses_still_warn(served, state, name):
    bad = _game(BILLS, PATS, state=state, status=name)
    served({"202612": _december(bad, _game(JETS, PATS))})
    answer = nfl.get_schedule_strength()
    data = answer["data"]
    assert answer["status"] and not data["complete"]
    assert len(data["warnings"]) == 1 and bad["id"] in data["warnings"][0]
    assert set(_by_team(data)) == {"New York Jets", "New England Patriots"}


@pytest.mark.parametrize("status, completed", [
    ("STATUS_FINAL", True), ("STATUS_FINAL", False), ("STATUS_TBD", True),
    ("STATUS_FULL_TIME", False), ("STATUS_FINAL_AET", False), ("STATUS_FINAL_PEN", False),
])
@pytest.mark.parametrize("postponed_side", ["event", "competition"])
def test_postponed_final_conflict_is_not_a_tombstone(served, postponed_side, status, completed):
    game = _game(BILLS, PATS, state="post")
    item, other = game, game["competitions"][0]
    if postponed_side == "competition":
        item, other = other, item
    item["status"]["type"].update(name="STATUS_POSTPONED", completed=False)
    other["status"]["type"].update(name=status, completed=completed)
    served({"202612": _december(game)})
    answer = nfl.get_schedule_strength()
    assert not answer["status"] and "conflicting" in answer["message"]
    assert len(answer["data"]["warnings"]) == 1


@pytest.mark.parametrize("name, completed", [
    ("STATUS_SCHEDULED", True), ("STATUS_SUSPENDED", True), ("STATUS_DELAYED", True), ("STATUS_TBD", True),
    ("STATUS_FINAL", 1), ("STATUS_FINAL", "false"),
])
def test_post_requires_a_closed_name_and_boolean_completion(served, name, completed):
    game = _game(BILLS, PATS, state="post", status=name)
    for item in (game, game["competitions"][0]):
        item["status"]["type"]["completed"] = completed
    served({"202612": _december(game)})
    answer = nfl.get_schedule_strength()
    assert not answer["status"] and not answer["data"]["complete"]
    assert len(answer["data"]["warnings"]) == 1 and game["id"] in answer["message"]


@pytest.mark.parametrize("name", ["STATUS_FULL_TIME", "STATUS_FINAL_AET", "STATUS_FINAL_PEN"])
def test_closed_aliases_are_final(served, name):
    game = _game(BILLS, PATS, state="post")
    for item in (game, game["competitions"][0]):
        item["status"]["type"]["name"] = name
    served({"202612": _december(game)})
    result = nfl.get_schedule_strength()
    assert result["status"] and result["data"]["complete"] and not result["data"]["teams"]


def test_final_event_cannot_hide_an_unplayed_competition(served):
    game = _game(BILLS, PATS, state="post")
    game["competitions"][0]["status"] = _game(BILLS, PATS)["status"]
    served({"202612": _december(game)})
    result = nfl.get_schedule_strength()
    assert not result["status"] and not result["data"]["complete"] and game["id"] in result["message"]


@pytest.mark.parametrize("fault", ["missing", "nontext", "date", "mismatch", "teams", "duplicate", "unknown_team"])
def test_live_stub_does_not_make_a_schedule_usable(served, fault):
    game = _game(BILLS, PATS, state="in")
    comp = game["competitions"][0]
    if fault == "missing":
        for item in (game, comp):
            del item["status"]["type"]["name"]
    elif fault == "nontext":
        comp["status"]["type"]["name"] = ["STATUS_IN_PROGRESS"]
    elif fault == "date":
        game["date"] = comp["date"] = "TBD"
    elif fault == "mismatch":
        comp["date"] = "2026-12-22T18:00Z"
    elif fault == "teams":
        comp["competitors"] = []
    else:
        comp["competitors"][0]["team"]["id"] = BILLS if fault == "duplicate" else "999"
    served({"202612": _december(game)})
    result = nfl.get_schedule_strength()
    assert not result["status"] and not result["data"]["complete"] and game["id"] in result["message"]


@pytest.mark.parametrize("name", [
    "STATUS_HALFTIME", "STATUS_END_PERIOD", "STATUS_FIRST_HALF", "STATUS_SECOND_HALF", "STATUS_DELAYED",
    "STATUS_RAIN_DELAY", "STATUS_OVERTIME", "STATUS_IN_PROGRESS",
    "STATUS_END_OF_REGULATION", "STATUS_SHOOTOUT", "STATUS_NEW_PHASE",
])
def test_live_intervals_are_played_not_incomplete(served, name):
    served({"202612": _december(_game(BILLS, PATS, state="in", status=name))})
    result = nfl.get_schedule_strength()
    assert result["status"] and result["data"]["complete"] and not result["data"]["teams"]


@pytest.mark.parametrize("name, completed", [
    ("STATUS_FINAL", False), ("STATUS_SUSPENDED", False), ("STATUS_IN_PROGRESS", True), ("STATUS_POSTPONED", False),
])
def test_one_conflicting_status_cannot_be_hidden_by_live_state(served, name, completed):
    game = _game(BILLS, PATS, state="in")
    game["competitions"][0]["status"]["type"].update(name=name, completed=completed)
    served({"202612": _december(game)})
    answer = nfl.get_schedule_strength()
    assert not answer["status"] and not answer["data"]["complete"] and len(answer["data"]["warnings"]) == 1


@pytest.mark.parametrize("live_side", ["event", "competition"])
def test_cancellation_cannot_hide_live_play_on_the_other_level(served, live_side):
    game = _game(BILLS, PATS, status="STATUS_CANCELED")
    live = game if live_side == "event" else game["competitions"][0]
    live["status"]["type"].update(state="in", name="STATUS_IN_PROGRESS")
    served({"202612": _december(game, _game(JETS, PATS))})
    answer = nfl.get_schedule_strength()
    assert answer["status"] and not answer["data"]["complete"]
    assert "conflicting canceled and live status" in answer["data"]["warnings"][0]


def test_a_finished_makeup_and_original_postponement_leave_a_complete_empty_schedule(served):
    original = _game(BILLS, PATS, "2026-12-10T19:00Z", state="post", status="STATUS_POSTPONED")
    makeup = _game(BILLS, PATS, "2026-12-20T19:00Z", state="post")
    served({"202612": _december(original, makeup, _game(JETS, SAINTS, state="post"))})
    answer = nfl.get_schedule_strength()
    assert answer["status"] and answer["data"]["complete"] and not answer["data"]["teams"]
    assert "1 postponed game;" in answer["data"]["note"] and not answer["message"]


@pytest.mark.parametrize("state", ["in", "post", "pre"])
def test_valid_game_outside_filter_keeps_empty_result_usable_with_warning(served, state):
    served({"202612": _december(_game(BILLS, PATS, state=state), None)})
    answer = nfl.get_schedule_strength(conference="NFC")
    assert answer["status"] and not answer["data"]["teams"] and not answer["data"]["complete"]
    assert "row 2" in answer["message"]


@pytest.mark.parametrize("kind", [
    {"id": "1", "abbreviation": None}, {"id": "1", "abbreviation": ""}, {"id": "1"},
    {"id": None, "abbreviation": "STD"}, {"id": "", "abbreviation": "STD"}, {"abbreviation": "STD"},
])
def test_one_standard_competition_identifier_is_enough(served, kind):
    game = _game(BILLS, PATS)
    game["competitions"][0]["type"] = kind
    game["competitions"][0]["timeValid"] = None
    served({"202612": _december(game)})
    data = nba.get_schedule_strength()["data"]
    assert data["complete"] and data["count"] == 2 and "times are unconfirmed" not in data["note"]


def test_every_game_unusable_reports_failure_and_bounds_the_message(served):
    served({"202612": _december(*(dict(_game("999", PATS), id=f"bad{i}") for i in range(7)))})
    result = nfl.get_schedule_strength()
    assert not result["status"] and not result["data"]["teams"]
    assert "7 issues" in result["message"] and "bad2" in result["message"] and "bad3" not in result["message"]
    assert len(result["data"]["warnings"]) == 7 and "bad6" in result["data"]["warnings"][-1]


@pytest.mark.parametrize("key", ["  ", True, [], {}])
def test_unusable_id_names_the_row(served, key):
    served({"202612": _december(dict(_game(BILLS, PATS), id=key))})
    result = nfl.get_schedule_strength()
    assert not result["status"] and "row 1" in result["message"] and "event ID" in result["message"]


@pytest.mark.parametrize("league", [
    {"season": {"endDate": "2027-07-01T06:59Z"}},
    {"calendar": ["2026-09-28T07:00Z", "2027-06-17T07:00Z"]},
])
def test_long_published_calendar_does_not_trigger_unknown_end_limit(served, monkeypatch, league):
    calls = served({"202609": {"events": [], "leagues": [league]}})
    monkeypatch.setattr(_schedule_strength, "_now", lambda: 1790690000.0)
    result = nhl.get_schedule_strength()
    assert result["status"] and result["data"]["complete"] and not result["message"]
    assert calls[-1][-1] == ("202707" if "season" in league else "202706")


@pytest.mark.parametrize("wins", ["-", "1000"])
def test_invalid_record_names_team_and_game(served, wins):
    standings = _standings()
    standings["groups"][0]["entries"][0]["wins"] = wins
    game = _game(BILLS, PATS)
    served({"202612": [game]}, standings)
    data = nfl.get_schedule_strength()["data"]
    assert not data["complete"] and not data["teams"]
    assert "Buffalo Bills" in data["note"] and game["id"] in data["note"]


def test_neutral_site_counts_for_neither_side_and_eastern_dates_are_adjacent(served):
    games = [_game(BILLS, PATS, start) for start in ("2026-12-23T18:00Z", "2026-12-25T03:00Z")]
    games[0]["competitions"][0]["neutralSite"] = True
    games[1]["competitions"][0]["neutralSite"] = "false"
    served({"202612": games})
    for row in nba.get_schedule_strength()["data"]["teams"]:
        assert row["back_to_backs_left"] == 1
        assert row["neutral_games"] == row["home_games"] + row["away_games"] == 1
        assert row["opponents"][0].startswith("neutral ")


def test_six_opponents_and_east_alias(served):
    standings = _standings()
    standings["groups"][0]["conference"] = "Eastern Conference"
    served({"202612": [_game(JETS, BILLS, f"2026-12-{day}T23:00Z") for day in range(24, 30)]}, standings)
    data = nba.get_schedule_strength(conference="east")["data"]
    assert len(data["teams"][0]["opponents"]) == 6


@pytest.mark.parametrize("mixed", [False, True])
def test_no_record_has_no_percentage_or_rank(served, mixed):
    standings = _standings()
    for row in standings["groups"][0]["entries"]:
        row.update(wins="0", losses="0")
    served({"202612": [_game(BILLS, PATS)] + ([_game(JETS, SAINTS)] if mixed else [])}, standings)
    data = nfl.get_schedule_strength()["data"]
    for row in data["teams"]:
        if row["abbreviation"] == "NYJ":
            assert row["rank"] == 1 and row["opponents_win_pct"] == 0.429
        else:
            assert row["rank"] is row["opponents_win_pct"] is None
    if mixed:
        assert data["hardest"] == data["easiest"] and data["hardest"].startswith("New York Jets:")
    else:
        assert "No games have been played" in data["hardest"] == data["easiest"]


@pytest.mark.parametrize("records, ranks", [([(40, 41), (39, 40)], [1, 2]), ([(4, 4), (5, 5)], [1, 1])])
def test_ties_use_exact_ratios_not_display_precision(served, records, ranks):
    standings = _standings()
    for row, (wins, losses) in zip(standings["groups"][0]["entries"], records):
        row.update(wins=str(wins), losses=str(losses))
    served({"202612": [_game(BILLS, FALCONS), _game(PATS, SAINTS)]}, standings)
    data = nba.get_schedule_strength(conference="NFC")["data"]
    assert [r["rank"] for r in data["teams"]] == ranks
    if ranks == [1, 1]:
        assert data["hardest"] == "Atlanta Falcons and New Orleans Saints, tied: remaining opponents' combined record is worth .500"
    else:
        assert [r["opponents_win_pct"] for r in data["teams"]] == [0.494, 0.494]
        assert data["hardest"].startswith("Atlanta Falcons:") and data["easiest"].startswith("New Orleans Saints:")


@pytest.mark.parametrize("group", [False, 0, {}, [], " ", 10**5000], ids=["false", "zero", "dict", "list", "blank", "huge"])
def test_bad_group_is_rejected_before_lookup(served, group):
    calls = served(WEEKS)
    answer = nfl.get_schedule_strength(conference=group)
    assert not answer["status"] and "non-empty" in answer["message"] and not calls


def test_standings_error_is_preserved(served):
    calls = served(WEEKS, {"error": True, "message": "standings offline"})
    answer = nfl.get_schedule_strength()
    assert not answer["status"] and answer["message"] == "standings offline" and not calls


def test_other_scoreboard_calls_still_cache(monkeypatch):
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        return b'{"events":[]}', None

    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    for _ in range(2):
        assert _espn_base.espn_request("football/nfl", "scoreboard", {"dates": "20261225"}) == {"events": []}
    assert len(calls) == 1


@pytest.mark.parametrize("case", ["fallback", "division", "corrupt"])
def test_real_standings_and_scoreboard_cache(monkeypatch, case):
    months = []

    def fetch(url, **kwargs):
        query = parse_qs(urlparse(url).query)
        if "standings" in url:
            if "level" in query and case == "division":
                return None, {"error": True, "message": "HTTP 503", "status_code": 503}
            page = deepcopy(DIVISIONS if "level" in query else CONFERENCES)
            year = int(query.get("season", ["2026"])[0])
            for child in page["children"]:
                if "standings" not in child:
                    continue
                table = child["standings"]
                table.update(season=year, seasonType=2)
                for entry in table["entries"]:
                    for stat in entry["stats"]:
                        if stat["name"] in ("wins", "losses"):
                            if case == "fallback" and year == 2026:
                                stat.update(displayValue="0")
                            stat.update(value=int(stat["displayValue"]))
        else:
            months.append(query["dates"][0])
            page = {"events": [_game(BILLS, PATS)], "leagues": [{"calendar": ["2026-12-31"]}]}
            if case == "corrupt" and len(months) == 1:
                page = {"unexpected": True}
        return json.dumps(page).encode(), None

    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    for module in (_espn_base, _schedule_strength):
        monkeypatch.setattr(module, "_now", lambda: NOW)
    first = nfl.get_schedule_strength(conference="AFC East")
    assert not first["status"]
    if case == "fallback":
        data = first["data"]
        assert (data["season"], data["defaulted_from"]) == (2025, 2026)
        assert "2026" in data["note"] and "last season" in first["message"] and not months
    elif case == "division":
        assert "Division standings unavailable" in first["message"] and not months
    else:
        assert "202612" in first["message"]
        assert nfl.get_schedule_strength()["data"]["count"] == 2
        assert months == ["202612", "202612"]


# ESPN site scoreboard?dates=YYYYMM&limit=500, read December 22, 2026. Keep the calendar
# bounds (all phases for NFL) and one event per season, competition, status and time-validity
# combination. The last two columns name the teams with one game in the scheduled and
# recorded snapshots. The Cup finalists participate in the standings but not in this count.
REPLAYS = [
    (nba, "202602", "202606", ["2", "15"], []),
    (nba, "202604", "202606", ["27", "20"], []),
    (nba, "202612", "202704", ["5", "11", "27", "28"], ["27", "28"]),
    (nhl, "202502", "202506", ["26", "4"], []),
    (nhl, "202702", "202704", ["26", "12"], ["26", "12"]),
    (nfl, "202701", "202701", ["17", "7", "1", "18"], ["17", "7", "1", "18"]),
]


@pytest.mark.parametrize("module, month, end, scheduled, recorded", REPLAYS)
@pytest.mark.parametrize("offset", [-60, 0, 3600, None], ids=["before", "at", "after", "as-recorded"])
def test_real_month_replay(served, monkeypatch, module, month, end, scheduled, recorded, offset):
    sport = module.__name__.split(".")[-1]
    fixture = FIXTURES / "schedule_strength" / f"{sport}_{month}.json"
    page = json.loads(fixture.read_text())
    first = page["events"][0]
    now = _espn_base.epoch_seconds(first["date"]) + (offset or 0)
    if offset is not None:
        # Replay the same listed starts before ESPN changes state, including late starts.
        for event in page["events"]:
            for item in (event, event["competitions"][0]):
                item["status"]["type"].update(state="pre", completed=False, name="STATUS_SCHEDULED")
    ids = scheduled + (["2", "24"] if month == "202612" else [])
    rows = [{"team": {"id": team, "name": team}, "wins": "2", "losses": "1"} for team in ids]
    calls = served({month: page}, {"season": first["season"]["year"], "groups": [{"entries": rows}]})
    monkeypatch.setattr(_schedule_strength, "_now", lambda: now)
    answer = module.get_schedule_strength()
    data = answer["data"]
    assert answer["status"] and data["complete"] and not answer["message"] and not data.get("warnings")
    expected = scheduled if offset is not None else recorded
    assert {row["team"]: row["games_left"] for row in data["teams"]} == dict.fromkeys(expected, 1)
    assert calls[-1][-1] == end


@pytest.mark.parametrize("module, date, season, month", [
    (nfl, "2027-02-02T17:00Z", 2026, "202702"),
    (nba, "2027-05-15T17:00Z", 2027, "202705"),
    (nhl, "2026-07-15T17:00Z", 2026, "202607"),
])
def test_real_same_season_after_the_regular_schedule_ends(served, monkeypatch, module, date, season, month):
    sport = module.__name__.split(".")[-1]
    fixture = FIXTURES / "schedule_strength" / f"{sport}_{month}.json"
    calls = served({month: json.loads(fixture.read_text())}, dict(_standings(), season=season))
    monkeypatch.setattr(_schedule_strength, "_now", lambda: _espn_base.epoch_seconds(date))
    result = module.get_schedule_strength()
    assert result["status"] and result["data"]["complete"] and result["data"]["teams"] == []
    assert not result["message"] and [period for _, _, period in calls] == [month]


def test_yearless_stale_calendar_does_not_hide_a_later_valid_end(served):
    league = {"calendar": ["2026-06-30"], "season": {"endDate": "2027-01-30"}}
    calls = served({"202612": {"leagues": [league], "events": []}, "202701": WEEKS["202701"]})
    result = nfl.get_schedule_strength()
    assert result["status"] and result["data"]["complete"] and result["data"]["count"] == 4
    assert [period for _, _, period in calls] == ["202612", "202701"]


# The same public scoreboard feed, trimmed to original postponements and a later
# game for the same pair, or the September calendar and first October league game.
@pytest.mark.parametrize("module, date, season, months, teams, postponed", [
    (nba, "2026-01-27T17:00Z", 2026, ["202601"], ["4", "14"], 4),
    (nba, "2025-01-25T17:00Z", 2025, ["202501"], ["1", "10"], 5),
    (nhl, "2026-01-28T17:00Z", 2026, ["202601", "202603"], ["29", "8"], 1),
    (nhl, "2025-09-25T16:00Z", 2026, ["202509", "202510"], ["26", "4"], 0),
    (nba, "2025-09-25T16:00Z", 2026, ["202509", "202510"], ["25", "10"], 0),
    (nhl, "2026-09-30T16:00Z", 2027, ["202609", "202610", "202704"],
     ["15", "16", "21", "12", "17", "8", "29", "2", "10", "13"], 0),
])
def test_real_postponements_and_season_boundaries(served, monkeypatch, module, date, season, months, teams, postponed):
    sport = module.__name__.split(".")[-1]
    now = _espn_base.epoch_seconds(date)
    pages = {}
    for month in months:
        fixture = FIXTURES / "schedule_strength" / f"{sport}_{month}.json"
        pages[month] = json.loads(fixture.read_text())
        for event in pages[month]["events"]:
            if event["status"]["type"]["name"] == "STATUS_FINAL" and _espn_base.epoch_seconds(event["date"]) > now:
                for item in (event, event["competitions"][0]):
                    item["status"]["type"].update(state="pre", completed=False, name="STATUS_SCHEDULED")
    rows = [{"team": {"id": team, "name": team}, "wins": "2", "losses": "1"} for team in teams]
    calls = served(pages, {"season": season, "groups": [{"entries": rows}]})
    monkeypatch.setattr(_schedule_strength, "_now", lambda: now)
    answer = module.get_schedule_strength()
    data = answer["data"]
    assert answer["status"] and data["complete"] and not answer["message"] and not data.get("warnings")
    assert {row["team"]: row["games_left"] for row in data["teams"]} == dict.fromkeys(teams, 1)
    assert calls[-1][-1] == ("202704" if season == 2027 else f"{season}06")
    if postponed:
        assert f"{postponed} postponed game" in data["note"] and "not yet rescheduled" not in data["note"]
