"""`season_type` is published as a string, so a model can send the documented words.

Typed as an integer, the model could not send "regular" and guessed ESPN
codes, sometimes 1 (preseason) or 3 (postseason): a team's "last game"
became a preseason game, or no game at all.
"""

from sports_skills import cli


def _season_type_props():
    for module in cli._REGISTRY:
        for tool in cli._generate_schema(module)["tools"]:
            schema = tool.get("parameters") or tool.get("input_schema") or tool.get("inputSchema") or {}
            prop = schema.get("properties", {}).get("season_type")
            if prop is not None:
                yield tool["name"], prop


def test_every_season_type_is_a_string():
    props = list(_season_type_props())
    assert props, "expected tools with a season_type parameter"
    assert [name for name, prop in props if prop["type"] != "string"] == []


def test_digit_strings_still_reach_commands_as_codes():
    assert cli._parse_value("season_type", "2") == 2
    assert cli._parse_value("season_type", "regular") == "regular"
