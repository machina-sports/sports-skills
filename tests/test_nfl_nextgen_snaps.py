"""Tests for the nflverse Next Gen Stats, snap count and pass-rate-over-expected commands.

No network: a fake provider hands back small pandas frames in the upstream column layout.
"""

import pytest

from sports_skills.nfl import _nflverse

pd = pytest.importorskip("pandas")


def _ngs_passing():
    rows = [
        # week 0 is nflverse's regular-season total
        (0, "Drake Maye", "NE", 492, 9.03, 9.11, 2.97, "00-0039851"),
        (0, "Dak Prescott", "DAL", 600, 4.60, 8.33, 2.82, "00-0033077"),
        (0, "Brady Cook", "NYJ", 153, -9.45, 5.40, 2.57, "00-0040398"),
        (5, "Drake Maye", "NE", 30, 12.5, 8.0, 2.9, "00-0039851"),
    ]
    return pd.DataFrame(
        [
            {
                "season": 2025, "season_type": "REG", "week": week, "player_display_name": name,
                "player_position": "QB", "team_abbr": team, "attempts": attempts,
                "completion_percentage_above_expectation": cpoe, "avg_intended_air_yards": air,
                "avg_time_to_throw": ttt, "player_gsis_id": gsis,
            }
            for week, name, team, attempts, cpoe, air, ttt, gsis in rows
        ]
    )


def _snap(game_id, game_type, week, player, pfr_id, position, team, off, off_pct, st=0, st_pct=0.0):
    return {
        "game_id": game_id, "season": 2025, "game_type": game_type, "week": week, "player": player,
        "pfr_player_id": pfr_id, "position": position, "team": team, "opponent": "X",
        "offense_snaps": float(off), "offense_pct": off_pct, "defense_snaps": 0.0, "defense_pct": 0.0,
        "st_snaps": float(st), "st_pct": st_pct,
    }


def _snaps():
    return pd.DataFrame(
        [
            _snap("2025_01_HOU_LA", "REG", 1, "Kevin Dotson", "DotsKe00", "G", "LA", 60, 1.0, 5, 0.2),
            _snap("2025_01_HOU_LA", "REG", 1, "Puka Nacua", "NacuPu00", "WR", "LA", 38, 0.63),
            _snap("2025_01_HOU_LA", "REG", 1, "Nico Collins", "CollNi00", "WR", "HOU", 50, 0.91),
            _snap("2025_02_LA_TEN", "REG", 2, "Kevin Dotson", "DotsKe00", "G", "LA", 70, 1.0, 5, 0.2),
            _snap("2025_02_LA_TEN", "REG", 2, "Puka Nacua", "NacuPu00", "WR", "LA", 62, 0.89),
            _snap("2025_19_LA_CAR", "WC", 19, "Puka Nacua", "NacuPu00", "WR", "LA", 66, 1.0),
        ]
    )


def _pbp():
    plays = [
        # (week, season_type, posteam, xpass, pass); pass_oe = 100 * (pass - xpass)
        (1, "REG", "KC", 0.60, 1), (1, "REG", "KC", 0.50, 1), (2, "REG", "KC", 0.70, 0),
        (1, "REG", "BAL", 0.60, 0), (2, "REG", "BAL", 0.40, 0),
        (19, "POST", "BAL", 0.50, 1),
    ]
    frame = pd.DataFrame(
        [
            {"week": week, "season_type": season_type, "posteam": posteam, "xpass": xpass,
             "pass_oe": 100 * (passed - xpass)}
            for week, season_type, posteam, xpass, passed in plays
        ]
    )
    # Kickoffs, timeouts and the like carry no expected pass probability.
    undefined = pd.DataFrame([{"week": 1, "season_type": "REG", "posteam": "KC", "xpass": None, "pass_oe": None}])
    return pd.concat([frame, undefined], ignore_index=True)


class _FakeNflreadpy:
    def __init__(self):
        self.calls = []

    def load_nextgen_stats(self, seasons, stat_type):
        self.calls.append(("nextgen", seasons, stat_type))
        return _ngs_passing()

    def load_snap_counts(self, seasons):
        self.calls.append(("snaps", seasons))
        return _snaps()

    def load_pbp(self, seasons):
        self.calls.append(("pbp", seasons))
        return _pbp()


class _FakeNflDataPy:
    def __init__(self):
        self.calls = []

    def import_ngs_data(self, stat_type, years):
        self.calls.append(("nextgen", stat_type, years))
        return _ngs_passing()

    def import_snap_counts(self, years):
        self.calls.append(("snaps", years))
        return _snaps()


@pytest.fixture
def provider(monkeypatch):
    fake = _FakeNflreadpy()
    monkeypatch.setattr(_nflverse, "_load_provider", lambda: ("nflreadpy", fake))
    return fake


def _call(fn, **params):
    return fn({"params": params})


class TestNextgenStats:
    def test_defaults_to_season_totals(self, provider):
        out = _call(_nflverse.get_nflverse_nextgen_stats, stat_type="passing", season=2025)
        assert provider.calls == [("nextgen", [2025], "passing")]
        assert out["week"] is None and out["count"] == 3
        assert {p["stats"]["week"] for p in out["players"]} == {0}
        maye = out["players"][0]
        assert (maye["player_id"], maye["player_name"], maye["position"], maye["team"]) == (
            "00-0039851", "Drake Maye", "QB", "NE",
        )
        assert maye["stats"]["completion_percentage_above_expectation"] == 9.03
        assert maye["stats"]["avg_intended_air_yards"] == 9.11
        assert maye["stats"]["avg_time_to_throw"] == 2.97

    def test_week_selects_that_week(self, provider):
        out = _call(_nflverse.get_nflverse_nextgen_stats, stat_type="passing", season=2025, week=5)
        assert out["week"] == 5
        assert [p["stats"]["attempts"] for p in out["players"]] == [30]

    def test_min_attempts_sort_and_limit(self, provider):
        out = _call(
            _nflverse.get_nflverse_nextgen_stats,
            stat_type="passing", season=2025, min_attempts=200,
            sort_by="completion_percentage_above_expectation", limit=1,
        )
        assert [p["player_name"] for p in out["players"]] == ["Drake Maye"]
        assert out["total_rows"] == 2 and out["returned_rows"] == 1

    @pytest.mark.parametrize("params", [{}, {"stat_type": "defense"}])
    def test_invalid_stat_type_is_reported(self, provider, params):
        out = _call(_nflverse.get_nflverse_nextgen_stats, **params)
        assert out["error"] is True
        assert "passing, rushing, receiving" in out["message"]
        assert provider.calls == []

    def test_nfl_data_py_loader(self):
        fake = _FakeNflDataPy()
        _nflverse._load_nextgen_stats("nfl_data_py", fake, 2025, "rushing")
        assert fake.calls == [("nextgen", "rushing", [2025])]


class TestSnapCounts:
    def test_season_aggregate_per_player(self, provider):
        out = _call(_nflverse.get_nflverse_snap_counts, season=2025)
        assert out["summary_level"] == "reg" and out["count"] == 3
        nacua = next(p for p in out["players"] if p["pfr_player_id"] == "NacuPu00")
        # 38 + 62 of the Rams' 60 + 70 offensive snaps; the playoff game is left out
        assert nacua["player_name"] == "Puka Nacua"
        assert (nacua["games"], nacua["offense_snaps"], nacua["team_offense_snaps"]) == (2, 100, 130)
        assert nacua["offense_pct"] == 0.769
        # a teammate's 5 snaps at a 0.2 share put the team at 25 a game
        assert (nacua["st_snaps"], nacua["team_st_snaps"], nacua["st_pct"]) == (0, 50, 0.0)

    def test_team_totals_survive_the_position_filter(self, provider):
        out = _call(_nflverse.get_nflverse_snap_counts, season=2025, team="LAR", position="wr")
        assert out["team"] == "LA"
        assert [(p["player_name"], p["team_offense_snaps"]) for p in out["players"]] == [("Puka Nacua", 130)]

    def test_postseason_aggregate(self, provider):
        out = _call(_nflverse.get_nflverse_snap_counts, season=2025, summary_level="reg+post")
        nacua = next(p for p in out["players"] if p["pfr_player_id"] == "NacuPu00")
        assert (nacua["games"], nacua["offense_snaps"], nacua["team_offense_snaps"]) == (3, 166, 196)

    def test_week_returns_per_game_rows(self, provider):
        out = _call(_nflverse.get_nflverse_snap_counts, season=2025, week=1, sort_by="offense_snaps")
        assert out["summary_level"] == "week"
        assert [(p["player_name"], p["offense_snaps"], p["offense_pct"]) for p in out["players"]] == [
            ("Kevin Dotson", 60, 1.0), ("Nico Collins", 50, 0.91), ("Puka Nacua", 38, 0.63),
        ]
        assert out["players"][0]["game_id"] == "2025_01_HOU_LA"

    def test_unmatched_team_is_explained(self, provider):
        out = _call(_nflverse.get_nflverse_snap_counts, season=2025, team="ZZZ")
        assert out["count"] == 0
        assert out["warnings"] == ["team 'ZZZ' matched no rows"]

    def test_nfl_data_py_loader(self):
        fake = _FakeNflDataPy()
        _nflverse._load_snap_counts("nfl_data_py", fake, 2025)
        assert fake.calls == [("snaps", [2025])]


class TestPassRateOverExpected:
    def test_regular_season_mean_by_offense(self, provider):
        out = _call(_nflverse.get_nflverse_pass_rate_over_expected, season=2025)
        assert provider.calls == [("pbp", [2025])]
        assert out["season_type"] == "REG" and out["through_week"] is None
        # sorted by pass rate over expected; the playoff play and the undefined play are left out
        assert out["teams"] == [
            {"team": "KC", "plays": 3, "pass_rate": 66.67, "expected_pass_rate": 60.0,
             "pass_rate_over_expected": 6.67},
            {"team": "BAL", "plays": 2, "pass_rate": 0.0, "expected_pass_rate": 50.0,
             "pass_rate_over_expected": -50.0},
        ]

    def test_through_week(self, provider):
        out = _call(_nflverse.get_nflverse_pass_rate_over_expected, season=2025, through_week=1, limit=1)
        assert out["through_week"] == 1
        assert out["teams"] == [
            {"team": "KC", "plays": 2, "pass_rate": 100.0, "expected_pass_rate": 55.0,
             "pass_rate_over_expected": 45.0},
        ]
        assert out["total_rows"] == 2

    @pytest.mark.parametrize("week", [0, "0", ""])
    def test_through_week_0_is_the_whole_season(self, provider, week):
        out = _call(_nflverse.get_nflverse_pass_rate_over_expected, season=2025, through_week=week)
        assert out["teams"] and out["through_week"] is None


def test_public_wrappers_and_cli_registry(provider):
    from sports_skills import nfl
    from sports_skills.cli import _REGISTRY

    for name in ("get_nflverse_nextgen_stats", "get_nflverse_snap_counts", "get_nflverse_pass_rate_over_expected"):
        assert name in _REGISTRY["nfl"]
    out = nfl.get_nflverse_nextgen_stats(stat_type="passing", season=2025, min_attempts=500)
    assert out["status"] is True
    assert [p["player_name"] for p in out["data"]["players"]] == ["Dak Prescott"]
    assert nfl.get_nflverse_snap_counts(season=2025, week=2)["data"]["count"] == 2
    assert nfl.get_nflverse_pass_rate_over_expected(season=2025)["data"]["teams"][0]["team"] == "KC"
