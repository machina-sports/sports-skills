"""The points each NFL player scored himself, over a season or in a week.

"Who was their top scorer?" about the Packers of 2024 was answered with Jordan Love, 162 points: a web page had
counted his touchdown passes. Josh Jacobs led with 96.
"""

import pytest

from sports_skills import nfl
from sports_skills.nfl import _nflverse

pd = pytest.importorskip("pandas")

LOVE = {"player_name": "J.Love", "position": "QB", "passing_tds": 25, "passing_2pt_conversions": 2, "rushing_tds": 1}
JACOBS = {"player_name": "J.Jacobs", "position": "RB", "rushing_tds": 15, "receiving_tds": 1}
MCMANUS = {"player_name": "B.McManus", "position": "K", "fg_made": 20, "pat_made": 30, "fg_made_distance": 700}
OTHERS = {
    "player_name": "Every other way", "position": "CB", "special_teams_tds": 1, "def_tds": 2, "fumble_recovery_tds": 1,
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
