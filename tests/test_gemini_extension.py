"""The Gemini CLI extension manifest stays valid and in step with the package."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "gemini-extension.json").read_text(encoding="utf-8"))


def test_the_name_follows_the_extension_naming_rule():
    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", MANIFEST["name"])


def test_the_extension_version_is_the_package_version():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE).group(1)
    assert MANIFEST["version"] == version


def test_the_context_file_is_the_agent_rules_file():
    assert (ROOT / MANIFEST["contextFileName"]).is_file()
    assert "Never place bets" in (ROOT / MANIFEST["contextFileName"]).read_text(encoding="utf-8")


def test_the_extension_declares_no_mcp_server():
    # Skills only: a local server would need uv on every user's machine.
    assert "mcpServers" not in MANIFEST
