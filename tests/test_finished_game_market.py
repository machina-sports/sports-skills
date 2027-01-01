"""A finished game's market comes from the markets that closed around the game, not from the whole settled list."""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

import sports_skills.kalshi._connector as kalshi
import sports_skills.markets._connector as markets

START = datetime(2026, 12, 28, 1, 30, tzinfo=timezone.utc)
HOME = {"abbrev": "GS", "name": "Golden State Warriors", "location": "Golden State"}
AWAY = {"abbrev": "MIN", "name": "Minnesota Timberwolves", "location": "Minnesota"}
FRAME = {"teams": {"home": HOME, "away": AWAY}, "game_clock": "Final", "game_state": "post", "start_utc": START, "names": {}}


def _sides(event, *codes):
    return [
        {"ticker": f"{event}-{code}", "event_ticker": event, "title": f"{code} wins", "status": "finalized", "last_price_dollars": "0.9900"}
        for code in codes
    ]


def _resolve(state="post", closed=None, status="any"):
    asked = []

    def request(path, params=None, ttl=0):
        asked.append(params)
        return closed if closed is not None else {"markets": _sides("KXNBAGAME-26DEC27MINGSW", "MIN", "GSW"), "cursor": ""}

    with (
        patch.object(markets, "_espn_game_frame", return_value=({**FRAME, "game_state": state}, "")),
        patch.object(kalshi, "_request", side_effect=request),
        patch.object(markets, "_kalshi_game_search", return_value=[]) as search,
    ):
        result = markets.resolve_game_market({"params": {"sport": "nba", "event_id": "401910204", "status": status}})
    return result, asked, search


def test_a_finished_game_takes_one_read():
    result, asked, search = _resolve()
    assert result["data"]["kalshi_ticker"] == "KXNBAGAME-26DEC27MINGSW-GSW"
    assert [(a["series_ticker"], a["min_close_ts"], a["max_close_ts"]) for a in asked] == [
        ("KXNBAGAME", int(START.timestamp()), int(START.timestamp()) + 86400)
    ]
    search.assert_not_called()


@pytest.mark.parametrize("closed", [{"markets": [], "cursor": ""}, {"error": True, "message": "HTTP 429"}])
def test_the_list_is_searched_when_that_read_lacks_the_game(closed):
    _, _, search = _resolve(closed=closed)
    assert search.call_count == 3


@pytest.mark.parametrize(("state", "status"), [("in", "any"), ("post", "open")])
def test_an_open_market_is_searched_as_before(state, status):
    _, asked, search = _resolve(state=state, status=status)
    assert asked == [] and search.called
