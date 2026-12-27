"""explain_price_move: a team's winner price beside the plays of its game (no network).

Prices and plays are the first quarter of an NFL game, recorded live on 2026-12-27.
"""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from sports_skills.markets import _connector as c

START = int(datetime(2026, 12, 27, 21, 25, tzinfo=timezone.utc).timestamp())
MINUTE = 60


def _at(clock):
    hour, minute = map(int, clock.split(":"))
    return START + ((hour - 21) * 60 + minute - 25) * MINUTE


PRICES = [
    ("20:20", 0.43), ("20:50", 0.45), ("21:20", 0.495), ("21:24", 0.495), ("21:25", 0.255), ("21:26", 0.475),
    ("21:27", 0.49), ("21:28", 0.455), ("21:30", 0.415), ("21:32", 0.37), ("21:33", 0.405), ("21:34", 0.455),
    ("21:36", 0.45), ("21:39", 0.385), ("21:42", 0.365), ("21:45", 0.425), ("21:48", 0.445),
]  # fmt: skip
PLAYS = [
    ("21:25:26", "15:00", 0, "J.Tucker kicks 65 yards, Touchback."),
    ("21:27:25", "13:46", 0, "B.Purdy pass short left to D.Robinson to KC 48 for 13 yards."),
    ("21:30:43", "11:05", 0, "B.Purdy pass short right to C.McCaffrey to KC 5 for 8 yards."),
    ("21:33:29", "8:19", 0, "B.Purdy pass incomplete short left to G.Kittle."),
    ("21:34:11", "8:13", 3, "E.Pineiro 21 yard field goal is GOOD."),
    ("21:37:20", "7:03", 3, "P.Mahomes pass incomplete deep left to X.Worthy."),
    ("21:47:24", "4:50", 3, "C.Waitman punts 49 yards to KC 17."),
]


def _play(n, wallclock, clock, away, text):
    return {
        "id": str(n), "wallclock": f"2026-12-27T{wallclock}Z", "text": text, "period": {"number": 1},
        "clock": {"displayValue": clock}, "awayScore": away, "homeScore": 0, "scoringPlay": "GOOD" in text,
    }  # fmt: skip


ROWS = [_play(n, *row) for n, row in enumerate(PLAYS)]
SUMMARY = {"drives": {"previous": [{"plays": ROWS[:5]}, {"plays": ROWS[4:6]}], "current": {"plays": ROWS[6:]}}}
GAME = {
    "sport": "nfl", "event_id": "1", "status": "live", "status_detail": "4:50 - 1st", "start_time": "2026-12-27T21:25Z",
    "home": {"name": "Kansas City Chiefs", "abbreviation": "KC", "score": "0", "location": "Kansas City", "short_name": "Chiefs"},
    "away": {"name": "San Francisco 49ers", "abbreviation": "SF", "score": "3", "location": "San Francisco", "short_name": "49ers"},
}  # fmt: skip
BOTH = {
    "kalshi": {"home": "KX-KC", "away": "KX-SF", "event_ticker": "KX"},
    "polymarket": {"home": "10", "away": "11", "market_id": "7", "slug": "nfl-sf-kc-2026-12-27"},
}


def _run(params, game=GAME, contracts=BOTH, prices=PRICES, summary=SUMMARY):
    game = {**game, "identity": c._scheduled_game_identity(game), "contracts": contracts, "notes": []}
    asked = []

    def history(request):
        asked.append(request["params"])
        points = [{"timestamp": _at(clock), "price": price} for clock, price in prices if _at(clock) >= request["params"]["start_time"]]
        return {"status": True, "data": {"points": points}, "message": ""}

    with (
        patch.object(c, "_slate_contracts", return_value=(None, [game] if game else [], [], [])),
        patch.object(c, "get_price_history", side_effect=history),
        patch("sports_skills._espn_base.espn_summary", return_value=summary),
        patch.object(c.time, "time", return_value=_at("21:49")),
    ):
        return c.explain_price_move({"params": {"sport": "nfl", **params}}), asked


def test_each_swing_of_a_live_game_carries_the_plays_that_happened_during_it():
    result, asked = _run({"query": "Chiefs", "venue": "polymarket"})
    data = result["data"]
    assert (data["team"], data["venue"], data["matchup"]) == ("Kansas City Chiefs", "polymarket", "San Francisco 49ers @ Kansas City Chiefs")
    assert (asked[0]["token_id"], asked[0]["interval"]) == ("10", "1m")
    assert [(s["from"]["chance"], s["to"]["chance"]) for s in data["swings"]] == [("50%", "37%"), ("37%", "46%"), ("46%", "37%"), ("37%", "45%")]
    drive, stop = data["swings"][:2]
    assert drive["points"] == -13 and any("to KC 5" in p["text"] for p in drive["plays"])
    assert any("field goal" in p["text"] for p in stop["plays"])
    assert (stop["score_before"], stop["score_after"]) == ("SF 0, KC 0", "SF 3, KC 0")
    assert data["now"] == {"timestamp": _at("21:48"), "chance": "45%"}
    assert data["score"] == "SF 3, KC 0" and data["status_detail"] == "4:50 - 1st"


def test_one_stray_print_is_not_a_swing():
    # 49%, 25% and 48% in three minutes at the kickoff: nothing had happened.
    data = _run({"query": "Chiefs"})[0]["data"]
    assert "25%" not in str(data["swings"]) and "26%" not in str(data["swings"])


def test_a_move_from_before_the_game_is_marked_so():
    data = _run({"query": "Chiefs", "since": str(_at("20:20"))})[0]["data"]
    assert data["from"] == {"timestamp": _at("20:20"), "chance": "43%"}
    assert data["when_the_game_started"] == {"timestamp": _at("21:24"), "chance": "50%"}
    assert data["swings"][0]["before_the_game"] is True and data["swings"][0]["plays"] == []
    assert not data["swings"][1].get("before_the_game")


def test_a_start_of_minutes_ago_is_the_time_of_the_question_not_of_the_move():
    _, asked = _run({"query": "Chiefs", "since": str(_at("21:48"))})
    assert asked[0]["start_time"] == START - 600


def test_the_side_asked_about_is_the_side_priced():
    data, asked = _run({"query": "49ers", "venue": "kalshi"})
    assert data["data"]["team"] == "San Francisco 49ers" and asked[0]["ticker"] == "KX-SF"


def test_a_venue_without_the_game_is_replaced_and_said():
    result, _ = _run({"query": "Chiefs", "venue": "polymarket"}, contracts={"kalshi": BOTH["kalshi"]})
    assert result["data"]["venue"] == "kalshi" and "Polymarket" in result["data"]["note"]


def test_a_game_not_started_has_no_plays_to_blame():
    game = {**GAME, "status": "not_started", "status_detail": "12/27 - 4:25 PM EST"}
    result, asked = _run({"query": "Chiefs"}, game=game, prices=PRICES[:4], summary={})
    assert asked[0]["start_time"] == _at("21:49") - 86400
    assert "score" not in result["data"] and "has not started" in result["data"]["note"]


def test_a_price_that_held_still_says_so():
    result, _ = _run({"query": "Chiefs"}, prices=[("21:26", 0.49), ("21:40", 0.5), ("21:48", 0.49)])
    assert result["data"]["swings"] == [] and "never moved" in result["data"]["note"]


def test_a_finished_game_reads_the_settled_market_from_the_side_asked():
    over = {**GAME, "status": "closed", "status_detail": "Final"}
    settled = {"status": True, "data": {"kalshi_ticker": "KX-KC"}}

    def slate(params, finished):
        finished.append({**over, "identity": c._scheduled_game_identity(over)})
        return None, [], [], []

    history = {"status": True, "data": {"points": [{"timestamp": _at("21:24"), "price": 0.5}, {"timestamp": _at("21:34"), "price": 0.99}]}}
    with (
        patch.object(c, "_slate_contracts", side_effect=slate),
        patch.object(c, "resolve_game_market", return_value=settled),
        patch.object(c, "get_price_history", return_value=history) as read,
        patch("sports_skills._espn_base.espn_summary", return_value=SUMMARY),
    ):
        data = c.explain_price_move({"params": {"sport": "nfl", "query": "49ers"}})["data"]
    assert read.call_args.args[0]["params"]["ticker"] == "KX-KC"
    assert (data["from"]["chance"], data["last"]["chance"], data["venue"]) == ("50%", "1%", "kalshi")
    assert "Kalshi's prices" in data["note"]


@pytest.mark.parametrize("params, words", [({"query": ""}, "query"), ({"query": "Chiefs", "venue": "x"}, "venue"), ({"query": "Chiefs", "since": "noon"}, "since")])
def test_a_wrong_argument_says_which(params, words):
    result, _ = _run(params)
    assert result["status"] is False and words in result["message"]


def test_football_plays_near_a_time_are_found_in_the_drives():
    with patch("sports_skills._espn_base.espn_summary", return_value=SUMMARY):
        result = c.get_plays_near_timestamp({"params": {"sport": "nfl", "game_id": "1", "timestamp": "2026-12-27T21:35:00Z", "window_seconds": 120}})
    assert [p["id"] for p in result["data"]["plays"]] == ["3", "4"]
    assert result["data"]["plays"][0]["period"] == "1st"
