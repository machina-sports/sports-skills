"""nfl.get_fantasy_projections: who to start, flex or pick up this week, and which injuries matter."""

import contextlib
import io
import json
import sys
import urllib.error
import urllib.request
import zlib
from pathlib import Path

import pytest

from sports_skills import _espn_base, cli, nfl
from sports_skills.cli import _REGISTRY, _param_type, _parse_cli_kwargs
from sports_skills.nfl import _projections

TEAMS = {"8": "Detroit Lions", "12": "Kansas City Chiefs", "14": "Los Angeles Rams", "26": "Seattle Seahawks"}


def _player(name, position, team, projected=None, average=10.0, rostered=90.0, status="ACTIVE", week=16):
    stats = [{"id": "002026", "appliedAverage": average, "appliedTotal": 99.0}]
    if projected is not None:
        stats.append({"id": f"112026{week}", "appliedTotal": projected})
        stats.append({"id": f"012026{week}", "appliedTotal": 77.7})  # points scored, not projected
    return {
        "player": {
            "id": zlib.crc32(name.encode()),  # hash() differs in each run, and two players could share an id
            "fullName": name,
            "defaultPositionId": {"QB": 1, "RB": 2, "WR": 3, "TE": 4, "K": 5, "D/ST": 16}[position],
            "proTeamId": int(team),
            "injuryStatus": status,
            "ownership": {"percentOwned": rostered},
            "stats": stats,
        }
    }


def _event(away, home, start="2026-12-27T18:00Z", status="STATUS_SCHEDULED"):
    """A game as ESPN's scoreboard sends it."""
    sides = [{"team": {"id": side, "displayName": TEAMS[side]}, "homeAway": where} for side, where in ((home, "home"), (away, "away"))]
    return {"date": start, "status": {"type": {"name": status}}, "competitions": [{"date": start, "competitors": sides}]}


ROSTER = [
    _player("Jahmyr Gibbs", "RB", "8", 26.52, 29.47, 99.8),
    _player("Jared Goff", "QB", "8", 18.0, 17.0, 60.0),
    _player("Samaje Perine", "RB", "12", 15.1, 6.0, 26.2),
    _player("Kyren Williams", "RB", "14", 14.0, 15.0, 95.0, status="QUESTIONABLE"),
    _player("Mack Hollins", "WR", "26", 9.5, 7.0, 13.3),
    _player("Puka Nacua", "WR", "14", None, 20.0, 61.5, status="INJURY_RESERVE"),
    _player("Drake London", "WR", "26", 0.0, 16.0, 97.0, status="OUT"),
]


@pytest.fixture
def transport(monkeypatch):
    """ESPN's replies served at urlopen, nothing else stubbed: ``replies[kind]`` is JSON, bytes, or an HTTP error."""
    sent, replies = [], {}

    def urlopen(request, **_):
        url = request.full_url
        kind = "state" if "kona_game_state" in url else "players" if "kona_player_info" in url else "scoreboard"
        assert kind != "scoreboard" or "/sports/football/nfl/scoreboard?" in url
        wanted = request.get_header("X-fantasy-filter")
        sent.append((kind, url, json.loads(wanted) if wanted else None))
        body = replies[kind]
        if isinstance(body, Exception):
            raise body
        response = io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
        response.status, response.headers = 200, {}
        return response

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(type(_espn_base._espn_rate_limiter), "acquire", lambda _self: None)
    monkeypatch.setattr(_espn_base.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(_projections, "_season", lambda: 2026)
    monkeypatch.setattr(_espn_base, "_cache", {})
    return replies, sent


def _unavailable(url="https://espn"):
    return urllib.error.HTTPError(url, 503, "Service Unavailable", {}, None)


@pytest.fixture
def served(transport):
    replies, sent = transport

    def serve(*players, week=16, events=None, state=None, error=None, byes=()):
        replies["state"] = {"currentScoringPeriod": {"id": week}} if state is None else state
        replies["players"] = {"players": list(players)}
        games = [_event("14", "8"), _event("12", "26")] if events is None else events
        replies["scoreboard"] = {"week": {"teamsOnBye": [{"displayName": t} for t in byes]}, "events": games}
        if error:
            replies[error] = _unavailable()
        return sent

    return serve


def kinds(sent):
    return [kind for kind, _url, _wanted in sent]


def names(result):
    return [row["name"] for row in result["data"]["players"]]


def test_the_week_s_best_come_first_with_their_game(served):
    sent = served(*ROSTER)
    result = nfl.get_fantasy_projections()
    assert result["status"] is True
    assert result["data"]["players"][0] == {
        "name": "Jahmyr Gibbs",
        "position": "RB",
        "team": "Detroit Lions",
        "game": "vs Los Angeles Rams",
        "start_time": "2026-12-27T18:00Z",
        "projected_points": 26.5,
        "season_average": 29.5,
        "rostered_percent": 99.8,
    }
    assert names(result) == ["Jahmyr Gibbs", "Jared Goff", "Samaje Perine", "Kyren Williams", "Mack Hollins", "Drake London"]
    assert (result["data"]["season"], result["data"]["week"], result["data"]["scoring"]) == (2026, 16, "PPR")
    board = next(url for kind, url, _ in sent if kind == "scoreboard")
    assert "dates=2026" in board and "seasontype=2" in board and "week=16" in board
    url, wanted = next((url, wanted) for kind, url, wanted in sent if kind == "players")
    assert "/ffl/seasons/2026/" in url and "scoringPeriodId=16" in url
    assert "11202616" in wanted["players"]["filterStatsForTopScoringPeriodIds"]["additionalValue"]


def test_waiver_pickups_are_those_most_leagues_have_free(served):
    served(*ROSTER)
    result = nfl.get_fantasy_projections(max_rostered=50)
    assert names(result) == ["Samaje Perine", "Mack Hollins"]
    assert result["data"]["players"][0]["game"] == "at Seattle Seahawks"
    assert "at most 50% of ESPN leagues" in result["message"]


def test_waivers_are_not_all_quarterbacks(served):
    """Quarterbacks score most, so by points alone they filled the list."""
    passers = [_player(f"Passer {n}", "QB", "26", 20.0 - n, rostered=20.0) for n in range(5)]
    served(*passers, *ROSTER)
    result = nfl.get_fantasy_projections(max_rostered=50)
    assert names(result) == ["Passer 0", "Passer 1", "Passer 2", "Samaje Perine", "Mack Hollins"]
    assert "up to 3 for each position" in result["message"]
    assert len(names(nfl.get_fantasy_projections(max_rostered=50, position="QB"))) == 5


@pytest.mark.parametrize(
    "position, found",
    [("rb", ["Jahmyr Gibbs", "Samaje Perine", "Kyren Williams"]), ("FLEX", ["Jahmyr Gibbs", "Samaje Perine", "Kyren Williams", "Mack Hollins", "Drake London"]), ("QB", ["Jared Goff"]), ("DST", [])],
)
def test_a_position_or_the_flex(served, position, found):
    served(*ROSTER)
    assert names(nfl.get_fantasy_projections(position=position)) == found


def test_named_players_are_compared_even_without_a_projection(served):
    served(*ROSTER)
    result = nfl.get_fantasy_projections(players="kyren williams, Nacua, Somebody Else")
    assert names(result) == ["Kyren Williams", "Puka Nacua"]
    kyren, puka = result["data"]["players"]
    assert (kyren["projected_points"], kyren["injury_status"]) == (14.0, "questionable")
    assert (puka["projected_points"], puka["injury_status"]) == (None, "injury reserve")
    assert result["data"]["not_found"] == ["Somebody Else"]
    assert "Somebody Else" in result["message"]


def test_a_name_two_players_share_is_not_guessed(served):
    served(*ROSTER, _player("Caleb Williams", "QB", "26", 19.7))
    result = nfl.get_fantasy_projections(players="Williams, Gibbs")
    assert names(result) == ["Jahmyr Gibbs"]
    assert result["data"]["ambiguous"] == {"Williams": ["Caleb Williams", "Kyren Williams"]}


@pytest.mark.parametrize("name", ["Seahawks", "Seahawks defense", "seahawks D/ST"])
def test_a_team_defense_is_found_by_its_team(served, name):
    served(_player("Seahawks D/ST", "D/ST", "26", 8.0))
    assert names(nfl.get_fantasy_projections(players=name)) == ["Seahawks D/ST"]


@pytest.mark.parametrize("name", ["Ja'Marr Chase", "jamarr chase", "Ja’Marr Chase", "Chase"])
def test_a_name_is_found_however_it_is_typed(served, name):
    served(_player("Ja'Marr Chase", "WR", "12", 20.0))
    assert names(nfl.get_fantasy_projections(players=name)) == ["Ja'Marr Chase"]


def test_a_full_name_is_not_ambiguous_with_a_longer_one(served):
    served(_player("Kenneth Walker", "RB", "12", 5.0), _player("Kenneth Walker III", "RB", "26", 19.5))
    assert names(nfl.get_fantasy_projections(players="Kenneth Walker")) == ["Kenneth Walker"]


def test_the_injuries_that_matter_are_the_most_rostered_hurt_players_first(served):
    served(*ROSTER)
    result = nfl.get_fantasy_projections(injured=True)
    assert names(result) == ["Drake London", "Kyren Williams"]  # injured reserve is not this week's news
    assert "quarterbacks, running backs, receivers, tight ends and kickers" in result["message"]


def test_those_who_will_miss_the_game_come_before_those_who_may(served):
    """A quarterback ruled out stood below ten better-known players who were only questionable."""
    served(
        _player("Star Questionable", "WR", "26", 18.0, rostered=99.0, status="QUESTIONABLE"),
        _player("Passer Out", "QB", "8", 0.0, rostered=58.7, status="OUT"),
        _player("Projected For None", "RB", "12", 0.0, rostered=97.0, status="QUESTIONABLE"),
        _player("Deep Doubtful", "RB", "14", 4.2, rostered=5.0, status="DOUBTFUL"),
    )
    result = nfl.get_fantasy_projections(injured=True)
    assert names(result) == ["Projected For None", "Passer Out", "Deep Doubtful", "Star Questionable"]
    assert "not expected to play first" in result["message"]


def test_a_schedule_short_of_games_shows_no_bye(served):
    """One game read is not the week: Kansas City is not on a bye because its game is missing."""
    served(*ROSTER, events=[_event("14", "8")], byes=["Kansas City Chiefs"])
    result = nfl.get_fantasy_projections()
    row = next(r for r in result["data"]["players"] if r["name"] == "Samaje Perine")
    assert row["game"] == "could not be read" and "start_time" not in row
    assert "games of Kansas City Chiefs, Seattle Seahawks could not be read" in result["message"]


def test_a_game_under_way_or_over_says_so(served):
    served(*ROSTER, events=[_event("14", "8", status="STATUS_FINAL"), _event("12", "26")])
    first, *_ = nfl.get_fantasy_projections()["data"]["players"]
    assert first["game_status"] == "closed"


def test_the_ranking_stands_when_the_games_could_not_be_read(served):
    served(*ROSTER, error="scoreboard")
    result = nfl.get_fantasy_projections()
    assert result["status"] is True and result["data"]["players"][0]["game"] == "could not be read"
    assert "games could not be read" in result["message"]


@pytest.mark.parametrize("error", ["state", "players"])
def test_a_source_that_fails_is_a_failure(served, error):
    served(*ROSTER, error=error)
    assert nfl.get_fantasy_projections()["status"] is False


@pytest.mark.parametrize(
    "state", [{"currentScoringPeriod": {"id": 0}}, {"currentScoringPeriod": {"id": 19}}, {"currentScoringPeriod": None}]
)
def test_no_week_under_way_is_said(served, state):
    served(*ROSTER, state=state)
    result = nfl.get_fantasy_projections()
    assert result["status"] is False and "week" in result["message"]


def test_a_projection_that_is_no_number_is_none(served):
    served(_player("Odd One", "RB", "8", "12"), _player("Fine", "RB", "8", 3.0), {"player": None}, "x")
    assert names(nfl.get_fantasy_projections()) == ["Fine"]


@pytest.mark.parametrize(
    "bad",
    [
        {"limit": 0},
        {"limit": 101},
        {"limit": "x"},
        {"max_rostered": 101},
        {"max_rostered": "half"},
        {"position": "goalie"},
        {"injured": "invalid"},
        {"injured": "maybe"},
        {"injured": 2},
    ],
)
def test_a_bad_option_is_refused_before_any_read(served, bad):
    sent = served(*ROSTER)
    assert nfl.get_fantasy_projections(**bad)["status"] is False and sent == []


def test_blank_options_count_as_left_out(served):
    served(*ROSTER)
    blank = nfl.get_fantasy_projections(players="", position="", max_rostered="", injured="", limit="")
    assert names(blank) == names(nfl.get_fantasy_projections())


@pytest.mark.parametrize("zero", [0, "0"])
def test_a_rostered_share_of_zero_counts_as_left_out(served, zero):
    """Callers fill an unused number with 0, and no player worth showing is on no roster at all."""
    served(*ROSTER)
    assert nfl.get_fantasy_projections(max_rostered=zero) == nfl.get_fantasy_projections()
    assert names(nfl.get_fantasy_projections(max_rostered=zero, injured=True)) == ["Drake London", "Kyren Williams"]


def test_the_limit_and_text_numbers(served):
    served(*ROSTER)
    assert names(nfl.get_fantasy_projections(limit="1", max_rostered="50")) == ["Samaje Perine"]
    assert names(nfl.get_fantasy_projections(injured="false", limit=1)) == ["Jahmyr Gibbs"]


def test_the_command_line_and_the_first_line_name_it():
    assert _REGISTRY["nfl"]["get_fantasy_projections"] == {
        "optional": ["players", "position", "max_rostered", "injured", "limit"]
    }
    first = nfl.get_fantasy_projections.__doc__.splitlines()[0]
    for word in ("start", "flex", "waivers", "max_rostered=50", "injured=true"):
        assert word in first


# Replies ESPN sent for weeks 16 and 10 of 2026, trimmed to the fields read, served at the transport.
REAL = json.loads((Path(__file__).parent / "fixtures" / "espn_fantasy_2026.json").read_text())


@pytest.fixture
def espn(transport):
    """ESPN's own replies for a week, any of them replaced: ``espn(week=10, scoreboard=b"[]")``."""
    replies, sent = transport

    def serve(week=16, **given):
        replies.update(state=REAL[f"state{week}"], players=REAL[f"players{week}"], scoreboard=REAL[f"scoreboard{week}"])
        replies.update(given)
        return sent

    return serve


@pytest.mark.parametrize("week", [1, 18])
def test_the_first_and_last_weeks_are_projected(served, week):
    served(_player("Fine", "RB", "8", 3.0, week=week), week=week)
    result = nfl.get_fantasy_projections()
    assert result["status"] is True and result["data"]["week"] == week and names(result) == ["Fine"]


def test_a_limit_of_100_is_taken(served):
    served(*[_player(f"Back {n}", "RB", "8", 200.0 - n) for n in range(101)])
    assert len(names(nfl.get_fantasy_projections(limit=100))) == 100


def test_a_share_at_the_cap_is_under_it(served):
    served(_player("At", "RB", "8", 5.0, rostered=50.0), _player("Over", "RB", "8", 6.0, rostered=50.01))
    assert names(nfl.get_fantasy_projections(max_rostered=50)) == ["At"]


@pytest.mark.parametrize("value", [True, "true", "TRUE", "1", 1, "yes"])
def test_injured_takes_the_usual_true_forms(served, value):
    served(*ROSTER)
    assert names(nfl.get_fantasy_projections(injured=value)) == ["Drake London", "Kyren Williams"]


@pytest.mark.parametrize("value", [False, "false", "0", 0, "no"])
def test_injured_takes_the_usual_false_forms(served, value):
    served(*ROSTER)
    assert names(nfl.get_fantasy_projections(injured=value)) == names(nfl.get_fantasy_projections())


def test_injured_is_a_flag_on_the_command_line():
    assert _parse_cli_kwargs(["--injured"]) == {"injured": True}
    assert _parse_cli_kwargs(["--injured=false"]) == {"injured": "false"}  # read, or refused, by the command
    assert _param_type("injured") == "boolean"


def _command_line(capsys, monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["sports-skills", "nfl", "get_fantasy_projections", *args])
    with pytest.raises(SystemExit) if "--injured=" in args else contextlib.nullcontext():
        cli.main()
    return json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("args", [["--injured"], ["--injured=true"], ["--injured=1"], ["--injured=yes"], ["--injured", " true "]])
def test_the_injured_flag_on_the_command_line(served, capsys, monkeypatch, args):
    served(*ROSTER)
    assert names(_command_line(capsys, monkeypatch, *args)) == ["Drake London", "Kyren Williams"]


@pytest.mark.parametrize("args", [["--injured=false"], ["--injured=0"], ["--injured", "no"]])
def test_injured_off_on_the_command_line(served, capsys, monkeypatch, args):
    served(*ROSTER)
    assert names(_command_line(capsys, monkeypatch, *args)) == names(nfl.get_fantasy_projections())


@pytest.mark.parametrize("args", [["--injured=maybe"], ["--injured=2"], ["--injured", "oops"], ["--injured="]])
def test_an_injured_value_that_is_no_boolean_is_refused_on_the_command_line(served, capsys, monkeypatch, args):
    sent = served(*ROSTER)
    result = _command_line(capsys, monkeypatch, *args)
    assert result["status"] is False and "true or false" in result["message"] and sent == []


def test_no_projection_is_below_a_negative_one(served):
    served(_player("Puka Nacua", "WR", "14", None, rostered=61.5), _player("Seahawks D/ST", "D/ST", "26", -2.0))
    result = nfl.get_fantasy_projections(players="Puka Nacua, Seahawks D/ST")
    assert names(result) == ["Seahawks D/ST", "Puka Nacua"]


def test_a_questionable_player_without_a_projection_is_not_expected_to_play(served):
    served(
        _player("Questionable Plays", "WR", "26", 10.0, rostered=99.0, status="QUESTIONABLE"),
        _player("Questionable Unprojected", "RB", "8", None, rostered=50.0, status="QUESTIONABLE"),
        _player("Out", "QB", "8", 0.0, rostered=10.0, status="OUT"),
    )
    result = nfl.get_fantasy_projections(injured=True)
    assert names(result) == ["Questionable Unprojected", "Out", "Questionable Plays"]


def test_a_second_ask_is_answered_from_what_was_read(espn):
    sent = espn()
    first = nfl.get_fantasy_projections()
    assert kinds(sent) == ["state", "players", "scoreboard"]
    assert "could not be read" not in first["message"]  # week 16 has no bye, and ESPN sends no bye list
    assert nfl.get_fantasy_projections() == first and len(sent) == 3


def test_cut_offs_use_espn_s_own_share_not_the_rounded_one(espn):
    espn()
    assert "Reggie Virgil" not in names(nfl.get_fantasy_projections(max_rostered=1))  # 1.04%, shown 1.0
    assert "Colby Parkinson" not in names(nfl.get_fantasy_projections(max_rostered=7, position="TE"))  # 7.03%
    rbs = nfl.get_fantasy_projections(max_rostered=99, position="RB")
    assert "Chuba Hubbard" not in names(rbs)  # 99.03%
    assert all(row["rostered_percent"] <= 99 for row in rbs["data"]["players"])


def test_the_order_uses_espn_s_own_projection_not_the_rounded_one(espn):
    espn()
    best = nfl.get_fantasy_projections(limit=4)
    assert names(best) == ["Jahmyr Gibbs", "Tony Pollard", "Fernando Mendoza", "Cam Ward"]  # 20.843 over 20.821
    assert best["data"]["players"][3]["projected_points"] == 20.8
    ranked = names(nfl.get_fantasy_projections(limit=100))
    for higher, lower in [("Cam Ward", "Josh Allen"), ("Caleb Williams", "Justin Jefferson"), ("Ashton Jeanty", "Chuba Hubbard")]:
        assert ranked.index(higher) < ranked.index(lower)


@pytest.mark.parametrize("reply", [b"[]", b"null", b"{}", b'{"events": []}', b'{"events": {}}', pytest.param(_unavailable(), id="unavailable")])
def test_a_schedule_that_cannot_be_read_leaves_the_games_unknown_and_is_read_again(espn, reply):
    sent = espn(scoreboard=reply)
    result = nfl.get_fantasy_projections(limit=1)
    assert result["status"] is True and result["data"]["players"][0]["game"] == "could not be read"
    assert "games could not be read" in result["message"]
    espn()
    assert nfl.get_fantasy_projections(limit=1)["data"]["players"][0]["game"] == "vs New York Giants"
    assert kinds(sent).count("scoreboard") == 2 + 2 * isinstance(reply, Exception)  # a 503 is tried three times


WEEK10 = "D'Andre Swift, Jonah Coleman, Jahmyr Gibbs, Jaxon Smith-Njigba"


def test_a_bye_is_what_espn_lists_when_every_team_is_accounted_for(espn):
    espn(week=10)  # 14 games and Chicago, Denver, Philadelphia and Tampa Bay on a bye
    result = nfl.get_fantasy_projections(players=WEEK10)
    games = {row["name"]: row["game"] for row in result["data"]["players"]}
    assert games == {
        "D'Andre Swift": "bye week",
        "Jonah Coleman": "bye week",
        "Jahmyr Gibbs": "vs New England Patriots",
        "Jaxon Smith-Njigba": "at Las Vegas Raiders",
    }
    assert "could not be read" not in result["message"]


def _short(board, drop):
    return {**board, "events": [e for e in board["events"] if drop not in json.dumps(e)]}


@pytest.mark.parametrize(
    "board",
    [
        _short(REAL["scoreboard10"], "Seattle Seahawks"),  # a game missing
        {**REAL["scoreboard10"], "events": REAL["scoreboard10"]["events"][:-1] + [{}]},  # a game unreadable
        {**REAL["scoreboard10"], "events": [{}]},
        {"events": REAL["scoreboard10"]["events"]},  # no bye list
        {**REAL["scoreboard10"], "events": REAL["scoreboard10"]["events"] + REAL["scoreboard10"]["events"][:1]},
        {**REAL["scoreboard10"], "partial": True},  # every team there, but ESPN says the page is not all
    ],
)
def test_no_bye_from_a_schedule_short_of_the_week(espn, board):
    sent = espn(week=10, scoreboard=board)
    for _ in range(2):  # kept like any schedule read, and still no bye
        result = nfl.get_fantasy_projections(players=WEEK10)
        games = {row["name"]: row["game"] for row in result["data"]["players"]}
        assert games["D'Andre Swift"] == games["Jonah Coleman"] == "could not be read"
        assert "bye week" not in games.values()
        assert "does not account for every team" in result["message"]
    assert kinds(sent).count("scoreboard") == 1


UNREADABLE = "ESPN fantasy's reply could not be read"


@pytest.mark.parametrize(
    "kind, reply",
    [
        ("state", {}),
        ("state", []),
        ("state", b"null"),
        ("state", {"other": 1}),
        ("state", {"currentScoringPeriod": [16]}),
        ("players", {}),
        ("players", {"other": 1}),
        ("players", {"players": []}),
        ("players", {"players": None}),
        ("players", {"players": 3}),
    ],
)
def test_a_reply_without_its_data_is_an_error_and_is_read_again(espn, kind, reply):
    sent = espn(**{kind: reply})
    assert nfl.get_fantasy_projections() == {"status": False, "data": None, "message": UNREADABLE}
    espn()
    assert names(nfl.get_fantasy_projections(limit=1)) == ["Jahmyr Gibbs"]
    assert kinds(sent).count(kind) == 2


def test_a_malformed_player_field_is_left_out_not_a_crash(espn):
    first, *others = REAL["players16"]["players"]
    odd = {"player": {**first["player"], "ownership": "lots", "stats": 3}}
    espn(players={"players": [odd, *others]})
    result = nfl.get_fantasy_projections(players="Jahmyr Gibbs")
    assert result["data"]["players"][0]["rostered_percent"] is None
    assert result["data"]["players"][0]["projected_points"] is None


@pytest.mark.parametrize(
    "asked, found",
    [
        ("Marvin Harrison Sr.", []),
        ("Joe Milton II", []),
        ("marvin harrison jr", ["Marvin Harrison Jr."]),
        ("Joe Milton III.", ["Joe Milton III"]),
        ("Kenneth Walker", ["Kenneth Walker III"]),
    ],
)
def test_a_suffix_given_must_be_the_player_s(espn, asked, found):
    espn()
    result = nfl.get_fantasy_projections(players=asked)
    assert names(result) == found
    assert result["data"].get("not_found", []) == ([] if found else [asked])


def test_a_player_espn_lists_twice_is_shown_once(espn):
    players = REAL["players16"]["players"]
    espn(players={"players": [players[0], *players, players[0]]})
    shown = names(nfl.get_fantasy_projections(limit=100))
    assert len(shown) == len(set(shown)) and shown.count("Jahmyr Gibbs") == 1
