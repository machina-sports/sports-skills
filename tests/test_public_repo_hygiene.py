"""Tracked files in this public repository must not contain internal reference shapes."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Verified public repositories under the organisation on GitHub.
PUBLIC_ORG_REPOS = frozenset({"machina-cli", "machina-templates", "sports-skills"})
PUBLIC_ORG_HOSTS = frozenset({"machina.gg", "www.machina.gg", "docs.machina.gg", "agents.machina.gg", "api.machina.gg"})
PUBLIC_ORG_EMAILS = frozenset({"hello@machina.gg"})

# Narrow (path, rule) exclusions for intentional negative tests and workflow templates.
ALLOWED_FILE_RULES = frozenset(
    {
        (".github/workflows/build-site.yml", "internal_host"),
        ("tests/test_feeds_public_only.py", "private_ip"),
        ("tests/test_mcp_server.py", "private_ip"),
    }
)

ORG_REPO_RE = re.compile(r"\b(?:machina-sports|machinasports)/([A-Za-z0-9_][A-Za-z0-9_.-]*)", re.IGNORECASE)
SERVICE_REPO_RE = re.compile(r"\bmachina-[a-z0-9-]+-api\b", re.IGNORECASE)
ORG_EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@machina\.(?:gg|sports))\b", re.IGNORECASE)
ORG_HOST_RE = re.compile(r"(?<![A-Za-z0-9_@.%+-])([A-Za-z0-9.-]*machina\.(?:gg|sports))\b", re.IGNORECASE)
INTERNAL_TOOL_RE = re.compile(
    r"https?://(?:(?:[a-z0-9-]+\.)*(?:clickup\.com|atlassian\.net|linear\.app|notion\.so|notion\.site"
    r"|slack\.com|teams\.microsoft\.com|shortcut\.com|asana\.com)"
    r"|(?:ptb\.|canary\.)?discord\.com/channels|(?:docs|drive)\.google\.com)\b"
    r"|\bCU-[a-z0-9]{6,}\b",
    re.IGNORECASE,
)
INTERNAL_HOST_RE = re.compile(
    r"\.(?:svc\.cluster\.local|cluster\.local|azmk8s\.io|azurecr\.io"
    r"|internal\.cloudapp\.net|compute\.internal|ec2\.internal|google\.internal"
    r"|ecr\.[a-z0-9-]+\.amazonaws\.com)\b",
    re.IGNORECASE,
)
_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
PRIVATE_IP_RE = re.compile(
    rf"(?<![\d.])(?:10\.{_OCTET}\.{_OCTET}\.{_OCTET}"
    rf"|172\.(?:1[6-9]|2\d|3[01])\.{_OCTET}\.{_OCTET}"
    rf"|192\.168\.{_OCTET}\.{_OCTET}"
    rf"|169\.254\.{_OCTET}\.{_OCTET})(?![\d.])"
)
LOCAL_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])(?:/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+"
    r"|[A-Za-z]:\\Users\\[A-Za-z0-9._-]+|/private/(?:var|tmp)/[A-Za-z0-9._-]+"
    r"|/var/folders/[A-Za-z0-9._-]+)"
)


def scan_line(line: str) -> list:
    rules = []
    for match in ORG_REPO_RE.finditer(line):
        repo = match.group(1).rstrip(".")
        if repo.lower().endswith(".git"):
            repo = repo[:-4]
        if repo.lower() not in PUBLIC_ORG_REPOS:
            rules.append("org_repo")
            break
    if "org_repo" not in rules and SERVICE_REPO_RE.search(line):
        rules.append("org_repo")
    if any(m.group(1).lower() not in PUBLIC_ORG_EMAILS for m in ORG_EMAIL_RE.finditer(line)):
        rules.append("org_email")
    if any(m.group(1).lower() not in PUBLIC_ORG_HOSTS for m in ORG_HOST_RE.finditer(line)):
        rules.append("org_host")
    if INTERNAL_TOOL_RE.search(line):
        rules.append("internal_tool_url")
    if INTERNAL_HOST_RE.search(line):
        rules.append("internal_host")
    if PRIVATE_IP_RE.search(line):
        rules.append("private_ip")
    if LOCAL_PATH_RE.search(line):
        rules.append("local_path")
    return rules


def tracked_files() -> list:
    out = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"])
    return [entry.decode("utf-8") for entry in out.split(b"\x00") if entry]


def test_tracked_files_contain_no_internal_references():
    findings = []
    for rel_path in tracked_files():
        path = ROOT / rel_path
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if b"\x00" in raw:
            continue
        for lineno, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
            for rule in scan_line(line):
                if (rel_path, rule) not in ALLOWED_FILE_RULES:
                    findings.append(f"{rel_path}:{lineno}: {rule}")
    assert not findings, "Internal reference pattern(s) found:\n" + "\n".join(findings)


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        ("/".join(("https://github.com/machina-sports", "unlisted-repo")), ["org_repo"]),
        ("-".join(("machina", "example", "api")), ["org_repo"]),
        ("@".join(("person", "machina.gg")), ["org_email"]),
        (".".join(("https://internal-preview", "machina", "gg")), ["org_host"]),
        ("/".join(("https://app.clickup" + ".com", "t", "abc12345")), ["internal_tool_url"]),
        ("/".join(("https://workspace.slack" + ".com", "archives", "C01")), ["internal_tool_url"]),
        (".".join(("service", "default", "svc", "cluster", "local")), ["internal_host"]),
        (".".join(("10", "24", "0", "15")), ["private_ip"]),
        ("/".join(("", "Users", "developer", "project")), ["local_path"]),
        ("/".join(("", "home", "developer", "project")), ["local_path"]),
        ("https://github.com/machina-sports/sports-skills.git", []),
        ("https://agents.machina.gg and hello@machina.gg", []),
        ("https://example.com/home/scoreboard", []),
    ],
)
def test_scan_line_shapes(sample, expected):
    assert scan_line(sample) == expected
