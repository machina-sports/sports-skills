"""A market priced from its order book describes that book: its spread is of the same read as its prices.

The listings and books are Polymarket's for Dallas at Golden State on Dec 22, 2026, as read that night.
"""

import hashlib
import io
import json
import urllib.error
import urllib.request

import pytest

from sports_skills import polymarket
from sports_skills.polymarket import _connector as connector

LISTED_AT = "2026-12-23T05:21:30.121248Z"


def _listed(ident, question, outcomes, prices, tokens, bid, ask, spread):
    return {
        "id": ident,
        "question": question,
        "active": True,
        "closed": False,
        "acceptingOrders": True,
        "enableOrderBook": True,
        "outcomes": json.dumps(outcomes),
        "outcomePrices": json.dumps(prices),
        "clobTokenIds": json.dumps(tokens),
        "bestBid": bid,
        "bestAsk": ask,
        "spread": spread,
        "updatedAt": LISTED_AT,
    }


TOKEN = "851403851565441892395949078683962887799762560695037540230327158464632061952"
WIDE_TOKEN = "704921788836230172151636759015030181204891727876949909962794721180699852800"
LISTED = {
    # Listed at 0.70 and 0.71 while its book was at 0.67 and 0.69.
    "7978040": _listed("7978040", "Spread: Mavericks (-8.5)", ["Mavericks", "Warriors"], ["0.705", "0.295"], [TOKEN, TOKEN[:-1] + "3"], 0.7, 0.71, 0.01),
    # Listed at 0.61 and 0.63 while its book was at 0.58 and 0.59.
    "7978052": _listed(
        "7978052",
        "Spread: Mavericks (-10.5)",
        ["Mavericks", "Warriors"],
        ["0.62", "0.38"],
        [
            "474870880963179278197080773375690619727000924401122507832379156873684713472",
            "474870880963179278197080773375690619727000924401122507832379156873684713473",
        ],
        0.61,
        0.63,
        0.02,
    ),
    # Its book, at 0.09 and 0.44, is too wide to price from.
    "7977977": _listed(
        "7977977",
        "Zaccharie Risacher: Assists O/U 1.5",
        ["Yes", "No"],
        ["0.245", "0.755"],
        [WIDE_TOKEN, WIDE_TOKEN[:-1] + "1"],
        0.09,
        0.4,
        0.31,
    ),
}
BOOKS = {
    TOKEN: {"BUY": "0.67", "SELL": "0.69"},
    "474870880963179278197080773375690619727000924401122507832379156873684713472": {"BUY": "0.58", "SELL": "0.59"},
    WIDE_TOKEN: {"BUY": "0.09", "SELL": "0.44"},
}


class _Reply(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


@pytest.fixture
def wire(monkeypatch):
    """``urlopen`` answering with the listings and books above; ``sent`` is every request, ``books`` the replies."""
    state = {"sent": [], "books": dict(BOOKS), "refuse_books": False}

    def urlopen(request, timeout=None, context=None):
        url = request.full_url
        body = json.loads(request.data) if request.data else None
        state["sent"].append((url, body))
        if url.endswith("/prices"):
            if state["refuse_books"]:
                raise urllib.error.HTTPError(url, 503, "unavailable", {}, io.BytesIO(b"busy"))
            touches = {row["token_id"]: state["books"][row["token_id"]] for row in body if row["token_id"] in state["books"]}
            return _Reply(json.dumps(touches).encode())
        ident = url.split("/markets/")[1].split("?")[0]
        return _Reply(json.dumps(LISTED[ident]).encode())

    monkeypatch.setattr(connector, "_cache", {})
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(connector._clob_rate_limiter, "acquire", lambda: None)
    monkeypatch.setattr(connector._gamma_rate_limiter, "acquire", lambda: None)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return state


def _details(ident):
    market = polymarket.get_market_details(market_id=ident)["data"]
    return market["spread"], [(o["price"], o.get("buy_price")) for o in market["outcomes"]], market["price_at"]


def test_a_market_priced_from_its_book_has_that_books_spread(wire):
    """Dallas -8.5 showed the book's 0.68 beside the listing's spread of 0.01; the book was 0.02 wide."""
    spread, prices, price_at = _details("7978040")
    assert (spread, prices) == (0.02, [(0.68, 0.69), (0.32, 0.33)])
    assert price_at != LISTED_AT
    # The spread comes with the read: one request for the listing and one for the book, as before.
    assert [url.rsplit("/", 1)[-1].split("?")[0] for url, _ in wire["sent"]] == ["7978040", "prices"]


def test_a_book_too_wide_keeps_the_listings_price_spread_and_time_together(wire):
    """The book read was 0.09 and 0.44, 0.35 wide: the listing's price stays, with its spread of 0.31 and its time."""
    spread, prices, price_at = _details("7977977")
    assert (spread, prices, price_at) == (0.31, [(0.245, None), (0.755, None)], LISTED_AT)
    (_, listing), (_, book) = wire["sent"]
    assert listing is None and book == [{"token_id": WIDE_TOKEN, "side": "BUY"}, {"token_id": WIDE_TOKEN, "side": "SELL"}]


def test_a_failed_book_read_keeps_the_listings_price_spread_and_time_together(wire):
    wire["refuse_books"] = True
    assert _details("7978040") == (0.01, [(0.705, 0.71), (0.295, 0.3)], LISTED_AT)
    assert len(wire["sent"]) == 2


def test_each_recorded_book_read_replays_its_own_reply(wire, monkeypatch, tmp_path):
    """Every book read went to one entry: replayed, a market got another market's reply and lost its book's price."""
    monkeypatch.setenv("SPORTS_SKILLS_REPLAY_DIR", str(tmp_path))
    monkeypatch.setenv("SPORTS_SKILLS_REPLAY", "record")
    recorded = [_details(ident)[1] for ident in ("7978040", "7978052")]
    assert recorded == [[(0.68, 0.69), (0.32, 0.33)], [(0.585, 0.59), (0.415, 0.42)]]
    assert len(wire["sent"]) == 4

    monkeypatch.setenv("SPORTS_SKILLS_REPLAY", "replay")
    monkeypatch.setattr(connector, "_cache", {})
    assert [_details(ident)[1] for ident in ("7978040", "7978052")] == recorded
    assert len(wire["sent"]) == 4  # nothing is sent on replay


def test_a_book_read_not_recorded_is_a_miss_not_another_reads_reply(wire, monkeypatch, tmp_path):
    monkeypatch.setenv("SPORTS_SKILLS_REPLAY_DIR", str(tmp_path))
    monkeypatch.setenv("SPORTS_SKILLS_REPLAY", "record")
    _details("7978040")
    wire["refuse_books"] = True  # its listing is recorded, and its book read, refused, is not
    _details("7978052")
    for mode in ("replay", "fill"):
        monkeypatch.setenv("SPORTS_SKILLS_REPLAY", mode)
        monkeypatch.setattr(connector, "_cache", {})
        assert _details("7978052") == (0.02, [(0.62, 0.63), (0.38, 0.39)], LISTED_AT)
    # Fill read the book again, the one request not recorded; replay sent nothing.
    assert len(wire["sent"]) == 5


def test_a_recorded_book_read_is_named_by_its_body(wire, monkeypatch, tmp_path):
    monkeypatch.setenv("SPORTS_SKILLS_REPLAY_DIR", str(tmp_path))
    monkeypatch.setenv("SPORTS_SKILLS_REPLAY", "record")
    for ident in ("7978040", "7978052"):
        _details(ident)
    entries = [json.loads(path.read_text()) for path in tmp_path.rglob("*.json")]
    books = sorted(e["url"] for e in entries if "/prices" in e["url"])
    sent = sorted(hashlib.sha256(json.dumps(body).encode()).hexdigest() for url, body in wire["sent"] if body)
    assert books == [f"{connector.CLOB_BASE_URL}/prices#{digest}" for digest in sent] and len(set(sent)) == 2
