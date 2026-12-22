"""nfl.get_fantasy_projections: who to start, flex or pick up this week, and which injuries matter."""

import json

import pytest

from sports_skills import nfl
from sports_skills.cli import _REGISTRY
from sports_skills.nfl import _projections

TEAMS = {"8": "Detroit Lions", "12": "Kansas City Chiefs", "14": "Los Angeles Rams", "26": "Seattle Seahawks"}


def _player(name, position, team, projected=None, average=10.0, rostered=90.0, status="ACTIVE", week=16):
    stats = [{"id": "002026", "appliedAverage": average, "appliedTotal": 99.0}]
    if projected is not None:
        stats.append({"id": f"112026{week}", "appliedTotal": projected})
        stats.append({"id": f"012026{week}", "appliedTotal": 77.7})  # points scored, not projected
    return {
        "player": {
            "id": abs(hash(name)) % 10**6,
            "fullName": name,
            "defaultPositionId": {"QB": 1, "RB": 2, "WR": 3, "TE": 4, "K": 5, "D/ST": 16}[position],
            "proTeamId": int(team),
            "injuryStatus": status,
            "ownership": {"percentOwned": rostered},
            "stats": stats,
        }
    }


def _event(away, home, start="2026-12-27T18:00Z", status="not_started"):
    sides = [{"team": {"id": side, "name": TEAMS[side]}, "home_away": where} for side, where in ((home, "home"), (away, "away"))]
    return {"start_time": start, "status": status, "competitors": sides}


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
def served(monkeypatch):
    sent = []

    def serve(*players, week=16, events=None, state=None, error=None, schedule_error=None):
        def fetch(url, headers=None, **_):
            sent.append((url, json.loads(headers["x-fantasy-filter"]) if "x-fantasy-filter" in headers else None))
            if error and error in url:
                return None, {"error": True, "message": "HTTP 503 from ESPN"}
            body = {"players": list(players)} if "kona_player_info" in url else state or {"currentScoringPeriod": {"id": week}}
            return json.dumps(body).encode(), None

        def schedule(request):
            sent.append(("schedule", request["params"]))
            return schedule_error or {"events": [_event("14", "8"), _event("12", "26")] if events is None else events}

        monkeypatch.setattr(_projections, "_http_fetch", fetch)
        monkeypatch.setattr(_projections, "_get_schedule", schedule)
        monkeypatch.setattr(_projections, "_season", lambda: 2026)
        monkeypatch.setattr(_projections, "_cache_get", lambda _key: None)
        monkeypatch.setattr(_projections, "_cache_set", lambda *_args, **_kwargs: None)
        return sent

    return serve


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
    assert ("schedule", {"season": 2026, "week": 16}) in sent
    url, wanted = next(s for s in sent if "kona_player_info" in s[0])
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


def test_a_team_without_a_game_is_on_its_bye(served):
    served(*ROSTER, events=[_event("14", "8")])
    row = next(r for r in nfl.get_fantasy_projections()["data"]["players"] if r["name"] == "Samaje Perine")
    assert row["game"] == "bye week" and "start_time" not in row


def test_a_game_under_way_or_over_says_so(served):
    served(*ROSTER, events=[_event("14", "8", status="closed"), _event("12", "26")])
    first, *_ = nfl.get_fantasy_projections()["data"]["players"]
    assert first["game_status"] == "closed"


def test_the_ranking_stands_when_the_games_could_not_be_read(served):
    served(*ROSTER, schedule_error={"error": True, "message": "HTTP 503"})
    result = nfl.get_fantasy_projections()
    assert result["status"] is True and "game" not in result["data"]["players"][0]
    assert "games could not be read" in result["message"]


@pytest.mark.parametrize("error", ["kona_game_state", "kona_player_info"])
def test_a_source_that_fails_is_a_failure(served, error):
    served(*ROSTER, error=error)
    assert nfl.get_fantasy_projections()["status"] is False


@pytest.mark.parametrize("state", [{"currentScoringPeriod": {"id": 0}}, {"currentScoringPeriod": None}, {}, []])
def test_no_week_under_way_is_said(served, state):
    served(*ROSTER, state=state or {"x": 1})
    result = nfl.get_fantasy_projections()
    assert result["status"] is False and "week" in result["message"]


def test_a_projection_that_is_no_number_is_none(served):
    served(_player("Odd One", "RB", "8", "12"), _player("Fine", "RB", "8", 3.0), {"player": None}, "x")
    assert names(nfl.get_fantasy_projections()) == ["Fine"]


@pytest.mark.parametrize(
    "bad", [{"limit": 0}, {"limit": "x"}, {"max_rostered": 101}, {"max_rostered": "half"}, {"position": "goalie"}]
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
