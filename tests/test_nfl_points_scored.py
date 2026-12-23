"""The points each NFL player scored himself, over a season or in a week.

"Who was their top scorer?" about the Packers of 2024 was answered with Jordan Love, 162 points: a web page had
counted his touchdown passes. Josh Jacobs led with 96.
"""

import json
import time

import pytest

from sports_skills import _espn_base, nfl
from sports_skills.nfl import _nflverse

pd = pytest.importorskip("pandas")

LOVE = {"player_name": "J.Love", "player_display_name": "Jordan Love", "position": "QB", "passing_tds": 25, "passing_2pt_conversions": 2, "rushing_tds": 1}
JACOBS = {"player_name": "J.Jacobs", "player_display_name": "Josh Jacobs", "position": "RB", "rushing_tds": 15, "receiving_tds": 1}
MCMANUS = {"player_name": "B.McManus", "player_display_name": "Brandon McManus", "position": "K", "fg_made": 20, "pat_made": 30, "fg_made_distance": 700}
OTHERS = {
    "player_name": "Every other way", "player_display_name": "Every other way", "position": "CB", "special_teams_tds": 1, "def_tds": 2, "fumble_recovery_tds": 1,
    "pt_return_tds": 3, "rushing_2pt_conversions": 1, "receiving_2pt_conversions": 1, "def_2pt_made": 1, "def_safeties": 1,
}  # fmt: skip


@pytest.fixture
def season(monkeypatch):
    rows = [{"player_id": str(n), "recent_team": "GB", "season": 2024, **row} for n, row in enumerate([LOVE, OTHERS, MCMANUS, JACOBS])]
    monkeypatch.setattr(_nflverse, "_load_provider", lambda: ("test", None))
    monkeypatch.setattr(_nflverse, "_load_player_stats", lambda *_: pd.DataFrame(rows))


def test_a_touchdown_pass_is_the_scorers_and_not_the_passers(season):
    result = nfl.get_nflverse_player_stats(season=2024, team="GB", sort_by="points_scored", fields="points_scored")
    assert result["status"] is True, result
    points = [(row["player_name"], row["stats"]["points_scored"]) for row in result["data"]["players"]]
    # A punt returned for a touchdown is counted under the punter too (pt_return_tds): those are not his points.
    assert points == [("J.Jacobs", 96), ("B.McManus", 90), ("Every other way", 32), ("J.Love", 6)]


def test_rows_without_scoring_columns_have_no_points():
    assert "points_scored" not in _nflverse._normalize_player_stats_row({"player_id": "1", "targets": 3})["stats"]


@pytest.mark.parametrize("week", [0, "0", "", None])
def test_no_week_is_the_whole_season(season, week):
    """A caller that fills in every parameter sends week 0 for "no week". The NFL has none."""
    result = _nflverse.get_nflverse_player_stats({"params": {"season": 2024, "week": week, "player_id": "", "position": "", "summary_level": "reg"}})
    assert [row["player_name"] for row in result.get("players", [])] == ["J.Love", "Every other way", "B.McManus", "J.Jacobs"], result
    assert result["week"] is None


TEAMS = {"sports": [{"leagues": [{"teams": [{"team": {"id": "9", "abbreviation": "GB", "name": "Packers"}}]}]}]}
STATS = {"splits": {"categories": [{"displayName": "Scoring", "stats": [{"name": "totalPoints", "displayName": "Total Points", "displayValue": "460"}]}]}}


@pytest.fixture
def espn(monkeypatch):
    def fetch(url, **_):
        path = url.split("?")[0]
        reply = STATS if path.endswith("/statistics") else TEAMS if path.endswith("/nfl/teams") else {"displayName": "Green Bay Packers"}
        return json.dumps(reply).encode(), None

    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    monkeypatch.setattr(_espn_base, "_cache_get", lambda key: None)
    monkeypatch.setattr(_espn_base, "_cache_set", lambda *a, **k: None)


def _game(team, name, week=1, season_type="REG", **scored):
    return {"player_id": name, "player_display_name": name, "team": team, "week": week, "season_type": season_type, **dict.fromkeys(_nflverse._POINTS, 0), **scored}


#: One row a player and game, as nflverse has them. Its season rows file all of a traded player's games under his last team.
GAMES = [
    _game("GB", "Jordan Love", passing_tds=25, rushing_tds=1), _game("GB", "Josh Jacobs", rushing_tds=9),
    _game("GB", "Josh Jacobs", 2, rushing_tds=6, receiving_tds=1), _game("GB", "Brandon McManus", 2, fg_made=20, pat_made=30),
    _game("GB", "Brayden Narveson", fg_made=12, pat_made=16), _game("TEN", "Brayden Narveson", 9, fg_made=30),
    _game("SF", "Brandon McManus", 9, fg_made=30), _game("GB", "Jordan Love", 20, "POST", rushing_tds=2),
]  # fmt: skip


@pytest.fixture
def games(monkeypatch):
    asked = []
    monkeypatch.setattr(_nflverse, "_load_provider", lambda: ("test", None))
    monkeypatch.setattr(_nflverse, "_load_player_stats", lambda *a: asked.append(a[2:]) or pd.DataFrame(GAMES))
    return asked


@pytest.mark.parametrize("team", ["9", "GB", "Packers"])
def test_a_teams_stats_name_who_scored_the_most_himself_for_it(games, espn, team):
    data = nfl.get_team_stats(team_id=team, season_year=2024)["data"]
    assert data["top_scorers"].startswith("Josh Jacobs 96, Brandon McManus 90, Brayden Narveson 52 (")
    assert "in the 2024 regular season through week 2: a touchdown pass is the catcher's" in data["top_scorers"]
    assert games == [(2024, "week")]
    assert data["categories"]


class _Polars:
    """nflreadpy's own frame, as far as the top scorers need it."""

    def __init__(self, rows):
        self.rows = rows

    def filter(self, **want):
        return _Polars([row for row in self.rows if all(row[name] == value for name, value in want.items())])

    def to_dicts(self):
        return self.rows

    def to_pandas(self):
        raise AssertionError("the whole league was converted for one team")


def test_only_the_teams_rows_are_converted(espn, monkeypatch):
    """Four questions at once on one processor took the four seconds, half of them for the conversion to pandas."""
    provider = type("nflreadpy", (), {"load_player_stats": staticmethod(lambda seasons, summary_level: _Polars(GAMES))})
    monkeypatch.setattr(_nflverse, "_load_provider", lambda: ("nflreadpy", provider))
    scorers = nfl.get_team_stats(team_id="GB", season_year=2024)["data"]["top_scorers"]
    assert scorers.startswith("Josh Jacobs 96, Brandon McManus 90, Brayden Narveson 52 (") and "through week 2:" in scorers


def test_the_playoffs_have_their_own_top_scorers(games, espn):
    scorers = nfl.get_team_stats(team_id="GB", season_year=2024, season_type=3)["data"]["top_scorers"]
    assert scorers.startswith("Jordan Love 12 (") and "2024 playoffs through week 20:" in scorers


def test_everyone_level_with_the_third_is_named(espn, monkeypatch):
    rows = [_game("GB", f"Player {n}", rushing_tds=tds) for n, tds in enumerate((5, 4, 1, 1, 0))]
    monkeypatch.setattr(_nflverse, "_load_provider", lambda: ("test", None))
    monkeypatch.setattr(_nflverse, "_load_player_stats", lambda *_: pd.DataFrame(rows))
    assert nfl.get_team_stats(team_id="GB", season_year=2024)["data"]["top_scorers"].startswith("Player 0 30, Player 1 24, Player 2 6, Player 3 6 (")


def _fails(*_):
    raise ConnectionError("down")


def _renamed(*_):
    return pd.DataFrame([_game("GB", "A", rushing_tds=1)]).rename(columns={"player_display_name": "name"})


def _no_field_goals(*_):
    return pd.DataFrame(GAMES).drop(columns="fg_made")


@pytest.mark.parametrize(
    "load", [_fails, lambda *_: time.sleep(5), lambda *_: pd.DataFrame([_game("SF", "A", rushing_tds=1)]), _renamed, _no_field_goals],
    ids=["down", "hangs", "no rows", "other columns", "no field goals"],
)
def test_the_stats_come_without_top_scorers_that_cannot_be_read(espn, monkeypatch, load):
    monkeypatch.setattr(_nflverse, "_load_provider", lambda: ("test", None))
    monkeypatch.setattr(_nflverse, "_load_player_stats", load)
    monkeypatch.setattr(_nflverse, "_TOP_SCORERS_SECONDS", 0.2, raising=False)
    start = time.monotonic()
    data = nfl.get_team_stats(team_id="GB", season_year=2024)["data"]
    assert data["categories"] and "top_scorers" not in data
    assert time.monotonic() - start < 2


def test_a_download_that_stalls_once_is_asked_again(espn, monkeypatch):
    """One download in 60 took eight seconds, the others 0.15."""
    asked = []

    def load(*_):
        asked.append(1)
        if len(asked) == 1:
            time.sleep(3)
        return pd.DataFrame(GAMES)

    monkeypatch.setattr(_nflverse, "_load_provider", lambda: ("test", None))
    monkeypatch.setattr(_nflverse, "_load_player_stats", load)
    monkeypatch.setattr(_nflverse, "_TOP_SCORERS_SECONDS", 1)
    start = time.monotonic()
    assert nfl.get_team_stats(team_id="GB", season_year=2024)["data"]["top_scorers"].startswith("Josh Jacobs 96, ")
    assert time.monotonic() - start < 2 and len(asked) == 2


def test_a_team_list_that_hangs_does_not_hold_the_stats(games, espn, monkeypatch):
    """With the id given, only the top scorers need ESPN's team list. It was read with no limit: 17 seconds and more."""
    whole, limits = _espn_base._http_fetch, []

    def fetch(url, **kwargs):
        if url.split("?")[0].endswith("/nfl/teams"):
            limits.append(_espn_base._request_deadline.get())
            raise TimeoutError("ESPN read budget exhausted")
        return whole(url, **kwargs)

    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    data = nfl.get_team_stats(team_id="9", season_year=2024)["data"]
    assert data["categories"] and "top_scorers" not in data
    assert limits and limits[0] - time.monotonic() <= 3
    assert games == []
