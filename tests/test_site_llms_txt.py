"""llms.txt for sports-skills.sh: one line per live skill, safe to parse. Needs the `site` extra."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("jinja2")
pytest.importorskip("yaml")

BUILD_PY = Path(__file__).resolve().parent.parent / "site" / "build.py"


@pytest.fixture(scope="module")
def build():
    spec = importlib.util.spec_from_file_location("site_build_llms_under_test", BUILD_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _skill(**over):
    base = {
        "slug": "nba-data",
        "name": "nba-data",
        "description": "NBA scores and stats.",
        "category": "US Sports",
        "tier": "open",
        "command_count": 3,
        "deprecated_for": None,
        "url": "https://sports-skills.sh/nba-data/",
        "install_command": "npx skills add machina-sports/sports-skills@nba-data",
    }
    base.update(over)
    return base


def test_lists_each_live_skill_under_its_category(build):
    text = build.render_llms_txt([_skill(), _skill(slug="kalshi", name="kalshi", category="Markets",
                                                    url="https://sports-skills.sh/kalshi/")])
    assert text.startswith("# sports-skills\n\n> ")
    assert "## US Sports" in text and "## Markets" in text
    assert "- [nba-data](https://sports-skills.sh/nba-data/): NBA scores and stats.; 3 commands; " in text
    assert "(2 open skills)" in text


def test_skips_deprecated_aliases(build):
    text = build.render_llms_txt([_skill(), _skill(slug="old", name="old", deprecated_for="nba-data",
                                                    url="https://sports-skills.sh/old/")])
    assert "/old/" not in text


def test_pro_skill_has_no_install_command(build):
    text = build.render_llms_txt([_skill(tier="pro", install_command=None, command_count=0)])
    assert "Machina Pro" in text
    assert "@nba-data" not in text


def test_multiline_description_stays_on_one_line(build):
    text = build.render_llms_txt([_skill(description="Line one.\n\nLine two.")])
    assert "Line one. Line two." in text
