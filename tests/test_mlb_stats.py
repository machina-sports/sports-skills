"""Tests for the MLB Stats API backend.

No network: `_request` is monkeypatched to serve trimmed real payloads captured
from the live endpoints (tests/fixtures/mlb_stats/), so the normalizers are
exercised against the actual response shapes.
"""

import json
import pathlib

import pytest

from sports_skills.mlb import _stats

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "mlb_stats"


def _fixture(path):
    return json.loads((FIXTURES / f"{path.replace('/', '_')}.json").read_text())


@pytest.fixture
def offline(monkeypatch):
    """Serve every endpoint from its captured fixture; record what was asked."""
    calls = []

    def fake_request(path, params=None, ttl=600):
        calls.append((path, params))
        if (params or {}).get("stats") == "gameLog":
            return _fixture(f"{path}_gameLog")
        return _fixture(path)

    monkeypatch.setattr(_stats, "_request", fake_request)
    return calls


# ── season coercion ─────────────────────────────────────────────


class TestSeasonStr:
    def test_year_int(self):
        assert _stats._season_str(2024) == "2024"

    def test_year_str(self):
        assert _stats._season_str("1927") == "1927"

    def test_none_is_recent_season(self):
        assert _stats._season_str(None).isdigit()

    def test_nba_style_form_is_rejected(self):
        """MLB seasons are calendar years, not spans."""
        with pytest.raises(_stats._MlbStatsError, match="Invalid season"):
            _stats._season_str("2024-25")


# ── game_pk validation ─────────────────────────────────────────────


class TestRequireGamePk:
    def test_valid_pk_passes(self):
        assert _stats._require_game_pk(775296) == "775296"

    def test_missing_is_reported(self):
        with pytest.raises(_stats._MlbStatsError, match="game_pk is required"):
            _stats._require_game_pk(None)

    def test_espn_event_id_gets_join_guidance(self):
        """The natural mistake: both id systems live in this module."""
        with pytest.raises(_stats._MlbStatsError, match="looks like an ESPN event id"):
            _stats._require_game_pk("401570367")

    def test_other_garbage_gets_the_format(self):
        with pytest.raises(_stats._MlbStatsError, match="Invalid game_pk"):
            _stats._require_game_pk("abc")


# ── team resolution ─────────────────────────────────────────────


class TestResolveTeam:
    @pytest.mark.parametrize(("espn", "mlb"), [("ARI", "AZ"), ("CHW", "CWS")])
    def test_espn_spellings_translate(self, offline, espn, mlb):
        record = _stats._resolve_team(espn)
        assert record["abbreviation"] == mlb
        assert record["team_id"]

    def test_mlb_spelling_passes(self, offline):
        assert _stats._resolve_team("NYY")["name"] == "New York Yankees"

    def test_unknown_team_lists_valid(self, offline):
        with pytest.raises(_stats._MlbStatsError, match="ESPN spellings ARI and CHW"):
            _stats._resolve_team("ZZZ")

    def test_none_passes_through(self):
        assert _stats._resolve_team(None) is None

    def test_alias_maps_are_inverses(self):
        for espn, mlb in _stats._ESPN_TO_MLB.items():
            assert _stats._MLB_TO_ESPN[mlb] == espn


# ── name matching ─────────────────────────────────────────────


class TestFindPlayer:
    def test_ascii_finds_accented(self, offline):
        out = _stats.find_mlb_player({"params": {"name": "acuna"}})
        assert out["count"] >= 1
        assert any("Acu" in p["name"] for p in out["players"])

    def test_shape(self, offline):
        p = _stats.find_mlb_player({"params": {"name": "acuna"}})["players"][0]
        assert {"player_id", "name", "is_active", "position", "team"} <= set(p)

    def test_asks_for_the_current_team(self, offline):
        _stats.find_mlb_player({"params": {"name": "acuna"}})
        assert offline[0][1]["hydrate"] == "currentTeam"

    def test_team_is_the_current_team(self, offline):
        players = _stats.find_mlb_player({"params": {"name": "acuna"}})["players"]
        acuna = next(p for p in players if p["name"] == "Ronald Acuña Jr.")
        assert acuna["team"] == "Atlanta Braves"

    def test_missing_name_is_reported(self, offline):
        out = _stats.find_mlb_player({"params": {}})
        assert out["error"] is True

    def test_copyright_passthrough(self, offline):
        out = _stats.find_mlb_player({"params": {"name": "acuna"}})
        assert "Copyright" in str(out.get("copyright", ""))


class TestResolvePlayer:
    def test_player_id_short_circuits(self, offline):
        pid, _ = _stats._resolve_player("660271", None)
        assert pid == "660271"
        assert offline == []

    def test_ambiguous_name_lists_candidates(self, offline):
        with pytest.raises(_stats._MlbStatsError, match="matched"):
            _stats._resolve_player(None, "acuna")

    def test_neither_is_reported(self):
        with pytest.raises(_stats._MlbStatsError, match="player_id or player"):
            _stats._resolve_player(None, None)


# ── schedule ─────────────────────────────────────────────


class TestSchedule:
    def test_team_season_rows_carry_both_abbreviations(self, offline):
        out = _stats.get_mlbstats_schedule({"params": {"season": 2024, "team": "CHW"}})
        assert out["count"] > 0
        row = out["games"][0]
        assert row["team_abbreviation"] == "CWS"
        assert row["team_abbreviation_espn"] == "CHW"
        assert row["game_pk"]

    def test_date_query_needs_no_team(self, offline):
        out = _stats.get_mlbstats_schedule({"params": {"date": "2024-10-30"}})
        assert out["count"] > 0

    def test_bad_date_is_reported(self, offline):
        out = _stats.get_mlbstats_schedule({"params": {"date": "Oct 30"}})
        assert out["error"] is True and "YYYY-MM-DD" in out["message"]

    def test_league_wide_season_is_refused(self, offline):
        """~2,430 games; require a narrower ask."""
        out = _stats.get_mlbstats_schedule({"params": {"season": 2024}})
        assert out["error"] is True
        assert "team=" in out["message"]

    def test_game_type_is_sent_upstream(self, offline):
        _stats.get_mlbstats_schedule(
            {"params": {"season": 2024, "team": "NYY", "game_type": "worldseries"}}
        )
        path, params = offline[-1]
        assert path == "schedule"
        assert params["gameType"] == "W"

    def test_postponed_game_rows_are_marked(self, monkeypatch):
        """NYY 2024, gamePk 746656: postponed 04-12, played 04-13 (live payload, trimmed)."""

        def game(date, state, detailed, score=None, **extra):
            return {
                "gamePk": 746656, "gameDate": date, "gameType": "R",
                "status": {"codedGameState": state, "detailedState": detailed},
                "teams": {"away": {"team": {"name": "Cleveland Guardians"}},
                          "home": {"team": {"name": "New York Yankees"}, "score": score}},
                **extra,
            }

        payload = {"dates": [
            {"games": [game("2024-04-12T23:10:00Z", "D", "Postponed",
                            rescheduleDate="2024-04-13T16:10:00Z", rescheduleGameDate="2024-04-13")]},
            {"games": [game("2024-04-13T16:10:00Z", "F", "Final", score=2,
                            rescheduledFrom="2024-04-12T23:10:00Z", rescheduledFromDate="2024-04-12")]},
        ]}
        monkeypatch.setattr(
            _stats, "_request",
            lambda path, params=None, ttl=600: payload if path == "schedule" else _fixture(path),
        )
        out = _stats.get_mlbstats_schedule({"params": {"season": 2024, "team": "NYY"}})
        postponed, makeup = out["games"]
        assert postponed["game_pk"] == makeup["game_pk"] == "746656"
        assert postponed["rescheduled"] is True and postponed["rescheduled_to"] == "2024-04-13"
        assert makeup["rescheduled"] is False and makeup["rescheduled_from"] == "2024-04-12"
        assert [g["home_score"] for g in out["games"] if not g["rescheduled"]] == [2]

    def test_invalid_game_type_lists_valid(self, offline):
        out = _stats.get_mlbstats_schedule(
            {"params": {"season": 2024, "team": "NYY", "game_type": "finals"}}
        )
        assert out["error"] is True and "worldseries" in out["message"]

    def test_rows_carry_start_time_and_local_date(self, offline):
        """CWS opening day 2024: gameDate 2024-03-28T20:10:00Z, officialDate 2024-03-28."""
        out = _stats.get_mlbstats_schedule({"params": {"season": 2024, "team": "CHW"}})
        row = out["games"][0]
        assert row["start_time"] == "2024-03-28T20:10:00Z"
        assert row["start_ts"] == 1711656600
        assert row["local_date"] == "2024-03-28"
        assert row["game_date"] == "2024-03-28"

    def test_west_coast_night_game_keeps_local_date(self, monkeypatch):
        """COL @ SF 2025-09-26 7:15 PM PDT, gamePk 776166 (live payload, trimmed).

        ``game_date`` stays the UTC date, as before; ``local_date`` is MLB's
        ``officialDate``.
        """
        payload = {"dates": [{"games": [{
            "gamePk": 776166, "gameDate": "2025-09-27T02:15:00Z", "officialDate": "2025-09-26",
            "gameType": "R", "status": {"detailedState": "Final"},
            "teams": {"away": {"team": {"name": "Colorado Rockies"}, "score": 3},
                      "home": {"team": {"name": "San Francisco Giants"}, "score": 6}},
            "venue": {"name": "Oracle Park"},
        }]}]}
        monkeypatch.setattr(_stats, "_request", lambda path, params=None, ttl=600: payload)
        (row,) = _stats.get_mlbstats_schedule({"params": {"date": "2025-09-26"}})["games"]
        assert row["game_date"] == "2025-09-27"
        assert row["local_date"] == "2025-09-26"
        assert row["start_time"] == "2025-09-27T02:15:00Z"
        assert row["start_ts"] == 1758939300

    def test_rows_carry_venue_timezone(self, monkeypatch):
        """WS G5 2024-10-30 at Yankee Stadium (#160, live payload, trimmed)."""
        payload = _fixture("schedule_2024-10-30_venue_timezone")
        calls = []

        def fake(path, params=None, ttl=600):
            calls.append(params)
            return payload

        monkeypatch.setattr(_stats, "_request", fake)
        (row,) = _stats.get_mlbstats_schedule({"params": {"date": "2024-10-30"}})["games"]
        assert calls[0]["hydrate"] == "venue(timezone)"
        assert row["venue"] == "Yankee Stadium"
        assert row["venue_timezone"] == "America/New_York"

    def test_venue_timezone_is_null_when_absent(self, offline):
        out = _stats.get_mlbstats_schedule({"params": {"season": 2024, "team": "CHW"}})
        assert out["games"][0]["venue_timezone"] is None

    def test_empty_game_type_day_explains_itself(self, monkeypatch):
        """game_type=worldseries on 2024-07-10 (no WS that day): live payload is ``dates: []``."""
        payload = {"copyright": "Copyright 2026 MLB Advanced Media, L.P.", "dates": []}
        monkeypatch.setattr(_stats, "_request", lambda path, params=None, ttl=600: payload)
        out = _stats.get_mlbstats_schedule(
            {"params": {"date": "2024-07-10", "game_type": "worldseries"}}
        )
        assert out["count"] == 0 and "error" not in out
        assert "worldseries" in out["warnings"][0] and "2024-07-10" in out["warnings"][0]
        assert "drop game_type" in out["warnings"][0]

    def test_empty_day_without_game_type_has_no_warning(self, monkeypatch):
        monkeypatch.setattr(_stats, "_request", lambda path, params=None, ttl=600: {"dates": []})
        out = _stats.get_mlbstats_schedule({"params": {"date": "2024-12-25"}})
        assert "warnings" not in out


# ── player stats ─────────────────────────────────────────────


class TestPlayerStats:
    def test_season_split_shape(self, offline):
        out = _stats.get_mlbstats_player_stats({"params": {"player_id": "660271", "season": 2024}})
        assert out["count"] >= 1
        split = out["splits"][0]
        assert split["stats"], "stat bag must not be empty"

    def test_player_id_lookup_reports_the_name(self, offline):
        """#160: ``player`` echoed the id; each split carries ``player.fullName``."""
        out = _stats.get_mlbstats_player_stats({"params": {"player_id": "660271", "season": 2024}})
        assert out["player_id"] == "660271"
        assert out["player"] == "Shohei Ohtani"

    def test_season_param_only_sent_for_season_type(self, offline):
        _stats.get_mlbstats_player_stats(
            {"params": {"player_id": "660271", "stat_type": "career", "stat_group": "pitching"}}
        )
        path, params = offline[-1]
        assert "season" not in params
        assert params["stats"] == "career"
        assert params["group"] == "pitching"

    def test_invalid_group_lists_valid(self, offline):
        out = _stats.get_mlbstats_player_stats(
            {"params": {"player_id": "1", "stat_group": "batting"}}
        )
        assert out["error"] is True and "hitting" in out["message"]

    def test_existing_splits_unchanged(self, offline):
        """#150: the game-log fields and shaping keys appear only when asked for."""
        out = _stats.get_mlbstats_player_stats({"params": {"player_id": "660271", "season": 2024}})
        assert list(out["splits"][0]) == ["season", "team", "stats"]
        assert "total_rows" not in out


class TestPlayerGameLog:
    """#150: stat_type="game_log" is the Stats API's stats=gameLog, one split per game."""

    def test_request(self, offline):
        _stats.get_mlbstats_player_stats(
            {"params": {"player_id": "660271", "stat_type": "game_log", "season": 2025}}
        )
        path, params = offline[-1]
        assert path == "people/660271/stats"
        assert params == {"stats": "gameLog", "group": "hitting", "season": "2025"}

    def test_rows_carry_game_opponent_venue_and_result(self, offline):
        out = _stats.get_mlbstats_player_stats(
            {"params": {"player_id": "660271", "stat_type": "game_log", "season": 2025}}
        )
        assert out["stat_type"] == "gameLog" and out["count"] == 5
        first, third = out["splits"][0], out["splits"][2]
        assert first == {
            "season": "2025",
            "team": "Los Angeles Dodgers",
            "game_pk": "778563",
            "game_date": "2025-03-18",
            "game_type": "R",
            "opponent": "Chicago Cubs",
            "home_away": "away",
            "result": "W",
            "stats": first["stats"],
        }
        assert first["stats"]["hits"] == 2
        assert third["home_away"] == "home" and third["opponent"] == "Detroit Tigers"
        assert third["stats"]["homeRuns"] == 1

    def test_shaping_addresses_stat_keys(self, offline):
        out = _stats.get_mlbstats_player_stats(
            {
                "params": {
                    "player_id": "660271",
                    "stat_type": "game_log",
                    "sort_by": "hits",
                    "limit": 2,
                    "fields": "result",
                }
            }
        )
        assert out["total_rows"] == 5 and out["returned_rows"] == 2
        top = out["splits"][0]
        assert set(top) == {"season", "team", "game_pk", "game_date", "result", "stats"}
        assert top["stats"] == {"hits": 2}

    def test_unknown_field_lists_columns(self, offline):
        out = _stats.get_mlbstats_player_stats(
            {"params": {"player_id": "660271", "stat_type": "game_log", "fields": "nope"}}
        )
        assert out["error"] is True and "homeRuns" in out["message"]


# ── play-by-play ─────────────────────────────────────────────


class TestPlayByPlay:
    def test_pitch_level_fields(self, offline):
        out = _stats.get_mlbstats_play_by_play({"params": {"game_pk": "775296"}})
        play = out["plays"][0]
        assert {"inning", "half", "batter", "pitcher", "event", "pitches"} <= set(play)
        pitch = play["pitches"][0]
        assert {"type", "speed_mph", "spin_rpm", "plate_x", "plate_z"} <= set(pitch)

    def test_hit_data_attaches_to_balls_in_play(self, offline):
        out = _stats.get_mlbstats_play_by_play({"params": {"game_pk": "775296"}})
        hits = [
            p["hit"]
            for play in out["plays"]
            for p in play["pitches"]
            if "hit" in p
        ]
        assert hits, "fixture contains balls in play"
        assert {"exit_velocity_mph", "launch_angle", "distance_ft"} <= set(hits[0])

    def test_limit_flags_truncation(self, offline):
        out = _stats.get_mlbstats_play_by_play({"params": {"game_pk": "775296", "limit": 2}})
        assert out["count"] == 2
        assert out["truncated"] is True

    def test_espn_id_is_caught(self, offline):
        out = _stats.get_mlbstats_play_by_play({"params": {"game_pk": "401570367"}})
        assert out["error"] is True
        assert "looks like an ESPN event id" in out["message"]


# ── boxscore ─────────────────────────────────────────────


class TestBoxscore:
    def test_both_sides_normalized(self, offline):
        out = _stats.get_mlbstats_boxscore({"params": {"game_pk": "775296"}})
        for side in ("home", "away"):
            team = out[side]
            assert team["team_name"]
            assert team["team_abbreviation_espn"]
            assert team["stats"]["batting"]
            assert team["players"], side

    def test_players_carry_split_stat_bags(self, offline):
        out = _stats.get_mlbstats_boxscore({"params": {"game_pk": "775296"}})
        player = out["home"]["players"][0]
        assert player["player_id"] and player["name"]
        assert isinstance(player["batting"], dict)
        assert isinstance(player["pitching"], dict)


# ── standings ─────────────────────────────────────────────


class TestStandings:
    def test_division_rows(self, offline):
        out = _stats.get_mlbstats_standings({"params": {"season": 2024}})
        assert out["count"] > 0
        row = out["divisions"][0]["teams"][0]
        assert {"team_name", "wins", "losses", "pct", "games_back"} <= set(row)


# ── leaders ─────────────────────────────────────────────


class TestLeaders:
    def test_rows_are_labelled_by_stat_group(self, offline):
        """homeRuns exists for hitting, catching AND pitching (HRs allowed) —
        flattening without labels would silently mix them."""
        out = _stats.get_mlbstats_leaders({"params": {"category": "homeRuns", "season": 2024}})
        groups = {r["stat_group"] for r in out["leaders"]}
        assert len(groups) > 1
        assert out["warnings"] and "stat_group" in out["warnings"][0]

    def test_leader_shape(self, offline):
        row = _stats.get_mlbstats_leaders(
            {"params": {"category": "homeRuns", "season": 2024}}
        )["leaders"][0]
        assert {"rank", "player", "team", "value", "stat_group"} <= set(row)

    def test_missing_category_shows_examples(self, offline):
        out = _stats.get_mlbstats_leaders({"params": {}})
        assert out["error"] is True and "homeRuns" in out["message"]

    def test_group_is_sent_upstream(self, offline):
        _stats.get_mlbstats_leaders(
            {"params": {"category": "strikeouts", "season": 2024, "stat_group": "pitching"}}
        )
        path, params = offline[-1]
        assert params["statGroup"] == "pitching"


# ── failure behaviour ─────────────────────────────────────────────


class TestGuard:
    def test_unexpected_error_is_reported(self, monkeypatch):
        def boom(path, params=None, ttl=600):
            raise RuntimeError("upstream exploded")

        monkeypatch.setattr(_stats, "_request", boom)
        out = _stats.get_mlbstats_standings({"params": {}})
        assert out["error"] is True
        assert "RuntimeError" in out["message"]

    def test_http_errors_pass_through_summarized(self, monkeypatch):
        def fake_fetch(url, **kw):
            return None, {"error": True, "message": "HTTP 404 from statsapi.mlb.com"}

        monkeypatch.setattr(_stats, "_http_fetch", fake_fetch)
        monkeypatch.setattr(_stats, "_cache_get", lambda k: None)
        with pytest.raises(_stats._MlbStatsError, match="HTTP 404"):
            _stats._request("game/1/boxscore")


def test_schedule_does_not_publish_first_pitch_placeholder():
    game = {"gameDate": "2027-02-20T10:33:00Z", "officialDate": "2027-02-20", "status": {"startTimeTBD": True}}
    row = _stats._normalize_game(game)
    assert row["local_date"] == "2027-02-20"
    assert row["start_time_tbd"] is True
    assert row["start_time"] is None and row["start_ts"] is None


def test_january_team_schedule_looks_ahead_without_changing_stats(offline, monkeypatch):
    from datetime import datetime

    class January(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2028, 1, 2, tzinfo=tz)

    monkeypatch.setattr(_stats, "datetime", January)
    _stats.get_mlbstats_schedule({"params": {"team": "SEA"}})
    assert dict(offline)["schedule"]["season"] == "2028"
    assert _stats._season_str(None) == "2027"
