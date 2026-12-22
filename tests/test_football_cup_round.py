"""A cup match names its round, so the final can be told from the other matches."""

import pytest

from sports_skills.football._connector import _normalize_espn_event


@pytest.mark.parametrize(
    ("event", "round_name"),
    [
        ({"competitions": [{"altGameNote": "FIFA World Cup, Final"}]}, "Final"),
        ({"competitions": [{"altGameNote": "Club World Cup, Final "}]}, "Final"),
        ({"competitions": [{"altGameNote": "FIFA World Cup, Group H"}]}, "Group H"),
        ({"competitions": [{"altGameNote": "English Premier League"}]}, ""),
        ({"competitions": [{}], "seasonType": {"name": "Group Stage"}}, "Group Stage"),
        ({"competitions": [{}], "seasonType": {"name": "2026-27 English Premier League"}}, ""),
        ({"competitions": [{}], "week": {"text": "Matchweek 27"}}, "Matchweek 27"),
        ({"competitions": [{}]}, ""),
    ],
)
def test_a_match_names_its_round(event, round_name):
    assert _normalize_espn_event(event, "world-cup")["round_name"] == round_name
