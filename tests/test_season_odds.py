"""markets.get_season_odds: the best bids for a title, a conference or a season award."""

import json
import threading
import time as _time
import urllib.parse

import pytest

from sports_skills import markets
from sports_skills.cli import _REGISTRY
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector
from sports_skills.markets._connector import _CHAMPION_WORDS, _SEASON_MARKET_WORDS, SEASON_ODDS_SERIES


def _row(event, name, yes, no, **extra):
    """One runner of ``event``; ``yes``/``no`` are best bids in dollars, as Kalshi lists them."""
    return {
        "ticker": f"{event}-{name.split()[-1].upper()}",
        "event_ticker": event,
        "title": f"Will {name} win?",
        "yes_sub_title": name,
        "status": "active",
        "yes_bid_dollars": yes,
        "no_bid_dollars": no,
        **extra,
    }


def _event(series, season, title, rows, sub_title=None):
    ticker = f"{series}-{season}"
    return {
        "event_ticker": ticker,
        "series_ticker": series,
        "title": title,
        "sub_title": sub_title or f"20{int(season) - 1}-{season} season",
        "markets": [_row(ticker, *row[:3], **(row[3] if len(row) > 3 else {})) for row in rows],
    }


@pytest.fixture
def wire(monkeypatch):
    """Kalshi at its transport: ``wire[series]`` is that list's pages, each a reply dict or an HTTP error code."""
    pages, asked = {}, []

    def fetch(url, **kwargs):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        series = query["series_ticker"][0]
        asked.append(series)
        listing = pages.get(series, [{"events": [], "cursor": ""}])
        page = listing[min(sum(1 for s in asked if s == series) - 1, len(listing) - 1)]
        if isinstance(page, int):
            return None, {"error": True, "status_code": page, "message": f"HTTP {page}"}
        return json.dumps(page).encode(), None

    monkeypatch.setattr(kalshi, "_cache", {})
    monkeypatch.setattr(connector, "_season_gaps", {})
    monkeypatch.setattr(kalshi, "_http_fetch", fetch)
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    pages["asked"] = asked
    return pages


def _listed(*events):
    return [{"events": list(events), "cursor": ""}]


def _rows(result):
    return [[(m["name"], m["yes_price"]) for m in event["markets"]] for event in result["data"]["kalshi"]]


MVP = [
    ("Longshot Guy", "0.0000", "0.9900"),
    ("Luka Doncic", "0.2500", "0.7400"),
    ("Victor Wembanyama", "0.6800", "0.3100"),
]


def test_an_award_is_read_from_its_own_market_and_says_what_its_numbers_are(wire):
    wire["KXNBAMVP"] = _listed(_event("KXNBAMVP", "27", "Pro Basketball MVP Winner", MVP))
    result = markets.get_season_odds(sport="nba", market="MVP")
    assert result["status"] is True
    assert wire["asked"] == ["KXNBAMVP"]
    (event,) = result["data"]["kalshi"]
    assert event["season"] == "2026-27 season"
    assert (event["names_listed"], event["names_bid"]) == (3, 2)
    assert _rows(result) == [[("Victor Wembanyama", 68), ("Luka Doncic", 25)]]
    assert event["markets"][0]["title"] == "Pro Basketball MVP Winner: Victor Wembanyama"
    assert result["message"] == (
        "Pro Basketball MVP Winner (2026-27 season): Victor Wembanyama leads with a best bid of 68 cents; "
        "top 2 of 2 names with a bid. Prices are best bids in cents."
    )
    assert "chance" not in result["message"]
    assert connector._cacheable_odds(result)


def test_both_sides_keep_the_tenths_kalshi_quotes_and_rank_by_them(wire):
    rows = [
        ("Nathan MacKinnon", "0.0660", "0.9340"),
        ("Connor McDavid", "0.0670", "0.0630"),
        ("Cale Makar", "0.0600", "0.9980"),
    ]
    wire["KXNHLHART"] = _listed(_event("KXNHLHART", "27", "NHL Hart Memorial Trophy", rows))
    result = markets.get_season_odds(sport="nhl", market="hart")
    prices = [(m["name"], m["yes_price"], m["no_price"]) for m in result["data"]["kalshi"][0]["markets"]]
    assert prices == [("Connor McDavid", 6.7, 6.3), ("Nathan MacKinnon", 6.6, 93.4), ("Cale Makar", 6, 99.8)]


def test_only_the_leading_ten_of_each_season_are_shown_and_the_rest_are_counted(wire):
    rows = [(f"Team {i}", f"0.{i:02d}00", f"0.{99 - i:02d}00") for i in range(1, 21)]
    wire["KXSB"] = _listed(_event("KXSB", "27", "Pro Football Champion", rows))
    result = markets.get_season_odds(sport="nfl")
    assert [price for _, price in _rows(result)[0]] == [20, 19, 18, 17, 16, 15, 14, 13, 12, 11]
    assert result["data"]["kalshi"][0]["names_bid"] == 20
    assert "top 10 of 20 names with a bid" in result["message"]


def test_the_favourite_past_the_thousandth_name_is_found(wire):
    rows = [(f"Player {i}", "0.0000", "0.9900") for i in range(1000)] + [("Real Favourite", "0.9900", "0.0100")]
    event = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", rows)
    for i, row in enumerate(event["markets"]):
        row["ticker"] = f"KXNBAMVP-27-P{i}"
    wire["KXNBAMVP"] = _listed(event)
    assert _rows(markets.get_season_odds(sport="nba", market="mvp")) == [[("Real Favourite", 99)]]


def test_a_season_past_the_thousandth_event_is_found(wire):
    # Kalshi keeps settled events listed; a cut at 1000 events would read "not open now".
    old = [
        _event("KXNBA", f"{i:04d}", "Old Champion", [("Old Team", "0.9900", "0.0100", {"status": "finalized"})])
        for i in range(1000)
    ]
    new = _event("KXNBA", "9927", "2027 Pro Basketball Champion", [("Boston", "0.2000", "0.7900")], sub_title="2026-27")
    pages = [{"events": old[i : i + 200], "cursor": f"p{i}"} for i in range(0, 1000, 200)]
    wire["KXNBA"] = [*pages, {"events": [new], "cursor": ""}]
    assert _rows(markets.get_season_odds(sport="nba")) == [[("Boston", 20)]]


class TestTwoSeasonsOpenAtOnce:
    """Next season's market can open before this one settles: they must not read as one list."""

    def test_each_season_is_its_own_list_named_by_its_season(self, wire):
        wire["KXNBAMVP"] = _listed(
            _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", [("Victor Wembanyama", "0.2500", "0.7300")]),
            _event("KXNBAMVP", "26", "Pro Basketball MVP Winner", [("Shai Gilgeous-Alexander", "0.9500", "0.0400")]),
        )
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert [e["season"] for e in result["data"]["kalshi"]] == ["2025-26 season", "2026-27 season"]
        assert _rows(result) == [[("Shai Gilgeous-Alexander", 95)], [("Victor Wembanyama", 25)]]
        assert result["message"].startswith(
            "Pro Basketball MVP Winner (2025-26 season): Shai Gilgeous-Alexander leads with a best bid of 95 cents"
        )
        assert "(2026-27 season): Victor Wembanyama leads with a best bid of 25 cents" in result["message"]

    def test_without_a_sub_title_the_season_is_the_ticker_suffix(self, wire):
        event = _event("KXNBA", "27", "Pro Basketball Champion", [("Boston", "0.1000", "0.8900")])
        del event["sub_title"]
        wire["KXNBA"] = _listed(event)
        assert markets.get_season_odds(sport="nba")["data"]["kalshi"][0]["season"] == "27"


@pytest.mark.parametrize(
    "sport, market, series",
    [
        ("nba", None, "KXNBA"),
        ("nba", "", "KXNBA"),
        ("nba", "title", "KXNBA"),
        ("nba", "NBA Finals", "KXNBA"),
        ("nfl", "Super Bowl", "KXSB"),
        ("nhl", "stanley-cup", "KXNHL"),
        ("nhl", "Hart", "KXNHLHART"),
        ("nba", "West", "KXNBAWEST"),
        ("nfl", "AFC", "KXNFLAFCCHAMP"),
        ("nfl", "offensive rookie", "KXNFLOROTY"),
        ("mlb", "World Series", "KXMLB"),
        ("cbb", "March Madness", "KXMARMAD"),
        ("cfb", "Heisman", "KXHEISMAN"),
        ("premier-league", "champion", "KXPREMIERLEAGUE"),
        ("f1", "constructors", "KXF1CONSTRUCTORS"),
        ("f1", "drivers", "KXF1"),
    ],
)
def test_the_market_is_named_the_way_people_say_it(wire, sport, market, series):
    markets.get_season_odds(sport=sport, market=market)
    assert wire["asked"] == [series]


EVERY_WORD = sorted(
    {key for keys in SEASON_ODDS_SERIES.values() for key in keys}
    | {word for words in _SEASON_MARKET_WORDS.values() for word in words}
    | set(_CHAMPION_WORDS)
)


@pytest.mark.parametrize("sport", sorted(SEASON_ODDS_SERIES))
def test_every_market_word_is_read_only_inside_its_own_sport(wire, sport):
    own = {**{word: "champion" for word in _CHAMPION_WORDS}, **_SEASON_MARKET_WORDS.get(sport, {})}
    own.update({key: key for key in SEASON_ODDS_SERIES[sport]})
    assert set(own.values()) <= set(SEASON_ODDS_SERIES[sport]), "a word names a market its sport does not have"
    for word in EVERY_WORD:
        wire["asked"].clear()
        kalshi._cache.clear()
        result = markets.get_season_odds(sport=sport, market=word.replace("_", " "))
        if word in own:
            assert wire["asked"] == [SEASON_ODDS_SERIES[sport][own[word]]], word
        else:
            assert result["status"] is False and wire["asked"] == [], word
            assert result["message"].endswith(f"Use one of: {', '.join(SEASON_ODDS_SERIES[sport])}.")


class _SaysMvp:
    def __str__(self):
        return "mvp"


@pytest.mark.parametrize("market", [False, [], 0, 1.5, {"mvp": True}, _SaysMvp(), "Super Bowl", "best dunk"])
def test_a_market_that_is_not_the_sports_own_is_refused_before_any_read(wire, market):
    result = connector.get_season_odds({"params": {"sport": "nba", "market": market}})
    assert result["status"] is False
    assert "Use one of: champion, east, west, mvp" in result["message"]
    assert wire["asked"] == []


def test_an_unknown_sport_is_refused(wire):
    assert markets.get_season_odds(sport="curling")["status"] is False
    assert wire["asked"] == []


class TestNotOpenIsSaidOnlyOfAWholeCleanRead:
    def test_no_open_season_on_a_whole_read(self, wire):
        result = markets.get_season_odds(sport="mlb")
        assert result["status"] is True and result["data"]["kalshi"] == []
        assert result["message"] == "Kalshi's mlb champion market is not open now."
        assert result["data"]["complete"] is True
        assert connector._cacheable_odds(result)

    @pytest.mark.parametrize(
        "extra",
        [{"status": "finalized"}, {"status": "closed"}, {"result": "no"}, {"close_time": "2024-01-01T00:00:00Z"}],
    )
    def test_settled_or_closed_rows_are_not_an_open_market(self, wire, extra):
        wire["KXNBAMVP"] = _listed(
            _event("KXNBAMVP", "26", "Pro Basketball MVP Winner", [("Old Winner", "0.9900", "0.0100", extra)])
        )
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["message"] == "Kalshi's nba mvp market is not open now."

    def test_a_row_open_until_later_is_kept(self, wire):
        rows = [("Victor Wembanyama", "0.6800", "0.3100", {"close_time": "2099-06-01T00:00:00Z"})]
        wire["KXNBAMVP"] = _listed(_event("KXNBAMVP", "27", "Pro Basketball MVP Winner", rows))
        assert _rows(markets.get_season_odds(sport="nba", market="mvp")) == [[("Victor Wembanyama", 68)]]

    def test_a_listed_market_without_bids_says_so_and_shows_the_asks(self, wire):
        rows = [
            ("Ben Johnson", "0.0000", "0.9500", {"yes_ask_dollars": "0.0500"}),
            ("Dan Campbell", "0.0000", "0.9100", {"yes_ask_dollars": "0.0900"}),
            ("Nobody Sells", "0.0000", "0.9900", {"yes_ask_dollars": "1.0000"}),
        ]
        wire["KXNFLCOTY"] = _listed(_event("KXNFLCOTY", "27", "Coach of the Year Winner?", rows))
        result = markets.get_season_odds(sport="nfl", market="coach")
        assert result["status"] is True
        assert "not open" not in result["message"]
        assert result["message"].startswith("Coach of the Year Winner (2026-27 season): listed, no bids now (3 names)")
        shown = result["data"]["kalshi"][0]["markets"]
        assert [(m["name"], m["yes_price"], m["yes_ask"]) for m in shown] == [
            ("Dan Campbell", 0, 9),
            ("Ben Johnson", 0, 5),
        ]


EVENT = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", [("Victor Wembanyama", "0.6800", "0.3100")])


class TestAReadNotWholeIsSaid:
    """A list Kalshi did not give whole may hold the favourite: no favourite and no "not open" from it."""

    @pytest.mark.parametrize(
        "pages, why",
        [
            ([503], "KXNBAMVP failed: HTTP 503"),
            ([{"events": [EVENT], "cursor": "p2"}, 503], "after its first page) failed: HTTP 503"),
            ([{"events": [], "cursor": "p2"}, 429], "KXNBAMVP failed: HTTP 429"),
            ([{"events": [EVENT], "cursor": "same"}], "repeated a page cursor"),
            ([{"message": "unavailable"}], "no events list"),
            ([{"events": None, "cursor": ""}], "no events list"),
        ],
    )
    def test_a_failed_cut_or_malformed_read_is_an_error_that_names_the_gap(self, wire, pages, why):
        wire["KXNBAMVP"] = pages
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["status"] is False
        assert why in result["message"] and "no favourite is given" in result["message"]
        assert "not open" not in result["message"]
        assert result["data"]["kalshi"] == [] and result["data"]["complete"] is False
        assert not connector._cacheable_odds(result)

    def test_a_listing_past_its_page_bound_is_cut_and_said(self, wire):
        wire["KXNBAMVP"] = [{"events": [EVENT], "cursor": f"p{i}"} for i in range(kalshi._MAX_LISTING_PAGES + 1)]
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["status"] is False and f"stopped after {kalshi._MAX_LISTING_PAGES} pages" in result["message"]
        assert result["data"]["truncated_series"] == ["KXNBAMVP"]
        assert len(wire["asked"]) == kalshi._MAX_LISTING_PAGES

    @pytest.mark.parametrize(
        "pages, kept", [([503], False), ([{"events": [EVENT], "cursor": "same"}], False), (None, True)]
    )
    def test_only_a_whole_clean_read_is_kept_by_the_odds_cache(self, wire, monkeypatch, pages, kept):
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
        stored = []
        monkeypatch.setattr(connector._shared_cache, "get_or_wait", lambda key, wait=None: None)
        monkeypatch.setattr(
            connector._shared_cache,
            "put",
            lambda key, value, ttl: stored.append(key) if key.startswith("markets:v") else None,
        )
        monkeypatch.setattr(connector._shared_cache, "release", lambda key: None)
        wire["KXNBAMVP"] = pages or _listed(EVENT)
        markets.get_season_odds(sport="nba", market="mvp")
        assert bool(stored) is kept


class TestEveryRowMustBelong:
    def test_another_series_event_is_not_read(self, wire):
        wire["KXNBAMVP"] = _listed(
            _event("KXNHLHART", "27", "NHL Hart Memorial Trophy", [("Connor McDavid", "0.9300", "0.0630")])
        )
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["status"] is False and "'KXNHLHART-27' is not in KXNBAMVP" in result["message"]
        assert result["data"]["kalshi"] == []

    def test_an_event_of_another_series_without_its_series_field_is_not_read(self, wire):
        event = _event("KXNHLHART", "27", "NHL Hart Memorial Trophy", [("Connor McDavid", "0.9300", "0.0630")])
        del event["series_ticker"]
        wire["KXNBAMVP"] = _listed(event)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["status"] is False and result["data"]["kalshi"] == []

    def test_an_event_that_says_another_series_is_not_read(self, wire):
        event = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", [("Victor Wembanyama", "0.6800", "0.3100")])
        event["series_ticker"] = "KXNBAROY"
        wire["KXNBAMVP"] = _listed(event)
        assert markets.get_season_odds(sport="nba", market="mvp")["data"]["kalshi"] == []

    def test_a_row_of_another_event_is_dropped_and_named(self, wire):
        event = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", MVP)
        event["markets"][1]["ticker"] = "KXNHLHART-27-CMCDAVID"
        wire["KXNBAMVP"] = _listed(event)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert _rows(result) == [[("Victor Wembanyama", 68)]]
        assert result["data"]["warnings"] == ["'KXNHLHART-27-CMCDAVID' is not a row of KXNBAMVP-27"]
        assert not connector._cacheable_odds(result)

    def test_a_market_listed_twice_is_counted_once_and_named(self, wire):
        event = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", MVP)
        copy = _event("KXNBAMVP", "28", "Pro Basketball MVP Winner", [("Victor Wembanyama", "0.5000", "0.5000")])
        copy["markets"][0]["ticker"] = event["markets"][2]["ticker"]
        event["markets"].append(dict(event["markets"][2]))
        wire["KXNBAMVP"] = _listed(event, copy)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["data"]["kalshi"][0]["names_bid"] == 2
        assert result["data"]["warnings"].count("KXNBAMVP-27-WEMBANYAMA is listed twice; counted once") == 1
        assert any("is not a row of KXNBAMVP-28" in w for w in result["data"]["warnings"])

    def test_a_market_listed_twice_with_two_prices_is_not_read(self, wire):
        event = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", MVP)
        event["markets"].append(dict(event["markets"][2], yes_bid_dollars="0.1000"))
        wire["KXNBAMVP"] = _listed(event)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert _rows(result) == [[("Luka Doncic", 25)]]
        assert result["data"]["warnings"] == ["KXNBAMVP-27-WEMBANYAMA is listed twice with different quotes; not read"]
        assert not connector._cacheable_odds(result)

    @pytest.mark.parametrize(
        "quote",
        [
            {"no_bid_dollars": "-0.1020"},
            {"yes_bid_dollars": "1.0000"},
            {"yes_bid_dollars": "1.2000"},
            {"yes_bid_dollars": "NaN"},
        ],
    )
    def test_a_quote_that_is_no_price_makes_its_row_unusable_and_named(self, wire, quote):
        event = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", MVP)
        event["markets"][2].update(quote)
        wire["KXNBAMVP"] = _listed(event)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert _rows(result) == [[("Luka Doncic", 25)]]
        assert result["data"]["warnings"] == ["KXNBAMVP-27-WEMBANYAMA has a bid of 100 or a quote outside 0-100 cents"]

    def test_the_runner_is_who_the_row_is_for_not_who_its_title_names(self, wire):
        event = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", [("Victor Wembanyama", "0.6800", "0.3100")])
        event["markets"][0]["title"] = "Will Luka Doncic win MVP?"
        wire["KXNBAMVP"] = _listed(event)
        (row,) = markets.get_season_odds(sport="nba", market="mvp")["data"]["kalshi"][0]["markets"]
        assert (row["name"], row["title"]) == ("Victor Wembanyama", "Pro Basketball MVP Winner: Victor Wembanyama")
        assert "Luka" not in json.dumps(row)

    def test_a_row_without_a_runner_keeps_its_title(self, wire):
        event = _event("KXNBA", "27", "Pro Basketball Champion", [("Boston", "0.1000", "0.8900")])
        del event["markets"][0]["yes_sub_title"]
        wire["KXNBA"] = _listed(event)
        assert _rows(markets.get_season_odds(sport="nba")) == [[("Will Boston win?", 10)]]

    def test_the_dollar_quote_wins_over_a_stale_cent_field(self, wire):
        event = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", [("Victor Wembanyama", "0.0660", "0.9220")])
        event["markets"][0]["yes_bid"] = 7
        wire["KXNBAMVP"] = _listed(event)
        assert _rows(markets.get_season_odds(sport="nba", market="mvp")) == [[("Victor Wembanyama", 6.6)]]


def test_the_command_line_has_it():
    assert _REGISTRY["markets"]["get_season_odds"] == {"required": ["sport"], "optional": ["market"]}


def test_every_sport_has_a_champion():
    assert all("champion" in series for series in SEASON_ODDS_SERIES.values())


def test_the_first_line_says_what_the_numbers_are():
    # An agent reads only the first line when it picks a command.
    first = markets.get_season_odds.__doc__.splitlines()[0]
    assert "best bids" in first and "top 10 per season" in first and "MVP" in first and "champion" in first


def test_the_docstring_lists_every_market_the_error_lists():
    doc = markets.get_season_odds.__doc__
    missing = {key for keys in SEASON_ODDS_SERIES.values() for key in keys if f'"{key}"' not in doc}
    assert not missing


WEMBY = ("Victor Wembanyama", "0.6800", "0.3100")
LUKA = ("Luka Doncic", "0.2100", "0.7800")


def _mvp(*rows):
    return _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", rows)


class TestAMalformedRowIsUnusableAndNamed:
    """One bad row is skipped and named; the others still answer, and nothing raises or is cached."""

    @pytest.mark.parametrize(
        "extra, why",
        [
            ({"close_time": "yesterday"}, "close time that is not a time"),
            ({"close_time": 1798000000}, "close time that is not a time"),
            ({"yes_bid_dollars": "sNaN"}, "quote outside 0-100"),
            ({"yes_bid_dollars": "1e1000000"}, "quote outside 0-100"),
            ({"no_bid_dollars": "1.0000"}, "bid of 100"),
            ({"yes_bid_dollars": "1.0000"}, "bid of 100"),
            ({"no_ask_dollars": "1.0500"}, "quote outside 0-100"),
            ({"no_ask_dollars": "-0.0100"}, "quote outside 0-100"),
            ({"event_ticker": "KXNBAMVP-28"}, "is not a row of KXNBAMVP-27"),
            ({"ticker": "KXNBAMVP-27-"}, "is not a row of KXNBAMVP-27"),
            ({"ticker": "KXNBAMVP-27-28-A", "event_ticker": "KXNBAMVP-27-28"}, "is not a row of KXNBAMVP-27"),
            ({"yes_sub_title": None, "title": None}, "names no one"),
            ({"yes_sub_title": " ", "title": "  "}, "names no one"),
        ],
    )
    def test_the_bad_row_is_named_and_the_rest_answer(self, wire, monkeypatch, extra, why):
        event = _mvp(WEMBY, LUKA)
        event["markets"][0].update(extra)
        wire["KXNBAMVP"] = _listed(event)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["status"] is True and _rows(result) == [[("Luka Doncic", 21)]]
        assert any(why in warning for warning in result["data"]["warnings"]), result["data"]["warnings"]
        assert result["message"].startswith("Pro Basketball MVP Winner (2026-27 season): Luka Doncic leads")
        assert not connector._cacheable_odds(result)

    def test_a_row_that_is_not_an_object_is_named(self, wire):
        event = _mvp(LUKA)
        event["markets"].insert(0, None)
        wire["KXNBAMVP"] = _listed(event)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert _rows(result) == [[("Luka Doncic", 21)]]
        assert result["data"]["warnings"] == ["row 1 of KXNBAMVP-27 is not a market"]
        assert not connector._cacheable_odds(result)

    def test_a_close_time_without_an_offset_is_utc(self, wire):
        event = _mvp(WEMBY, LUKA)
        event["markets"][0]["close_time"] = "2024-01-01T00:00:00"
        event["markets"][1]["close_time"] = "2999-01-01T00:00:00"
        wire["KXNBAMVP"] = _listed(event)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert _rows(result) == [[("Luka Doncic", 21)]] and "warnings" not in result["data"]

    def test_a_row_closing_this_instant_is_closed(self, wire, monkeypatch):
        now = connector.datetime(2026, 12, 22, 22, tzinfo=connector.ZoneInfo("UTC"))

        class Clock(connector.datetime):
            @classmethod
            def now(cls, tz=None):
                return now

        monkeypatch.setattr(connector, "datetime", Clock)
        event = _mvp(WEMBY, LUKA)
        event["markets"][0]["close_time"] = "2026-12-22T22:00:00Z"
        event["markets"][1]["close_time"] = "2026-12-22T22:00:01Z"
        wire["KXNBAMVP"] = _listed(event)
        assert _rows(markets.get_season_odds(sport="nba", market="mvp")) == [[("Luka Doncic", 21)]]

    def test_no_bid_of_100_on_the_only_row_is_no_answer(self, wire):
        wire["KXNBAMVP"] = _listed(_mvp(("Victor Wembanyama", "0.0000", "1.0000")))
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["status"] is False and "no row that could be read" in result["message"]
        assert "no bids now" not in result["message"]

    def test_a_blank_runner_falls_back_to_a_title(self, wire):
        event = _mvp(WEMBY)
        event["markets"][0]["yes_sub_title"] = "  "
        wire["KXNBAMVP"] = _listed(event)
        assert _rows(markets.get_season_odds(sport="nba", market="mvp")) == [[("Will Victor Wembanyama win?", 68)]]


class TestAMalformedEventOrPageIsAGap:
    """No favourite, status False, never cached, and nothing raises."""

    @pytest.mark.parametrize(
        "page",
        [
            {"events": [None], "cursor": ""},
            {"events": [{"event_ticker": "KXNBAMVP-27", "series_ticker": "KXNBAMVP", "markets": []}], "cursor": ["x"]},
            {"events": [{**_mvp(WEMBY), "markets": None}], "cursor": ""},
            {"events": [{**_mvp(WEMBY), "markets": {"error": True}}], "cursor": ""},
            {"events": [{**_mvp(WEMBY), "event_ticker": None}], "cursor": ""},
            None,
        ],
    )
    def test_the_read_is_said_not_whole(self, wire, page):
        wire["KXNBAMVP"] = [page]
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["status"] is False and result["data"]["complete"] is False
        assert result["data"]["kalshi"] == [] and result["data"]["failed_reasons"]
        assert "not read whole" in result["message"] and "not open" not in result["message"]
        assert not connector._cacheable_odds(result)

    def test_an_exception_from_the_read_is_a_gap(self, wire, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("unexpected")

        monkeypatch.setattr(kalshi, "_fetch_events_paged", boom)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["status"] is False and result["data"]["failed_series"] == ["KXNBAMVP"]
        assert "could not be read (RuntimeError)" in result["message"]


class TestTheMessageStaysShort:
    def test_a_tie_at_the_top_is_said(self, wire):
        wire["KXNBAMVP"] = _listed(
            _mvp(WEMBY, ("Luka Doncic", "0.6800", "0.3100"), ("Nikola Jokic", "0.1000", "0.8900"))
        )
        message = markets.get_season_odds(sport="nba", market="mvp")["message"]
        assert "Victor Wembanyama and Luka Doncic tied at 68 cents; top 3 of 3" in message
        assert "leads" not in message

    def test_many_open_seasons_name_three_and_count_the_rest(self, wire):
        seasons = [_event("KXNBAMVP", str(year), "Pro Basketball MVP Winner", [WEMBY]) for year in range(20, 40)]
        wire["KXNBAMVP"] = _listed(*seasons)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert len(result["data"]["kalshi"]) == 20 and result["message"].count("leads") == 3
        assert "20 seasons open in all, every one in data" in result["message"]
        assert len(result["message"]) < 500

    @pytest.mark.parametrize("market", [10**5000, object()], ids=["huge", "object"])
    def test_an_unprintable_market_is_refused_without_raising(self, wire, market):
        result = markets.get_season_odds(sport="nba", market=market)
        assert result["status"] is False and "Unknown market of type" in result["message"]
        assert wire["asked"] == []


def test_an_answer_stored_before_this_shape_is_not_served(wire, monkeypatch):
    stored = {"status": True, "data": {"sport": "nba", "market": "champion", "kalshi": []}, "message": "old"}
    keys = []

    def get(key, *args, **kwargs):
        keys.append(key)
        return stored if key.startswith("markets:v3:") else None

    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    monkeypatch.setattr(connector._shared_cache, "get_or_wait", get)
    monkeypatch.setattr(connector._shared_cache, "put", lambda *args: None)
    monkeypatch.setattr(connector._shared_cache, "release", lambda *args: None)
    result = markets.get_season_odds(sport="nfl", market="Super Bowl")
    assert result["message"] == "Kalshi's nfl champion market is not open now."
    asked = [key for key in keys if key.startswith("markets:")]
    assert asked and all(key.startswith("markets:v4:get_season_odds:") for key in asked)


def test_the_reference_lists_every_sports_markets():
    from pathlib import Path

    text = (Path(__file__).parents[1] / "skills/markets/references/api-reference.md").read_text()
    rows = {}
    for line in text.split("### `get_season_odds` markets")[1].split("\n\n#")[0].splitlines():
        if line.startswith("| `"):
            sports, keys = (cell.replace("`", "").split(", ") for cell in line.strip("| ").split(" | "))
            rows.update({sport: keys for sport in sports})
    assert rows == {sport: list(keys) for sport, keys in SEASON_ODDS_SERIES.items()}


class TestEachPagesCopyOfAnEventIsChecked:
    """A later page can repeat an event: its copy is checked before the copies are joined."""

    @staticmethod
    def _two_pages(first, second):
        return [{"events": [first], "cursor": "next"}, {"events": [second], "cursor": ""}]

    @pytest.mark.parametrize("markets", [None, {}, "", "absent"], ids=["null", "object", "text", "absent"])
    @pytest.mark.parametrize("order", ["later", "first"])
    def test_a_copy_with_no_list_of_rows_is_a_gap(self, wire, markets, order):
        bad = {**_mvp(LUKA), "markets": markets}
        if markets == "absent":
            del bad["markets"]
        pages = (_mvp(WEMBY), bad) if order == "later" else (bad, _mvp(WEMBY))
        wire["KXNBAMVP"] = self._two_pages(*pages)
        result = markets_call()
        assert result["status"] is False and result["data"]["kalshi"] == [] and result["data"]["complete"] is False
        assert "with no list of rows" in result["message"]
        assert not connector._cacheable_odds(result)

    def test_a_copy_of_another_series_is_named_and_not_read(self, wire):
        other = {**_mvp(("Zed Zulu", "0.9000", "0.0900")), "series_ticker": "KXSB"}
        wire["KXNBAMVP"] = self._two_pages(_mvp(WEMBY), other)
        result = markets_call()
        assert _rows(result) == [[("Victor Wembanyama", 68)]]
        assert result["data"]["warnings"] == ["event 'KXNBAMVP-27' is not in KXNBAMVP"]
        assert not connector._cacheable_odds(result)

    def test_a_row_that_is_not_an_object_on_a_later_copy_is_named(self, wire):
        later = _mvp(LUKA)
        later["markets"].insert(0, None)
        wire["KXNBAMVP"] = self._two_pages(_mvp(WEMBY), later)
        result = markets_call()
        assert _rows(result) == [[("Victor Wembanyama", 68), ("Luka Doncic", 21)]]
        assert result["data"]["warnings"] == ["row 2 of KXNBAMVP-27 is not a market"]

    def test_a_row_the_same_on_both_copies_is_read_once(self, wire):
        wire["KXNBAMVP"] = self._two_pages(_mvp(WEMBY, LUKA), _mvp(WEMBY))
        result = markets_call()
        assert _rows(result) == [[("Victor Wembanyama", 68), ("Luka Doncic", 21)]] and "warnings" not in result["data"]
        assert result["data"]["kalshi"][0]["names_listed"] == 2 and connector._cacheable_odds(result)

    @pytest.mark.parametrize("order", ["later", "first"])
    def test_a_row_priced_two_ways_on_two_copies_is_named_and_not_read(self, wire, order):
        other = _mvp(("Victor Wembanyama", "0.1000", "0.8900"))
        pages = (_mvp(WEMBY, LUKA), other) if order == "later" else (other, _mvp(WEMBY, LUKA))
        wire["KXNBAMVP"] = self._two_pages(*pages)
        result = markets_call()
        assert _rows(result) == [[("Luka Doncic", 21)]]
        assert result["data"]["warnings"] == ["KXNBAMVP-27-WEMBANYAMA is listed twice with different quotes; not read"]
        assert not connector._cacheable_odds(result)

    @pytest.mark.parametrize(
        "bad, why",
        [
            ({"yes_bid_dollars": "0._9"}, "has a bid of 100 or a quote outside 0-100 cents"),
            ({"status": "trading"}, "has no state Kalshi gives a contract"),
            ({"close_time": {}}, "has a close time that is not a time"),
            ({"yes_sub_title": " ", "title": None}, "names no one"),
        ],
    )
    @pytest.mark.parametrize("order", ["later", "first"])
    def test_a_bad_copy_of_a_row_never_replaces_a_good_one(self, wire, bad, why, order):
        """Page 1 A 65 / B 40, page 2 a broken A (or the other way round): A stays 65, the broken copy is named."""
        good = _mvp(("Victor Wembanyama", "0.6500", "0.3400"), ("Luka Doncic", "0.4000", "0.5900"))
        broken = _mvp(WEMBY)
        broken["markets"][0].update(bad)
        wire["KXNBAMVP"] = self._two_pages(good, broken) if order == "later" else self._two_pages(broken, good)
        result = markets_call()
        assert _rows(result) == [[("Victor Wembanyama", 65), ("Luka Doncic", 40)]]
        assert result["data"]["warnings"] == [f"KXNBAMVP-27-WEMBANYAMA {why}"]
        assert not connector._cacheable_odds(result)

    def test_a_copy_of_a_row_that_says_another_event_is_named_and_the_good_one_kept(self, wire):
        broken = _mvp(WEMBY)
        broken["markets"][0]["event_ticker"] = "KXNBAMVP-28"
        wire["KXNBAMVP"] = self._two_pages(_mvp(WEMBY, LUKA), broken)
        result = markets_call()
        assert _rows(result) == [[("Victor Wembanyama", 68), ("Luka Doncic", 21)]]
        assert result["data"]["warnings"] == ["'KXNBAMVP-27-WEMBANYAMA' is not a row of KXNBAMVP-27"]
        assert not connector._cacheable_odds(result)

    def test_a_bad_close_time_is_a_named_row_not_a_gap(self, wire):
        event = _mvp(WEMBY, LUKA)
        event["markets"][0]["close_time"] = {}
        wire["KXNBAMVP"] = _listed(event)
        result = markets_call()
        assert result["status"] is True and _rows(result) == [[("Luka Doncic", 21)]]
        assert result["data"]["warnings"] == ["KXNBAMVP-27-WEMBANYAMA has a close time that is not a time"]

    @pytest.mark.parametrize("pages", [1, 2])
    def test_a_row_under_two_nested_events_is_named_and_not_read(self, wire, pages):
        outer = _mvp(LUKA)
        inner = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", [WEMBY])
        inner["event_ticker"] = "KXNBAMVP-27-X"
        inner["markets"][0].update(ticker="KXNBAMVP-27-X-Y", event_ticker="KXNBAMVP-27-X")
        outer["markets"].append(dict(inner["markets"][0]))
        del outer["markets"][1]["event_ticker"]
        wire["KXNBAMVP"] = _listed(outer, inner) if pages == 1 else self._two_pages(outer, inner)
        result = markets_call()
        assert _rows(result) == [[("Luka Doncic", 21)]]
        assert result["data"]["warnings"] == ["KXNBAMVP-27-X-Y is listed under two events; not read"]
        assert [event["names_listed"] for event in result["data"]["kalshi"]] == [1]
        assert not connector._cacheable_odds(result)


def markets_call():
    return markets.get_season_odds(sport="nba", market="mvp")


def test_a_row_that_closes_while_the_pages_arrive_is_closed(wire, monkeypatch):
    """The clock is read after the pages: a row that closed during the read is not the leader."""
    clock = [connector.datetime(2026, 12, 22, 12, tzinfo=connector.ZoneInfo("UTC"))]

    class Clock(connector.datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    fetch = kalshi._http_fetch

    def slow(url, **kwargs):
        clock[0] += connector.timedelta(seconds=2)
        return fetch(url, **kwargs)

    monkeypatch.setattr(connector, "datetime", Clock)
    monkeypatch.setattr(kalshi, "_http_fetch", slow)
    event = _mvp(WEMBY, LUKA)
    event["markets"][0]["close_time"] = "2026-12-22T12:00:01Z"
    wire["KXNBAMVP"] = _listed(event)
    assert _rows(markets_call()) == [[("Luka Doncic", 21)]]
    assert _rows(markets_call()) == [[("Luka Doncic", 21)]]


class _Clock:
    """Kalshi's clock for its page cache, moved by hand."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def __getattr__(self, name):
        return getattr(_time, name)


@pytest.fixture
def served(monkeypatch):
    """Kalshi at its transport, page by cursor: ``served["pages"][cursor]`` is that page now; sends are counted."""
    state = {"pages": {}, "sent": [], "during": None}

    def fetch(url, **kwargs):
        cursor = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("cursor", [""])[0]
        assert "afresh" not in url  # the afresh key is never sent
        state["sent"].append(cursor)
        page = state["pages"][cursor]
        if state["during"]:
            state["during"](cursor)
        return json.dumps(page).encode(), None

    clock = _Clock()
    monkeypatch.setattr(kalshi, "_cache", {})
    monkeypatch.setattr(connector, "_season_gaps", {})
    monkeypatch.setattr(kalshi, "_http_fetch", fetch)
    monkeypatch.setattr(kalshi, "time", clock)
    monkeypatch.setattr(connector, "time", clock)
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    state["clock"] = clock
    return state


def _pages(*events_per_page):
    """One list over pages "", "p1", "p2", ...: each a list of events."""
    cursors = [""] + [f"p{i}" for i in range(1, len(events_per_page))]
    return {
        cursor: {"events": list(events), "cursor": cursors[n + 1] if n + 1 < len(cursors) else ""}
        for n, (cursor, events) in enumerate(zip(cursors, events_per_page))
    }


def _bad_row(*rows):
    event = _mvp(*rows)
    event["markets"].insert(0, None)
    return event


class TestAPageIsReadAgainOnlyAfterAGap:
    """Nothing is purged: a list read with a gap is read afresh, and stored by no one, for one page lifetime."""

    @pytest.mark.parametrize(
        "bad",
        [
            {"events": [{**_mvp(LUKA), "markets": None}], "cursor": ""},
            {"events": [_mvp(LUKA)], "cursor": 123},
            {"events": [_mvp(LUKA), None], "cursor": ""},
        ],
        ids=["no rows", "cursor", "not an event"],
    )
    def test_the_next_call_reads_the_mended_page(self, served, bad):
        served["pages"] = {"": bad}
        assert markets_call()["status"] is False
        served["pages"] = _pages([_mvp(WEMBY)])
        second = markets_call()
        assert _rows(second) == [[("Victor Wembanyama", 68)]] and "warnings" not in second["data"]
        assert served["sent"] == ["", ""]

    @pytest.mark.parametrize("later", [0, 59])
    def test_every_call_reads_afresh_while_a_broken_page_may_be_cached(self, served, later):
        served["pages"] = {"": {"events": [_mvp(LUKA)], "cursor": 7}}
        assert markets_call()["status"] is False  # the broken page is cached for 60 s
        served["clock"].now += later
        served["pages"] = _pages([_mvp(WEMBY)])
        assert _rows(markets_call()) == [[("Victor Wembanyama", 68)]]
        assert served["sent"] == ["", ""]

    def test_page_one_near_its_end_and_a_broken_page_two_heal_on_the_next_call(self, served):
        served["pages"] = _pages([_mvp(WEMBY)], [_mvp(LUKA)])
        markets_call()  # both pages cached at t = 0
        served["clock"].now += 59
        served["pages"]["p1"] = {"events": [{**_mvp(LUKA), "markets": None}], "cursor": ""}
        kalshi._cache.pop(next(key for key in kalshi._cache if '"cursor": "p1"' in key))

        def slow(cursor):
            served["clock"].now += 2  # page 2 takes 2 s: page 1 is gone by the time it arrives

        served["during"] = slow
        assert markets_call()["status"] is False  # page 1 from the cache, page 2 broken
        served["during"] = None
        served["pages"] = _pages([_mvp(WEMBY)], [_mvp(LUKA)])
        second = markets_call()
        assert _rows(second) == [[("Victor Wembanyama", 68), ("Luka Doncic", 21)]] and "warnings" not in second["data"]
        assert served["sent"] == ["", "p1", "p1", "", "p1"]

    def test_a_gap_drops_no_page_another_read_stored(self, served):
        served["pages"] = _pages([_mvp(WEMBY)], [_mvp(LUKA)])
        markets_call()
        stored = dict(kalshi._cache)
        served["pages"]["p1"] = {"events": [_mvp(LUKA)], "cursor": 7}
        served["clock"].now += 61  # both pages gone: the next call reads them
        assert markets_call()["status"] is False
        assert len(kalshi._cache) == len(stored) and all(key in kalshi._cache for key in stored)
        served["pages"] = _pages([_mvp(WEMBY)], [_mvp(LUKA)])
        served["clock"].now += 61  # the afresh window has ended: the cache is read again
        markets_call()
        markets_call()
        assert served["sent"] == ["", "p1", "", "p1", "", "p1"]

    def test_a_list_read_afresh_is_stored_nowhere(self, served, monkeypatch, tmp_path):
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "on")
        monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
        served["pages"] = {"": {"events": [_mvp(WEMBY)], "cursor": 7}}
        markets_call()
        before = set(kalshi._cache)
        served["pages"] = _pages([_mvp(WEMBY)])
        assert _rows(markets_call()) == [[("Victor Wembanyama", 68)]]
        afresh = [key for key in kalshi._cache if key not in before]
        assert afresh and all(kalshi._cache[key][1] < served["clock"].now for key in afresh)
        assert not any("afresh" in path.read_text() for path in tmp_path.glob("*.json"))

    def test_a_reader_in_another_process_reads_afresh_after_a_gap(self, served, monkeypatch, tmp_path):
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "on")
        monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
        served["pages"] = _pages([_mvp(WEMBY)], [{**_mvp(LUKA), "markets": None}])
        assert markets_call()["status"] is False  # this process: both pages stored, on disk too
        monkeypatch.setattr(kalshi, "_cache", {})  # another process: its own memory
        monkeypatch.setattr(connector, "_season_gaps", {})
        served["pages"] = _pages([_mvp(WEMBY)], [_mvp(LUKA)])
        result = markets_call()
        assert _rows(result) == [[("Victor Wembanyama", 68), ("Luka Doncic", 21)]]
        assert served["sent"] == ["", "p1", "", "p1"]

    def test_a_still_cached_page_two_does_not_override_a_fresh_page_one(self, served):
        served["pages"] = _pages([_mvp(LUKA)], [_mvp(("Victor Wembanyama", "0.1000", "0.8900"))])
        markets_call()
        kalshi._cache.pop(next(key for key in kalshi._cache if '"cursor"' not in key))  # page 1 gone, page 2 kept
        served["pages"][""] = {"events": [_mvp(("Victor Wembanyama", "0.8000", "0.1900"), LUKA)], "cursor": "p1"}
        result = markets_call()
        assert _rows(result) == [[("Luka Doncic", 21)]]
        assert result["data"]["warnings"] == ["KXNBAMVP-27-WEMBANYAMA is listed twice with different quotes; not read"]
        assert not connector._cacheable_odds(result)

    @pytest.mark.parametrize("pages", [1, 2])
    def test_a_row_bad_for_good_costs_one_read_per_page_per_page_lifetime(self, served, pages):
        served["pages"] = _pages([_bad_row(WEMBY)]) if pages == 1 else _pages([_mvp(LUKA)], [_bad_row(WEMBY)])
        for _ in range(5):
            result = markets_call()
            assert result["data"]["warnings"] == [f"row {pages} of KXNBAMVP-27 is not a market"]
            assert not connector._cacheable_odds(result)
            served["clock"].now += 11
        assert len(served["sent"]) == pages
        served["clock"].now += 6  # 61 seconds on: the pages are read again, once
        markets_call()
        markets_call()
        assert len(served["sent"]) == 2 * pages

    def test_two_readers_one_slow_with_a_gap(self, served):
        """A slow reader whose page 2 breaks drops nothing the other reader stored, and the next call heals."""
        served["pages"] = _pages([_mvp(WEMBY)], [_mvp(LUKA)])
        other = {}

        readers = []

        def during(cursor):
            if cursor == "p1":
                served["during"] = None
                readers.append(threading.Thread(target=lambda: other.update(result=markets_call())))
                readers[0].start()
                _time.sleep(0.3)  # the other reader is now waiting for this read of page 2

        served["pages"]["p1"]["cursor"] = 9  # the slow reader's page 2 is broken
        served["during"] = during
        assert markets_call()["status"] is False
        readers[0].join(5)
        assert other["result"]["status"] is False  # it shared the one read of page 2: nothing sent twice
        served["pages"] = _pages([_mvp(WEMBY)], [_mvp(LUKA)])
        assert _rows(markets_call()) == [[("Victor Wembanyama", 68), ("Luka Doncic", 21)]]
        assert served["sent"] == ["", "p1", "", "p1"]

    def test_a_clean_read_stays_cached(self, served):
        served["pages"] = _pages([_mvp(WEMBY)])
        markets_call()
        served["clock"].now += 59
        markets_call()
        assert served["sent"] == [""]

    def test_pages_are_kept_a_minute(self, served):
        served["pages"] = _pages([_mvp(WEMBY)])
        markets_call()
        ((_, expiry),) = kalshi._cache.values()
        assert expiry - served["clock"].now == 60


def test_the_list_read_is_of_open_seasons(wire):
    wire["KXNBAMVP"] = _listed(_mvp(WEMBY))
    seen = []
    fetch = kalshi._http_fetch
    kalshi._http_fetch = lambda url, **kw: seen.append(url) or fetch(url, **kw)
    markets_call()
    (url,) = seen
    assert urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["status"] == ["open"]


def test_the_read_spends_the_budget_of_the_call_it_is_part_of(wire):
    wire["KXNBAMVP"] = [{"events": [_mvp(WEMBY)], "cursor": "p1"}, {"events": [_mvp(LUKA)], "cursor": ""}]
    with kalshi.one_page_budget():
        kalshi._CALL_BUDGET.get().pages = 1
        result = markets_call()
    assert result["status"] is False and "budget of" in result["message"]
    assert len(wire["asked"]) == 1


class TestARowIsReadOnlyAsKalshiWritesIt:
    @pytest.mark.parametrize(
        "extra, why",
        [
            ({"status": None}, "KXNBAMVP-27-WEMBANYAMA has no state Kalshi gives a contract"),
            ({"status": ["active"]}, "KXNBAMVP-27-WEMBANYAMA has no state Kalshi gives a contract"),
            ({"status": "trading"}, "KXNBAMVP-27-WEMBANYAMA has no state Kalshi gives a contract"),
            ({"yes_bid_dollars": "0._9"}, "KXNBAMVP-27-WEMBANYAMA has a bid of 100 or a quote outside 0-100 cents"),
            ({"yes_bid_dollars": " 0.5"}, "KXNBAMVP-27-WEMBANYAMA has a bid of 100 or a quote outside 0-100 cents"),
            ({"yes_bid_dollars": "\uff10.\uff15"}, "KXNBAMVP-27-WEMBANYAMA has a bid of 100 or a quote outside 0-100 cents"),
            ({"yes_bid_dollars": "0.5\u0665"}, "KXNBAMVP-27-WEMBANYAMA has a bid of 100 or a quote outside 0-100 cents"),
            ({"yes_bid_dollars": "0." + "9" * 32}, "KXNBAMVP-27-WEMBANYAMA has a bid of 100 or a quote outside 0-100 cents"),
            ({"yes_bid_dollars": "0.06601"}, "KXNBAMVP-27-WEMBANYAMA has a bid of 100 or a quote outside 0-100 cents"),
            (
                {"yes_ask_dollars": "1." + "0" * 32 + "1"},
                "KXNBAMVP-27-WEMBANYAMA has a bid of 100 or a quote outside 0-100 cents",
            ),
            ({"close_time": "2999-12-22"}, "KXNBAMVP-27-WEMBANYAMA has a close time that is not a time"),
            ({"close_time": "2999-12-22X15:00"}, "KXNBAMVP-27-WEMBANYAMA has a close time that is not a time"),
            ({"yes_sub_title": None, "title": None}, "KXNBAMVP-27-WEMBANYAMA names no one"),
        ],
    )
    def test_the_row_is_named_by_its_ticker(self, wire, extra, why):
        event = _mvp(WEMBY, LUKA)
        event["markets"][0].update(extra)
        wire["KXNBAMVP"] = _listed(event)
        result = markets_call()
        assert _rows(result) == [[("Luka Doncic", 21)]] and result["data"]["warnings"] == [why]

    def test_a_sole_row_with_no_state_is_never_not_open(self, wire):
        event = _mvp(WEMBY)
        del event["markets"][0]["status"]
        wire["KXNBAMVP"] = _listed(event)
        result = markets_call()
        assert result["status"] is False and "not open" not in result["message"]
        assert not connector._cacheable_odds(result)

    def test_rows_without_a_ticker_are_told_apart_by_number(self, wire):
        event = _mvp(WEMBY, LUKA, ("Nikola Jokic", "0.1000", "0.8900"))
        event["markets"][0]["ticker"] = None
        event["markets"][1]["ticker"] = " "
        wire["KXNBAMVP"] = _listed(event)
        result = markets_call()
        assert result["data"]["warnings"] == [
            "row 1 of KXNBAMVP-27 has no ticker",
            "row 2 of KXNBAMVP-27 has no ticker",
        ]

    @pytest.mark.parametrize("ticker", [" ", ""])
    def test_an_event_with_a_blank_ticker_is_a_gap(self, wire, ticker):
        wire["KXNBAMVP"] = _listed({**_mvp(WEMBY), "event_ticker": ticker}, _mvp(LUKA))
        result = markets_call()
        assert result["status"] is False and "with no ticker" in result["message"]

    def test_an_event_with_no_season_in_its_ticker_is_not_in_the_series(self, wire):
        event = _event("KXNBAMVP", "27", "Pro Basketball MVP Winner", [WEMBY])
        event["event_ticker"] = "KXNBAMVP-"
        for row in event["markets"]:
            row.update(ticker="KXNBAMVP--W", event_ticker="KXNBAMVP-")
        wire["KXNBAMVP"] = _listed(event)
        result = markets_call()
        assert result["status"] is False and result["data"]["warnings"] == ["event 'KXNBAMVP-' is not in KXNBAMVP"]

    @pytest.mark.parametrize(
        "field, value", [("title", "  "), ("title", 7), ("sub_title", {"a": 1}), ("sub_title", " ")]
    )
    def test_a_title_or_season_that_is_not_text_falls_back(self, wire, field, value):
        wire["KXNBAMVP"] = _listed({**_mvp(WEMBY), field: value})
        message = markets_call()["message"]
        expected = "KXNBAMVP (2026-27 season)" if field == "title" else "Pro Basketball MVP Winner (27)"
        assert message.startswith(expected + ": Victor Wembanyama leads")

    @pytest.mark.parametrize("sport", [10**5000, object(), None], ids=["huge", "object", "none"])
    def test_a_sport_that_is_not_text_is_refused_without_raising(self, wire, sport):
        result = markets.get_season_odds(sport=sport)
        assert result["status"] is False and "Season odds are read for" in result["message"]
        assert wire["asked"] == []


@pytest.mark.parametrize(
    "dollars, cents",
    [("0.6500", 65), (".2", 20), ("0", 0), ("0.", 0), ("0.9999", 99.99), ("0.0001", 0.01), ("0.0660", 6.6)],
)
def test_a_price_is_read_exactly_as_written(wire, dollars, cents):
    wire["KXNBAMVP"] = _listed(_mvp(("Victor Wembanyama", dollars, "0.0000"), LUKA))
    (event,) = markets_call()["data"]["kalshi"]
    assert {m["name"]: m["yes_price"] for m in event["markets"]}.get("Victor Wembanyama", 0) == cents
