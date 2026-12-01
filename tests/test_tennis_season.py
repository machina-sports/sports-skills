"""Tests for tennis season results: ESPN results, tier/surface from the WTA API and Wikipedia.

No network: `_http_fetch` serves an ESPN year payload and a Wikipedia calendar;
the WTA API's `_fetch` serves a tournament list.
"""

import json

import pytest

from sports_skills.tennis import _season, _wta


def _player(pid, name, winner, games, tiebreaks=None):
    tiebreaks = tiebreaks or [None] * len(games)
    return {"order": 1 if winner else 2, "winner": winner, "athlete": {"id": pid, "displayName": name},
            "linescores": [{"value": float(g), "tiebreak": t} for g, t in zip(games, tiebreaks)]}


def _match(rnd, when, a, b, note=""):
    return {"round": {"displayName": rnd}, "date": when, "status": {"type": {"completed": True}},
            "venue": {"fullName": "x"}, "notes": [{"text": note}], "competitors": [a, b]}


def _event(eid, name, start, city, gender, matches):
    for m in matches:
        m["venue"] = {"fullName": city}
    return {"id": eid, "name": name, "date": start,
            "groupings": [{"grouping": {"displayName": gender}, "competitions": matches}]}


ATP = {"events": [
    # A Grand Slam: best of five, so a three-set win is not a deciding set.
    _event("1-2026", "Roland Garros", "2026-05-18T04:00Z", "Paris, France", "Men's Singles", [
        _match("Qualifying 1st Round", "2026-05-19T10:00Z", _player("9", "Qual Q", True, [6, 6]),
               _player("8", "Qual R", False, [1, 1])),
        _match("Round 1", "2026-05-25T10:00Z", _player("1", "Ann Alpha", True, [6, 6, 7], [None, None, 5]),
               _player("2", "Ben Beta", False, [3, 2, 6], [None, None, 3])),
        _match("Final", "2026-06-07T13:00Z", _player("1", "Ann Alpha", True, [6, 3, 6, 4, 7]),
               _player("3", "Cy Gamma", False, [4, 6, 3, 6, 5])),
    ]),
    _event("2-2026", "Gonet Geneva Open", "2026-05-16T04:00Z", "Geneva, Switzerland", "Men's Singles", [
        _match("Final", "2026-05-23T12:00Z", _player("2", "Ben Beta", True, [7, 4, 6], [7, None, None]),
               _player("1", "Ann Alpha", False, [6, 6, 3], [4, None, None])),
        _match("Semifinal", "2026-05-22T12:00Z", _player("2", "Ben Beta", True, []), _player("3", "Cy Gamma", False, [])),
    ]),
    _event("3-2026", "Somewhere Challenger", "2026-05-10T04:00Z", "Nowhere, Land", "Men's Singles", [
        _match("Final", "2026-05-15T12:00Z", _player("3", "Cy Gamma", True, [6, 6]), _player("2", "Ben Beta", False, [0, 0])),
    ]),
    _event("4-2026", "Wimbledon", "2026-06-22T04:00Z", "London, Great Britain", "Women's Singles", [
        _match("Final", "2026-07-11T13:00Z", _player("7", "Wendy W", True, [6, 6]), _player("6", "Vee V", False, [1, 1])),
    ]),
]}

ATP_WIKI = """===May===
|[[2026 Geneva Open|Geneva Open]]<br />[[Geneva]], Switzerland<br />ATP 250<br />Clay (red) – €612,620
|[[2026 French Open|French Open]]<br />[[Paris]], France<br />Grand Slam<br />Clay (red) – €26,000,000
===November===
|[[2026 Paris Masters|Paris Masters]]<br />[[Paris]], France<br />ATP 1000<br />Hard (i) – €6,000,000
"""

WTA = {"events": [
    _event("10-2026", "Oeiras Open CETO", "2026-04-19T04:00Z", "Oeiras, Portugal", "Women's Singles", [
        _match("Final", "2026-04-26T12:00Z", _player("5", "Una U", True, [6, 6]), _player("6", "Vee V", False, [2, 2]))]),
    _event("11-2026", "Mutua Madrid Open", "2026-04-20T04:00Z", "Madrid, Spain", "Women's Singles", [
        _match("Final", "2026-05-02T12:00Z", _player("6", "Vee V", True, [6, 6]), _player("5", "Una U", False, [2, 2]))]),
]}
WTA_TOURNAMENTS = {"content": [
    {"tournamentGroup": {"name": "OEIRAS 125", "level": "WTA 125"}, "city": "OEIRAS", "startDate": "2026-04-20",
     "surface": "Clay", "inOutdoor": "O"},
    {"tournamentGroup": {"name": "MADRID", "level": "WTA 1000"}, "city": "MADRID", "startDate": "2026-04-21",
     "surface": "Clay", "inOutdoor": "O"},
]}


@pytest.fixture
def served(monkeypatch, tmp_path):
    calls = []

    def fetch(url, headers=None, rate_limiter=None, **kwargs):
        calls.append(url)
        if "wikipedia.org" in url:
            assert headers["User-Agent"].startswith("sports-skills/")
            return json.dumps({"parse": {"wikitext": ATP_WIKI}}).encode(), None
        if "/tennis/atp/scoreboard?dates=2026" in url:
            return json.dumps(ATP).encode(), None
        if "/tennis/wta/scoreboard?dates=2026" in url:
            return json.dumps(WTA).encode(), None
        return None, {"message": f"unexpected {url}"}

    monkeypatch.setattr(_season, "_http_fetch", fetch)
    monkeypatch.setattr(_wta, "_fetch", lambda path, rows_key: (path, WTA_TOURNAMENTS, {}))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    return calls


def _call(**params):
    return _season.get_season_results({"params": {"start_date": "2026-01-01", "end_date": "2026-08-01", **params}})


def test_player_records_tour_level(served):
    out = _call(tour="atp")
    rows = {r["player"]: r for r in out["rows"]}
    assert "Qual Q" not in rows and "Wendy W" not in rows  # qualifying and the other gender's draw are out
    ann, ben = rows["Ann Alpha"], rows["Ben Beta"]
    assert (ann["wins"], ann["losses"], ann["titles"], ann["finals"]) == (2, 1, 1, 2)
    # Challenger is not tour level; the walkover is not a match.
    assert (ben["matches"], ben["wins"], ben["walkovers_won"]) == (2, 1, 1)
    # A three-set Grand Slam win is not a deciding set; the five-set final and the Geneva final are.
    assert (ann["deciding_sets"], ann["deciding_sets_won"]) == (2, 1)
    assert (ann["tiebreak_sets"], ann["tiebreak_sets_won"], ann["tiebreak_matches"]) == (2, 1, 2)
    assert out["source"] == "espn" and "Somewhere Challenger" in " ".join(out["warnings"])


def test_surface_and_level_from_wikipedia(served):
    clay = _call(tour="atp", surface="clay", group_by="tournament")
    assert [(r["tournament"], r["level"], r["surface"], r["champion"]) for r in clay["rows"]] == [
        ("Gonet Geneva Open", "250", "clay", "Ben Beta"), ("Roland Garros", "grand_slam", "clay", "Ann Alpha")]
    assert clay["rows"][0]["final_score"] == "7-6(4) 4-6 6-3"
    slams = _call(tour="atp", level="grand_slam", min_matches=2)
    assert [r["player"] for r in slams["rows"]] == ["Ann Alpha"]


def test_wta_tiers_from_the_wta_api(served):
    tour = _call(tour="wta")
    assert [(r["player"], r["wins"]) for r in tour["rows"]] == [("Vee V", 1), ("Una U", 0)]
    w125 = _call(tour="wta", level="125")
    assert [(r["player"], r["wins"]) for r in w125["rows"]] == [("Una U", 1), ("Vee V", 0)]


def test_head_to_head_and_window(served):
    h2h = _call(tour="atp", group_by="match", player="Ann Alpha", opponent="Ben Beta")
    assert [(r["round"], r["winner"], r["score"]) for r in h2h["rows"]] == [
        ("Round 1", "Ann Alpha", "6-3 6-2 7-6(3)"), ("Final", "Ben Beta", "7-6(4) 4-6 6-3")]
    early = _call(tour="atp", end_date="2026-05-31")
    assert {r["player"]: r["wins"] for r in early["rows"]}["Ann Alpha"] == 1


def test_season_is_cached_on_disk(served):
    _call(tour="atp")
    fetched = len(served)
    _season.get_season_results({"params": {"tour": "atp", "start_date": "2026-01-01", "end_date": "2026-08-01"}})
    assert sum(1 for u in served[fetched:] if "scoreboard" in u) == 0


@pytest.mark.parametrize(("params", "message"), [
    ({}, "tour is required"),
    ({"tour": "itf"}, "tour is required"),
    ({"tour": "atp", "level": "challenger"}, "Invalid level"),
    ({"tour": "atp", "surface": "ice"}, "Invalid surface"),
    ({"tour": "atp", "group_by": "country"}, "Invalid group_by"),
    ({"tour": "atp", "end_date": "Aug 1"}, "Invalid end_date"),
    ({"tour": "atp", "start_date": "2020-01-01"}, "at most three"),
])
def test_refused_before_any_request(served, params, message):
    out = _season.get_season_results({"params": {"start_date": "2026-01-01", "end_date": "2026-08-01", **params}})
    assert out["error"] is True and message in out["message"]
    assert served == []


@pytest.mark.parametrize(("label", "level"), [
    ("ATP Masters 1000", "1000"),  # 2020 to 2024
    ("ATP Tour Masters 1000", "1000"),  # 2019 and some 2022 cells
    ("ATP Tour 500", "500"),
    ("ATP Tour 250", "250"),  # also the 2025 Belgrade Open
])
def test_older_tier_spellings(monkeypatch, tmp_path, label, level):
    year = {"events": [
        _event("20-2024", "Mutua Madrid Open", "2024-04-24T04:00Z", "Madrid, Spain", "Men's Singles", [
            _match("Final", "2024-05-05T12:00Z", _player("1", "Ann Alpha", True, [6, 6]),
                   _player("2", "Ben Beta", False, [3, 4]))]),
    ]}
    wiki = f"""===April===
|[[2024 Madrid Open (tennis)|Madrid Open]]<br />[[Madrid]], Spain<br />{label}<br />Clay (red) – €7,877,020
"""

    def fetch(url, headers=None, rate_limiter=None, **kwargs):
        if "wikipedia.org" in url:
            return json.dumps({"parse": {"wikitext": wiki}}).encode(), None
        if "/tennis/atp/scoreboard?dates=2024" in url:
            return json.dumps(year).encode(), None
        return None, {"message": f"unexpected {url}"}

    monkeypatch.setattr(_season, "_http_fetch", fetch)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    out = _season.get_season_results({"params": {
        "tour": "atp", "start_date": "2024-01-01", "end_date": "2024-12-31", "level": level, "group_by": "tournament"}})
    assert [(r["tournament"], r["level"], r["surface"]) for r in out["rows"]] == [("Mutua Madrid Open", level, "clay")]
