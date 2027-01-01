"""get_game_preview: one team's next game, from one game page and its prices (no network)."""

from unittest.mock import patch

from sports_skills import nba  # loaded before espn_summary is patched, or it would keep the patch
from sports_skills.markets import _connector as c

GAME = {
    "sport": "nba", "event_id": "9", "status": "not_started", "status_detail": "12/27 - 8:30 PM EST",
    "start_time": "2026-12-28T01:30Z", "broadcasts": ["NBA League Pass"],
    "home": {"name": "Golden State Warriors", "abbreviation": "GS", "id": "9", "score": "0", "record": "15-16", "location": "Golden State", "short_name": "Warriors"},
    "away": {"name": "Minnesota Timberwolves", "abbreviation": "MIN", "id": "16", "score": "0", "record": "21-11", "location": "Minnesota", "short_name": "Timberwolves"},
}  # fmt: skip
BOTH = {
    "kalshi": {"home": "KX-GSW", "away": "KX-MIN", "event_ticker": "KXGAME-G1"},
    "polymarket": {"home": "10", "away": "11", "market_id": "7", "slug": "nba-min-gsw-2026-12-27"},
}
WARRIORS = {"id": "9", "displayName": "Golden State Warriors", "abbreviation": "GS"}
WOLVES = {"id": "16", "displayName": "Minnesota Timberwolves", "abbreviation": "MIN"}


def _meeting(state, home, away):
    return {"date": "2026-10-29T00:00Z", "status": state, "competitors": [
        {"homeAway": "home", "team": WOLVES, "score": home}, {"homeAway": "away", "team": WARRIORS, "score": away}]}  # fmt: skip


SUMMARY = {
    "gameInfo": {"venue": {"fullName": "Chase Center"}},
    "header": {"competitions": [{"competitors": [
        {"id": "9", "record": [{"type": "total", "summary": "15-16", "displayValue": "15-16, 30 PTS"}, {"type": "home", "displayValue": "10-4"}]},
        {"id": "16", "record": [{"type": "total", "displayValue": "21-11"}, {"type": "road", "displayValue": "11-3"}]}]}]},
    "boxscore": {"teams": [
        {"team": WOLVES, "statistics": [{"name": "avgPoints", "label": "Points Per Game", "displayValue": "115.3"}]},
        {"team": WARRIORS, "statistics": [{"name": "avgPoints", "label": "Points Per Game", "displayValue": "112.0"}]}]},
    "lastFiveGames": [{"team": WARRIORS, "events": [
        {"gameDate": "2026-12-24T03:30Z", "atVs": "@", "gameResult": "L", "score": "114-109", "opponent": {"displayName": "LA Clippers"}}]}],
    "leaders": [{"team": WARRIORS, "leaders": [{"displayName": "Points", "leaders": [
        {"displayValue": "18.2", "athlete": {"displayName": "Yaxel Lendeborg"}}]}, {"displayName": "Assists", "leaders": []}]}],
    # ESPN's game page stops at five players a team, so it is not where injuries are read.
    "injuries": [{"team": WARRIORS, "injuries": [{"status": "Out", "athlete": {"displayName": "Only On The Page"}}]}],
    "seasonseries": [{"type": "season", "summary": "GS leads series 1-0", "events": [_meeting("post", "114", "119"), _meeting("pre", "0", "0")]}],
}  # fmt: skip
REPORT = {"status": True, "data": {"teams": [{"team_id": "9", "injuries": [
    {"name": "De'Anthony Melton", "position": "G", "status": "Out", "type": "Knee"},
    {"name": "Stephen Curry", "position": "G", "status": "Day-To-Day", "type": ""}]}]}}  # fmt: skip


def _line(ticker, line, title, main=True):
    rungs = [{"ticker": f"{ticker}-1", "title": title, "yes_price": 52, "no_price": 49}, {"ticker": f"{ticker}-2", "title": "Another rung", "yes_price": 60, "no_price": 41}]  # fmt: skip
    return {"event_ticker": ticker, "line": line, **({"main_line": {"title": title}} if main else {}), "markets": rungs}


LINES = {"status": True, "data": {"kalshi": [
    _line("KXSPREAD-G1", "spread", "Golden State wins by over 1.5 Points"),
    _line("KXTOTAL-G2", "total", "Over 210.5 points scored"),
    _line("KXTOTAL-G1", "total", "Over 229.5 points scored", main=False)]}}  # fmt: skip
WINNERS = [{"event_ticker": "KXGAME-G2", "markets": []}, {"event_ticker": "KXGAME-G1", "markets": [{"ticker": "KX-MIN"}, {"ticker": "KX-GSW"}]}]
POLY = [{"market_id": "8"}, {"market_id": "7", "title": "Timberwolves vs. Warriors"}]


#: ESPN's team list, as the league's lookups read it.
LEAGUE = [
    {"id": "9", "displayName": "Golden State Warriors", "shortDisplayName": "Warriors", "name": "Warriors", "location": "Golden State", "abbreviation": "GS"},
    {"id": "16", "displayName": "Minnesota Timberwolves", "shortDisplayName": "Timberwolves", "name": "Timberwolves", "location": "Minnesota", "abbreviation": "MIN"},
    {"id": "13", "displayName": "Los Angeles Lakers", "shortDisplayName": "Lakers", "name": "Lakers", "location": "Los Angeles", "abbreviation": "LAL"},
    {"id": "12", "displayName": "LA Clippers", "shortDisplayName": "Clippers", "name": "Clippers", "location": "LA", "abbreviation": "LAC"},
]  # fmt: skip


def _run(game=GAME, contracts=BOTH, summary=SUMMARY, finished=(), lines=LINES, report=REPORT, query="Warriors", more=()):
    rows = [{**one, "identity": {**c._scheduled_game_identity(one), "sport": "nba"}, "contracts": contracts, "notes": []} for one in (game, *more)]  # fmt: skip

    def slate(params, over=None):
        over.extend(finished)
        return None, [] if finished else rows, [], []

    with (
        patch.object(c, "_slate_contracts", side_effect=slate),
        patch.object(c, "_search_kalshi", return_value=WINNERS),
        patch.object(c, "_search_polymarket", return_value=POLY),
        patch.object(c, "get_game_lines", return_value=lines),
        patch("sports_skills._espn_base.espn_summary", return_value=summary),
        patch.object(nba, "get_injuries", return_value=report),
        patch.object(c, "_league_teams", return_value=LEAGUE),
        patch.object(c, "_fetch_schedule", return_value=rows),
    ):
        return c.get_game_preview({"params": {"sport": "nba", "query": query}})


def test_one_lookup_holds_what_a_preview_needs():
    result = _run()
    assert result["status"], result["message"]
    data = result["data"]
    assert data["matchup"] == "Minnesota Timberwolves @ Golden State Warriors"
    assert data["start_time"] == "2026-12-28T01:30Z" and data["venue"] == "Chase Center"
    home, away = data["home"], data["away"]
    assert home["records"] == {"total": "15-16", "home": "10-4"} and away["records"]["road"] == "11-3"
    assert home["season"] == {"Points Per Game": "112.0"} and away["season"] == {"Points Per Game": "115.3"}
    assert home["leaders"] == ["Points: Yaxel Lendeborg, 18.2"]
    assert home["last_games"] == [{"date": "2026-12-24T03:30Z", "game": "lost to LA Clippers 114-109, away"}]
    assert home["injuries"] == ["De'Anthony Melton (G): Out, Knee", "Stephen Curry (G): Day-To-Day"]
    assert data["past_meetings"] == [{"date": "2026-10-29T00:00Z", "score": "Golden State Warriors 119, Minnesota Timberwolves 114"}]
    assert data["sport"] == "nba" and data["event_id"] == "9"


def test_its_markets_are_this_game_and_one_line_each():
    data = _run()["data"]
    winner, spread = data["kalshi_markets"]
    assert winner == WINNERS[1]
    assert spread["event_ticker"] == "KXSPREAD-G1" and [m["ticker"] for m in spread["markets"]] == ["KXSPREAD-G1-1"]
    assert data["polymarket_markets"] == [POLY[1]]


def test_a_team_without_a_list_is_not_called_healthy():
    away = _run()["data"]["away"]
    assert away["injuries"] == [] and away["last_games"] == []
    assert any("not confirmed healthy" in note for note in _run()["data"]["notes"])


def test_what_could_not_be_read_is_said():
    down = {"status": False, "data": None, "message": "down"}
    data = _run(summary=None, contracts={}, lines=down, report=down)["data"]
    assert "kalshi_markets" not in data and "polymarket_markets" not in data
    notes = " ".join(data["notes"])
    assert "game page could not be read" in notes and "No market could be read" in notes and "No injury report" in notes


def _side(team_id, name, location, code):
    return {"name": name, "abbreviation": code, "id": team_id, "score": "0", "location": location, "short_name": name.split()[-1]}


def test_a_name_of_two_clubs_that_both_play_is_asked_back():
    """Both Los Angeles clubs play: the preview was of whichever game came first."""
    lakers = {**GAME, "event_id": "10", "home": _side("13", "Los Angeles Lakers", "Los Angeles", "LAL")}
    clippers = {**GAME, "event_id": "11", "home": _side("12", "LA Clippers", "LA", "LAC")}
    result = _run(game=lakers, more=[clippers], query="Los Angeles")
    assert not result["status"]
    assert result["message"] == "'Los Angeles' fits more than one NBA team that plays: LA Clippers, Los Angeles Lakers. Which one?"
    data = _run(game=lakers, more=[clippers], query="Lakers")["data"]
    assert data["event_id"] == "10" and data["matchup"] == "Minnesota Timberwolves @ Los Angeles Lakers"


def test_a_game_that_is_over_is_not_previewed():
    over = {**GAME, "status": "closed", "identity": c._scheduled_game_identity(GAME)}
    result = _run(finished=[over])
    assert not result["status"] and "is over" in result["message"]


def test_a_game_under_way_says_so():
    data = _run(game={**GAME, "status": "live", "status_detail": "3:12 - 2nd"})["data"]
    assert data["score"] == "MIN 0, GS 0" and any("under way" in note for note in data["notes"])


def test_the_day_of_a_reader_east_of_the_us_finds_the_evening_game():
    """5:30 PM Pacific on Dec 27 is Dec 28 in Europe: read with that day, the slate had no game."""
    row = {**GAME, "identity": {**c._scheduled_game_identity(GAME), "sport": "nba"}, "contracts": {}, "notes": []}
    asked = []

    def slate(params, over=None):
        asked.append(params["date"])
        return None, [row] if params["date"] == "2026-12-27" else [], [], []

    with patch.object(c, "_slate_contracts", side_effect=slate), patch.object(c, "_league_teams", return_value=LEAGUE):
        assert c._games_of_day({"sport": "nba", "query": "Warriors", "date": "2026-12-28"}, [])[1] == [row]
        assert asked == ["2026-12-28", "2026-12-27"]
        # The evening before, but already over by the day asked about: another game.
        early = {**row, "identity": {**row["identity"], "start_utc": row["identity"]["start_utc"].replace(day=27)}}
        row = early
        assert c._games_of_day({"sport": "nba", "query": "Warriors", "date": "2026-12-28"}, [])[1] == []
        asked.clear()
        c._games_of_day({"sport": "nba", "query": "Warriors", "date": None}, [])
        assert asked == [None]


def test_a_query_of_no_words_is_refused_as_an_empty_one():
    """"???" previewed the first game of the day, though "" was refused."""
    for query in ("???", "!!", " - "):
        result = _run(query=query)
        assert not result["status"] and result["message"] == "query is required: one of the two teams", query


def test_a_side_of_no_words_is_no_team_to_preview():
    """"??? vs Boston" and "Boston @ ???" previewed Boston's game against anyone."""
    for query in ("??? vs Warriors", "!! vs Warriors", "勇士 vs Warriors", "Warriors @ ???", "??? @ Warriors", "Warriors at ---"):
        result = _run(query=query)
        assert not result["status"] and result["message"].startswith("No team can be read from "), query
    assert _run(query="Warriors @")["status"]
