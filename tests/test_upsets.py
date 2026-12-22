"""markets.get_upsets: a day's finished games won by the underdog, by the price before the start."""

import pytest

from sports_skills import markets
from sports_skills.cli import _REGISTRY
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector

START = "2026-12-22T01:00Z"  # 8 PM Eastern on December 21
START_TS = 1797901200


def _team(name, abbreviation, score):
    return {"name": name, "abbreviation": abbreviation, "id": "1", "score": score}


def _game(away, home, status="closed", sport="nba"):
    return {
        "sport": sport,
        "event_id": "1",
        "name": f"{away['name']} at {home['name']}",
        "start_time": START,
        "status": status,
        "home": home,
        "away": away,
    }


def _settled(away, home, day="26DEC21"):
    ticker = f"KXNBAGAME-{day}{away}{home}"
    return {"event_ticker": ticker, "markets": [{"ticker": f"{ticker}-{side}"} for side in (away, home)]}


def _candle(end, cents):
    return {"end_period_ts": end, "price": {"close_dollars": f"{cents / 100:.4f}"}}


@pytest.fixture
def night(monkeypatch):
    """One night: Charlotte (20¢) and Phoenix (40¢) won as underdogs, Boston (80¢) as the favorite."""
    state = {
        "games": [
            _game(_team("Phoenix Suns", "PHX", "101"), _team("Minnesota Timberwolves", "MIN", "99")),
            _game(_team("Philadelphia 76ers", "PHI", "96"), _team("Charlotte Hornets", "CHA", "107")),
            _game(_team("Miami Heat", "MIA", "90"), _team("Boston Celtics", "BOS", "120")),
        ],
        "events": [_settled("PHX", "MIN"), _settled("PHI", "CHA"), _settled("MIA", "BOS")],
        "prices": {"PHX": 40, "CHA": 20, "BOS": 80},
        "asked": [],
    }

    def request(path, params=None, ttl=0):
        assert path == "/markets/candlesticks"
        tickers = params["market_tickers"].split(",")
        state["asked"].append(tickers)
        return {
            "markets": [
                {
                    "market_ticker": ticker,
                    # The last price before the start counts, not one from the game.
                    "candlesticks": [
                        _candle(START_TS - 7200, 50),
                        _candle(START_TS, state["prices"][ticker.rsplit("-", 1)[1]]),
                        _candle(START_TS + 3600, 99),
                    ],
                }
                for ticker in tickers
                if ticker.rsplit("-", 1)[1] in state["prices"]
            ]
        }

    monkeypatch.setattr(connector, "_fetch_schedule", lambda sport, date, warnings=None: state["games"] if sport == "nba" else [])
    monkeypatch.setattr(kalshi, "_fetch_events_paged", lambda query, most, ttl=60: (state["events"], None))
    monkeypatch.setattr(kalshi, "_request", request)
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    return state


def test_the_biggest_upset_comes_first_with_its_price_and_score(night):
    result = markets.get_upsets(date="2026-12-21")
    assert result["status"] is True
    assert result["data"]["upsets"] == [
        {
            "sport": "nba",
            "winner": "Charlotte Hornets",
            "loser": "Philadelphia 76ers",
            "score": "107-96",
            "winner_chance_before": 20,
            "start_time": START,
            "ticker": "KXNBAGAME-26DEC21PHICHA-CHA",
        },
        {
            "sport": "nba",
            "winner": "Phoenix Suns",
            "loser": "Minnesota Timberwolves",
            "score": "101-99",
            "winner_chance_before": 40,
            "start_time": START,
            "ticker": "KXNBAGAME-26DEC21PHXMIN-PHX",
        },
    ]
    assert result["data"]["finished_games"] == 3 and result["data"]["games_with_a_price"] == 3
    assert "2 of 3" in result["message"]


def test_only_the_winners_are_priced_in_one_request(night):
    markets.get_upsets(sport="nba", date="2026-12-21")
    assert [sorted(t.rsplit("-", 1)[1] for t in asked) for asked in night["asked"]] == [["BOS", "CHA", "PHX"]]


def test_a_game_still_on_or_without_a_price_is_left_out_and_counted(night):
    night["games"][0]["status"] = "in_progress"
    del night["prices"]["CHA"]
    result = markets.get_upsets(sport="nba", date="2026-12-21")
    assert result["data"]["upsets"] == []
    assert result["data"]["finished_games"] == 2 and result["data"]["games_with_a_price"] == 1
    assert result["data"]["without_a_price"] == ["Philadelphia 76ers at Charlotte Hornets"]


def test_another_day_s_meeting_is_not_priced(night):
    night["events"] = [_settled("PHI", "CHA", day="26DEC19")]
    result = markets.get_upsets(sport="nba", date="2026-12-21")
    assert result["data"]["games_with_a_price"] == 0 and night["asked"] == []


def test_a_school_the_exchange_writes_differently_is_found_by_its_name(night, monkeypatch):
    # ESPN's MIZ is Kalshi's MIZZ.
    # ESPN's schedule row carries each school's name; that is the name a Kalshi label must give.
    illinois = {**_team("Illinois Fighting Illini", "ILL", "80"), "location": "Illinois"}
    missouri = {**_team("Missouri Tigers", "MIZ", "84"), "location": "Missouri"}
    monkeypatch.setattr(
        connector, "_fetch_schedule", lambda sport, date, warnings=None: [_game(illinois, missouri, sport="cbb")] if sport == "cbb" else []
    )
    ticker = "KXNCAAMBGAME-26DEC21ILLMIZZ"
    night["events"] = [
        {
            "event_ticker": ticker,
            "title": "Illinois vs Missouri",
            "markets": [
                {"ticker": f"{ticker}-ILL", "title": "Illinois wins", "yes_sub_title": "Illinois"},
                {"ticker": f"{ticker}-MIZZ", "title": "Missouri wins", "yes_sub_title": "Missouri"},
            ],
        }
    ]
    night["prices"] = {"MIZZ": 30}
    result = markets.get_upsets(sport="cbb", date="2026-12-21")
    assert [(u["winner"], u["winner_chance_before"]) for u in result["data"]["upsets"]] == [("Missouri Tigers", 30)]



def _college_night(monkeypatch, night, away, home, listing, neutral=False):
    game = {**_game(away, home, sport="cbb"), "neutral_site": neutral}
    monkeypatch.setattr(connector, "_fetch_schedule", lambda sport, date, warnings=None: [game] if sport == "cbb" else [])
    ticker, (first, second) = listing
    night["events"] = [
        {
            "event_ticker": ticker,
            "title": f"{first[0]} vs {second[0]}",
            "markets": [
                {"ticker": f"{ticker}-{code}", "title": f"{said} wins", "yes_sub_title": said} for said, code in (first, second)
            ],
        }
    ]
    return markets.get_upsets(sport="cbb", date="2026-12-21")


def test_a_neutral_site_game_kalshi_lists_the_other_way_round_is_priced(night, monkeypatch):
    # At a neutral site ESPN's home team is nominal; Kalshi may list it first.
    duke = {**_team("Duke Blue Devils", "DUKE", "70"), "location": "Duke"}
    texas_tech = {**_team("Texas Tech Red Raiders", "TTU", "75"), "location": "Texas Tech"}
    listing = ("KXNCAAMBGAME-26DEC21TTUDUKE", (("Texas Tech", "TTU"), ("Duke", "DUKE")))
    night["prices"] = {"TTU": 30}
    result = _college_night(monkeypatch, night, duke, texas_tech, listing, neutral=True)
    assert [(u["winner"], u["winner_chance_before"]) for u in result["data"]["upsets"]] == [("Texas Tech Red Raiders", 30)]
    night["prices"] = {"TTU": 30}
    result = _college_night(monkeypatch, night, duke, texas_tech, listing, neutral=False)
    assert result["data"]["upsets"] == []
    assert any("KXNCAAMBGAME-26DEC21TTUDUKE" in w for w in result["data"]["warnings"])


def test_a_settled_listing_of_another_school_with_the_same_codes_is_not_priced(night, monkeypatch):
    # ESPN's Florida is FLA; this listing's FLA is Florida Atlantic, so the price is not this game's.
    duke = {**_team("Duke Blue Devils", "DUKE", "70"), "location": "Duke"}
    florida = {**_team("Florida Gators", "FLA", "75"), "location": "Florida"}
    listing = ("KXNCAAMBGAME-26DEC21DUKEFLA", (("Duke", "DUKE"), ("Florida Atlantic", "FLA")))
    night["prices"] = {"FLA": 30}
    result = _college_night(monkeypatch, night, duke, florida, listing)
    assert result["data"]["upsets"] == []
    assert any("KXNCAAMBGAME-26DEC21DUKEFLA" in w and "Florida Atlantic" in w for w in result["data"]["warnings"])


def test_a_college_game_of_the_next_venue_day_does_not_unprice_this_one(night, monkeypatch):
    # ESPN's list for a date may carry a game played on the next day; each day is judged on its own.
    illinois = {**_team("Illinois Fighting Illini", "ILL", "80"), "location": "Illinois"}
    missouri = {**_team("Missouri Tigers", "MIZ", "84"), "location": "Missouri"}
    later = {
        **_game({**_team("Duke Blue Devils", "DUKE", "70"), "location": "Duke"}, {**_team("Baylor Bears", "BAY", "60"), "location": "Baylor"}, sport="cbb"),
        "event_id": "2",
        "start_time": "2026-12-22T17:00Z",
    }
    games = [_game(illinois, missouri, sport="cbb"), later]
    monkeypatch.setattr(connector, "_fetch_schedule", lambda sport, date, warnings=None: games if sport == "cbb" else [])
    ticker = "KXNCAAMBGAME-26DEC21ILLMIZ"  # codes only: priced only on a day checked whole
    night["events"] = [
        {
            "event_ticker": ticker,
            "title": "",
            "markets": [{"ticker": f"{ticker}-ILL", "title": ""}, {"ticker": f"{ticker}-MIZ", "title": ""}],
        }
    ]
    night["prices"] = {"MIZ": 30}
    result = markets.get_upsets(sport="cbb", date="2026-12-21")
    assert [(u["winner"], u["winner_chance_before"]) for u in result["data"]["upsets"]] == [("Missouri Tigers", 30)]

def test_a_day_without_finished_games_says_so(night):
    night["games"] = []
    result = markets.get_upsets(sport="nba", date="2026-12-21")
    assert result["status"] is True and "No finished games" in result["message"]


def test_a_failed_price_read_is_not_an_empty_ranking(night, monkeypatch):
    monkeypatch.setattr(kalshi, "_fetch_events_paged", lambda query, most, ttl=60: ([], {"error": True, "message": "HTTP 429"}))
    result = markets.get_upsets(sport="nba", date="2026-12-21")
    assert result["status"] is False and "HTTP 429" in result["message"]


def test_without_a_date_it_is_last_night(night, monkeypatch):
    days = []
    monkeypatch.setattr(connector, "_fetch_schedule", lambda sport, date, warnings=None: days.append(date) or [])
    monkeypatch.setattr(connector, "_yesterday", lambda: "2026-12-20")
    markets.get_upsets(sport="nba")
    assert days == ["2026-12-20"]


def test_an_unknown_sport_is_refused(night):
    assert markets.get_upsets(sport="curling")["status"] is False


def test_the_command_line_and_the_first_line_name_it():
    assert _REGISTRY["markets"]["get_upsets"] == {"optional": ["sport", "date"]}
    assert "Biggest upsets" in markets.get_upsets.__doc__.splitlines()[0]


@pytest.mark.parametrize("sport, series", [("cbb", "KXNCAAMBGAME"), ("cfb", "KXNCAAFGAME")])
@pytest.mark.parametrize(
    "row, named",
    [
        (None, "Kalshi listing {series}-row2 is"),
        (3, "Kalshi listing {series}-row2 is"),
        ({"event_ticker": "OTHER", "markets": 3}, "Kalshi listing {series}-row2 (OTHER) is"),
        ({"event_ticker": "{series}-26DEC22ABCD", "markets": 7}, "Kalshi listing {series}-26DEC22ABCD is"),
    ],
)
def test_a_row_of_the_settled_read_that_is_no_listing_is_named_and_the_others_still_count(sport, series, row, named, monkeypatch):
    import json

    from sports_skills import _espn_base, _replay

    if isinstance(row, dict):
        row = {**row, "event_ticker": row["event_ticker"].format(series=series)}
    prefix = f"{series}-26DEC22FLAMIA"
    sides = [("away", "FLA", "Florida", "83"), ("home", "MIA", "Miami", "72")]
    competitors = [
        {"homeAway": side, "winner": side == "away", "score": score, "team": {"id": code, "abbreviation": code, "displayName": name, "location": name}}
        for side, code, name, score in sides
    ]
    competition = {"status": {"type": {"name": "STATUS_FINAL", "completed": True}}, "date": "2026-12-23T01:00Z", "competitors": competitors}
    listing = {
        "event_ticker": prefix,
        "title": "Florida vs Miami",
        "markets": [
            {"ticker": f"{prefix}-{code}", "title": f"{name} wins", "yes_sub_title": name, "result": "yes" if side == "away" else "no"}
            for side, code, name, _ in sides
        ],
    }

    def fetch(url, live_fetch, recordable=None):
        if "scoreboard" in url:
            body = {"events": [{"id": "10", "name": "Florida at Miami", "competitions": [competition]}]} if f"/{'basketball' if sport == 'cbb' else 'football'}/" in url else {"events": []}
        elif "candlesticks" in url:
            body = {"markets": [{"market_ticker": f"{prefix}-FLA", "candlesticks": [{"price": {"close_dollars": "0.23"}, "end_period_ts": 1797984000}]}]}
        else:
            body = {"events": [listing, row], "cursor": ""}
        return json.dumps(body).encode(), None

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setattr(kalshi, "_cache", {})
    monkeypatch.setattr(_replay, "fetch", fetch)
    result = markets.get_upsets(sport=sport, date="2026-12-22")
    assert result["status"] is True
    data = result["data"]
    assert [(u["winner"], u["winner_chance_before"]) for u in data["upsets"]] == [("Florida", 23)]
    unread = [w for w in data.get("warnings") or [] if "is not an event with a list of contracts" in w]
    assert len(unread) == 1 and unread[0].startswith(named.format(series=series))
