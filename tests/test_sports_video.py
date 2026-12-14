"""The portable guide exposes only source-bound, local SportsClaw jobs."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "skills"


def test_sports_video_declarations():
    skill = ROOT / "sports-video"
    catalog = json.loads((ROOT / "catalog.json").read_text())["skills"][skill.name]
    assert catalog["requires_explicit_confirmation"]
    assert not catalog["external_network"] and not catalog["secrets_required"]
    jobs = json.loads((skill / "jobs.json").read_text())["jobs"]
    assert {j["kind"] for j in jobs} == {"scout-moments", "cut-reel"}
    for job in jobs:
        assert job["readsSource"]
        assert job["inputSchema"]["additionalProperties"] is False
        assert list(job["inputSchema"]["properties"]) == ["sport"]
        assert job["inputSchema"]["required"] == ["sport"]
        assert (skill / "scripts" / job["entry"]).is_file()
