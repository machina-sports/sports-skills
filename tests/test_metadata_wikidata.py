"""Metadata with Wikidata first and TheSportsDB as the fallback.

No network: Wikidata's API is replaced by a router over small entity
payloads in its shape; TheSportsDB by a stub that records what it was asked.
"""

import pytest

from sports_skills.metadata import _connector as md
from sports_skills.metadata import _wikidata as wd


def _item(qid, label, desc, claims, aliases=(), sitelinks=0):
    def snak(value):
        return {"rank": "normal", "mainsnak": {"datavalue": {"value": value}}}

    built = {}
    for prop, values in claims.items():
        built[prop] = [snak({"id": v} if isinstance(v, str) and v.startswith("Q") else v) for v in values]
    return {"id": qid, "labels": {"en": {"value": label}}, "descriptions": {"en": {"value": desc}},
            "aliases": {"en": [{"value": a} for a in aliases]}, "claims": built,
            "sitelinks": {f"site{i}": {} for i in range(sitelinks)}}


ENTITIES = {
    # A namesake whose label is exactly "Real Madrid" — fewer Wikipedia editions.
    "Q2": _item("Q2", "Real Madrid", "Argentine football club",
                {"P641": ["Q10"], "P118": ["Q12"], "P115": ["Q30"]}, sitelinks=2),
    "Q1": _item("Q1", "Real Madrid Club de Fútbol", "Spanish football club",
                {"P641": ["Q10"], "P118": ["Q11"], "P17": ["Q20"], "P115": ["Q31"], "P856": ["https://realmadrid.com"],
                 "P571": [{"time": "+1902-03-06T00:00:00Z"}]}, aliases=["Real Madrid"], sitelinks=200),
    "Q3": _item("Q3", "Lionel Messi", "Argentine footballer",
                {"P31": ["Q5"], "P641": ["Q10"], "P54": ["Q40"], "P27": ["Q21"], "P413": ["Q50"],
                 "P18": ["Leo Messi 2026.jpg"]}, sitelinks=300),
    "Q4": _item("Q4", "Los Angeles Lakers", "basketball team",
                {"P641": ["Q13"], "P118": ["Q14"], "P115": ["Q32"], "P154": ["Los Angeles Lakers logo.svg"]},
                aliases=["Lakers"], sitelinks=100),
    "Q10": _item("Q10", "association football", "", {}), "Q11": _item("Q11", "La Liga", "", {}),
    "Q12": _item("Q12", "Primera División", "", {}), "Q13": _item("Q13", "basketball", "", {}),
    "Q14": _item("Q14", "NBA", "", {}), "Q20": _item("Q20", "Spain", "", {}), "Q21": _item("Q21", "Argentina", "", {}),
    "Q30": _item("Q30", "Small Ground", "", {}), "Q31": _item("Q31", "Bernabéu", "", {"P1083": [{"amount": "+83186"}]}),
    "Q32": _item("Q32", "Crypto.com Arena", "", {}), "Q40": _item("Q40", "Inter Miami CF", "", {}),
    "Q50": _item("Q50", "forward", "", {}),
}
SEARCH = {"Real Madrid": ["Q2", "Q1"], "Messi": ["Q3"], "Lakers": ["Q4"], "Los Angeles Lakers": ["Q4"]}


@pytest.fixture
def served(monkeypatch):
    asked = {"tsdb": [], "wikidata_down": False}

    def fetch(params):
        if asked["wikidata_down"]:
            raise wd.WikidataError("HTTP 503")
        if params["action"] == "wbsearchentities":
            return {"search": [{"id": q} for q in SEARCH.get(params["search"], [])]}
        return {"entities": {q: ENTITIES[q] for q in params["ids"].split("|") if q in ENTITIES}}

    def tsdb(url, retries=2):
        asked["tsdb"].append(url)
        if "searchplayers" in url:
            return {"player": [{"idPlayer": "34146370", "strPlayer": "Lionel Messi", "strThumb": "https://tsdb/messi.jpg"}]}
        return {"teams": [{"idTeam": "133738", "strTeam": "Real Madrid", "strSport": "Soccer",
                           "strBadge": "https://tsdb/rm.png", "strTeamAlternate": "Real Madrid CF"}]}

    monkeypatch.setattr(wd, "_fetch", fetch)
    monkeypatch.setattr(md, "_http_fetch", tsdb)
    return asked


def test_team_info_facts_from_wikidata_badge_from_thesportsdb(served):
    out = md.get_team_info({"params": {"team_name": "Real Madrid"}})
    assert (out["team_id"], out["name"], out["league"], out["country"]) == (
        "Q1", "Real Madrid Club de Fútbol", "La Liga", "Spain")  # the famous club, not the namesake
    assert (out["stadium"], out["capacity"], out["year_formed"], out["website"]) == (
        "Bernabéu", 83186, 1902, "https://realmadrid.com")
    assert (out["source"], out["logo"], out["image_source"]) == ("wikidata", "https://tsdb/rm.png", "thesportsdb")


def test_logo_badge_first_then_wikidata(served, monkeypatch):
    assert md.get_team_logo({"params": {"team_name": "Real Madrid"}})["source"] == "thesportsdb"
    monkeypatch.setattr(md, "_http_fetch", lambda url, retries=2: {"teams": []})
    out = md.get_team_logo({"params": {"team_name": "Los Angeles Lakers", "sport": "Basketball"}})
    assert out["source"] == "wikidata"
    assert out["logo_url"] == "https://commons.wikimedia.org/wiki/Special:FilePath/Los_Angeles_Lakers_logo.svg"


def test_player_photo_from_wikidata(served):
    out = md.get_player_photo({"params": {"player_name": "Messi"}})
    assert (out["player_id"], out["team"], out["source"]) == ("Q3", "Inter Miami CF", "wikidata")
    assert out["photo_url"].endswith("Leo_Messi_2026.jpg")
    assert served["tsdb"] == []


def test_search_players_and_teams(served):
    players = md.search_players({"params": {"query": "Messi"}})
    assert players["source"] == "wikidata"
    assert {k: players["players"][0][k] for k in ("nationality", "position", "sport")} == {
        "nationality": "Argentina", "position": "forward", "sport": "association football"}
    teams = md.search_teams({"params": {"query": "Lakers"}})
    assert [t["name"] for t in teams["teams"]] == ["Los Angeles Lakers"]


def test_thesportsdb_when_wikidata_is_down(served):
    served["wikidata_down"] = True
    out = md.get_player_photo({"params": {"player_name": "Lionel Messi"}})
    assert (out["source"], out["photo_url"]) == ("thesportsdb", "https://tsdb/messi.jpg")
    assert "HTTP 503" in out["fallback_reason"]


def test_thesportsdb_uses_the_public_test_key():
    assert md.BASE_URL.endswith("/json/123")


def test_required_parameters(served):
    assert md.get_team_info({"params": {}})["error"] is True
    assert md.search_players({"params": {}})["error"] is True
    assert served["tsdb"] == []
