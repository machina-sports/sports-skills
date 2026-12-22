"""The board view of a day's games, read through the real ESPN parsers from stubbed HTTP pages.

Every test serves raw ESPN JSON at ``urllib.request.urlopen`` and checks what a caller sees:
nothing raises, a failed or partial read is named, and a score appears only for a game that
was played.
"""

import io
import json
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
    assert result["data"]["counts_cover"].startswith("only the games ESPN returned")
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


def test_a_delay_before_the_first_pitch_has_no_score(espn):
    espn["pages"]["mlb"] = {"events": [
        espn_event("1", "Toronto Blue Jays", "Chicago White Sox", "2026-04-02T20:10Z", "STATUS_DELAYED", "Delayed", ("0", "0")),
        espn_event("2", "New York Yankees", "Boston Red Sox", "2026-04-02T20:10Z", "STATUS_RAIN_DELAY", "Rain Delay, Top 5th", ("2", "1")),
    ]}  # fmt: skip
    first, second = rows(board(sport="mlb", date="2026-04-02"), "mlb")
    assert (first.get("score"), first["clock"]) == (None, "Delayed")
    assert (second["score"], second["clock"]) == ("New York Yankees 2, Boston Red Sox 1", "Rain Delay, Top 5th")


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
    assert result["data"]["games"][0]["home"]["score"] == "0"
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


def test_the_daily_soccer_schedule_of_whole_pages_is_unchanged(espn):
    espn["soccer"]["all"] = {"events": [soccer_match(), soccer_match("10", home="Everton", away="Fulham")], "leagues": [{"id": "700"}]}
    data = soccer.get_daily_schedule(date="2026-12-22")["data"]
    assert "partial" not in data and "warnings" not in data
    assert [event["id"] for event in data["events"]] == ["9", "10"]
