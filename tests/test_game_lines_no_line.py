"""get_game_lines without an open line says what the team's schedule says: the game is over, on another day, or has a winner price."""

import pytest

from sports_skills import markets
from sports_skills.kalshi import _connector as kalshi
from sports_skills.markets import _connector as connector

#: The real read; conftest keeps it from the network in every other test.
TEAM_SCHEDULE = connector._team_schedule


def _side(name, code, home_away, score=None, winner=False):
    return {"team": {"name": name, "abbreviation": code}, "home_away": home_away, "score": score, "winner": winner}


def _game(start, away, home, status="not_started", score=(None, None)):
    return {
        "name": f"{away[0]} at {home[0]}",
        "start_time": start,
        "status": status,
        "status_detail": "Final" if status == "closed" else "",
        "neutral_site": False,
        "competitors": [
            _side(*home, "home", score[1], bool(score[1]) and score[1] > score[0]),
            _side(*away, "away", score[0], bool(score[0]) and score[0] > score[1]),
        ],
    }


GSW, MIN, DEN = ("Golden State Warriors", "GS"), ("Minnesota Timberwolves", "MIN"), ("Denver Nuggets", "DEN")
HOU, PHI, GB = ("Houston Texans", "HOU"), ("Philadelphia Eagles", "PHI"), ("Green Bay Packers", "GB")
SCHEDULES = {
    "nba": [
        _game("2026-12-26T03:30Z", DEN, GSW, "closed", (110, 104)),
        _game("2026-12-28T01:30Z", MIN, GSW),
    ],
    "nfl": [
        _game("2026-12-25T01:15Z", HOU, PHI, "closed", (17, 13)),
        _game("2027-01-05T01:15Z", HOU, GB),
    ],
}


def _event(ticker, title, sides):
    return {
        "event_ticker": ticker,
        "title": title,
        "markets": [
            {
                "ticker": f"{ticker}-{side}",
                "title": rung,
                "status": "active",
                "yes_bid_dollars": f"{yes / 100:.4f}",
                "no_bid_dollars": f"{(98 - yes) / 100:.4f}",
            }
            for side, rung, yes in sides
        ],
    }


WINNER = _event("KXNBAGAME-26DEC27MINGSW", "Minnesota at Golden State Winner?", [("MIN", "Minnesota", 53), ("GSW", "Golden State", 45)])
SPREAD = _event("KXNBASPREAD-26DEC27MINGSW", "Minnesota vs Golden State: Spread", [("MIN2", "Minnesota wins by over 1.5 points", 48)])


@pytest.fixture
def venue(monkeypatch):
    """Kalshi's open events by series, and each league's team schedule as ESPN's page gives it."""
    series, asked = {"KXNBAGAME": [WINNER]}, []

    class Module:
        def __init__(self, sport):
            self.sport = sport

        def get_team_schedule(self, *, team_id):
            asked.append(team_id)
            games = SCHEDULES[self.sport]
            if not any(team_id in side["team"]["name"] for side in games[0]["competitors"]):
                return {"status": False, "data": None, "message": f"No single team is called {team_id!r}."}
            return {"status": True, "data": {"events": games, "last_game": games[0], "next_game": games[1]}, "message": ""}

    def fetch(query, max_events, ttl=60, report=None, budget=None):
        return series.get(query["series_ticker"], []), None

    monkeypatch.setattr(kalshi, "_fetch_events_paged", fetch)
    monkeypatch.setattr(connector, "_fetch_schedule", lambda *_args: [])
    monkeypatch.setattr(connector, "_load_sport_module", Module)
    monkeypatch.setattr(connector, "_team_schedule", TEAM_SCHEDULE)
    # No league list here: each game's side is matched on its own.
    monkeypatch.setattr(connector, "_league_teams", lambda sport: [], raising=False)
    return series, asked


def test_the_winner_price_of_the_next_game_comes_with_no_line_yet(venue):
    """"What's the line on the Warriors game?" was "no line yet" while the winner market had them at 47."""
    result = markets.get_game_lines(sport="nba", query="Warriors", date="2026-12-27")
    game = result["data"]["next_game"]
    assert game["name"] == "Minnesota Timberwolves at Golden State Warriors" and game["game_date"] == "2026-12-27"
    sides = game["kalshi_moneyline"]
    assert (sides["away"]["team"], sides["away"]["implied_probability"]) == ("Minnesota Timberwolves", 0.55)
    assert (sides["home"]["team"], sides["home"]["implied_probability"]) == ("Golden State Warriors", 0.47)
    # Told last, after "not open yet ...: say so", the prices were left out of the answer.
    assert result["message"].startswith("Lead with next_game's winner prices, in kalshi_moneyline")
    assert "not open yet" in result["message"]


def test_the_next_games_prices_are_not_the_answer_for_another_day(venue):
    result = markets.get_game_lines(sport="nba", query="Warriors", date="2026-12-29")
    assert result["message"].startswith("Kalshi's line for this request is not open yet")


def test_a_game_already_played_is_not_a_line_that_is_not_open(venue):
    """"Who's favored in Texans vs Eagles?" was "no line yet" two days after Houston won it."""
    result = markets.get_game_lines(sport="nfl", query="Texans", line="spread")
    assert result["data"]["last_game"]["score"] == "Houston Texans 17, Philadelphia Eagles 13"
    assert result["data"]["last_game"]["game_date"] == "2026-12-24"
    assert result["data"]["next_game"]["name"] == "Houston Texans at Green Bay Packers"
    assert "kalshi_moneyline" not in result["data"]["next_game"] and "kalshi_moneyline" not in result["message"]
    assert "over" in result["message"] and "give its result" in result["message"]


def test_the_date_of_a_finished_game_says_that_it_is_over(venue):
    result = markets.get_game_lines(sport="nfl", query="Texans", date="2026-12-24")
    assert "not open yet" not in result["message"] and "is over" in result["message"]


def test_a_day_without_a_game_gives_the_lines_of_the_next_one(venue):
    """"The spread for the Warriors game tonight" was "no spread yet" on a night they did not play."""
    series, _ = venue
    series["KXNBASPREAD"] = [SPREAD]
    result = markets.get_game_lines(sport="nba", query="Warriors", line="spread", date="2026-12-26")
    assert [event["game_date"] for event in result["data"]["kalshi"]] == ["2026-12-27"]
    assert result["message"].startswith("This team has no game on 2026-12-26")


def test_a_day_without_a_game_or_a_line_says_both(venue):
    result = markets.get_game_lines(sport="nba", query="Warriors", date="2026-12-26")
    assert result["message"].startswith("This team has no game on 2026-12-26")
    assert result["data"]["next_game"]["kalshi_moneyline"]["home"]["implied_probability"] == 0.47


def test_two_teams_named_are_read_as_the_first_ones_schedule(venue):
    result = markets.get_game_lines(sport="nfl", query="Texans vs Eagles")
    assert venue[1] == ["Texans"] and result["data"]["last_game"]["score"].startswith("Houston")


def test_a_schedule_that_cannot_be_read_leaves_the_answer_as_it_was(venue, monkeypatch):
    for query in ("Nobody", ""):
        result = markets.get_game_lines(sport="nba", query=query)
        assert result["status"] is True and "not open yet" in result["message"]
        assert "next_game" not in result["data"] and "last_game" not in result["data"]

    def broken(sport):
        raise RuntimeError("down")

    monkeypatch.setattr(connector, "_load_sport_module", broken)
    result = markets.get_game_lines(sport="nba", query="Warriors")
    assert result["status"] is True and "not open yet" in result["message"] and "next_game" not in result["data"]


def test_a_line_that_is_open_needs_no_schedule(venue):
    series, asked = venue
    series["KXNBASPREAD"] = [SPREAD]
    assert markets.get_game_lines(sport="nba", query="Golden State", line="spread")["data"]["lines_listed"] == 1
    assert asked == []


@pytest.fixture
def warriors(venue, monkeypatch):
    """Replace the Warriors' schedule; ``last`` and ``next`` are what ESPN's page is read to say."""

    def put(*games, last=None, coming=None):
        monkeypatch.setattr(connector, "_team_schedule", lambda *_: {"events": list(games), "last_game": last, "next_game": coming})
        return venue[0]

    return put


LAST, NEXT = SCHEDULES["nba"]


@pytest.mark.parametrize("query", ["Texans vs Packers", "Texans at Packers", "Texans vs Eagles"])
def test_two_teams_named_get_their_own_game_only(venue, query):
    """"Eagles vs Cowboys" was led by the prices of Eagles at 49ers."""
    result = markets.get_game_lines(sport="nfl", query=query)
    if "Eagles" in query:
        assert result["message"].startswith("last_game is over") and "next_game" not in result["data"]
    else:
        assert result["data"]["next_game"]["name"].endswith("Packers") and "last_game" not in result["data"]


def test_two_teams_that_do_not_meet_get_no_other_game(venue):
    for params in ({"query": "Warriors vs Lakers"}, {"query": "Warriors vs Lakers", "date": "2026-12-25"}):
        result = markets.get_game_lines(sport="nba", **params)
        assert result["message"].startswith("Kalshi's line for this request is not open yet")
        assert "next_game" not in result["data"] and "last_game" not in result["data"]


def test_two_teams_on_a_day_before_they_meet(venue):
    result = markets.get_game_lines(sport="nba", query="Warriors vs Timberwolves", date="2026-12-27")
    assert result["message"].startswith("Lead with next_game's winner prices")


def test_an_empty_slot_on_the_schedule_is_passed_over(warriors):
    empty = {"name": "", "start_time": "2026-12-28T01:00Z", "status": "unknown", "competitors": []}
    warriors(empty, LAST, NEXT, last=LAST, coming=NEXT)
    result = markets.get_game_lines(sport="nba", query="Warriors", date="2026-12-27")
    assert result["data"]["next_game"]["name"] == NEXT["name"]


@pytest.mark.parametrize("status", ["live", "halftime"])
def test_a_game_being_played_is_not_one_still_to_open(warriors, status):
    now = _game(NEXT["start_time"], MIN, GSW, status, (80, 120))
    warriors(LAST, now, last=LAST, coming=now)
    result = markets.get_game_lines(sport="nba", query="Warriors")
    assert "being played" in result["message"] and "not open yet" not in result["message"]
    assert result["data"]["next_game"]["score"] == "Minnesota Timberwolves 80, Golden State Warriors 120"


def test_a_postponed_game_gives_way_to_the_next_one(warriors):
    off = _game("2026-12-27T01:30Z", DEN, GSW, "postponed")
    warriors(LAST, off, NEXT, last=LAST, coming=NEXT)["KXNBASPREAD"] = [SPREAD]
    result = markets.get_game_lines(sport="nba", query="Warriors", line="spread", date="2026-12-26")
    assert result["message"].startswith("The game on 2026-12-26 is postponed")
    assert [event["game_date"] for event in result["data"]["kalshi"]] == ["2026-12-27"]


def test_the_second_game_of_a_day_is_still_to_come(warriors):
    first = _game("2026-12-27T18:00Z", MIN, GSW, "closed", (90, 95))
    warriors(first, NEXT, last=first, coming=NEXT)
    result = markets.get_game_lines(sport="nba", query="Warriors", date="2026-12-27")
    assert result["message"].startswith("Lead with next_game's winner prices")


def test_only_the_line_asked_for_is_said_to_be_closed(venue):
    message = markets.get_game_lines(sport="nba", query="Warriors", line="spread", date="2026-12-27")["message"]
    assert "its spread is not open yet" in message and "total" not in message


TOTAL = _event(
    "KXNBATOTAL-26DEC27MINGSW", "Minnesota vs Golden State: Total Points", [("229", "Over 229.5 points scored", 50)]
)
ELSEWHERE = _event(
    "KXNBASPREAD-26DEC27DENLAL", "Denver vs Los Angeles L: Spread", [("DEN3", "Denver wins by over 3.5 points", 50)]
)


@pytest.mark.parametrize(
    "asked, full",
    [
        ("GSW", "Golden State"),
        ("Dubs", "Golden State"),
        ("GSW vs MIN", "Minnesota vs Golden State"),
        ("Dubs vs Wolves", "Minnesota vs Golden State"),
    ],
)
@pytest.mark.parametrize(
    "params", [{}, {"line": "spread"}, {"date": "2026-12-27"}, {"line": "total", "date": "2026-12-27"}]
)
def test_a_teams_code_or_nickname_gets_the_lines_its_name_gets(warriors, asked, full, params):
    """ "GSW" and "Dubs" were "not open yet" while "Golden State" had the ladders: Kalshi writes the place."""
    warriors(LAST, NEXT, last=LAST, coming=NEXT).update(KXNBASPREAD=[SPREAD, ELSEWHERE], KXNBATOTAL=[TOTAL])
    expected = markets.get_game_lines(sport="nba", query=full, **params)
    assert expected["data"]["kalshi"] and "DENLAL" not in str(expected["data"]["kalshi"])
    assert markets.get_game_lines(sport="nba", query=asked, **params) == expected


def test_a_code_on_a_day_without_a_game_gets_the_next_games_lines(warriors):
    warriors(LAST, NEXT, last=LAST, coming=NEXT).update(KXNBASPREAD=[SPREAD, ELSEWHERE])
    result = markets.get_game_lines(sport="nba", query="GSW", line="spread", date="2026-12-26")
    assert result["message"].startswith("This team has no game on 2026-12-26")
    assert [event["event_ticker"] for event in result["data"]["kalshi"]] == [SPREAD["event_ticker"]]


def test_a_day_between_two_games_to_come_has_no_game(warriors):
    """The day after one game and before the next was "not open yet", with the earlier game as the next one."""
    later = _game("2026-12-30T03:00Z", DEN, GSW)
    spread = _event(
        "KXNBASPREAD-26DEC29DENGSW",
        "Denver vs Golden State: Spread",
        [("GSW4", "Golden State wins by over 4.5 points", 50)],
    )
    series = warriors(LAST, NEXT, later, last=LAST, coming=NEXT)
    result = markets.get_game_lines(sport="nba", query="Warriors", date="2026-12-28")
    assert result["message"].startswith("This team has no game on 2026-12-28")
    assert (result["data"]["next_game"]["name"], result["data"]["next_game"]["game_date"]) == (
        later["name"],
        "2026-12-29",
    )
    series["KXNBASPREAD"] = [SPREAD, spread]
    result = markets.get_game_lines(sport="nba", query="Warriors", line="spread", date="2026-12-28")
    assert result["message"].startswith("This team has no game on 2026-12-28")
    assert [event["event_ticker"] for event in result["data"]["kalshi"]] == [spread["event_ticker"]]


def test_a_day_after_the_last_listed_game_is_not_said_to_have_none(warriors):
    warriors(LAST, NEXT, last=LAST, coming=NEXT)
    result = markets.get_game_lines(sport="nba", query="Warriors", date="2027-01-03")
    assert "has no game" not in result["message"]


@pytest.mark.parametrize("asked", ["HOU", "Texans", "HOU vs GB"])
def test_a_code_gets_the_lines_in_another_league_too(warriors, asked):
    games = SCHEDULES["nfl"]
    spread = _event(
        "KXNFLSPREAD-27JAN04HOUGB", "Houston at Green Bay: Spread", [("GB3", "Green Bay wins by over 3.5 points?", 50)]
    )
    warriors(*games, last=games[0], coming=games[1])["KXNFLSPREAD"] = [spread]
    expected = markets.get_game_lines(sport="nfl", query="Houston", line="spread")
    assert [event["event_ticker"] for event in expected["data"]["kalshi"]] == [spread["event_ticker"]]
    assert markets.get_game_lines(sport="nfl", query=asked, line="spread") == expected


@pytest.mark.parametrize("read", ["failed", "in part"])
@pytest.mark.parametrize("params", [{}, {"date": "2026-12-27"}, {"date": "2026-12-26"}])
def test_a_list_that_fails_on_the_second_read_is_not_said_to_be_closed(warriors, monkeypatch, read, params):
    """The lines of a game named by code are read again by its teams: a gap in that read is no closed line."""
    series = warriors(LAST, NEXT, last=LAST, coming=NEXT)
    series.update(KXNBASPREAD=[SPREAD, ELSEWHERE], KXNBATOTAL=[TOTAL])
    fetch, reads = kalshi._fetch_events_paged, {}

    def second_fails(query, max_events, ttl=60, report=None, budget=None):
        name = query["series_ticker"]
        reads[name] = reads.get(name, 0) + 1
        if name != "KXNBAGAME" and reads[name] > 1:
            return ([ELSEWHERE] if read == "in part" else []), {"error": True, "message": "HTTP 429"}
        return fetch(query, max_events, ttl, report, budget)

    monkeypatch.setattr(kalshi, "_fetch_events_paged", second_fails)
    result = markets.get_game_lines(sport="nba", query="GSW", **params)
    assert reads["KXNBASPREAD"] == 2 and reads["KXNBATOTAL"] == 2
    assert result["status"] is True and result["data"]["kalshi"] == []
    assert "not open yet" not in result["message"] and "do not say the line is not open" in result["message"]
    assert result["data"]["warnings"] and result["data"]["next_game"]["name"] == NEXT["name"]


@pytest.mark.parametrize("sport", ["epl", "mls", "laliga"])
def test_a_league_without_an_espn_schedule_here_answers_without_one(venue, sport):
    """A soccer league with no line found raised a KeyError looking up its ESPN schedule path."""
    _, asked = venue
    result = markets.get_game_lines(sport=sport, query="Arsenal vs Chelsea")
    assert result["status"] and result["message"].startswith("Kalshi's line for this request is not open yet")
    assert asked == []


@pytest.mark.parametrize("opponent", ["勇士", "???", "!!"])
def test_an_opponent_of_no_words_is_no_team(venue, opponent):
    """"Warriors vs 勇士" was answered with the Warriors' next game against anyone."""
    result = markets.get_game_lines(sport="nba", query=f"Warriors vs {opponent}", date="2026-12-27")
    assert "next_game" not in result["data"] and "last_game" not in result["data"]
    assert "kalshi_moneyline" not in result["message"]


@pytest.mark.parametrize("team", ["勇士", "???"])
def test_a_first_team_of_no_words_reads_no_schedule(venue, team):
    _, asked = venue
    result = markets.get_game_lines(sport="nba", query=f"{team} vs Timberwolves", date="2026-12-27")
    assert asked == [] and "next_game" not in result["data"]


NFL_SPREAD = _event("KXNFLSPREAD-27JAN04HOUGB", "Houston at Green Bay: Spread", [("HOU3", "Houston wins by over 2.5 points", 50)])
DUKE_SPREAD = _event("KXNCAAMBSPREAD-27JAN03DUKEUNC", "Duke at North Carolina: Spread", [("DUKE3", "Duke wins by over 3.5 points", 51)])


@pytest.fixture
def open_lines(venue):
    """Open spreads whose titles name the first team asked, so the market search alone would find them."""
    series, asked = venue
    series.update(KXNBASPREAD=[SPREAD], KXNFLSPREAD=[NFL_SPREAD], KXNCAAMBSPREAD=[DUKE_SPREAD])
    return asked


@pytest.mark.parametrize(
    ("sport", "query"),
    [
        ("nba", "???"), ("nba", "!!"), ("nfl", "???"), ("cbb", "???"),
        ("nba", "Minnesota vs ???"), ("nba", "??? vs Minnesota"), ("nba", "Minnesota @ !!"), ("nba", "!! @ Minnesota"),
        ("nba", "Minnesota at ---"), ("nba", "Minnesota vs 勇士"), ("nfl", "Houston vs ???"), ("nfl", "??? @ Houston"),
        ("cbb", "Duke vs ???"), ("cbb", "??? @ Duke"),
    ],
)  # fmt: skip
def test_a_query_with_a_side_of_no_words_lists_no_game(open_lines, sport, query):
    """"???" listed the whole slate, and "Boston vs ???" Boston's game against anyone: no side may be read as any team."""
    result = markets.get_game_lines(sport=sport, query=query)
    data = result["data"]
    assert data["kalshi"] == [] and data["lines_shown"] == 0 and "next_game" not in data and "last_game" not in data
    assert result["message"].startswith("No team can be read from ") and "not open yet" in result["message"]
    assert open_lines == []


@pytest.mark.parametrize(
    ("sport", "query", "ticker"),
    [
        ("nba", "Minnesota", "KXNBASPREAD-26DEC27MINGSW"), ("nba", "Minnesota vs", "KXNBASPREAD-26DEC27MINGSW"),
        ("nba", "Minnesota @", "KXNBASPREAD-26DEC27MINGSW"), ("nba", "Minnesota vs Golden State", "KXNBASPREAD-26DEC27MINGSW"),
        ("nfl", "Houston", "KXNFLSPREAD-27JAN04HOUGB"), ("cbb", "Duke", "KXNCAAMBSPREAD-27JAN03DUKEUNC"),
    ],
)  # fmt: skip
def test_a_team_named_alone_or_with_a_blank_side_keeps_its_lines(open_lines, sport, query, ticker):
    result = markets.get_game_lines(sport=sport, query=query)
    assert [event["event_ticker"] for event in result["data"]["kalshi"]] == [ticker], result["message"]


def test_a_blank_query_still_lists_every_game(open_lines):
    result = markets.get_game_lines(sport="nba", query="")
    assert [event["event_ticker"] for event in result["data"]["kalshi"]] == ["KXNBASPREAD-26DEC27MINGSW"]


def test_a_name_the_team_lookups_know_is_read_in_any_script(monkeypatch):
    from sports_skills import _espn_base

    monkeypatch.setitem(_espn_base._TEAM_NICKNAMES, "basketball/nba", {"勇士": "Warriors"})
    assert connector._nameless_side("nba", "勇士") == "" and connector._nameless_side("nba", "Celtics vs 勇士") == ""
    assert connector._nameless_side("nba", "Celtics vs 骑士") == "骑士"
    assert [connector._nameless_side("nba", q) for q in ("", None, "Celtics @", "Atlético", "BOS vs UTA")] == [""] * 5
