"""football.get_player_status: a soccer player's club, season, latest match, next match and injury in one call.

ESPN lists no soccer injuries, so outside the Premier League the answer must say
that nothing was checked, never that the player is fit.
"""

import datetime
import io
import json
import threading
import time
import urllib.error
from urllib.parse import parse_qs, urlsplit

import pytest

from sports_skills import _espn_base, football
from sports_skills.football import _connector, _player_status

NOW = datetime.datetime(2026, 12, 22, 16, 0, tzinfo=datetime.timezone.utc)
CITY = {"id": "382", "name": "Manchester City"}
HAALAND = {"player_id": "253989", "name": "Erling Haaland", "active": True, "team": CITY}
PAGE = {
    "athlete": {
        "id": "253989",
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
            return None if fpl == "down" else {"elements": list(fpl), "teams": [{"id": 1, "name": "Manchester City"}]}

        down = {"error": True, "message": "down"}
        monkeypatch.setattr("sports_skills._espn_player._now", lambda: NOW)
        monkeypatch.setattr(_player_status, "_search", lambda path, n: (list(players), None))
        monkeypatch.setattr(
            _player_status,
            "_read",
            lambda url, ttl, valid: ({}, down) if page == "down" or not valid(page) else (page, None),
        )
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
        "athlete": {"id": "253989", "displayName": "Kylian Mbappé", "team": {"id": "86", "displayName": "Real Madrid"}},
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
    page = {"athlete": {"id": "253989", "displayName": "Erling Haaland"}, "league": {}}
    out = ask(page=page)
    assert out["asked"] == [] and out["team"] is None
    assert "ESPN lists no current club for Erling Haaland." in out["summary"]


def test_a_goalkeepers_season_is_told_in_clean_sheets(ask):
    keeper = {**PAGE, "athlete": {**PAGE["athlete"], "position": {"displayName": "Goalkeeper"}}}
    season = {
        **SEASON,
        "season_totals": {"competitions": [_total("2026-27 PL", "eng.1", "382", 0, 0, cleanSheet=7, goalsConceded=9)]},
        "league_totals": {"league": "eng.1", "stats": {"appearances": 16, "totalGoals": 0, "goalAssists": 0}},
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
        # The token is taken before the read, so the read itself never waits for one.
        assert kwargs.get("rate_limiter") is None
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
    league = {**SEASON["league_totals"], "league": "bra.1"}
    out = ask(
        page=page,
        season={**SEASON, "league": "bra.1", "season_totals": {"competitions": totals}, "league_totals": league},
    )
    assert out["season_stats"]["for_team"] is None
    assert "15 goals and 0 assists in 16 Brazilian Serie A appearances this season" in out["summary"]
    assert (
        "ESPN's numbers for Brazilian cups and state championships are incomplete:"
        " search for a total across all competitions." in out["summary"]
    )
    assert "Brazilian cups" not in ask()["summary"]


# ======================================================================================
# Against ESPN's and the fantasy game's own replies.
#
# These answer at the transport (the HTTP fetch) with the JSON shape the sites send, so
# the whole path from the raw reply to the summary is the one users get. A read that
# failed or came back partial is named in ``unavailable`` and is never told as an absence.
# ======================================================================================
DOWN = object()
CLUB = {"id": "382", "displayName": "Manchester City", "shortDisplayName": "Man City", "abbreviation": "MNC"}
HULL = {"id": "306", "displayName": "Hull City", "shortDisplayName": "Hull", "abbreviation": "HUL"}
NEWCASTLE = {"id": "361", "displayName": "Newcastle United", "shortDisplayName": "Newcastle", "abbreviation": "NEW"}
STAT_NAMES = ["starts", "totalGoals", "goalAssists"]
LOG_NAMES = ["appearances", "totalGoals", "goalAssists"]


def _search(*players):
    return {
        "items": [
            {
                "type": "player",
                "id": pid,
                "displayName": name,
                "isActive": True,
                "teamRelationships": [{"core": {"id": team["id"], "displayName": team["displayName"]}}],
                **({"league": league[0]} if league else {}),
            }
            for pid, name, team, *league in players
        ]
    }


def _page(pid, name, team, league="eng.1", league_name="English Premier League", position="Forward"):
    return {
        "athlete": {"id": pid, "displayName": name, "position": {"displayName": position}, "team": team},
        "league": {"slug": league, "name": league_name},
    }


def _split(name, league, team_id, *stats):
    return {"displayName": name, "leagueSlug": league, "teamId": team_id, "stats": [str(s) for s in stats]}


def _overview(splits, log=(), names=STAT_NAMES, log_names=LOG_NAMES):
    """``log`` rows are (event id, date, competition, opponent, stats), newest first as ESPN sends them."""
    return {
        "statistics": {"names": names, "splits": splits},
        "gameLog": {
            "statistics": [{"names": log_names, "events": [{"eventId": e, "stats": s} for e, _, _, _, s in log]}],
            "events": {
                e: {"gameDate": d, "leagueName": c, "opponent": {"displayName": o}, "gameResult": "W"}
                for e, d, c, o, _ in log
            },
        },
    }


def _core(appearances, goals, assists):
    stats = [
        {"name": "appearances", "value": appearances},
        {"name": "totalGoals", "value": goals},
        {"name": "goalAssists", "value": assists},
    ]
    return {"splits": {"categories": [{"name": "general", "stats": stats}]}}


def _event(eid, date, home, away, status="STATUS_FULL_TIME", score=(2, 1), league=("eng.1", "Premier League")):
    def side(team, where, goals):
        out = {"id": team["id"], "homeAway": where, "team": team}
        if goals is not None:
            out["score"] = {"value": float(goals), "displayValue": str(goals)}
        return out

    state = {"STATUS_FULL_TIME": "post", "STATUS_SCHEDULED": "pre"}.get(status, "in")
    return {
        "id": eid,
        "date": date,
        "name": f"{away['displayName']} at {home['displayName']}",
        "season": {"year": 2026, "displayName": "2026-27"},
        "competitions": [
            {
                "id": eid,
                "date": date,
                "competitors": [side(home, "home", score[0]), side(away, "away", score[1])],
                "status": {"type": {"name": status, "state": state, "completed": state == "post"}},
            }
        ],
        "league": {"slug": league[0], "name": league[1], "abbreviation": league[1], "shortName": league[1]},
    }


def _schedule(team, *events):
    return {
        "team": {"id": team["id"], "displayName": team["displayName"]},
        "season": {"year": 2026},
        "requestedSeason": {"year": 2026},
        "events": list(events),
    }


def _fantasy(*players, teams=({"id": 13, "name": "Man City", "short_name": "MCI"},)):
    rows = []
    for number, (first, second, web, team, status, news) in enumerate(players, 1):
        rows.append(
            {
                "id": number,
                "first_name": first,
                "second_name": second,
                "web_name": web,
                "team": team,
                "status": status,
                "news": news,
                "news_added": "2026-12-20T10:00:00Z",
            }
        )
    return {"teams": list(teams), "elements": rows}


CLUB_LAST = _event("401879199", "2026-12-19T15:00Z", CLUB, HULL)
CLUB_NEXT = _event("401879210", "2026-12-26T20:00Z", NEWCASTLE, CLUB, "STATUS_SCHEDULED", (None, None))
LOG = [("401879199", "2026-12-19T15:00:00.000+00:00", "English Premier League", "Hull City", ["Started", "2", "0"])]


def _healthy():
    return {
        "search": _search(("253989", "Erling Haaland", CLUB)),
        "page:253989": _page("253989", "Erling Haaland", CLUB),
        "overview": _overview(
            [
                _split("2026-27 Champions League", "uefa.champions", "382", 5, 6, 0),
                _split("2026-27 English Premier League", "eng.1", "382", 16, 15, 0),
            ],
            LOG,
        ),
        "core:eng.1": _core(16, 15, 0),
        "schedule": _schedule(CLUB, CLUB_LAST),
        "fixtures": _schedule(CLUB, CLUB_NEXT),
        "fpl": _fantasy(("Erling", "Haaland", "Haaland", 13, "a", "")),
    }


@pytest.fixture
def world(monkeypatch):
    """The sites' replies by kind; ``DOWN`` answers 503. ``world.calls`` lists every URL read."""

    class World(dict):
        calls = []

    w = World(_healthy())
    w.calls = []

    def fetch(url, **kwargs):
        w.calls.append(url)
        parts = urlsplit(url)
        if parts.hostname == "fantasy.premierleague.com":
            key = "fpl"
        elif parts.path.endswith("/search"):
            key = "search"
        elif parts.path.endswith("/overview"):
            key = "overview"
        elif parts.path.endswith("/statistics"):
            key = "core:" + parts.path.split("/leagues/")[1].split("/")[0]
        elif parts.path.endswith("/schedule"):
            key = "fixtures" if "fixture=true" in parts.query else "schedule"
        else:
            key = "page:" + parts.path.rsplit("/", 1)[1]
        reply = w.get(key, DOWN)
        if callable(reply):
            reply = reply(url)
        if reply is DOWN:
            return None, {"error": True, "status_code": 503, "message": "HTTP 503: Service Unavailable"}
        return json.dumps(reply).encode(), None

    monkeypatch.setattr("sports_skills._espn_player._now", lambda: NOW)
    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    monkeypatch.setattr("sports_skills._espn_player._http_fetch", fetch)
    monkeypatch.setattr(_connector, "_http_fetch", fetch)
    _espn_base._cache.clear()
    _connector._cache.clear()
    yield w
    _espn_base._cache.clear()
    _connector._cache.clear()


def answer(name="Erling Haaland"):
    """The public command's answer, or its error."""
    reply = football.get_player_status(player_name=name, timezone="America/New_York")
    if reply["status"]:
        return reply["data"]
    return {"error": True, "message": reply["message"]}


# --- healthy answers stay as they were -------------------------------------------------


def test_a_healthy_answer(world):
    out = answer()
    assert out["unavailable"] == []
    assert out["summary"] == (
        "Erling Haaland plays for Manchester City (English Premier League)."
        " Erling Haaland has 21 goals and 0 assists in all competitions for Manchester City this season,"
        " including 15 goals and 0 assists in 16 English Premier League appearances."
        " Last match: Sat, Dec 19, 10:00 AM EST, home against Hull City, won 2-1 (Premier League);"
        " Erling Haaland started: 2 goals, 0 assists."
        " No match today (Tue, Dec 22)."
        " Next match: Sat, Dec 26, 3:00 PM EST, away against Newcastle United (Premier League)."
        " Fantasy Premier League lists no injury or suspension for Erling Haaland;"
        " lineups are confirmed about an hour before kickoff."
    )
    assert out["injury"] is None and out["injury_checked"] is True
    assert len(world.calls) == 8  # the season lookup reads the player's page too, for the league
    world.calls.clear()
    assert answer() == out and world.calls == []


def test_the_search_looks_in_every_league(world):
    answer()
    (search,) = [u for u in world.calls if "/search" in u]
    query = parse_qs(urlsplit(search).query, keep_blank_values=True)
    assert query["league"] == [""] and query["sport"] == ["soccer"] and query["type"] == ["player"]


def test_a_lost_match_is_told_as_lost(world):
    world["schedule"] = _schedule(CLUB, _event("401879199", "2026-12-19T15:00Z", CLUB, HULL, score=(0, 2)))
    assert "home against Hull City, lost 0-2 (Premier League)" in answer()["summary"]


def test_a_goalkeepers_match_tells_clean_sheets(world):
    world["page:253989"] = _page("253989", "Erling Haaland", CLUB, position="Goalkeeper")
    world["overview"] = _overview(
        [_split("2026-27 English Premier League", "eng.1", "382", 16, 7, 20)],
        [("401879199", "2026-12-19T15:00:00.000+00:00", "Premier League", "Hull City", ["Started", "1", "0", "3"])],
        names=["starts", "cleanSheet", "goalsConceded"],
        log_names=["appearances", "cleanSheet", "goalsConceded", "saves"],
    )
    out = answer()
    assert out["last_game"]["stats"]["cleanSheet"] == 1
    assert "Erling Haaland started: 1 clean sheet, 0 goals conceded." in out["summary"]


# --- 1. the player's own matches -------------------------------------------------------


def test_a_club_match_second_in_his_log_counts_as_played(world):
    # Lamine Yamal (ESPN 362150) as of Nov 15: England (401861175) is newest, Barcelona's Nov 8 (401882816) second.
    barca = {"id": "83", "displayName": "Barcelona", "shortDisplayName": "Barcelona", "abbreviation": "BAR"}
    atleti = {"id": "1068", "displayName": "Atlético Madrid", "shortDisplayName": "Atlético", "abbreviation": "ATM"}
    world["search"] = _search(("362150", "Lamine Yamal", barca))
    world["page:362150"] = _page("362150", "Lamine Yamal", barca, "esp.1", "Spanish LALIGA")
    world["overview"] = _overview(
        [_split("2026-27 LALIGA", "esp.1", "83", 15, 12, 11)],
        [
            (
                "401861175",
                "2026-11-15T19:45:00.000+00:00",
                "FIFA World Cup Qualifying",
                "England",
                ["Started", "1", "0"],
            ),
            ("401882816", "2026-11-08T20:00:00.000+00:00", "Spanish LALIGA", "Atlético Madrid", ["Started", "0", "1"]),
        ],
    )
    world["core:esp.1"] = _core(15, 12, 11)
    world["schedule"] = _schedule(barca, _event("401882816", "2026-11-08T20:00Z", atleti, barca, score=(1, 2)))
    world["fixtures"] = _schedule(barca)
    out = answer("Lamine Yamal")
    assert out["last_game"]["played"] is True
    assert out["last_game"]["stats"] == {"appearances": "Started", "totalGoals": 0, "goalAssists": 1}
    assert "Lamine Yamal started: 0 goals, 1 assist." in out["summary"]
    assert out["last_played"]["event_id"] == "401861175"
    assert out["last_played"]["stats"]["totalGoals"] == 1
    assert "Lamine Yamal last played Sun, Nov 15, 2:45 PM EST, against England." in out["summary"]
    assert "did not play" not in out["summary"]


def test_a_match_outside_his_log_is_not_called_missed_when_the_log_stops_short(world):
    # Five newer cup matches would push the club's league match out of ESPN's list: unknown, not "did not play".
    world["overview"] = _overview(
        [_split("2026-27 English Premier League", "eng.1", "382", 16, 15, 0)],
        [("9", "2026-12-20T15:00:00.000+00:00", "Cup", "Hull City", ["Started", "0", "0"])],
    )
    out = answer()
    assert out["last_game"]["played"] is None
    assert "did not play" not in out["summary"] and "Erling Haaland started" not in out["summary"]


def test_a_match_the_log_reaches_past_is_missed(world):
    world["overview"] = _overview(
        [_split("2026-27 English Premier League", "eng.1", "382", 16, 15, 0)],
        [("9", "2026-12-10T15:00:00.000+00:00", "Premier League", "Spurs", ["Started", "0", "0"])],
    )
    out = answer()
    assert out["last_game"]["played"] is False
    assert "Erling Haaland did not play in it." in out["summary"]


@pytest.mark.parametrize(
    "overview",
    [{}, [], {"statistics": None, "gameLog": None}, "not json"],
    ids=["empty", "array", "nulls", "string"],
)
def test_an_empty_overview_is_not_an_absence(world, overview):
    world["overview"] = overview
    out = answer()
    assert out["unavailable"] == ["season stats"]
    assert out["season_stats"] is None and out["last_game"]["played"] is None
    assert "no appearance" not in out["summary"] and "did not play" not in out["summary"]
    assert "Could not read: season stats." in out["summary"]


def test_a_log_without_event_details_does_not_break(world):
    # A newer match than the club's (a national team's), and no dates or opponents for any row.
    world["overview"]["gameLog"]["statistics"][0]["events"].insert(0, {"eventId": "9", "stats": ["Started", "1", "0"]})
    world["overview"]["gameLog"].pop("events")
    out = answer()
    assert out.get("error") is None
    assert out["last_game"]["played"] is True
    assert out["last_played"]["event_id"] == "9"
    assert "last played" not in out["summary"]


def test_a_log_row_without_numbers_invents_none(world):
    world["overview"]["gameLog"]["statistics"][0]["events"][0]["stats"] = []
    out = answer()
    assert out["last_game"]["played"] is True
    assert "Erling Haaland played in it." in out["summary"]
    assert "substitute" not in out["summary"] and "0 goals, 0 assists" not in out["summary"]


# --- 2. totals ------------------------------------------------------------------------


def test_league_totals_that_fail_give_no_all_competitions_sum(world):
    # Son (149945, LAFC): the MLS read failed and the answer said "2 goals and 7 assists in all competitions".
    world["core:eng.1"] = DOWN
    out = answer()
    assert out["unavailable"] == ["league totals"]
    assert out["season_stats"]["for_team"] is None
    assert "all competitions" not in out["summary"]
    assert "Could not read: league totals." in out["summary"]


def test_league_totals_that_disagree_on_assists_give_no_sum(world):
    world["core:eng.1"] = _core(16, 15, 3)
    out = answer()
    assert out["season_stats"]["for_team"] is None
    assert "all competitions" not in out["summary"]


def test_after_a_transfer_the_new_league_is_read(world):
    madrid = {"id": "86", "displayName": "Real Madrid", "shortDisplayName": "Real Madrid", "abbreviation": "RMA"}
    world["page:253989"] = _page("253989", "Erling Haaland", madrid, "esp.1", "Spanish LALIGA")
    world["overview"] = _overview(
        [
            _split("2026-27 Italian Serie A", "ita.1", "103", 9, 4, 1),
            _split("2026-27 LALIGA", "esp.1", "86", 5, 3, 2),
        ]
    )
    world["core:ita.1"] = _core(9, 4, 1)
    world["core:esp.1"] = _core(5, 3, 2)
    world["schedule"] = _schedule(madrid)
    world["fixtures"] = _schedule(madrid)
    out = answer()
    assert out["season_stats"]["league"]["appearances"] == 5
    assert "3 goals and 2 assists in 5 Spanish LALIGA appearances" in out["summary"]
    assert "9 " not in out["summary"]


GOTHAM = {"id": "15364", "displayName": "Gotham FC", "shortDisplayName": "Gotham", "abbreviation": "NJY"}
FLASH = {"id": "21391", "displayName": "Western New York Flash", "shortDisplayName": "WNY Flash", "abbreviation": "WNY"}
AUSTRALIA = {"id": "2751", "displayName": "Australia", "shortDisplayName": "Australia", "abbreviation": "AUS"}


def _kerr(world, search_team=GOTHAM, nwsl_team="15364", search_league="usa.nwsl"):
    # As ESPN sent it in December 2026: the search and the NWSL season say Gotham FC, the page
    # still says Western New York Flash.
    world["search"] = _search(("158683", "Sam Kerr", search_team, search_league))
    world["page:158683"] = _page("158683", "Sam Kerr", FLASH, "usa.nwsl", "NWSL")
    world["overview"] = _overview(
        [
            _split("2026 Women's International Friendly", "fifa.friendly.w", "2751", 7, 3, 2),
            _split("2026 AFC Women's Asian Cup", "afc.w.asian.cup", "2751", 6, 4, 1),
            _split("2026 NWSL", "usa.nwsl", nwsl_team, 14, 4, 4),
        ]
    )
    world["core:usa.nwsl"] = _core(16, 4, 4)
    world["schedule"] = _schedule(
        FLASH, _event("401800001", "2026-12-19T15:00Z", FLASH, CLUB, league=("usa.nwsl", "NWSL"))
    )
    world["fixtures"] = _schedule(FLASH)


def test_when_espns_pages_disagree_on_her_club_neither_is_told(world):
    _kerr(world)
    out = answer("Sam Kerr")
    assert out["team"] is None
    assert out["club_conflict"] == {
        "player_page": {"id": "21391", "name": "Western New York Flash"},
        "season_stats": {"id": "15364", "name": "Gotham FC"},
    }
    assert out["summary"].startswith(
        "ESPN's pages disagree on Sam Kerr's club: the player page names Western New York Flash,"
        " but this season's NWSL numbers are for Gotham FC. Check which is current."
        " Sam Kerr has 4 goals and 4 assists in all competitions for Gotham FC this season,"
        " including 4 goals and 4 assists in 16 NWSL appearances."
    )
    assert "plays for" not in out["summary"]
    # The page's club's matches are not told as hers.
    assert out["last_game"] is None and out["next_game"] is None
    assert out["unavailable"] == []


def test_a_disagreement_with_an_unnamed_page_club_names_its_espn_id(world):
    _kerr(world)
    world["page:158683"]["athlete"]["team"] = {"id": "21391"}
    out = answer("Sam Kerr")
    assert out["club_conflict"]["player_page"] == {"id": "21391", "name": ""}
    assert "the player page names ESPN team 21391, but" in out["summary"]


def test_a_page_without_a_club_is_not_a_disagreement(world):
    _kerr(world)
    del world["page:158683"]["athlete"]["team"]
    out = answer("Sam Kerr")
    assert out["club_conflict"] is None
    assert out["summary"].startswith("ESPN lists no current club for Sam Kerr.")


def test_a_season_split_alone_does_not_dispute_the_page(world):
    # ESPN can carry an old team id on a split while the search and the page agree (Son, LAFC).
    _kerr(world, search_team=FLASH)
    out = answer("Sam Kerr")
    assert out["club_conflict"] is None
    assert out["summary"].startswith("Sam Kerr plays for Western New York Flash (NWSL).")


def test_a_third_club_in_the_search_is_not_a_disagreement(world):
    # Only a search naming the season's club disputes the page.
    _kerr(world, search_team=AUSTRALIA)
    out = answer("Sam Kerr")
    assert out["club_conflict"] is None
    assert out["summary"].startswith("Sam Kerr plays for Western New York Flash (NWSL).")


def test_the_unused_clubs_failed_schedule_is_not_named(world):
    # As on ESPN for Sam Kerr: the page's club has no schedule to read. It is not her answer's.
    _kerr(world)
    world["schedule"] = world["fixtures"] = DOWN
    out = answer("Sam Kerr")
    assert out["club_conflict"] is not None
    assert out["unavailable"] == [] and "Could not read" not in out["summary"]


def test_a_national_team_in_the_search_is_not_a_disagreement(world):
    # Alex Morgan: the search names the national team, the page has the club, no league season.
    _kerr(world, search_team=AUSTRALIA)
    world["overview"] = _overview([_split("2026 Women's International Friendly", "fifa.friendly.w", "2751", 7, 3, 2)])
    out = answer("Sam Kerr")
    assert out["club_conflict"] is None
    assert out["summary"].startswith("Sam Kerr plays for Western New York Flash (NWSL).")


def test_a_move_within_the_league_keeps_the_pages_club(world):
    # Two splits in the same league: the page's club is one of them, so the page stands.
    _kerr(world)
    world["overview"]["statistics"]["splits"].append(_split("2026 NWSL", "usa.nwsl", "21391", 2, 0, 0))
    out = answer("Sam Kerr")
    assert out["club_conflict"] is None
    assert out["team"]["name"] == "Western New York Flash"


def test_a_disagreement_keeps_a_failed_league_total_named(world):
    _kerr(world)
    world["core:usa.nwsl"] = DOWN
    out = answer("Sam Kerr")
    assert out["club_conflict"] is not None
    assert out["unavailable"] == ["league totals"]
    assert "Could not read: league totals." in out["summary"]


ALL_STARS = {"id": "9817", "displayName": "MLS All-Stars", "shortDisplayName": "MLS All-Stars", "abbreviation": "MLS"}
VANCOUVER = {"id": "9727", "displayName": "Vancouver Whitecaps", "shortDisplayName": "Vancouver", "abbreviation": "VAN"}


def test_without_the_season_a_search_naming_another_club_leaves_the_club_unsaid(world):
    # As on ESPN in December 2026 with the player overview down: Thomas Müller's page says
    # MLS All-Stars, the search says Vancouver Whitecaps, and nothing can settle it.
    world["search"] = _search(("123465", "Thomas Müller", VANCOUVER, "usa.1"))
    world["page:123465"] = _page("123465", "Thomas Müller", ALL_STARS, "usa.1", "MLS")
    world["overview"] = DOWN
    world["schedule"] = _schedule(ALL_STARS, _event("401864004", "2026-07-30T00:00Z", ALL_STARS, HULL))
    world["fixtures"] = _schedule(ALL_STARS)
    out = answer("Thomas Müller")
    assert out["team"] is None and out["club_conflict"] is None
    assert out["club_unconfirmed"] == {
        "player_page": {"id": "9817", "name": "MLS All-Stars"},
        "search": {"id": "9727", "name": "Vancouver Whitecaps"},
    }
    assert out["summary"].startswith(
        "ESPN's player page names MLS All-Stars as Thomas Müller's club, but its search names"
        " Vancouver Whitecaps, and this season's numbers that would settle it could not be read."
    )
    assert "plays for" not in out["summary"] and out["last_game"] is None
    assert out["unavailable"] == ["season stats"]


def test_without_the_season_her_page_and_search_disagreeing_leave_the_club_unsaid(world):
    _kerr(world)
    world["overview"] = DOWN
    out = answer("Sam Kerr")
    assert out["team"] is None and out["club_conflict"] is None
    assert out["club_unconfirmed"]["search"] == {"id": "15364", "name": "Gotham FC"}
    assert "plays for" not in out["summary"]
    assert out["unavailable"] == ["season stats"]


def test_without_the_season_a_national_team_in_the_search_keeps_the_page(world):
    # Alex Morgan: the search names the national team, in another league than the page's club.
    _kerr(world, search_team=AUSTRALIA, search_league="fifa.friendly.w")
    world["overview"] = DOWN
    out = answer("Sam Kerr")
    assert out["club_unconfirmed"] is None and out["club_conflict"] is None
    assert out["summary"].startswith("Sam Kerr plays for Western New York Flash (NWSL).")
    assert out["unavailable"] == ["season stats"]


def test_without_the_season_a_search_naming_the_pages_club_keeps_it(world):
    _kerr(world, search_team=FLASH)
    world["overview"] = DOWN
    out = answer("Sam Kerr")
    assert out["club_unconfirmed"] is None
    assert out["summary"].startswith("Sam Kerr plays for Western New York Flash (NWSL).")


def test_without_the_season_a_page_without_a_club_is_not_unconfirmed(world):
    _kerr(world)
    world["overview"] = DOWN
    del world["page:158683"]["athlete"]["team"]
    out = answer("Sam Kerr")
    assert out["club_unconfirmed"] is None
    assert out["summary"].startswith("ESPN lists no current club for Sam Kerr.")


def test_without_the_season_an_unnamed_page_club_names_its_espn_id(world):
    _kerr(world)
    world["overview"] = DOWN
    world["page:158683"]["athlete"]["team"] = {"id": "21391"}
    out = answer("Sam Kerr")
    assert out["summary"].startswith("ESPN's player page names ESPN team 21391 as Sam Kerr's club")


ARSENAL = {"id": "359", "displayName": "Arsenal", "shortDisplayName": "Arsenal", "abbreviation": "ARS"}


@pytest.mark.parametrize("fpl", ["listed", "down"])
def test_a_premier_league_disagreement_tells_no_injury_and_names_no_unused_failure(world, fpl):
    world["search"] = _search(("253989", "Erling Haaland", ARSENAL, "eng.1"))
    world["overview"] = _overview([_split("2026-27 English Premier League", "eng.1", "359", 16, 15, 0)], LOG)
    world["fixtures"] = DOWN
    if fpl == "down":
        world["fpl"] = DOWN
    else:
        world["fpl"] = _fantasy(("Erling", "Haaland", "Haaland", 13, "i", "Knee injury"))
    out = answer()
    assert out["club_conflict"]["season_stats"] == {"id": "359", "name": "Arsenal"}
    assert out["injury"] is None and out["injury_checked"] is False
    assert "Knee" not in out["summary"]
    assert out["unavailable"] == []
    assert out["next_game"] is None


@pytest.mark.parametrize(
    "league,name", [("eng.w.1", "English Women's Super League"), ("usa.nwsl", "NWSL")], ids=["wsl", "nwsl"]
)
def test_womens_leagues_have_their_own_totals(world, league, name):
    club = {
        "id": "21422",
        "displayName": "London City Lionesses",
        "shortDisplayName": "London City",
        "abbreviation": "LCL",
    }
    world["page:253989"] = _page("253989", "Erling Haaland", club, league, name)
    world["overview"] = _overview([_split("2026-27 WSL", league, "21422", 13, 6, 1)])
    world[f"core:{league}"] = _core(13, 6, 1)
    world["schedule"] = _schedule(club)
    world["fixtures"] = _schedule(club)
    out = answer()
    assert out["unavailable"] == []
    assert f"including 6 goals and 1 assist in 13 {name} appearances" in out["summary"]
    # Her own league is the one the season read picks, not the men's league she has no season in.
    season = _connector.get_player_season_stats({"params": {"player_id": "253989"}})
    assert season["league"] == league and season["league_totals"]["stats"]["appearances"] == 13
    assert [u for u in world.calls if "/statistics" in u] == [
        f"https://sports.core.api.espn.com/v2/sports/soccer/leagues/{league}/seasons/2026/types/1/athletes/253989/statistics"
    ]


def test_missing_fixtures_keep_the_last_match_and_say_so(world):
    world["fixtures"] = DOWN
    out = answer()
    assert out["unavailable"] == ["team fixtures"]
    assert out["last_game"]["event_id"] == "401879199" and out["next_game"] is None
    assert "Last match: Sat, Dec 19" in out["summary"]
    assert "No match today" not in out["summary"]
    assert "Could not read: team fixtures." in out["summary"]


def test_a_failed_player_page_is_not_no_club(world):
    world["page:253989"] = DOWN
    out = answer()
    assert "player page" in out["unavailable"]
    assert out["team"] is None
    assert "ESPN lists no current club" not in out["summary"]
    assert "Erling Haaland's current club could not be read." in out["summary"]


# --- 3. the fantasy game's injury list ------------------------------------------------


SPURS = {"id": "367", "displayName": "Tottenham Hotspur", "shortDisplayName": "Spurs", "abbreviation": "TOT"}
FPL_TEAMS = ({"id": 7, "name": "Crystal Palace", "short_name": "CRY"}, {"id": 18, "name": "Spurs", "short_name": "TOT"})


def _spurs_sarr(world, *fpl_players):
    # ESPN goes by the one name, which the fantasy game also gives Crystal Palace's Ismaïla Sarr.
    world["search"] = _search(("700001", "Sarr", SPURS))
    world["page:700001"] = _page("700001", "Sarr", SPURS)
    world["overview"] = _overview([_split("2026-27 English Premier League", "eng.1", "367", 10, 1, 1)])
    world["core:eng.1"] = _core(10, 1, 1)
    world["schedule"] = _schedule(SPURS)
    world["fixtures"] = _schedule(SPURS)
    world["fpl"] = _fantasy(*fpl_players, teams=FPL_TEAMS)


def test_another_clubs_namesake_is_not_his_injury(world):
    _spurs_sarr(world, ("Ismaïla", "Sarr", "Sarr", 7, "i", "Knee injury"))
    out = answer("Sarr")
    assert out["injury"] is None and out["injury_checked"] is False
    assert "Knee injury" not in out["summary"]
    assert "No injury list was found for Sarr" in out["summary"]


def test_his_own_clubs_listing_is_found(world):
    _spurs_sarr(
        world, ("Ismaïla", "Sarr", "Sarr", 7, "i", "Knee injury"), ("Pape Matar", "Sarr", "Sarr", 18, "d", "Ankle")
    )
    out = answer("Sarr")
    assert out["injury"]["status"] == "doubtful"
    assert "Injury listing (Fantasy Premier League): doubtful. Ankle." in out["summary"]


def test_two_of_his_clubs_players_fitting_is_not_checked(world):
    _spurs_sarr(world, ("Pape Matar", "Sarr", "Sarr", 18, "a", ""), ("Pape", "Sarr", "Sarr", 18, "i", "Knee"))
    out = answer("Sarr")
    assert out["injury_checked"] is False and out["injury"] is None


@pytest.mark.parametrize("status", [None, "x"], ids=["null", "unknown"])
def test_an_unreadable_status_is_not_no_injury(world, status):
    world["fpl"] = _fantasy(("Erling", "Haaland", "Haaland", 13, status, "Hamstring"))
    out = answer()
    assert out["unavailable"] == ["injury list"]
    assert out["injury_checked"] is False
    assert "lists no injury" not in out["summary"]
    # The list is read again next time rather than kept for 15 minutes.
    world["fpl"] = _fantasy(("Erling", "Haaland", "Haaland", 13, "i", "Hamstring"))
    _espn_base._cache.clear()
    assert answer()["injury"]["status"] == "injured"


def test_available_with_a_note_tells_the_note(world):
    world["fpl"] = _fantasy(("Erling", "Haaland", "Haaland", 13, "a", "Suspended until 2 Jan"))
    out = answer()
    assert out["injury"]["news"] == "Suspended until 2 Jan"
    assert "lists no injury" not in out["summary"]
    assert (
        "Fantasy Premier League lists Erling Haaland as available, with this note: Suspended until 2 Jan."
        in (out["summary"])
    )


def test_a_suspension_is_told(world):
    world["fpl"] = _fantasy(("Erling", "Haaland", "Haaland", 13, "s", "Suspended until 30 Dec"))
    out = answer()
    assert out["injury"]["status"] == "suspended"
    assert "Injury listing (Fantasy Premier League): suspended. Suspended until 30 Dec." in out["summary"]


def test_an_injury_without_news_has_no_empty_sentence(world):
    world["fpl"] = _fantasy(("Erling", "Haaland", "Haaland", 13, "i", ""))
    out = answer()
    assert out["summary"].endswith("Injury listing (Fantasy Premier League): injured.")


def test_missing_fields_in_the_list_do_not_break(world):
    rows = [{"web_name": "Haaland", "team": 13}, {"first_name": "Erling", "second_name": "Haaland", "team": 13}]
    world["fpl"] = {"teams": [{"id": 13, "name": "Man City"}], "elements": rows}
    out = answer()
    assert out.get("error") is None
    assert out["unavailable"] == ["injury list"]


def test_news_that_is_not_text_is_unreadable(world):
    world["fpl"] = _fantasy(("Erling", "Haaland", "Haaland", 13, "i", 5))
    out = answer()
    assert out["unavailable"] == ["injury list"] and out["injury"] is None


def test_a_failed_list_is_named(world):
    world["fpl"] = DOWN
    out = answer()
    assert out["unavailable"] == ["injury list"]
    assert "Could not read: injury list." in out["summary"]
    assert "lists no injury" not in out["summary"]


# --- 4. which player ------------------------------------------------------------------


def test_another_players_page_is_not_mixed_in(world):
    world["page:253989"] = _page("999", "Someone Else", HULL)
    out = answer()
    assert "player page" in out["unavailable"]
    assert out["team"] is None and out["player"]["name"] == "Erling Haaland"
    assert "Someone Else" not in out["summary"] and "plays for" not in out["summary"]


def test_an_unrelated_sole_result_is_not_the_player(world):
    out = answer("Zzyzx Qwerty")
    assert out["error"] is True and "no soccer player named 'Zzyzx Qwerty'" in out["message"]


def test_namesakes_with_the_exact_name_are_told(world):
    santos = {"id": "2674", "displayName": "Santos"}
    world["search"] = _search(("253989", "João Pedro", CLUB), ("300001", "João Pedro", santos))
    world["page:253989"] = _page("253989", "João Pedro", CLUB)
    world["fpl"] = _fantasy(("João Pedro", "Junqueira de Jesus", "João Pedro", 13, "a", ""))
    out = answer("João Pedro")
    assert "ESPN also has João Pedro (Santos), if that is who is meant." in out["summary"]


@pytest.mark.parametrize("reply", [{}, {"items": "x"}, [], {"items": None}], ids=["empty", "text", "array", "null"])
def test_a_malformed_search_is_unreadable_and_not_kept(world, reply):
    healthy = world["search"]
    world["search"] = reply
    out = answer()
    assert out["error"] is True and "could not be read" in out["message"]
    world["search"] = healthy
    assert answer()["player"]["player_id"] == "253989"


def test_a_failed_search_is_an_error_not_a_raise(world):
    world["search"] = DOWN
    out = _player_status.get_player_status({"params": {"player_name": "Erling Haaland"}})
    assert out["error"] is True and out.get("status_code") == 503
    assert answer()["error"] is True


def test_a_malformed_page_is_not_kept(world):
    world["page:253989"] = {}
    assert "player page" in answer()["unavailable"]
    world["page:253989"] = _healthy()["page:253989"]
    _connector._cache.clear()
    assert answer()["unavailable"] == []


def test_a_player_page_is_kept_ten_minutes(world):
    answer()
    (key,) = [k for k in _espn_base._cache if k.endswith("/athletes/253989")]
    assert 590 < _espn_base._cache[key][1] - time.monotonic() <= 600


# --- 5. match states ------------------------------------------------------------------


def test_a_suspended_match_is_not_playing_now(world):
    world["fixtures"] = _schedule(
        CLUB, _event("401879210", "2026-12-22T15:00Z", NEWCASTLE, CLUB, "STATUS_SUSPENDED", (1, 0))
    )
    out = answer()
    assert "Playing now" not in out["summary"]
    assert "ESPN lists it as suspended, at 0-1." in out["summary"]


def test_a_live_match_is_playing_now(world):
    world["fixtures"] = _schedule(
        CLUB, _event("401879210", "2026-12-22T15:00Z", NEWCASTLE, CLUB, "STATUS_SECOND_HALF", (1, 0))
    )
    assert "Playing now: away against Newcastle United, 0-1 (Premier League)." in answer()["summary"]


def test_an_overview_that_is_not_an_object_is_an_error(world):
    world["overview"] = []
    out = _connector.get_player_season_stats({"params": {"player_id": "253989"}})
    assert out == {"error": True, "message": "ESPN returned an unreadable player overview"}


def test_nothing_raises_out_of_the_lookup(world, monkeypatch):
    def broken(*args):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(_player_status, "_played_rows", broken)
    out = _player_status.get_player_status({"params": {"player_name": "Erling Haaland"}})
    assert out == {"error": True, "message": "ESPN's pages for 'Erling Haaland' could not be read together; try again."}


def test_a_final_without_a_score_does_not_break():
    match = {"score": "None-0"}
    assert _player_status._result(match) == "score not listed"


# --- 6. the second site's rate limit ---------------------------------------------------


def test_a_failed_second_site_read_never_waits(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr(_connector, "_tm_rate_limiter", _connector._RateLimiter(max_tokens=2, refill_rate=2.0 / 60.0))
    waits = []
    monkeypatch.setattr(_connector.time, "sleep", waits.append)

    def urlopen(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 503, "Service Unavailable", {}, io.BytesIO(b""))

    monkeypatch.setattr(_connector.urllib.request, "urlopen", urlopen)
    assert [_connector._tm_search_players(name) for name in ("a", "b", "c")] == [[], [], []]
    assert waits == []


# --- 7. one deadline for the whole lookup ----------------------------------------------


def test_a_stalled_source_is_named_and_the_answer_comes_in_time(world, monkeypatch):
    monkeypatch.setattr(_player_status, "_LOOKUP_SECONDS", 0.5)
    release = threading.Event()

    def stall(url):
        release.wait(5)
        return _healthy()["schedule"]

    world["schedule"] = stall
    started = time.monotonic()
    try:
        out = answer()
    finally:
        release.set()
    assert time.monotonic() - started < 2
    assert "team schedule" in out["unavailable"]
    assert "did not answer in time" in out["summary"] and "team schedule" in out["summary"]
    assert "No match today" not in out["summary"]


def test_a_club_the_game_spells_otherwise_is_found_by_its_code(world):
    forest = {
        "id": "393",
        "displayName": "Nottingham Forest",
        "shortDisplayName": "Nottm Forest",
        "abbreviation": "NFO",
    }
    world["page:253989"] = _page("253989", "Erling Haaland", forest)
    world["overview"] = _overview([_split("2026-27 English Premier League", "eng.1", "393", 16, 15, 0)])
    world["schedule"] = _schedule(forest)
    world["fixtures"] = _schedule(forest)
    world["fpl"] = _fantasy(
        ("Erling", "Haaland", "Haaland", 16, "i", "Knee"),
        teams=({"id": 16, "name": "Nott'm Forest", "short_name": "NFO"},),
    )
    assert answer()["injury"]["status"] == "injured"


def test_inside_the_deadline_a_failed_read_is_not_tried_again(monkeypatch):
    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    waits, timeouts = [], []
    monkeypatch.setattr(_connector.time, "sleep", waits.append)

    def urlopen(request, timeout=None):
        timeouts.append(timeout)
        raise urllib.error.HTTPError(request.full_url, 503, "Service Unavailable", {}, io.BytesIO(b""))

    monkeypatch.setattr(_connector.urllib.request, "urlopen", urlopen)
    url = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/teams/382/schedule"
    raw, err = _espn_base.espn_with_deadline(time.monotonic() + 3, _connector._live_http_fetch, url)
    assert raw is None and err["status_code"] == 503
    assert waits == [] and len(timeouts) == 1 and timeouts[0] <= 3


def test_inside_the_deadline_a_rate_limit_wait_past_it_stops(monkeypatch):
    limiter = _connector._RateLimiter(max_tokens=1, refill_rate=0.1)
    limiter.acquire()
    monkeypatch.setattr(_connector.time, "sleep", lambda s: pytest.fail(f"waited {s:.0f} seconds"))
    with pytest.raises(TimeoutError):
        _espn_base.espn_with_deadline(time.monotonic() + 1, limiter.acquire)


def test_every_read_carries_the_deadline(world, monkeypatch):
    seen = []
    fetch = _connector._http_fetch

    def watched(url, **kwargs):
        seen.append(_espn_base._request_deadline.get())
        return fetch(url, **kwargs)

    monkeypatch.setattr(_espn_base, "_http_fetch", watched)
    monkeypatch.setattr("sports_skills._espn_player._http_fetch", watched)
    monkeypatch.setattr(_connector, "_http_fetch", watched)
    assert answer()["unavailable"] == []
    assert len(seen) == 8 and None not in seen
