"""get_player_status: a player's current team, injury listing, latest game and next game.

A player's team changes with every trade, so an agent that answers "how did he
play tonight?" from memory reads the wrong box score. One call names the team.
"""

import datetime
import json
from pathlib import Path

import pytest

from sports_skills import _espn_base, _espn_player, mlb, nba, nfl, nhl, wnba
from sports_skills.nba import _injury_report

NOW = datetime.datetime(2026, 12, 22, 5, 0, tzinfo=datetime.timezone.utc)  # Dec 21, 9 PM in Los Angeles

KC = {"id": "12", "name": "Kansas City Chiefs", "abbreviation": "KC"}
NE = {"id": "17", "name": "New England Patriots", "abbreviation": "NE"}
SF = {"id": "25", "name": "San Francisco 49ers", "abbreviation": "SF"}


def _found(pid, name, team, active=True):
    return {
        "id": pid,
        "type": "player",
        "displayName": name,
        "isActive": active,
        "teamRelationships": [
            {"core": {"id": team["id"], "displayName": team["name"], "abbreviation": team["abbreviation"]}}
        ]
        if team
        else [],
    }


def _event(eid, away, home, start, status, detail, score=("0", "0")):
    return {
        "id": eid,
        "start_time": start,
        "status": status,
        "status_detail": detail,
        "competitors": [
            {"team": home, "home_away": "home", "score": score[1]},
            {"team": away, "home_away": "away", "score": score[0]},
        ],
    }


LAST = _event("401", NE, KC, "2026-12-22T01:15Z", "closed", "Final", ("23", "20"))
NEXT = _event("402", SF, KC, "2026-12-27T21:25Z", "not_started", "12/27 - 4:25 PM EST")
SEASON = {
    "statistics": {
        "displayName": "2026 Passing",
        "labels": ["CMP", "YDS", "CAR", "YDS"],
        "names": ["completions", "passingYards", "rushingAttempts", "rushingYards"],
        "splits": [
            {"displayName": "Regular Season", "stats": ["302", "3,550", "40", "171"]},
            {"displayName": "Projected", "stats": ["366", "4,310", "48", "207"]},
            {"displayName": "Last 5 Games", "stats": ["103", "1,165", "15", "71"]},
            {"displayName": "Career", "stats": ["3395", "39,489", "536", "2,836"]},
        ],
    }
}
LINE = {
    "game_id": "401",
    "game_date": "2026-12-22T01:15:00.000+00:00",
    "season_type": "regular",
    "stats": {"passingYards": "109"},
}


def _teams(*rows):
    """ESPN's team list: (id, location, name, abbreviation)."""
    teams = [
        {"team": {"id": tid, "location": where, "name": nick, "displayName": f"{where} {nick}",
                  "shortDisplayName": nick, "abbreviation": code}}
        for tid, where, nick, code in rows
    ]
    return {"sports": [{"leagues": [{"teams": teams}]}]}


NFL_TEAMS = _teams(("12", "Kansas City", "Chiefs", "KC"), ("17", "New England", "Patriots", "NE"),
                   ("25", "San Francisco", "49ers", "SF"))


def _league_pages(teams, injuries, read=None):
    """A stand-in for ``espn_request`` that serves the team list and the injury report."""
    def request(path, resource, params=None, *args, **kwargs):
        if read is not None:
            read.append(resource)
        return teams if resource == "teams" else injuries
    return request


@pytest.fixture
def ask(monkeypatch):
    def run(
        players,
        log=LINE,
        last=LAST,
        nxt=NEXT,
        injuries=None,
        name="Patrick Mahomes",
        timezone="America/Los_Angeles",
        season=SEASON,
        box=None,
        sport="football/nfl",
        league=None,
    ):
        monkeypatch.setattr(_espn_player, "_now", lambda: NOW)
        monkeypatch.setattr(_espn_player, "_cache_get", lambda key: None)
        monkeypatch.setattr(_espn_player, "_cache_set", lambda *a, **k: None)

        def game_log(path, params):
            assert params["sort_by"] == "game_date" and params["limit"] == 1
            return log if log and log.get("error") else {"games": [log] if log else [], "season_label": "2026-27"}

        monkeypatch.setattr(_espn_player, "player_game_log", game_log)
        monkeypatch.setattr(_espn_player, "espn_summary", lambda path, event_id: box and box.get(event_id))
        schedule = {"error": True, "message": "down"} if last == "down" else {"last_game": last, "next_game": nxt}
        page = {"athlete": {"id": "3139477", "injuries": injuries}}

        def fetch(url, **kwargs):
            if "/search?" in url:
                return json.dumps({"items": players}).encode(), None
            assert f"/sports/{sport}/athletes/" in url
            if url.endswith("/overview"):
                return (
                    (None, {"error": True, "message": "down"})
                    if season == "down"
                    else (json.dumps(season).encode(), None)
                )
            if injuries == "down":
                return None, {"error": True, "message": "down"}
            return json.dumps(page).encode(), None

        monkeypatch.setattr(_espn_player, "_http_fetch", fetch)
        monkeypatch.setattr(_espn_player, "espn_request", league or _league_pages(NFL_TEAMS, INJURY_REPORT))
        return _espn_player.espn_player_status(
            sport,
            {"player_name": name, "timezone": timezone},
            lambda request: schedule,
        )

    return run


MAHOMES = _found("3139477", "Patrick Mahomes", KC)


def _box(detail, scores, *tables, state="in"):
    """ESPN's game summary: tables are (name, stat keys, {athlete id: their numbers})."""
    return {
        "header": {
            "competitions": [
                {
                    "status": {"type": {"shortDetail": detail, "state": state}},
                    "competitors": [{"id": team, "score": score} for team, score in scores.items()],
                }
            ]
        },
        "boxscore": {
            "players": [
                {
                    "statistics": [
                        {
                            "name": name,
                            "keys": keys,
                            "athletes": [
                                {"athlete": {"id": pid}, "didNotPlay": not line, "stats": line}
                                for pid, line in lines.items()
                            ],
                        }
                        for name, keys, lines in tables
                    ]
                }
            ]
        },
    }


PASSING = ("passing", ["completions/passingAttempts", "passingYards"], {"3139477": ["9/14", "101"]})
RUSHING = ("rushing", ["rushingAttempts", "rushingYards"], {"3139477": ["2", "11"], "99": ["8", "40"]})
#: What ESPN's team schedule sends for an NBA game in progress: no score.
UNSCORED = _event("402", SF, KC, "2026-12-22T04:25Z", "live", "3:10 - 2nd", (None, None))


def test_names_the_current_team_and_both_games_in_the_callers_day(ask):
    out = ask([MAHOMES])
    assert out["player"] == {"player_id": "3139477", "name": "Patrick Mahomes", "active": True}
    assert out["team"] == KC
    last, nxt = out["last_game"], out["next_game"]
    assert (last["event_id"], last["day"], last["local_start"]) == ("401", "today", "Mon, Dec 21, 5:15 PM PST")
    assert (last["opponent"], last["home_away"], last["result"], last["score"]) == (NE["name"], "home", "L", "20-23")
    assert last["played"] is True and last["stats"] == {"passingYards": "109"}
    assert (nxt["event_id"], nxt["day"], nxt["local_start"]) == ("402", None, "Sun, Dec 27, 1:25 PM PST")
    assert out["injury"] is None and out["unavailable"] == []
    assert out["summary"] == (
        "Patrick Mahomes plays for the Kansas City Chiefs. Last game: today, Mon, Dec 21, 5:15 PM PST, home against the"
        " New England Patriots, lost 20-23; Patrick Mahomes played in it. Next game: Sun, Dec 27, 1:25 PM PST, home"
        " against the San Francisco 49ers. ESPN lists no injury. Teams confirm lineups on game day."
    )


def test_carries_the_season_and_career_numbers(ask):
    # "Cooper Flagg points per game" took a second lookup, and a web search when only this one was at hand.
    assert ask([MAHOMES])["season_stats"] == {
        "season": "2026",
        "regular_season": {
            "completions": "302",
            "passingYards": "3,550",
            "rushingAttempts": "40",
            "rushingYards": "171",
        },
        "last_5_games": {"completions": "103", "passingYards": "1,165", "rushingAttempts": "15", "rushingYards": "71"},
        "career": {"completions": "3395", "passingYards": "39,489", "rushingAttempts": "536", "rushingYards": "2,836"},
    }


def test_a_season_line_without_a_year_takes_it_from_the_game_log(ask):
    # Basketball's line is headed "Stats"; in the off-season it is still last season's.
    unnamed = {"statistics": {**SEASON["statistics"], "displayName": "Stats"}}
    assert ask([MAHOMES], season=unnamed)["season_stats"]["season"] == "2026-27"
    assert ask([MAHOMES], season=unnamed, log={"error": True, "message": "down"})["season_stats"]["season"] is None


@pytest.mark.parametrize("split, log", [("Career", None), ("Career", LINE), ("Regular Season", None)])
def test_inferred_year_requires_both_a_season_split_and_games(ask, split, log):
    stats = {"displayName": "Stats", "names": ["GP"], "splits": [{"displayName": split, "stats": ["10"]}]}
    out = ask([MAHOMES], season={"statistics": stats}, log=log)
    assert out["season_stats"] == {"season": None, split.lower().replace(" ", "_"): {"GP": "10"}}


def test_preseason_cannot_date_carried_stats_but_postseason_can_date_a_playoff_split(ask):
    stats = {"displayName": "Stats", "names": ["GP"], "splits": [{"displayName": "Regular Season", "stats": ["68"]}]}
    out = ask([MAHOMES], season={"statistics": stats}, log={**LINE, "season_type": "preseason"})
    assert out["season_stats"]["season"] is None
    assert (
        ask([MAHOMES], season={"statistics": stats}, log={**LINE, "season_type": ""})["season_stats"]["season"] is None
    )
    stats["splits"][0]["displayName"] = "Postseason"
    out = ask([MAHOMES], season={"statistics": stats}, log={**LINE, "season_type": "postseason"})
    assert out["season_stats"]["season"] == "2026-27"


def test_a_dated_heading_does_not_turn_career_totals_into_season_stats(ask):
    stats = {**SEASON["statistics"], "splits": SEASON["statistics"]["splits"][-1:]}
    assert ask([MAHOMES], season={"statistics": stats})["season_stats"]["season"] is None
    assert ask([MAHOMES], log=None)["season_stats"]["season"] == "2026"


@pytest.mark.parametrize(
    "league, pid, season",
    [
        pytest.param(wnba, "2999101", "2025", id="wnba-single-year"),
        pytest.param(nba, "4869342", "2024-25", id="nba-play-in"),
    ],
)
def test_season_from_game_log(monkeypatch, league, pid, season):
    fixture = f"{league.__name__.split('.')[-1]}_{pid}_2025.json"

    def fetch(url, **kwargs):
        if "/gamelog" in url:
            return (Path(__file__).parent / "fixtures/espn_gamelog" / fixture).read_bytes(), None
        if "/search?" in url:
            data = {"items": [_found(pid, "Test Player", None)]}
        elif url.endswith("/overview"):
            data = {"statistics": {**SEASON["statistics"], "displayName": "Stats"}}
        else:
            data = {}
        return json.dumps(data).encode(), None

    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    monkeypatch.setattr(_espn_player, "_http_fetch", fetch)
    out = league.get_player_status(player_name="Test Player")["data"]
    assert str(out["season_stats"]["season"]) == season


def test_no_season_line_is_not_an_error_and_an_unread_one_is_named(ask):
    out = ask([MAHOMES], season={})
    assert out["season_stats"] is None and out["unavailable"] == []
    assert ask([MAHOMES], season="down")["unavailable"] == ["season stats"]


def test_a_day_without_a_game_is_said_outright(ask):
    yesterday = _event("400", KC, NE, "2026-12-21T01:15Z", "closed", "Final", ("20", "23"))
    assert "No game today (Mon, Dec 21)." in ask([MAHOMES], last=yesterday)["summary"]
    assert "No game today" not in ask([MAHOMES])["summary"]
    # A game that started before midnight and is still on is not a day without a game.
    live = _event("402", SF, KC, "2026-12-21T07:30Z", "live", "3:10 - 4th", ("7", "10"))
    assert "No game today" not in ask([MAHOMES], last=yesterday, nxt=live)["summary"]
    assert "No game today" not in ask([MAHOMES], last="down")["summary"]


def test_the_day_follows_the_callers_zone(ask):
    last = ask([MAHOMES], timezone="America/Sao_Paulo")["last_game"]
    assert (last["day"], last["local_start"]) == ("yesterday", "Mon, Dec 21, 10:15 PM -03")


def test_a_team_game_without_the_player_is_not_called_the_players_game(ask):
    earlier = {**LINE, "game_id": "390", "game_date": "2026-12-13T18:00:00.000+00:00"}
    out = ask([MAHOMES], log=earlier)
    assert out["last_game"]["played"] is False and out["last_game"]["stats"] is None
    assert out["last_played"]["event_id"] == "390"
    assert (
        "no stat line from it" in out["summary"]
        and "Latest stat line for Patrick Mahomes: Sun, Dec 13" in out["summary"]
    )


def test_a_game_from_long_ago_names_its_year(ask):
    # "last played Mon, Sep 29" read as this season for a player who has been out for over a year.
    old = {**LINE, "game_id": "12", "game_date": "2025-09-29T23:15:00.000+00:00"}
    assert ask([MAHOMES], log=old)["last_played"]["local_start"] == "Mon, Sep 29, 2025, 4:15 PM PDT"
    # January is next year too, but nobody misreads it in December.
    soon = _event("402", KC, SF, "2027-01-03T21:25Z", "not_started", "1/3 - 4:25 PM EST")
    assert ask([MAHOMES], nxt=soon)["next_game"]["local_start"] == "Sun, Jan 3, 1:25 PM PST"


def test_a_game_in_progress_is_named_as_live(ask):
    live = _event("402", SF, KC, "2026-12-22T04:25Z", "live", "3:10 - 2nd", ("7", "10"))
    out = ask([MAHOMES], nxt=live)
    assert out["next_game"]["status"] == "live" and out["next_game"]["score"] == "10-7"
    # "22-21" for a Warriors player was read as "DAL 22-21 GS", and "6:25 - 2nd" as 6:25 into it.
    assert (
        "Playing now, home against the San Francisco 49ers:"
        " Kansas City Chiefs 10, San Francisco 49ers 7 (3:10 left in the 2nd)." in out["summary"]
    )
    assert "get_game_summary" in out["summary"]


def test_a_game_in_progress_without_a_score_does_not_fail(ask):
    out = ask([MAHOMES], nxt=UNSCORED)
    assert "score" not in out["next_game"]
    assert "Playing now, home against the San Francisco 49ers (3:10 left in the 2nd)." in out["summary"]
    assert 'get_game_summary(event_id="402")' in out["summary"]


def test_a_game_in_progress_has_the_players_line_so_far(ask):
    out = ask([MAHOMES], nxt=UNSCORED, box={"402": _box("1:02 - 2nd", {"12": "10", "25": "14"}, PASSING)})
    game = out["next_game"]
    assert (game["score"], game["status_detail"]) == ("10-14", "1:02 - 2nd")
    assert game["played"] is True
    assert game["stats"] == {"completions/passingAttempts": "9/14", "passingYards": "101"}
    assert (
        "Playing now, home against the San Francisco 49ers:"
        " Kansas City Chiefs 10, San Francisco 49ers 14 (1:02 left in the 2nd)."
        " Patrick Mahomes has played in it; the line so far is in next_game.stats." in out["summary"]
    )
    assert "get_game_summary" not in out["summary"]


@pytest.mark.parametrize("status", ["period_break", "halftime", "delayed"])
def test_a_break_in_the_game_still_has_the_players_line(ask, status):
    yesterday = _event("400", KC, NE, "2026-12-21T01:15Z", "closed", "Final", ("20", "23"))
    late = {**UNSCORED, "status": status, "start_time": "2026-12-21T07:30Z"}
    out = ask([MAHOMES], last=yesterday, nxt=late, box={"402": _box("Half", {"12": "10", "25": "14"}, PASSING)})
    assert out["next_game"]["stats"]["passingYards"] == "101"
    assert "49ers 14 (Half)" in out["summary"] and "No game today" not in out["summary"]


def test_a_line_in_several_tables_keeps_them_apart(ask):
    # A pitcher who bats has "hits" in both tables.
    out = ask([MAHOMES], nxt=UNSCORED, box={"402": _box("Half", {"12": "10", "25": "14"}, PASSING, RUSHING)})
    assert out["next_game"]["stats"] == {
        "passing": {"completions/passingAttempts": "9/14", "passingYards": "101"},
        "rushing": {"rushingAttempts": "2", "rushingYards": "11"},
    }


def test_a_player_who_is_not_in_the_live_box_score_is_said_so(ask):
    bench = ("", ["minutes", "points"], {"3139477": []})
    for tables in ((bench,), ()):
        out = ask([MAHOMES], nxt=UNSCORED, box={"402": _box("1:02 - 2nd", {"12": "10", "25": "14"}, *tables)})
        assert out["next_game"]["played"] is False and out["next_game"]["stats"] is None
        assert "Patrick Mahomes has no stat line in it so far." in out["summary"]


def test_a_game_that_just_ended_takes_the_line_from_its_box_score(ask):
    # ESPN's game log did not have a game that had ended over an hour before; its box score did.
    earlier = {**LINE, "game_id": "390", "game_date": "2026-12-13T18:00:00.000+00:00"}
    out = ask([MAHOMES], log=earlier, box={"401": _box("Final", {"12": "20", "17": "23"}, PASSING, state="post")})
    assert out["last_game"]["played"] is True
    assert out["last_game"]["stats"] == {"completions/passingAttempts": "9/14", "passingYards": "101"}
    assert out["last_played"] is None
    assert "lost 20-23; Patrick Mahomes played in it." in out["summary"]


def test_a_live_box_score_is_not_the_last_games_final_line(ask):
    # The schedule can say final a few seconds before the box score does: the numbers are not final yet.
    earlier = {**LINE, "game_id": "390", "game_date": "2026-12-13T18:00:00.000+00:00"}
    out = ask([MAHOMES], log=earlier, box={"401": _box("0:04 - 4th", {"12": "20", "17": "23"}, PASSING)})
    assert out["last_game"]["played"] is False and out["last_game"]["stats"] is None
    assert out["last_played"]["event_id"] == "390"


def test_a_game_that_just_ended_is_not_called_live(ask):
    # The team schedule is kept for two minutes: "Playing now: ..., 3-9 (Final)".
    over = {"402": _box("Final", {"12": "31", "25": "27"}, PASSING, state="post")}
    out = ask([MAHOMES], nxt=UNSCORED, box=over)
    assert (out["next_game"]["status"], out["next_game"]["score"]) == ("closed", "31-27")
    assert (
        "Just finished, home against the San Francisco 49ers: Kansas City Chiefs 31, San Francisco 49ers 27 (Final)."
        " Patrick Mahomes has played in it; the line is in next_game.stats." in out["summary"]
    )
    over = {"402": _box("Final", {"12": "31", "25": "27"}, state="post")}
    out = ask([MAHOMES], nxt=UNSCORED, box=over)
    assert "Patrick Mahomes has no stat line in it." in out["summary"]


def test_a_box_score_that_hangs_does_not_cost_the_answer(ask, monkeypatch):
    # With only this read hanging, an injured player's status took 67 seconds: every retry, 30 seconds each.
    waits = []

    def hang(request, timeout, **kwargs):
        waits.append(timeout)
        raise TimeoutError("timed out")

    class OverHttp(dict):
        def get(self, event_id):
            return _espn_base.espn_summary("football/nfl", event_id)

    monkeypatch.setattr(_espn_base, "_cache", {})
    monkeypatch.setattr(_espn_base.urllib.request, "urlopen", hang)
    monkeypatch.setattr(_espn_base.time, "sleep", lambda seconds: None)
    earlier = {**LINE, "game_id": "390", "game_date": "2026-12-13T18:00:00.000+00:00"}
    out = ask([MAHOMES], log=earlier, nxt=UNSCORED, box=OverHttp(any=1))
    assert len(waits) == 2 and max(waits) <= 5
    assert out["last_game"]["played"] is False and out["last_played"]["event_id"] == "390"
    assert 'get_game_summary(event_id="402")' in out["summary"]


def test_a_game_log_that_fails_leaves_the_box_score(ask):
    down = {"error": True, "message": "down"}
    out = ask([MAHOMES], log=down, box={"401": _box("Final", {"12": "20", "17": "23"}, PASSING, state="post")})
    assert out["last_game"]["played"] is True and out["last_game"]["stats"]["passingYards"] == "101"
    assert ask([MAHOMES], log=down)["last_game"]["played"] is None


def test_nba_live_stats_come_from_espn_when_the_nba_refuses(monkeypatch):
    # cdn.nba.com answers servers with 403.
    refused = {"error": True, "message": "HTTP 403 from cdn.nba.com", "status_code": 403}
    monkeypatch.setattr(nba, "_get_player_live_stats", lambda request: refused)
    asked = []

    def status(path, params, *readers):
        asked.append((path, params["player_name"]))
        return {"next_game": {"stats": {"points": "31"}}}

    monkeypatch.setattr(nba, "_espn_player_status", status)
    out = nba.get_player_live_stats(player_name="Shai Gilgeous-Alexander")
    assert out["status"] is True and out["data"]["next_game"]["stats"] == {"points": "31"}
    assert asked == [("basketball/nba", "Shai Gilgeous-Alexander")]


def test_nba_live_stats_keep_the_nbas_own_answer(monkeypatch):
    monkeypatch.setattr(nba, "_get_player_live_stats", lambda request: {"stats": {"points": 31}})
    monkeypatch.setattr(nba, "_espn_player_status", lambda *a: pytest.fail("ESPN was asked"))
    assert nba.get_player_live_stats(player_name="Shai")["data"] == {"stats": {"points": 31}}


def test_the_injury_comes_from_the_players_own_page(ask):
    # ESPN's league-wide injury report left out a quarterback on injured reserve; his page had it.
    listed = {
        "status": "Injured Reserve",
        "date": "2026-12-16T01:44:00.000+00:00",
        "details": {
            "type": "Thumb",
            "detail": "Surgery",
            "side": "Right",
            "returnDate": "2026-12-27T00:00:00.000+00:00",
        },
    }
    out = ask([MAHOMES], injuries=[listed])
    assert out["injury"] == {
        "status": "Injured Reserve",
        "type": "Thumb",
        "detail": "Surgery",
        "return_date": "2026-12-27",
        "updated": "2026-12-16",
        "updated_at": listed["date"],
    }
    assert (
        "Injury listing: Injured Reserve (Thumb), ESPN's estimated return Sun, Dec 27 (often only the team's next"
        " game, not a confirmed return)."
    ) in out["summary"]
    assert ask([MAHOMES], injuries=[{**listed, "status": "Active"}])["injury"] is None


@pytest.fixture
def missing_line(monkeypatch):
    """A final at 8:15 PM Eastern on Dec 21, with no player stats posted."""
    player = _found("1", "Test Player", {"id": "12", "name": "Home", "abbreviation": "HOM"})

    def game(eid, start, status):
        sides = [
            {"homeAway": "home", "team": {"id": "12", "displayName": "Home"}, "score": "3"},
            {"homeAway": "away", "team": {"id": "17", "displayName": "Away"}, "score": "2"},
        ]
        return {
            "id": eid,
            "competitions": [{"date": start, "competitors": sides, "status": {"type": {"name": status}}}],
        }

    def run(module, updated=None, kind="Rest"):
        def fetch(url, **kwargs):
            if "/search?" in url:
                data = {"items": [player]}
            elif "/schedule" in url:
                events = [
                    game("401", LAST["start_time"], "STATUS_FINAL"),
                    game("402", NEXT["start_time"], "STATUS_SCHEDULED"),
                ]
                data = {"events": [] if "seasontype" in url else events}
            elif "/overview" in url or "/gamelog" in url or "/summary?" in url:
                data = {}
            elif url.endswith(".pdf"):
                return None, {"error": True, "message": "Not published"}
            else:
                assert url.endswith("/athletes/1")
                listing = {"status": "Out", "date": updated, "details": {"type": kind, "returnDate": "2026-12-27"}}
                data = {"athlete": {"injuries": [listing] if updated else []}}
            return json.dumps(data).encode(), None

        monkeypatch.setattr(_espn_base, "_cache", {})
        for source in (_espn_base, _espn_player, _injury_report):
            monkeypatch.setattr(source, "_http_fetch", fetch)
        return module.get_player_status(player_name="Test Player")["data"]

    return run


@pytest.mark.parametrize("module", [nba, nfl, nhl, mlb, wnba])
@pytest.mark.parametrize(
    "updated, before",
    [
        ("2026-12-22T04:45:00Z", False),  # after the game, same Eastern day
        ("2026-12-22T13:00:00Z", False),  # next Eastern day, still the same UTC date
        ("2026-12-22T00:45:00Z", True),
        ("2026-12-22T01:15:00Z", False),  # exactly at kickoff
        ("2026-12-21T21:00:00-05:00", False),  # earlier calendar date, later instant
    ],
)
def test_rest_listing_is_not_a_prediction(missing_line, module, updated, before):
    out = missing_line(module, updated)
    assert out["last_game"]["event_id"] == "401" and out["next_game"]["event_id"] == "402"
    assert out["rested_last_game"] is False
    assert out["injury"]["status"] == "Out" and out["injury"]["type"] == "Rest"
    assert "Injury listing: Out (Rest)" in out["summary"]
    assert ("before the last game" in out["summary"]) is before
    assert "sat out" not in out["summary"] and "on track" not in out["summary"]


def test_missing_stat_line_and_no_listing_do_not_establish_availability(missing_line):
    out = missing_line(nfl)
    assert out["injury"] is None and out["last_game"]["stats"] is None
    assert "no stat line" in out["summary"] and "ESPN lists no injury" in out["summary"]
    assert "nothing rules" not in out["summary"] and "sat out" not in out["summary"]
    assert "did not play" not in out["summary"]


def test_before_kickoff_injury_is_not_a_rest_listing(missing_line):
    out = missing_line(nfl, "2026-12-22T00:45:00Z", kind="Knee")
    assert "Injury listing: Out (Knee)" in out["summary"]
    assert "rest listing" not in out["summary"]


def test_a_rest_listing_is_preserved_even_when_the_player_has_a_stat_line(ask):
    rest = {"status": "Out", "date": "2026-12-21T19:00:00Z", "details": {"type": "Rest", "returnDate": "2026-12-27"}}
    for listed, log in (
        ({**rest, "date": "2026-12-26T19:00:00Z"}, None),  # a new rest day
        ({**rest, "details": {"type": "Rest", "returnDate": "2026-12-30"}}, None),  # back after the next game
        ({**rest, "details": {"type": "Rest"}}, None),
        ({**rest, "details": {"type": "Knee", "returnDate": "2026-12-27"}}, None),
        (rest, LINE),  # played in the last game
    ):
        out = ask([MAHOMES], log=log, injuries=[listed])
        assert out["injury"]["status"] == "Out" and out["rested_last_game"] is False, listed
        assert "Injury listing: Out" in out["summary"] and "on track" not in out["summary"]


def test_a_shared_name_lists_the_other_players(ask):
    buf = {"id": "2", "name": "Buffalo Bills", "abbreviation": "BUF"}
    ari = {"id": "22", "name": "Arizona Cardinals", "abbreviation": "ARI"}
    out = ask(
        [_found("1", "Josh Hines-Allen", KC), _found("2", "Josh Allen", buf), _found("3", "Josh Allen", ari)],
        name="josh allen",
    )
    assert out["player"]["player_id"] == "2" and out["team"]["abbreviation"] == "BUF"
    assert [(p["player_id"], p["team"]) for p in out["other_players"]] == [
        ("3", "Arizona Cardinals"),
        ("1", "Kansas City Chiefs"),
    ]


def test_rostered_namesake_beats_a_retired_exact_match(ask):
    son = _found("1", "Gary Payton II", KC)
    retired = _found("2", "Gary Payton", None, active=False)
    out = ask([son, retired], name="Gary Payton")
    assert out["player"]["player_id"] == "1" and out["other_players"][0]["player_id"] == "2"
    assert out["summary"].startswith("Gary Payton II plays for the Kansas City Chiefs.")
    assert ask([son, _found("3", "Gary Payton", SF)], name="Gary Payton")["player"]["player_id"] == "3"


FATHER = _found("2", "Gary Payton", None, active=False)
SON = _found("1", "Gary Payton II", KC)


@pytest.mark.parametrize(
    "query, players, expected",
    [
        ("Gary Payton", [SON, FATHER], "1"),
        ("Gary Payton", [SON, _found("3", "Gary Payton", SF)], "3"),
        ("Gary Payton", [FATHER], "2"),
        ("Gary Payton Sr.", [SON, FATHER], "2"),
        ("Gary Payton Sr.", [SON], None),
        ("Gary Payton II", [FATHER], None),
        ("Gary Payton II", [_found("1", "Gary Payton", KC), _found("2", "Gary Payton II", None, active=False)], "2"),
        ("Gary Payton III", [SON, _found("3", "Gary Payton", SF)], None),
        ("Tim Hardaway", [_found("1", "Tim Hardaway", None, active=False), _found("2", "Tim Hardaway Jr.", KC)], "2"),
        (
            "Jaren Jackson",
            [_found("1", "Jaren Jackson Sr.", None, active=False), _found("2", "Jaren Jackson Jr.", KC)],
            "2",
        ),
        ("Kevin Porter", [_found("1", "Kevin Porter", None, active=False), _found("2", "Kevin Porter Jr.", None)], "2"),
        ("Gary Trent", [_found("1", "Gary Trent", None, active=False), _found("2", "Gary Trent Jr.", None)], "2"),
        ("Ben Simmons", [_found("1", "Ben Simmons II", KC), _found("2", "Ben Simmons", None)], "2"),
        (
            "Jimmy Butler III",
            [_found("3", "Jimmy Butler Jr.", None, active=False), _found("1", "Jimmy Butler", KC)],
            None,
        ),
        ("Jimmy Butler III", [_found("1", "Jimmy Butler", KC), _found("2", "Jimmy Butler", SF)], None),
        ("Jimmy Butler III", [_found("3", "Jimmy Butler Jr.", SF)], None),
        ("Nikola J.", [_found("1", "Nikola Jokić", KC)], "1"),
        ("Jimmy Butler III", [_found("1", "Jimmy Butler", KC)], "1"),
        ("Robert Williams III", [_found("2", "Robert Williams", SF)], "2"),
        ("J. Jackson Jr.", [_found("1", "Jaren Jackson Jr.", KC)], "1"),
        ("Porter Jr.", [_found("1", "Michael Porter Jr.", KC)], "1"),
        ("Nikola V.", [_found("1", "Nikola Vučević", KC)], "1"),
    ],
)
def test_namesakes_and_generations(ask, query, players, expected):
    out = ask(players, name=query)
    if expected is None:
        assert out["error"] and "suffix" in out["message"]
    else:
        assert out["player"]["player_id"] == expected


def test_initials_need_a_following_name():
    assert _espn_player._player_key("A B") != _espn_player._player_key("Ab")
    assert _espn_player._player_key("Nikola V.") == ("nikola v", "")
    assert _espn_player._player_key("Name V") == ("name", "v")


@pytest.mark.parametrize("query", ["AJ Brown", "A. J. Brown"])
def test_initials_count_as_an_exact_match(ask, query):
    out = ask([_found("1", "AJ Brown Jr.", KC), _found("2", "A.J. Brown", SF)], name=query)
    assert out["player"]["player_id"] == "2"


def test_accents_do_not_hide_the_exact_name(ask):
    out = ask([_found("9", "Luka Garza", KC), _found("7", "Luka Dončić", SF)], name="Luka Doncic")
    assert out["player"]["player_id"] == "7"


def test_a_source_that_fails_is_named_and_never_read_as_nothing(ask):
    out = ask([MAHOMES], last="down", injuries="down", log={"error": True, "message": "down"})
    assert out["unavailable"] == ["team schedule", "game log", "injury listing"]
    assert "ESPN lists no injury" not in out["summary"]
    assert "Could not read: team schedule, game log, injury listing." in out["summary"]
    assert out["team"] == KC


def test_a_player_without_a_team_says_so(ask):
    out = ask([_found("5", "Tom Brady", None, active=False)], name="Tom Brady", log=None)
    assert out["team"] is None and out["next_game"] is None
    assert out["summary"].startswith("ESPN lists no current team for Tom Brady.")


def test_a_start_time_that_is_not_set_gives_only_the_day(ask):
    tbd = _event("402", SF, KC, "2027-01-03T05:00Z", "not_started", "TBD")
    assert ask([MAHOMES], nxt=tbd)["next_game"]["local_start"] == "Sun, Jan 3 (time not set)"


@pytest.mark.parametrize(
    "params, words", [({"player_name": " "}, "player_name"), ({"player_name": "x", "timezone": "Mars/One"}, "timezone")]
)
def test_bad_input_is_explained(params, words):
    out = _espn_player.espn_player_status("football/nfl", params, None)
    assert out["error"] is True and words in out["message"]


def test_an_unknown_player_is_an_error_that_names_the_league(ask):
    out = ask([], name="Nobody Real")
    assert out["error"] is True and "NFL" in out["message"] and "Nobody Real" in out["message"]


@pytest.mark.parametrize(
    "module, path",
    [
        (nba, "basketball/nba"),
        (wnba, "basketball/wnba"),
        (nfl, "football/nfl"),
        (nhl, "hockey/nhl"),
        (mlb, "baseball/mlb"),
    ],
)
def test_every_league_exposes_it_for_its_own_players(module, path, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        module,
        "_espn_player_status",
        lambda sport, params, *reads: seen.update(sport=sport, **params) or {"player": {}},
    )
    assert module.get_player_status(player_name="A B", timezone="UTC")["status"] is True
    assert seen == {"sport": path, "player_name": "A B", "timezone": "UTC"}


INJURY_REPORT = {
    "injuries": [
        {
            "displayName": "San Francisco 49ers",
            "injuries": [
                {"status": "Questionable", "athlete": {"id": "1", "displayName": "Mike Evans"}, "details": {"type": "Achilles"}},
                {"status": "Active", "athlete": {"id": "2", "displayName": "Fred Warner"}},
            ],
        },
        {"displayName": "Kansas City Chiefs", "injuries": []},
    ]
}


@pytest.mark.parametrize("name", ["San Francisco 49ers", "49ers"])
def test_a_team_gets_its_injury_listing_instead_of_an_error(ask, monkeypatch, name):
    monkeypatch.setattr(_espn_player, "espn_request", _league_pages(NFL_TEAMS, INJURY_REPORT))
    out = ask([], name=name)
    assert "error" not in out
    assert (out["player"], out["team"]) == (None, "San Francisco 49ers")
    assert [(i["name"], i["status"], i["type"]) for i in out["injuries"]] == [("Mike Evans", "Questionable", "Achilles")]
    assert "is a team, not a player" in out["summary"]


@pytest.mark.parametrize("report", [INJURY_REPORT, {"error": True, "message": "down"}])
def test_an_unknown_name_is_still_an_error(ask, monkeypatch, report):
    monkeypatch.setattr(_espn_player, "espn_request", _league_pages(NFL_TEAMS, report))
    # "ers" ends a team's name but is no word of it.
    for name in ("Nobody Here", "ers"):
        assert "has no NFL player named" in ask([], name=name)["message"]


NBA_TEAMS = _teams(("23", "Sacramento", "Kings", "SAC"), ("13", "Los Angeles", "Lakers", "LAL"),
                   ("10", "Houston", "Rockets", "HOU"), ("21", "Phoenix", "Suns", "PHX"),
                   ("2", "Boston", "Celtics", "BOS"))
NBA_INJURIES = {"injuries": [
    {"id": "23", "displayName": "Sacramento Kings", "injuries": [
        {"status": "Out", "athlete": {"id": "7", "displayName": "Malik Monk"}, "details": {"type": "Ankle"}}]},
    {"id": "10", "displayName": "Houston Rockets", "injuries": []},
]}
MLB_TEAMS = _teams(("2", "Boston", "Red Sox", "BOS"), ("4", "Chicago", "White Sox", "CHW"),
                   ("10", "New York", "Yankees", "NYY"))
MLB_INJURIES = {"injuries": [
    {"id": "2", "displayName": "Boston Red Sox", "injuries": [
        {"status": "10-Day-IL", "athlete": {"id": "8", "displayName": "Trevor Story"}, "details": {"type": "Wrist"}}]},
    {"id": "4", "displayName": "Chicago White Sox", "injuries": [
        {"status": "60-Day-IL", "athlete": {"id": "9", "displayName": "Drew Thorpe"}, "details": {"type": "Elbow"}}]},
]}
SAC = {"id": "23", "name": "Sacramento Kings", "abbreviation": "SAC"}
PHX = {"id": "21", "name": "Phoenix Suns", "abbreviation": "PHX"}
BOS = {"id": "2", "name": "Boston Celtics", "abbreviation": "BOS"}
CHW = {"id": "4", "name": "Chicago White Sox", "abbreviation": "CHW"}


@pytest.mark.parametrize(
    ("name", "hits"),
    [
        # A search hit that only starts like the team's name is not the player asked for.
        ("Kings", [_found("5", "Kingston Flemings", PHX)]),
        ("Sacramento Kings", [_found("5", "Kingston Flemings", PHX)]),
        ("SAC", []),
        ("Kings", []),
    ],
)
def test_a_teams_name_gets_its_listing_even_when_a_player_starts_like_it(ask, name, hits):
    out = ask(hits, name=name, sport="basketball/nba", league=_league_pages(NBA_TEAMS, NBA_INJURIES))
    assert "error" not in out
    assert (out["player"], out["team"]) == (None, "Sacramento Kings")
    assert [i["name"] for i in out["injuries"]] == ["Malik Monk"]


def test_a_team_with_nobody_injured_says_so(ask):
    out = ask([], name="Rockets", sport="basketball/nba", league=_league_pages(NBA_TEAMS, NBA_INJURIES))
    assert (out["team"], out["injuries"]) == ("Houston Rockets", [])
    assert "(0 listed)" in out["summary"]


def test_a_team_whose_listing_cannot_be_read_is_not_said_to_be_healthy(ask):
    out = ask([], name="Kings", sport="basketball/nba", league=_league_pages(NBA_TEAMS, {"error": True, "message": "down"}))
    assert out["error"] is True and "Sacramento Kings is a team" in out["message"] and "could not be read" in out["message"]


def test_a_name_several_teams_share_says_which(ask):
    out = ask([], name="Sox", sport="baseball/mlb", league=_league_pages(MLB_TEAMS, MLB_INJURIES))
    assert out["error"] is True
    assert "Boston Red Sox (2)" in out["message"] and "Chicago White Sox (4)" in out["message"]


@pytest.mark.parametrize(
    ("sport", "name", "hits", "teams"),
    [
        ("basketball/nba", "Jalen Green", [_found("1", "Jalen Green", PHX), _found("2", "Draymond Green", BOS)], NBA_TEAMS),
        ("basketball/nba", "De'Aaron Fox", [_found("1", "De'Aaron Fox", SAC)], NBA_TEAMS),
        ("basketball/nba", "Marcus Smart", [_found("1", "Marcus Smart", BOS)], NBA_TEAMS),
        ("basketball/nba", "Kings Player", [_found("1", "Kings Player", PHX)], NBA_TEAMS),
        ("baseball/mlb", "Sox Player", [_found("1", "Sox Player", CHW)], MLB_TEAMS),
    ],
)
def test_a_players_full_name_never_reads_the_team_list(ask, sport, name, hits, teams):
    read = []
    out = ask(hits, name=name, sport=sport, league=_league_pages(teams, NBA_INJURIES, read))
    assert out["player"]["player_id"] == "1" and out["player"]["name"] == name
    assert "teams" not in read


@pytest.mark.parametrize(
    ("sport", "name", "hits", "teams", "expected"),
    [
        # Part of a team's name is not enough to set aside the players a search found.
        ("baseball/mlb", "White", [_found("1", "Evan White", CHW), _found("2", "Mitch White", CHW)], MLB_TEAMS, "1"),
        ("basketball/nba", "Green", [_found("1", "Jalen Green", PHX), _found("2", "Draymond Green", BOS)], NBA_TEAMS, "1"),
    ],
)
def test_part_of_a_name_still_finds_the_player(ask, sport, name, hits, teams, expected):
    out = ask(hits, name=name, sport=sport, league=_league_pages(teams, MLB_INJURIES))
    assert out["player"]["player_id"] == expected


WAS, DAL = (
    {"id": "27", "name": "Washington Wizards", "abbreviation": "WSH"},
    {"id": "6", "name": "Dallas Cowboys", "abbreviation": "DAL"},
)
CITY_TEAMS = {
    "basketball/nba": _teams(
        ("27", "Washington", "Wizards", "WSH"),
        ("13", "Los Angeles", "Lakers", "LAL"),
        ("12", "LA", "Clippers", "LAC"),
        ("23", "Sacramento", "Kings", "SAC"),
    ),
    "football/nfl": _teams(
        ("28", "Washington", "Commanders", "WSH"),
        ("6", "Dallas", "Cowboys", "DAL"),
        ("12", "Kansas City", "Chiefs", "KC"),
        ("30", "Jacksonville", "Jaguars", "JAX"),
    ),
    "basketball/wnba": _teams(("4", "Chicago", "Sky", "CHI"), ("8", "Las Vegas", "Aces", "LV")),
}


@pytest.mark.parametrize(
    ("sport", "name", "hit"),
    [
        # A surname or a first name alone is a player's, even when a team has it too.
        ("basketball/nba", "Washington", _found("1", "P.J. Washington", WAS)),
        ("football/nfl", "Washington", _found("1", "Parker Washington", DAL)),
        ("football/nfl", "Dallas", _found("1", "Dallas Goedert", WAS)),
        ("football/nfl", "KC", _found("1", "KC Concepcion", DAL)),
        ("basketball/nba", "LeBron", _found("1", "LeBron James", WAS)),
        ("basketball/nba", "Curry", _found("1", "Stephen Curry", WAS)),
        ("football/nfl", "Jordan", _found("1", "Jordan Love", DAL)),
    ],
)
def test_a_player_with_the_word_asked_is_kept_without_reading_the_teams(ask, sport, name, hit):
    read = []
    out = ask([hit], name=name, sport=sport, league=_league_pages(CITY_TEAMS[sport], {"injuries": []}, read))
    assert out["player"]["player_id"] == "1"
    assert "teams" not in read


@pytest.mark.parametrize(
    ("sport", "name", "hit", "team"),
    [
        # Each hit only has the name asked inside a word of its own: the name is the team's.
        (
            "basketball/wnba",
            "Sky",
            _found("1", "Skylar Diggins", {"id": "8", "name": "Las Vegas Aces", "abbreviation": "LV"}),
            "Chicago Sky",
        ),
        ("basketball/nba", "SAC", _found("1", "Zaccharie Risacher", WAS), "Sacramento Kings"),
        ("basketball/nba", "LA", _found("1", "Klay Thompson", WAS), None),
    ],
)
def test_a_hit_without_the_word_asked_leaves_the_name_to_a_team(ask, sport, name, hit, team):
    out = ask([hit], name=name, sport=sport, league=_league_pages(CITY_TEAMS[sport], {"injuries": []}))
    if team:
        assert (out["player"], out["team"]) == (None, team)
    else:
        # "LA" is two teams: it says which, and asks for one.
        assert (
            out["error"] is True
            and "Los Angeles Lakers (13)" in out["message"]
            and "LA Clippers (12)" in out["message"]
        )
