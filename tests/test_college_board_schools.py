"""A college contract prices the game of the schools it names, and only that game.

No network: ESPN's and Kalshi's `_http_fetch` serve small payloads in each API's shape.
"""

import json

import pytest

from sports_skills import _espn_base, markets
from sports_skills.kalshi import _connector as kalshi

DAY = "26DEC22"


def _team(side, school, mascot, code):
    """ESPN's competitor. A school of None leaves out ``location``, a mascot of None leaves out ``name``."""
    team = {"id": code, "location": school, "name": mascot, "displayName": f"{school} {mascot}", "abbreviation": code}
    return {"homeAway": side, "team": {key: value for key, value in team.items() if value is not None}}


def _game(event_id, away, home, start="2026-12-23T01:00Z"):
    moneyline = {side: {"close": {"odds": "-110"}} for side in ("home", "away")}
    return {
        "id": str(event_id),
        "date": start,
        "status": {"type": {"name": "STATUS_SCHEDULED"}},
        "competitions": [
            {
                "date": start,
                "competitors": [_team("away", *away), _team("home", *home)],
                "odds": [{"moneyline": moneyline}],
            }
        ],
    }


def _listing(away, home, series="KXNCAAMBGAME"):
    """A Kalshi winner event: (school as Kalshi titles it, Kalshi code) per side."""
    ticker = f"{series}-{DAY}{away[1]}{home[1]}"
    return {
        "event_ticker": ticker,
        "title": f"{away[0]} vs {home[0]}",
        "markets": [
            {"ticker": f"{ticker}-{code}", "title": f"{label} wins", "yes_bid_dollars": price, "status": "active"}
            for (label, code), price in ((away, "0.40"), (home, "0.58"))
        ],
    }


@pytest.fixture
def board(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")

    def run(games, listings, sport="cbb"):
        monkeypatch.setattr(_espn_base, "_cache", {})
        monkeypatch.setattr(kalshi, "_cache", {})
        monkeypatch.setattr(_espn_base, "_http_fetch", lambda *a, **k: (json.dumps({"events": games}).encode(), None))
        monkeypatch.setattr(kalshi, "_http_fetch", lambda url: (json.dumps({"events": listings}).encode(), None))
        result = markets.get_todays_markets(sport=sport, date="2026-12-22", view="board")
        rows = sorted((row["event_id"], row["away_ticker"]) for row in result["data"]["moneyline_board"])
        return rows, result["data"].get("warnings") or []

    return run


FAU = ("Florida Atlantic", "Owls", "FAU")
FLORIDA = ("Florida", "Gators", "FLA")
MIAMI_OH = ("Miami (OH)", "RedHawks", "M-OH")
MIAMI = ("Miami", "Hurricanes", "MIA")
FLORIDA_MIAMI = _listing(("Florida", "FLA"), ("Miami", "MIA"))


@pytest.mark.parametrize("sport, series", [("cbb", "KXNCAAMBGAME"), ("cfb", "KXNCAAFGAME")])
def test_florida_is_not_florida_atlantic_nor_miami_miami_oh(board, sport, series):
    listing = _listing(("Florida", "FLA"), ("Miami", "MIA"), series)
    assert board([_game(1, FAU, MIAMI_OH)], [listing], sport)[0] == []
    # The game Kalshi does list still gets its price.
    assert board([_game(2, FLORIDA, MIAMI)], [listing], sport)[0] == [("2", f"{series}-{DAY}FLAMIA-FLA")]


def test_on_one_slate_the_contract_goes_only_to_the_schools_it_names(board):
    rows, _ = board([_game(1, FAU, MIAMI_OH), _game(2, FLORIDA, MIAMI)], [FLORIDA_MIAMI])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22FLAMIA-FLA")]


def test_miami_alone_is_not_miami_oh(board):
    toledo = ("Toledo", "Rockets", "TOL")
    rows, _ = board([_game(1, toledo, MIAMI_OH)], [_listing(("Toledo", "TOL"), ("Miami", "MIA"))])
    assert rows == []


def test_a_school_whose_name_starts_another_on_the_same_slate(board):
    kansas_city = ("Kansas City", "Roos", "UMKC")
    corpus_christi = ("Texas A&M-Corpus Christi", "Islanders", "AMCC")
    kansas = ("Kansas", "Jayhawks", "KU")
    texas_am = ("Texas A&M", "Aggies", "TA&M")
    listing = _listing(("Kansas", "KAN"), ("Texas A&M", "TXAM"))
    games = [_game(1, kansas_city, corpus_christi), _game(2, kansas, texas_am)]
    rows, _ = board(games, [listing])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22KANTXAM-KAN")]
    # Kansas State and Texas A&M stay schools of their own, as before.
    kansas_state = ("Kansas State", "Wildcats", "KSU")
    texas = ("Texas", "Longhorns", "TEX")
    assert board([_game(1, kansas_state, texas)], [_listing(("Kansas", "KAN"), ("Texas", "TX"))])[0] == []
    assert board([_game(1, kansas_state, texas_am)], [_listing(("Kansas St.", "KSU"), ("Texas", "TX"))])[0] == []


def test_a_contract_two_games_claim_by_name_goes_to_neither(board):
    # Two schedule rows name the same two schools, each under codes Kalshi does not use.
    games = [
        _game(1, ("Florida", "Gators", "UF"), ("Miami", "Hurricanes", "UM")),
        _game(2, ("Florida", "Gators", "FLOR"), ("Miami", "Hurricanes", "MIAM")),
    ]
    rows, warnings = board(games, [FLORIDA_MIAMI])
    assert rows == []
    assert any("KXNCAAMBGAME-26DEC22FLAMIA" in w and "more than one game" in w for w in warnings)


def test_a_contract_two_games_claim_stays_with_the_exact_match(board):
    games = [_game(1, ("Florida", "Gators", "UF"), ("Miami", "Hurricanes", "UM")), _game(2, FLORIDA, MIAMI)]
    rows, warnings = board(games, [FLORIDA_MIAMI])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22FLAMIA-FLA")]
    assert any("more than one game" in w for w in warnings)


KENT_STATE = ("Kent State", "Golden Flashes", "KENT")
OREGON_STATE = ("Oregon State", "Beavers", "ORST")
KANSAS_STATE = ("Kansas State", "Wildcats", "KSU")
OHIO_STATE = ("Ohio State", "Buckeyes", "OSU")
# Kalshi's codes are not ESPN's: this listing of Kent State vs Oregon State uses KSU / OSU.
KENT_OREGON = _listing(("Kent State", "KSU"), ("Oregon State", "OSU"))


def test_codes_never_confirm_a_game_whose_schools_the_title_contradicts(board):
    rows, warnings = board([_game(1, KENT_STATE, OREGON_STATE), _game(2, KANSAS_STATE, OHIO_STATE)], [KENT_OREGON])
    assert rows == [("1", "KXNCAAMBGAME-26DEC22KSUOSU-KSU")]
    alone, warnings = board([_game(2, KANSAS_STATE, OHIO_STATE)], [KENT_OREGON])
    assert alone == []
    assert any("KXNCAAMBGAME-26DEC22KSUOSU" in w and "names other schools" in w for w in warnings)


@pytest.fixture
def venues(monkeypatch):
    """Every provider read answered from ``games`` and ``listings``; venues other than Kalshi list nothing."""
    from sports_skills import _replay

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setattr(kalshi, "_cache", {})
    state = {"games": [], "listings": []}

    def fetch(url, live_fetch, recordable=None):
        if "espn" in url:
            if "summary" in url:
                wanted = url.split("event=")[1].split("&")[0]
                game = next(g for g in state["games"] if g["id"] == wanted)
                return json.dumps({"header": game}).encode(), None
            return json.dumps({"events": state["games"]}).encode(), None
        if "kalshi" in url:
            if "orderbooks" in url:
                tickers = url.split("tickers=")[1].split("&")[0].replace("%2C", ",").split(",")
                books = [{"ticker": t, "orderbook_fp": {"no_dollars": [["0.60", "50"]]}} for t in tickers]
                return json.dumps({"orderbooks": books}).encode(), None
            return json.dumps({"events": state["listings"]}).encode(), None
        return json.dumps([]).encode(), None

    monkeypatch.setattr(_replay, "fetch", fetch)
    return state


def test_compare_odds_and_the_value_scan_follow_the_title_too(venues):
    venues.update(games=[_game(1, KENT_STATE, OREGON_STATE), _game(2, KANSAS_STATE, OHIO_STATE)], listings=[KENT_OREGON])
    compared = markets.compare_odds(sport="cbb", event_id="2")["data"]
    assert compared["sources"]["kalshi"]["outcome"] != "ok"
    assert any("names other schools" in w for w in compared.get("warnings") or [])
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0)["data"]
    assert {row["event_id"] for row in scan["opportunities"]} == {"1"}


def test_the_value_scan_prices_one_game_per_contract(venues):
    venues.update(
        games=[
            _game(1, ("Florida", "Gators", "UF"), ("Miami", "Hurricanes", "UM")),
            _game(2, ("Florida", "Gators", "FLOR"), ("Miami", "Hurricanes", "MIAM")),
        ],
        listings=[FLORIDA_MIAMI],
    )
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0)["data"]
    assert scan["opportunities"] == []
    assert any("more than one game" in w for w in scan.get("warnings") or [])


def _without(game, *keys):
    for competitor in game["competitions"][0]["competitors"]:
        for key in keys:
            competitor["team"].pop(key)
    return game


def test_without_espns_location_the_school_is_the_display_name_less_the_mascot(board):
    oklahoma, smu = ("Oklahoma", "Sooners", "OU"), ("SMU", "Mustangs", "SMU")
    listing = _listing(("Oklahoma", "OKLA"), ("SMU", "SMU"))
    rows, _ = board([_without(_game(1, oklahoma, smu), "location")], [listing])
    assert rows == [("1", "KXNCAAMBGAME-26DEC22OKLASMU-OKLA")]
    rows, warnings = board([_without(_game(1, oklahoma, smu), "location", "name")], [listing])
    assert rows == []
    assert any("no school name for Oklahoma Sooners" in w for w in warnings)


def test_a_football_school_is_matched_by_name_when_the_codes_differ(board):
    listing = _listing(("Indiana St.", "INDS"), ("Kansas", "KAN"), "KXNCAAFGAME")
    game = _game(1, ("Indiana State", "Sycamores", "INST"), ("Kansas", "Jayhawks", "KU"))
    assert board([game], [listing], "cfb")[0] == [("1", "KXNCAAFGAME-26DEC22INDSKAN-INDS")]


def _generic(listing, title="College game"):
    """The listing with nothing but its codes: no school in its title or in any contract's label."""
    return {**listing, "title": title, "markets": [{**m, "title": "Game winner"} for m in listing["markets"]]}


def test_a_listing_that_names_no_schools_still_matches_by_code(board):
    rows, _ = board([_game(2, KANSAS_STATE, OHIO_STATE)], [_generic(KENT_OREGON)])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22KSUOSU-KSU")]


@pytest.mark.parametrize(
    "title",
    [
        "Kent State vs Oregon State",
        "Kent State @ Oregon State",
        "Kent State at Oregon State",
        "Kent State vs. Oregon State",
        "Kent State VS Oregon State",
        "Men's Basketball: Kent State vs Oregon State",
        "#5 Kent State vs Oregon State",
    ],
)
def test_the_contracts_own_labels_decide_whatever_the_title_says(board, title):
    listing = {**KENT_OREGON, "title": title}
    rows, _ = board([_game(1, KENT_STATE, OREGON_STATE), _game(2, KANSAS_STATE, OHIO_STATE)], [listing])
    assert rows == [("1", "KXNCAAMBGAME-26DEC22KSUOSU-KSU")]
    rows, warnings = board([_game(2, KANSAS_STATE, OHIO_STATE)], [listing])
    assert rows == []
    assert any("KXNCAAMBGAME-26DEC22KSUOSU" in w and "names other schools" in w for w in warnings)
    # Only the title names the schools: it names the slate's Kent State game, so it is not Kansas State's,
    # and nothing ties Kent State's codes to it either.
    rows, _ = board([_game(1, KENT_STATE, OREGON_STATE), _game(2, KANSAS_STATE, OHIO_STATE)], [_generic(KENT_OREGON, title)])
    assert rows == []
    # Alone on the slate, a title of schools that are not this game's still says it is another game.
    assert board([_game(2, KANSAS_STATE, OHIO_STATE)], [_generic(KENT_OREGON, title)])[0] == []


@pytest.mark.parametrize(
    "game, listing, title",
    [
        ((2, KANSAS_STATE, OHIO_STATE), (("Kansas State", "KSU"), ("Ohio State", "OSU")), "#5 Kansas State vs Ohio State"),
        ((2, KANSAS_STATE, OHIO_STATE), (("Kansas State", "KSU"), ("Ohio State", "OSU")), "Men's Basketball: Kansas State vs Ohio State"),
        ((2, KANSAS_STATE, OHIO_STATE), (("Kansas State", "KSU"), ("Ohio State", "OSU")), "Ohio State vs Kansas State"),
        ((2, FLORIDA, MIAMI), (("Florida", "FLA"), ("Miami", "MIA")), "Florida vs Miami Winner?"),
        ((2, FLORIDA, MIAMI), (("Florida", "FLA"), ("Miami", "MIA")), "#5 Florida vs Miami"),
        ((2, FLORIDA, MIAMI), (("Florida", "FLA"), ("Miami", "MIA")), "Men's Basketball: Florida vs Miami"),
    ],
)
def test_a_title_with_a_ranking_a_prefix_or_the_other_order_still_prices(board, game, listing, title):
    listing = {**_listing(*listing), "title": title}
    rows, warnings = board([_game(*game)], [listing])
    assert rows == [("2", listing["markets"][0]["ticker"])]
    assert not any("names other schools" in w for w in warnings)


def test_a_listing_of_only_codes_two_games_share_prices_neither(venues):
    """Kent State and Kansas State both KSU at ESPN, Oregon State and Ohio State both OSU."""
    kent = _game(1, ("Kent State", "Golden Flashes", "KSU"), ("Oregon State", "Beavers", "OSU"))
    venues.update(games=[kent, _game(2, KANSAS_STATE, OHIO_STATE)], listings=[_generic(KENT_OREGON)])
    for event_id in ("1", "2"):
        compared = markets.compare_odds(sport="cbb", event_id=event_id)["data"]
        assert compared["sources"]["kalshi"]["outcome"] != "ok"
        assert any("by its codes alone" in w for w in compared.get("warnings") or [])
    for query in (None, "Kent State", "Kansas State"):
        scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0, query=query)["data"]
        assert scan["opportunities"] == []
        assert any("more than one game" in w for w in scan.get("warnings") or [])


def test_a_game_espn_lists_twice_keeps_its_price_in_the_value_scan(venues):
    kent = _game(1, ("Kent State", "Golden Flashes", "KSU"), ("Oregon State", "Beavers", "OSU"))
    venues.update(games=[kent, kent], listings=[KENT_OREGON])
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0)["data"]
    found = [(row["event_id"], row["identifier"]) for row in scan["opportunities"]]
    assert found and {event for event, _ in found} == {"1"} and len(found) == len(set(found))
    warnings = scan.get("warnings") or []
    assert not any("more than one game" in w for w in warnings)
    assert len(warnings) == len(set(warnings))


def test_the_value_scan_names_each_listing_it_sets_aside(venues):
    venues.update(games=[_game(1, KENT_STATE, OREGON_STATE), _game(2, KANSAS_STATE, OHIO_STATE)], listings=[KENT_OREGON])
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0, query="Kansas State")["data"]
    assert scan["opportunities"] == []
    assert any("KXNCAAMBGAME-26DEC22KSUOSU" in w and "names other schools" in w for w in scan.get("warnings") or [])


def test_a_listing_naming_one_school_of_the_game_is_reported_when_the_other_side_is_not_confirmed(board):
    saint_louis = ("Saint Louis", "Billikens", "SLU")
    rows, warnings = board([_game(1, saint_louis, OHIO_STATE)], [_listing(("St. Louis", "STL"), ("Ohio State", "OSU"))])
    assert rows == []
    assert any("KXNCAAMBGAME-26DEC22STLOSU" in w and "could not be confirmed" in w for w in warnings)


def test_without_any_school_name_exact_codes_still_price_and_nothing_false_is_said(board):
    game = _game(2, (None, None, "FLA"), (None, None, "MIA"))
    for competitor, name in zip(game["competitions"][0]["competitors"], ("Florida Gators", "Miami Hurricanes")):
        competitor["team"]["displayName"] = name
    rows, warnings = board([game], [_listing(("Florida", "FLA"), ("Miami", "MIA"))])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22FLAMIA-FLA")]
    assert not any("names other schools" in w for w in warnings)


def test_a_football_school_with_no_team_name_is_matched_by_its_location(board):
    listing = _listing(("Indiana St.", "INDS"), ("Kansas", "KAN"), "KXNCAAFGAME")
    game = _game(1, ("Indiana State", None, "INST"), ("Kansas", None, "KU"))
    assert board([game], [listing], "cfb")[0] == [("1", "KXNCAAFGAME-26DEC22INDSKAN-INDS")]


def test_a_contracts_label_naming_another_school_refuses_it_under_any_title(board):
    listing = {**KENT_OREGON, "title": "College game"}
    rows, warnings = board([_game(2, KANSAS_STATE, OHIO_STATE)], [listing])
    assert rows == []
    assert any("names other schools" in w for w in warnings)


def test_a_ranked_school_in_the_title_still_counts(board):
    """Generic contract labels; the ranked "#5 Kent State" is the only school the title gives that is not this game's."""
    listing = _generic(KENT_OREGON, "#5 Kent State vs Ohio State")
    rows, _ = board([_game(1, KENT_STATE, OREGON_STATE), _game(2, KANSAS_STATE, OHIO_STATE)], [listing])
    assert rows == []
