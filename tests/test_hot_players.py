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
            "id": name,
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
        ("Hurt Free Agent", 20.0),
        ("Free Agent", 31.4),
    ]
    assert [row["name"] for row in out["biggest_rises"]] == ["Hurt Free Agent", "Free Agent"]
    assert (out["players_received"], out["players_usable"], out["players_left_out"]) == (3, 3, 0)


def test_a_rostered_filter_says_only_the_most_rostered_were_checked(served):
    served(_player("Star", 13, 25.0, 30.0, rostered=80.0), _player("Starter", 30, 18.0, 22.0, rostered=75.0))
    out = nba.get_hot_players(max_rostered=10)
    assert out["status"] is True and out["data"]["players"] == [] and out["data"]["players_received"] == 2
    assert out["message"] == RETURNED.format(2, "rows") + "2 of them can be ranked" + RULE + (
        " None of the 2 ranked ones with a known rostered share is rostered in at most 10% of leagues." + OUTSIDE
    )
    found = nba.get_hot_players(max_rostered=75)
    assert [row["name"] for row in found["data"]["players"]] == ["Starter"]
    assert found["message"] == RETURNED.format(2, "rows") + "2 of them can be ranked" + RULE + (
        " 1 ranked one is rostered in at most 75% of leagues." + OUTSIDE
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
        ({"max_rostered": float("nan")}, "max_rostered must be a percent from 0 to 100, got nan."),
        ({"max_rostered": float("inf")}, "max_rostered must be a percent from 0 to 100, got inf."),
        ({"max_rostered": 10**400}, "max_rostered must be a percent from 0 to 100, got a whole number with more than 15 digits."),
        ({"max_rostered": 10**5000}, "max_rostered must be a percent from 0 to 100, got a whole number with more than 15 digits."),
        ({"days": 10**5000}, "days must be 7, 15 or 30, got a whole number with more than 15 digits."),
        ({"limit": -(10**5000)}, "limit must be a whole number of at least 1, got a whole number with more than 15 digits."),
        ({"stat": 10**5000}, "stat must be one of points, rebounds, assists or threes, got a whole number with more than 15 digits."),
        ({"stat": "x" * 5000}, f"stat must be one of points, rebounds, assists or threes, got {'x' * 30!r}...."),
        ({"days": [7]}, "days must be 7, 15 or 30, got a list."),
        ({"limit": 10**14}, None),
        ({"days": True}, "days must be 7, 15 or 30, got True."),
        ({"days": 7.5}, "days must be 7, 15 or 30, got 7.5."),
    ],
)
def test_a_limit_or_window_that_makes_no_sense_is_refused(served, params, message):
    calls = served(_player("Steady", 30, 20.0, 22.0))
    out = _form.get_hot_players({"params": params})
    if message is None:  # a large limit that makes sense is no refusal
        assert out["status"] is True and len(calls) == 1
        return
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
    assert out["message"] == RETURNED.format(1, "row") + "None of them can be ranked" + RULE + OUTSIDE
    served(error={"error": True, "message": "HTTP 503"})
    assert nba.get_hot_players()["status"] is False


def _changed(change, **kw):
    """A player with three games in the window, 13 points a game on the season and a 12% share, then ``change``."""
    item = _player("Changed", 13, 13.0, 37.0, rostered=12.0, **kw)
    season, window = item["player"]["stats"]
    change(item["player"], season, window)
    return item


def _set(block, key, value):
    return lambda player, season, window: {"player": player, "season": season, "window": window}[block].__setitem__(
        key, value
    )


def _average(block, value, key="0"):
    return lambda player, season, window: {"season": season, "window": window}[block]["averageStats"].__setitem__(
        key, value
    )


@pytest.mark.parametrize(
    ("change", "usable"),
    [
        (lambda *_: None, True),
        # the player's id
        (_set("player", "id", 7), True),
        (_set("player", "id", None), False),
        (_set("player", "id", True), False),
        (_set("player", "id", [7]), False),
        # the window's line is found by its exact split id
        (_set("window", "statSplitTypeId", []), False),
        (_set("window", "statSplitTypeId", True), False),
        (_set("window", "statSplitTypeId", "1"), False),
        (_set("window", "statSplitTypeId", 1.0), False),
        (_set("window", "statSourceId", False), False),
        # games in the window: a whole number of at least two
        (_set("window", "stats", {"42": 2}), True),
        (_set("window", "stats", {"42": 2.0}), True),
        (_set("window", "stats", {"42": 1}), False),
        (_set("window", "stats", {"42": 2.5}), False),
        (_set("window", "stats", {"42": "3"}), False),
        (_set("window", "stats", {"42": True}), False),
        (_set("window", "stats", {"42": float("inf")}), False),
        (_set("window", "stats", {}), False),
        (_set("window", "stats", None), False),
        # the asked stat in the window and in the season: a real number of at least 0
        (_average("window", 0), True),
        (_average("season", 0.0), True),
        (_average("window", -1), False),
        (_average("season", -0.1), False),
        (_average("window", "24.5"), False),
        (_average("season", None), False),
        (_average("window", float("nan")), False),
        (_average("season", float("inf")), False),
        (_average("window", 10**400), False),
        (_average("season", True), False),
        (_set("season", "averageStats", {}), False),
        (_set("season", "averageStats", None), False),
        (_set("window", "averageStats", None), False),
        # another stat ESPN did not send is only shown as unknown
        (_average("window", None, key="6"), True),
        # the lines themselves
        (lambda player, season, window: player["stats"].__setitem__(0, None), False),
        (lambda player, season, window: player["stats"].pop(), False),
        (_set("player", "stats", None), False),
        (_set("player", "stats", {}), False),
    ],
)
def test_a_player_counts_only_with_usable_numbers(served, change, usable):
    served(_changed(change), _player("Steady", 30, 20.0, 22.0, rostered=40.0))
    out = nba.get_hot_players()["data"]
    assert sorted(row["name"] for row in out["players"]) == ["Changed", "Steady"][not usable :]
    assert (out["players_received"], out["players_usable"], out["players_left_out"]) == (2, 1 + usable, 1 - usable)


def test_a_stat_espn_did_not_send_is_not_shown_as_zero(served):
    served(_changed(_average("window", None, key="6")))
    assert nba.get_hot_players()["data"]["players"][0]["rebounds"] is None


@pytest.mark.parametrize(
    ("share", "shown"),
    [
        (0, 0),
        (12.4, 12.4),
        (0.94, 0.9),
        (99.96, 100.0),
        (100, 100),
        (None, None),
        (-1, None),
        (101, None),
        (float("nan"), None),
        (float("inf"), None),
        (10**400, None),
        ("12", None),
        (True, None),
    ],
)
def test_a_share_that_is_not_a_percent_is_unknown(served, share, shown):
    served(_changed(_set("player", "ownership", {"percentOwned": share})))
    assert [row["rostered_percent"] for row in nba.get_hot_players()["data"]["players"]] == [shown]
    assert len(nba.get_hot_players(max_rostered=100)["data"]["players"]) == (shown is not None)


def test_an_id_sent_as_a_number_or_as_text_is_one_player(served):
    first, again = _player("Twice", 13, 10.0, 20.0), _player("Twice", 13, 10.0, 40.0)
    first["player"]["id"], again["player"]["id"] = 7, "7"
    served(first, again)
    out = nba.get_hot_players()
    assert [(row["name"], row["points"]) for row in out["data"]["players"]] == [("Twice", 20.0)]
    assert out["message"] == RETURNED.format(2, "rows") + "1 of them can be ranked" + RULE + OUTSIDE


def test_more_games_than_days_is_no_usable_row(served):
    served(_player("Every Night", 13, 10.0, 20.0, games=7), _player("Impossible", 13, 10.0, 2000.0, games=500))
    out = nba.get_hot_players()["data"]
    assert [row["name"] for row in out["players"]] == ["Every Night"]
    assert (out["players_usable"], out["players_left_out"]) == (1, 1)
    served(_player("Too Many", 13, 10.0, 20.0, games=8))
    assert nba.get_hot_players()["data"]["players"] == []
    served(_player("Fifteen", 13, 10.0, 20.0, games=15, extra=[_split(2, 2027, 15.0, 20.0)]))
    assert [row["name"] for row in nba.get_hot_players(days=15)["data"]["players"]] == ["Fifteen"]


def test_a_tiny_drop_reads_as_no_change(served):
    served(_player("Flat", 13, 20.04, 20.0))
    row = nba.get_hot_players()["data"]["biggest_rises"][0]
    assert (row["points"], row["points_season"], row["points_change"]) == (20.0, 20.0, 0.0)


@pytest.mark.parametrize("share", [0.9, 49.9, 51.5, 99.9])
def test_a_share_is_shown_as_the_filter_reads_it(served, share):
    served(_player("Near", 13, 10.0, 20.0, rostered=share))
    out = nba.get_hot_players(max_rostered=share)
    assert [row["rostered_percent"] for row in out["data"]["players"]] == [share]
    assert f"1 ranked one is rostered in at most {share}% of leagues." in out["message"]


def test_a_repeated_player_is_counted_once(served):
    first, again = _player("Twice", 13, 10.0, 20.0), _player("Twice", 13, 10.0, 40.0)
    served(first, again, _player("Once", 30, 10.0, 30.0))
    out = nba.get_hot_players()["data"]
    assert [(row["name"], row["points"]) for row in out["players"]] == [("Once", 30.0), ("Twice", 20.0)]
    assert (out["players_usable"], out["players_left_out"]) == (2, 1)


RETURNED = "ESPN fantasy returned {} {} for its most-rostered NBA players (asked for 250). "
RULE = " (one row per player id, with at least two games in the last 7 days and usable points averages)."
OUTSIDE = " Players ESPN did not return were not checked."
NO_DATA = _changed(_set("season", "averageStats", None))


@pytest.mark.parametrize(
    ("shares", "max_rostered", "message"),
    [
        ([12.0, 80.0], None, ""),
        ([12.0, 80.0], 50, " 1 ranked one is rostered in at most 50% of leagues."),
        ([12.0, 30.0], 50, " 2 ranked ones are rostered in at most 50% of leagues."),
        (
            [80.0, 90.0],
            50,
            " None of the 2 ranked ones with a known rostered share is rostered in at most 50% of leagues.",
        ),
        (
            [80.0, None],
            50,
            " None of the 1 ranked one with a known rostered share is rostered in at most 50% of leagues. 1 ranked"
            " one has an unknown rostered share and is not listed.",
        ),
        (
            [12.0, None],
            50,
            " 1 ranked one is rostered in at most 50% of leagues. 1 ranked one has an unknown rostered share and is"
            " not listed.",
        ),
        (
            [80.0, None, None],
            50,
            " None of the 1 ranked one with a known rostered share is rostered in at most 50% of leagues. 2 ranked"
            " ones have an unknown rostered share and are not listed.",
        ),
        ([None, None], 50, " None of the ranked ones has a known rostered share, so none is listed."),
    ],
)
def test_every_message_is_about_the_players_it_names(served, shares, max_rostered, message):
    # Always with a player at 12% who has no season average: that player is no answer to the filter.
    usable = [_player(f"Player {n}", 13, 10.0, 20.0, rostered=share) for n, share in enumerate(shares)]
    served(NO_DATA, *usable)
    out = nba.get_hot_players(max_rostered=max_rostered)
    ranked = f"{len(shares)} of them can be ranked"
    assert out["message"] == RETURNED.format(len(shares) + 1, "rows") + ranked + RULE + message + OUTSIDE
    # players_left_out counts the rows that could not be ranked, whatever the filter then keeps
    assert out["data"]["players_left_out"] == 1


@pytest.mark.parametrize("change", [_set("player", "id", None), lambda *_: None])
def test_a_row_without_its_own_id_is_not_said_to_lack_games(served, change):
    # a row with no id, or a repeat of a ranked one, is said to be unranked, not to have no games
    served(_player("Changed", 13, 13.0, 37.0, rostered=12.0), _changed(change))
    out = nba.get_hot_players()
    assert out["message"] == RETURNED.format(2, "rows") + "1 of them can be ranked" + RULE + OUTSIDE


def test_no_usable_player_is_said_with_the_set_it_is_about(served):
    served(NO_DATA, _player("One Night", 13, 10.0, 45.0, games=1, rostered=12.0))
    assert nba.get_hot_players(max_rostered=50)["message"] == (
        RETURNED.format(2, "rows") + "None of them can be ranked" + RULE + OUTSIDE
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


def test_an_empty_injury_status_is_no_injury(served):
    served(_player("Blank", 13, 10.0, 24.0, status=""), _player("Unset", 13, 10.0, 23.0, status=None))
    assert ["injury_status" in row for row in nba.get_hot_players()["data"]["players"]] == [False, False]


def test_a_full_list_does_not_repeat_what_was_asked_for(served):
    served(*[_player(f"Player {n}", 13, 10.0, 12.0) for n in range(250)])
    full = "ESPN fantasy returned 250 rows for its most-rostered NBA players. "
    assert nba.get_hot_players()["message"] == full + "250 of them can be ranked" + RULE + OUTSIDE
    # 250 rows is the full list even when one of them cannot be ranked
    served(NO_DATA, *[_player(f"Player {n}", 13, 10.0, 12.0) for n in range(249)])
    assert nba.get_hot_players()["message"] == full + "249 of them can be ranked" + RULE + OUTSIDE


def test_the_command_line_offers_it():
    assert _REGISTRY["nba"]["get_hot_players"] == {"optional": ["days", "stat", "limit", "max_rostered"]}
