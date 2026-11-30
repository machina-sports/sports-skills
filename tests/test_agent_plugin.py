"""The ChatGPT / Codex plugin manifest (Agent Plugins format) stays valid and in step."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
MARKETPLACE = json.loads((ROOT / ".agents" / "plugins" / "marketplace.json").read_text(encoding="utf-8"))
INTERFACE = PLUGIN["extensions"]["com.openai"]["interface"]


def test_the_manifest_targets_the_portable_schema():
    assert PLUGIN["$schema"] == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", PLUGIN["name"])
    # The portable schema allows no other top-level keys.
    allowed = {
        "$schema",
        "name",
        "version",
        "description",
        "author",
        "homepage",
        "repository",
        "license",
        "keywords",
        "extensions",
    }
    assert set(PLUGIN) <= allowed


def test_the_plugin_version_is_the_package_version():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE).group(1)
    assert PLUGIN["version"] == version


def test_the_listing_fields_respect_the_directory_limits():
    assert len(INTERFACE["displayName"]) <= 30
    assert len(INTERFACE["shortDescription"]) <= 30
    assert len(INTERFACE["longDescription"]) <= 4000
    assert len(INTERFACE["developerName"]) <= 80
    assert len(PLUGIN["keywords"]) <= 25
    prompts = INTERFACE["defaultPrompt"]
    assert len(prompts) <= 3 and len(set(prompts)) == len(prompts)
    assert all(len(prompt) <= 128 for prompt in prompts)
    for key in ("websiteURL", "supportURL", "privacyPolicyURL"):
        assert INTERFACE[key].startswith("https://")


def test_the_icons_are_files_in_the_package():
    for key in ("logo", "composerIcon"):
        path = INTERFACE[key]
        assert path.startswith("./")
        assert (ROOT / path).is_file(), path


def test_the_marketplace_lists_this_plugin_from_the_repo_root():
    (entry,) = MARKETPLACE["plugins"]
    assert entry["name"] == PLUGIN["name"]
    assert entry["source"] == {"source": "local", "path": "./"}
    assert entry["policy"] == {"installation": "AVAILABLE", "authentication": "ON_INSTALL"}
