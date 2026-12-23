"""A numbered week is a week of the regular season, also once ESPN has moved on to the bowls or the playoffs."""

import pytest

from sports_skills.cfb import _connector as cfb
from sports_skills.nfl import _connector as nfl


@pytest.fixture
def asked(monkeypatch):
    seen = []

    def read(path, resource, params=None, *args, **kwargs):
        seen.append(dict(params or {}))
        return {"events": [], "leagues": []}

    for module in (cfb, nfl):
        monkeypatch.setattr(module, "espn_request", read)
    return seen


@pytest.mark.parametrize("function", [cfb.get_scoreboard, cfb.get_schedule, nfl.get_scoreboard, nfl.get_schedule])
def test_a_week_is_asked_for_as_a_week_of_the_regular_season(function, asked):
    function({"params": {"week": 12}})
    assert asked[0]["week"] == 12
    assert asked[0].get("seasontype") == 2
