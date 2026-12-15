"""Replay minimal cross-provider reports through the connectors without network access."""

import json
from pathlib import Path

import pytest

from sports_skills.mlb import _stats as mlb
from sports_skills.nhl import _stats as nhl

CASES = json.loads(Path(__file__).with_name("fixtures").joinpath("team_aliases.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=list(CASES))
def test_team_alias(case, monkeypatch):
    league, espn = case.split("-")
    official = CASES[case]
    module = {"nhl": nhl, "mlb": mlb}[league]
    if module is mlb:
        monkeypatch.setattr(mlb, "_teams_by_abbr", lambda: {official: {"abbreviation": official}})
    row = {}
    module._annotate_abbrs(row, official)
    assert row["team_abbreviation_espn"] == espn, "team alias mismatch"
    for code in [espn, official, f" {espn.lower()} "]:
        result = nhl._normalize_team(code) if module is nhl else mlb._resolve_team(code)["abbreviation"]
        assert result == official
