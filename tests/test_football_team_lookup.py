"""A club's last and next game, across every competition, without walking every league.

ESPN allows two requests a second here, so one request per league takes 16 s.
All ESPN calls are faked (offline) in the shapes observed on 2026-12-21.
"""

import json

import pytest

from sports_skills.football import _connector as fc

DOWN = {"error": True, "message": "HTTP 503"}


@pytest.fixture(autouse=True)
def _isolated_cache(monkeypatch):
    monkeypatch.setattr(fc, "_cache", {})


def _side(tid, where, score=None, shootout=None):
    row = {"id": tid, "homeAway": where, "team": {"id": tid, "displayName": f"Team {tid}"}}
    if score is not None:
        row["score"] = {"value": float(score), "displayValue": str(score)}
        if shootout is not None:
            row["score"]["shootoutScore"] = float(shootout)
    return row


def _event(eid, date, year, league, status="STATUS_SCHEDULED", home=None, away=None, shootout=(None, None)):
    done = status.startswith("STATUS_F")
    kind = {"name": status, "state": "post" if done else "pre", "completed": done}
    return {
        "id": eid,
        "date": date,
        "season": {"year": year},
        "league": {"slug": league, "name": f"Name of {league}"},
        "competitions": [
            {
                "id": eid,
                "date": date,
                "status": {"type": kind},
                "competitors": [
                    _side("819", "home", home, shootout[0]),
                    _side("7", "away", away, shootout[1]),
                ],
            }
        ],
    }


LAST = _event("1", "2026-12-03T00:30Z", 2026, "bra.1", "STATUS_FULL_TIME", 2, 0)
CUP = _event("2", "2026-10-23T00:30Z", 2026, "conmebol.libertadores", "STATUS_FINAL_PEN", 1, 1, (4, 3))
NEXT_STATE = _event("3", "2027-01-13T20:00Z", 2027, "bra.camp.carioca")
NEXT_LEAGUE = _event("4", "2027-01-27T20:00Z", 2027, "bra.1")


def _install(monkeypatch, answer):
    calls = []

    def read(league_slug, resource="scoreboard", params=None, max_retries=None):
        calls.append((league_slug, resource, dict(params or {})))
        return answer(league_slug, params or {})

    monkeypatch.setattr(fc, "_espn_request", read)
    return calls


def _between_seasons(league, params):
    """The all-competitions feed when one season is over and the next is listed."""
    if params.get("fixture"):
        rows = [NEXT_STATE, NEXT_LEAGUE] if league == "all" else [NEXT_LEAGUE]
        return {"requestedSeason": {"year": 2027}, "events": rows}
    if league == "all":
        if params.get("season") == "2026":
            return {"requestedSeason": {"year": 2026}, "events": [CUP, LAST]}
        return {"events": []}
    return {"requestedSeason": {"year": 2026}, "events": [LAST]}


def _schedule(**params):
    return fc.get_team_schedule({"params": {"team_id": "819", **params}})


def test_schedule_covers_every_competition_in_a_few_requests(monkeypatch):
    calls = _install(monkeypatch, _between_seasons)
    result = _schedule()
    assert [e["id"] for e in result["events"]] == ["2", "1", "3", "4"]
    assert {league for league, _, _ in calls} == {"all"}
    assert len(calls) == 4


def test_a_season_that_is_over_still_has_a_next_game(monkeypatch):
    """The next Flamengo game, asked with the 2026 season in December, came back as none."""
    _install(monkeypatch, _between_seasons)
    result = _schedule(season_year="2026")
    assert [e["id"] for e in result["events"]] == ["2", "1"], "the season's own games only"
    assert (result["last_game"]["id"], result["next_game"]["id"]) == ("1", "3")
    assert _schedule(season_year="2026", competition_id="serie-a-brazil")["next_game"]["id"] == "4"


def test_one_competitions_games_do_not_say_when_the_team_is_off(monkeypatch):
    """Its next league game is on January 27, but it plays in the state championship on January 13."""
    _install(monkeypatch, _between_seasons)
    one = _schedule(competition_id="serie-a-brazil")
    assert one["days_off"] is None
    assert one["note"].startswith("One competition's games only.")
    every = _schedule()
    assert every["days_off"].endswith("Next game: Wed, Jan 13, 2027.")
    assert "note" not in every


def test_one_competitions_games_name_a_sooner_game_in_another(monkeypatch):
    """"When do they play next?", asked of the league alone, gave January 27 and hid January 13."""
    _install(monkeypatch, _between_seasons)
    one = _schedule(competition_id="serie-a-brazil")
    assert one["next_game"]["id"] == "4"
    assert one["next_game_any_competition"]["id"] == "3"
    assert "plays sooner in another" in one["note"]
    # Nothing to add when the league's game is the next one, a season was named, or the other feed fails.
    for answer, params in (
        (lambda league, asked: _between_seasons("bra.1", asked), {}),
        (_between_seasons, {"season_year": "2026"}),
        (lambda league, asked: DOWN if league == "all" else _between_seasons(league, asked), {}),
    ):
        monkeypatch.setattr(fc, "_cache", {})
        _install(monkeypatch, answer)
        same = _schedule(competition_id="serie-a-brazil", **params)
        assert same["next_game"]["id"] == "4" and "next_game_any_competition" not in same
        assert "sooner" not in same["note"]


@pytest.mark.parametrize(
    ("status", "said"),
    [
        ("STATUS_SECOND_HALF", "has a game under way in another"),
        ("STATUS_SUSPENDED", "has a suspended game in another"),
        ("STATUS_DELAYED", "plays sooner in another"),  # soccer reads it as not started
    ],
)
def test_the_game_in_another_competition_is_said_as_it_is(monkeypatch, status, said):
    """Play that is stopped is not under way."""
    other = _event("3", "2027-01-13T20:00Z", 2027, "bra.camp.carioca", status)
    _install(monkeypatch, lambda league, asked: (
        {"requestedSeason": {"year": 2027}, "events": [other, NEXT_LEAGUE]} if league == "all" else _between_seasons(league, asked)
    ))
    one = _schedule(competition_id="serie-a-brazil")
    assert one["next_game_any_competition"]["id"] == "3"
    assert said in one["note"]


def _every_competition(monkeypatch, *events):
    """ESPN's list of all games holds these; its league list holds January 27 alone."""
    _install(monkeypatch, lambda league, asked: (
        {"requestedSeason": {"year": 2027}, "events": list(events)} if league == "all" else _between_seasons(league, asked)
    ))


EARLIER_LEAGUE = _event("40", "2027-01-10T20:00Z", 2027, "bra.1")


@pytest.mark.parametrize("wanted", [{"competition_id": "serie-a-brazil"}, {"league_slug": "serie-a-brazil"}])
def test_a_sooner_game_of_the_same_league_is_the_next_one_but_not_another_competitions(monkeypatch, wanted):
    """The list of all games can have a league game the league's own list lacks. A later cup game is not next."""
    _every_competition(monkeypatch, EARLIER_LEAGUE, NEXT_STATE, NEXT_LEAGUE)
    one = _schedule(**wanted)
    assert one["next_game_any_competition"]["id"] == "40", "not the state game of January 13"
    assert "another" not in one["note"]
    assert "next_game_any_competition is its next game" in one["note"]


def test_two_games_at_the_same_time_name_no_next_game(monkeypatch):
    """Neither of two games with one start can be called the next one, whichever competition they are in."""
    same_time = _event("41", "2027-01-13T20:00Z", 2027, "bra.1")
    _every_competition(monkeypatch, same_time, NEXT_STATE, NEXT_LEAGUE)
    one = _schedule(competition_id="serie-a-brazil")
    assert "next_game_any_competition" not in one
    assert "sooner" not in one["note"]


def test_an_unknown_competition_is_not_an_empty_schedule_or_an_unknown_team(monkeypatch):
    """"ucl" read as a club without games by its id."""
    _install(monkeypatch, _between_seasons)
    result = _schedule(competition_id="ucl")
    assert result["error"] is True
    assert result["message"].startswith("Unknown competition: ucl. This team plays in: ")
    assert "serie-a-brazil" in result["message"]
    # One league's rows do not say where else the team plays.
    one_league = _schedule(league_slug="bra.1", competition_id="ucl")
    assert one_league["message"] == "Unknown competition: ucl."


def test_schedule_names_the_last_and_next_game(monkeypatch):
    _install(monkeypatch, _between_seasons)
    result = _schedule()
    assert result["last_game"]["id"] == "1"
    assert result["next_game"]["id"] == "3"
    assert result["next_game"]["competition"] == {
        "id": "bra.camp.carioca",
        "name": "Name of bra.camp.carioca",
    }
    # A covered league keeps the id the other commands take.
    assert result["last_game"]["competition"] == {"id": "serie-a-brazil", "name": "Serie A Brazil"}


def test_a_shootout_survives_the_schedule_checks(monkeypatch):
    _install(monkeypatch, _between_seasons)
    cup = next(e for e in _schedule()["events"] if e["id"] == "2")
    assert cup["status"] == "closed"
    assert cup["scores"] == {"home": 1, "away": 1}
    assert cup["shootout"] == {"home": 4, "away": 3}


SAUDI_LAST = _event("11", "2026-12-12T17:00Z", 2026, "ksa.1", "STATUS_FULL_TIME", 2, 1)
AFC_NEXT = _event("12", "2027-01-05T17:00Z", 2026, "afc.champions")
SAUDI_NEXT = _event("13", "2027-01-09T17:00Z", 2026, "ksa.1")


@pytest.mark.parametrize("key", ["league_slug", "competition_id"])
def test_a_competition_outside_the_registry_keeps_only_its_games(monkeypatch, key):
    """ksa.1 is not a covered league: its games come from the all-competitions feed."""

    def answer(league, params):
        assert league == "all"
        rows = [AFC_NEXT, SAUDI_NEXT] if params.get("fixture") else [SAUDI_LAST]
        return {"requestedSeason": {"year": 2026}, "events": rows}

    _install(monkeypatch, answer)
    result = _schedule(**{key: "ksa.1"})
    assert [e["id"] for e in result["events"]] == ["11", "13"]
    assert result["next_game"]["id"] == "13"


def test_a_league_slug_keeps_only_that_league(monkeypatch):
    def answer(league, params):
        if league == "all":  # read only for a sooner game elsewhere
            return {"events": []}
        rows = [NEXT_STATE, NEXT_LEAGUE] if params.get("fixture") else [CUP, LAST]
        return {"requestedSeason": {"year": 2026}, "events": rows}

    _install(monkeypatch, answer)
    result = _schedule(league_slug="serie-a-brazil")
    assert [e["id"] for e in result["events"]] == ["1", "4"]
    assert result["next_game"]["id"] == "4"


def test_a_named_season_rejects_games_from_another_season(monkeypatch):
    """Without season evidence in the reply, the rows' own years must match."""
    later = _event("20", "2026-08-15T19:00Z", 2026, "eng.1", "STATUS_FULL_TIME", 1, 0)
    _install(monkeypatch, lambda league, params: {"events": [later]})
    result = _schedule(season_year=2024)
    assert result.get("error")
    assert not result.get("events")


def test_a_requested_competition_is_read_directly(monkeypatch):
    calls = _install(monkeypatch, _between_seasons)
    result = _schedule(competition_id="serie-a-brazil")
    assert [e["id"] for e in result["events"]] == ["1", "4"]
    # The every-competition feed is read once, for a sooner game elsewhere.
    assert [params for league, _, params in calls if league != "bra.1"] == [{"fixture": "true"}]


def test_seasons_of_one_calendar_overlap_across_competitions(monkeypatch):
    """A January friendly is filed under 2027 while the league is still 2026."""
    rows = [
        _event("5", "2027-01-03T15:00Z", 2027, "club.friendly"),
        _event("6", "2027-01-10T15:00Z", 2026, "ger.1"),
    ]
    _install(monkeypatch, lambda league, params: {"events": rows if params.get("fixture") else [LAST]})
    assert [e["id"] for e in _schedule()["events"]] == ["1", "5", "6"]


def test_no_next_game_when_the_fixtures_could_not_be_read(monkeypatch):
    _install(monkeypatch, lambda league, params: DOWN if params.get("fixture") else {"events": [LAST]})
    result = _schedule()
    assert result["coverage"]["completeness"] == "partial"
    assert result["last_game"] is None and result["next_game"] is None


def test_no_games_and_no_fixtures_is_still_marked_partial(monkeypatch):
    _install(monkeypatch, lambda league, params: DOWN if params.get("fixture") else {"events": []})
    result = _schedule()
    assert result["events"] == []
    assert result["coverage"]["completeness"] == "partial"
    assert result["last_game"] is None and result["next_game"] is None


def test_results_that_could_not_be_read_are_an_error_not_an_empty_past(monkeypatch):
    _install(monkeypatch, lambda league, params: {"events": [NEXT_STATE]} if params.get("fixture") else DOWN)
    assert _schedule()["error"]


@pytest.mark.parametrize("season", ["2025", 2025])
def test_a_past_season_excludes_other_seasons(monkeypatch, season):
    old = _event("9", "2025-05-01T20:00Z", 2025, "bra.1", "STATUS_FULL_TIME", 1, 0)

    def answer(league, params):
        if params.get("fixture"):
            return {"requestedSeason": {"year": 2027}, "events": [NEXT_LEAGUE]}
        assert params.get("season") == "2025"
        return {"requestedSeason": {"year": 2025}, "events": [old]}

    _install(monkeypatch, answer)
    assert [e["id"] for e in _schedule(season_year=season)["events"]] == ["9"]


@pytest.mark.parametrize(
    "status,shootout,expected",
    [
        ("STATUS_FINAL_PEN", (4, 3), {"home": 4, "away": 3}),
        ("STATUS_FINAL_AET", (None, None), None),
        ("STATUS_FULL_TIME", (None, None), None),
    ],
)
def test_cup_ties_settled_late_are_finished(status, shootout, expected):
    event = fc._normalize_espn_event(
        _event("2", "2026-10-23T00:30Z", 2026, "x", status, 1, 1, shootout), "copa-libertadores"
    )
    assert event["status"] == "closed"
    assert event["scores"] == {"home": 1, "away": 1}
    assert event.get("shootout") == expected
    # "No winner shown", an answer said of a final won on penalties: it had read the teams and the score only.
    sides = [(c.get("shootout_score"), c.get("winner")) for c in event["competitors"]]
    assert sides == ([(4, True), (3, False)] if expected else [(None, None), (None, None)])


# ---- search_team ----


def _search(monkeypatch, items, walk=None):
    """Fake ESPN's team search (``None``: it is down). ``walk`` is what each league lists."""
    seen = {"season": [], "walk": [], "urls": []}

    def fetch(url, **kwargs):
        seen["urls"].append(url)
        return (None, DOWN) if items is None else (json.dumps({"items": items}).encode(), None)

    monkeypatch.setattr(fc, "_http_fetch", fetch)

    def season(slug, espn_slug):
        seen["season"].append(slug)
        return {"year": 2026}

    def teams(request):
        season_id = request["params"]["season_id"]
        seen["walk"].append(season_id)
        return {"teams": (walk or {}).get(season_id, [])}

    monkeypatch.setattr(fc, "_detect_current_season", season)
    monkeypatch.setattr(fc, "get_season_teams", teams)
    return seen


def _hit(tid, name, league):
    return {"id": tid, "displayName": name, "abbreviation": name[:3].upper(), "defaultLeagueSlug": league}


def _find(query, **params):
    return fc.search_team({"params": {"query": query, **params}})["results"]


def test_search_reads_one_search_not_every_league(monkeypatch):
    seen = _search(monkeypatch, [_hit("819", "Flamengo", "bra.1"), _hit("18467", "Flamengo U20", "x.u20")])
    found = _find("Flamengo")
    assert found[0]["team"]["id"] == "819"
    assert found[0]["competition"] == {"id": "serie-a-brazil", "name": "Serie A Brazil"}
    assert found[0]["season"] == {"id": "serie-a-brazil-2026", "year": "2026"}
    assert seen["walk"] == [] and len(seen["urls"]) == 1
    assert "query=Flamengo&type=team&sport=soccer" in seen["urls"][0]


def test_search_puts_the_exact_name_first_and_drops_other_names(monkeypatch):
    items = [_hit("335", "Queens Park Rangers", "eng.2"), _hit("257", "Rangers", "sco.1")]
    _search(monkeypatch, items)
    assert [r["team"]["id"] for r in _find("Rangers")] == ["257", "335"]
    _search(monkeypatch, [_hit("874", "Corinthians", "bra.1"), _hit("205", "Brazil", "fifa.world")])
    assert [r["team"]["id"] for r in _find("Brazil")] == ["205"]


def test_search_keeps_the_order_for_a_nickname(monkeypatch):
    """Only the exact name outranks ESPN: "Barca" is spelled out in Ponte Barca alone."""
    _search(monkeypatch, [_hit("83", "Barcelona", "esp.1"), _hit("5", "Ponte Barca", "x.1")])
    assert [r["team"]["id"] for r in _find("Barca")] == ["83", "5"]


def test_search_finds_a_club_outside_the_covered_leagues(monkeypatch):
    seen = _search(monkeypatch, [_hit("817", "Al Nassr", "ksa.1")])
    found = _find("Al Nassr")[0]
    assert found["team"]["name"] == "Al Nassr"
    assert found["competition"]["id"] == "ksa.1"
    assert found["season"] == {"id": "", "year": ""}
    assert seen["season"] == []


def test_search_falls_back_to_the_leagues_when_it_is_down(monkeypatch):
    team = {"id": "819", "name": "Flamengo"}
    seen = _search(monkeypatch, None, {"serie-a-brazil-2026": [team]})
    assert [r["team"]["id"] for r in _find("Flamengo")] == ["819"]
    assert len(seen["walk"]) == len(fc.LEAGUES)


@pytest.mark.parametrize(
    "reply",
    [
        {"items": "Flamengo"},
        {"items": [None]},
        {"items": [{"displayName": 819}]},
        ["x"],
        {"error": True},
        {"items": [{}]},
        {"items": [{"id": "819"}]},
        {"items": [{"displayName": "Flamengo"}]},
        {"items": [{**_hit("819", "Flamengo", "bra.1"), "logos": [None]}]},
        {"items": [{**_hit("819", "Flamengo", "bra.1"), "logos": "x.png"}]},
    ],
)
def test_search_falls_back_to_the_leagues_when_its_reply_is_malformed(monkeypatch, reply):
    team = {"id": "819", "name": "Flamengo"}
    seen = _search(monkeypatch, [], {"serie-a-brazil-2026": [team]})
    monkeypatch.setattr(fc, "_http_fetch", lambda url, **kwargs: (json.dumps(reply).encode(), None))
    assert [r["team"]["id"] for r in _find("Flamengo")] == ["819"]
    assert len(seen["walk"]) == len(fc.LEAGUES)


def test_search_keeps_a_crest_from_a_well_formed_reply(monkeypatch):
    hit = {**_hit("819", "Flamengo", "bra.1"), "logos": [{"href": "https://example.com/819.png"}]}
    _search(monkeypatch, [hit, {**_hit("5", "Flamengo B", "x.1"), "logos": []}])
    found = _find("Flamengo")
    assert [r["team"]["crest"] for r in found] == ["https://example.com/819.png", ""]


def test_search_without_a_hit_does_not_walk_the_leagues(monkeypatch):
    seen = _search(monkeypatch, [])
    assert _find("Zzqx") == []
    assert seen["walk"] == []


def test_search_in_one_competition_reads_that_competition(monkeypatch):
    team = {"id": "819", "name": "Flamengo"}
    seen = _search(monkeypatch, [_hit("1", "Wrong", "eng.1")], {"serie-a-brazil-2026": [team]})
    assert [r["team"]["id"] for r in _find("Flamengo", competition_id="serie-a-brazil")] == ["819"]
    assert seen["walk"] == ["serie-a-brazil-2026"]


def test_a_row_without_its_league_belongs_to_the_league_that_was_read(monkeypatch):
    row = {key: value for key, value in LAST.items() if key != "league"}
    _install(monkeypatch, lambda league, params: {"events": [] if params.get("fixture") else [row]})
    result = _schedule(competition_id="serie-a-brazil")
    assert [e["competition"]["id"] for e in result["events"]] == ["serie-a-brazil"]


def test_a_season_split_in_two_keeps_the_half_just_played(monkeypatch):
    """Liga MX in December: the fixtures belong to the season the results are filed under."""
    played = _event("1", "2026-11-29T03:10Z", 2026, "mex.1", "STATUS_FULL_TIME", 2, 1)
    older = _event("0", "2026-05-11T01:15Z", 2025, "mex.1", "STATUS_FULL_TIME", 3, 3)
    ahead = _event("2", "2027-01-10T03:00Z", 2026, "mex.1")

    def answer(league, params):
        if params.get("fixture"):
            return {"requestedSeason": {"year": 2026}, "events": [ahead]}
        return {"events": {"2026": [played], "2025": [older]}.get(params.get("season"), [])}

    _install(monkeypatch, answer)
    result = _schedule()
    assert result["last_game"]["id"] == "1" and result["next_game"]["id"] == "2"


@pytest.mark.parametrize(
    "query,items,expected",
    [
        (
            "Rangers",
            [("335", "Queens Park Rangers", "QPR", "eng.2"), ("132", "Rangers", "RAN", "uefa.w.europa"),
             ("257", "Rangers", "RAN", "sco.1")],
            ["257", "132", "335"],
        ),
        (
            "Roma",
            [("104", "AS Roma", "ROMA", "ita.1"), ("131", "Roma", "ROMA", "uefa.wchampions")],
            ["104", "131"],
        ),
        (
            "Lyon",
            [("19256", "OL Lyonnes", "LYON", "fra.w.1"), ("167", "Lyon", "LYON", "fra.1")],
            ["167", "19256"],
        ),
        (
            "Tigres",
            [("232", "Tigres UANL", "UANL", "mex.1"), ("9770", "Tigres FC", "TIG", "col.2")],
            ["232", "9770"],
        ),
        (
            "Leon",
            [("93", "Athletic Club", "ATH", "esp.1"), ("228", "Le\u00f3n", "LEO", "mex.1")],
            ["228"],
        ),
    ],
)
def test_search_order_among_similar_names(monkeypatch, query, items, expected):
    """ESPN's answers as observed. Both sides of a shared name stay in the results."""
    _search(monkeypatch, [{**_hit(t, name, slug), "abbreviation": abbr} for t, name, abbr, slug in items])
    assert [r["team"]["id"] for r in _find(query)] == expected


@pytest.mark.parametrize("reply", [None, [], "down", {"events": None}, {"events": [None]}])
def test_a_reply_that_is_not_a_schedule_never_costs_the_league_answer(monkeypatch, reply):
    _install(monkeypatch, lambda league, asked: reply if league == "all" else _between_seasons(league, asked))
    result = _schedule(competition_id="serie-a-brazil")
    assert result["next_game"]["id"] == "4" and "next_game_any_competition" not in result


@pytest.mark.parametrize(
    ("eid", "date", "sooner"),
    [
        ("4", "2027-01-27T19:00Z", False),  # the same game, listed an hour apart
        ("3", "2027-01-27T18:00-03:00", False),  # 21:00 UTC: reads as earlier, is later
        ("3", "2027-01-27T21:00+03:00", True),  # 18:00 UTC: reads as later, is earlier
    ],
)
def test_the_sooner_game_is_another_game_that_starts_earlier(monkeypatch, eid, date, sooner):
    other = _event(eid, date, 2027, "bra.camp.carioca")
    _install(monkeypatch, lambda league, asked: {"events": [other]} if league == "all" else _between_seasons(league, asked))
    result = _schedule(competition_id="serie-a-brazil")
    assert result["next_game"]["id"] == "4"
    assert ("next_game_any_competition" in result) is sooner


def test_a_game_under_way_elsewhere_is_not_called_a_game_to_come(monkeypatch):
    """In the second half of a Super Cup final the note said that the team "plays sooner"."""
    playing = _event("3", "2026-12-22T19:00Z", 2026, "bra.camp.carioca", "STATUS_SECOND_HALF", 1, 0)
    playing["competitions"][0]["status"]["type"]["state"] = "in"
    _install(monkeypatch, lambda league, asked: {"events": [playing]} if league == "all" else _between_seasons(league, asked))
    result = _schedule(competition_id="serie-a-brazil")
    assert result["next_game_any_competition"]["id"] == "3"
    assert "has a game under way in another" in result["note"] and "plays sooner" not in result["note"]


def test_the_extra_read_is_tried_once(monkeypatch):
    tries = []

    def read(league_slug, resource="scoreboard", params=None, max_retries=None):
        if league_slug == "all":
            tries.append(max_retries)
        return _between_seasons(league_slug, params or {})

    monkeypatch.setattr(fc, "_espn_request", read)
    _schedule(competition_id="serie-a-brazil")
    assert tries == [0]
