"""One NBA season, two year counts: NBA.com by start year, ESPN by end year."""

import datetime
from unittest.mock import patch

from sports_skills import _espn_base
from sports_skills.nba import _stats


class _Dec2026(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 11, 2, 0, 0)

    @classmethod
    def utcnow(cls):
        return cls(2026, 12, 11, 2, 0, 0)


def test_nbastats_reads_a_not_yet_started_year_as_the_end_year():
    with patch.object(_stats, "datetime", _Dec2026):
        assert _stats._season_str(2027) == "2026-27"
        assert _stats._season_str("2026") == "2026-27"
        assert _stats._season_str(2025) == "2025-26"
        assert _stats._season_str("2027-28") == "2027-28"
        assert _stats._season_str(None) == "2026-27"


def test_espn_game_log_labels_the_season_and_flags_the_ambiguous_year():
    with patch.object(_espn_base.datetime, "datetime", _Dec2026):
        note = _espn_base._start_year_season_note(2026, "basketball/nba")
        assert "2025-26 season here" in note and '"2026-27"' in note
        assert _espn_base._start_year_season_note(2027, "basketball/nba") == ""
        assert _espn_base._start_year_season_note("2026-27", "basketball/nba") == ""
        assert _espn_base._start_year_season_note(2026, "football/nfl") == ""
        assert _espn_base._start_year_season_note(None, "basketball/nba") == ""
    assert _espn_base._season_span_label(2026, "basketball/nba") == "2025-26"
    assert _espn_base._season_span_label("2000", "hockey/nhl") == "1999-00"
    assert _espn_base._season_span_label(2026, "football/nfl") == ""


def test_game_log_response_carries_label_and_note():
    payload = {"filters": [{"name": "season", "value": "2026"}], "names": [], "events": {}, "seasonTypes": []}
    with (
        patch.object(_espn_base.datetime, "datetime", _Dec2026),
        patch.object(_espn_base, "_fetch_game_log", return_value=(payload, None)),
    ):
        out = _espn_base.espn_player_game_log("basketball/nba", {"player_id": "1", "season": 2026})
    assert out["season"] == 2026 and out["season_label"] == "2025-26"
    assert any("ESPN counts seasons by the year they end" in w for w in out["warnings"])


def test_wnba_calendar_year_does_not_get_an_nba_span_or_warning():
    with (
        patch.object(_espn_base.datetime, "datetime", _Dec2026),
        patch.object(_espn_base, "_fetch_game_log", return_value=({}, None)),
    ):
        out = _espn_base.espn_player_game_log("basketball/wnba", {"player_id": "1", "season": 2026})
    assert out["season"] == 2026 and "season_label" not in out
    assert out["warnings"] == ["no regular games for player 1 in this season"]


def test_nba_tool_schemas_allow_the_recommended_season_span():
    from sports_skills import cli

    tools = cli._generate_schema("nba")["tools"]
    seasons = {
        tool["command"]: tool["parameters"]["properties"]["season"]["type"]
        for tool in tools
        if "season" in tool["parameters"]["properties"]
    }
    assert seasons["get_player_game_log"] == seasons["get_nbastats_game_log"] == "string"
    assert all(kind == "string" for command, kind in seasons.items() if command.startswith("get_nbastats_"))
    assert seasons["get_standings"] == "integer"
    assert cli._parse_value("season", "2025-26") == "2025-26"
    assert cli._parse_value("season", "2026") == 2026
