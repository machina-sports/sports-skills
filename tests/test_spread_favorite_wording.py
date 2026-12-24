"""markets.get_game_lines names a spread's favorite only when its main line is priced near even.

Kalshi's NHL ladder for Boston at the Islanders on Dec 22, 2026 had "New York I wins by over 1.5 goals" at
30/71 as its main line, and the answer called the Islanders the favorite while the books had Boston at -118.
"""

import io
import json
import urllib.request
from pathlib import Path

from sports_skills import _shared_cache, markets
from sports_skills.markets import _connector

FIXTURES = Path(__file__).parent / "fixtures"
LADDER = json.loads((FIXTURES / "kalshi_nhl_spread_20261222.json").read_text())
# Dec 23, 2026: "New Orleans wins by over 1.5 points" and "Oklahoma City wins by over 1.5 points", both 48/53.
LEVEL = json.loads((FIXTURES / "kalshi_nba_spread_20261223.json").read_text())

FAVORITE = (
    "The team named in a spread's main_line with both prices from 40 to 60 cents, and not within a cent of the"
    " other team's line at that number, is the one Kalshi's market favors, by about that margin, though another"
    " book can differ on a close game; prices near 50 cents do not mean that the teams are even."
)
CONTRACT = (
    "A spread's main_line with a price below 40 or above 60 cents, or within a cent of the other team's line at"
    " that number, says only that its team must win by more than that number: it does not say which team is the"
    " favorite."
)


def _lines(monkeypatch, query, cache=None, line="spread", sport="nhl", date="2026-12-22"):
    """The public call, with Kalshi answered at urllib.request.urlopen from the saved ladder."""
    sent = []

    def urlopen(request, *args, **kwargs):
        sent.append(request.full_url)
        ladder = {"KXNHLSPREAD": LADDER, "KXNBASPREAD": LEVEL}
        sent_for = [book for series, book in ladder.items() if f"series_ticker={series}&" in request.full_url + "&"]
        return io.BytesIO(json.dumps(sent_for[0] if sent_for else {"events": [], "cursor": ""}).encode())

    if cache:
        monkeypatch.delenv("SPORTS_SKILLS_SHARED_CACHE", raising=False)
        monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(cache))
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    else:
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    result = markets.get_game_lines(sport=sport, line=line, date=date, query=query)
    assert result["status"] is True, result
    return result, sent


def test_a_spread_priced_far_from_even_does_not_name_a_favorite(monkeypatch):
    result, _ = _lines(monkeypatch, "Boston vs New York I")
    (game,) = result["data"]["kalshi"]
    assert game["main_line"] == {"title": "New York I wins by over 1.5 goals", "yes_price": 30, "no_price": 71}
    message = result["message"]
    assert CONTRACT in message
    assert FAVORITE not in message and "favorite, by" not in message and "points" not in message


def test_a_spread_just_outside_the_band_does_not_name_a_favorite(monkeypatch):
    result, _ = _lines(monkeypatch, "Montreal vs Columbus")
    (game,) = result["data"]["kalshi"]
    assert game["main_line"] == {"title": "Montreal wins by over 1.5 goals", "yes_price": 38, "no_price": 63}
    assert CONTRACT in result["message"] and FAVORITE not in result["message"]


def test_an_answer_with_both_kinds_says_both(monkeypatch):
    """The night's NHL lines asked for at once: one main line at 45/56, two outside the band."""
    result, _ = _lines(monkeypatch, "NHL", line=None)
    prices = [(game["main_line"]["yes_price"], game["main_line"]["no_price"]) for game in result["data"]["kalshi"]]
    assert sorted(prices) == [(30, 71), (38, 63), (45, 56)]
    assert FAVORITE in result["message"] and CONTRACT in result["message"]


def test_a_main_line_priced_the_same_as_the_other_teams_names_no_favorite(monkeypatch):
    """Both teams' lines at 1.5 are 48/53: the one picked as main_line leans neither way."""
    result, _ = _lines(monkeypatch, "Oklahoma City vs New Orleans", sport="nba", date="2026-12-23")
    (game,) = result["data"]["kalshi"]
    assert game["main_line"] == {"title": "New Orleans wins by over 1.5 points", "yes_price": 48, "no_price": 53}
    other = next(m for m in game["markets"] if m["title"] == "Oklahoma City wins by over 1.5 points")
    assert (other["yes_price"], other["no_price"]) == (48, 53)
    assert CONTRACT in result["message"] and "Kalshi's market favors" not in result["message"]


def test_a_main_line_a_cent_from_the_other_teams_names_no_favorite():
    """Dec 16, 2026: Utah at 48 cents and Chicago at 47 to win by over 1.5, in a game Kalshi gave to Chicago."""

    def line(team, yes, no):
        return {"title": f"{team} wins by over 1.5 points", "yes_price": yes, "no_price": no}

    utah = line("Utah", 48, 53)
    assert _connector._priced_as_the_other_team(utah, [utah, line("Chicago", 47, 54)])
    assert not _connector._priced_as_the_other_team(utah, [utah, line("Chicago", 46, 55)])


def test_a_spread_priced_near_even_names_the_team_kalshi_favors(monkeypatch):
    result, _ = _lines(monkeypatch, "St. Louis vs Tampa Bay")
    (game,) = result["data"]["kalshi"]
    assert game["main_line"] == {"title": "Tampa Bay wins by over 1.5 goals", "yes_price": 45, "no_price": 56}
    assert FAVORITE in result["message"] and CONTRACT not in result["message"]


def test_an_answer_stored_with_the_old_wording_is_not_served(monkeypatch, tmp_path):
    """Upgraded, the call would read back the sentence that called the Islanders the favorite."""
    old = "The team named in a spread's main_line is the favorite, by about that many points"
    parts = {"date": "2026-12-22", "line": "spread", "query": "Boston vs New York I", "sport": "nhl"}
    monkeypatch.delenv("SPORTS_SKILLS_SHARED_CACHE", raising=False)
    monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
    _shared_cache.put(
        f"markets:v4:get_game_lines:{json.dumps(parts, sort_keys=True)}",
        {"status": True, "data": {"kalshi": []}, "message": old},
        60,
    )
    result, _ = _lines(monkeypatch, "Boston vs New York I", cache=tmp_path)
    assert result["data"]["kalshi"] and old not in result["message"] and CONTRACT in result["message"]
