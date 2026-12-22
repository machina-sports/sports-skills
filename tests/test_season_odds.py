"""markets.get_season_odds: the best bids for a title, a conference or a season award."""

import json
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
            lambda key, value, ttl: stored.append(key) if key.startswith("markets:") else None,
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
        event["markets"].append(dict(event["markets"][2], yes_bid_dollars="0.1000"))
        wire["KXNBAMVP"] = _listed(event, copy)
        result = markets.get_season_odds(sport="nba", market="mvp")
        assert result["data"]["kalshi"][0]["names_bid"] == 2
        assert result["data"]["warnings"].count("KXNBAMVP-27-WEMBANYAMA is listed twice; counted once") == 1
        assert any("is not a row of KXNBAMVP-28" in w for w in result["data"]["warnings"])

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
        assert result["data"]["warnings"] == ["KXNBAMVP-27-WEMBANYAMA has a quote outside 0-100 cents"]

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
