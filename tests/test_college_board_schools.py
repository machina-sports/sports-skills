"""A college contract prices the game of the schools it names, and only that game.

No network: ESPN's and Kalshi's `_http_fetch` serve small payloads in each API's shape.
"""

import json

import pytest

from sports_skills import _espn_base, markets
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector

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
SILENT = "Game winner"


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
    (warning,) = [w for w in warnings if "FLAMIA" in w]
    assert "Kalshi listing KXNCAAMBGAME-26DEC22FLAMIA matched more than one game" in warning


def test_a_contract_two_games_claim_prices_neither_even_the_exact_match(board):
    games = [_game(1, ("Florida", "Gators", "UF"), ("Miami", "Hurricanes", "UM")), _game(2, FLORIDA, MIAMI)]
    rows, warnings = board(games, [FLORIDA_MIAMI])
    assert rows == []
    (warning,) = [w for w in warnings if "FLAMIA" in w]
    assert "matched more than one game" in warning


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
    assert any("KXNCAAMBGAME-26DEC22KSUOSU" in w and "not used for it" in w for w in warnings)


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
    assert any("KXNCAAMBGAME-26DEC22KSUOSU" in w and "not used for it" in w for w in compared.get("warnings") or [])
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0)["data"]
    assert {row["event_id"] for row in scan["opportunities"]} == {"1"}


@pytest.mark.parametrize("entry", ["compare_odds", "resolve_game_market"])
def test_a_listing_tied_by_codes_alone_is_refused_when_the_day_cannot_be_read(venues, monkeypatch, entry):
    # One game is asked for and ESPN's schedule of the day fails, so no other game can be ruled out.
    from sports_skills import _replay

    venues.update(games=[_game(1, FLORIDA, MIAMI)], listings=[_variant(title="College game", labels=[SILENT, SILENT])])
    answer = _replay.fetch
    monkeypatch.setattr(
        _replay,
        "fetch",
        lambda url, live_fetch, recordable=None: (None, "HTTP 503") if "espn" in url and "summary" not in url else answer(url, live_fetch, recordable),
    )
    priced, warnings = _priced(entry, "cbb")
    assert priced == set()
    (warning,) = [w for w in warnings if "FLAMIA" in w]
    assert "by its codes alone" in warning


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
    (warning,) = [w for w in scan.get("warnings") or [] if "FLAMIA" in w]
    assert "matched more than one game" in warning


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
    # With only the display name, ESPN does not say where the school ends: "Oklahoma" is not read as it.
    rows, warnings = board([_without(_game(1, oklahoma, smu), "location", "name")], [listing])
    assert rows == []
    assert len([w for w in warnings if "OKLASMU" in w]) == 1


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
    assert any("KXNCAAMBGAME-26DEC22KSUOSU" in w and "not used for it" in w for w in warnings)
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
    assert not any("not used for it" in w for w in warnings)


def test_a_listing_of_only_codes_two_games_share_prices_neither(venues):
    """Kent State and Kansas State both KSU at ESPN, Oregon State and Ohio State both OSU."""
    kent = _game(1, ("Kent State", "Golden Flashes", "KSU"), ("Oregon State", "Beavers", "OSU"))
    venues.update(games=[kent, _game(2, KANSAS_STATE, OHIO_STATE)], listings=[_generic(KENT_OREGON)])
    for event_id in ("1", "2"):
        compared = markets.compare_odds(sport="cbb", event_id=event_id)["data"]
        assert compared["sources"]["kalshi"]["outcome"] != "ok"
        (warning,) = [w for w in compared.get("warnings") or [] if "KSUOSU" in w]
        assert "matched more than one game" in warning
    for query in (None, "Kent State", "Kansas State"):
        scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0, query=query)["data"]
        assert scan["opportunities"] == []
        (warning,) = [w for w in scan.get("warnings") or [] if "KSUOSU" in w]
        assert "matched more than one game" in warning


def test_a_game_espn_lists_twice_keeps_its_price_in_the_value_scan(venues):
    kent = _game(1, ("Kent State", "Golden Flashes", "KSU"), ("Oregon State", "Beavers", "OSU"))
    venues.update(games=[kent, kent], listings=[KENT_OREGON])
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0)["data"]
    found = [(row["event_id"], row["identifier"]) for row in scan["opportunities"]]
    assert found and {event for event, _ in found} == {"1"} and len(found) == len(set(found))
    warnings = scan.get("warnings") or []
    assert not any("more than one game" in w for w in warnings)
    assert len(warnings) == len(set(warnings))


def test_the_value_scan_names_each_listing_it_sets_aside(venues, monkeypatch):
    venues.update(games=[_game(2, KANSAS_STATE, OHIO_STATE)], listings=[KENT_OREGON])
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0, query="Kansas State")["data"]
    assert scan["opportunities"] == []
    (warning,) = [w for w in scan.get("warnings") or [] if "KXNCAAMBGAME-26DEC22KSUOSU" in w]
    assert "is not a name ESPN gives" in warning
    # Kent State's game on the slate prices it: it is that game's, and nothing is said for Kansas State.
    venues.update(games=[_game(1, KENT_STATE, OREGON_STATE), _game(2, KANSAS_STATE, OHIO_STATE)])
    monkeypatch.setattr(_espn_base, "_cache", {})
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0, query="Kansas State")["data"]
    assert scan["opportunities"] == []
    assert not any("KSUOSU" in w for w in scan.get("warnings") or [])


def test_st_is_saint_in_a_whole_name(board):
    saint_louis = ("Saint Louis", "Billikens", "SLU")
    rows, warnings = board([_game(1, saint_louis, OHIO_STATE)], [_listing(("St. Louis", "STL"), ("Ohio State", "OSU"))])
    assert rows == [("1", "KXNCAAMBGAME-26DEC22STLOSU-STL")]
    assert _set_aside(warnings, "STLOSU") == []


def test_a_listing_naming_a_team_of_the_game_under_other_codes_is_reported_once(board):
    """Kalshi's "Miami (FL)" is not a name ESPN gives Miami: one warning, no price."""
    rows, warnings = board([_game(*FLORIDA_GAME)], [_listing(("Florida", "UF"), ("Miami (FL)", "UMIA"))])
    assert rows == []
    (warning,) = _set_aside(warnings, "UFUMIA")
    assert "'Florida vs Miami (FL)' is not a name ESPN gives its teams" in warning


def test_without_any_school_name_a_school_label_is_not_guessed_from_the_display_name(board):
    game = _game(2, (None, None, "FLA"), (None, None, "MIA"))
    for competitor, name in zip(game["competitions"][0]["competitors"], ("Florida Gators", "Miami Hurricanes")):
        competitor["team"]["displayName"] = name
    rows, warnings = board([game], [_listing(("Florida", "FLA"), ("Miami", "MIA"))])
    assert rows == []
    assert len(_set_aside(warnings, "FLAMIA")) == 1
    # ESPN's display names as labels still price.
    rows, warnings = board([game], [_listing(("Florida Gators", "FLA"), ("Miami Hurricanes", "MIA"))])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22FLAMIA-FLA")]
    assert _set_aside(warnings, "FLAMIA") == []


def test_a_football_school_with_no_team_name_is_matched_by_its_location(board):
    listing = _listing(("Indiana St.", "INDS"), ("Kansas", "KAN"), "KXNCAAFGAME")
    game = _game(1, ("Indiana State", None, "INST"), ("Kansas", None, "KU"))
    assert board([game], [listing], "cfb")[0] == [("1", "KXNCAAFGAME-26DEC22INDSKAN-INDS")]


def test_a_contracts_label_naming_another_school_refuses_it_under_any_title(board):
    listing = {**KENT_OREGON, "title": "College game"}
    rows, warnings = board([_game(2, KANSAS_STATE, OHIO_STATE)], [listing])
    assert rows == []
    assert any("not used for it" in w for w in warnings)


def test_a_ranked_school_in_the_title_still_counts(board):
    """Generic contract labels; the ranked "#5 Kent State" is the only school the title gives that is not this game's."""
    listing = _generic(KENT_OREGON, "#5 Kent State vs Ohio State")
    rows, _ = board([_game(1, KENT_STATE, OREGON_STATE), _game(2, KANSAS_STATE, OHIO_STATE)], [listing])
    assert rows == []


FLORIDA_GAME = (2, FLORIDA, MIAMI)


def _set_aside(warnings, ticker):
    return [w for w in warnings if ticker in w and "not used for it" in w]


@pytest.mark.parametrize(
    "away, home",
    [
        (("Florida Gators", "FLA"), ("Miami Hurricanes", "MIA")),  # ESPN's own display names
        (("Florida", "FLA"), ("Miami Hurricanes", "MIA")),
    ],
)
def test_a_label_that_is_the_teams_full_name_names_it(board, away, home):
    rows, warnings = board([_game(*FLORIDA_GAME)], [_listing(away, home)])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22FLAMIA-FLA")]
    assert _set_aside(warnings, "FLAMIA") == []


@pytest.mark.parametrize(
    "away, home",
    [
        (("Florida", "FLA"), ("Miami (FL)", "MIA")),  # a qualifier ESPN's school does not carry
        (("Florida State", "FLA"), ("Miami", "MIA")),
        (("Florida", "FLA"), ("Miami (OH)", "MIA")),
        (("UConn", "FLA"), ("Miami", "MIA")),
    ],
)
def test_a_label_that_cannot_be_placed_refuses_the_listing_with_one_warning(board, away, home):
    rows, warnings = board([_game(*FLORIDA_GAME)], [_listing(away, home)])
    assert rows == []
    (warning,) = _set_aside(warnings, "FLAMIA")
    assert f"but '{away[0]} vs {home[0]}' is not a name ESPN gives its teams" in warning


@pytest.mark.parametrize("title", ["Florida Atlantic vs Miami (OH)", "Florida State vs Miami"])
def test_a_title_naming_another_game_refuses_contracts_that_name_this_one(board, title):
    """Labels say Florida and Miami, the title another game: the listing contradicts itself, so nobody gets it."""
    listing = {**_listing(("Florida", "FLA"), ("Miami", "MIA")), "title": title}
    rows, warnings = board([_game(*FLORIDA_GAME)], [listing])
    assert rows == []
    assert len(_set_aside(warnings, "FLAMIA")) == 1


def test_a_school_on_the_slate_is_not_found_inside_a_longer_label(board):
    """Kansas plays elsewhere on the slate; "Kansas State" on a game ESPN gave no school for is not Kansas."""
    unnamed = _game(1, (None, None, "KSU"), (None, None, "TEX"))
    for competitor, name in zip(unnamed["competitions"][0]["competitors"], ("Kansas State Wildcats", "Texas Longhorns")):
        competitor["team"]["displayName"] = name
    kansas = _game(2, ("Kansas", "Jayhawks", "KU"), ("Baylor", "Bears", "BAY"))
    rows, warnings = board([unnamed, kansas], [_listing(("Kansas State", "KSU"), ("Texas", "TEX"))])
    # Without a school ESPN names, "Kansas State" is not read as this game's; it is never Kansas's either.
    assert rows == []
    assert len(_set_aside(warnings, "KSUTEX")) == 1


def test_compare_odds_reads_a_full_team_name_without_the_slate(venues):
    venues.update(games=[_game(*FLORIDA_GAME)], listings=[_listing(("Florida Gators", "FLA"), ("Miami Hurricanes", "MIA"))])
    compared = markets.compare_odds(sport="cbb", event_id="2")["data"]
    assert compared["sources"]["kalshi"]["outcome"] == "ok"


def test_a_listing_set_aside_is_named_once(board):
    """The title names the slate's other Florida game; the contracts name this one. One listing, one warning."""
    listing = {**_listing(("Florida", "FLA"), ("Miami", "MIA")), "title": "Florida State vs Miami"}
    other = _game(3, ("Florida State", "Seminoles", "FSU"), ("Duke", "Blue Devils", "DUKE"))
    rows, warnings = board([_game(*FLORIDA_GAME), other], [listing])
    assert rows == []
    assert len(_set_aside(warnings, "FLAMIA")) == 1


def test_a_game_label_never_prices_a_contract_whose_code_is_neither_team(board):
    """Both contracts say "Florida at Miami Winner?"; only the code gives the side, and one code is nobody's."""
    listing = _listing(("Florida", "FLA"), ("Miami", "MIA"))
    for market in listing["markets"]:
        market["title"] = "Florida at Miami Winner?"
    listing["markets"][1]["ticker"] = listing["markets"][1]["ticker"].replace("-MIA", "-XYZ")
    rows, warnings = board([_game(*FLORIDA_GAME)], [listing])
    assert rows == []
    (warning,) = _set_aside(warnings, "FLAMIA")
    assert "its codes and labels do not place both teams" in warning


def test_a_subtitle_naming_another_school_refuses_the_listing(board):
    listing = {**FLORIDA_MIAMI, "markets": [{**m, "subtitle": "Florida State"} for m in FLORIDA_MIAMI["markets"]]}
    rows, warnings = board([_game(*FLORIDA_GAME)], [listing])
    assert rows == []
    (warning,) = _set_aside(warnings, "FLAMIA")
    assert "'Florida State' is not a name ESPN gives its teams" in warning


def test_two_listings_naming_the_game_under_other_codes_teach_no_codes(board):
    """Kalshi lists the game twice under codes ESPN does not use: neither is chosen, both are named."""
    listings = [_listing(("Florida", "UF"), ("Miami", "UM")), _listing(("Florida", "FLOR"), ("Miami", "MIAM"))]
    rows, warnings = board([_game(*FLORIDA_GAME)], listings)
    assert rows == []
    assert len(_set_aside(warnings, "UFUM")) == len(_set_aside(warnings, "FLORMIAM")) == 1


def test_espns_football_location_keeps_a_shorter_school_out(board):
    """ESPN's cfb location "Kansas State" (no team name sent) is the school; "Kansas" is another one."""
    game = _game(1, ("Kansas State", None, "KSU"), ("Texas", None, "TEX"))
    for competitor, name in zip(game["competitions"][0]["competitors"], ("Kansas State Wildcats", "Texas Longhorns")):
        competitor["team"]["displayName"] = name
    listing = _listing(("Kansas", "KSU"), ("Texas", "TEX"), "KXNCAAFGAME")
    assert board([game], [listing], "cfb")[0] == []


@pytest.mark.parametrize(
    "title, labels",
    [
        ("Florida State vs Miami", (SILENT, SILENT)),  # b: generic labels, a title naming another game
        ("Florida vs Miami Winner?", ("Florida State", "Miami (OH)")),  # c: with subtitle "Gators Hurricanes"
        ("Florida Atlantic vs Miami (OH)", ("Florida", "Miami")),  # e
        ("Florida State vs Miami", ("Florida", "Miami")),  # e
    ],
)
def test_a_refused_listing_is_refused_everywhere_with_one_warning(venues, title, labels):
    listing = {**FLORIDA_MIAMI, "title": title}
    listing["markets"] = [{**m, "title": label, "subtitle": "Gators Hurricanes"} for m, label in zip(FLORIDA_MIAMI["markets"], labels)]
    venues.update(games=[_game(*FLORIDA_GAME)], listings=[listing])
    board = markets.get_todays_markets(sport="cbb", date="2026-12-22", view="board")["data"]
    assert board["moneyline_board"] == []
    assert len(_set_aside(board.get("warnings") or [], "FLAMIA")) == 1
    compared = markets.compare_odds(sport="cbb", event_id="2")["data"]
    assert compared["sources"]["kalshi"]["outcome"] != "ok"
    assert len(_set_aside(compared.get("warnings") or [], "FLAMIA")) == 1
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0)["data"]
    assert not any("FLAMIA" in str(row.get("identifier")) for row in scan["opportunities"])
    assert len(_set_aside(scan.get("warnings") or [], "FLAMIA")) == 1


def test_a_listing_display_names_alone_name_is_not_another_school_of_the_same_start(board):
    """d: ESPN gives only display names and codes; a Kent State listing under Kansas State's codes is refused."""
    game = _without(_game(2, KANSAS_STATE, OHIO_STATE), "location", "name")
    rows, warnings = board([game], [KENT_OREGON])
    assert rows == []
    assert len(_set_aside(warnings, "KSUOSU")) == 1


def test_a_contract_two_games_share_is_named_once(board):
    """f: one listing, two games claiming it: one warning naming both, neither priced."""
    games = [_game(1, ("Kent State", "Golden Flashes", "KSU"), ("Oregon State", "Beavers", "OSU")), _game(2, KANSAS_STATE, OHIO_STATE)]
    for game in games:
        _without(game, "location", "name")
    rows, warnings = board(games, [_generic(KENT_OREGON)])
    assert rows == []
    (shared,) = [w for w in warnings if "KSUOSU" in w]
    assert "matched more than one game" in shared


# --- One table: every listing x the three ESPN payload shapes x the five entry points ---

SHAPES = {
    "location and mascot": (),  # ESPN's location, team name (the mascot) and display name
    "location only": ("name",),
    "display name only": ("name", "location"),
}
ENTRY_POINTS = ("board", "compare_odds", "scan_ev", "scan_arbitrage", "resolve_game_market")


def _variant(listing=FLORIDA_MIAMI, title=None, labels=None, subtitle=None, stamp=""):
    """``listing`` with another title, contract labels, a subtitle on both contracts, or a start time in its ticker."""
    listing = json.loads(json.dumps(listing).replace(DAY, DAY + stamp))
    if title is not None:
        listing["title"] = title
    for market, label in zip(listing["markets"], labels or [None, None]):
        if label is not None:
            market["title"] = label
        if subtitle is not None:
            market["subtitle"] = subtitle
    return listing


def _priced(entry, sport):
    """What one entry point prices for game "1": the Kalshi listings, and every warning it gives."""
    if entry == "board":
        data = markets.get_todays_markets(sport=sport, date="2026-12-22", view="board")["data"]
        tickers = {row[f"{side}_ticker"] for row in data["moneyline_board"] if row["event_id"] == "1" for side in ("away", "home")}
    elif entry == "compare_odds":
        data = markets.compare_odds(sport=sport, event_id="1")["data"]
        quotes = [q for side in (data.get("side_prices") or {}).values() for q in side["quotes"] if q["venue"] == "kalshi"]
        tickers = {q["contract_id"] for q in quotes}
    elif entry == "scan_ev":
        data = markets.scan_ev(sport=sport, date="2026-12-22", fee_per_contract=0)["data"]
        rows = [row for row in data["opportunities"] if row["event_id"] == "1" and row["venue"] == "kalshi"]
        tickers = {row["identifier"] for row in rows}
    elif entry == "scan_arbitrage":
        data = markets.scan_arbitrage(sport=sport, date="2026-12-22", fee_per_contract=0)["data"]
        legs = [leg for row in data["opportunities"] if row["event_id"] == "1" for leg in row["legs"]]
        tickers = {leg["identifier"] for leg in legs if leg["venue"] == "kalshi"}
    else:
        result = markets.resolve_game_market(sport=sport, event_id="1")
        data = result["data"] or {}
        tickers = {data["kalshi_ticker"]} if data.get("kalshi_ticker") else set()
    return {ticker.rsplit("-", 1)[0] for ticker in tickers}, data.get("warnings") or []


FLORIDA_STATE = ("Florida State", "Seminoles", "FLA")
DUKE = ("Duke", "Blue Devils", "DUKE")
KENT_KSU = _game(1, ("Kent State", "Golden Flashes", "KSU"), ("Oregon State", "Beavers", "OSU"))


def _short_school(short, school):
    """Game 1 is the longer school's; the shorter one plays elsewhere on the slate under other codes."""
    games = [(school, "Cats", "ABC"), DUKE], [(short, "Bears", "DEF"), ("Baylor", "Bears", "BAY")]
    return games, [_listing((short, "ABC"), ("Duke", "DUKE"))]


# (row, games as (away, home) for events 1, 2, ..., listings, verdict per shape, verdict per entry point where it differs)
# A verdict: "P" game 1 is priced from the first listing; "R" refused, with one warning naming it; "S" neither, silently.
ROWS = [
    # Kalshi's own labels give each side: the school name needs ESPN's location to be read as one.
    ("paired", [(FLORIDA, MIAMI)], [FLORIDA_MIAMI], "PPR", {}),
    ("display-name labels", [(FLORIDA, MIAMI)], [_variant(labels=["Florida Gators", "Miami Hurricanes"], title="Florida Gators vs Miami Hurricanes")], "PPP", {}),
    ("code labels", [(FLORIDA, MIAMI)], [_variant(title="FLA vs MIA", labels=["FLA", "MIA"])], "PPP", {}),
    ("game labels", [(FLORIDA, MIAMI)], [_variant(title="Florida at Miami Winner?", labels=["Florida at Miami Winner?"] * 2)], "PPR", {}),
    ("game labels, other order", [(FLORIDA, MIAMI)], [_variant(title="Miami vs Florida", labels=["Miami vs Florida"] * 2)], "PPR", {}),
    ("ranked title", [(FLORIDA, MIAMI)], [_variant(title="#5 Florida @ Miami", labels=[SILENT, SILENT])], "PPR", {}),
    ("prefixed title", [(FLORIDA, MIAMI)], [_variant(title="Men's Basketball: Florida VS. Miami", labels=[SILENT, SILENT])], "PPR", {}),
    ("codes alone", [(FLORIDA, MIAMI)], [_variant(title="College game", labels=[SILENT, SILENT])], "PPP", {}),
    # The ticker gives the teams in the other order from ESPN's, whatever the labels say.
    ("ticker in the other order", [(FLORIDA, MIAMI)], [json.loads(json.dumps(FLORIDA_MIAMI).replace("FLAMIA", "MIAFLA"))], "RRR", {}),
    # The title is silent or names the game, nothing else; a label names one side, the side its code gives.
    ("side title", [(FLORIDA, MIAMI)], [_variant(title="Florida")], "RRR", {}),
    ("reversed labels", [(FLORIDA, MIAMI)], [_variant(labels=["Miami wins", "Florida wins"])], "RRR", {}),
    ("one label, silent title", [(FLORIDA, MIAMI)], [_variant(title="College game", labels=["Florida wins", SILENT])], "RRR", {}),
    ("game label of another school", [(FLORIDA, MIAMI)], [_variant(labels=["Florida vs Miami (OH)"] * 2)], "RRR", {}),
    ("another game's title", [(FLORIDA, MIAMI)], [_variant(title="Florida Atlantic vs Miami (OH)")], "RRR", {}),
    ("another school in the title", [(FLORIDA, MIAMI)], [_variant(title="Florida State vs Miami", labels=[SILENT, SILENT])], "RRR", {}),
    ("three schools", [(FLORIDA, MIAMI)], [_variant(title="Florida vs Miami vs Duke")], "RRR", {}),
    ("a qualifier ESPN does not give", [(FLORIDA, MIAMI)], [_variant(title="Florida vs Miami (FL)", labels=["Florida", "Miami (FL)"])], "RRR", {}),
    ("another school in the subtitle", [(FLORIDA, MIAMI)], [_variant(subtitle="Florida State")], "RRR", {}),
    ("a longer school in a label", [(FLORIDA, MIAMI)], [_variant(labels=["North Florida", "Miami"])], "RRR", {}),
    ("a code of nobody", [(FLORIDA, MIAMI)], [json.loads(json.dumps(FLORIDA_MIAMI).replace("FLAMIA-MIA", "FLAMIA-XYZ"))], "RRR", {}),
    # Another game's listing: nothing is said, nothing is priced, whatever the shape.
    ("another game's codes", [(FAU, MIAMI_OH)], [FLORIDA_MIAMI], "SSS", {}),
    # One listing, two games of the day each half-matching it: one warning, no price.
    ("two half matches", [(FLORIDA_STATE, MIAMI), (FLORIDA, DUKE)], [FLORIDA_MIAMI], "RRR", {}),
    # One listing two games claim prices neither, everywhere.
    ("two games, same names", [(FLORIDA, MIAMI), (("Florida", "Gators", "UF"), ("Miami", "Hurricanes", "UM"))], [FLORIDA_MIAMI], "RRR", {}),
    # Kalshi's codes are not ESPN's: only the listing's own labels place them, and they price that listing only.
    # Without ESPN's location nothing in the listing is this game's: it is not read, and nothing is said.
    ("other codes, own labels", [(KENT_STATE, OREGON_STATE)], [KENT_OREGON], "PPS", {}),
    # The game the codes are ESPN's for refuses it; the slate prices it for the game it names, and says nothing more.
    ("other codes, the codes' game too", [(KENT_STATE, OREGON_STATE), (KANSAS_STATE, OHIO_STATE)], [KENT_OREGON], "PPS", {
        "board": "PPR", "scan_ev": "PPR", "scan_arbitrage": "PPR"}),
    ("labels of another game", [(KANSAS_STATE, OHIO_STATE)], [KENT_OREGON], "RRR", {}),
    ("same codes, nothing named", [(KANSAS_STATE, OHIO_STATE)], [_generic(KENT_OREGON)], "PPP", {}),
    ("other codes, nothing named", [(KENT_STATE, OREGON_STATE)], [_variant(_generic(KENT_OREGON), stamp="2000")], "SSS", {}),
    ("a named listing of another start", [(KENT_STATE, OREGON_STATE)], [_variant(KENT_OREGON, stamp="1200")], "SSS", {}),
    ("it unlocks no other listing", [(KENT_STATE, OREGON_STATE)], [_variant(_generic(KENT_OREGON), stamp="2000"), _variant(KENT_OREGON, stamp="1200")], "SSS", {}),
    ("the named listing at the start", [(KENT_STATE, OREGON_STATE)], [_variant(KENT_OREGON, stamp="2000")], "PPS", {}),
    ("saint is st.", [(("Saint Louis", "Billikens", "SLU"), OHIO_STATE)], [_listing(("St. Louis", "STL"), ("Ohio State", "OSU"))], "PPS", {}),
    # A shorter school is never a longer one, in any shape.
    *[
        (f"{short} is not {school}", *_short_school(short, school), "RRR", {})
        for short, school in [
            ("Texas", "Texas Tech"),
            ("Miami", "Miami (OH)"),
            ("North Carolina", "North Carolina State"),
            ("Michigan", "Michigan State"),
            ("Kansas", "Kansas State"),
            ("Saint Mary's", "Mount St. Mary's"),
        ]
    ],
    # Real pairs: the display name prices in every shape; a school name needs ESPN's location. Without it,
    # a listing whose codes are not ESPN's is not read at all, and one sharing a code is refused.
    ("UNC / Duke", [(("North Carolina", "Tar Heels", "UNC"), DUKE)], [_listing(("North Carolina Tar Heels", "UNC"), ("Duke Blue Devils", "DUKE"))], "PPP", {}),
    ("Michigan / Ohio State", [(("Michigan", "Wolverines", "MICH"), OHIO_STATE)], [_listing(("Michigan Wolverines", "MICH"), ("Ohio State Buckeyes", "OSU"))], "PPP", {}),
    ("Oklahoma / SMU", [(("Oklahoma", "Sooners", "OU"), ("SMU", "Mustangs", "SMU"))], [_listing(("Oklahoma", "OKLA"), ("SMU", "SMU"))], "PPR", {}),
    ("Indiana State / Kansas", [(("Indiana State", "Sycamores", "INST"), ("Kansas", "Jayhawks", "KU"))], [_listing(("Indiana St.", "INDS"), ("Kansas", "KAN"))], "PPS", {}),
    ("St. Thomas / Hawai'i", [(("St. Thomas", "Tommies", "STMN"), ("Hawai'i", "Rainbow Warriors", "HAW"))], [_listing(("St. Thomas", "STTH"), ("Hawaii", "HAWI"))], "PPS", {}),
    ("Wright State / Miami (OH)", [(("Wright State", "Raiders", "WRST"), MIAMI_OH)], [_listing(("Wright St.", "WRGT"), ("Miami (OH)", "MOH"))], "PPS", {}),
    ("LIU / San Diego State", [(("Long Island University", "Sharks", "LIU"), ("San Diego State", "Aztecs", "SDSU"))], [_listing(("LIU", "LIU"), ("San Diego St.", "SDST"))], "PPR", {}),
]


@pytest.mark.parametrize("entry", ENTRY_POINTS)
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("found_by", ["series", "text search"])
@pytest.mark.parametrize("row, games, listings, verdicts, by_entry", ROWS, ids=[row[0] for row in ROWS])
def test_every_entry_point_gives_each_listing_one_verdict(venues, monkeypatch, row, games, listings, verdicts, by_entry, found_by, shape, entry):
    venues.update(games=[_without(_game(n, *teams), *SHAPES[shape]) for n, teams in enumerate(games, 1)], listings=listings)
    monkeypatch.setattr(kalshi, "market_orderbooks", lambda tickers: {t: {"no_dollars": [["0.60", "50"]]} for t in tickers})
    if found_by == "text search":
        # The series read finds nothing; the text search finds the listings.
        read = connector._search_kalshi
        monkeypatch.setattr(
            connector,
            "_search_kalshi",
            lambda entity, sport, report=None, series_ticker=None, limit=200: (
                [] if series_ticker else read("", sport, report=report, series_ticker="KXNCAAMBGAME", limit=1000)
            ),
        )
    verdict = by_entry.get(entry, verdicts)[list(SHAPES).index(shape)]
    priced, warnings = _priced(entry, "cbb")
    listing = listings[0]["event_ticker"]
    assert priced == ({listing} if verdict == "P" else set())
    about = [w for w in warnings if listing in w]
    assert len(about) == (1 if verdict == "R" else 0), about
    for other in listings:
        assert len([w for w in warnings if other["event_ticker"] in w]) <= 1
