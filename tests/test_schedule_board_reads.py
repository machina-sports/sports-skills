"""The board view of a day's games, read through the real ESPN parsers from stubbed HTTP pages.

Every test serves raw ESPN JSON at ``urllib.request.urlopen`` and checks what a caller sees:
nothing raises, a failed or partial read is named, and a score appears only for a game that
was played.
"""

import io
import json
import threading
import urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import sports_skills.markets._connector as connector
from sports_skills import _espn_base, markets
from sports_skills import football as soccer
from sports_skills.football import _connector as football

PATHS = {
    "nfl": "football/nfl", "nba": "basketball/nba", "nhl": "hockey/nhl", "mlb": "baseball/mlb",
    "wnba": "basketball/wnba", "cfb": "football/college-football", "cbb": "basketball/mens-college-basketball",
}  # fmt: skip


def espn_event(eid, away, home, start, status="STATUS_SCHEDULED", detail="", scores=(None, None), **extra):
    """A scoreboard event as ESPN sends it. ``scores`` is (away, home); None leaves the score out."""
    sides = []
    for side, name, score in (("home", home, scores[1]), ("away", away, scores[0])):
        if name is None:
            row = {"homeAway": side, "team": {"id": "", "abbreviation": ""}}
        else:
            row = {"homeAway": side, "team": {"id": name[:3], "displayName": name, "abbreviation": name[:3].upper()}}
        if score is not None:
            row["score"] = score
        sides.append(row)
    sides += extra.pop("more_sides", [])
    status_block = {"type": {"name": status, "shortDetail": detail, "completed": status == "STATUS_FINAL"}}
    competition = {"date": start, "status": status_block, "competitors": sides, "broadcasts": [{"names": ["ESPN"]}]}
    competition.update(extra.pop("competition", {}))
    event = {"id": eid, "uid": f"s:1~l:{extra.pop('league_id', '700')}~e:{eid}", "date": start,
             "name": f"{away} at {home}", "shortName": "", "status": status_block, "competitions": [competition]}  # fmt: skip
    if eid is None:
        event.pop("id")
    event.update(extra)
    return event


class Page(io.BytesIO):
    headers = {}


@pytest.fixture
def espn(monkeypatch):
    """Serve ``espn.pages[sport]`` (a page dict, or an exception) and count every GET by URL."""
    state = {"pages": {}, "urls": [], "soccer": {}}

    def urlopen(request, timeout=None, context=None):
        url = request.full_url
        assert request.get_method() == "GET"
        state["urls"].append(url)
        if "raw.githubusercontent.com" in url:
            for name, body in state["soccer"].get("openfootball", {}).items():
                if name in url:
                    return Page(json.dumps(body).encode())
            raise urllib.error.HTTPError(url, 404, "not found", {}, None)
        if "/soccer/" in url:
            key = url.split("/soccer/")[1].split("/")[0]
            page = state["soccer"].get(key, state["soccer"].get("*", {"events": [], "leagues": [{"id": "1"}]}))
        else:
            sport = next((s for s, path in PATHS.items() if f"/{path}/" in url), None)
            page = state["pages"].get(sport, {"events": [], "leagues": [{"id": "1"}]})
        if isinstance(page, Exception):
            raise page
        return Page(json.dumps(page).encode())

    monkeypatch.setenv("SPORTS_SKILLS_SHARED_CACHE", "off")
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    for module in (_espn_base, football):
        monkeypatch.setattr(type(module._espn_rate_limiter), "acquire", lambda _self: None)
        module._cache.clear()
    yield state
    for module in (_espn_base, football):
        module._cache.clear()


def board(**params):
    return markets.get_sport_schedule(view="board", **params)


def rows(result, league):
    return next(row for row in result["data"]["leagues"] if row["league"] == league)["listed"]


DOWN = urllib.error.HTTPError("https://espn.test", 503, "down", {}, None)


# --- Finding: a start ESPN gives as "TBD", and an "after" with non-ASCII digits, raised ValueError.


@pytest.mark.parametrize("after", [None, "16:00"])
def test_a_game_without_a_usable_start_is_listed_as_time_not_set(espn, after):
    espn["pages"]["nba"] = {"events": [espn_event("1", "Utah Jazz", "Miami Heat", "TBD")]}
    result = board(sport="nba", date="2026-12-22", **({"after": after} if after else {}))
    assert result["status"] is True
    assert rows(result, "nba") == [{"game": "Utah Jazz at Miami Heat", "starts": "time not set", "tv": ["ESPN"]}]


def test_games_without_a_time_go_after_the_timed_ones(espn):
    espn["pages"]["nba"] = {"events": [
        espn_event("1", "Utah Jazz", "Miami Heat", "TBD"),
        espn_event("2", "Dallas Mavericks", "Golden State Warriors", "2026-12-23T03:30Z"),
    ]}  # fmt: skip
    assert [row["starts"] for row in rows(board(sport="nba", date="2026-12-22"), "nba")] == [
        "Tue Dec 22, 10:30 PM", "time not set",
    ]  # fmt: skip


@pytest.mark.parametrize("after", ["1\u0662:00", "\uff11\uff16:00", "16:0\u0660"])
def test_after_takes_only_ascii_digits(espn, after):
    result = board(sport="nba", date="2026-12-22", after=after)
    assert result["status"] is False and "HH:MM" in result["message"]
    assert espn["urls"] == []


def test_the_full_view_still_refuses_board_only_options(espn):
    for extra in ({"timezone": "Asia/Tokyo"}, {"after": "16:00"}):
        assert markets.get_sport_schedule(sport="nba", date="2026-12-22", **extra)["status"] is False
    assert espn["urls"] == []


# --- Finding: with a zone other than Eastern the counts said "every game of <date>" for the wrong day.


@pytest.mark.parametrize(
    "zone, starts",
    [("Asia/Tokyo", "Wed Dec 23, 9:00 AM"), ("America/Los_Angeles", "Tue Dec 22, 4:00 PM"), ("Europe/London", "Wed Dec 23, 12:00 AM")],
)  # fmt: skip
def test_the_counts_name_the_espn_day_they_cover_in_any_zone(espn, zone, starts):
    espn["pages"]["nba"] = {"events": [espn_event("1", "Utah Jazz", "Miami Heat", "2026-12-23T00:00Z")]}
    result = board(sport="nba", date="2026-12-22", timezone=zone, after="16:00")
    data = result["data"]
    assert rows(result, "nba")[0]["starts"] == starts
    assert data["counts_cover"] == (
        "every game on ESPN's schedule for 2026-12-22, which follows the US Eastern date, that start at or after "
        f"16:00 {zone} on 2026-12-22, have no start time yet, or are being played (delayed or suspended included), "
        f"listed here or not. Times in {zone}."
    )
    assert [url.split("?")[1] for url in espn["urls"]] == ["dates=20261222"]


# --- Finding: without a date, a non-Eastern evening read tomorrow's Eastern day.


@pytest.mark.parametrize(
    "now, zone, day",
    [
        ("2026-12-22T22:00", "America/Los_Angeles", "20261222"),  # 01:00 Eastern: the night's games go on
        ("2026-12-23T09:00", "Asia/Tokyo", "20261222"),  # 19:00 Eastern the evening before
        ("2026-12-23T04:59", "America/New_York", "20261222"),
        ("2026-12-23T05:00", "America/New_York", "20261223"),
        ("2026-12-23T11:00", "Europe/London", "20261223"),
    ],
)
def test_without_a_date_the_board_reads_the_espn_day_still_being_played(espn, monkeypatch, now, zone, day):
    moment = datetime.fromisoformat(now).replace(tzinfo=ZoneInfo(zone))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)

    monkeypatch.setattr(connector, "datetime", Clock)
    espn["pages"]["nba"] = {"events": [
        espn_event("1", "Dallas Mavericks", "Golden State Warriors", "2026-12-23T03:30Z", "STATUS_IN_PROGRESS", "3rd 4:10", ("70", "72")),
    ]}  # fmt: skip
    result = board(timezone=zone, after="16:00")
    espn_reads = [url for url in espn["urls"] if ".espn.com/" in url]
    assert sorted({url.split("dates=")[1][:8] for url in espn_reads}) == [day]
    assert len(espn_reads) == 8  # one read a league and one for soccer, as with a date
    assert rows(result, "nba")[0]["score"] == "Dallas Mavericks 70, Golden State Warriors 72"
    assert result["data"]["date"] == f"{day[:4]}-{day[4:6]}-{day[6:]}"
    assert f"16:00 {zone} on {moment.date()}" in result["data"]["counts_cover"]


# --- Finding: a failed or partial read was "Found 0 game(s)" covering "every game".


def test_a_failed_read_is_a_failure(espn):
    espn["pages"]["nba"] = DOWN
    result = board(sport="nba", date="2026-12-22")
    assert result["status"] is False
    assert "nba (could not be read)" in result["message"]
    assert not result["data"]["counts_cover"].startswith("every game")


def test_a_partial_read_names_the_league_and_claims_no_whole_day(espn):
    espn["pages"]["nba"] = {"events": [espn_event("1", "Utah Jazz", "Miami Heat", "2026-12-23T00:00Z")], "totalCount": 3}
    result = board(sport="nba", date="2026-12-22")
    assert result["status"] is True
    assert result["message"] == "Found 1 game(s). Not read in full: nba (incomplete)."
    assert result["data"]["counts_cover"].startswith("only the games read from ESPN")
    assert result["data"]["counts_cover"].endswith("Not read in full, so their counts may be short: nba (incomplete).")


def test_one_league_down_among_all_is_named_and_the_rest_is_shown(espn):
    espn["pages"]["nba"] = DOWN
    espn["pages"]["nhl"] = {"events": [espn_event("1", "Boston Bruins", "Ottawa Senators", "2026-12-23T00:00Z")]}
    result = board(date="2026-12-22")
    assert result["status"] is True
    assert result["message"] == "Found 1 game(s). Not read in full: nba (could not be read)."
    assert "every game" not in result["data"]["counts_cover"]


def test_every_read_failing_is_a_failure_across_all_sports(espn):
    for sport in PATHS:
        espn["pages"][sport] = DOWN
    espn["soccer"]["*"] = DOWN
    result = board(date="2026-12-22")
    assert result["status"] is False
    assert "soccer (could not be read)" in result["message"] and "cbb (could not be read)" in result["message"]


def test_a_game_without_both_teams_is_refused_and_said(espn):
    espn["pages"]["nba"] = {"events": [
        espn_event("1", None, "Miami Heat", "2026-12-23T00:00Z"),
        espn_event("2", "Utah Jazz", "Miami Heat", "2026-12-23T01:00Z"),
    ]}  # fmt: skip
    result = board(sport="nba", date="2026-12-22")
    assert [row["game"] for row in rows(result, "nba")] == ["Utah Jazz at Miami Heat"]
    assert "nba (incomplete)" in result["message"]


# --- Finding: a missing score was shown as 0 for postponed, cancelled and delayed games.


@pytest.mark.parametrize("sport", sorted(PATHS))
@pytest.mark.parametrize("status, detail", [("STATUS_POSTPONED", "Postponed"), ("STATUS_CANCELED", "Canceled")])
def test_a_game_not_played_has_no_score_and_no_clock(espn, sport, status, detail):
    espn["pages"][sport] = {"events": [espn_event("1", "Toronto Blue Jays", "Chicago White Sox", "2026-04-02T20:10Z", status, detail)]}
    row = rows(board(sport=sport, date="2026-04-02"), sport)[0]
    assert "score" not in row and "clock" not in row
    assert row["status"] in ("postponed", "cancelled")


def stopped(eid, away, home, status, detail, scores, period=None, linescores=None):
    """A stopped MLB game; ``period`` and ``linescores`` say whether play began."""
    event = espn_event(eid, away, home, "2026-04-02T20:10Z", status, detail, scores)
    if period is not None:
        event["competitions"][0]["status"] = {**event["competitions"][0]["status"], "period": period}
    if linescores is not None:
        for side in event["competitions"][0]["competitors"]:
            side["linescores"] = linescores
    return event


def test_a_delay_before_the_first_pitch_has_no_score(espn):
    espn["pages"]["mlb"] = {"events": [
        stopped("1", "Toronto Blue Jays", "Chicago White Sox", "STATUS_DELAYED", "Delayed", ("0", "0")),
        stopped("2", "New York Yankees", "Boston Red Sox", "STATUS_RAIN_DELAY", "Rain Delay, Top 5th", ("2", "1"), period=5),
        stopped("3", "Texas Rangers", "Houston Astros", "STATUS_DELAYED", "Delayed", ("2", "1"), period=0, linescores=[]),
    ]}  # fmt: skip
    first, second, third = rows(board(sport="mlb", date="2026-04-02"), "mlb")
    assert (first.get("score"), first["clock"]) == (None, "Delayed")
    assert (second["score"], second["clock"]) == ("New York Yankees 2, Boston Red Sox 1", "Rain Delay, Top 5th")
    assert "score" not in third


@pytest.mark.parametrize("status", ["STATUS_SUSPENDED", "STATUS_RAIN_DELAY", "STATUS_DELAYED"])
@pytest.mark.parametrize("began", [{"period": 2}, {"linescores": [{"value": 0}]}], ids=["period", "linescores"])
def test_a_game_stopped_at_nil_nil_shows_its_score(espn, status, began):
    # As Toronto at Boston, 401569683, suspended in the 2nd at 0-0 on 2024-06-26.
    espn["pages"]["mlb"] = {"events": [stopped("1", "Toronto Blue Jays", "Boston Red Sox", status, "Top 2nd", ("0", "0"), **began)]}
    row = rows(board(sport="mlb", date="2024-06-26", after="23:59"), "mlb")[0]
    assert (row["score"], row["clock"]) == ("Toronto Blue Jays 0, Boston Red Sox 0", "Top 2nd")


# --- Review: a score ESPN did not send was shown as 0.


@pytest.mark.parametrize(
    "status, scores, shown, missing",
    [
        ("STATUS_FINAL", (None, None), "not sent", "Toronto Blue Jays and Boston Red Sox"),
        ("STATUS_IN_PROGRESS", (None, "2"), "Toronto Blue Jays (no score sent), Boston Red Sox 2", "Toronto Blue Jays"),
        ("STATUS_IN_PROGRESS", ("", "2"), "Toronto Blue Jays (no score sent), Boston Red Sox 2", "Toronto Blue Jays"),
        ("STATUS_FINAL", ("3", " "), "Toronto Blue Jays 3, Boston Red Sox (no score sent)", "Boston Red Sox"),
    ],
    ids=["none", "away missing", "away blank", "home spaces"],
)
def test_a_score_espn_did_not_send_is_not_a_zero(espn, status, scores, shown, missing):
    espn["pages"]["mlb"] = {"events": [espn_event("1", "Toronto Blue Jays", "Boston Red Sox", "2026-04-02T20:10Z", status, "", scores)]}
    result = board(sport="mlb", date="2026-04-02")
    assert rows(result, "mlb")[0]["score"] == shown
    assert result["data"]["warnings"] == [f"Toronto Blue Jays at Boston Red Sox: no score sent for {missing}"]
    full = markets.get_sport_schedule(sport="mlb", date="2026-04-02")["data"]["games"][0]
    assert full["away"]["score"] == scores[0]  # the full view passes on what ESPN sent


def test_a_soccer_score_espn_did_not_send_is_not_a_zero(espn):
    match = espn_event("9", "Chelsea", "Arsenal", "2026-12-22T20:00Z", "STATUS_SECOND_HALF", "77'", (None, None))
    espn["soccer"]["all"] = {"events": [match], "leagues": [{"id": "700"}]}
    result = board(date="2026-12-22")
    assert rows(result, "Premier League")[0]["score"] == "not sent"
    assert result["data"]["warnings"] == ["Arsenal vs Chelsea: no score sent for Arsenal and Chelsea"]
    football._cache.clear()
    assert soccer.get_daily_schedule(date="2026-12-22")["data"]["events"][0]["scores"] == {"home": 0, "away": 0}


def test_finished_and_live_games_keep_their_score_and_only_live_ones_a_clock(espn):
    espn["pages"]["nba"] = {"events": [
        espn_event("1", "Utah Jazz", "Miami Heat", "2026-12-22T20:00Z", "STATUS_FINAL", "Final", ("98", "101")),
        espn_event("2", "Dallas Mavericks", "Golden State Warriors", "2026-12-22T21:00Z", "STATUS_IN_PROGRESS", "3rd 4:10", ("70", "72")),
    ]}  # fmt: skip
    final, live = rows(board(sport="nba", date="2026-12-22"), "nba")
    assert (final["score"], final.get("clock")) == ("Utah Jazz 98, Miami Heat 101", None)
    assert (live["score"], live["clock"]) == ("Dallas Mavericks 70, Golden State Warriors 72", "3rd 4:10")


# --- Finding: a delayed or suspended game started before "after" was dropped.


@pytest.mark.parametrize("status", ["STATUS_DELAYED", "STATUS_SUSPENDED"])
def test_after_keeps_a_stopped_game(espn, status):
    espn["pages"]["mlb"] = {"events": [
        espn_event("1", "Toronto Blue Jays", "Chicago White Sox", "2026-04-02T17:10Z", status, "Delayed", ("1", "0")),
        espn_event("2", "New York Yankees", "Boston Red Sox", "2026-04-02T17:10Z", "STATUS_FINAL", "Final", ("1", "0")),
    ]}  # fmt: skip
    listed = rows(board(sport="mlb", date="2026-04-02", after="16:00"), "mlb")
    assert [row["game"] for row in listed] == ["Toronto Blue Jays at Chicago White Sox"]


# --- Soccer through the football module's daily schedule.


def soccer_match(eid="9", status="STATUS_SECOND_HALF", start="2026-12-22T20:00Z", home="Arsenal", away="Chelsea", **extra):
    return espn_event(eid, away, home, start, status, "77'", ("1", "2"), **extra)


def test_soccer_shows_the_penalty_shootout_of_a_finished_match(espn):
    final = soccer_match("633850", "STATUS_FINAL_PEN", "2022-12-18T15:00Z", "Argentina", "France", league_id="606")
    for side, goals, kicks in ((0, "3", 4), (1, "3", 2)):
        final["competitions"][0]["competitors"][side].update(score=goals, shootoutScore=kicks)
    espn["soccer"]["all"] = {"events": [final], "leagues": [{"id": "606"}]}
    listed = rows(board(date="2022-12-18"), "FIFA World Cup")
    assert listed[0]["score"] == "Argentina 3, France 3"
    assert listed[0]["penalties"] == "Argentina 4, France 2"


def test_a_soccer_list_cut_short_is_said(espn):
    espn["soccer"]["*"] = {"events": [soccer_match()], "leagues": [{"id": "700"}], "totalCount": 2}
    result = board(date="2026-12-22")
    assert "soccer (incomplete)" in result["message"]
    assert any("incomplete list" in warning for warning in result["data"]["warnings"])
    assert "every game" not in result["data"]["counts_cover"]


def test_a_soccer_match_without_an_id_is_said(espn):
    espn["soccer"]["all"] = {"events": [soccer_match(eid=None)], "leagues": [{"id": "700"}]}
    result = board(date="2026-12-22")
    assert "soccer (incomplete)" in result["message"]
    assert "every game" not in result["data"]["counts_cover"]


def test_a_soccer_match_without_both_teams_is_refused(espn):
    espn["soccer"]["all"] = {"events": [soccer_match(away=None), soccer_match("10", home="Everton", away="Fulham")], "leagues": [{"id": "700"}]}
    result = board(date="2026-12-22")
    assert [row["game"] for row in rows(result, "Premier League")] == ["Everton vs Fulham"]
    assert "soccer (incomplete)" in result["message"]


def test_a_soccer_match_with_a_date_and_no_time_shows_the_date_only(espn):
    espn["soccer"]["*"] = DOWN
    espn["soccer"]["openfootball"] = {"en.1": {"matches": [{"date": "2026-12-22", "team1": "Arsenal", "team2": "Chelsea"}]}}
    result = board(date="2026-12-22", after="16:00")
    assert rows(result, "Premier League") == [{"game": "Arsenal vs Chelsea", "starts": "Tue Dec 22, time not set"}]
    assert "soccer (incomplete)" in result["message"]


def test_a_whole_soccer_day_claims_only_the_competitions_covered(espn):
    espn["soccer"]["all"] = {"events": [soccer_match()], "leagues": [{"id": "700"}]}
    result = board(date="2026-12-22")
    assert result["message"] == "Found 1 game(s)."
    assert result["data"]["counts_cover"].startswith("every game on ESPN's schedule for 2026-12-22")
    assert "Soccer only from the" in result["data"]["counts_cover"]


def test_the_full_view_reads_and_returns_as_before(espn):
    espn["pages"]["nba"] = {"events": [espn_event("1", "Utah Jazz", "Miami Heat", "TBD", "STATUS_POSTPONED")]}
    result = markets.get_sport_schedule(sport="nba", date="2026-12-22")
    assert (result["status"], result["data"]["count"], result["message"]) == (True, 1, "Found 1 game(s).")
    assert result["data"]["games"][0]["home"]["score"] is None  # none sent is not 0
    assert len(espn["urls"]) == 1


@pytest.mark.parametrize(
    "broken",
    [{"eid": None}, {"away": None}, {"more_sides": [{"homeAway": "away", "team": {"displayName": "Extra"}}]}],
    ids=["no id", "no away team", "three sides"],
)  # fmt: skip
def test_the_daily_soccer_schedule_says_when_a_match_is_not_whole(espn, broken):
    espn["soccer"]["all"] = {"events": [soccer_match(**broken), soccer_match("10", home="Everton", away="Fulham")], "leagues": [{"id": "700"}]}
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert data["partial"] is True
    assert data["warnings"] == ["1 of 33 competitions sent an incomplete list (premier-league)"]
    assert [event["id"] for event in data["events"]] == ["10"]


def test_the_daily_soccer_schedule_of_whole_pages_is_unchanged(espn):
    espn["soccer"]["all"] = {"events": [soccer_match(), soccer_match("10", home="Everton", away="Fulham")], "leagues": [{"id": "700"}]}
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert "partial" not in data and "warnings" not in data
    assert [event["id"] for event in data["events"]] == ["9", "10"]


def broken_match(kind):
    match = soccer_match()
    comp = match["competitions"][0]
    if kind == "side as a list":
        comp["competitors"][1]["homeAway"] = ["away"]
    elif kind == "two home sides":
        comp["competitors"][1]["homeAway"] = "home"
    elif kind == "no competitions":
        match["competitions"] = None
    elif kind == "competition not an object":
        match["competitions"] = ["x"]
    elif kind == "blank name":
        comp["competitors"][1]["team"]["displayName"] = "   "
    elif kind == "blank id":
        match["id"] = "  "
    elif kind == "status not an object":
        comp["status"] = "live"
    elif kind == "venue not an object":
        comp["venue"] = "Emirates"
    return match


BROKEN = ["side as a list", "two home sides", "no competitions", "competition not an object", "blank name", "blank id",
          "status not an object", "venue not an object"]  # fmt: skip


@pytest.mark.parametrize("kind", BROKEN)
def test_a_broken_soccer_row_is_left_out_and_said(espn, kind):
    good = soccer_match("10", home="Everton", away="Fulham")
    espn["soccer"]["all"] = {"events": [broken_match(kind), good], "leagues": [{"id": "700"}]}
    result = soccer.get_daily_schedule(date="2026-12-22")
    assert result["status"] is True
    assert [event["id"] for event in result["data"]["events"]] == ["10"]
    assert result["data"]["warnings"] == ["1 of 33 competitions sent an incomplete list (premier-league)"]
    football._cache.clear()
    shown = board(date="2026-12-22")
    assert [row["game"] for row in rows(shown, "Premier League")] == ["Everton vs Fulham"]
    assert "soccer (incomplete)" in shown["message"]


@pytest.mark.parametrize("kind", BROKEN)
def test_a_day_of_only_broken_soccer_rows_is_said_without_a_fallback(espn, kind):
    espn["soccer"]["all"] = {"events": [broken_match(kind)], "leagues": [{"id": "700"}]}
    result = soccer.get_daily_schedule(date="2026-12-22")
    assert (result["status"], result["data"]["events"], result["data"]["partial"]) == (True, [], True)
    assert not [url for url in espn["urls"] if ".espn.com/" not in url]  # no openfootball read


def test_two_soccer_matches_under_one_id_are_said(espn):
    other = soccer_match(home="Everton", away="Fulham")
    espn["soccer"]["all"] = {"events": [soccer_match(), other], "leagues": [{"id": "700"}]}
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert [event["competitors"][0]["team"]["name"] for event in data["events"]] == ["Arsenal"]
    assert data["warnings"] == ["1 of 33 competitions sent an incomplete list (premier-league)"]


def test_one_soccer_match_listed_twice_is_one_match(espn):
    espn["soccer"]["all"] = {"events": [soccer_match(), soccer_match()], "leagues": [{"id": "700"}]}
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert len(data["events"]) == 1 and "warnings" not in data


@pytest.mark.parametrize("status, state, shown", [("STATUS_DELAYED", "pre", "delayed"), ("STATUS_RAIN_DELAY", "in", "delayed"),
                                                  ("STATUS_OVERTIME", "in", "live")])  # fmt: skip
def test_a_soccer_match_stopped_or_in_extra_time_is_kept_by_after(espn, status, state, shown):
    match = soccer_match(status=status, start="2026-12-22T15:00Z")
    match["competitions"][0]["status"]["type"]["state"] = state
    espn["soccer"]["all"] = {"events": [match], "leagues": [{"id": "700"}]}
    row = rows(board(date="2026-12-22", after="16:00"), "Premier League")[0]
    assert row["status"] == shown
    assert ("score" in row) is (shown == "live")  # a delay shows a score only once play began
    football._cache.clear()
    assert soccer.get_daily_schedule(date="2026-12-22")["data"]["events"][0]["status"] == "not_started"


def test_soccer_from_openfootball_is_not_called_espn(espn):
    espn["soccer"]["openfootball"] = {"en.1": {"matches": [{"date": "2026-12-22", "team1": "London", "team2": "York"}]}}
    result = board(date="2026-12-22", after="16:00")
    assert rows(result, "Premier League") == [{"game": "London vs York", "starts": "Tue Dec 22, time not set"}]
    assert result["data"]["counts_cover"].startswith(
        "every game on ESPN's schedule for 2026-12-22, which follows the US Eastern date (soccer from openfootball's "
        "list for 2026-12-22, as no soccer match was read from ESPN), that start at or after 16:00"
    )


def test_soccer_from_openfootball_when_espn_is_down_is_not_called_espn(espn):
    espn["soccer"]["*"] = DOWN
    espn["soccer"]["openfootball"] = {"en.1": {"matches": [
        {"date": "2026-12-22", "team1": "London", "team2": "York", "score": {"ft": [2, 1]}}]}}  # fmt: skip
    result = board(date="2026-12-22")
    assert rows(result, "Premier League")[0]["score"] == "London 2, York 1"
    cover = result["data"]["counts_cover"]
    assert cover.startswith("only the games read from ESPN's schedule for 2026-12-22, which follows the US Eastern date "
                            "(soccer from openfootball's list for 2026-12-22, as no soccer match was read from ESPN)")
    assert cover.endswith("Not read in full, so their counts may be short: soccer (incomplete).")


def test_a_day_with_no_soccer_on_espn_says_every_game(espn):
    result = board(date="2026-12-22")
    assert result["data"]["counts_cover"].startswith("every game on ESPN's schedule for 2026-12-22, which follows the US Eastern date, listed")


def test_an_impossible_date_without_a_time_is_time_not_set(espn):
    espn["pages"]["nba"] = {"events": [espn_event("1", "Utah Jazz", "Miami Heat", "2026-02-30")]}
    result = board(sport="nba", date="2026-12-22")
    assert result["status"] is True
    assert rows(result, "nba")[0]["starts"] == "time not set"


def test_a_cut_off_page_without_games_is_incomplete_not_failed(espn):
    espn["pages"]["nhl"] = {"events": [], "totalCount": 3}
    espn["pages"]["nba"] = {"events": [espn_event("1", "Utah Jazz", "Miami Heat", "2026-12-23T00:00Z")]}
    result = board(date="2026-12-22")
    assert result["message"] == "Found 1 game(s). Not read in full: nhl (incomplete)."


def test_a_team_named_only_with_spaces_is_refused(espn):
    espn["pages"]["nba"] = {"events": [espn_event("1", "  ", "Miami Heat", "2026-12-23T00:00Z"),
                                       espn_event("2", "Utah Jazz", "Miami Heat", "2026-12-23T01:00Z")]}  # fmt: skip
    result = board(sport="nba", date="2026-12-22")
    assert [row["game"] for row in rows(result, "nba")] == ["Utah Jazz at Miami Heat"]
    assert "nba (incomplete)" in result["message"]


def test_soccer_from_openfootball_left_out_by_after_is_still_not_called_espn(espn):
    espn["soccer"]["openfootball"] = {"en.1": {"matches": [
        {"date": "2026-12-22", "time": "12:30", "team1": "London", "team2": "York", "score": {"ft": [2, 1]}}]}}  # fmt: skip
    result = board(date="2026-12-22", after="23:00")
    assert result["data"]["count"] == 0
    assert "(soccer from openfootball's list for 2026-12-22" in result["data"]["counts_cover"]


def test_what_espn_sent_is_read_without_raising_from_any_shape():
    event = espn_event("1", "Utah Jazz", "Miami Heat", "2026-12-23T00:00Z", "STATUS_FINAL", "Final", ("98", "101"))
    event["competitions"][0]["competitors"][1]["homeAway"] = ["away"]
    assert connector._espn_note(event)["scores"] == {"home": "101", "away": None}
    for shape in (None, {}, {"competitions": None}, {"competitions": ["x"]}, {"competitions": [{"competitors": "x"}]}):
        assert connector._espn_note(shape) == {"source": "espn", "scores": {"home": None, "away": None}, "started": False}


@pytest.mark.parametrize("matches", [None, {"x": 1}, "x"], ids=["null", "object", "text"])
def test_a_competition_page_without_a_list_of_matches_is_not_an_idle_day(espn, matches):
    espn["soccer"]["all"] = DOWN  # each competition is read on its own
    espn["soccer"]["eng.1"] = {"events": matches, "leagues": [{"id": "700"}]}
    espn["soccer"]["esp.1"] = {"events": [soccer_match("10", home="Sevilla", away="Getafe")], "leagues": [{"id": "740"}]}
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert "Premier League" not in data["competitions_without_a_match"]
    assert data["warnings"] == ["1 of 33 competitions sent an incomplete list (premier-league)"]
    assert [event["id"] for event in data["events"]] == ["10"]


def test_a_fallback_day_after_cut_off_pages_is_partial(espn):
    espn["soccer"]["all"] = DOWN  # each competition is read on its own
    espn["soccer"]["*"] = {"events": [], "leagues": [{"id": "700"}], "totalCount": 2}
    espn["soccer"]["openfootball"] = {"en.1": {"matches": [{"date": "2026-12-22", "team1": "London", "team2": "York"}]}}
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert [event["competitors"][0]["team"]["name"] for event in data["events"]] == ["London"]
    assert data["partial"] is True
    assert data["warnings"][0].startswith("33 of 33 competitions sent an incomplete list (premier-league,")


# --- Finding: a score that was not a plain whole number was "sent" on one path and shown as 0 or as raw text.


@pytest.mark.parametrize(
    "value, shown",
    [("3", "3"), (" 12 ", "12"), (0, "0"), (7, "7"), ({"value": 7}, "7"), ({"displayValue": "4"}, "4"),
     ({"value": None, "displayValue": "4"}, "4"), ({"value": 7, "displayValue": None}, "7"), (None, None), ("", None),
     (" ", None), ("N/A", None), ("2.0", None), ("-1", None), (-1, None), ("\u0663", None), (2.0, None), ([], None),
     (False, None), (True, None), ({}, None), ({"displayValue": "N/A", "value": 2}, None)],
)  # fmt: skip
def test_a_score_is_a_plain_whole_number_or_not_sent(value, shown):
    assert _espn_base.plain_score(value) == shown


@pytest.mark.parametrize("value", [{"value": 7}, "7"])
def test_a_score_sent_only_as_a_number_is_shown_on_both_paths(espn, value):
    espn["pages"]["mlb"] = {"events": [espn_event("1", "Away", "Home", "2026-12-22T20:00Z", "STATUS_IN_PROGRESS", "Top 3rd", ("1", value))]}
    espn["soccer"]["all"] = {"events": [espn_event("9", "Away", "Home", "2026-12-22T20:00Z", "STATUS_SECOND_HALF", "77'", ("1", value))],
                             "leagues": [{"id": "700"}]}  # fmt: skip
    result = board(date="2026-12-22")
    assert rows(result, "mlb")[0]["score"] == "Away 1, Home 7"
    assert rows(result, "Premier League")[0]["score"] == "Home 7, Away 1"
    assert "warnings" not in result["data"]


@pytest.mark.parametrize("value", ["2.0", "N/A", [], False, True, " "], ids=["decimal", "text", "list", "false", "true", "blank"])
def test_a_score_that_is_not_a_whole_number_is_not_sent_on_both_paths(espn, value):
    espn["pages"]["mlb"] = {"events": [espn_event("1", "Away", "Home", "2026-12-22T20:00Z", "STATUS_IN_PROGRESS", "Top 3rd", ("1", value))]}
    espn["soccer"]["all"] = {"events": [espn_event("9", "Away", "Home", "2026-12-22T20:00Z", "STATUS_SECOND_HALF", "77'", ("1", value))],
                             "leagues": [{"id": "700"}]}  # fmt: skip
    result = board(date="2026-12-22")
    assert rows(result, "mlb")[0]["score"] == "Away 1, Home (no score sent)"
    assert rows(result, "Premier League")[0]["score"] == "Home (no score sent), Away 1"
    assert result["data"]["warnings"] == ["Away at Home: no score sent for Home", "Home vs Away: no score sent for Home"]


# --- Finding: two games under one ESPN id both took the first row's scores.


def test_two_games_under_one_id_each_show_their_own_scores(espn):
    first = espn_event("1", "Away", "Home", "2026-12-22T20:00Z", "STATUS_IN_PROGRESS", "Top 3rd", ("1", "2"))
    second = espn_event("1", "Away B", "Home B", "2026-12-22T23:00Z", "STATUS_IN_PROGRESS", "Top 1st")
    espn["pages"]["mlb"] = {"events": [first, second]}
    result = board(sport="mlb", date="2026-12-22")
    assert [row["score"] for row in rows(result, "mlb")] == ["Away 1, Home 2", "not sent"]
    assert result["data"]["warnings"] == ["Incomplete mlb schedule", "Away B at Home B: no score sent for Away B and Home B"]


def test_games_under_one_id_that_cannot_be_told_apart_show_no_score(espn):
    first = espn_event("1", "Away", "Home", "2026-12-22T20:00Z", "STATUS_IN_PROGRESS", "Top 3rd", ("1", "2"))
    second = espn_event("1", "Away B", "Home B", "2026-12-22T23:00Z", "STATUS_IN_PROGRESS", "Top 1st")
    page = {"events": [first, second]}
    games = [{"event_id": "1"}, {"event_id": "1"}]
    assert connector._raw_events([page], games) == [first, second]  # the page in the games' order
    assert connector._raw_events([{"events": [second, first, {"id": "2"}]}], games[:1]) == [None]  # an id listed twice
    assert connector._raw_events([{"events": [first, "x", {"id": "2"}]}], [{"event_id": "2"}, {"event_id": "1"}]) == [{"id": "2"}, first]
    assert connector._raw_events([{"events": [{"id": "2"}, first]}], [{"event_id": "1"}, {"event_id": "2"}]) == [first, {"id": "2"}]


# --- Finding: a delayed soccer match with a period's score but period 0 lost its 0-0.


def test_a_delayed_soccer_match_with_a_period_score_shows_it(espn):
    match = espn_event("9", "Away", "Home", "2026-12-22T15:00Z", "STATUS_DELAYED", "Delayed", ("0", "0"))
    match["competitions"][0]["status"] = {**match["competitions"][0]["status"], "period": 0}
    for side in match["competitions"][0]["competitors"]:
        side["linescores"] = [{"value": 0}]
    espn["soccer"]["all"] = {"events": [match], "leagues": [{"id": "700"}]}
    row = rows(board(date="2026-12-22", after="16:00"), "Premier League")[0]
    assert (row["status"], row["score"]) == ("delayed", "Home 0, Away 0")


@pytest.mark.parametrize("linescores", [None, []])
def test_a_delayed_soccer_match_before_kickoff_has_no_score(espn, linescores):
    match = espn_event("9", "Away", "Home", "2026-12-22T15:00Z", "STATUS_DELAYED", "Delayed", ("0", "0"))
    match["competitions"][0]["status"] = {**match["competitions"][0]["status"], "period": 0}
    if linescores is not None:
        for side in match["competitions"][0]["competitors"]:
            side["linescores"] = linescores
    espn["soccer"]["all"] = {"events": [match], "leagues": [{"id": "700"}]}
    assert "score" not in rows(board(date="2026-12-22", after="16:00"), "Premier League")[0]


# --- Finding: a competition page that was valid JSON but not an object raised AttributeError.


@pytest.mark.parametrize("page", [[], "x", 3], ids=["list", "text", "number"])
def test_a_competition_page_that_is_not_an_object_is_a_failed_competition(espn, page):
    espn["soccer"]["all"] = DOWN  # each competition is read on its own
    espn["soccer"]["eng.1"] = page
    espn["soccer"]["esp.1"] = {"events": [soccer_match("10", home="Sevilla", away="Getafe")], "leagues": [{"id": "740"}]}
    result = soccer.get_daily_schedule(date="2026-12-22")
    data = result["data"]
    assert result["status"] is True and [event["id"] for event in data["events"]] == ["10"]
    assert data["warnings"] == ["1 of 33 competitions unavailable (premier-league): ESPN sent a page that is not a scoreboard"]
    football._cache.clear()
    assert rows(board(date="2026-12-22"), "La Liga")[0]["game"] == "Sevilla vs Getafe"


# --- Finding: an openfootball match with a null score printed "None".


def test_an_openfootball_score_of_null_is_not_sent(espn):
    espn["soccer"]["openfootball"] = {"en.1": {"matches": [
        {"date": "2026-12-22", "team1": "London", "team2": "York", "score": {"ft": [None, 1]}}]}}  # fmt: skip
    result = board(date="2026-12-22")
    assert rows(result, "Premier League")[0]["score"] == "London (no score sent), York 1"
    assert result["data"]["warnings"] == ["London vs York: no score sent for London"]


# --- Finding: ESPN down and no openfootball match still said the day was "served from" openfootball.


def test_espn_down_and_no_fallback_match_says_what_was_served(espn):
    espn["soccer"]["*"] = DOWN
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert data["events"] == []
    assert data["warnings"][0].endswith(
        "; the openfootball fallback, which covers fewer competitions, returned no match on this date either"
    )
    espn["soccer"]["openfootball"] = {"en.1": {"matches": [{"date": "2026-12-22", "team1": "London", "team2": "York"}]}}
    football._cache.clear()
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert data["warnings"][0].endswith("; served from the openfootball fallback, which covers fewer competitions")


# --- Gaps in the tests: the scoreboard page kept on a cache hit, the reads reset when they raise,
# --- and the date in the check of two soccer matches under one id.


def test_a_second_board_from_the_cache_still_shows_the_scores(espn):
    espn["pages"]["mlb"] = {"events": [espn_event("1", "Away", "Home", "2026-12-22T20:00Z", "STATUS_IN_PROGRESS", "Top 3rd", ("1", {"value": 2}))]}
    first = board(sport="mlb", date="2026-12-22")
    reads = len(espn["urls"])
    second = board(sport="mlb", date="2026-12-22")
    assert len(espn["urls"]) == reads  # served from the cache
    assert rows(second, "mlb") == rows(first, "mlb") and rows(second, "mlb")[0]["score"] == "Away 1, Home 2"


def test_the_reads_are_reset_when_a_source_raises(espn, monkeypatch):
    def fail(*_args, **_kwargs):
        raise ValueError("stop")

    monkeypatch.setattr(connector, "_fetch_all_schedules", fail)
    with pytest.raises(ValueError):
        connector._board_read("mlb", "2026-12-22")
    assert _espn_base.scoreboard_pages.get() is None
    monkeypatch.setattr(soccer, "get_daily_schedule", fail)
    with pytest.raises(ValueError):
        connector._soccer_games("2026-12-22")
    assert football.daily_schedule_notes.get() is None


def test_a_soccer_match_whose_source_is_unknown_shows_no_score(espn, monkeypatch):
    event = {"status": "delayed", "competition": {"name": "Premier League"}, "start_time": "2026-12-22T15:00Z",
             "competitors": [{"qualifier": "home", "team": {"name": "Home"}, "score": 1},
                             {"qualifier": "away", "team": {"name": "Away"}, "score": 0}]}  # fmt: skip
    monkeypatch.setattr(soccer, "get_daily_schedule", lambda **_kw: {"status": True, "data": {"events": [event]}})
    games, _warnings = connector._soccer_games("2026-12-22")
    assert games[0]["_board"] == {"source": "espn", "scores": {"home": None, "away": None}, "started": False}
    assert "score" not in connector._board_row(games[0], True, ZoneInfo("UTC"), [])


def test_two_soccer_matches_under_one_id_on_different_days_are_said(espn):
    other = soccer_match(start="2026-12-23T20:00Z")
    espn["soccer"]["all"] = {"events": [soccer_match(), other], "leagues": [{"id": "700"}]}
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert len(data["events"]) == 1
    assert data["warnings"] == ["1 of 33 competitions sent an incomplete list (premier-league)"]


# --- Asked: an undated board in Tokyo after 16:00 lists none of the night's US games.


def test_an_undated_board_keeps_after_on_the_callers_own_day(espn, monkeypatch):
    moment = datetime.fromisoformat("2026-12-23T17:00").replace(tzinfo=ZoneInfo("Asia/Tokyo"))  # 03:00 Eastern

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)

    monkeypatch.setattr(connector, "datetime", Clock)
    espn["pages"]["nba"] = {"events": [espn_event("1", "Utah Jazz", "Miami Heat", "2026-12-23T00:00Z", "STATUS_FINAL", "Final", ("98", "101"))]}
    data = board(timezone="Asia/Tokyo", after="16:00")["data"]
    assert data["date"] == "2026-12-22" and data["count"] == 0  # it ended at about 11:30 in Tokyo, before 16:00
    assert data["counts_cover"].startswith(
        "every game on ESPN's schedule for 2026-12-22, which follows the US Eastern date, that start at or after "
        "16:00 Asia/Tokyo on 2026-12-23,"
    )


def test_an_openfootball_score_that_is_not_a_whole_number_is_not_sent(espn):
    espn["soccer"]["openfootball"] = {"en.1": {"matches": [
        {"date": "2026-12-22", "team1": "London", "team2": "York", "score": {"ft": ["2", 1.5]}}]}}  # fmt: skip
    result = board(date="2026-12-22")
    assert rows(result, "Premier League")[0]["score"] == "London 2, York (no score sent)"


def test_games_not_read_from_a_scoreboard_page_show_only_plain_scores(espn, monkeypatch):
    game = {"event_id": "1", "status": "closed", "start_time": "2026-12-22T20:00Z",
            "away": {"name": "Away", "score": "N/A"}, "home": {"name": "Home", "score": 3}}  # fmt: skip
    monkeypatch.setattr(connector, "_fetch_all_schedules", lambda _leagues, _date: ([game], []))
    games, _problems, state = connector._board_read("mlb", "2026-12-22")
    assert state == "ok"
    assert games[0]["_board"] == {"source": "", "scores": {"home": "3", "away": None}, "started": False}


# --- Finding: an in-play phase the status map does not name (a shootout, overtime) lost its score and clock.


@pytest.mark.parametrize("after", [None, "23:00"])
@pytest.mark.parametrize("name, period, detail", [("STATUS_END_OF_REGULATION", 3, "End of Regulation"),
                                                  ("STATUS_OVERTIME", 4, "OT"), ("STATUS_SHOOTOUT", 5, "Shootout")])  # fmt: skip
def test_an_unnamed_phase_espn_says_is_under_way_is_live(espn, name, period, detail, after):
    event = espn_event("1", "Seattle Kraken", "Vancouver Canucks", "2026-01-03T03:30Z", name, detail, ("3", "3"))
    for level in (event, event["competitions"][0]):
        level["status"] = {"type": {"name": name, "state": "in", "completed": False, "shortDetail": detail}, "period": period}
    espn["pages"]["nhl"] = {"events": [event]}
    result = board(sport="nhl", date="2026-01-02", **({"after": after} if after else {}))
    row = rows(result, "nhl")[0]
    assert (row["status"], row["score"], row["clock"]) == ("live", "Seattle Kraken 3, Vancouver Canucks 3", detail)
    assert "warnings" not in result["data"]


@pytest.mark.parametrize("state, completed", [("post", True), ("in", True), ("in", None), ("pre", False)])
def test_an_unnamed_phase_not_under_way_is_not_made_live(espn, state, completed):
    event = espn_event("1", "Seattle Kraken", "Vancouver Canucks", "2026-01-03T03:30Z", "STATUS_SHOOTOUT", "Shootout", ("3", "3"))
    for level in (event, event["competitions"][0]):
        level["status"] = {"type": {"name": "STATUS_SHOOTOUT", "state": state, "completed": completed}, "period": 5}
    espn["pages"]["nhl"] = {"events": [event]}
    assert rows(board(sport="nhl", date="2026-01-02"), "nhl")[0]["status"] == "STATUS_SHOOTOUT"


def test_a_delayed_game_that_began_is_not_made_live(espn):
    event = stopped("1", "Toronto Blue Jays", "Chicago White Sox", "STATUS_DELAYED", "Delayed", ("1", "0"), period=2)
    event["competitions"][0]["status"]["type"].update(state="in", completed=False)
    espn["pages"]["mlb"] = {"events": [event]}
    assert rows(board(sport="mlb", date="2026-04-02"), "mlb")[0]["status"] == "delayed"


def test_play_began_reads_a_period_score_on_either_side():
    event = espn_event("1", "Away", "Home", "2026-12-22T20:00Z", "STATUS_DELAYED")
    assert _espn_base.play_began(event) is False
    event["competitions"][0]["competitors"][1]["linescores"] = [{"value": 0}]  # the second side only
    assert _espn_base.play_began(event) is True


def test_an_unnamed_phase_is_read_from_the_competition_first(espn):
    event = espn_event("1", "Seattle Kraken", "Vancouver Canucks", "2026-01-03T03:30Z", "STATUS_SHOOTOUT", "Shootout", ("3", "3"))
    event["status"] = {"type": {"name": "STATUS_SHOOTOUT", "state": "pre", "completed": False}}
    event["competitions"][0]["status"] = {"type": {"name": "STATUS_SHOOTOUT", "state": "in", "completed": False}, "period": 5}
    espn["pages"]["nhl"] = {"events": [event]}
    assert rows(board(sport="nhl", date="2026-01-02"), "nhl")[0]["status"] == "live"


def test_a_days_scoreboards_are_read_without_pausing_between_leagues(monkeypatch):
    limiter = _espn_base.RateLimiter(_espn_base._espn_rate_limiter.max_tokens, _espn_base._espn_rate_limiter.refill_rate)
    waits = []
    monkeypatch.setattr(_espn_base.time, "sleep", lambda seconds: waits.append(seconds) or limiter.__setattr__("tokens", 1))
    for _ in connector.SCOREBOARD_SPORTS:
        limiter.acquire()
    assert waits == []
    for _ in range(5):
        limiter.acquire()
    assert waits, "a longer run of reads is still paced"


def test_the_leagues_of_a_day_are_read_side_by_side_and_kept_in_order(monkeypatch):
    sports = sorted(connector.SCOREBOARD_SPORTS)
    together = threading.Barrier(len(sports), timeout=5)

    def fetch(sport, date, warnings):
        together.wait()
        if sport == "nhl":
            raise RuntimeError("HTTP 503")
        if sport == "cbb":
            warnings.append("cbb was read only in part")
        return [{"sport": sport}]

    monkeypatch.setattr(connector, "_fetch_schedule", fetch)
    incomplete = set()
    games, warnings = connector._fetch_all_schedules(sports, "2026-12-26", incomplete)
    assert [g["sport"] for g in games] == [s for s in sports if s != "nhl"]
    assert warnings == ["cbb was read only in part", "Failed to fetch nhl: HTTP 503"]
    assert incomplete == {"cbb", "nhl"}
