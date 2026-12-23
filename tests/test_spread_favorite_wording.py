"""markets.get_game_lines names a spread's favorite only when its main line is priced near even.

Kalshi's NHL ladder for Boston at the Islanders on Dec 22, 2026 had "New York I wins by over 1.5 goals" at
30/71 as its main line, and the answer called the Islanders the favorite while the books had Boston at -118.
"""

import io
import json
import urllib.request
from pathlib import Path

from sports_skills import _shared_cache, markets

LADDER = json.loads((Path(__file__).parent / "fixtures" / "kalshi_nhl_spread_20261222.json").read_text())

FAVORITE = (
    "The team named in a spread's main_line with both prices from 40 to 60 cents is the favorite, by about that"
    " margin: prices near 50 cents mean that the number is right, not that the teams are even."
)
CONTRACT = (
    "A spread's main_line with a price below 40 or above 60 cents says only that its team must win by more than"
    " that number: it does not say which team is the favorite."
)


def _lines(monkeypatch, query, cache=None):
    """The public call, with Kalshi answered at urllib.request.urlopen from the saved ladder."""
    sent = []

    def urlopen(request, *args, **kwargs):
        sent.append(request.full_url)
        series = "KXNHLSPREAD" if "series_ticker=KXNHLSPREAD" in request.full_url else None
        return io.BytesIO(json.dumps(LADDER if series else {"events": [], "cursor": ""}).encode())

    if cache:
        monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(cache))
        monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "60")
    else:
        monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    result = markets.get_game_lines(sport="nhl", line="spread", date="2026-12-22", query=query)
    assert result["status"] is True, result
    return result, sent


def test_a_spread_priced_far_from_even_does_not_name_a_favorite(monkeypatch):
    result, _ = _lines(monkeypatch, "Boston vs New York I")
    (game,) = result["data"]["kalshi"]
    assert game["main_line"] == {"title": "New York I wins by over 1.5 goals", "yes_price": 30, "no_price": 71}
    message = result["message"]
    assert CONTRACT in message
    assert FAVORITE not in message and "favorite, by" not in message and "points" not in message


def test_a_spread_priced_near_even_names_its_team_the_favorite(monkeypatch):
    result, _ = _lines(monkeypatch, "St. Louis vs Tampa Bay")
    (game,) = result["data"]["kalshi"]
    assert game["main_line"] == {"title": "Tampa Bay wins by over 1.5 goals", "yes_price": 45, "no_price": 56}
    assert FAVORITE in result["message"] and CONTRACT not in result["message"]


def test_an_answer_stored_with_the_old_wording_is_not_served(monkeypatch, tmp_path):
    """Upgraded, the call would read back the sentence that called the Islanders the favorite."""
    old = "The team named in a spread's main_line is the favorite, by about that many points"
    parts = {"date": "2026-12-22", "line": "spread", "query": "Boston vs New York I", "sport": "nhl"}
    monkeypatch.setenv("SPORTS_SKILLS_CACHE_DIR", str(tmp_path))
    _shared_cache.put(
        f"markets:v4:get_game_lines:{json.dumps(parts, sort_keys=True)}",
        {"status": True, "data": {"kalshi": []}, "message": old},
        60,
    )
    result, _ = _lines(monkeypatch, "Boston vs New York I", cache=tmp_path)
    assert result["data"]["kalshi"] and old not in result["message"] and CONTRACT in result["message"]
