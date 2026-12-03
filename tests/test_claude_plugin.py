"""The Claude Code plugin manifests stay in step with the catalog and the package."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
MARKETPLACE = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "skills" / "catalog.json").read_text(encoding="utf-8"))["skills"]


def _moves_money(meta):
    return meta.get("mode") == "financial_execution" or meta.get("money_movement") is True


def test_the_plugin_loads_the_skills_directory_as_it_is():
    # Claude Code always loads skills/ at the plugin root, and a "skills" list in
    # the manifest adds to it rather than replacing it, so the manifest names none.
    # The same goes for the Codex plugin and the Gemini extension: skills/ is what
    # every one of them loads.
    assert "skills" not in PLUGIN
    for slug, meta in CATALOG.items():
        assert (ROOT / meta["skill_path"]).is_file(), slug
        if not _moves_money(meta):
            assert meta["skill_path"] == f"skills/{slug}/SKILL.md", slug


def test_no_skill_that_moves_money_ships_in_the_plugins():
    # A skill that places orders or moves money is opt-in: it lives in
    # opt-in-skills/, which no plugin loads, and is installed by its own path.
    shipped = {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")}
    for slug, meta in CATALOG.items():
        if _moves_money(meta):
            assert slug not in shipped, slug
            assert meta["skill_path"] == f"opt-in-skills/{slug}/SKILL.md", slug
    assert "polymarket-trading" not in shipped


def test_the_plugin_version_is_the_package_version():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE).group(1)
    assert PLUGIN["version"] == version


def test_the_marketplace_lists_this_plugin_from_the_repo_root():
    (entry,) = MARKETPLACE["plugins"]
    assert entry["name"] == PLUGIN["name"] == "sports-skills"
    assert entry["source"] == "./"


def test_the_icon_is_a_png():
    icon = (ROOT / ".claude-plugin" / "icon.png").read_bytes()
    assert icon.startswith(b"\x89PNG\r\n\x1a\n")
