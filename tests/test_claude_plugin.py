"""The Claude Code plugin manifests stay in step with the catalog and the package."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
MARKETPLACE = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "skills" / "catalog.json").read_text(encoding="utf-8"))["skills"]


def test_the_plugin_loads_the_skills_directory_as_it_is():
    # Claude Code always loads skills/ at the plugin root, and a "skills" list in
    # the manifest adds to it rather than replacing it, so the manifest names none.
    assert "skills" not in PLUGIN
    for slug in CATALOG:
        assert (ROOT / "skills" / slug / "SKILL.md").is_file(), slug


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
