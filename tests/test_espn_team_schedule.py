"""ESPN team schedules can include postseason games (NBA playoffs, bowls, NCAA tournament)."""

import importlib

import pytest

from sports_skills import _espn_base, cbb, cfb, mlb, nba, nfl, nhl, wnba
from tests.test_college_bowl_next_game import game


def _event(event_id, date, season_type):
    return {
        "id": event_id,
        "date": date,
        "name": f"game {event_id}",
        "seasonType": {"id": season_type},
        "competitions": [{"competitors": [], "status": {"type": {}}}],
    }


_BY_TYPE = {
    None: [_event("1", "2025-11-01T00:00Z", "2")],
    "2": [_event("1", "2025-11-01T00:00Z", "2")],
    "3": [_event("3", "2026-01-01T00:00Z", "3")],
    "5": [_event("5", "2025-12-15T00:00Z", "5")],
}


@pytest.fixture
def fake_espn(monkeypatch):
    calls = []

    def fake_request(sport_path, resource="scoreboard", params=None, max_retries=3):
        calls.append((sport_path, resource, params))
        code = (params or {}).get("seasontype")
        return {"team": {"id": "9", "displayName": "Team"}, "events": list(_BY_TYPE[code])}

    monkeypatch.setattr(_espn_base, "espn_request", fake_request)
    return calls


def _ids(result):
    assert result["status"] is True, result
    return [e["id"] for e in result["data"]["events"]]


@pytest.mark.parametrize("module", [nba, wnba, cfb, cbb])
def test_default_request_is_unchanged(fake_espn, module):
    assert _ids(module.get_team_schedule(team_id="9", season=2025)) == ["1"]
    assert fake_espn[0][2] == {"season": 2025}


@pytest.mark.parametrize("module", [nba, wnba, cfb, cbb])
@pytest.mark.parametrize("value", ["postseason", "playoffs", "3", 3])
def test_postseason_sends_seasontype_3(fake_espn, module, value):
    assert _ids(module.get_team_schedule(team_id="9", season=2025, season_type=value)) == ["3"]
    assert fake_espn[-1][2] == {"season": 2025, "seasontype": "3"}


@pytest.mark.parametrize("module", [wnba, cfb, cbb])
def test_all_merges_regular_and_postseason(fake_espn, module):
    result = module.get_team_schedule(team_id="9", season=2025, season_type="all")
    assert _ids(result) == ["1", "3"]
    assert result["data"]["count"] == 2


def test_nba_all_includes_play_in_in_date_order(fake_espn):
    result = nba.get_team_schedule(team_id="9", season=2025, season_type="all")
    assert _ids(result) == ["1", "5", "3"]


@pytest.mark.parametrize("module", [nba, nhl, cbb])
def test_the_season_before_says_that_it_is_not_the_current_one(fake_espn, module):
    """In December 2026 "2026" is last season here. Its schedule ended in spring, so no team seemed to play today."""
    current = _espn_base._end_year_season()
    note = module.get_team_schedule(team_id="9", season=current - 1)["data"]["season_note"]
    assert f"season={current - 1} is the {_espn_base.season_span(current - 1)} season" in note
    assert f"the {_espn_base.season_span(current)} season" in note and "no season" in note
    for season in (None, current, current - 2):
        assert "season_note" not in module.get_team_schedule(team_id="9", season=season)["data"]


@pytest.mark.parametrize("module", [wnba, cfb])
def test_a_season_named_by_one_year_needs_no_such_note(fake_espn, module):
    assert "season_note" not in module.get_team_schedule(team_id="9", season=_espn_base._end_year_season() - 1)["data"]


@pytest.mark.parametrize("module", [nfl, cfb, nba, cbb, nhl, mlb, wnba])
def test_a_past_season_says_which_season_is_played_now(monkeypatch, module):
    """Asked who scored for the Packers against the Dolphins, a caller read the schedule of 2024 and named that game."""
    now = _espn_base._end_year_season()

    def request(*_, params=None, **__):
        return {"season": {"year": now}, "team": {"id": "9"}, "events": list(_BY_TYPE["2"])}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    monkeypatch.setattr(importlib.import_module(f"{module.__name__}._connector"), "espn_request", request)
    spans = module in (nba, cbb, nhl)
    past, current = (_espn_base.season_span(year) if spans else str(year) for year in (now - 2, now))
    for season in (now - 2, str(now - 2)):
        note = module.get_team_schedule(team_id="9", season=season)["data"]["season_note"]
        assert note.startswith(f"Only games of the {past} season are here. The season now is {current}")
        assert note.endswith(f"ask again with season={now}.")
    for season in (None, now, now + 1):
        assert "season_note" not in module.get_team_schedule(team_id="9", season=season)["data"]


@pytest.mark.parametrize("module", [nfl, cfb, mlb, wnba])
def test_last_season_has_the_last_game_only_outside_the_season(monkeypatch, module):
    """"Who led Washington in points in their bowl win?", asked the day after a bowl, was answered from last season's."""
    now = _espn_base._end_year_season()
    part = {}
    sides = [
        {"homeAway": where, "team": {"id": team, "displayName": team}, "winner": team == "9", "score": {"value": points, "displayValue": str(points)}}
        for where, team, points in (("home", "9", 20), ("away", "8", 10))
    ]
    finished = {**_BY_TYPE["2"][0], "competitions": [{"competitors": sides, "status": {"type": {"name": "STATUS_FINAL", "completed": True}}}]}

    def request(*_, params=None, **__):
        return {"season": {"year": now, "type": part["now"]}, "team": {"id": "9"}, "events": [{**finished, "seasonType": {"id": part["games"]}}]}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    monkeypatch.setattr(importlib.import_module(f"{module.__name__}._connector"), "espn_request", request)
    # Preseason, season, postseason and off season now; then a page with last season's preseason games only.
    for part["now"], part["games"], hint in ((1, "2", True), (2, "2", False), (3, "2", False), (4, "2", True), (4, "1", False)):
        note = module.get_team_schedule(team_id="9", season=now - 1)["data"]["season_note"]
        assert f"A question that names no season is about {now}: ask again with season={now}." in note
        assert note.endswith("the team's last game is the one here.") is hint


@pytest.mark.parametrize("module", [nfl, cfb, mlb, wnba])
def test_a_past_season_without_games_does_not_say_that_the_last_game_is_here(monkeypatch, module):
    """Colorado played no bowl in 2025. Its empty page was said to hold the team's last game."""
    now = _espn_base._end_year_season()

    def request(*_, **__):
        return {"season": {"year": now, "type": 4}, "team": {"id": "9"}, "events": []}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    monkeypatch.setattr(importlib.import_module(f"{module.__name__}._connector"), "espn_request", request)
    note = module.get_team_schedule(team_id="9", season=now - 1)["data"]["season_note"]
    assert note.endswith(f"ask again with season={now}.")


@pytest.mark.parametrize("module", [mlb, wnba, nba, nhl, cbb, cfb])
@pytest.mark.parametrize("season_type", [None, "regular"])
def test_the_last_game_of_a_season_is_its_last_playoff_game(monkeypatch, module, season_type):
    """"Who won the Brewers' last game?" got the last day of the regular season, two months after they won the title."""
    pages = {"2": [game("1", -60, "2", final=True)], "3": [game("3", -30, "3", final=True)], "5": []}
    pages[None] = pages["2"]

    def request(sport_path, resource="scoreboard", params=None, max_retries=3, **_):
        return {"team": {"id": "9"}, "events": list(pages[(params or {}).get("seasontype")])}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    asked = {"season_type": season_type} if season_type else {}
    result = module.get_team_schedule(team_id="9", season=2026, **asked)
    assert _ids(result) == ["1"], "the list is still the part asked for"
    assert result["data"]["last_game"]["id"] == "3"


def test_unknown_season_type_is_an_error(fake_espn):
    result = nba.get_team_schedule(team_id="9", season_type="bogus")
    assert result["status"] is False
    assert "season_type" in result["message"]
    assert fake_espn == []


# teams/{id}/schedule sends each competitor's score as an object, the
# scoreboard as a string (#151).
def _schedule_event(home_score, away_score):
    return {
        "id": "401772971",
        "date": "2025-09-07T17:00Z",
        "name": "Las Vegas Raiders at New England Patriots",
        "competitions": [
            {
                "date": "2025-09-07T17:00Z",
                "status": {"type": {"name": "STATUS_FINAL", "shortDetail": "Final"}},
                "competitors": [
                    {"homeAway": "home", "team": {"id": "17"}, "score": home_score, "winner": False},
                    {"homeAway": "away", "team": {"id": "13"}, "score": away_score, "winner": True},
                ],
            }
        ],
    }


_ESPN_LEAGUES = ["nfl", "nba", "wnba", "mlb", "nhl", "cfb", "cbb"]


@pytest.mark.parametrize("league", _ESPN_LEAGUES)
def test_schedule_score_object_is_unwrapped_to_string(league):
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    event = _schedule_event(
        {"value": 13.0, "displayValue": "13"},
        {"value": 20.0, "displayValue": "20"},
    )
    scores = [c["score"] for c in connector._normalize_event(event)["competitors"]]
    assert scores == ["13", "20"]


@pytest.mark.parametrize("league", _ESPN_LEAGUES)
def test_scoreboard_score_string_is_unchanged(league):
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    scores = [c["score"] for c in connector._normalize_event(_schedule_event("13", "20"))["competitors"]]
    assert scores == ["13", "20"]


# Each row says which part of the season it is from (#159): team schedules
# carry ``seasonType``, scoreboards ``season.type``.
@pytest.mark.parametrize("league", _ESPN_LEAGUES)
@pytest.mark.parametrize(
    ("event", "expected"),
    [
        ({"seasonType": {"id": "1"}}, "preseason"),
        ({"seasonType": {"id": "2"}}, "regular"),
        ({"seasonType": {"id": "3"}}, "postseason"),
        ({"seasonType": {"id": "5"}}, "playin"),
        ({"season": {"year": 2025, "type": 3}}, "postseason"),
        ({}, ""),
    ],
)
def test_rows_carry_season_type(league, event, expected):
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    row = connector._normalize_event({**_schedule_event("13", "20"), **event})
    assert row["season_type"] == expected


@pytest.mark.parametrize("event", [{"seasonType": "2"}, {"season": 2025}, {"seasonType": None, "season": None}])
def test_season_type_tolerates_non_dict_values(event):
    from sports_skills._espn_base import event_season_type

    assert event_season_type(event) in ("regular", "")


# teams/{id}/schedule also shapes broadcasts and records unlike the scoreboard:
# ``broadcasts[].media.shortName`` instead of ``names``, and ``record`` (a list
# of ``{type, displayValue}``) instead of ``records[].summary``.
def _with(competitor_extra, comp_extra):
    event = _schedule_event("13", "20")
    comp = event["competitions"][0]
    comp.update(comp_extra)
    for c in comp["competitors"]:
        c.update(competitor_extra)
    return event


@pytest.mark.parametrize("league", _ESPN_LEAGUES)
def test_schedule_broadcasts_and_record_are_read(league):
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    event = _with(
        {"record": [{"type": "total", "displayValue": "1-0"}, {"type": "vsconf", "displayValue": "1-0"}]},
        {"broadcasts": [{"type": {"shortName": "TV"}, "media": {"shortName": "ESPN"}}]},
    )
    row = connector._normalize_event(event)
    assert row["broadcasts"] == ["ESPN"]
    assert [c["record"] for c in row["competitors"]] == ["1-0", "1-0"]


@pytest.mark.parametrize("league", _ESPN_LEAGUES)
def test_scoreboard_broadcasts_and_records_are_unchanged(league):
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    event = _with({"records": [{"type": "total", "summary": "9-3"}]}, {"broadcasts": [{"names": ["MNMT"]}]})
    row = connector._normalize_event(event)
    assert row["broadcasts"] == ["MNMT"]
    assert [c["record"] for c in row["competitors"]] == ["9-3", "9-3"]


@pytest.mark.parametrize("league", _ESPN_LEAGUES)
def test_no_broadcasts_or_records(league):
    connector = importlib.import_module(f"sports_skills.{league}._connector")
    row = connector._normalize_event(_schedule_event("13", "20"))
    assert row["broadcasts"] == []
    assert [c["record"] for c in row["competitors"]] == ["", ""]


# ESPN files a rained-out game under the state "post", not completed: every 2026 baseball
# schedule had one, and the whole schedule was refused.
@pytest.mark.parametrize("name, status", [("STATUS_POSTPONED", "postponed"), ("STATUS_CANCELED", "cancelled")])
def test_a_postponed_or_canceled_game_keeps_the_schedule(monkeypatch, name, status):
    def game(event_id, date, kind, completed, scores):
        sides = [("home", "8", scores[0]), ("away", "7", scores[1])]
        return {
            "id": event_id,
            "date": date,
            "name": "Kansas City Royals at Milwaukee Brewers",
            "competitions": [
                {
                    "date": date,
                    "status": {"type": {"name": kind, "state": "post", "completed": completed}},
                    "competitors": [
                        {"homeAway": side, "team": {"id": team}, "score": {"displayValue": str(n), "value": n}}
                        for side, team, n in sides
                    ],
                }
            ],
        }

    games = [
        game("1", "2026-04-02T23:40Z", "STATUS_FINAL", True, (5, 2)),
        game("2", "2026-04-03T23:40Z", name, False, (0, 0)),
    ]
    monkeypatch.setattr(_espn_base, "espn_request", lambda *a, **k: {"team": {"id": "8"}, "events": games})
    data = mlb.get_team_schedule(team_id="8", season=2026)["data"]
    assert [e["status"] for e in data["events"]] == ["closed", status]
    assert data["last_game"]["id"] == "1"
    # ESPN sends 0-0 for it, which would read as a result.
    assert [c["score"] for c in data["events"][1]["competitors"]] == [None, None]
    assert [c["score"] for c in data["events"][0]["competitors"]] == ["5", "2"]


@pytest.mark.parametrize("name", ["STATUS_SCHEDULED", "STATUS_IN_PROGRESS"])
def test_a_game_that_is_over_and_not_over_is_still_refused(monkeypatch, name):
    row = _event("1", "2026-04-03T23:40Z", "2")
    row["competitions"][0]["status"] = {"type": {"name": name, "state": "post", "completed": False}}
    row["competitions"][0]["competitors"] = [
        {"homeAway": "home", "team": {"id": "8"}},
        {"homeAway": "away", "team": {"id": "7"}},
    ]
    monkeypatch.setattr(_espn_base, "espn_request", lambda *a, **k: {"team": {"id": "8"}, "events": [row]})
    assert mlb.get_team_schedule(team_id="8", season=2026)["status"] is False


def _final(date, winner, loser, note=None):
    sides = [{"team": {"displayName": name}, "winner": won, "score": {"displayValue": score}} for name, score, won in (winner, loser)]
    return {
        "id": date, "date": date, "name": "", "season": {"year": 2026},
        "competitions": [{"status": {"type": {"name": "STATUS_FINAL"}}, "competitors": sides, "notes": [{"headline": note}] if note else []}],
    }


_WASHINGTON = [
    _final("2026-11-28T20:00Z", ("Oregon Ducks", "31", True), ("Washington Huskies", "20", False)),
    # Ends on the 22nd in the East and on the 23rd in UTC.
    _final("2026-12-23T01:00Z", ("Washington Huskies", "41", True), ("Arizona State Sun Devils", "23", False), "Independence Bowl"),
    {**_final("2027-01-01T20:00Z", ("A", "0", False), ("B", "0", False)), "competitions": [{"status": {"type": {"name": "STATUS_SCHEDULED"}}, "competitors": []}]},
]


@pytest.mark.parametrize("module", [nfl, cfb, mlb, wnba])
@pytest.mark.parametrize("now_page, said", [
    ({"events": _WASHINGTON}, " The team's last game is not here: Washington Huskies beat Arizona State Sun Devils 41-23 on December 22, 2026 (Independence Bowl)."),
    ({"events": [*_WASHINGTON, _final("2026-12-27T18:00Z", ("Green Bay Packers", "20", False), ("Dallas Cowboys", "20", False))]},
     " The team's last game is not here: Green Bay Packers and Dallas Cowboys tied 20-20 on December 27, 2026."),
    ({"events": []}, ""),
    # The regular season's page during the playoffs, after them, and in the new year.
    ({"events": _WASHINGTON, "requestedSeason": {"year": 2026, "type": 2}}, ""),
    ({"events": _WASHINGTON, "season": {"year": 2026, "type": 4}, "requestedSeason": {"year": 2026, "type": 2}}, ""),
    ({"events": _WASHINGTON, "season": {"year": 2027, "type": 2}, "requestedSeason": {"year": 2026, "type": 2}}, ""),
    # A final without a winner does not make the game before it the last one.
    ({"events": [*_WASHINGTON, _final("2026-12-27T18:00Z", ("A", "7", None), ("B", "3", None))]}, ""),
    ({"events": [{"date": "2026-12-23T01:00Z", "competitions": []}]}, ""),
    ({"error": True, "status_code": 500, "message": "down"}, ""),
    (TimeoutError(), ""),
])
def test_a_past_season_names_the_teams_last_game_now(monkeypatch, module, now_page, said):
    """Told twice which season it is, a caller still answered "their bowl win" with the bowl of the season before."""
    reads = []

    def request(path, resource="", params=None, max_retries=3, **__):
        if params:
            return {"season": {"year": 2026, "type": 3}, "team": {"id": "9"}, "events": list(_BY_TYPE["2"])}
        reads.append((resource, max_retries))
        if isinstance(now_page, Exception):
            raise now_page
        return {"season": {"year": 2026, "type": 3}, "requestedSeason": {"year": 2026, "type": 3}, **now_page}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    monkeypatch.setattr(importlib.import_module(f"{module.__name__}._connector"), "espn_request", request)
    note = module.get_team_schedule(team_id="9", season=2025)["data"]["season_note"]
    assert note == (
        f"Only games of the 2025 season are here. The season now is 2026.{said}"
        " A question that names no season is about 2026: ask again with season=2026."
    )
    assert ("teams/9/schedule", 0) in reads
