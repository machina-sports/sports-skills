"""Reproduce a missing MLB/NHL team alias. Publication is explicitly opt-in."""

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
REPO = "machina-sports/sports-skills"
FIXTURE = Path("tests/fixtures/team_aliases.json")
SOURCES = {
    "mlb": ("baseball/mlb", "https://statsapi.mlb.com/api/v1/teams?sportId=1", 30),
    "nhl": ("hockey/nhl", "https://api-web.nhle.com/v1/standings/now", 32),
}


def code(value):
    if not isinstance(value, str) or not re.fullmatch("[A-Z]{2,4}", value):
        raise ValueError("Invalid team code")
    return value


def match(espn, official, size):
    def index(rows):
        teams = {}
        for name, abbr in rows:
            decomposed = unicodedata.normalize("NFD", name).strip().casefold()
            key = "".join(c for c in decomposed if not unicodedata.combining(c))
            if not key or key in teams or abbr in teams.values():
                raise ValueError("Ambiguous team identity")
            teams[key] = code(abbr)
        if len(teams) != size:
            raise ValueError("Incomplete or changed league membership")
        return teams

    left, right = index(espn), index(official)
    if left.keys() != right.keys():
        raise ValueError("Club names disagree")
    shared = set(left.values()) & set(right.values())
    pairs = {abbr: right[name] for name, abbr in left.items()}
    if any(pairs[key] != key for key in shared):
        raise ValueError("Same code denotes different clubs")
    return pairs


def propose(pairs, team, aliases):
    """Refuse reassignment, collisions with historical entries or unrelated drift."""
    if team not in pairs:
        raise ValueError("Unknown ESPN team")
    target = pairs[team]
    if any(k != team and aliases.get(k, k) != v for k, v in pairs.items()):
        raise ValueError("Another club has a discrepancy")
    if any(k != team and v == target for k, v in aliases.items()):
        raise ValueError("Reverse mapping conflict")
    if aliases.get(team, team) == target:
        return None
    if team in aliases or team in aliases.values() or target in aliases or target in aliases.values():
        raise ValueError("Existing mapping conflicts with report")
    return {**aliases, team: target}


def catalogs(league, out, report):
    sport, url, size = SOURCES[league]

    def fetch(label, address):
        response = requests.get(address, timeout=15, allow_redirects=False)
        # NHL /now redirects once to the current standings date.
        if label == "nhl" and response.status_code == 307:
            address = response.headers.get("Location", "")
            if not re.fullmatch(r"https://api-web[.]nhle[.]com/v1/standings/[0-9]{4}-[0-9]{2}-[0-9]{2}", address):
                raise ValueError("Unexpected NHL standings redirect")
            response = requests.get(address, timeout=15, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError(f"{label} returned {response.status_code}")
        (out / f"{label}.json").write_bytes(response.content)
        report[label] = {"url": address, "sha256": hashlib.sha256(response.content).hexdigest()}
        return response.json()

    feed = fetch("espn", f"https://site.api.espn.com/apis/site/v2/sports/{sport}/teams?limit=100")
    clubs = fetch(league, url)
    competition = feed["sports"][0]["leagues"][0]
    if competition["abbreviation"] != league.upper():
        raise ValueError("Wrong ESPN league")
    espn = [(r["team"]["displayName"], r["team"]["abbreviation"]) for r in competition["teams"]]
    if league == "mlb":
        official = [(r["name"], r["abbreviation"]) for r in clubs["teams"]]
    else:
        official = [(r["teamName"]["default"], r["teamAbbrev"]["default"]) for r in clubs["standings"]]
    return match(espn, official, size)


def run(*args, cwd=ROOT):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def issue_case(title):
    item = re.fullmatch(r"Team alias: (nhl|mlb) ([A-Z]{2,4})", title)
    if not item:
        raise ValueError("Expected issue title like Team alias: nhl LA")
    return item.groups()


def repair(tree, out, report, pairs, publish, check_only=False):
    league, team = report["league"], report["team"]
    case = f"{league}-{team}"
    source = Path("src/sports_skills") / league / "_stats.py"
    original = (tree / source).read_text()
    prefix = f"_ESPN_TO_{league.upper()} = "
    (line,) = [s for s in original.splitlines() if s.startswith(prefix)]
    aliases = ast.literal_eval(line[len(prefix) :])
    candidate = propose(pairs, team, aliases)
    official = pairs[team]
    report.update(official=official, before=aliases.get(team, team), clubs=len(pairs))
    cases = json.loads((tree / FIXTURE).read_text())
    if cases.get(case, official) != official:
        raise ValueError("Report contradicts regression history")
    cases[case] = official
    (tree / FIXTURE).write_text(json.dumps(cases, indent=2, sort_keys=True) + "\n")

    def check(label, *cmd):
        with (out / label).open("w") as log:
            return subprocess.run(
                cmd,
                cwd=tree,
                env={**os.environ, "PYTHONPATH": "src"},
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=300,
            ).returncode

    test = f"tests/test_team_aliases.py::test_team_alias[{case}]"
    status = check("before.log", sys.executable, "-m", "pytest", "-q", test)
    if candidate is None and status == 0:
        report["status"] = "already-correct"
        return
    if (
        candidate is None
        or status != 1
        or "AssertionError: team alias mismatch" not in (out / "before.log").read_text()
    ):
        raise ValueError("Failure did not reproduce as a missing team alias")
    if check_only:
        raise ValueError("Missing alias in the checked revision")
    (tree / source).write_text(original.replace(line, prefix + json.dumps(candidate, sort_keys=True), 1))
    if check("after.log", sys.executable, "-m", "pytest", "-q", test) or check("gate.log", "./scripts/verify-sdlc"):
        raise ValueError("Repair failed verification")
    run("git", "diff", "--check", cwd=tree)
    patch = subprocess.check_output(["git", "diff", "--", source, FIXTURE], cwd=tree, text=True)
    (out / "repair.patch").write_text(patch)
    title = f"fix({league}): resolve ESPN {team} to {official}"
    body = (
        f"Both providers list the same {len(pairs)} clubs by unique name. "
        f"The missing {team} → {official} mapping reproduced on {report['base'][:12]}."
        f"\n\n`{test}` failed before the change and passed afterward. "
        "The local `scripts/verify-sdlc` gate passed.\n\n"
        f"Sources checked {report['time']}: [ESPN]({report['espn']['url']}) and "
        f"[league]({report[league]['url']}).\n\n"
        f"ESPN SHA-256 `{report['espn']['sha256']}`\n\nLeague SHA-256 `{report[league]['sha256']}`\n\n"
        "Recheck after release with "
        f"`python -m scripts.repair_alias {league} {team} --check --out /tmp/{case}-recheck`."
    )
    if report.get("issue"):
        body += f"\n\nRefs #{report['issue']}"
    report.update(status="verified", after=official)
    (out / "pr.md").write_text(body + "\n")
    if publish:
        base = run("git", "branch", "--show-current")
        remote = run("git", "remote", "get-url", "--push", "origin")
        if (
            base not in {"main", "sdlc/verified-behavior", "sdlc/team-alias-repair"}
            or remote != f"https://github.com/{REPO}.git"
        ):
            raise ValueError("Unexpected publication target")
        if run("git", "ls-remote", "origin", f"refs/heads/{base}").split()[0] != report["base"]:
            raise ValueError("Base moved")
        branch = f"repair/{case.lower()}-{official.lower()}"
        existing = run("gh", "pr", "list", "--repo", REPO, "--head", branch, "--state", "open", "--json", "url")
        if json.loads(existing):
            raise ValueError("An open repair already exists for this mapping")
        run("git", "add", "--", source, FIXTURE, cwd=tree)
        run("git", "commit", "-m", title, cwd=tree)
        if run("git", "diff", report["base"], "HEAD", cwd=tree) != patch.strip():
            raise ValueError("Commit differs from verified patch")
        run("git", "push", "origin", f"HEAD:refs/heads/{branch}", cwd=tree)
        report["branch"] = branch
        report["pr"] = run(
            "gh",
            "pr",
            "create",
            "--repo",
            REPO,
            "--draft",
            "--base",
            base,
            "--head",
            branch,
            "--title",
            title,
            "--body-file",
            out / "pr.md",
        )
        report["status"] = "draft-open"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("league", nargs="?", choices=SOURCES)
    parser.add_argument("team", nargs="?", help="Reported ESPN team abbreviation")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--issue", type=int, help="Open sports-skills issue with a structured title")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Fail on drift without proposing a patch")
    mode.add_argument("--publish", action="store_true", help="Push a verified fix and open a draft PR")
    args = parser.parse_args()
    if args.issue is not None:
        if args.league or args.team or args.issue <= 0:
            parser.error("Supply a positive issue number or a league and code")
        issue = json.loads(run("gh", "issue", "view", str(args.issue), "--repo", REPO, "--json", "title,state"))
        if issue["state"] != "OPEN":
            parser.error("Issue is closed")
        args.league, args.team = issue_case(issue["title"])
    elif not args.league or not args.team:
        parser.error("Supply --issue or a league and code")
    out = args.out.resolve()
    out.mkdir(mode=0o700, parents=True)
    report = dict(
        issue=args.issue,
        league=args.league,
        team=code(args.team),
        time=datetime.now(timezone.utc).isoformat(),
        base=run("git", "rev-parse", "HEAD"),
        status="stopped",
    )
    try:
        if run("git", "status", "--porcelain"):
            raise ValueError("Start from a clean checkout")
        pairs = catalogs(args.league, out, report)
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp) / "checkout"
            run("git", "worktree", "add", "--detach", tree, report["base"])
            try:
                repair(tree, out, report, pairs, args.publish, args.check)
            finally:
                run("git", "worktree", "remove", "--force", tree)
    except Exception as exc:
        report.update(status="stopped", reason=str(exc))
        raise
    finally:
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(report["status"], out)


if __name__ == "__main__":
    main()
