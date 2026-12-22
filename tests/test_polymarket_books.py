"""Polymarket order books are read together, in the same shape as one book alone."""

import json
from unittest.mock import patch

from sports_skills.polymarket import _connector as polymarket


def _raw(token_id):
    return {
        "asset_id": token_id,
        "timestamp": "1797916495346",
        "bids": [{"price": "0.35", "size": "10"}, {"price": "0.36", "size": "20"}],
        "asks": [{"price": "0.40", "size": "5"}, {"price": "0.37", "size": "30"}],
    }


def test_a_hundred_books_per_request_and_the_shape_of_a_single_book():
    asked = []

    def fetch(url, rate_limiter, body=None):
        if body is None:
            return json.dumps(_raw("7")).encode(), None
        assert url.endswith("/books")
        asked.append([row["token_id"] for row in json.loads(body)])
        return json.dumps([_raw(token_id) for token_id in asked[-1] if token_id != "9"]).encode(), None

    ids = [str(n) for n in range(150)]
    with patch.object(polymarket, "_live_http_fetch", side_effect=fetch):
        books = polymarket.market_orderbooks(ids)
        alone = polymarket.get_order_book({"params": {"token_id": "7"}})["data"]
    assert [len(chunk) for chunk in asked] == [100, 50]
    assert set(books) == set(ids) - {"9"}
    assert books["7"] == alone and alone["best_ask"] == 0.37 and alone["asks"][0] == {"price": 0.37, "size": 30.0}


def test_a_failed_request_leaves_its_books_out():
    def fetch(url, rate_limiter, body=None):
        return None, {"error": True, "status_code": 503, "message": "busy"}

    with patch.object(polymarket, "_live_http_fetch", side_effect=fetch):
        assert polymarket.market_orderbooks(["901", "902"]) == {}
