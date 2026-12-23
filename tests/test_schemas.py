"""Schema quality guards — the generated tool schemas are what agents see."""

import pytest

from sports_skills.cli import _REGISTRY, _generate_schema


def _all_tools():
    for module in sorted(_REGISTRY):
        schema = _generate_schema(module)
        tools = schema if isinstance(schema, list) else schema.get("tools", [])
        yield from tools


def test_every_param_has_a_description():
    # Agents pick arguments from the schema alone; an undocumented param
    # means the model guesses its shape (see issue #69). New commands must
    # ship with Args: docstrings on their module wrappers.
    missing = []
    for tool in _all_tools():
        props = tool.get("parameters", {}).get("properties", {})
        for name, prop in props.items():
            if not prop.get("description"):
                missing.append(f"{tool['name']}.{name}")
    assert not missing, (
        "Schema params missing descriptions (add Args: entries to the "
        f"module wrapper docstrings): {', '.join(missing)}"
    )


def test_every_tool_has_a_real_description():
    # The fallback description ("X command for Y") means the wrapper has
    # no docstring at all.
    bad = [
        t["name"]
        for t in _all_tools()
        if t.get("description", "").endswith(f"command for {t['name'].split('_')[0]}")
    ]
    assert not bad, f"Tools with fallback descriptions: {', '.join(bad)}"


def _nba_tool(name):
    return next(t for t in _generate_schema("nba")["tools"] if t["name"] == name)


def test_nba_descriptions_say_what_a_model_got_wrong():
    # Measured on a tool-calling model (20 NBA questions, 11 Nov 2026): it passed the calendar
    # year as `season` and got last season's standings, guessed a team id and got another
    # team's roster, and answered a player's points from the scoreboard, which has none.
    for name in ("nba_get_standings", "nba_get_team_schedule", "nba_get_leaders"):
        season = _nba_tool(name)["parameters"]["properties"]["season"]["description"]
        assert "year the season ends" in season, name
        assert "2026-27" in season, name
        assert "Omit" in season, name
    team_id = _nba_tool("nba_get_team_roster")["parameters"]["properties"]["team_id"]["description"]
    assert "get_teams" in team_id and "guess" in team_id
    scoreboard = _nba_tool("nba_get_scoreboard")["description"]
    assert "no player statistics" in scoreboard and "get_game_summary" in scoreboard
    event_id = _nba_tool("nba_get_game_summary")["parameters"]["properties"]["event_id"]["description"]
    assert "get_scoreboard" in event_id


@pytest.mark.parametrize("league", ["nba", "nhl", "cbb"])
def test_every_espn_season_of_a_winter_league_is_named_by_the_year_it_ends(league):
    # Dec 23, 2026: 14 of 41 college schedules were asked for season 2026, last season's, whose words were only
    # "Season year". Nothing was on that day, so a team with a game was said to have none.
    for tool in _generate_schema(league)["tools"]:
        for name, field in tool["parameters"]["properties"].items():
            if name in ("season", "season_year"):
                assert not field["description"].startswith("Season year"), tool["name"]
    for name in ("get_team_schedule", "get_standings", "get_team_stats", "get_player_stats", "get_futures"):
        fields = next(t for t in _generate_schema(league)["tools"] if t["name"] == f"{league}_{name}")["parameters"]["properties"]
        season = (fields.get("season") or fields["season_year"])["description"]
        assert "year the season ends" in season and "2026-27" in season and "Omit" in season, (league, name)


@pytest.mark.parametrize("league", ["nfl", "cfb"])
def test_an_espn_season_of_football_is_named_by_the_year_it_starts(league):
    # With "2027 means the 2026-27 season" in college basketball alone, 2 of 5 college football schedules
    # were asked for 2027 too, and came back empty.
    for name in ("get_team_schedule", "get_standings", "get_team_stats", "get_player_stats", "get_futures"):
        fields = next(t for t in _generate_schema(league)["tools"] if t["name"] == f"{league}_{name}")["parameters"]["properties"]
        season = (fields.get("season") or fields["season_year"])["description"]
        assert "year the season starts" in season and "January 2027" in season and "Omit" in season, (league, name)
