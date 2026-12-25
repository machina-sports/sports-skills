"""Players, fighters and clubs under the names people type, not only the listed spelling."""

import json
import urllib.parse

import pytest

from sports_skills import _espn_base, _espn_player
from sports_skills._names import people, same_person, surname
from sports_skills.cricket import _cricsheet
from sports_skills.football import _connector as football
from sports_skills.mma import _connector as mma
from sports_skills.mma import _espn as mma_espn


@pytest.mark.parametrize("asked,listed", [
    ("JaMarr Chase", "Ja'Marr Chase"), ("JD Martinez", "J.D. Martinez"), ("Alexander Ovechkin", "Alex Ovechkin"),
    ("Vlad Guerrero", "Vladimir Guerrero Jr."), ("Vinicius Jr", "Vinícius Júnior"), ("Mo Salah", "Mohamed Salah"),
])
def test_one_person_two_spellings(asked, listed):
    assert same_person(asked, listed)


@pytest.mark.parametrize("asked,listed", [
    ("Anthony Edwards", "Justin Edwards"), ("Guerrero", "Vladimir Guerrero Jr."), ("J Smith", "Josh Smith"),
    ("Ken Griffey Sr.", "Ken Griffey Jr."), ("Chase Brown", "Chase Claypool"), ("", "Nene"),
])
def test_two_people(asked, listed):
    assert not same_person(asked, listed)


def test_who_still_plays_goes_first():
    rows = [{"name": "Vladimir Guerrero", "is_active": False}, {"name": "Vladimir Guerrero Jr.", "is_active": True}]
    assert people("Vladimir Guerrero Jr.", rows) == rows[1:]
    assert surname("Vlad Guerrero Jr.") == "guerrero"


def _searches(monkeypatch, listed):
    """ESPN's player search: it answers only for a word of the listed name."""
    asked = []

    def fetch(url, **_):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["query"][0]
        asked.append(query)
        items = [{"type": "player", "id": str(n), "displayName": name, "isActive": True}
                 for n, name in enumerate(listed) if query.casefold() in name.casefold()]
        return json.dumps({"items": items}).encode(), None

    monkeypatch.setattr(_espn_player, "_http_fetch", fetch)
    monkeypatch.setattr(_espn_base, "_cache", {})
    return asked


def test_a_player_is_searched_again_by_surname(monkeypatch):
    asked = _searches(monkeypatch, ["Chase Young", "Ja'Marr Chase"])
    monkeypatch.setattr(_espn_player, "_by_name", lambda players, name: {"error": True, "message": players[0]["name"]})
    monkeypatch.setattr(_espn_player, "_team_injuries", lambda *_: None)
    assert _espn_player.espn_player_status("football/nfl", {"player_name": "JaMarr Chase"}, None)["message"] == "Ja'Marr Chase"
    assert asked == ["JaMarr Chase", "chase"]


def test_several_fighters_are_named_with_their_ids(monkeypatch):
    found = [{"fighter_id": "1", "fighter": "Ilia Topuria"}, {"fighter_id": "2", "fighter": "Aleksandre Topuria"}]
    monkeypatch.setattr(mma_espn, "find_fighter", lambda name: found)
    message = mma.get_fighter_bouts({"params": {"fighter": "Topuria"}})["message"]
    assert "Ilia Topuria (1), Aleksandre Topuria (2)" in message


def test_cricsheet_initials():
    assert _cricsheet._by_initials("Virat Kohli", "V Kohli")
    assert _cricsheet._by_initials("Joe Root", "JE Root")
    assert not _cricsheet._by_initials("Virat Kohli", "A Kohli")
    assert not _cricsheet._by_initials("Kohli", "V Kohli")


def _clubs(monkeypatch, clubs):
    items = [{"id": i, "displayName": n, "defaultLeagueSlug": league} for i, n, league in clubs]
    monkeypatch.setattr(football, "_espn_team_search_items", lambda query: (items, None))


@pytest.mark.parametrize("read", ["get_team_profile", "get_head_to_head", "get_team_strength", "get_match_forecast"])
def test_a_club_name_that_fits_several_is_a_question_not_the_first_club(monkeypatch, read):
    _clubs(monkeypatch, [("20232", "Inter Miami CF", "usa.1"), ("110", "Internazionale", "ita.1")])
    result = getattr(football, read)({"params": {"team_id": "Inter", "team_id_2": "360"}})
    assert result["error"] is True
    assert "Inter Miami CF (20232" in result["message"] and "Internazionale (110" in result["message"]


def test_a_club_nickname_is_searched_by_its_name(monkeypatch):
    asked = []
    monkeypatch.setattr(football, "_espn_team_search_items", lambda query: asked.append(query) or ([], None))
    football._schedule_team("Koln", "", "")
    assert asked == ["FC Cologne"]
