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
    # With only the display name, a whole-word start of it is the school; any other start is not.
    rows, _ = board([_without(_game(1, oklahoma, smu), "location", "name")], [listing])
    assert rows == [("1", "KXNCAAMBGAME-26DEC22OKLASMU-OKLA")]
    other = _listing(("Oklahoma St.", "OKLA"), ("SMU", "SMU"))
    assert board([_without(_game(1, oklahoma, smu), "location", "name")], [other])[0] == []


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
        assert any("by its codes alone" in w for w in compared.get("warnings") or [])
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


def test_the_value_scan_names_each_listing_it_sets_aside(venues):
    venues.update(games=[_game(1, KENT_STATE, OREGON_STATE), _game(2, KANSAS_STATE, OHIO_STATE)], listings=[KENT_OREGON])
    scan = markets.scan_ev(sport="cbb", date="2026-12-22", fee_per_contract=0, query="Kansas State")["data"]
    assert scan["opportunities"] == []
    assert any("KXNCAAMBGAME-26DEC22KSUOSU" in w and "is not a name ESPN gives" in w for w in scan.get("warnings") or [])


def test_st_is_saint_in_a_whole_name(board):
    saint_louis = ("Saint Louis", "Billikens", "SLU")
    rows, warnings = board([_game(1, saint_louis, OHIO_STATE)], [_listing(("St. Louis", "STL"), ("Ohio State", "OSU"))])
    assert rows == [("1", "KXNCAAMBGAME-26DEC22STLOSU-STL")]
    assert _set_aside(warnings, "STLOSU") == []


def test_a_listing_naming_a_team_of_the_game_under_other_codes_is_reported_once(board):
    """Kalshi's "Miami (FL)" is not a name ESPN gives Miami, so its codes cannot be learned: one warning, no price."""
    rows, warnings = board([_game(*FLORIDA_GAME)], [_listing(("Florida", "UF"), ("Miami (FL)", "UMIA"))])
    assert rows == []
    (warning,) = _set_aside(warnings, "UFUMIA")
    assert "names a team of 'Florida Gators @ Miami Hurricanes' but carries other codes" in warning


def test_without_any_school_name_exact_codes_still_price_and_nothing_false_is_said(board):
    game = _game(2, (None, None, "FLA"), (None, None, "MIA"))
    for competitor, name in zip(game["competitions"][0]["competitors"], ("Florida Gators", "Miami Hurricanes")):
        competitor["team"]["displayName"] = name
    rows, warnings = board([game], [_listing(("Florida", "FLA"), ("Miami", "MIA"))])
    assert rows == [("2", "KXNCAAMBGAME-26DEC22FLAMIA-FLA")]
    assert not any("not used for it" in w for w in warnings)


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
    assert rows == [("1", "KXNCAAMBGAME-26DEC22KSUTEX-KSU")]
    assert _set_aside(warnings, "KSUTEX") == []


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


# --- The verdict itself: label x title x ESPN payload shape -> price / refuse / reason ---

SHAPES = {
    "location and mascot": lambda school, mascot, code: {"location": school, "mascot": mascot, "name": f"{school} {mascot}", "short_name": school, "abbreviation": code},
    "location only": lambda school, mascot, code: {"location": school, "name": f"{school} {mascot}", "abbreviation": code},
    "display name and code only": lambda school, mascot, code: {"name": f"{school} {mascot}", "abbreviation": code},
}


def _identity(shape, away, home):
    competitors = [{"home_away": side, "team": SHAPES[shape](*team)} for side, team in (("away", away), ("home", home))]
    return connector._game_identity({"competitors": competitors, "game_info": {"start_time": "2026-12-23T01:00Z"}})


SILENT = "Game winner"
VERDICTS = [
    # (title, away contract's label, home contract's label, subtitle of both, reason; "" prices)
    # A side label: one name of that side, and the side the ticker's code gives.
    ("Florida vs Miami", "Florida wins", "Miami wins", "", ""),
    ("Florida vs Miami", "Florida Gators", "Miami Hurricanes", "", ""),
    ("FLA vs MIA", "FLA", "MIA", "", ""),
    ("Florida vs Miami", "Miami wins", "Florida wins", "", "unconfirmed"),
    ("College game", "Florida wins", SILENT, "", "unconfirmed"),
    # A game label: one name of each side and nothing else, either order; the code gives the side.
    ("Florida at Miami Winner?", "Florida at Miami Winner?", "Florida at Miami Winner?", "", ""),
    ("Miami vs Florida", "Miami vs Florida", "Miami vs Florida", "", ""),
    ("Florida vs Miami", "Florida vs Miami (OH)", "Florida vs Miami (OH)", "", "other"),
    # A silent label: the title decides, with its separators, ranking and prefix ignored.
    ("#5 Florida @ Miami", SILENT, SILENT, "", ""),
    ("Men's Basketball: Florida VS. Miami", SILENT, SILENT, "", ""),
    ("College game", SILENT, SILENT, "", "code_only"),
    # Anything else refuses, whatever else agrees.
    ("Florida State vs Miami", SILENT, SILENT, "", "other"),
    ("Florida Atlantic vs Miami (OH)", "Florida", "Miami", "", "other"),
    ("Florida vs Miami vs Duke", "Florida", "Miami", "", "other"),
    ("Florida vs Miami (FL)", "Florida", "Miami (FL)", "", "other"),
    ("Florida vs Miami Winner?", "Florida State", "Miami (OH)", "Gators Hurricanes", "other"),
    ("Florida vs Miami", "Florida", "Miami", "Florida State", "other"),
    ("Florida vs Miami", "North Florida", "Miami", "", "other"),
]


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("title, away_label, home_label, subtitle, reason", VERDICTS)
def test_the_listing_verdict(shape, title, away_label, home_label, subtitle, reason):
    identity = _identity(shape, ("Florida", "Gators", "FLA"), ("Miami", "Hurricanes", "MIA"))
    coded = {side: [{"title": label, "subtitle": subtitle}] for side, label in (("away", away_label), ("home", home_label))}
    assert connector._college_listing_verdict({"title": title}, identity, coded)[0] == reason


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize(
    "away, home, labels, reason",
    [
        (KANSAS_STATE, OHIO_STATE, ("Kent State", "Oregon State"), "other"),
        (KANSAS_STATE, OHIO_STATE, ("Kansas St.", "Ohio St."), ""),
        (("Saint Louis", "Billikens", "SLU"), OHIO_STATE, ("St. Louis", "Ohio State"), ""),
        (("Hawai'i", "Rainbow Warriors", "HAW"), ("Texas A&M-Corpus Christi", "Islanders", "AMCC"), ("Hawaii", "Texas A&M-Corpus Christi"), ""),
        (("Oklahoma", "Sooners", "OU"), ("SMU", "Mustangs", "SMU"), ("Oklahoma St.", "SMU"), "other"),
    ],
)
def test_the_listing_verdict_for_other_schools(shape, away, home, labels, reason):
    identity = _identity(shape, away, home)
    coded = {"away": [{"title": f"{labels[0]} wins"}], "home": [{"title": f"{labels[1]} wins"}]}
    assert connector._college_listing_verdict({"title": " vs ".join(labels)}, identity, coded)[0] == reason


def test_a_game_label_never_prices_a_contract_whose_code_is_neither_team(board):
    """Both contracts say "Florida at Miami Winner?"; only the code gives the side, and one code is nobody's."""
    listing = _listing(("Florida", "FLA"), ("Miami", "MIA"))
    for market in listing["markets"]:
        market["title"] = "Florida at Miami Winner?"
    listing["markets"][1]["ticker"] = listing["markets"][1]["ticker"].replace("-MIA", "-XYZ")
    rows, warnings = board([_game(*FLORIDA_GAME)], [listing])
    assert rows == []
    (warning,) = _set_aside(warnings, "FLAMIA")
    assert "on one contract only" in warning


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
