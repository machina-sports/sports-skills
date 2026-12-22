"""get_hot_players: who is scoring most over the last 7, 15 or 30 days, next to their season."""

import json

import pytest

from sports_skills import nba
from sports_skills.cli import _REGISTRY
from sports_skills.nba import _form

TEAMS = {"teams": [{"id": "13", "name": "Los Angeles Lakers"}, {"id": "30", "name": "Charlotte Hornets"}]}


def _split(split, season, games, points, rebounds=5.0, assists=4.0, threes=2.0, source=0):
    return {
        "seasonId": season,
        "statSourceId": source,
        "statSplitTypeId": split,
        "stats": {"42": games},
        "averageStats": {"0": points, "6": rebounds, "3": assists, "17": threes},
    }


def _player(name, team, season_points, week, games=3, status="ACTIVE", extra=(), rostered=99.0):
    stats = [_split(0, 2027, 28.0, season_points), *extra]
    if week is not None:
        stats.append(_split(1, 2027, float(games), week, rebounds=6.04, assists=10.666666666666666, threes=4.333333333))
    return {
        "player": {
            "id": 1,
            "fullName": name,
            "proTeamId": team,
            "injuryStatus": status,
            "stats": stats,
            "ownership": {"percentOwned": rostered},
        }
    }


@pytest.fixture
def served(monkeypatch):
    calls = []

    def serve(*players, error=None):
        def fetch(url, headers=None, **_):
            calls.append((url, json.loads(headers["x-fantasy-filter"])))
            return (None, error) if error else (json.dumps({"players": list(players)}).encode(), None)

        monkeypatch.setattr(_form, "_http_fetch", fetch)
        monkeypatch.setattr(_form, "_end_year_season", lambda: 2027)
        monkeypatch.setattr(_form, "get_teams", lambda: TEAMS)
        monkeypatch.setattr(_form, "_cache_get", lambda _key: None)
        return calls

    return serve


def test_the_week_ranks_the_players_and_the_season_stands_beside_it(served):
    calls = served(
        _player("LaMelo Ball", 30, 19.434782608695652, 29.666666666666668),
        _player("Luka Doncic", 13, 36.5, 41.0),
        _player("Hurt Star", 13, 31.0, 33.0, status="OUT"),
    )
    out = nba.get_hot_players()["data"]
    assert [(row["name"], row["points"]) for row in out["players"]] == [
        ("Luka Doncic", 41.0),
        ("Hurt Star", 33.0),
        ("LaMelo Ball", 29.7),
    ]
    assert out["players"][2] == {
        "name": "LaMelo Ball",
        "team": "Charlotte Hornets",
        "games": 3,
        "points": 29.7,
        "rebounds": 6.0,
        "assists": 10.7,
        "threes": 4.3,
        "points_season": 19.4,
        "points_change": 10.3,  # 29.7 - 19.4: the difference of the two numbers shown
        "rostered_percent": 99,
    }
    assert out["players"][1]["injury_status"] == "out"
    assert out["days"] == 7 and out["season"] == "2026-27"
    # The biggest rise is its own list: the season's leaders are on top of every other one.
    assert [row["name"] for row in out["biggest_rises"]] == ["LaMelo Ball", "Luka Doncic", "Hurt Star"]
    url, wanted = calls[0]
    assert "/fba/seasons/2027/" in url
    assert wanted["players"]["filterStatsForTopScoringPeriodIds"]["additionalValue"] == ["002027", "012027"]


def test_one_game_is_no_streak_and_projections_are_no_games(served):
    projected = _split(1, 2027, 4.0, 60.0, source=1)
    last_year = _split(1, 2026, 4.0, 55.0)
    served(
        _player("One Night", 13, 10.0, 45.0, games=1),
        _player("No Games", 13, 10.0, None, extra=(projected, last_year)),
        _player("Steady", 30, 20.0, 22.0),
    )
    assert [row["name"] for row in nba.get_hot_players()["data"]["players"]] == ["Steady"]


def test_a_longer_window_another_number_and_a_limit(served):
    fortnight = [_split(2, 2027, 7.0, 30.0, rebounds=14.0), _split(2, 2027, 6.0, 20.0, rebounds=9.0)]
    calls = served(
        _player("Board Man", 13, 25.0, 30.0, extra=fortnight[:1]),
        _player("Small Guard", 30, 25.0, 40.0, extra=fortnight[1:]),
    )
    out = nba.get_hot_players(days=15, stat="rebounds", limit=1)["data"]
    assert [(row["name"], row["rebounds"], row["rebounds_season"]) for row in out["players"]] == [("Board Man", 14.0, 5.0)]
    assert calls[0][1]["players"]["filterStatsForTopScoringPeriodIds"]["additionalValue"] == ["002027", "022027"]


def test_a_waiver_pickup_is_hot_and_still_free_in_most_leagues(served):
    served(
        _player("Everyone's Star", 13, 30.0, 40.0, rostered=99.9),
        _player("Free Agent", 30, 9.0, 21.0, rostered=31.4),
        _player("Hurt Free Agent", 30, 9.0, 25.0, rostered=20.0, status="OUT"),
    )
    out = nba.get_hot_players(max_rostered=50)["data"]
    assert [(row["name"], row["rostered_percent"]) for row in out["players"]] == [
        ("Hurt Free Agent", 20),
        ("Free Agent", 31),
    ]
    assert [row["name"] for row in out["biggest_rises"]] == ["Hurt Free Agent", "Free Agent"]
    assert out["players_received"] == 3 and out["players_without_data"] == 0


def test_a_rostered_filter_says_only_the_most_rostered_were_checked(served):
    served(_player("Star", 13, 25.0, 30.0, rostered=80.0), _player("Starter", 30, 18.0, 22.0, rostered=75.0))
    out = nba.get_hot_players(max_rostered=10)
    assert out["status"] is True and out["data"]["players"] == [] and out["data"]["players_received"] == 2
    assert out["message"] == (
        "None of the 2 most-rostered NBA players ESPN fantasy returned (asked for 250) with two games in the last 7"
        " days and a known share is rostered in at most 10% of leagues. Players outside that list were not checked."
    )
    found = nba.get_hot_players(max_rostered=75)
    assert [row["name"] for row in found["data"]["players"]] == ["Starter"]
    assert found["message"] == (
        "Checked the 2 most-rostered NBA players ESPN fantasy returned (asked for 250)."
        " Players outside that list were not checked."
    )


def test_the_rostered_filter_keeps_a_player_exactly_at_it(served):
    served(_player("At It", 13, 10.0, 20.0, rostered=50.0), _player("Just Over", 30, 10.0, 25.0, rostered=50.4))
    out = nba.get_hot_players(max_rostered=50)["data"]
    assert [(row["name"], row["rostered_percent"]) for row in out["players"]] == [("At It", 50)]


def test_an_unknown_rostered_share_or_missing_averages_do_not_break_the_list(served):
    unknown = _player("Two Way", 13, 10.0, 24.0, rostered=None)
    no_ownership = _player("New Signing", 30, 10.0, 23.0)
    del no_ownership["player"]["ownership"]
    no_averages = _player("No Averages", 30, 10.0, 40.0)
    del no_averages["player"]["stats"][1]["averageStats"]
    served(unknown, no_ownership, no_averages, _player("Steady", 30, 20.0, 22.0, rostered=40.0))
    out = nba.get_hot_players()["data"]
    assert [(row["name"], row["rostered_percent"]) for row in out["players"]] == [
        ("Two Way", None),
        ("New Signing", None),
        ("Steady", 40),
    ]
    # A share that is not known cannot be shown to be under the limit.
    assert [row["name"] for row in nba.get_hot_players(max_rostered=50)["data"]["players"]] == ["Steady"]


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"limit": -1}, "limit must be a whole number of at least 1, got -1."),
        ({"limit": 0}, "limit must be a whole number of at least 1, got 0."),
        ({"limit": "5"}, "limit must be a whole number of at least 1, got '5'."),
        ({"limit": True}, "limit must be a whole number of at least 1, got True."),
        ({"days": 0}, "days must be 7, 15 or 30, got 0."),
        ({"days": 7.0}, "days must be 7, 15 or 30, got 7.0."),
        ({"max_rostered": "10"}, "max_rostered must be a percent from 0 to 100, got '10'."),
        ({"max_rostered": True}, "max_rostered must be a percent from 0 to 100, got True."),
        ({"max_rostered": -1}, "max_rostered must be a percent from 0 to 100, got -1."),
        ({"max_rostered": 100.5}, "max_rostered must be a percent from 0 to 100, got 100.5."),
    ],
)
def test_a_limit_or_window_that_makes_no_sense_is_refused(served, params, message):
    calls = served(_player("Steady", 30, 20.0, 22.0))
    out = _form.get_hot_players({"params": params})
    assert out == {"error": True, "message": message}
    assert calls == []


@pytest.mark.parametrize(("params", "message"), [({"days": 5}, "7, 15 or 30"), ({"stat": "dunks"}, "points, rebounds")])
def test_an_unknown_window_or_number_is_refused_before_any_request(served, params, message):
    calls = served()
    out = nba.get_hot_players(**params)
    assert out["status"] is False and message in out["message"]
    assert calls == []


def test_no_games_and_no_answer_are_different(served):
    served(_player("Resting", 13, 25.0, None))
    out = nba.get_hot_players()
    assert out["status"] is True and out["data"]["players"] == []
    assert out["message"] == (
        "None of the 1 most-rostered NBA players ESPN fantasy returned (asked for 250) has two games in the last 7 days"
        " and a points average for them and the season. Players outside that list were not checked."
    )
    served(error={"error": True, "message": "HTTP 503"})
    assert nba.get_hot_players()["status"] is False


def test_every_answer_says_which_players_were_checked(served):
    served(_player("Steady", 30, 20.0, 22.0), _player("Star", 13, 25.0, 30.0))
    assert nba.get_hot_players()["message"] == (
        "Checked the 2 most-rostered NBA players ESPN fantasy returned (asked for 250)."
        " Players outside that list were not checked."
    )
    assert [row["name"] for row in nba.get_hot_players(max_rostered=0)["data"]["players"]] == []


def _without(change):
    """A player with three games in the window, its stats changed by ``change(season, window, item)``."""
    item = _player("Gap", 13, 13.0, 37.0, rostered=12.0)
    change(*item["player"]["stats"], item["player"])
    return item


@pytest.mark.parametrize(
    "item",
    [
        _without(lambda season, window, player: season.pop("averageStats")),
        _without(lambda season, window, player: season.update(averageStats={})),
        _without(lambda season, window, player: season["averageStats"].pop("0")),
        _without(lambda season, window, player: season["averageStats"].update({"0": None})),
        _without(lambda season, window, player: window.update(stats=None)),
        _without(lambda season, window, player: window.update(averageStats=None)),
        _without(lambda season, window, player: player["stats"].__setitem__(0, None)),
        _without(lambda season, window, player: player.update(stats=None)),
        None,
    ],
)
def test_a_player_without_the_numbers_is_left_out_and_said_not_taken_for_no_games(served, item):
    served(item, _player("Steady", 30, 20.0, 22.0, rostered=40.0))
    out = nba.get_hot_players(max_rostered=50)
    assert [row["name"] for row in out["data"]["players"]] == ["Steady"]
    assert out["data"]["players_without_data"] == 1
    assert out["message"].endswith(" Left out 1 without usable games or points averages from ESPN.")


def test_no_season_average_is_never_a_season_of_zero(served):
    empty = _player("Gap", 13, 13.0, 37.0)
    empty["player"]["stats"][0]["averageStats"] = {}
    served(empty)
    out = nba.get_hot_players()
    assert out["data"]["players"] == [] and out["data"]["biggest_rises"] == []
    assert "has two games" in out["message"] and "Left out 1 without usable games" in out["message"]
    # Another stat ESPN did not send is not shown as zero either.
    partial = _player("Gap", 13, 13.0, 37.0)
    del partial["player"]["stats"][1]["averageStats"]["6"]
    served(partial)
    assert nba.get_hot_players()["data"]["players"][0]["rebounds"] is None


def test_an_unknown_share_is_not_said_to_be_over_the_limit(served):
    served(_player("Two Way", 13, 10.0, 24.0, rostered=None))
    out = nba.get_hot_players(max_rostered=50)
    assert out["data"]["players"] == [] and "is rostered in at most" not in out["message"]
    assert out["message"] == (
        "No player of the 1 most-rostered NBA players ESPN fantasy returned (asked for 250) with two games in the last"
        " 7 days has a known rostered share. Players outside that list were not checked. Left out 1 with two games in"
        " the last 7 days whose rostered share is unknown."
    )


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b'{"players": null}', "ESPN returned no player stats"),
        (b'{"players": {}}', "ESPN returned no player stats"),
        (b"[]", "ESPN returned no player stats"),
        (b'{"players": [], "error": "timeout"}', "ESPN fantasy returned an error instead of player stats"),
    ],
)
def test_a_reply_that_is_not_a_player_list_is_an_error_and_not_kept(served, monkeypatch, body, message):
    served()
    kept = []
    monkeypatch.setattr(_form, "_http_fetch", lambda *a, **k: (body, None))
    monkeypatch.setattr(_form, "_cache_set", lambda *a, **k: kept.append(a))
    assert nba.get_hot_players() == {"status": False, "data": None, "message": message}
    assert kept == []


def test_no_players_from_espn_is_said(served):
    served()
    out = nba.get_hot_players()
    assert out["status"] is True and out["data"]["players_received"] == 0
    assert out["message"] == "ESPN fantasy returned no players, so none was checked."



@pytest.mark.parametrize("share", [float("nan"), float("inf"), "12", True])
def test_a_share_that_is_not_a_number_is_unknown(served, share):
    served(_player("Odd Share", 13, 10.0, 24.0, rostered=share), _player("Steady", 30, 20.0, 22.0, rostered=40.0))
    rows = nba.get_hot_players()["data"]["players"]
    assert [(row["name"], row["rostered_percent"]) for row in rows] == [("Odd Share", None), ("Steady", 40)]
    assert [row["name"] for row in nba.get_hot_players(max_rostered=50)["data"]["players"]] == ["Steady"]


def test_an_empty_injury_status_is_no_injury(served):
    served(_player("Blank", 13, 10.0, 24.0, status=""), _player("Unset", 13, 10.0, 23.0, status=None))
    assert ["injury_status" in row for row in nba.get_hot_players()["data"]["players"]] == [False, False]


def test_a_full_list_does_not_repeat_what_was_asked_for(served):
    served(*[_player(f"Player {n}", 13, 10.0, 12.0) for n in range(250)])
    assert nba.get_hot_players()["message"] == (
        "Checked the 250 most-rostered NBA players ESPN fantasy returned. Players outside that list were not checked."
    )


def test_the_command_line_offers_it():
    assert _REGISTRY["nba"]["get_hot_players"] == {"optional": ["days", "stat", "limit", "max_rostered"]}
