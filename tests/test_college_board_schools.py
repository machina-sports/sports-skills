"""A college contract prices the game of the schools it names, and only that game.

One answer per game and day: every entry point reads it, none judges on its own.
No network: ESPN's and Kalshi's HTTP reads serve small payloads in each API's shape.
"""

import itertools
import json
import os
import subprocess
import sys
from copy import deepcopy

import pytest

from sports_skills import _espn_base, markets
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector
from sports_skills.novig import _connector as novig
from sports_skills.prophetx import _connector as prophetx

DAY = "26DEC22"
SILENT = ""  # a title or label that says nothing


def _team(side, school, mascot, code, short=None):
    """ESPN's competitor. A school of None leaves out ``location``, a mascot of None leaves out ``name``."""
    team = {"id": code, "location": school, "name": mascot, "displayName": f"{school} {mascot}", "abbreviation": code}
    if short is not None:
        team["shortDisplayName"] = short
    return {"homeAway": side, "team": {key: value for key, value in team.items() if value is not None}}


def _game(event_id, away, home, start="2026-12-23T01:00Z", final=False):
    moneyline = {side: {"close": {"odds": "-110"}} for side in ("home", "away")}
    status = {"name": "STATUS_FINAL", "completed": True, "state": "post"} if final else {"name": "STATUS_SCHEDULED"}
    return {
        "id": str(event_id),
        "date": start,
        "status": {"type": status},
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
            {"ticker": f"{ticker}-{code}", "title": f"{label} wins", "yes_bid_dollars": yes, "no_bid_dollars": no, "status": "active"}
            for (label, code), (yes, no) in ((away, ("0.40", "0.60")), (home, ("0.58", "0.42")))
        ],
    }


def _live(away, home, series="KXNCAAMBGAME"):
    """The listing as Kalshi serves it today: the team in ``yes_sub_title``, "<team> wins" as the title."""
    listing = _listing(away, home, series)
    listing["sub_title"] = f"{away[1]} vs {home[1]} (Dec 22)"
    for market, (label, _) in zip(listing["markets"], (away, home)):
        market.update(yes_sub_title=label, no_sub_title=label, subtitle=None)
    return listing


def _generic(listing):
    """The listing with nothing but its codes: no title and no contract label."""
    return {**listing, "title": SILENT, "markets": [{**m, "title": SILENT} for m in listing["markets"]]}


def _variant(listing=None, title=None, labels=None, subtitle=None, stamp=""):
    """``listing`` with another title, contract labels, a subtitle on both contracts, or a start time in its ticker."""
    listing = json.loads(json.dumps(listing or FLORIDA_MIAMI).replace(DAY, DAY + stamp))
    if title is not None:
        listing["title"] = title
    for market, label in zip(listing["markets"], labels or [None, None]):
        if label is not None:
            market["title"] = label
        if subtitle is not None:
            market["subtitle"] = subtitle
    return listing


def _without(game, *keys):
    for competitor in game["competitions"][0]["competitors"]:
        for key in keys:
            competitor["team"].pop(key, None)
    return game


def _retick(listing, old, new):
    return json.loads(json.dumps(listing).replace(old, new))


FAU = ("Florida Atlantic", "Owls", "FAU")
FLORIDA = ("Florida", "Gators", "FLA")
MIAMI_OH = ("Miami (OH)", "RedHawks", "M-OH")
MIAMI = ("Miami", "Hurricanes", "MIA")
DUKE = ("Duke", "Blue Devils", "DUKE")
FLORIDA_STATE = ("Florida State", "Seminoles", "FLA")
KENT_STATE = ("Kent State", "Golden Flashes", "KENT")
OREGON_STATE = ("Oregon State", "Beavers", "ORST")
KANSAS_STATE = ("Kansas State", "Wildcats", "KSU")
OHIO_STATE = ("Ohio State", "Buckeyes", "OSU")
FLORIDA_MIAMI = _listing(("Florida", "FLA"), ("Miami", "MIA"))
# Kalshi's codes are not ESPN's: this listing of Kent State vs Oregon State uses KSU / OSU.
KENT_OREGON = _listing(("Kent State", "KSU"), ("Oregon State", "OSU"))


@pytest.fixture
def venues(monkeypatch):
    """Every provider read answered from ``games`` and ``listings``; venues other than Kalshi list nothing.

    ``partial`` marks ESPN's scoreboard incomplete; ``scoreboard`` lists other games than ``games`` on it;
    ``series_down`` fails Kalshi's game series read.
    """
    from sports_skills import _replay

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setattr(kalshi, "_cache", {})
    monkeypatch.setattr(kalshi, "market_orderbooks", lambda tickers, read_at=None: {t: {"no_dollars": [["0.60", "50"]]} for t in tickers})
    state = {"games": [], "scoreboard": None, "listings": [], "partial": False, "series_down": False, "reads": []}

    def fetch(url, live_fetch, recordable=None):
        state["reads"].append(url)
        if "espn" in url:
            if "summary" in url:
                wanted = url.split("event=")[1].split("&")[0]
                game = next(g for g in state["games"] if g["id"] == wanted)
                return json.dumps({"header": game}).encode(), None
            listed = state["games"] if state["scoreboard"] is None else state["scoreboard"]
            return json.dumps({"events": listed, **({"partial": True} if state["partial"] else {})}).encode(), None
        if "kalshi" in url:
            if "orderbooks" in url:
                tickers = url.split("tickers=")[1].split("&")[0].replace("%2C", ",").split(",")
                books = [{"ticker": t, "orderbook_fp": {"no_dollars": [["0.60", "50"]]}} for t in tickers]
                return json.dumps({"orderbooks": books}).encode(), None
            if state["series_down"] and "series_ticker=KXNCAA" in url:
                return None, {"error": True, "message": "HTTP 503"}
            if "status=open" not in url and "status=" in url:
                return json.dumps({"events": []}).encode(), None
            return json.dumps({"events": state["listings"]}).encode(), None
        return json.dumps([]).encode(), None

    monkeypatch.setattr(_replay, "fetch", fetch)
    return state


ENTRY_POINTS = ("board", "compare_odds", "scan_ev", "scan_arbitrage", "resolve_game_market", "get_live_tick")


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
        call = markets.resolve_game_market if entry == "resolve_game_market" else markets.get_live_tick
        data = call(sport=sport, event_id="1")["data"] or {}
        tickers = {data["kalshi_ticker"]} if data.get("kalshi_ticker") else set()
    return {ticker.rsplit("-", 1)[0] for ticker in tickers}, data.get("warnings") or []


def _outcome(listings, priced, warnings, game="Florida Gators @ Miami Hurricanes"):
    """"P<n>" when game 1 is priced from the first listing, "p<n>" from the second, "-<n>" when from none.

    n is the number of listings refused for game 1 (a slate view also names other games' refusals).
    """
    tickers = [listing["event_ticker"] for listing in listings]
    assert len(priced) <= 1 and priced <= set(tickers)
    warned = [w for w in warnings if w.startswith("Kalshi listing K") and (f"'{game}'" in w or "any of them" in w)]
    named = [listing["event_ticker"] for listing in listings if any(listing["event_ticker"] in w for w in warned)]
    assert len(warned) == len(named) == len(set(named)), warned  # one warning per refused listing
    letter = "-" if not priced else "P" if priced == {tickers[0]} else "p"
    return letter + str(len(warned))


SHAPES = {
    "location and mascot": (),  # ESPN's location, team name (the mascot) and display name
    "location only": ("name",),
    "display name only": ("name", "location"),
}
ROUTES = ("series", "series unavailable")


def _short(short, school):
    """Game 1 is the longer school's; the shorter one plays elsewhere on the slate under other codes."""
    games = [((school, "Cats", "ABC"), DUKE), ((short, "Bears", "DEF"), ("Baylor", "Bears", "BAY"))]
    return games, [_listing((short, "ABC"), ("Duke", "DUKE"))]


def _with_short(game, *shorts):
    for competitor, short in zip(game["competitions"][0]["competitors"], shorts):
        competitor["team"]["shortDisplayName"] = short
    return game


def _boundary():
    wrong = _listing(("North Carolina", "NCCU"), ("Central Michigan", "MICH"))
    for market in wrong["markets"]:
        market["title"] = wrong["title"] + " Winner?"
    return wrong


def _swapped():
    wrong = _variant(title="Florida Gators vs Miami Hurricanes", labels=["Florida Gators", "Miami Hurricanes"])
    for market, said in zip(wrong["markets"], ["Miami Hurricanes", "Florida Gators"]):
        market["yes_sub_title"] = said
    return wrong


def _duplicate(prepend):
    listing = _variant()
    extra = dict(listing["markets"][0], title="Florida State wins", yes_bid_dollars="0.00")
    listing["markets"].insert(0 if prepend else 2, extra)
    return listing


def _child(old, new):
    listing = _variant()
    for market in listing["markets"]:
        market["ticker"] = market["ticker"].replace(old, new)
    return listing


def _extra_contract():
    game_label = "Florida Gators vs Miami Hurricanes"
    listing = _variant(title=SILENT, labels=[game_label, game_label])
    listing["markets"].append(dict(_variant()["markets"][0], title="Florida State wins", ticker="KXNCAAMBGAME-26DEC22FLAMIA-FSU"))
    return listing


SAME_CODE = [((("Florida", "Gators", "ABC"), ("Miami", "Hurricanes", "ABC")))]
RIVALS = [(FLORIDA, MIAMI), (FLORIDA_STATE, ("Miami (OH)", "RedHawks", "MIA"))]
NCCU_MICHIGAN = (("North Carolina Central", "Eagles", "NCCU"), ("Michigan", "Wolverines", "MICH"))
# ESPN's short name for Miami (OH) is "Miami OH"; "Miami" is Miami (FL)'s.
_MIAMI_OH_SHORT = _with_short(_game(1, MIAMI_OH, DUKE), "Miami OH", "Duke")
_MIAMI_OH_FAKE_SHORT = _with_short(_game(1, MIAMI_OH, DUKE), "Miami", "Duke")
PENN_ESPN = ("Penn", "Quakers", "PENN")
AMERICAN, PENN = ("American University", "Eagles", "AMER"), ("Pennsylvania", "Quakers", "PENN")
_AMERICAN_PENN = _with_short(_game(1, AMERICAN, PENN), "American", "Penn")
WASHINGTON, WASHINGTON_STATE = ("Washington", "Huskies", "WASH"), ("Washington State", "Cougars", "WSU")


def _neutral(game, neutral=True):
    """The game at a neutral site, as ESPN's scoreboard marks it."""
    game["competitions"][0]["neutralSite"] = neutral
    return game


UT_MARTIN, DAVIDSON = ("UT Martin", "Skyhawks", "UTM"), ("Davidson", "Wildcats", "DAV")
TTU, DUKE_TTU = ("Texas Tech", "Red Raiders", "TTU"), _live(("Texas Tech", "TTU"), ("Duke", "DUKE"))

# (row, games: (away, home) or ESPN events, listings, outcome per shape (see `_outcome`), ESPN's day incomplete)
ROWS = [
    # -- each listing alone with the Florida @ Miami game
    ("paired", [(FLORIDA, MIAMI)], [FLORIDA_MIAMI], "P0 P0 -1", False),
    ("Kalshi's own shape", [(FLORIDA, MIAMI)], [_live(("Florida", "FLA"), ("Miami", "MIA"))], "P0 P0 -1", False),
    ("display-name labels", [(FLORIDA, MIAMI)], [_variant(labels=["Florida Gators", "Miami Hurricanes"], title="Florida Gators vs Miami Hurricanes")], "P0 P0 P0", False),
    ("code labels", [(FLORIDA, MIAMI)], [_variant(title="FLA vs MIA", labels=["FLA", "MIA"])], "P0 P0 P0", False),
    ("away at home", [(FLORIDA, MIAMI)], [_variant(title="Florida at Miami", labels=[SILENT, SILENT])], "P0 P0 -1", False),
    ("home at away", [(FLORIDA, MIAMI)], [_variant(title="Miami at Florida", labels=[SILENT, SILENT])], "-1 -1 -1", False),
    ("other order vs", [(FLORIDA, MIAMI)], [_variant(title="Miami vs Florida")], "P0 P0 -1", False),
    ("game labels", [(FLORIDA, MIAMI)], [_variant(title="Florida at Miami Winner?", labels=["Florida at Miami Winner?"] * 2)], "-1 -1 -1", False),
    ("ranked title", [(FLORIDA, MIAMI)], [_variant(title="#5 Florida @ Miami", labels=[SILENT, SILENT])], "-1 -1 -1", False),
    ("prefixed title", [(FLORIDA, MIAMI)], [_variant(title="Men's Basketball: Florida VS. Miami", labels=[SILENT, SILENT])], "-1 -1 -1", False),
    ("women's prefix", [(FLORIDA, MIAMI)], [_variant(title="Women's Basketball: Florida vs Miami", labels=[SILENT, SILENT])], "-1 -1 -1", False),
    ("football prefix", [(FLORIDA, MIAMI)], [_variant(title="College Football: Florida vs Miami", labels=[SILENT, SILENT])], "-1 -1 -1", False),
    ("Florida College", [(FLORIDA, MIAMI)], [_variant(title="Florida College vs Miami", labels=[SILENT, SILENT])], "-1 -1 -1", False),
    ("a number", [(FLORIDA, MIAMI)], [_variant(title="Florida vs Miami 2", labels=[SILENT, SILENT])], "-1 -1 -1", False),
    ("codes alone", [(FLORIDA, MIAMI)], [_generic(FLORIDA_MIAMI)], "P0 P0 P0", False),
    ("codes alone, part of the day", [(FLORIDA, MIAMI)], [_generic(FLORIDA_MIAMI)], "-1 -1 -1", True),
    ("names, part of the day", [(FLORIDA, MIAMI)], [_variant(title="FLA vs MIA", labels=["FLA", "MIA"])], "P0 P0 P0", True),
    # Both sides named, the day checked whole and the two schools meeting once on it: Kalshi's order is not the venue.
    ("ticker in the other order", [(FLORIDA, MIAMI)], [_retick(FLORIDA_MIAMI, "FLAMIA", "MIAFLA")], "P0 P0 -1", False),
    ("ticker in the other order, part of the day", [(FLORIDA, MIAMI)], [_retick(FLORIDA_MIAMI, "FLAMIA", "MIAFLA")], "-1 -1 -1", True),
    ("ticker in the other order, a second meeting", [(FLORIDA, MIAMI), _game(2, FLORIDA, MIAMI, start="2026-12-22T17:00Z")], [_retick(FLORIDA_MIAMI, "FLAMIA", "MIAFLA")], "-1 -1 -1", False),
    ("ticker in the other order, codes alone", [(FLORIDA, MIAMI)], [_generic(_retick(FLORIDA_MIAMI, "FLAMIA", "MIAFLA"))], "-1 -1 -1", False),
    ("side title", [(FLORIDA, MIAMI)], [_variant(title="Florida")], "-1 -1 -1", False),
    ("reversed labels", [(FLORIDA, MIAMI)], [_variant(labels=["Miami wins", "Florida wins"])], "-1 -1 -1", False),
    ("one label", [(FLORIDA, MIAMI)], [_variant(title=SILENT, labels=["Florida", SILENT])], "-1 -1 -1", False),
    ("yes_sub_title swapped", [(FLORIDA, MIAMI)], [_swapped()], "-1 -1 -1", False),
    ("game label of another school", [(FLORIDA, MIAMI)], [_variant(labels=["Florida vs Miami (OH)"] * 2)], "-1 -1 -1", False),
    ("another game's title", [(FLORIDA, MIAMI)], [_variant(title="Florida Atlantic vs Miami (OH)")], "-1 -1 -1", False),
    ("another school in the title", [(FLORIDA, MIAMI)], [_variant(title="Florida State vs Miami", labels=[SILENT, SILENT])], "-1 -1 -1", False),
    ("three schools", [(FLORIDA, MIAMI)], [_variant(title="Florida vs Miami vs Duke")], "-1 -1 -1", False),
    ("Kalshi's (FL) on ESPN's Miami", [(FLORIDA, MIAMI)], [_variant(title="Florida vs Miami (FL)", labels=["Florida", "Miami (FL)"])], "P0 P0 -1", False),
    ("Kalshi's (OH) on ESPN's Miami, Kalshi's code", [(FLORIDA, MIAMI)], [_listing(("Florida", "FLA"), ("Miami (OH)", "MOH"))], "-1 -1 -0", False),
    ("Kalshi's (FL), named in the title only", [(FLORIDA, MIAMI)], [_variant(title="Florida vs Miami (FL)", labels=[SILENT, SILENT])], "-1 -1 -1", False),
    ("another school in the subtitle", [(FLORIDA, MIAMI)], [_variant(subtitle="Florida State")], "-1 -1 -1", False),
    ("a longer school in a label", [(FLORIDA, MIAMI)], [_variant(labels=["North Florida", "Miami"])], "-1 -1 -1", False),
    ("a code of nobody", [(FLORIDA, MIAMI)], [_retick(FLORIDA_MIAMI, "FLAMIA-MIA", "FLAMIA-XYZ")], "-1 -1 -1", False),
    ("Florida College's codes", [(FLORIDA, MIAMI)], [_listing(("Florida College", "FLC"), ("Miami", "MIA"))], "-1 -1 -0", False),
    ("Florida College's display name", [(FLORIDA, MIAMI)], [_listing(("Florida College Gators", "FLC"), ("Miami Hurricanes", "MIA"))], "-1 -1 -1", False),
    # -- the ticker: its start, game number, children and series
    ("bad clock", [(FLORIDA, MIAMI)], [_variant(stamp="9999")], "-1 -1 -1", False),
    ("game number", [(FLORIDA, MIAMI)], [_retick(FLORIDA_MIAMI, "FLAMIA", "FLAMIAG2")], "-1 -1 -1", False),
    ("another start", [(FLORIDA, MIAMI)], [_variant(stamp="1200")], "-0 -0 -0", False),
    ("the start", [(FLORIDA, MIAMI)], [_variant(stamp="2000")], "P0 P0 -1", False),
    ("a child of another start", [(FLORIDA, MIAMI)], [_child(DAY, "26DEC221200")], "-1 -1 -1", False),
    ("a child of another day", [(FLORIDA, MIAMI)], [_child(DAY, "26DEC23")], "-1 -1 -1", False),
    ("a child of the women's series", [(FLORIDA, MIAMI)], [_child("KXNCAAMBGAME", "KXNCAAWBGAME")], "-1 -1 -1", False),
    ("the women's series", [(FLORIDA, MIAMI)], [_listing(("Florida", "FLA"), ("Miami", "MIA"), "KXNCAAWBGAME")], "-0 -0 -0", False),
    ("a third contract, appended", [(FLORIDA, MIAMI)], [_duplicate(False)], "-1 -1 -1", False),
    ("a third contract, prepended", [(FLORIDA, MIAMI)], [_duplicate(True)], "-1 -1 -1", False),
    ("a third contract after game labels", [(FLORIDA, MIAMI)], [_extra_contract()], "-1 -1 -1", False),
    # -- two listings, or two games
    ("valid plus refused", [(FLORIDA, MIAMI)], [FLORIDA_MIAMI, _listing(("Florida State", "FSU"), ("Miami", "MIA"))], "P1 P1 -1", False),
    ("two listings of the game", [(FLORIDA, MIAMI)], [FLORIDA_MIAMI, _variant(stamp="2000")], "-2 -2 -2", False),
    ("two listings, other codes", [(FLORIDA, MIAMI)], [_listing(("Florida Gators", "UF"), ("Miami Hurricanes", "UM")), _listing(("Florida", "FLOR"), ("Miami", "MIAM"))], "-2 -2 P0", False),
    ("two listings, other codes, other order", [(FLORIDA, MIAMI)], [_listing(("Florida", "FLOR"), ("Miami", "MIAM")), _listing(("Florida Gators", "UF"), ("Miami Hurricanes", "UM"))], "-2 -2 p0", False),
    ("a repeat earlier in the day", [(FLORIDA, MIAMI), _game(2, FLORIDA, MIAMI, start="2026-12-22T17:00Z")], [FLORIDA_MIAMI], "-1 -1 -1", False),
    ("a finished repeat earlier in the day", [(FLORIDA, MIAMI), _game(2, FLORIDA, MIAMI, start="2026-12-22T17:00Z", final=True)], [FLORIDA_MIAMI], "-1 -1 -1", False),
    ("a repeat, start in the ticker", [(FLORIDA, MIAMI), _game(2, FLORIDA, MIAMI, start="2026-12-22T17:00Z")], [_variant(stamp="2000")], "P0 P0 -1", False),
    ("a finished repeat, start in the ticker", [(FLORIDA, MIAMI), _game(2, FLORIDA, MIAMI, start="2026-12-22T17:00Z", final=True)], [_variant(stamp="2000")], "P0 P0 -1", False),
    ("rival with the codes", RIVALS, [FLORIDA_MIAMI], "P0 P0 -1", False),
    ("rival with the codes, start in the ticker", RIVALS, [_variant(stamp="2000")], "P0 P0 -1", False),
    ("rival with the codes, codes alone", RIVALS, [_generic(FLORIDA_MIAMI)], "-1 -1 -1", False),
    ("another game's codes", [(FAU, MIAMI_OH)], [FLORIDA_MIAMI], "-0 -0 -0", False),
    ("two half matches", [(FLORIDA_STATE, MIAMI), (FLORIDA, DUKE)], [FLORIDA_MIAMI], "-1 -1 -1", False),
    ("two games, same names", [(FLORIDA, MIAMI), (("Florida", "Gators", "UF"), ("Miami", "Hurricanes", "UM"))], [FLORIDA_MIAMI], "-1 -1 -1", False),
    ("other codes, own labels", [(KENT_STATE, OREGON_STATE)], [KENT_OREGON], "P0 P0 -0", False),
    ("other codes, the codes' game too", [(KENT_STATE, OREGON_STATE), (KANSAS_STATE, OHIO_STATE)], [KENT_OREGON], "P0 P0 -0", False),
    ("labels of another game", [(KANSAS_STATE, OHIO_STATE)], [KENT_OREGON], "-1 -1 -1", False),
    ("same codes, nothing named", [(KANSAS_STATE, OHIO_STATE)], [_generic(KENT_OREGON)], "P0 P0 P0", False),
    ("codes ESPN gives two games", [(("Kent State", "Golden Flashes", "KSU"), ("Oregon State", "Beavers", "OSU")), (KANSAS_STATE, OHIO_STATE)], [_generic(KENT_OREGON)], "-1 -1 -1", False),
    ("common codes as labels", [(("Kent State", "Golden Flashes", "KSU"), ("Oregon State", "Beavers", "OSU"))], [_variant(KENT_OREGON, title="KSU vs OSU", labels=["KSU", "OSU"])], "P0 P0 P0", False),
    ("ESPN gives both one code", SAME_CODE, [_listing(("Florida", "ABC"), ("Miami", "MIA"))], "-1 -1 -0", False),
    ("ESPN gives both one code, one label", SAME_CODE, [_variant(_listing(("Florida", "ABC"), ("Miami", "MIA")), labels=[SILENT, "Miami"])], "-1 -1 -0", False),
    # -- names: whole, per side
    ("saint is st.", [(("Saint Louis", "Billikens", "SLU"), OHIO_STATE)], [_listing(("St. Louis", "STL"), ("Ohio State", "OSU"))], "P0 P0 -0", False),
    ("state is not saint", [(("Saint Louis", "Billikens", "SLU"), DUKE)], [_listing(("State Louis", "STL"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("Boston is not Boston College", [(("Boston College", "Eagles", "BC"), DUKE)], [_listing(("Boston", "BU"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("Boston College is not Boston", [(("Boston", "Terriers", "BU"), DUKE)], [_listing(("Boston College", "BC"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("Miami is not Miami (OH)", [(MIAMI_OH, DUKE)], [_listing(("Miami", "MIA"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("ESPN's short name Miami is not Miami (OH)", [_MIAMI_OH_SHORT], [_listing(("Miami", "MIA"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("ESPN's short name Miami OH", [_MIAMI_OH_SHORT], [_listing(("Miami OH", "MOH"), ("Duke", "DUKE"))], "P0 P0 P0", False),
    ("another team's short name, its game ruled out by the opponent", [_MIAMI_OH_FAKE_SHORT, _with_short(_game(2, FLORIDA, MIAMI), "Florida", "Miami")], [_listing(("Miami", "MOH"), ("Duke", "DUKE"))], "P0 P0 P0", False),
    ("another team's short name, its game not ruled out", [_MIAMI_OH_FAKE_SHORT, _game(2, ("Duke Tech", "Bolts", "DKT", "Duke"), (*MIAMI, "Miami"))], [_listing(("Miami", "MOH"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("another team's short name, in the contracts only", [_MIAMI_OH_FAKE_SHORT, _game(2, ("Duke Tech", "Bolts", "DKT", "Duke"), (*MIAMI, "Miami"))], [_variant(_listing(("Miami", "MOH"), ("Duke", "DUKE")), title=SILENT)], "-1 -1 -1", False),
    ("a day's other name, St. for State, ruled out by the opponent", [_with_short(_game(1, ("Alpha State", "Cats", "ALST"), DUKE), "Alpha St", "Duke"), _with_short(_game(2, ("Alpha State University", "Owls", "ASU"), ("Baylor", "Bears", "BAY")), "Alpha State", "Baylor")], [_listing(("Alpha St.", "ALST"), ("Duke", "DUKE"))], "P0 P0 P0", False),
    ("a day's other name, St. for State, not ruled out", [_with_short(_game(1, ("Alpha State", "Cats", "ALST"), DUKE), "Alpha St", "Duke"), _game(2, ("Alpha State University", "Owls", "ASU", "Alpha State"), ("Duke Tech", "Bolts", "DKT", "Duke"))], [_listing(("Alpha St.", "ALST"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("a short name only this team has", [_MIAMI_OH_FAKE_SHORT], [_listing(("Miami", "MOH"), ("Duke", "DUKE"))], "P0 P0 P0", False),
    ("ESPN's short name American", [_AMERICAN_PENN], [_live(("American", "AMER"), ("Penn", "PENN"))], "P0 P0 P0", False),
    ("Washington St. is not Washington", [(WASHINGTON, DUKE)], [_listing(("Washington St.", "WSU"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("Washington is not Washington State", [(WASHINGTON_STATE, DUKE)], [_listing(("Washington", "WASH"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("Grambling St. is ESPN's Grambling", [(("Grambling", "Tigers", "GRAM"), DUKE)], [_live(("Grambling St.", "GRAM"), ("Duke", "DUKE"))], "P0 P0 -1", False),
    ("Grambling St. under another code", [(("Grambling", "Tigers", "GRAM"), DUKE)], [_live(("Grambling St.", "GRST"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("Seattle is ESPN's Seattle U", [(("Seattle U", "Redhawks", "SEA"), DUKE)], [_live(("Seattle", "SEA"), ("Duke", "DUKE"))], "P0 P0 -1", False),
    ("Southern University is ESPN's Southern", [(("Southern", "Jaguars", "SOU"), DUKE)], [_live(("Southern University", "SOU"), ("Duke", "DUKE"))], "P0 P0 -1", False),
    ("Grambling St. when two teams are Grambling", [(("Grambling", "Tigers", "GRAM"), DUKE), (("Grambling State", "Owls", "GRST"), ("Baylor", "Bears", "BAY"))], [_live(("Grambling St.", "GRAM"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("Grambling St. on a day not checked whole", [(("Grambling", "Tigers", "GRAM"), DUKE)], [_live(("Grambling St.", "GRAM"), ("Duke", "DUKE"))], "P0 P0 -1", True),
    ("Appalachian St. is ESPN's App State", [(("App State", "Mountaineers", "APP"), DUKE)], [_live(("Appalachian St.", "APP"), ("Duke", "DUKE"))], "P0 P0 -1", False),
    ("Appalachian St. under another code", [(("App State", "Mountaineers", "APP"), DUKE)], [_live(("Appalachian St.", "APPS"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("Penn St. is not Penn", [(PENN_ESPN, DUKE)], [_live(("Penn St.", "PSU"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("a day's other name, St. for State, on a day not checked whole", [_with_short(_game(1, ("Alpha State", "Cats", "ALST"), DUKE), "Alpha St", "Duke"), _with_short(_game(2, ("Alpha State University", "Owls", "ASU"), ("Baylor", "Bears", "BAY")), "Alpha State", "Baylor")], [_listing(("Alpha St.", "ALST"), ("Duke", "DUKE"))], "-1 -1 -1", True),
    ("a loose name two teams of the day carry", [(("Alpha", "Cats", "ALP"), DUKE), (("Alpha U", "Owls", "ALU"), ("Baylor", "Bears", "BAY"))], [_live(("Alpha St.", "ALP"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("a loose name that is another team's exact name", [(("Cal", "Bears", "CALB"), DUKE), (("Cal Poly", "Mustangs", "CALP"), ("Baylor", "Bears", "BAY"))], [_live(("CALP", "CALB"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("a one-letter word is not the start of Kalshi's", [(("N Alpha", "Cats", "NAL"), DUKE)], [_live(("North Alpha", "NAL"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("USC is not USC Upstate", [(("USC Upstate", "Spartans", "UPST"), DUKE)], [_live(("USC", "USC"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("USC Upstate is not USC", [(("USC", "Trojans", "USC"), DUKE)], [_live(("USC Upstate", "UPST"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("UMass is not UMass Lowell", [(("UMass Lowell", "River Hawks", "UML"), DUKE)], [_live(("UMass", "MASS"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("UMass Boston is not UMass", [(("Massachusetts", "Minutemen", "MASS", "UMass"), DUKE)], [_live(("UMass Boston", "MBOS"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    ("FAU is not Florida", [(FAU, DUKE)], [_listing(("Florida", "FLA"), ("Duke", "DUKE"))], "-1 -1 -1", False),
    # -- the ticker's pair: at a neutral site Kalshi lists the two teams either way round
    ("neutral site, Kalshi's other order", [_neutral(_game(1, DUKE, TTU))], [DUKE_TTU], "P0 P0 -1", False),
    ("home site, Kalshi's other order", [_neutral(_game(1, DUKE, TTU), False)], [DUKE_TTU], "P0 P0 -1", False),
    ("home site, Kalshi's other order, part of the day", [_neutral(_game(1, DUKE, TTU), False)], [DUKE_TTU], "-1 -1 -1", True),
    # -- a label ESPN does not spell, read by the school's own ESPN code when the other side is named
    ("Tennessee-Martin is ESPN's UT Martin by its code", [(UT_MARTIN, DAVIDSON)], [_live(("Tennessee-Martin", "UTM"), ("Davidson", "DAV"))], "P0 P0 -1", False),
    ("an unknown label, its code another team's too", [(UT_MARTIN, DAVIDSON), (("Utah Tech", "Trailblazers", "UTM"), ("Baylor", "Bears", "BAY"))], [_live(("Tennessee-Martin", "UTM"), ("Davidson", "DAV"))], "-1 -1 -1", False),
    ("an unknown label, the other side not named", [(UT_MARTIN, DAVIDSON)], [_live(("Tennessee-Martin", "UTM"), ("Davidson College", "DAV"))], "-1 -1 -1", False),
    ("an unknown label, part of the day", [(UT_MARTIN, DAVIDSON)], [_live(("Tennessee-Martin", "UTM"), ("Davidson", "DAV"))], "-1 -1 -1", True),
    ("an unknown label, ticker in the other order", [(UT_MARTIN, DAVIDSON)], [_retick(_live(("Tennessee-Martin", "UTM"), ("Davidson", "DAV")), "UTMDAV", "DAVUTM")], "-1 -1 -1", False),
    ("an unknown label that is part of the school's name", [(UT_MARTIN, DAVIDSON)], [_live(("Martin", "UTM"), ("Davidson", "DAV"))], "-1 -1 -1", False),
    ("an unknown label on both sides", [(UT_MARTIN, DAVIDSON)], [_live(("Tennessee-Martin", "UTM"), ("Davidson NC", "DAV"))], "-1 -1 -1", False),
    ("an unknown label of another school of the day", [(UT_MARTIN, DAVIDSON), (("Martin Methodist", "RedHawks", "MMU"), ("Baylor", "Bears", "BAY"))], [_live(("Martin", "UTM"), ("Davidson", "DAV"))], "-1 -1 -1", False),
    ("neutral site, a third order", [_neutral(_game(1, DUKE, TTU))], [_retick(DUKE_TTU, "TTUDUKE", "TTDUKE")], "-1 -1 -1", False),
    ("ESPN's short name", [_with_short(_game(1, KANSAS_STATE, ("Michigan State", "Spartans", "MSU")), "Kansas St", "Michigan St")], [_listing(("Kansas St", "KST"), ("Michigan St", "MIST"))], "P0 P0 P0", False),
    ("words joined across sides", [NCCU_MICHIGAN], [_boundary()], "-1 -1 -1", False),
    ("words joined across sides, plain", [NCCU_MICHIGAN], [_listing(("North Carolina", "NCCU"), ("Central Michigan", "MICH"))], "-1 -1 -1", False),
    *[
        (f"{short} is not {school}", *_short(short, school), "-1 -1 -1", False)
        for short, school in [
            ("Texas", "Texas Tech"),
            ("North Carolina", "North Carolina State"),
            ("Michigan", "Michigan State"),
            ("Kansas", "Kansas State"),
            ("Saint Mary's", "Mount St. Mary's"),
        ]
    ],
    ("neutral site", [dict(_game(1, FLORIDA, MIAMI), neutralSite=True)], [_variant(title="Miami vs Florida")], "P0 P0 -1", False),
    # -- real pairs: the display name prices in every shape; the school name in the full and location shapes.
    ("UNC / Duke", [(("North Carolina", "Tar Heels", "UNC"), DUKE)], [_listing(("North Carolina Tar Heels", "UNC"), ("Duke Blue Devils", "DUKE"))], "P0 P0 P0", False),
    ("Michigan / Ohio State", [(("Michigan", "Wolverines", "MICH"), OHIO_STATE)], [_listing(("Michigan Wolverines", "MICH"), ("Ohio State Buckeyes", "OSU"))], "P0 P0 P0", False),
    ("Oklahoma / SMU", [(("Oklahoma", "Sooners", "OU"), ("SMU", "Mustangs", "SMU"))], [_live(("Oklahoma", "OKLA"), ("SMU", "SMU"))], "P0 P0 -1", False),
    ("Indiana State / Kansas", [(("Indiana State", "Sycamores", "INST"), ("Kansas", "Jayhawks", "KU"))], [_live(("Indiana St.", "INDS"), ("Kansas", "KAN"))], "P0 P0 -0", False),
    ("St. Thomas / Hawai'i", [(("St. Thomas", "Tommies", "STMN"), ("Hawai'i", "Rainbow Warriors", "HAW"))], [_live(("St. Thomas", "STTH"), ("Hawaii", "HAWI"))], "P0 P0 -0", False),
    ("Wright State / Miami (OH)", [(("Wright State", "Raiders", "WRST"), MIAMI_OH)], [_live(("Wright St.", "WRGT"), ("Miami (OH)", "MOH"))], "P0 P0 -0", False),
    ("LIU / San Diego State", [(("Long Island University", "Sharks", "LIU"), ("San Diego State", "Aztecs", "SDSU"))], [_live(("LIU", "LIU"), ("San Diego St.", "SDST"))], "P0 P0 -1", False),
]


def _matchup(event):
    """ESPN's "<away> @ <home>" of an event, as a warning names the game."""
    away, home = (c["team"]["displayName"] for c in event["competitions"][0]["competitors"])
    return f"{away} @ {home}"


def _events(games, shape):
    events = []
    for n, game in enumerate(games, 1):
        event = deepcopy(game) if isinstance(game, dict) else _game(n, *game)
        events.append(_without(event, *SHAPES[shape]))
    return events


@pytest.mark.parametrize("entry", ENTRY_POINTS)
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("row, games, listings, outcomes, partial", ROWS, ids=[row[0] for row in ROWS])
def test_every_entry_point_reads_one_answer(venues, row, games, listings, outcomes, partial, route, shape, entry):
    venues.update(games=_events(games, shape), listings=deepcopy(listings), partial=partial, series_down=route != "series")
    priced, warnings = _priced(entry, "cbb")
    expected = outcomes.split()[list(SHAPES).index(shape)] if route == "series" else "-0"
    assert _outcome(listings, priced, warnings, _matchup(venues["games"][0])) == expected
    if route != "series":
        assert any("Kalshi" in w and "fail" in w for w in warnings) or entry == "compare_odds"


def _answers(games, listings, shape, complete=True):
    rows = [_row(event) for event in _events(games, shape)]
    identities = [connector._college_identity(row) for row in rows]
    answers = connector._college_answers("cbb", identities, complete, deepcopy(listings))
    return {game: (answer["priced"] and answer["priced"][0]["event_ticker"], sorted(answer["refused"])) for game, answer in answers.items()}


def _row(event):
    """A scoreboard row as `_fetch_schedule` gives it."""
    from sports_skills.cbb._connector import _normalize_event

    normalized = _normalize_event(event)
    return connector._extract_games("cbb", {"status": True, "data": {"events": [normalized]}})[0]


def test_the_answer_does_not_depend_on_the_order_of_listings_or_contracts():
    for _, games, listings, _, _ in ROWS:
        for shape in SHAPES:
            first = _answers(games, listings, shape)
            for order in itertools.permutations(listings):
                flipped = [{**listing, "markets": listing["markets"][::-1]} for listing in order]
                assert _answers(games, list(order), shape) == first
                assert _answers(games, flipped, shape) == first


_SEED_RUN = """
import json, sys
sys.path[:0] = ["src", "tests"]
import test_college_board_schools as t
print(json.dumps([[t._answers(g, l, s) for s in t.SHAPES] for _, g, l, _, _ in t.ROWS], sort_keys=True, default=str))
"""


def test_the_answer_does_not_depend_on_the_hash_seed():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    runs = []
    for seed in ("0", "2"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "SPORTS_SKILLS_SHARED_CACHE": "off"}
        done = subprocess.run([sys.executable, "-c", _SEED_RUN], cwd=root, env=env, capture_output=True, text=True, check=True)
        runs.append(done.stdout)
    assert runs[0] == runs[1] and runs[0].strip()


def test_each_refusal_says_why(venues):
    cases = [
        (_variant(title="Women's Basketball: Florida vs Miami", labels=[SILENT, SILENT]), "names 'Women's Basketball: Florida' in its title, which is not a name ESPN gives a team of 'Florida Gators @ Miami Hurricanes'"),
        (_variant(title="Florida", labels=[SILENT, SILENT]), "is titled 'Florida', which is not two teams of 'Florida Gators @ Miami Hurricanes'"),
        (_variant(title="Miami at Florida", labels=[SILENT, SILENT]), "with a home team other than ESPN's"),
        (_variant(subtitle="Florida Atlantic"), "names 'Florida Atlantic', which is not a name ESPN gives a team of"),
        (_listing(("Florida", "FLA"), ("Miami (OH)", "MOH")), "names 'Miami (OH)', which is a name ESPN gives a team of 'Florida Gators @ Miami Hurricanes' only with a qualifier dropped, and that team's contract does not both say it and carry ESPN's code"),
        (_variant(stamp="9999"), "cannot be read as the start of"),
        (_duplicate(False), "does not carry exactly two contracts of its own"),
        (_variant(labels=["Miami wins", "Florida wins"]), "its codes and labels do not place both teams"),
    ]
    for listing, said in cases:
        venues.update(games=[_game(1, FLORIDA, MIAMI)], listings=[listing])
        _espn_base._cache.clear()
        kalshi._cache.clear()
        for entry in ENTRY_POINTS:
            _, warnings = _priced(entry, "cbb")
            (warning,) = [w for w in warnings if w.startswith("Kalshi listing K")]
            assert said in warning and warning.endswith("; not used for it"), (entry, warning)
    venues.update(partial=True, listings=[_generic(FLORIDA_MIAMI)])
    _espn_base._cache.clear()
    kalshi._cache.clear()
    (warning,) = [w for w in _priced("compare_odds", "cbb")[1] if w.startswith("Kalshi listing K")]
    assert "matches 'Florida Gators @ Miami Hurricanes' by its codes alone, and the day's other games could not all be checked" in warning
    venues.update(listings=[_retick(FLORIDA_MIAMI, "FLAMIA", "MIAFLA")])
    _espn_base._cache.clear()
    kalshi._cache.clear()
    (warning,) = [w for w in _priced("compare_odds", "cbb")[1] if w.startswith("Kalshi listing K")]
    assert "lists MIAFLA in its ticker, not 'Florida Gators @ Miami Hurricanes' away then home" in warning


def test_a_listing_two_games_take_prices_neither_and_is_named_once(venues):
    games = [_game(1, FLORIDA, MIAMI), _game(2, FLORIDA, MIAMI, start="2026-12-22T17:00Z")]
    venues.update(games=games, listings=[FLORIDA_MIAMI])
    for entry in ENTRY_POINTS:
        priced, warnings = _priced(entry, "cbb")
        assert not priced
        (warning,) = [w for w in warnings if "FLAMIA" in w]
        assert warning == "Kalshi listing KXNCAAMBGAME-26DEC22FLAMIA (Florida vs Miami) matched more than one game of the day; not used for any of them"


def test_the_live_tick_and_the_resolver_carry_the_warnings_of_a_priced_game(venues):
    venues.update(games=[_game(1, FLORIDA, MIAMI)], listings=[FLORIDA_MIAMI, _listing(("Florida State", "FSU"), ("Miami", "MIA"))])
    for call in (markets.resolve_game_market, markets.get_live_tick):
        data = call(sport="cbb", event_id="1")["data"]
        assert data["kalshi_ticker"] == "KXNCAAMBGAME-26DEC22FLAMIA-MIA"
        (warning,) = data["warnings"]
        assert warning.startswith("Kalshi listing KXNCAAMBGAME-26DEC22FSUMIA (Florida State vs Miami)")


def test_a_pair_kalshi_orders_against_espn_is_read_at_a_neutral_site_or_when_the_two_meet_once(venues):
    """Kalshi lists "Eastern Washington vs Washington St." as EWUWSU; ESPN has Washington State at Eastern Washington.

    At a neutral site ESPN's home team is nominal; at a home site the order is read the other way round only
    on a day checked whole on which the two schools meet once.
    """
    ewu, wsu = ("Eastern Washington", "Eagles", "EWU"), ("Washington State", "Cougars", "WSU")
    listing = _live(("Eastern Washington", "EWU"), ("Washington St.", "WSU"))
    for neutral, partial in ((True, False), (True, True), (False, False), (False, True)):
        game = _neutral(_game(1, wsu, ewu, start="2026-12-23T03:00Z"), neutral)
        venues.update(games=[game], listings=[listing], partial=partial)
        _espn_base._cache.clear()
        kalshi._cache.clear()
        for entry in ENTRY_POINTS:
            priced, warnings = _priced(entry, "cbb")
            said = [w for w in warnings if "EWUWSU" in w]
            if neutral or not partial:
                assert priced == {"KXNCAAMBGAME-26DEC22EWUWSU"} and not said, (entry, neutral, partial)
                continue
            assert not priced
            (warning,) = said
            assert "lists EWUWSU in its ticker, not 'Washington State Cougars @ Eastern Washington Eagles' away then home" in warning


def test_cost_one_scoreboard_read_cold_none_warm(venues):
    venues.update(games=[_game(1, FLORIDA, MIAMI)], listings=[FLORIDA_MIAMI])
    for call in (markets.compare_odds, markets.resolve_game_market, markets.get_live_tick):
        venues["reads"].clear()
        # Every venue starts cold: a reply left by an earlier call can expire before the warm one.
        for source in (_espn_base, kalshi, novig, prophetx):
            source._cache.clear()
        call(sport="cbb", event_id="1")
        espn = [url for url in venues["reads"] if "espn" in url]
        kalshi_reads = [url for url in venues["reads"] if "kalshi" in url and "orderbooks" not in url]
        assert len([u for u in espn if "scoreboard" in u]) == 1 and len([u for u in espn if "summary" in u]) == 1
        assert len([u for u in kalshi_reads if "status=open" in u]) == 1
        venues["reads"].clear()
        call(sport="cbb", event_id="1")
        assert [url for url in venues["reads"] if "espn" in url or "/events" in url] == []


def test_a_series_that_does_not_end_is_not_read(venues, monkeypatch):
    """A list Kalshi keeps paging past every limit is an error, not a slate."""
    cursors = itertools.count()
    monkeypatch.setattr(connector, "_SERIES_PAGES", 5)
    monkeypatch.setattr(kalshi, "_request", lambda endpoint, params=None, ttl=0: {"events": [FLORIDA_MIAMI], "cursor": f"more{next(cursors)}"})
    events, error = connector._kalshi_series_events("cbb")
    assert events == [] and "did not end" in error


def test_a_series_whose_cursor_repeats_is_not_read(venues, monkeypatch):
    monkeypatch.setattr(kalshi, "_request", lambda endpoint, params=None, ttl=0: {"events": [FLORIDA_MIAMI], "cursor": "more"})
    events, error = connector._kalshi_series_events("cbb")
    assert events == [] and "repeated a page cursor" in error


def test_two_different_copies_of_one_listing_are_refused_whole(venues):
    """Kalshi listing one ticker twice with different contents: no copy is chosen, whichever comes first."""
    other = json.loads(json.dumps(FLORIDA_MIAMI).replace('"0.40"', '"0.10"'))
    for listings, priced_as in (([FLORIDA_MIAMI, FLORIDA_MIAMI], {"KXNCAAMBGAME-26DEC22FLAMIA"}), ([FLORIDA_MIAMI, other], set()), ([other, FLORIDA_MIAMI], set())):
        venues.update(games=[_game(1, FLORIDA, MIAMI)], listings=listings)
        _espn_base._cache.clear()
        kalshi._cache.clear()
        for entry in ENTRY_POINTS:
            priced, warnings = _priced(entry, "cbb")
            assert priced == priced_as, entry
            said = [w for w in warnings if "FLAMIA" in w]
            assert said == ([] if priced_as else [said[0]]) and (priced_as or "exactly two contracts" in said[0]), (entry, said)


@pytest.mark.parametrize("row", [None, 3, {"event_ticker": "OTHER", "markets": 3}, {"event_ticker": "KXNCAAMBGAME-26DEC22ABCD", "markets": 7}])
def test_a_row_of_the_series_that_is_no_listing_is_named_and_the_others_still_count(venues, row):
    """A row of Kalshi's read that is not an event with a list of contracts gets one warning; Florida at Miami is still priced."""
    venues.update(games=[_game(1, FLORIDA, MIAMI)], listings=[FLORIDA_MIAMI, row])
    for entry in ENTRY_POINTS:
        priced, warnings = _priced(entry, "cbb")
        assert priced == {"KXNCAAMBGAME-26DEC22FLAMIA"}, entry
        unread = [w for w in warnings if "is not an event with a list of contracts" in w]
        assert len(unread) == 1, (entry, warnings)


def test_a_listing_priced_for_its_game_is_not_refused_for_another(venues):
    """Duke at Miami the same day does not warn about the Florida at Miami listing Florida at Miami took."""
    venues.update(games=[_game(1, FLORIDA, MIAMI), _game(2, DUKE, MIAMI, start="2026-12-22T17:00Z")], listings=[FLORIDA_MIAMI])
    for entry in ENTRY_POINTS:
        priced, warnings = _priced(entry, "cbb")
        assert priced == {"KXNCAAMBGAME-26DEC22FLAMIA"}, entry
        assert not [w for w in warnings if "FLAMIA" in w], (entry, warnings)


def test_a_game_missing_from_espns_day_is_not_checked_against_it(venues):
    """ESPN's scoreboard leaves game 1 out, so a listing tied to it by codes alone stays unpriced."""
    venues.update(games=[_game(1, FLORIDA, MIAMI)], scoreboard=[_game(2, DUKE, MIAMI_OH)], listings=[_generic(FLORIDA_MIAMI)])
    for entry in ("compare_odds", "resolve_game_market", "get_live_tick"):
        priced, warnings = _priced(entry, "cbb")
        assert not priced, entry
        (warning,) = [w for w in warnings if "FLAMIA" in w]
        assert "by its codes alone, and the day's other games could not all be checked" in warning


@pytest.mark.parametrize("value, neutral", [(True, True), (False, False), (None, False), ("false", False), ("true", False), (1, False)])
def test_a_neutral_site_is_only_espn_s_true(value, neutral):
    """Only the JSON ``true`` ESPN sends marks a neutral site, in both college sports and in the board's rows."""
    from sports_skills.cbb import _connector as cbb
    from sports_skills.cfb import _connector as cfb

    game = _neutral(_game(1, DUKE, TTU), value)
    for league, normalize in (("cbb", cbb._normalize_event), ("cfb", cfb._normalize_event)):
        event = normalize(game)
        assert event["neutral_site"] is neutral
        row = connector._extract_games(league, {"status": True, "data": {"events": [{**event, "neutral_site": value}]}})[0]
        assert row["neutral_site"] is neutral
        assert connector._college_identity({**row, "neutral_site": value})["neutral"] is neutral
