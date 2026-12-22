"""football.get_player_status: a soccer player's club, season, latest match, next match and injury in one call.

ESPN lists no soccer injuries, so outside the Premier League the answer must say
that nothing was checked, never that the player is fit.
"""

import datetime

import pytest

from sports_skills import football
from sports_skills.football import _connector, _player_status

NOW = datetime.datetime(2026, 12, 22, 16, 0, tzinfo=datetime.timezone.utc)
CITY = {"id": "382", "name": "Manchester City"}
HAALAND = {"player_id": "253989", "name": "Erling Haaland", "active": True, "team": CITY}
PAGE = {
    "athlete": {
        "displayName": "Erling Haaland",
        "position": {"displayName": "Forward"},
        "team": {"id": "382", "displayName": "Manchester City"},
    },
    "league": {"slug": "eng.1", "name": "English Premier League"},
}


def _match(eid, start, home, away, status="closed", score=(2, 1), competition="Premier League"):
    return {
        "id": eid,
        "status": status,
        "start_time": start,
        "competition": {"id": "x", "name": competition},
        "competitors": [
            {"team": home, "qualifier": "home", "score": score[0]},
            {"team": away, "qualifier": "away", "score": score[1]},
        ],
    }


LAST = _match("1", "2026-12-19T15:00Z", CITY, {"id": "306", "name": "Hull City"})
NEXT = _match("2", "2026-12-26T17:30Z", {"id": "331", "name": "Brighton"}, CITY, "not_started", (0, 0))


def _row(eid="1", date="2026-12-19T15:00:00.000+00:00", role="Started", goals="2", assists="0"):
    return {
        "event_id": eid,
        "game_date": date,
        "competition": "English Premier League",
        "opponent_name": "Hull City",
        "home_away": "home",
        "result": "W",
        "score": "2-1",
        "stats": {"appearances": role, "totalGoals": goals, "goalAssists": assists},
    }


def _total(competition, league, team, goals, assists, **more):
    stats = {"starts": 5, "totalGoals": goals, "goalAssists": assists, **more}
    return {"competition": competition, "league": league, "team_id": team, "stats": stats}


SEASON = {
    "league": "eng.1",
    "matches": [_row()],
    "season_totals": {
        "competitions": [
            _total("2026-27 Champions League", "uefa.champions", "382", 6, 0),
            _total("2026-27 English Premier League", "eng.1", "382", 15, 0),
            _total("2026 FIFA World Cup", "fifa.world", "464", 7, 0),
        ]
    },
    "league_totals": {
        "league": "eng.1",
        "season": 2026,
        "stats": {"appearances": 16, "totalGoals": 15, "goalAssists": 0},
    },
}


def _fpl(first, second, web, status="a", news=""):
    return {"first_name": first, "second_name": second, "web_name": web, "status": status, "news": news, "team": 1}


@pytest.fixture
def ask(monkeypatch):
    def run(name="Haaland", players=(HAALAND,), page=PAGE, season=SEASON, last=LAST, nxt=NEXT, fpl=(), **params):
        asked = []

        def schedule(request):
            asked.append(request["params"]["team_id"])
            return {"error": True, "message": "down"} if last == "down" else {"last_game": last, "next_game": nxt}

        def bootstrap():
            asked.append("fpl")
            return None if fpl == "down" else {"elements": list(fpl)}

        down = {"error": True, "message": "down"}
        monkeypatch.setattr("sports_skills._espn_player._now", lambda: NOW)
        monkeypatch.setattr(_player_status, "_search", lambda path, n: (list(players), None))
        monkeypatch.setattr(_player_status, "_read", lambda url, ttl: ({}, down) if page == "down" else (page, None))
        monkeypatch.setattr(_player_status, "get_player_season_stats", lambda r: down if season == "down" else season)
        monkeypatch.setattr(_player_status, "get_team_schedule", schedule)
        monkeypatch.setattr(_player_status, "_get_fpl_bootstrap", bootstrap)
        params = {"player_name": name, "timezone": "America/Los_Angeles", **params}
        out = _player_status.get_player_status({"params": params})
        out["asked"] = asked
        return out

    return run


def test_names_the_club_the_season_and_both_matches(ask):
    out = ask()
    assert out["team"] == {"id": "382", "name": "Manchester City", "league": "English Premier League"}
    assert out["season_stats"]["for_team"]["totalGoals"] == 21  # the World Cup goals were for the country
    assert out["last_game"]["played"] is True and out["last_game"]["role"] == "Started"
    assert "Erling Haaland plays for Manchester City (English Premier League)." in out["summary"]
    assert "21 goals and 0 assists in all competitions for Manchester City this season" in out["summary"]
    assert "15 goals and 0 assists in 16 English Premier League appearances" in out["summary"]
    assert (
        "Last match: Sat, Dec 19, 7:00 AM PST, home against Hull City, won 2-1 (Premier League);"
        " Erling Haaland started: 2 goals, 0 assists." in out["summary"]
    )
    assert "No match today (Tue, Dec 22)." in out["summary"]
    assert "Next match: Sat, Dec 26, 9:30 AM PST, away against Brighton (Premier League)." in out["summary"]


def test_a_substitute_is_said_to_have_come_on(ask):
    out = ask(season={**SEASON, "matches": [_row(role="Sub", goals="1", assists="1")]})
    assert "Erling Haaland came on as a substitute: 1 goal, 1 assist." in out["summary"]


def test_a_player_who_missed_the_last_match_is_said_to_have_missed_it(ask):
    earlier = _row("0", "2026-10-21T19:00:00.000+00:00")
    out = ask(season={**SEASON, "matches": [earlier]})
    assert out["last_game"]["played"] is False
    assert out["last_played"]["event_id"] == "0"
    assert "Erling Haaland did not play in it" in out["summary"]
    assert "Erling Haaland last played Wed, Oct 21, 12:00 PM PDT, against Hull City." in out["summary"]


def test_a_level_cup_match_is_not_called_a_draw(ask):
    # A cup tie can be decided on penalties, which the score does not show.
    level = _match("1", "2026-12-19T15:00Z", CITY, {"id": "306", "name": "Hull City"}, score=(1, 1))
    assert "finished level 1-1" in ask(last=level)["summary"]


def test_a_match_being_played_now_is_said_to_be_live(ask):
    live = _match("2", "2026-12-22T15:00Z", CITY, {"id": "331", "name": "Brighton"}, "live", (1, 0))
    summary = ask(nxt=live)["summary"]
    assert "Playing now: home against Brighton, 1-0 (Premier League)." in summary
    assert "No match today" not in summary


@pytest.mark.parametrize("news", ["Thigh injury - Expected back 27 Dec"])
def test_a_premier_league_injury_is_read(ask, news):
    out = ask(fpl=[_fpl("Erling", "Haaland", "Haaland", "i", news), _fpl("Phil", "Foden", "Foden")])
    assert out["injury"]["status"] == "injured" and out["injury"]["news"] == news
    assert f"Injury listing (Fantasy Premier League): injured. {news}." in out["summary"]


def test_a_fit_premier_league_player_is_on_track(ask):
    out = ask(fpl=[_fpl("Erling", "Haaland", "Haaland")])
    assert out["injury"] is None and out["injury_checked"] is True
    assert "lists no injury or suspension for Erling Haaland" in out["summary"]
    assert "lineups are confirmed about an hour before kickoff" in out["summary"]


def test_a_short_name_is_matched_by_the_name_on_the_shirt(ask):
    kevin = {**HAALAND, "name": "Kevin"}
    page = {**PAGE, "athlete": {**PAGE["athlete"], "displayName": "Kevin"}}
    listed = [_fpl("Kevin", "Schade", "Schade", "i", "Knee"), _fpl("Kevin", "Macedo", "Kevin")]
    out = ask(name="Kevin", players=[kevin], page=page, fpl=listed)
    assert out["injury"] is None and out["injury_checked"] is True


@pytest.mark.parametrize("fpl", [[], "down", [_fpl("Erling", "Haaland", "E"), _fpl("Erling", "Haaland", "H", "i")]])
def test_no_clear_listing_is_never_called_fit(ask, fpl):
    out = ask(fpl=fpl)
    assert out["injury"] is None and out["injury_checked"] is False
    assert "No injury list was found for Erling Haaland" in out["summary"]
    assert "lists no injury" not in out["summary"]


def test_other_leagues_have_no_injury_list_to_check(ask):
    page = {
        "athlete": {"displayName": "Kylian Mbappé", "team": {"id": "86", "displayName": "Real Madrid"}},
        "league": {"slug": "esp.1", "name": "Spanish LALIGA"},
    }
    out = ask(page=page, fpl=[_fpl("Kylian", "Mbappé", "Mbappé")])
    assert "fpl" not in out["asked"]
    assert out["injury_checked"] is False
    assert "check recent news before saying whether Kylian Mbappé is fit" in out["summary"]


def test_the_club_comes_from_the_players_own_page(ask):
    # ESPN's search can name the national team.
    brazil = {**HAALAND, "team": {"id": "205", "name": "Brazil", "abbreviation": "BRA"}}
    assert "382" in ask(players=[brazil])["asked"]


def test_sources_that_fail_are_named(ask):
    out = ask(season="down", last="down")
    assert out["unavailable"] == ["season stats", "team schedule"]
    assert "Could not read: season stats, team schedule." in out["summary"]
    assert "did not play" not in out["summary"]


def test_without_a_club_there_is_no_schedule(ask):
    page = {"athlete": {"displayName": "Erling Haaland"}, "league": {}}
    out = ask(page=page)
    assert out["asked"] == [] and out["team"] is None
    assert "ESPN lists no current club for Erling Haaland." in out["summary"]


def test_a_goalkeepers_season_is_told_in_clean_sheets(ask):
    keeper = {**PAGE, "athlete": {**PAGE["athlete"], "position": {"displayName": "Goalkeeper"}}}
    season = {
        **SEASON,
        "season_totals": {"competitions": [_total("2026-27 PL", "eng.1", "382", 0, 0, cleanSheet=7, goalsConceded=9)]},
        "league_totals": {"stats": {"appearances": 16, "totalGoals": 0, "goalAssists": 0}},
    }
    summary = ask(page=keeper, season=season)["summary"]
    assert "7 clean sheets and 9 goals conceded in all competitions" in summary
    assert "0 goals and 0 assists" not in summary


def test_the_best_known_player_of_a_name_comes_first(ask):
    # ESPN's own order: "Alisson" is Liverpool's goalkeeper, not whoever has only that name.
    found = [
        {"player_id": "1", "name": "Bruno Alissoni", "active": True, "team": None},
        {"player_id": "2", "name": "Alisson Becker", "active": True, "team": None},
        {"player_id": "3", "name": "Alisson", "active": True, "team": None},
    ]
    out = ask(name="Alisson", players=found)
    assert out["player"]["player_id"] == "2"
    assert [p["player_id"] for p in out["other_players"]] == ["3", "1"]


def test_namesakes_are_listed(ask):
    other = {"player_id": "9", "name": "Markus Haaland", "active": True, "team": {"id": "7", "name": "BK Häcken"}}
    out = ask(players=[HAALAND, other])
    assert out["other_players"] == [{"player_id": "9", "name": "Markus Haaland", "team": "BK Häcken"}]


@pytest.mark.parametrize(
    "params, words",
    [({"player_name": " "}, "player_name is required"), ({"timezone": "Pacific"}, "IANA zone name")],
)
def test_bad_input_is_refused(ask, params, words):
    out = ask(**params)
    assert out["error"] is True and words in out["message"]


def test_an_unknown_name_says_what_to_try(ask):
    out = ask(name="Vini Jr", players=[])
    assert out["error"] is True and "'Vini Jr'" in out["message"] and "full name" in out["message"]


def test_it_is_a_public_command():
    from sports_skills import cli

    assert cli._REGISTRY["football"]["get_player_status"] == {"required": ["player_name"], "optional": ["timezone"]}
    assert football.get_player_status.__doc__.splitlines()[0].startswith("Answer")


def test_a_third_search_does_not_wait_for_the_second_site(monkeypatch):
    # It allows two reads a minute; the ESPN results do not need it.
    monkeypatch.setattr(_connector, "_tm_rate_limiter", _connector._RateLimiter(max_tokens=2, refill_rate=2.0 / 60.0))
    monkeypatch.setattr(_connector.time, "sleep", lambda s: pytest.fail(f"waited {s:.0f} seconds"))
    reads = []

    def fetch(url, **kwargs):
        kwargs["rate_limiter"].acquire()
        reads.append(url)
        return b"<html></html>", None

    monkeypatch.setattr(_connector, "_http_fetch", fetch)
    assert [_connector._tm_search_players(name) for name in ("a", "b", "c")] == [[], [], []]
    assert len(reads) == 2


def test_a_sum_that_misses_the_league_is_not_told(ask):
    # ESPN can list only the All-Star game under MLS: 2 goals in all, 7 of them in the league.
    totals = [_total("2026 MLS", "eng.1", "9817", 2, 0), _total("2026 Cup", "eng.league_cup", "382", 2, 7)]
    out = ask(season={**SEASON, "season_totals": {"competitions": totals}})
    assert out["season_stats"]["for_team"] is None
    assert "in all competitions" not in out["summary"]
    assert (
        "Erling Haaland has 15 goals and 0 assists in 16 English Premier League appearances this season."
        in out["summary"]
    )


@pytest.mark.parametrize("league", ["friendly.emirates_cup", "club.friendly", "esp.joan_gamper"])
def test_friendlies_do_not_count(ask, league):
    totals = [*SEASON["season_totals"]["competitions"], _total("2026 Preseason", league, "382", 3, 3)]
    out = ask(season={**SEASON, "season_totals": {"competitions": totals}})
    assert out["season_stats"]["for_team"]["totalGoals"] == 21
    assert len(out["season_stats"]["competitions"]) == 2


def test_a_player_without_a_match_this_season_is_said_to_have_none(ask):
    season = {
        "matches": [],
        "season_totals": {"competitions": [_total("2026 Friendly", "fifa.friendly", "478", 1, 0)]},
        "league_totals": None,
    }
    out = ask(season=season)
    assert "ESPN lists no appearance for Manchester City this season." in out["summary"]
    assert "0 goals" not in out["summary"]


def test_players_with_exactly_the_asked_name_are_offered(ask):
    # "Pedro" alone finds João Pedro first; a Flamengo fan means another one.
    flamengo = {"player_id": "9", "name": "Pedro", "active": True, "team": {"id": "819", "name": "Flamengo"}}
    out = ask(name="Pedro", players=[{**HAALAND, "name": "João Pedro"}, flamengo])
    assert "ESPN also has Pedro (Flamengo), if that is who is meant." in out["summary"]
    assert "ESPN also has" not in ask(players=[HAALAND, flamengo])["summary"]


def test_brazilian_cups_are_not_added_up(ask):
    # ESPN has 2 of one player's 6 goals in the state championship, and 1 of 2 in the cup.
    page = {**PAGE, "league": {"slug": "bra.1", "name": "Brazilian Serie A"}}
    totals = [_total("2026 Brasileiro", "bra.1", "382", 15, 0), _total("2026 Carioca", "bra.camp.carioca", "382", 2, 0)]
    out = ask(page=page, season={**SEASON, "season_totals": {"competitions": totals}})
    assert out["season_stats"]["for_team"] is None
    assert "15 goals and 0 assists in 16 Brazilian Serie A appearances this season" in out["summary"]
    assert (
        "ESPN's numbers for Brazilian cups and state championships are incomplete:"
        " search for a total across all competitions." in out["summary"]
    )
    assert "Brazilian cups" not in ask()["summary"]
