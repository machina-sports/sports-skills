"""A soccer team by name for get_team_schedule, and a shootout still being taken.

ESPN is faked at the socket's edge (``urllib.request.urlopen``) with replies
recorded on 2026-12-22, trimmed to the fields read, so every request the code
sends is counted.
"""

import copy
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from sports_skills.football import _connector as fc

FIXTURES = Path(__file__).parent / "fixtures"
NAMES = json.loads((FIXTURES / "espn_soccer_team_names_20261222.json").read_text())
FINAL_2022 = json.loads((FIXTURES / "espn_soccer_fifa.world_633850.json").read_text())


class _Reply(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def espn(monkeypatch):
    """Serve ESPN from the recorded replies; ``down`` holds URL patterns that answer 503."""
    state = {"sent": [], "down": [], "teams_reply": None}

    def urlopen(req, timeout=None, **kwargs):
        url = req.full_url
        state["sent"].append(url)
        if any(re.search(p, url) for p in state["down"]):
            raise urllib.error.HTTPError(url, 503, "Service Unavailable", {}, io.BytesIO(b""))
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        if parts.path.endswith("/common/v3/search"):
            if state.get("search_reply") is not None:
                return _Reply(state["search_reply"].encode())
            body = {"items": NAMES["search"].get(query["query"], [])}
        elif state["teams_reply"] is not None and parts.path.endswith("/teams"):
            return _Reply(state["teams_reply"].encode())
        elif m := re.search(r"/soccer/([^/]+)/teams$", parts.path):
            body = {"sports": [{"leagues": [{"teams": NAMES["teams"].get(m[1], [])}]}]}
        elif m := re.search(r"/soccer/all/teams/(\d+)/schedule$", parts.path):
            body = {"requestedSeason": {"year": 2026}, "events": []}
        else:
            raise AssertionError(f"unexpected request {url}")
        return _Reply(json.dumps(body).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(fc.time, "sleep", lambda seconds: None)  # retry backoff
    monkeypatch.setattr(fc._RateLimiter, "acquire", lambda self: None)
    monkeypatch.setattr(fc, "_cache", {})
    return state


def _schedule(name, **params):
    return fc.get_team_schedule({"params": {"team_id": name, **params}})


def _team_asked(state):
    return sorted({m[1] for u in state["sent"] if (m := re.search(r"/teams/(\d+)/schedule", u))})


def _searches(state):
    return [u for u in state["sent"] if "/common/v3/search" in u]


def test_a_name_one_team_has_is_that_team(espn):
    result = _schedule("Flamengo")
    assert "error" not in result and _team_asked(espn) == ["819"]
    assert len(_searches(espn)) == 1 and "name_note" not in result


@pytest.mark.parametrize("name, mens, womens", [("England", "448", "5159"), ("Japan", "627", "2758"),
                                                ("Arsenal", "359", "19973")])
def test_the_mens_side_is_taken_over_the_womens_and_said(espn, name, mens, womens):
    """ESPN's search lists England's and Japan's women's sides first: "England" gave the women's fixtures."""
    result = _schedule(name)
    assert _team_asked(espn) == [mens]
    assert result["name_note"].startswith(f"'{name}' is taken as the men's team; the women's team is ")
    assert f"({womens}, " in result["name_note"]


@pytest.mark.parametrize("name, tid", [("England", "448"), ("Japan", "627"), ("england", "448"), ("Curacao", "11678"),
                                       ("TURKIYE", "465")])
def test_a_country_in_the_world_cup_is_its_team_there(espn, name, tid):
    _schedule(name, competition_id="world-cup")
    assert _team_asked(espn) == [tid]
    assert _searches(espn) == []  # read from the competition's own team list
    assert any(u.endswith("/soccer/fifa.world/teams") for u in espn["sent"])


def test_a_short_name_is_exact_within_a_competition(espn):
    _schedule("Man Utd", competition_id="premier-league")
    assert _team_asked(espn) == ["360"]


def test_a_name_that_fits_several_teams_lists_the_candidates_and_picks_none(espn):
    """"Inter" was Inter Miami: the caller now picks the id."""
    result = _schedule("Inter")
    assert result["error"] is True and _team_asked(espn) == []
    assert result["message"].startswith("No team is named exactly 'Inter': ")
    assert result["message"].endswith(". Pass one's id as team_id.")
    for tid in ("20232", "1936", "110"):
        assert f"({tid}, " in result["message"]


def test_a_shared_name_is_the_team_in_a_covered_competition_and_the_other_is_said(espn):
    result = _schedule("Liverpool")
    assert _team_asked(espn) == ["364"]
    assert result["name_note"].startswith("'Liverpool' is read as Liverpool (364, premier-league). Others it can mean: ")
    assert "Liverpool (5492, " in result["name_note"]


def _item(tid, name, league):
    return {"id": tid, "displayName": name, "abbreviation": "", "defaultLeagueSlug": league, "logos": []}


@pytest.mark.parametrize("name, items, tid", [
    ("Tottenham", [("367", "Tottenham Hotspur", "eng.1"), ("20062", "Tottenham Hotspur", "eng.w.1"),
                   ("18787", "Tottenham Hotspur U21", "eng.trophy")], "367"),
    ("Inter Milan", [("110", "Internazionale", "ita.1"), ("131635", "Internazionale", "uefa.wchampions"),
                     ("132511", "Internazionale U23", "club.friendly")], "110"),
    ("Man United", [("360", "Manchester United", "eng.1"), ("20061", "Manchester United", "eng.w.1"),
                    ("21088", "FC United of Manchester", "eng.fa_qual")], "360"),
    # Neither league is covered: ESPN's first is taken, and the note names the other.
    ("River Plate", [("16", "River Plate", "arg.trofeo_de_la_campeones"), ("5498", "River Plate", "uru.1")], "16"),
])
def test_a_short_or_shared_name_takes_the_team_that_clearly_fits_and_says_so(espn, monkeypatch, name, items, tid):
    monkeypatch.setitem(NAMES["search"], name, [_item(*item) for item in items])
    result = _schedule(name)
    assert _team_asked(espn) == [tid]
    assert result["name_note"].startswith(f"'{name}' is read as {items[0][1]} ({tid}, ")
    assert all(f"({other}, " in result["name_note"] for other, _, _ in items[1:])


@pytest.mark.parametrize("name, competition, nearest", [
    ("Arsenal Women", "premier-league", "Arsenal (359, premier-league)"),
    ("Arsenal Ladies", "premier-league", "Arsenal (359, premier-league)"),
    ("Chelsea Women", "premier-league", "Chelsea (363, premier-league)"),
    ("Manchester City WFC", "premier-league", "Manchester City (382, premier-league)"),
    ("Arsenal W.F.C.", "premier-league", "Arsenal (359, premier-league)"),
    ("England Women", "world-cup", "England (448, world-cup)"),
    ("United States Women", "world-cup", "United States (660, world-cup)"),
    ("Barcelona Femenino", "la-liga", "Barcelona (83, la-liga)"),
    ("Ajax Vrouwen", "eredivisie", None),
    ("Real Sociedad B", "la-liga", "Real Sociedad (89, la-liga)"),
    ("Barcelona B.", "la-liga", "Barcelona (83, la-liga)"),
    ("Real Madrid Reserves", "la-liga", "Real Madrid (86, la-liga)"),
    ("Liverpool U-21", "premier-league", "Liverpool (364, premier-league)"),
    ("Liverpool U21", "premier-league", "Liverpool (364, premier-league)"),
    ("Liverpool Youth", "premier-league", "Liverpool (364, premier-league)"),
    ("Jong Ajax", "eredivisie", None),
    ("Barcelona II", "la-liga", "Barcelona (83, la-liga)"),
    ("Paris Saint-Germain Feminines", "ligue-1", "Paris FC (6851, ligue-1); Paris Saint-Germain (160, ligue-1)"),
])
def test_a_name_that_says_a_side_is_not_the_senior_side(espn, name, competition, nearest):
    """The near match finds the senior men's side, which these names are not."""
    result = _schedule(name, competition_id=competition)
    assert result["error"] is True and _team_asked(espn) == []
    if nearest:
        assert result["message"] == f"No team is named exactly '{name}' in {competition}: {nearest}. Pass one's id as team_id."


@pytest.mark.parametrize("name, competition, tid", [
    ("Tottenham", "premier-league", "367"),
    ("Brighton and Hove Albion", "premier-league", "331"),  # "and" is the list's "&"
    ("Brighton & Hove Albion", "premier-league", "331"),
    ("United", "world-cup", "660"),  # no other team there carries "United"
    ("Arsenal Women", "wsl", "19973"),  # ESPN's women's list says "Arsenal"
    ("Arsenal Ladies", "wsl", "19973"),  # the gender word is not counted in a women's competition
    ("Chelsea Women", "wsl", "19970"),
    ("Birmingham FC Women", "wsl", "19968"),  # near on "Birmingham FC", once "Women" is set aside
    ("Man United Women", "wsl", "20061"),
    ("Spurs Women", "wsl", "20062"),  # read as "Spurs" there
    ("PSG Women", "womens-champions-league", "19258"),  # read as "PSG" there, not Paris FC
])
def test_a_near_name_in_a_competition_is_the_team_the_near_match_finds(espn, name, competition, tid):
    _schedule(name, competition_id=competition)
    assert _team_asked(espn) == [tid] and _searches(espn) == []


@pytest.mark.parametrize("name, competition, tid", [
    ("Olympique de Marseille", "ligue-1", "176"),  # ESPN: "Marseille"
    ("Olympique Lyonnais", "ligue-1", "167"),  # ESPN: "Lyon"
    ("Stade Brestois", "ligue-1", "6997"),
    ("Atlético de Madrid", "la-liga", "1068"),
    ("Paris SG", "champions-league", "160"),
    ("United States of America", "world-cup", "660"),
    ("The Netherlands", "world-cup", "449"),
    ("IR Iran", "world-cup", "469"),
    ("Bosnia and Herzegovina", "world-cup", "452"),  # ESPN: "Bosnia-Herzegovina"
    ("BSC Young Boys", "europa-league", "2722"),  # "BSC" is no "B" side
    ("BFC Bologna", "serie-a", "107"),
    ("BFC Brentford", "premier-league", "337"),
    ("BSC Barcelona", "copa-libertadores", "2686"),
    ("Willem II", "eredivisie", "156"),  # an exact name is its team, side word or not
    ("B. Dortmund", "bundesliga", "124"),  # a leading "B." is the club's initial, not a B side
    ("B. Leverkusen", "bundesliga", "131"),
    ("B Monchengladbach", "bundesliga", "268"),
])
def test_a_fuller_name_no_team_carries_is_the_near_match(espn, name, competition, tid):
    _schedule(name, competition_id=competition)
    assert _team_asked(espn) == [tid] and _searches(espn) == []


@pytest.mark.parametrize("name, competition, code", [
    ("Kansas City Current", "mls", "usa.1"),  # not Sporting Kansas City
    ("Houston Dash", "mls", "usa.1"),  # not Houston Dynamo FC
    ("Orlando Pride", "mls", "usa.1"),  # not Orlando City SC
    ("LA FC", "mls", "usa.1"),  # not LA Galaxy: "FC" is a word of the name too
    ("LA FC", "nwsl", "usa.nwsl"),  # not Angel City FC, whose code is "LA"
    ("Ajax Cape Town", "eredivisie", "ned.1"),  # not Ajax Amsterdam
    ("Sparta Prague", "eredivisie", "ned.1"),  # not Sparta Rotterdam
    ("Paris SG", "ligue-1", "fra.1"),  # Paris FC or Paris Saint-Germain
    ("Atletico Nacional", "la-liga", "esp.1"),  # not Atlético Madrid
    ("Paris Saint Germain", "ligue-1", "fra.1"),
    ("PSG FC", "ligue-1", "fra.1"),  # not Paris FC
    ("Milan", "champions-league", "uefa.champions"),  # not Internazionale
    ("Milan Women", "womens-champions-league", "uefa.wchampions"),
])
def test_a_near_name_no_one_team_fits_is_not_taken(espn, name, competition, code):
    result = _schedule(name, competition_id=competition)
    assert any(f"/soccer/{code}/teams" in u for u in espn["sent"])
    assert result["error"] is True and _team_asked(espn) == [] and _searches(espn) == []


def test_a_gender_word_in_a_women_s_competition_is_set_aside_and_said(espn):
    assert fc._schedule_team("Arsenal Women", "wsl", None) == ("19973", "'Arsenal Women' is read as Arsenal (19973, wsl).")


def test_an_exact_name_with_a_side_word_is_its_team_with_no_note(espn):
    assert fc._schedule_team("Willem II", "eredivisie", None) == ("156", None)


def test_a_name_that_is_only_a_gender_word_in_a_women_s_competition_is_no_team(espn):
    result = _schedule("Women", competition_id="womens-champions-league")
    assert result["error"] is True and espn["sent"] == []
    assert result["message"] == "No soccer team found for 'Women' in womens-champions-league."


def test_a_near_name_several_teams_in_a_competition_carry_is_none_of_them(espn):
    result = _schedule("United", competition_id="premier-league")
    assert result["error"] is True and _team_asked(espn) == []
    assert result["message"].startswith("No team is named exactly 'United' in premier-league: ")
    for tid in ("357", "360", "361"):
        assert f"({tid}, premier-league)" in result["message"]


def test_a_name_two_covered_competitions_share_is_not_settled(espn, monkeypatch):
    """ESPN lists Brazil's Santos first; Mexico's Santos is as exact and as covered."""
    items = [("2674", "Santos", "bra.1"), ("225", "Santos", "mex.1"), ("913", "Santos", "crc.1"),
             ("133985", "Santos", "mex.w.1"), ("18481", "Santos U20", "bra.brasileiro_u20")]
    monkeypatch.setitem(NAMES["search"], "Santos", [_item(*item) for item in items])
    result = _schedule("Santos")
    assert result["error"] is True and _team_asked(espn) == []
    assert result["message"].startswith("Several teams are named 'Santos': Santos (2674, serie-a-brazil); "
                                        "Santos (225, liga-mx); ")


@pytest.mark.parametrize("name, items", [
    ("Viktoria", [("17492", "Viktoria Köln", "ger.dfb_pokal")]),
    ("London", [("21053", "London City Lionesses", "eng.w.1"), ("21235", "London Seaward", "eng.w.fa"),
                ("21047", "London Bees", "eng.w.fa"), ("22462", "South London", "eng.w.fa"),
                ("132078", "London Lions", "eng.fa_qual")]),
])
def test_a_near_name_is_not_taken_outside_a_covered_competition(espn, monkeypatch, name, items):
    """"Viktoria" was Viktoria Köln of the cup, "London" the London Lions of a qualifying round."""
    monkeypatch.setitem(NAMES["search"], name, [_item(*item) for item in items])
    result = _schedule(name)
    assert result["error"] is True and _team_asked(espn) == []
    assert result["message"].startswith(f"No team is named exactly '{name}': {items[0][1]} ({items[0][0]}, ")
    assert all(f"({tid}, " in result["message"] for tid, _, _ in items)


def test_a_near_name_with_one_fit_in_a_covered_competition_is_taken(espn, monkeypatch):
    items = [("129", "Hertha Berlin", "ger.2"), ("598", "1. FC Union Berlin", "ger.1"),
             ("6396", "BFC Dynamo Berlin", "ger.dfb_pokal"), ("132563", "SV Tasmania Berlin", "club.friendly")]
    monkeypatch.setitem(NAMES["search"], "Berlin", [_item(*item) for item in items])
    result = _schedule("Berlin")
    assert _team_asked(espn) == ["598"]
    assert result["name_note"].startswith("'Berlin' is read as 1. FC Union Berlin (598, bundesliga). Others it can mean: ")
    assert "Hertha Berlin (129, " in result["name_note"]


def test_the_competition_is_named_only_when_the_lookup_was_in_it(espn):
    assert _schedule("Nowhere FC")["message"] == "No soccer team found for 'Nowhere FC'."
    assert _schedule("Nowhere FC", competition_id="ucl")["message"] == "No soccer team found for 'Nowhere FC'."
    assert (_schedule("Flamengo", competition_id="premier-league")["message"]
            == "No soccer team found for 'Flamengo' in premier-league.")
    message = _schedule("Inter", competition_id="premier-league")["message"]
    assert message == "No soccer team found for 'Inter' in premier-league."


def test_a_failed_search_is_not_an_unknown_team_and_walks_no_league(espn):
    """With the search down, a name read every league (67 requests) and then said the team did not exist."""
    espn["down"] = [r"/common/v3/search"]
    result = _schedule("Arsenal")
    assert result["error"] is True
    assert result["message"] == ("Could not search ESPN for the team 'Arsenal' (HTTP 503 from site.api.espn.com). "
                                 "Pass its ESPN team id, or try again.")
    assert len(espn["sent"]) == 2 and len(_searches(espn)) == 2  # one try and one retry, nothing else


def test_a_failed_team_list_is_not_an_unknown_team(espn):
    espn["down"] = [r"/soccer/eng\.1/teams$"]
    result = _schedule("Arsenal", competition_id="premier-league")
    assert result["message"].startswith("Could not read the teams in premier-league to find 'Arsenal': ")
    assert "No soccer team found" not in result["message"]
    assert {re.sub(r"\?.*", "", u) for u in espn["sent"]} <= {
        "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/teams",
        "https://site.web.api.espn.com/apis/site/v2/sports/soccer/eng.1/teams"}
    assert len(espn["sent"]) == 3


@pytest.mark.parametrize("reply", ["[]", "null", "{}", '{"message": "Service Unavailable"}', '{"sports": []}',
                                   '{"sports": [{"leagues": [{"teams": [{"team": {"displayName": "Arsenal"}}]}]}]}'])
def test_a_team_list_that_lists_no_team_is_not_an_answer(espn, reply):
    """A 200 reply without teams raised AttributeError, or said the team was not in the league."""
    espn["teams_reply"] = reply
    result = _schedule("Arsenal", competition_id="premier-league")
    assert result["error"] is True
    assert result["message"] == ("Could not read the teams in premier-league to find 'Arsenal': "
                                 "a reply in an unexpected shape")
    assert len(espn["sent"]) == 1


@pytest.mark.parametrize("reply", ["[]", "null", "{}", '{"items": {}}'])
def test_a_search_reply_in_another_shape_is_said_to_be_one(espn, reply):
    espn["teams_reply"] = None
    espn["search_reply"] = reply
    result = _schedule("Arsenal")
    assert result["message"] == ("Could not search ESPN for the team 'Arsenal' (a reply in an unexpected shape). "
                                 "Pass its ESPN team id, or try again.")
    assert len(espn["sent"]) == 1


def test_a_team_list_without_the_name_says_it_is_not_there(espn):
    result = _schedule("Nowhere FC", competition_id="premier-league")
    assert result["message"] == "No soccer team found for 'Nowhere FC' in premier-league."
    assert len(espn["sent"]) == 1


def test_an_id_is_not_looked_up(espn):
    _schedule("359")
    assert _searches(espn) == [] and _team_asked(espn) == ["359"]


@pytest.mark.parametrize("slug", [
    "eng.w.1", "esp.w.1", "uefa.wchampions", "uefa.w.nations", "fifa.wworldq.uefa", "fifa.wworld.u17", "fifa.wwc",
    "fifa.shebelieves", "fifa.w.champions_cup", "concacaf.womens.championship", "caf.w.nations", "usa.nwsl",
    "conmebol.america.femenina", "eng.w.fa"])
def test_womens_competitions(slug):
    assert fc._is_womens_league(slug) is True


@pytest.mark.parametrize("slug", [
    "fifa.world", "fifa.worldq.uefa", "fifa.world.u17", "uefa.nations", "concacaf.nations.league", "eng.1", "usa.1",
    "wal.1", "afc.asian.cup", "uefa.champions", "", None])
def test_mens_competitions(slug):
    assert fc._is_womens_league(slug) is False


# ---- a shootout still being taken, on the real 2022 World Cup final ----


def _in_shootout(home, away):
    event = copy.deepcopy(FINAL_2022)
    for status in (event["status"], event["competitions"][0]["status"]):
        status["type"].update(id="", name="STATUS_SHOOTOUT", state="in", completed=False, description="Shootout")
    for side, kicks in zip(event["competitions"][0]["competitors"], (home, away)):
        side["shootoutScore"] = kicks
    return fc._normalize_espn_event(event, "world-cup")


@pytest.mark.parametrize("home, away", [(3, 3), (2, 1), (0, 0)])
def test_a_shootout_being_taken_is_live_and_has_no_winner(home, away):
    """The final's own winner flags are kept: at 2-1 with kicks left nobody has won yet."""
    event = _in_shootout(home, away)
    assert event["status"] == "live"
    assert [(c.get("shootout_score"), c.get("winner")) for c in event["competitors"]] == [(home, None), (away, None)]


def test_the_finished_final_names_its_winner():
    event = fc._normalize_espn_event(copy.deepcopy(FINAL_2022), "world-cup")
    assert event["status"] == "closed"
    assert [(c["team"]["abbreviation"], c["shootout_score"], c["winner"]) for c in event["competitors"]] == [
        ("ARG", 4, True), ("FRA", 2, False)]


def test_a_finished_game_with_level_kicks_names_no_winner():
    """Both sides were marked the winner when the feed's kicks were level."""
    event = copy.deepcopy(FINAL_2022)
    for side in event["competitions"][0]["competitors"]:
        side["shootoutScore"] = 3
    event = fc._normalize_espn_event(event, "world-cup")
    assert [(c["shootout_score"], c.get("winner")) for c in event["competitors"]] == [(3, None), (3, None)]
