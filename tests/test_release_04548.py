"""Release gates for the sports-skills 0.45.48 distribution candidate."""

import ast
import email
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import textwrap
import time
import zipfile
from contextvars import ContextVar
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.45.48"
TAG = f"v{VERSION}"
REVIEWED_SOURCE_COMMIT = "2a2e3d52dcfb916eb871ce9ebc46359e78343b8f"
REVIEWED_SOURCE_TREE = "df4c5e2df76b94d092696fef80a2ddf5d23c6825"
SOURCE_DATE_EPOCH = 1798806463
AUTHORITY = ROOT / "release" / VERSION / "SHA256SUMS"
REVIEW_RECEIPT = ROOT / "release" / VERSION / "review-receipt.json"
WHEEL_NAME = f"sports_skills-{VERSION}-py3-none-any.whl"
SDIST_NAME = f"sports_skills-{VERSION}.tar.gz"
MARKETS_CONNECTOR = "sports_skills/markets/_connector.py"
NBA_CONNECTOR = "sports_skills/nba/_connector.py"
CBB_CONNECTOR = "sports_skills/cbb/_connector.py"
FOOTBALL_CONNECTOR = "sports_skills/football/_connector.py"
ESPN_BASE = "sports_skills/_espn_base.py"
MLB_CONNECTOR = "sports_skills/mlb/_connector.py"
GOLF_CONNECTOR = "sports_skills/golf/_connector.py"
F1_CONNECTOR = "sports_skills/f1/_connector.py"
SCOREBOARD_SPORTS = ("nba", "nfl", "mlb", "nhl", "wnba", "cfb", "cbb")
GLEAGUE_SOURCES = {
    "sports_skills/gleague/__init__.py",
    "sports_skills/gleague/_cdn.py",
    "sports_skills/gleague/_connector.py",
    "sports_skills/gleague/_stats.py",
}
GLEAGUE_COMMANDS = (
    "get_teams",
    "get_scoreboard",
    "get_schedule",
    "get_standings",
    "get_team_roster",
    "get_team_schedule",
    "get_game_summary",
    "get_play_by_play",
    "get_news",
    "get_live_boxscore",
    "get_live_playbyplay",
    "find_nba_player",
    "get_nbastats_game_log",
    "get_nbastats_player_career",
    "get_nbastats_team_stats",
    "get_nbastats_shot_chart",
    "get_nbastats_play_by_play",
    "get_nbastats_advanced_boxscore",
    "get_nbastats_leaders",
)
POLYMARKET_TODAYS_PARAMS = ("offset", "date", "timezone", "compact", "sports_market_types")


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _authority_rows():
    rows = AUTHORITY.read_text(encoding="ascii").splitlines()
    assert len(rows) == 2
    parsed = []
    for row in rows:
        match = re.fullmatch(r"([0-9a-f]{64})  ([^/\\]+)", row)
        assert match is not None, row
        parsed.append(match.groups())
    assert [name for _, name in parsed] == [WHEEL_NAME, SDIST_NAME]
    return dict(parsed)


def _build(output, root=ROOT):
    env = os.environ.copy()
    env["SOURCE_DATE_EPOCH"] = str(SOURCE_DATE_EPOCH)
    subprocess.run(
        [sys.executable, str(root / "packaging/release.py"), str(root), str(output)],
        check=True,
        cwd=root,
        env=env,
    )
    assert sorted(path.name for path in output.iterdir()) == sorted([SDIST_NAME, WHEEL_NAME])
    return output / WHEEL_NAME, output / SDIST_NAME


def _assert_checksum_file_is_not_an_artifact_input(wheel, sdist):
    with zipfile.ZipFile(wheel) as archive:
        assert not any(name.endswith("SHA256SUMS") for name in archive.namelist())
    with tarfile.open(sdist, "r:gz") as archive:
        assert not any(name.endswith("SHA256SUMS") for name in archive.getnames())


def _polymarket_surface(wrapper_source, cli_source):
    wrapper = {
        node.name: [arg.arg for arg in node.args.kwonlyargs]
        for node in ast.parse(wrapper_source).body
        if isinstance(node, ast.FunctionDef)
    }
    registry = next(
        node.value
        for node in ast.parse(cli_source).body
        if isinstance(node, ast.Assign) and [getattr(target, "id", None) for target in node.targets] == ["_REGISTRY"]
    )
    modules = {key.value: value for key, value in zip(registry.keys, registry.values)}
    cli = ast.literal_eval(modules["polymarket"])
    return wrapper, cli


@pytest.fixture(scope="session")
def release_builds(tmp_path_factory):
    first = tmp_path_factory.mktemp("release-build-a")
    second = tmp_path_factory.mktemp("release-build-b")
    return _build(first), _build(second)


def test_every_active_version_surface_is_04548():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    package = (ROOT / "src/sports_skills/__init__.py").read_text(encoding="utf-8")
    phase1 = (ROOT / "src/sports_skills/canonical/_phase1.py").read_text(encoding="utf-8")
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

    assert re.search(r'^version = "0\.45\.48"$', pyproject, re.MULTILINE)
    assert re.search(r'^__version__ = "0\.45\.48"$', package, re.MULTILINE)
    assert '"package_version": "0.45.48"' in phase1
    assert re.search(r'(?ms)^name = "sports-skills"\nversion = "0\.45\.48"$', lock)
    assert changelog.startswith("## [0.45.48]\n")
    current, changelog = changelog.split("\n## [0.45.47]\n", 1)
    assert "0.45.10 to 0.45.47 were tagged but not published" in current and "gets its own market" in current
    changelog = "## [0.45.47]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.46]\n", 1)
    assert "0.45.10 to 0.45.46 were tagged but not published" in current and "found in one read" in current
    changelog = "## [0.45.46]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.45]\n", 1)
    assert "0.45.10 to 0.45.45 were tagged but not published" in current and "`get_game_preview`" in current
    changelog = "## [0.45.45]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.44]\n", 1)
    assert "0.45.10 to 0.45.44 were tagged but not published" in current and "`explain_price_move`" in current
    changelog = "## [0.45.44]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.43]\n", 1)
    assert "0.45.10 to 0.45.43 were tagged but not published" in current and "why a team has no open line" in current
    changelog = "## [0.45.43]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.42]\n", 1)
    assert "0.45.10 to 0.45.42 were tagged but not published" in current and "game-winner list" in current
    changelog = "## [0.45.42]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.41]\n", 1)
    assert "0.45.10 to 0.45.41 were tagged but not published" in current and "`get_nhlstats_shot_attempts`" in current
    changelog = "## [0.45.41]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.40]\n", 1)
    assert "0.45.10 to 0.45.40 were tagged but not published" in current and "`shot_share`" in current
    changelog = "## [0.45.40]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.39]\n", 1)
    assert "0.45.10 to 0.45.39 were tagged but not published" in current and "each lookup that takes a team finds it" in current
    changelog = "## [0.45.39]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.38]\n", 1)
    assert "0.45.10 to 0.45.38 were tagged but not published" in current and "`get_news` finds a team" in current
    changelog = "## [0.45.38]\n" + changelog
    current, changelog = changelog.split("\n## [0.45.37]\n", 1)
    assert "0.45.10 to 0.45.37 were tagged but not published" in current and "mma: `get_rankings`" in current
    current, changelog = changelog.split("\n## [0.45.36]\n", 1)
    assert "0.45.10 to 0.45.36 were tagged but not published" in current and "counts the ATP and WTA Finals" in current
    current, changelog = changelog.split("\n## [0.45.35]\n", 1)
    assert "0.45.10 to 0.45.35 were tagged but not published" in current and "reads a career's bouts several at a time" in current
    current, changelog = changelog.split("\n## [0.45.34]\n", 1)
    assert "0.45.10 to 0.45.34 were tagged but not published" in current and "a driver comparison counts each driver's whole season" in current
    current, changelog = changelog.split("\n## [0.45.33]\n", 1)
    assert "0.45.10 to 0.45.33 were tagged but not published" in current and "`season_leaders`" in current
    current, changelog = changelog.split("\n## [0.45.32]\n", 1)
    assert "0.45.10 to 0.45.32 were tagged but not published" in current and "`top_scorers`" in current and "`player_tops_withheld`" in current
    current, changelog = changelog.split("\n## [0.45.31]\n", 1)
    assert "0.45.10 to 0.45.31 were tagged but not published" in current and "`other_team_games`" in current and "Doubleheader" in current
    current, changelog = changelog.split("\n## [0.45.30]\n", 1)
    assert "0.45.10 to 0.45.30 were tagged but not published" in current and "`neutral_site`" in current and "New Orleans Bowl" in current
    current, changelog = changelog.split("\n## [0.45.29]\n", 1)
    assert "0.45.10 to 0.45.29 were tagged but not published" in current and "`not_listed_status`" in current and "`player_points`" in current
    current, changelog = changelog.split("\n## [0.45.28]\n", 1)
    assert "0.45.10 to 0.45.28 were tagged but not published" in current and "`best_of_day`" in current
    current, changelog = changelog.split("\n## [0.45.27]\n", 1)
    assert "0.45.10 to 0.45.27 were tagged but not published" in current and "`price_at`" in current
    current, changelog = changelog.split("\n## [0.45.26]\n", 1)
    assert "0.45.10 to 0.45.26 were tagged but not published" in current and "`get_player_live_stats`" in current
    current, changelog = changelog.split("\n## [0.45.25]\n", 1)
    assert "0.45.10 to 0.45.25 were tagged but not published" in current and "`playoff_series`" in current
    current, changelog = changelog.split("\n## [0.45.24]\n", 1)
    assert "0.45.10 to 0.45.24 were tagged but not published" in current and "`buy_price`" in current
    current, changelog = changelog.split("\n## [0.45.23]\n", 1)
    assert "0.45.10 to 0.45.23 were tagged but not published" in current and "`next_game_any_competition`" in current
    current, changelog = changelog.split("\n## [0.45.22]\n", 1)
    assert "0.45.10 to 0.45.22 were tagged but not published" in current and "`line_behind`" in current
    current, changelog = changelog.split("\n## [0.45.21]\n", 1)
    assert "0.45.10 to 0.45.21 were tagged but not published" in current and "`get_fantasy_projections`" in current
    current, changelog = changelog.split("\n## [0.45.20]\n", 1)
    assert "0.45.10 to 0.45.20 were tagged but not published" in current and "`get_team_rankings`" in current
    current, changelog = changelog.split("\n## [0.45.19]\n", 1)
    assert "0.45.10 to 0.45.19 were tagged but not published" in current and "`next_event`" in current
    current, changelog = changelog.split("\n## [0.45.18]\n", 1)
    assert "0.45.10 to 0.45.18 were tagged but not published" in current and "`get_player_status`" in current
    current, changelog = changelog.split("\n## [0.45.17]\n", 1)
    assert "0.45.10 to 0.45.17 were tagged but not published" in current and "`get_season_odds`" in current
    current, changelog = changelog.split("\n## [0.45.16]\n", 1)
    assert "0.45.10 to 0.45.16 were tagged but not published" in current and "`get_hot_players`" in current
    current, changelog = changelog.split("\n## [0.45.15]\n", 1)
    assert "0.45.10 to 0.45.15 were tagged but not published" in current
    assert "`official_report`" in current and "`days_off`" in current and "`longshots_left_out`" in current
    current, changelog = changelog.split("\n## [0.45.14]\n", 1)
    assert "0.45.10 to 0.45.14 were tagged but not published" in current
    assert "`get_player_props`" in current and "`get_game_lines`" in current and "`season_stats`" in current and "Dončić" in current
    current, changelog = changelog.split("\n## [0.45.13]\n", 1)
    assert "0.45.10 to 0.45.13 were tagged but not published" in current
    assert "`in_playoff_position`" in current and "`round_name`" in current and "Too Many Requests" in current
    current, changelog = changelog.split("\n## [0.45.12]\n", 1)
    assert "0.45.10, 0.45.11 and 0.45.12 were tagged but not published" in current
    assert "`get_player_status`" in current and "`season_type`" in current and "`next_race`" in current
    newest, changelog = changelog.split("\n## [0.45.11]\n", 1)
    assert "0.45.10 and 0.45.11 were tagged but not published" in newest
    assert "exactly 10 cents" in newest and "0.35 and 0.65" in newest
    assert "`polymarket_markets` still shows the prices the listing returned" in newest
    latest, changelog = changelog.split("\n## [0.45.10]\n", 1)
    assert "`book_mid`" in latest and "`outcome_price`" in latest
    assert "get_player_game_log" in changelog.split("## [0.45.8]")[0]
    current = changelog.split("\n## [0.45.9]\n", 1)[0]
    assert "team names supplied by OpenDota" in current
    for name in ("`get_season_schedule`", "`get_daily_schedule`", "`get_team_schedule`", "`search_team`"):
        assert name in current
    assert "`last_game` and `next_game`" in current and "`shootout`" in current
    assert "`get_championship_standings`" in current and "seasons without sprints" in current
    assert "return an error if a results page fails to load" in current
    assert "`home_ticker` and `away_ticker`" in current
    assert "no games are dropped" not in current and "part of a season" not in current
    assert "## [Unreleased]" not in changelog
    entry, previous = changelog.split("\n## [0.45.7]\n", 1)
    assert "`nba.get_team_scoring`" in entry and "`kalshi_markets`" in entry
    assert "finds season champion events" in previous
    for manifest in ("plugin.json", ".claude-plugin/plugin.json", "gemini-extension.json"):
        assert json.loads((ROOT / manifest).read_text(encoding="utf-8"))["version"] == VERSION


def test_release_source_and_epoch_match_review_receipt():
    receipt = json.loads(REVIEW_RECEIPT.read_text(encoding="ascii"))
    assert type(receipt) is dict
    assert receipt == {
        "schema": "sports-skills-release-review-receipt-v1",
        "reviewed_source_commit": REVIEWED_SOURCE_COMMIT,
        "reviewed_source_tree": REVIEWED_SOURCE_TREE,
        "source_date_epoch": SOURCE_DATE_EPOCH,
    }
    assert {key: type(value) for key, value in receipt.items()} == {
        "schema": str,
        "reviewed_source_commit": str,
        "reviewed_source_tree": str,
        "source_date_epoch": int,
    }

    release_source = (ROOT / "packaging/release.py").read_text(encoding="utf-8")
    verify_source = (ROOT / "packaging/verify_release.py").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/publish.yml").read_text(encoding="utf-8")
    assert f'REVIEWED_SOURCE_COMMIT = "{receipt["reviewed_source_commit"]}"' in release_source
    assert f"SOURCE_DATE_EPOCH = {receipt['source_date_epoch']}" in release_source
    assert f'VERSION = "{VERSION}"' in release_source
    assert f'SOURCE_COMMIT = "{receipt["reviewed_source_commit"]}"' in verify_source
    assert f'VERSION = "{VERSION}"' in verify_source
    assert (
        '"Reviewed source" = '
        f'"https://github.com/machina-sports/sports-skills/tree/{receipt["reviewed_source_commit"]}"'
    ) in pyproject
    assert f'REVIEWED_SOURCE_COMMIT: "{receipt["reviewed_source_commit"]}"' in workflow
    assert f'SOURCE_DATE_EPOCH: "{receipt["source_date_epoch"]}"' in workflow


def test_previous_release_receipt_is_unchanged():
    receipt = json.loads((ROOT / "release/0.45.7/review-receipt.json").read_text(encoding="ascii"))
    assert receipt == {
        "schema": "sports-skills-release-review-receipt-v1",
        "reviewed_source_commit": "f4fac5847a086d6ae6cea85f3e0b1122a2690a99",
        "reviewed_source_tree": "b7afa28a53efb517de9501697e065c4cb8d16917",
        "source_date_epoch": 1797637398,
    }


def test_both_builds_reproduce_the_checksum_authority(release_builds):
    authority = _authority_rows()
    for wheel, sdist in release_builds:
        assert authority == {_sha256(wheel): WHEEL_NAME, _sha256(sdist): SDIST_NAME}
        _assert_checksum_file_is_not_an_artifact_input(wheel, sdist)


def test_two_clean_builds_are_byte_identical(release_builds):
    (wheel_a, sdist_a), (wheel_b, sdist_b) = release_builds
    assert wheel_a.read_bytes() == wheel_b.read_bytes()
    assert sdist_a.read_bytes() == sdist_b.read_bytes()


def test_artifact_metadata_provenance_license_and_dependencies_are_exact(release_builds):
    wheel, _ = release_builds[0]
    with zipfile.ZipFile(wheel) as archive:
        metadata_name = next(name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        metadata = email.message_from_bytes(archive.read(metadata_name))

    assert metadata["Name"] == "sports-skills"
    assert metadata["Version"] == VERSION
    assert metadata["Requires-Python"] == ">=3.9.10"
    assert metadata.get_all("License-Expression") == ["MIT"]
    assert metadata.get_all("License-File") == ["LICENSE"]
    assert metadata.get_all("Project-URL") == [
        f"Reviewed source, https://github.com/machina-sports/sports-skills/tree/{REVIEWED_SOURCE_COMMIT}"
    ]
    assert not any(
        requirement.casefold().startswith(("machina-sports-canonical", "machina_sports_canonical"))
        for requirement in metadata.get_all("Requires-Dist", [])
    )


def test_artifact_member_metadata_and_package_inventory_are_exact(release_builds):
    wheel, sdist = release_builds[0]
    source_files = {
        path.relative_to(ROOT / "src").as_posix()
        for path in (ROOT / "src/sports_skills").rglob("*")
        if path.is_file() and path.suffix not in {".pyc", ".pyo"} and "__pycache__" not in path.parts
    }

    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        packaged = {name for name in names if name.startswith("sports_skills/")}
        assert packaged == source_files
        assert not any("__pycache__" in name or name.endswith((".pyc", ".pyo")) for name in names)
        assert not any(name.startswith(("tests/", ".hermes/", "release/")) for name in names)
        expected_time = time.gmtime(SOURCE_DATE_EPOCH)[:5] + (SOURCE_DATE_EPOCH % 60 // 2 * 2,)
        assert {item.date_time for item in archive.infolist()} == {expected_time}

    with tarfile.open(sdist, "r:gz") as archive:
        members = archive.getmembers()
        prefix = f"sports_skills-{VERSION}/"
        packaged = {
            member.name.removeprefix(prefix + "src/")
            for member in members
            if member.isfile() and member.name.startswith(prefix + "src/sports_skills/")
        }
        assert packaged == source_files
        assert {member.mtime for member in members} == {SOURCE_DATE_EPOCH}
        assert {member.uid for member in members} == {0}
        assert {member.gid for member in members} == {0}
        assert {member.uname for member in members} == {""}
        assert {member.gname for member in members} == {""}
        assert not any(
            part in member.name
            for member in members
            for part in ("/.git/", "/.hermes/", "/release/", "/tests/", "/__pycache__/")
        )


def test_artifacts_ship_the_score_preserving_markets_connector(release_builds):
    wheel, sdist = release_builds[0]
    with zipfile.ZipFile(wheel) as archive:
        wheel_connector = archive.read(MARKETS_CONNECTOR).decode("utf-8")
    with tarfile.open(sdist, "r:gz") as archive:
        sdist_connector = archive.extractfile(f"sports_skills-{VERSION}/src/{MARKETS_CONNECTOR}").read().decode("utf-8")

    assert wheel_connector == sdist_connector == (ROOT / "src" / MARKETS_CONNECTOR).read_text(encoding="utf-8")
    tree = ast.parse(wheel_connector)
    module_imports = {
        name
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for name in ([alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module])
    }
    assert not any(name and name.startswith(("requests", "feedparser")) for name in module_imports)
    extract = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_extract_games")
    assert '"score": c.get("score")' in ast.get_source_segment(wheel_connector, extract)


def test_artifacts_ship_the_league_calendar_nba_connector(release_builds):
    wheel, sdist = release_builds[0]
    with zipfile.ZipFile(wheel) as archive:
        wheel_connector = archive.read(NBA_CONNECTOR).decode("utf-8")
    with tarfile.open(sdist, "r:gz") as archive:
        sdist_connector = archive.extractfile(f"sports_skills-{VERSION}/src/{NBA_CONNECTOR}").read().decode("utf-8")

    assert wheel_connector == sdist_connector == (ROOT / "src" / NBA_CONNECTOR).read_text(encoding="utf-8")
    tree = ast.parse(wheel_connector)
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    assert 'LEAGUE_TZ = ZoneInfo("America/New_York")' in wheel_connector
    assert '"game_date": _league_date(' in ast.get_source_segment(wheel_connector, functions["_normalize_event"])
    plays = ast.get_source_segment(wheel_connector, functions["_normalize_plays"])
    assert "_summary_teams(summary_data)" in plays and '"team": abbreviation.get(' in plays
    assert '"day": day_info.get("date", "") or (date or "")' in ast.get_source_segment(
        wheel_connector, functions["get_scoreboard"]
    )


def test_artifacts_ship_the_bpi_paginating_cbb_connector(release_builds):
    wheel, sdist = release_builds[0]
    with zipfile.ZipFile(wheel) as archive:
        wheel_connector = archive.read(CBB_CONNECTOR).decode("utf-8")
    with tarfile.open(sdist, "r:gz") as archive:
        sdist_connector = archive.extractfile(f"sports_skills-{VERSION}/src/{CBB_CONNECTOR}").read().decode("utf-8")

    assert wheel_connector == sdist_connector == (ROOT / "src" / CBB_CONNECTOR).read_text(encoding="utf-8")
    tree = ast.parse(wheel_connector)
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    for name in ("_fetch_bpi_for_team", "get_power_index", "get_tournament_projections"):
        body = ast.get_source_segment(wheel_connector, functions[name])
        assert 'pagination.get("pages", 1)' in body
        assert "pageCount" not in body


def test_artifacts_ship_the_liga_mx_football_connector(release_builds):
    wheel, sdist = release_builds[0]
    with zipfile.ZipFile(wheel) as archive:
        wheel_connector = archive.read(FOOTBALL_CONNECTOR).decode("utf-8")
    with tarfile.open(sdist, "r:gz") as archive:
        sdist_connector = (
            archive.extractfile(f"sports_skills-{VERSION}/src/{FOOTBALL_CONNECTOR}").read().decode("utf-8")
        )

    assert wheel_connector == sdist_connector == (ROOT / "src" / FOOTBALL_CONNECTOR).read_text(encoding="utf-8")
    tree = ast.parse(wheel_connector)
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    assert '"fduk": "MEX"' in wheel_connector
    assert '"MEX": {"season_start_month": 7}' in wheel_connector
    assert "if div in _FDUK_EXTRA_DIVS:" in ast.get_source_segment(wheel_connector, functions["_fduk_fetch_season"])
    assert "clubelo_covers=False" in ast.get_source_segment(wheel_connector, functions["get_team_strength"])


def _shipped_source(release_builds, member):
    wheel, sdist = release_builds[0]
    with zipfile.ZipFile(wheel) as archive:
        wheel_source = archive.read(member).decode("utf-8")
    with tarfile.open(sdist, "r:gz") as archive:
        sdist_source = archive.extractfile(f"sports_skills-{VERSION}/src/{member}").read().decode("utf-8")
    assert wheel_source == sdist_source == (ROOT / "src" / member).read_text(encoding="utf-8")
    return wheel_source


def test_artifacts_ship_the_news_injury_and_schedule_helpers(release_builds):
    source = _shipped_source(release_builds, ESPN_BASE)
    functions = {node.name: node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)}
    assert {"article_team_ids", "espn_news", "broadcast_names", "competitor_record"} <= set(functions)
    assert 'params = {"team": team_id} if team_id else {}' in ast.get_source_segment(source, functions["news_query"])
    assert '_ATHLETE_LINK_ID = re.compile(r"/player/(?:\\w+/)?_/id/(\\d+)(?:/|$)")' in source
    assert 'if athlete.get("id") not in (None, ""):' in ast.get_source_segment(source, functions["_injured_athlete_id"])
    for league in ("nba", "nhl", "mlb", "wnba", "cfb", "cbb"):
        connector = (ROOT / "src/sports_skills" / league / "_connector.py").read_text(encoding="utf-8")
        assert "return espn_news(SPORT_PATH, " in connector
    for league in ("nba", "nhl", "nfl", "mlb", "wnba", "cfb", "cbb"):
        connector = (ROOT / "src/sports_skills" / league / "_connector.py").read_text(encoding="utf-8")
        assert '"record": competitor_record(c),' in connector and "broadcasts = broadcast_names(comp)" in connector


def test_artifacts_ship_mlb_bats_throws_and_nba_event_summary(release_builds):
    mlb = _shipped_source(release_builds, MLB_CONNECTOR)
    assert '"bats_throws": _bats_throws(athlete),' in mlb
    nba = _shipped_source(release_builds, NBA_CONNECTOR)
    assert "def get_event_summary(request_data):" in nba
    cli = _shipped_source(release_builds, "sports_skills/cli.py")
    nba_registry = cli.split('    "nba": {\n', 1)[1].split("\n    },\n", 1)[0]
    assert '"get_event_summary": {"required": ["event_id"]}' in nba_registry
    assert '"--start-time-precision"' in cli


def test_artifacts_ship_the_espn_shape_and_leaders_fixes(release_builds):
    source = _shipped_source(release_builds, ESPN_BASE)
    functions = {node.name for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)}
    assert {"team_logo", "scoreboard_season", "leaders_limit", "_league_team_names"} <= functions
    assert "def _resolve_leaders(categories: list, limit=None) -> list:" in source
    assert 'if inj.get("status") == "Active":' in source
    cbb = _shipped_source(release_builds, "sports_skills/cbb/_connector.py")
    assert '"conf_title_pct", "sos_rank"' in cbb
    for league in ("nba", "nhl", "nfl", "mlb", "wnba", "cfb", "cbb"):
        connector = _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")
        assert '"logo": team_logo(team),' in connector
    for league in ("nba", "nhl", "nfl", "mlb", "wnba"):
        connector = _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")
        assert "leaders_limit(params)" in connector
    cli = _shipped_source(release_builds, "sports_skills/cli.py")
    assert cli.count('"get_leaders": {"optional": ["season", "limit"]}') == 5


def test_artifacts_ship_the_player_game_log(release_builds):
    source = _shipped_source(release_builds, ESPN_BASE)
    assert "def espn_player_game_log(sport_path, params, league=None):" in source
    assert "/apis/common/v3/sports/{sport_path}/athletes/{player_id}/gamelog" in source
    cli = _shipped_source(release_builds, "sports_skills/cli.py")
    entry = '"get_player_game_log": {"required": ["player_id"], "optional": ["season", "season_type", *_SHAPING]}'
    for league in ("wnba", "cfb", "cbb", "nba", "nfl"):
        connector = _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")
        assert 'return espn_player_game_log(SPORT_PATH, request_data.get("params", {}))' in connector
        wrapper = _shipped_source(release_builds, f"sports_skills/{league}/__init__.py")
        assert "def get_player_game_log(" in wrapper
        registry = cli.split(f'    "{league}": {{\n', 1)[1].split("\n    },\n", 1)[0]
        assert entry in registry
    football = _shipped_source(release_builds, FOOTBALL_CONNECTOR)
    assert "return espn_player_game_log(f\"soccer/{league}\", params, league=league)" in football
    assert "league_slug is required" in football
    assert "def get_player_game_log(" in _shipped_source(release_builds, "sports_skills/football/__init__.py")
    football_registry = cli.split('    "football": {\n', 1)[1].split("\n    },\n", 1)[0]
    assert '"required": ["player_id", "league_slug"]' in football_registry
    assert '"playin"' in source and '"Playoff" in name' in source


def test_artifacts_ship_polymarket_gzip_and_kalshi_ticker_matching(release_builds):
    polymarket = _shipped_source(release_builds, "sports_skills/polymarket/_connector.py")
    assert 'req.add_header("Accept-Encoding", "gzip")' in polymarket
    assert "raw = gzip.decompress(raw)" in polymarket
    markets = _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert "def _search_kalshi_game(identity: dict, sport: str, report: dict | None = None)" in markets
    assert 'series = f"{KALSHI_SERIES[sport]}GAME"' in markets
    assert '"nba": {"GS": "GSW", "NO": "NOP", "NY": "NYK", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"}' in markets
    assert "_search_kalshi_game(identity, sport, report=report)" in markets


def test_artifacts_ship_golf_positions_and_the_dashboard_game_identity(release_builds):
    golf = _shipped_source(release_builds, GOLF_CONNECTOR)
    assert '_LEADERBOARD_URL = "https://site.web.api.espn.com/apis/site/v2/sports/golf/leaderboard"' in golf
    assert "def _leaderboard_positions(event_id):" in golf
    # a withdrawal arrives as STATUS_CUT and is only named in the short detail
    assert '"WD": "withdrawn",' in golf
    # ESPN leaves isTie set on golfers it shows no position for
    assert '"is_tie": ranked and bool(position.get("isTie")),' in golf
    assert '_normalize_tournament(events[0], _leaderboard_positions(events[0].get("id")))' in golf

    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert "def _scheduled_game_identity(game: dict) -> dict | None:" in markets
    assert "def _on_the_venue_day(events: list[dict], identity: dict) -> list[dict]:" in markets
    assert '"venue_date": _venue_day(start),' in markets
    assert "_on_the_venue_day(f(i,sp,report=r),i)" in "".join(markets.split())
    # no start time proves no ticker, so the game series is not read at all
    assert 'if not series or not identity.get("dates"):' in markets


def test_artifacts_ship_rematch_start_and_gemini_la_labels(release_builds):
    markets = _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert 'if (scheduled or league == "mlb") and not _same_start(scheduled, identity["start_utc"]):' in markets
    assert '"game_start_time": market.get("game_start_time") or event.get("game_start_time"),' in markets
    assert '{"Los Angeles C": "LA Clippers", "Los Angeles L": "Los Angeles Lakers"}.get(label, label)' in markets
    assert '_side_for_label(team_label) != o["side"]' in markets


def test_artifacts_ship_polymarket_dated_reads_and_broad_sport_listing(release_builds):
    wheel, sdist = release_builds[0]
    wrapper_name = "sports_skills/polymarket/__init__.py"
    with zipfile.ZipFile(wheel) as archive:
        wheel_wrapper = archive.read(wrapper_name).decode("utf-8")
        wheel_cli = archive.read("sports_skills/cli.py").decode("utf-8")
    with tarfile.open(sdist, "r:gz") as archive:
        prefix = f"sports_skills-{VERSION}/src/"
        sdist_wrapper = archive.extractfile(prefix + wrapper_name).read().decode("utf-8")
        sdist_cli = archive.extractfile(prefix + "sports_skills/cli.py").read().decode("utf-8")

    assert wheel_wrapper == sdist_wrapper == (ROOT / "src" / wrapper_name).read_text(encoding="utf-8")
    assert wheel_cli == sdist_cli == (ROOT / "src/sports_skills/cli.py").read_text(encoding="utf-8")
    for wrapper_source, cli_source in ((wheel_wrapper, wheel_cli), (sdist_wrapper, sdist_cli)):
        wrapper, cli = _polymarket_surface(wrapper_source, cli_source)
        assert cli["get_todays_events"]["required"] == ["sport"]
        assert set(POLYMARKET_TODAYS_PARAMS) <= set(cli["get_todays_events"]["optional"])
        assert {"sport", *POLYMARKET_TODAYS_PARAMS} <= set(wrapper["get_todays_events"])
        assert "sport" in cli["get_sports_events"]["optional"]
        assert "sport" in wrapper["get_sports_events"]


def test_artifacts_ship_gleague_modules_cli_registry_and_storefront(release_builds):
    wheel, sdist = release_builds[0]
    with zipfile.ZipFile(wheel) as archive:
        assert GLEAGUE_SOURCES | {"sports_skills/_storefront.py"} <= set(archive.namelist())
        cli = archive.read("sports_skills/cli.py").decode("utf-8")

    with tarfile.open(sdist, "r:gz") as archive:
        assert {f"sports_skills-{VERSION}/src/{name}" for name in GLEAGUE_SOURCES} <= set(archive.getnames())

    assert cli == (ROOT / "src/sports_skills/cli.py").read_text(encoding="utf-8")
    gleague = cli.split('    "gleague": {\n', 1)[1].split("\n    },\n", 1)[0]
    assert tuple(re.findall(r'(?m)^        "(\w+)": ', gleague)) == GLEAGUE_COMMANDS
    assert 'if args.module == "storefront":' in cli


def test_artifacts_ship_gemini_module_and_cli_registry_entries(release_builds):
    wheel, sdist = release_builds[0]
    required = {"sports_skills/gemini/__init__.py", "sports_skills/gemini/_connector.py"}
    with zipfile.ZipFile(wheel) as archive:
        assert required <= set(archive.namelist())
        cli = archive.read("sports_skills/cli.py").decode("utf-8")

    with tarfile.open(sdist, "r:gz") as archive:
        assert {f"sports_skills-{VERSION}/src/{name}" for name in required} <= set(archive.getnames())

    assert cli == (ROOT / "src/sports_skills/cli.py").read_text(encoding="utf-8")
    gemini = cli.split('    "gemini": {\n', 1)[1].split("\n    },\n", 1)[0]
    for command in ("get_events", "get_event", "search_markets", "get_todays_events"):
        assert f'"{command}": ' in gemini


def test_artifacts_ship_the_mma_module_and_the_new_league_commands(release_builds):
    wheel, sdist = release_builds[0]
    required = {
        "sports_skills/mma/__init__.py",
        "sports_skills/mma/_connector.py",
        "sports_skills/mma/_espn.py",
        "sports_skills/mma/_wikipedia.py",
        "sports_skills/metadata/_wikidata.py",
        "sports_skills/mcp_server.py",
    }
    with zipfile.ZipFile(wheel) as archive:
        assert required <= set(archive.namelist())
    with tarfile.open(sdist, "r:gz") as archive:
        assert {f"sports_skills-{VERSION}/src/{name}" for name in required} <= set(archive.getnames())

    cli = _shipped_source(release_builds, "sports_skills/cli.py")
    mma = cli.split('    "mma": {\n', 1)[1].split("\n    },\n", 1)[0]
    for command in ("get_events", "get_fight_card", "get_fighter_bouts", "get_stat_leaders"):
        assert f'"{command}": ' in mma
    for command in (
        "get_nflverse_nextgen_stats",
        "get_nflverse_snap_counts",
        "get_nflverse_pass_rate_over_expected",
        "get_nhlstats_skater_report",
        "get_nbastats_lineups",
        "get_wnbastats_player_stats",
        "get_statcast_leaderboard",
        "get_season_results",
        "get_team_four_factors",
        "get_strokes_gained",
    ):
        assert f'"{command}": ' in cli

    football = _shipped_source(release_builds, FOOTBALL_CONNECTOR)
    assert "def _build_leaders_from_espn(" in football
    mcp_server = _shipped_source(release_builds, "sports_skills/mcp_server.py")
    assert '"mma": ' in mcp_server and "LOCAL_FILE_PARAMS" in mcp_server
    assert 'sys.argv[1] == "mcp"' in cli
    assert "Understat is not answering right now" in football
    assert "def espn_rankings_week(" in _shipped_source(release_builds, ESPN_BASE)


def test_artifacts_ship_clv_score_bets_signature_types_and_prophetx_leagues(release_builds):
    betting = _shipped_source(release_builds, "sports_skills/betting/_calcs.py")
    assert "def clv(request_data: dict) -> dict:" in betting
    assert "def score_bets(request_data: dict) -> dict:" in betting
    wrapper = _shipped_source(release_builds, "sports_skills/betting/__init__.py")
    assert "def clv(" in wrapper and "def score_bets(" in wrapper
    cli = _shipped_source(release_builds, "sports_skills/cli.py")
    registry = cli.split('    "betting": {\n', 1)[1].split("\n    },\n", 1)[0]
    assert '"clv": ' in registry and '"score_bets": ' in registry

    trading = _shipped_source(release_builds, "sports_skills/polymarket/_cli.py")
    assert '"poly_proxy": 1,' in trading and '"poly_gnosis_safe": 2,' in trading
    assert '"proxy": 1,' in trading and '"gnosis-safe": 2,' in trading

    prophetx = _shipped_source(release_builds, "sports_skills/prophetx/_connector.py")
    assert "def _scan_tournaments(sport, warnings=None):" in prophetx
    assert '"mls": "major league soccer",' in prophetx
    assert '"ucl": "uefa champions league",' in prophetx


def test_artifacts_ship_polymarket_us_resolution_and_comparison(release_builds):
    wrapper = _shipped_source(release_builds, "sports_skills/polymarket/__init__.py")
    connector = _shipped_source(release_builds, "sports_skills/polymarket/_connector.py")
    cli = _shipped_source(release_builds, "sports_skills/cli.py")
    assert "def resolve_us_market(" in wrapper
    assert "def resolve_us_market(" in connector and "def _us_bbo(" in connector
    assert '"resolve_us_market": ' in cli.split('    "polymarket": {\n', 1)[1].split("\n    },\n", 1)[0]

    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert "def _lookup_poly_us_event(" in markets and "def _resolve_poly_us_source(" in markets
    assert '"polymarket.us": "polymarket_us"' in markets
    assert '"polymarket_us_markets": poly_us_markets' in markets

    mcp_server = _shipped_source(release_builds, "sports_skills/mcp_server.py")
    assert "redirect" in mcp_server.lower()
    tennis = _shipped_source(release_builds, "sports_skills/tennis/_season.py")
    assert "ATP (?:Tour )?(?:Masters )?\\d+" in tennis
    assert "_PLACE_WINDOW_DAYS = 14" in tennis and "words & _words(c[\"name\"])" in tennis


def test_wheel_ships_novig_module_and_cli_registry_entries(release_builds):
    wheel, _ = release_builds[0]
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        assert {"sports_skills/novig/__init__.py", "sports_skills/novig/_connector.py"} <= names
        cli = archive.read("sports_skills/cli.py").decode("utf-8")

    assert cli == (ROOT / "src/sports_skills/cli.py").read_text(encoding="utf-8")
    novig = cli.split('    "novig": {\n', 1)[1].split("\n    },\n", 1)[0]
    for command in (
        "get_sports_config",
        "get_events",
        "get_event",
        "get_markets",
        "get_market",
        "get_order_book",
        "search_markets",
        "get_todays_events",
    ):
        assert f'"{command}": ' in novig
    markets = cli.split('    "markets": {\n', 1)[1].split("\n    },\n", 1)[0]
    assert '"compare_market_url": {"required": ["url"]}' in markets


def test_installed_wheel_imports_resources_wrappers_and_owner_inventory(release_builds, tmp_path):
    wheel, _ = release_builds[0]
    environment = tmp_path / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(environment)], check=True)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        [str(python), "-m", "pip", "install", "--no-deps", "--no-index", str(wheel)],
        check=True,
        cwd=tmp_path,
    )
    probe = textwrap.dedent(
        f"""
        import hashlib
        import importlib
        import importlib.metadata
        import importlib.resources
        import inspect
        import json
        import pathlib
        import sys
        import types

        distribution = importlib.metadata.distribution("sports-skills")
        assert distribution.version == "{VERSION}"
        root = pathlib.Path(distribution.locate_file(""))
        package = types.ModuleType("sports_skills")
        package.__path__ = [str(root / "sports_skills")]
        package.__package__ = "sports_skills"
        sys.modules["sports_skills"] = package

        canonical = importlib.import_module("sports_skills.canonical")
        football = importlib.import_module("sports_skills.canonical.adapters.football")
        nba = importlib.import_module("sports_skills.canonical.adapters.nba")
        assert pathlib.Path(canonical.__file__).is_relative_to(root)
        assert pathlib.Path(football.__file__).is_relative_to(root)
        assert pathlib.Path(nba.__file__).is_relative_to(root)
        assert str(inspect.signature(canonical.to_successor_envelope)) == "(*, operation, request_bytes, operation_arguments_bytes, output_mode, consumer_tier) -> bytes"
        assert str(inspect.signature(canonical.to_longitudinal_envelope)) == "(*, operation, request_bytes, operation_arguments_bytes, consumer_tier) -> bytes"

        vendored = importlib.resources.files("sports_skills.canonical._vendored")
        receipt = json.loads(vendored.joinpath("VENDORED.json").read_text(encoding="utf-8"))
        runtime = json.loads(vendored.joinpath("data/trusted_loader_manifest_v1.json").read_text(encoding="utf-8"))
        assert receipt["runtime_files"] == runtime["runtime_files"]
        assert receipt["required_data_files"] == runtime["required_data_files"]
        assert receipt["private_symbols"] == runtime["private_symbols"]
        for item in runtime["runtime_files"] + runtime["required_data_files"]:
            payload = vendored.joinpath(item["relative_path"]).read_bytes()
            assert len(payload) == item["byte_length"]
            assert "sha256:" + hashlib.sha256(payload).hexdigest() == item["sha256"]
        successor = importlib.import_module("sports_skills.canonical._vendored.successor")
        assert all(hasattr(successor, item["symbol"]) for item in runtime["private_symbols"])
        assert importlib.util.find_spec("machina_sports_canonical") is None

        connector = importlib.import_module("sports_skills.markets._connector")
        assert pathlib.Path(connector.__file__).is_relative_to(root)
        for sport in {SCOREBOARD_SPORTS!r}:
            games = connector._extract_games(
                sport,
                {{
                    "status": True,
                    "data": {{
                        "events": [
                            {{
                                "id": "live",
                                "competitors": [
                                    {{"home_away": "home", "team": {{"id": "1"}}, "score": 0}},
                                    {{"home_away": "away", "team": {{"id": "2"}}, "score": "0"}},
                                ],
                            }},
                            {{
                                "id": "unknown",
                                "competitors": [
                                    {{"home_away": "home", "team": {{"id": "3"}}}},
                                    {{"home_away": "away", "team": {{"id": "4"}}, "score": None}},
                                ],
                            }},
                        ]
                    }},
                }},
            )
            assert [(game["home"]["score"], game["away"]["score"]) for game in games] == [(0, "0"), (None, None)]
            assert type(games[0]["home"]["score"]) is int
        """
    )
    subprocess.run([str(python), "-I", "-c", probe], check=True, cwd=tmp_path)
    # The same probe the publish workflow runs, including the gleague, storefront,
    # polymarket and markets score-preservation checks.
    subprocess.run([str(python), "-I", str(ROOT / "packaging/probe_installed.py")], check=True, cwd=tmp_path)


def test_installed_probe_checks_polymarket_surface_without_importing_it():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    tree = ast.parse(probe)
    assert 'VERSION = "0.45.48"' in probe
    assert 'POLYMARKET_TODAYS_PARAMS = ("offset", "date", "timezone", "sports_market_types", "compact")' in probe
    assert '"sports_skills/polymarket/__init__.py"' in probe
    imported = {
        name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for name in ([alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module])
    }
    assert not any(name and name.startswith(("requests", "sports_skills.polymarket")) for name in imported)
    assert 'import_module("sports_skills.polymarket' not in probe


def test_installed_probe_runs_the_installed_markets_score_normalizer():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'SCOREBOARD_SPORTS = ("nba", "nfl", "mlb", "nhl", "wnba", "cfb", "cbb")' in probe
    assert 'importlib.import_module("sports_skills.markets._connector")' in probe
    assert 'root / "sports_skills/markets/_connector.py"' in probe
    assert "connector._extract_games(sport, scoreboard)" in probe
    assert '[(sport, "synthetic-1", 0, "0"), (sport, "synthetic-2", None, None)]' in probe
    # The markets check must run before the canonical loop rebinds ``root``.
    assert probe.index("sports_skills.markets._connector") < probe.index(
        "for operation, fixture_id, mode in successes:"
    )


def test_installed_probe_runs_the_installed_nba_league_calendar_and_play_teams():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'importlib.import_module("sports_skills.nba._connector")' in probe
    assert 'root / "sports_skills/nba/_connector.py"' in probe
    assert 'nba._league_date("2026-11-03T00:30Z")' in probe
    assert "nba._normalize_plays(" in probe
    # The nba check must run before the canonical loop rebinds ``root``.
    assert probe.index("sports_skills.nba._connector") < probe.index("for operation, fixture_id, mode in successes:")


def test_installed_probe_runs_the_installed_cbb_bpi_pagination():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'importlib.import_module("sports_skills.cbb._connector")' in probe
    assert 'root / "sports_skills/cbb/_connector.py"' in probe
    assert "cbb.espn_fitt_request = _bpi_page" in probe
    assert 'cbb.get_power_index({"params": {"team_id": "1110"}})' in probe
    assert "bpi_pages != [1, 2, 3]" in probe
    # The cbb check must run before the canonical loop rebinds ``root``.
    assert probe.index("sports_skills.cbb._connector") < probe.index("for operation, fixture_id, mode in successes:")


def test_installed_probe_runs_the_installed_liga_mx_season_slicer():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    # football._connector needs requests, so the probe compiles the slicer from
    # the installed bytes instead of importing the module.
    assert 'importlib.import_module("sports_skills.football._connector")' not in probe
    assert 'football_path = root / "sports_skills/football/_connector.py"' in probe
    assert '"_fduk_extra_season_code", "_fduk_extra_season_csv"' in probe
    assert 'liga_mx["_fduk_extra_season_csv"](extra, "2627")' in probe
    assert probe.index("football_path = root") < probe.index("for operation, fixture_id, mode in successes:")


def test_installed_probe_runs_the_installed_news_injury_and_schedule_helpers():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'importlib.import_module("sports_skills._espn_base")' in probe
    assert 'root / "sports_skills/_espn_base.py"' in probe
    assert 'espn_base.espn_news("basketball/nba", 46, "13", ' in probe
    assert "espn_base._injured_athlete_id(" in probe
    assert "espn_base.broadcast_names(schedule_competition)" in probe
    assert "espn_base.competitor_record(" in probe
    assert probe.index("sports_skills._espn_base") < probe.index("for operation, fixture_id, mode in successes:")


def test_installed_probe_runs_the_installed_mlb_bats_throws_and_nba_event_summary():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'importlib.import_module("sports_skills.mlb._connector")' in probe
    assert 'root / "sports_skills/mlb/_connector.py"' in probe
    assert 'mlb._parse_athlete(hands)["bats_throws"]' in probe
    assert 'event_summary_cli = nba_cli.get("get_event_summary")' in probe
    assert probe.index("sports_skills.mlb._connector") < probe.index("for operation, fixture_id, mode in successes:")


def test_publish_workflow_is_tag_triggered_build_once_and_least_privilege():
    workflow = (ROOT / ".github/workflows/publish.yml").read_text(encoding="utf-8")
    assert "types: [published]" not in workflow
    assert not re.search(r"(?m)^  release:\s*$", workflow.split("jobs:", 1)[0])
    assert re.search(r'(?ms)^on:\n  push:\n    tags:\n      - "v\*"$', workflow)
    assert re.search(r"(?ms)^permissions:\n  contents: read$", workflow)
    assert f'RELEASE_VERSION: "{VERSION}"' in workflow
    assert f'REVIEWED_SOURCE_COMMIT: "{REVIEWED_SOURCE_COMMIT}"' in workflow
    assert f'SOURCE_DATE_EPOCH: "{SOURCE_DATE_EPOCH}"' in workflow

    action_refs = re.findall(r"uses:\s+[^@\s]+@([^\s#]+)", workflow)
    assert action_refs
    assert all(re.fullmatch(r"[0-9a-f]{40}", ref) for ref in action_refs)

    build = workflow.split("  build:", 1)[1].split("  verify-installed:", 1)[0]
    verify = workflow.split("  verify-installed:", 1)[1].split("  publish:", 1)[0]
    publish = workflow.split("  publish:", 1)[1].split("  release:", 1)[0]
    release = workflow.split("  release:", 1)[1]
    assert 'test "$GITHUB_REF_NAME" = "v${RELEASE_VERSION}"' in build
    assert 'test "$(git rev-parse HEAD)" = "$GITHUB_SHA"' in build
    assert 'assert package["project"]["version"] == os.environ["RELEASE_VERSION"]' in build
    assert "merge-base" not in workflow
    assert "--is-ancestor" not in workflow
    assert "git diff" not in workflow
    assert "id-token: write" not in build
    assert build.count("packaging/release.py") == 1
    assert 'python-version: ["3.9", "3.14"]' in verify
    assert "packaging/probe_installed.py" in verify
    assert "needs: [build, verify-installed]" in publish
    assert "environment: pypi" in publish
    assert "id-token: write" in publish
    assert "actions/checkout" not in publish
    assert "packaging/release.py" not in publish
    assert "python -m build" not in publish
    assert "sha256sum --check --strict" in publish
    assert "License-Expression" in publish and "License-File" in publish
    assert "needs: publish" in release
    assert "contents: write" in release
    assert "sha256sum --check --strict" in release
    assert "dist/*.whl" in release and "dist/*.tar.gz" in release and "SHA256SUMS" in release


def test_ci_reaches_release_gates_on_python_39_and_current_python():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "paths-ignore" not in workflow and "paths:" not in workflow
    assert "pull_request:" in workflow and "push:" in workflow
    assert '"3.9"' in workflow and '"3.14"' in workflow
    test_job = workflow.split("  test:", 1)[1]
    assert re.search(
        r"(?m)^      - uses: actions/checkout@[^\n]+\n        with:\n          fetch-depth: 0$",
        test_job,
    )
    assert "pytest -v" in workflow


def test_installed_probe_runs_the_installed_logo_season_and_leaders_helpers():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert "espn_base.team_logo(" in probe
    assert "espn_base.scoreboard_season(" in probe
    assert "espn_base.leaders_limit(" in probe
    assert "espn_base._resolve_leaders([category], limit=3)" in probe
    assert probe.index("espn_base.team_logo(") < probe.index("for operation, fixture_id, mode in successes:")


def test_installed_probe_runs_the_installed_player_game_log():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'espn_base.espn_player_game_log("basketball/wnba", ' in probe
    assert 'espn_base._game_log_season_type("2024-25 Play In Regular Season") != "playin"' in probe
    assert "espn_base._http_fetch = http_fetch" in probe
    assert probe.index("espn_player_game_log") < probe.index("for operation, fixture_id, mode in successes:")


def test_installed_probe_runs_the_installed_kalshi_team_codes():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'connector._kalshi_ticker_identity("KXNBAGAME-26NOV17NYKTOR-NYK", "nba", knicks, "away") != ""' in probe
    assert 'connector._kalshi_team_code("nfl", {"abbreviation": "JAX"}) != "JAC"' in probe
    assert probe.index("connector._kalshi_team_code(") < probe.index("for operation, fixture_id, mode in successes:")


def test_installed_probe_runs_the_installed_clv_and_score_bets():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'betting_calcs.clv({"params": {"bet_odds": -110, "close_odds": "-130,+110"}})' in probe
    assert "betting_calcs.score_bets(" in probe
    assert probe.index("betting_calcs.clv(") < probe.index("for operation, fixture_id, mode in successes:")


def test_artifacts_ship_devig_methods_lazy_imports_nba_cooldown_and_cbb_splits(release_builds):
    betting = _shipped_source(release_builds, "sports_skills/betting/_calcs.py")
    assert "def _devig_power(" in betting and "def _devig_shin(" in betting
    assert '("multiplicative", "additive", "power", "shin")' in betting
    cli = _shipped_source(release_builds, "sports_skills/cli.py")
    registry = cli.split('    "betting": {\n', 1)[1].split("\n    },\n", 1)[0]
    assert '"devig": {"required": ["odds"], "optional": ["format", "method"]}' in registry

    package = _shipped_source(release_builds, "sports_skills/__init__.py")
    assert "def __getattr__(name):" in package and "importlib.import_module(" in package
    assert "from sports_skills import (" not in package

    nba_stats = _shipped_source(release_builds, "sports_skills/nba/_stats.py")
    assert "_COOLDOWN_SECONDS = 3600" in nba_stats and "def _cooling_down()" in nba_stats

    cbb = _shipped_source(release_builds, "sports_skills/cbb/_season.py")
    assert '_OPPONENT_SPLIT = "900"' in cbb


def test_installed_probe_runs_the_installed_devig_methods():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert '"method": "additive"' in probe and '"method": "shin"' in probe
    assert probe.index('"method": "shin"') < probe.index("for operation, fixture_id, mode in successes:")


def test_artifacts_ship_blank_shaping_params_and_game_log_competition(release_builds):
    shaping = _shipped_source(release_builds, "sports_skills/_shaping.py")
    assert "isinstance(value, str) and not value.strip()" in shaping
    espn = _shipped_source(release_builds, ESPN_BASE)
    assert 'GAME_LOG_IDENTITY = ("game_id", "game_date", "competition", "team_abbreviation", "opponent")' in espn
    assert '"competition": event.get("leagueName")' in espn


def test_installed_probe_runs_the_installed_blank_shaping_and_competition_checks():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'shaping.shape_rows([{"a": 1}], {"fields": "", "sort_by": " ", "limit": ""})' in probe
    assert '"competition" not in espn_base.GAME_LOG_IDENTITY' in probe
    assert probe.index("shaping.shape_rows(") < probe.index("for operation, fixture_id, mode in successes:")


def test_artifacts_ship_soccer_season_totals_merged_game_logs_and_season_type_codes(release_builds):
    football = _shipped_source(release_builds, "sports_skills/football/_connector.py")
    assert "def _season_totals(statistics):" in football and "def _league_totals(" in football
    espn = _shipped_source(release_builds, ESPN_BASE)
    assert "def _event_league_code(event):" in espn and "empty_stat_line" in espn
    assert '"5": "playin",' in espn


def test_installed_probe_runs_the_installed_season_totals_and_season_type_codes():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert '"def _season_totals(statistics):" not in football_source' in probe
    assert 'espn_base._GAME_LOG_SEASON_TYPE_ALIASES.get("3")' in probe
    assert "espn_base._event_league_code(" in probe
    assert probe.index("football_source =") < probe.index("for operation, fixture_id, mode in successes:")


def test_artifacts_ship_parallel_venue_searches_and_the_shared_cache(release_builds):
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert "def _run_parallel(calls: list) -> list:" in markets and "ThreadPoolExecutor" in markets
    shared = _shipped_source(release_builds, "sports_skills/_shared_cache.py")
    assert 'ENABLE_ENV = "SPORTS_SKILLS_SHARED_CACHE"' in shared and "_MAX_BYTES = 64 * 1024 * 1024" in shared
    for venue in ("kalshi", "polymarket", "prophetx", "novig", "gemini"):
        assert "_shared_cache" in _shipped_source(release_builds, f"sports_skills/{venue}/_connector.py")
    assert "def _espn_players(" in _shipped_source(release_builds, "sports_skills/nba/_stats.py")


def test_installed_probe_runs_the_installed_shared_cache():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'shared_cache.put("probe:key", {"v": 1}, 60)' in probe
    assert "shared cache off switch drift" in probe
    assert probe.index("shared_cache.put(") < probe.index("for operation, fixture_id, mode in successes:")


def test_artifacts_ship_schedule_bookends_and_game_log_season_spans(release_builds):
    espn = _shipped_source(release_builds, "sports_skills/_espn_base.py")
    assert "def schedule_bookends(events):" in espn
    assert "def _game_log_season(value, sport_path):" in espn
    assert "with an NBA.com id, call get_nbastats_game_log(player=<id or name>) instead." in espn
    for league in ("nba", "wnba", "nfl", "mlb", "nhl", "cfb", "cbb"):
        assert "_bookends(" in _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")


def test_installed_probe_runs_the_installed_schedule_bookends_and_season_spans():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert "espn_base.schedule_bookends(" in probe and "schedule bookends drift" in probe
    assert 'espn_base._game_log_season("2024-25", "basketball/nba") != 2025' in probe
    assert probe.index("espn_base.schedule_bookends(") < probe.index("for operation, fixture_id, mode in successes:")


def test_artifacts_ship_season_type_as_a_string_schema(release_builds):
    cli = _shipped_source(release_builds, "sports_skills/cli.py")
    assert '_STRING_SCHEMA_PARAMS = {"season_type"}' in cli
    assert cli.index("if name in _STRING_SCHEMA_PARAMS:") < cli.index("if name in _INT_PARAMS:")


def test_installed_probe_checks_the_season_type_schema():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert "season_type schema drift" in probe
    assert probe.index("season_type schema drift") < probe.index("for operation, fixture_id, mode in successes:")


def test_artifacts_ship_venue_matcher_and_per_game_cache(release_builds):
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert "_attach_other_venues(matches, sport, warnings)" in markets
    assert "SPORTS_SKILLS_ODDS_CACHE_SECONDS" in markets
    assert "def get_or_wait(" in _shipped_source(release_builds, "sports_skills/_shared_cache.py")
    assert "listing identity drift" in (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")


def test_artifacts_ship_the_slate_board_scans_and_schedule_rollover(release_builds):
    """0.45.6 (#366, #369, #368): the moneyline board, slate scans, and calendar-year schedules."""
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert '@_odds_cached("get_todays_markets", ("sport", "date", "view"))' in markets
    assert "def _kalshi_game_moneyline(" in markets
    for scan in ("def scan_ev(", "def scan_arbitrage(", "def smart_money("):
        assert scan in markets
    cli = _shipped_source(release_builds, "sports_skills/cli.py")
    assert '"get_todays_markets": {"optional": ["sport", "date", "view"]}' in cli
    assert '"scan_ev": {"required": ["sport"]' in cli
    mlb = _shipped_source(release_builds, "sports_skills/mlb/_stats.py")
    assert '"start_time_tbd": time_tbd,' in mlb
    golf = _shipped_source(release_builds, "sports_skills/golf/_connector.py")
    assert 'cache_key = f"golf_player:{player_id}:{tour}"' in golf


def test_artifacts_ship_the_kalshi_champion_search(release_builds):
    """0.45.7 (#385): season-winner words find Kalshi's "<year> Pro Basketball Champion" event."""
    kalshi = _shipped_source(release_builds, "sports_skills/kalshi/_connector.py")
    assert "query_tokens = [t for t in query_tokens if t != sport] if sport else query_tokens" in kalshi
    assert '"championship": ["championship", "champion"],' in kalshi
    assert '"title": ["title", "champion"],' in kalshi
    assert "kalshi champion search drift" in (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")


def test_artifacts_ship_the_moneyline_board_tickers(release_builds):
    """0.45.10 (#397): each moneyline board row carries the Kalshi ticker behind each price."""
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert '"home_ticker": moneyline["home"]["ticker"],' in markets
    assert '"away_ticker": moneyline["away"]["ticker"],' in markets
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert "moneyline board ticker drift" in probe
    assert probe.index("moneyline board ticker drift") < probe.index("for operation, fixture_id, mode in successes:")


def test_artifacts_ship_the_polymarket_book_price(release_builds):
    """0.45.11 (#399): a tight Polymarket order book prices both sides of a game."""
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert "def _poly_buy_prices(token_id: str) -> tuple[float, float] | None:" in markets
    assert "price_kind=poly_price_kind," in markets
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert "polymarket book price drift" in probe


def test_artifacts_ship_the_bounded_polymarket_book_price(release_builds):
    """0.45.12 (#402): only a valid, tight book is priced, and the listed rows keep the listing prices."""
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    book = _shipped_source(release_builds, "sports_skills/_two_way_book.py")
    assert "if not 0 < bid <= ask < 1 or round((ask - bid) * 100, 6) > round(MAX_BOOK_SPREAD * 100, 6):" in book
    assert "return prices if all(0 < price < 1 for price in prices) else None" in book
    assert "poly_outcomes = [dict(outcome) for outcome in poly_outcomes]" in markets
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert "polymarket listing price overwritten" in probe
    assert "(0.30, 0.40), (0.40, 0.41), (0.99, 1.08)" in probe
    assert '[(0.4, "book_ask"), (0.7, "book_ask")]' in probe
    assert probe.index("polymarket book price drift") < probe.index("for operation, fixture_id, mode in successes:")


def test_artifacts_ship_the_player_lookup_and_the_next_games(release_builds):
    """0.45.13 (#405-#408): player status, Kalshi names, the next F1 race and the college postseason."""
    assert "def get_player_status(" in _shipped_source(release_builds, "sports_skills/nba/__init__.py")
    assert '"next_race"' in _shipped_source(release_builds, F1_CONNECTOR)
    assert '_POSTSEASON_WEEKS = {"postseason": 1, "playoff": 999}' in _shipped_source(
        release_builds, "sports_skills/cfb/_connector.py"
    )
    assert "metadata_updated_time" in _shipped_source(release_builds, "sports_skills/kalshi/_connector.py")
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert "college postseason drift" in probe and "season name drift" in probe


def test_artifacts_ship_the_playoff_places_the_cup_round_and_the_busy_source_retry(release_builds):
    """0.45.14 (#410, #411)."""
    assert 'entry["in_playoff_position"]' in _shipped_source(release_builds, "sports_skills/nfl/_connector.py")
    assert '"round_name"' in _shipped_source(release_builds, FOOTBALL_CONNECTOR)
    assert _shipped_source(release_builds, F1_CONNECTOR).count("_when_free(") == 5
    assert "nfl playoff place drift" in (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")


def test_artifacts_ship_player_lines_season_numbers_and_the_faster_slate(release_builds):
    """0.45.15 (#413 to #420)."""
    assert "def get_player_props(" in _shipped_source(release_builds, "sports_skills/markets/__init__.py")
    assert "def _season_stats(" in _shipped_source(release_builds, "sports_skills/_espn_player.py")
    assert '"/markets/orderbooks"' in _shipped_source(release_builds, "sports_skills/kalshi/_connector.py")
    assert "_decoded[path] = (stamp, entry)" in _shipped_source(release_builds, "sports_skills/_shared_cache.py")
    assert "kalshi accent drift" in (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")


def test_artifacts_ship_the_official_injury_report_and_the_wider_value_scan(release_builds):
    """0.45.16 (#427 to #429)."""
    assert "def official_injury_report(" in _shipped_source(release_builds, "sports_skills/nba/_injury_report.py")
    assert "def _days_off(" in _shipped_source(release_builds, "sports_skills/_espn_base.py")
    assert "def _scan_ev_all(" in _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert '"/books"' in _shipped_source(release_builds, "sports_skills/polymarket/_connector.py")
    assert "def shared_context(" in _shipped_source(release_builds, "sports_skills/_tls.py")
    assert "schedule days off drift" in (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")


def test_artifacts_ship_the_hot_players(release_builds):
    """0.45.17 (#431)."""
    assert "def get_hot_players(" in _shipped_source(release_builds, "sports_skills/nba/_form.py")
    assert "hot players window drift" in (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")


def test_artifacts_find_a_games_own_market_and_more_news(release_builds):
    """0.45.48 (#571, #574)."""
    markets = _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert "def _names_another_club(" in markets and "def _one_team(" in markets
    assert "def news_query(" in _shipped_source(release_builds, "sports_skills/_espn_base.py")


def test_artifacts_find_a_finished_game_in_one_read(release_builds):
    """0.45.47 (#572)."""
    assert "def _kalshi_closed_games(" in _shipped_source(release_builds, "sports_skills/markets/_connector.py")


def test_artifacts_preview_a_game(release_builds):
    """0.45.46 (#569)."""
    assert "def get_game_preview(" in _shipped_source(release_builds, "sports_skills/markets/_connector.py")


def test_artifacts_explain_a_price_move(release_builds):
    """0.45.45 (#567)."""
    assert "def explain_price_move(" in _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert "/v2/prices-history" in _shipped_source(release_builds, "sports_skills/polymarket/_connector.py")


def test_artifacts_say_why_there_is_no_line(release_builds):
    """0.45.44 (#563, #565)."""
    assert "def _team_games(" in _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert '"reported_at"' in _shipped_source(release_builds, "sports_skills/_espn_base.py")


def test_artifacts_ship_the_faster_board(release_builds):
    """0.45.43 (#562)."""
    assert "def _board_kalshi_game(" in _shipped_source(release_builds, "sports_skills/markets/_connector.py")


def test_artifacts_ship_nhl_shot_attempts(release_builds):
    """0.45.42 (#560)."""
    assert "def _attempt_counts(" in _shipped_source(release_builds, "sports_skills/nhl/_stats.py")


def test_artifacts_ship_nhl_shot_rankings(release_builds):
    """0.45.41 (#558, #557)."""
    assert "def _shot_share(" in _shipped_source(release_builds, "sports_skills/_team_rankings.py")
    assert "one call adds up every season" in _shipped_source(release_builds, "sports_skills/cricket/__init__.py")


def test_artifacts_ship_names_people_use(release_builds):
    """0.45.40 (#555)."""
    assert "def match_team(" in _shipped_source(release_builds, "sports_skills/_espn_base.py")
    assert "def same_person(" in _shipped_source(release_builds, "sports_skills/_names.py")
    assert "class _TeamNameError" in _shipped_source(release_builds, "sports_skills/football/_connector.py")


def test_artifacts_ship_team_news_by_name(release_builds):
    """0.45.39 (#553)."""
    for path in ("sports_skills/_espn_base.py", "sports_skills/nfl/_connector.py"):
        assert "team_id, unknown = espn_team_id(" in _shipped_source(release_builds, path)


def test_artifacts_ship_ufc_rankings(release_builds):
    """0.45.38 (#551)."""
    assert "def rankings(" in _shipped_source(release_builds, "sports_skills/mma/_wikipedia.py")
    assert "def get_rankings(" in _shipped_source(release_builds, "sports_skills/mma/_connector.py")


def test_artifacts_ship_the_year_end_finals_in_a_tennis_season(release_builds):
    """0.45.37 (#548)."""
    season = _shipped_source(release_builds, "sports_skills/tennis/_season.py")
    assert '_TOUR_LEVELS = {"grand_slam", "finals",' in season and "_CANADIAN_OPEN = " in season


def test_artifacts_ship_parallel_bouts_and_a_teams_player_status(release_builds):
    """0.45.36 (#546)."""
    assert "def _together(" in _shipped_source(release_builds, "sports_skills/mma/_connector.py")
    assert "def _team_injuries(" in _shipped_source(release_builds, "sports_skills/_espn_player.py")


def test_artifacts_ship_leaders_in_every_league_and_a_limit_for_a_slow_day(release_builds):
    """0.45.35 (#544)."""
    for sport in ("wnba", "nhl", "mlb", "nfl", "cfb", "cbb"):
        connector = _shipped_source(release_builds, f"sports_skills/{sport}/_connector.py")
        assert "leaders = season_leaders(SPORT_PATH" in connector
        assert "@within_schedule_time\ndef get_scoreboard(" in connector and "@within_schedule_time\ndef get_schedule(" in connector
    assert "each driver's own season" in _shipped_source(release_builds, F1_CONNECTOR)
    assert "this is not the all-time record" in _shipped_source(release_builds, FOOTBALL_CONNECTOR)
    assert "def day_marks(" in _shipped_source(release_builds, "sports_skills/nhl/_stats.py")


def test_artifacts_ship_the_season_leaders_of_a_team(release_builds):
    """0.45.34 (#535, #536)."""
    connector = _shipped_source(release_builds, NBA_CONNECTOR)
    assert "def season_leaders(" in _shipped_source(release_builds, "sports_skills/_espn_base.py") and '"season_leaders": leaders' in connector
    assert "wins, losses, games and players are not the season's." in connector and '"points_per_game"' in connector


def test_artifacts_ship_top_scorers_shared_names_and_the_schedule_limit(release_builds):
    """0.45.33 (#530, #532)."""
    nflverse = _shipped_source(release_builds, "sports_skills/nfl/_nflverse.py")
    assert "def top_scorers(" in nflverse and '"points_scored"' in nflverse
    assert "top_scorers(" in _shipped_source(release_builds, "sports_skills/nfl/_connector.py")
    base = _shipped_source(release_builds, "sports_skills/_espn_base.py")
    assert "_NAMESAKES = [" in base and "_SCHEDULE_SECONDS = 12" in base and "def past_league_season_note(" in base
    for league in ("nba", "wnba", "nfl", "cfb", "mlb", "nhl", "cbb"):
        assert "@within_schedule_time" in _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")
    for league in ("nba", "nhl", "nfl", "mlb"):
        assert "**({} if past else other_team_games(" in _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")
    assert "player_tops_withheld" in base
    assert "_BOARD_FEW = 10" in _shipped_source(release_builds, MARKETS_CONNECTOR)


def test_artifacts_ship_the_season_and_the_other_team_of_a_schedule(release_builds):
    """0.45.32 (#528, #529)."""
    base = _shipped_source(release_builds, "sports_skills/_espn_base.py")
    for name in ("other_team_games", "past_season_note", "season_bookends", "_last_game_now"):
        assert f"def {name}(" in base
    for league in ("nba", "wnba", "nfl", "cfb", "mlb", "nhl", "cbb"):
        assert "past_season_note(season, SPORT_PATH, data)" in _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")
    for league in ("cfb", "cbb"):
        assert "**({} if past else other_team_games(" in _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")
    assert '"home_team_on_paper"' in _shipped_source(release_builds, MARKETS_CONNECTOR)


def test_artifacts_ship_neutral_ground_ties_and_the_bowls(release_builds):
    """0.45.31 (#524, #525, #526)."""
    base = _shipped_source(release_builds, "sports_skills/_espn_base.py")
    assert "def game_name(" in base and "def _most_lines(" in base and "def player_tops(" in base
    for league in ("nba", "wnba", "nfl", "cfb", "mlb", "nhl", "cbb"):
        assert "game_name(" in _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert "def _bowl_schools(" in markets and "def _neutral_pairs(" in markets
    assert "**season_bookends(" in _shipped_source(release_builds, "sports_skills/cfb/_connector.py")
    assert "def past_season_note(" in base
    assert "2027 means the 2026-27 season" in _shipped_source(release_builds, "sports_skills/cbb/__init__.py")


def test_artifacts_ship_the_favorite_wording_and_the_status_counts(release_builds):
    """0.45.30 (#519, #520, #521, #522)."""
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert "def _near_even(line: dict) -> bool:" in markets and "def _priced_as_the_other_team(" in markets
    assert 'entry["not_listed_status"]' in markets
    assert 'market["spread"] = round(ask - bid, 4)' in _shipped_source(release_builds, "sports_skills/polymarket/_connector.py")
    assert "_BODY_HASH" in _shipped_source(release_builds, "sports_skills/_replay.py")
    base = _shipped_source(release_builds, "sports_skills/_espn_base.py")
    assert "Saves count finished games only." in base and "def football_player_points(" in base
    for league in ("nfl", "cfb"):
        assert '"player_points": football_player_points(' in _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")


def test_artifacts_ship_the_best_of_the_day_and_the_home_team(release_builds):
    """0.45.29 (#514)."""
    assert "def best_of_day(page, fill=None):" in _shipped_source(release_builds, "sports_skills/_espn_base.py")
    for sport in ("nba", "wnba", "nhl", "cbb"):
        assert "best_of_day(data" in _shipped_source(release_builds, f"sports_skills/{sport}/_connector.py")
    assert '_VISITOR_FIRST = ("nba", "nfl", "nhl")' in _shipped_source(release_builds, MARKETS_CONNECTOR)


def test_artifacts_ship_the_polymarket_books_and_search(release_builds):
    """0.45.28 (#510 to #512)."""
    polymarket = _shipped_source(release_builds, "sports_skills/polymarket/_connector.py")
    assert "_BOOKS_WAIT = 3" in polymarket and "def _venue_search(query, sport):" in polymarket
    assert '"games_left": left,' in _shipped_source(release_builds, MARKETS_CONNECTOR)


def test_artifacts_ship_the_live_player_line_and_the_shown_main_line(release_builds):
    """0.45.27 (#506 to #508)."""
    player = _shipped_source(release_builds, "sports_skills/_espn_player.py")
    assert "_BOX_SCORE_SECONDS = 5" in player and "def _add_live_line(game, box, team_id):" in player
    assert "pair = frozenset(" in _shipped_source(release_builds, "sports_skills/_espn_base.py")
    assert "def _main_line(shown: list[dict])" in _shipped_source(release_builds, MARKETS_CONNECTOR)


def test_artifacts_ship_the_series_results_and_the_main_line(release_builds):
    """0.45.26 (#494, #496, #499 to #504)."""
    base = _shipped_source(release_builds, "sports_skills/_espn_base.py")
    assert "def _playoff_series(" in base and '"score_value": sp.get("scoreValue", "")' in base
    assert 'called_off = phase in ("postponed", "cancelled")' in base
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert 'event["main_line"] = {' in markets and "def saint(team, n):" in markets


def test_artifacts_ship_the_searched_buy_price_and_the_mascots(release_builds):
    """0.45.25 (#490, #491)."""
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert "return buy_prices(book.get(\"best_bid\"), book.get(\"best_ask\"))" in markets
    assert "report=poly_report, at_buy_prices=True)" in markets
    assert "def _schools_by_full_name(" in markets
    assert "def _listed_buy_prices(" in _shipped_source(release_builds, "sports_skills/polymarket/_connector.py")


def test_artifacts_ship_the_sooner_game_and_the_one_sided_books(release_builds):
    """0.45.24 (#485 to #488)."""
    assert 'result["next_game_any_competition"] = sooner' in _shipped_source(release_builds, FOOTBALL_CONNECTOR)
    assert '"not_buy_prices"' in _shipped_source(release_builds, MARKETS_CONNECTOR)


def test_artifacts_ship_the_line_behind_the_news_and_the_read_byes(release_builds):
    """0.45.23 (#480, #482)."""
    markets = _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert "LINE_BEHIND_GAP = 0.04" in markets
    assert "teamsOnBye" in _shipped_source(release_builds, "sports_skills/nfl/_projections.py")


def test_artifacts_ship_the_fantasy_lookup_and_the_parts_of_a_game(release_builds):
    """0.45.22 (#471, #473, #474)."""
    assert "def get_fantasy_projections(" in _shipped_source(release_builds, "sports_skills/nfl/_projections.py")
    for league in ("nfl", "nba", "wnba"):
        assert "def get_game_part(" in _shipped_source(release_builds, f"sports_skills/{league}/__init__.py")
    markets = _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert "def _upsets_of_days(" in markets and '"price_unit": "cents"' in markets


def test_artifacts_ship_the_team_rankings(release_builds):
    """0.45.21 (#466)."""
    assert "def team_rankings(" in _shipped_source(release_builds, "sports_skills/_team_rankings.py")
    for league in ("nfl", "nba", "wnba", "nhl", "mlb"):
        assert "def get_team_rankings(*, stat: str)" in _shipped_source(release_builds, f"sports_skills/{league}/__init__.py")
    assert "def espn_team_id(" in _shipped_source(release_builds, "sports_skills/_espn_base.py")


def test_artifacts_ship_the_soccer_schedule_by_name(release_builds):
    """0.45.20 (#462)."""
    source = _shipped_source(release_builds, "sports_skills/football/_connector.py")
    assert "No soccer team found for" in source and "Unknown competition: {wanted}." in source and "shootout_score" in source
    assert "def _next_event(" in _shipped_source(release_builds, "sports_skills/mma/_connector.py")


def test_artifacts_ship_the_buy_price(release_builds):
    """0.45.20 (#460)."""
    assert "return _buy_price(no_bid), _buy_price(yes_bid)" in _shipped_source(release_builds, "sports_skills/markets/_connector.py")


def test_artifacts_ship_the_soccer_player_lookup(release_builds):
    """0.45.19 (#455)."""
    assert "def get_player_status(" in _shipped_source(release_builds, "sports_skills/football/_player_status.py")


def test_artifacts_ship_the_upsets_and_the_short_schedule(release_builds):
    """0.45.19 (#451, #453)."""
    source = _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert "def get_upsets(" in source and "def _schedule_board(" in source
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert "upsets drift" in probe and "schedule board drift" in probe


def test_artifacts_ask_a_stalled_read_again(release_builds):
    """0.45.19 (#454)."""
    for module in ("_espn_base", "football/_connector"):
        assert "_FIRST_TRY_TIMEOUT = 3" in _shipped_source(release_builds, f"sports_skills/{module}.py")


def test_artifacts_ship_the_schedule_ranking(release_builds):
    """0.45.18 (#447)."""
    assert "def schedule_strength(" in _shipped_source(release_builds, "sports_skills/_schedule_strength.py")


def test_artifacts_ship_the_season_odds(release_builds):
    """0.45.18 (#448)."""
    assert "SEASON_ODDS_SERIES = {" in _shipped_source(release_builds, "sports_skills/markets/_connector.py")
    assert "season odds drift" in (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")


def test_artifacts_ship_the_player_s_own_league_and_total_points(release_builds):
    """0.45.17 (#432)."""
    assert '"league_name": _as_dict(data.get("league"))' in _shipped_source(release_builds, "sports_skills/football/_connector.py")
    for league in ("nba", "wnba"):
        assert '"name": "Total Points"' in _shipped_source(release_builds, f"sports_skills/{league}/_connector.py")


def test_artifacts_ship_dashboard_winners_and_nba_team_scoring(release_builds):
    markets = _shipped_source(release_builds, MARKETS_CONNECTOR)
    assert 'game_entry["kalshi_markets"].append' in markets
    assert 'date != identity["venue_date"]' in markets
    assert 'def get_team_scoring(' in _shipped_source(release_builds, "sports_skills/nba/__init__.py")
    assert 'def get_team_scoring(' in _shipped_source(release_builds, NBA_CONNECTOR)
    assert 'def espn_with_deadline(' in _shipped_source(release_builds, ESPN_BASE)
    assert '"get_team_scoring": {"required": ["team_id"]' in _shipped_source(release_builds, "sports_skills/cli.py")
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert "dashboard winner identity drift" in probe and "NBA scoring validation drift" in probe


def _football_function(source, name, namespace):
    """Compile one shipped football function, without its replay decorator, into ``namespace``."""
    (node,) = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == name]
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), FOOTBALL_CONNECTOR, "exec"), namespace)
    return namespace[name]


def _daily_reads(source):
    """Daily schedule ids and per-league reads, for a combined read without and with a row lacking a league uid."""
    outcomes = []
    for uids in (["s:600~l:700~e:1", "s:600~l:700~e:2"], ["s:600~l:700~e:1", None]):
        rows = [{"id": str(n), **({"uid": uid} if uid else {})} for n, uid in enumerate(uids, 1)]
        reads = []
        daily = _football_function(
            source,
            "get_daily_schedule",
            {
                "re": re,
                "datetime": None,
                "daily_schedule_notes": ContextVar("daily_schedule_notes", default=None),
                "incomplete_page": lambda page: False,
                "_complete_espn_match": lambda event: True,
                "_espn_match_id": lambda event: event["id"],
                "_espn_match_teams": lambda event: event["id"],
                "_espn_match_note": lambda event: None,
                "LEAGUES": {"premier-league": {"espn": "eng.1", "espn_id": "700"}},
                "_espn_scoreboard_all": lambda slug, date_key, rows=rows: rows,
                "_espn_request": lambda slug, resource, params, rows=rows, reads=reads: (
                    reads.append(slug) or {"events": rows}
                ),
                "_normalize_espn_event": lambda event, slug: {"id": event["id"]},
            },
        )
        day = daily({"params": {"date": "2026-09-01"}})
        outcomes.append(([event["id"] for event in day.get("events", [])], len(reads)))
    return outcomes


def _team_schedule_ids(source):
    """Team schedule ids for a league filter over a cup game, and for a named season answered with another year."""
    from sports_skills import _espn_base

    def game(event_id, competition, season):
        sides = [
            {"id": "819", "homeAway": "home", "team": {"id": "819"}, "score": {"value": 2.0}},
            {"id": "7", "homeAway": "away", "team": {"id": "7"}, "score": {"value": 1.0}},
        ]
        status = {"type": {"name": "STATUS_FINAL", "state": "post", "completed": True}}
        return {
            "id": event_id,
            "date": f"2026-0{event_id}-01T15:00Z",
            "season": {"year": season},
            "competition": competition,
            "competitions": [{"id": event_id, "status": status, "competitors": sides}],
        }

    competitions = {"premier-league": ({"espn": "eng.1"}, "premier-league"), "fa-cup": ({"espn": "eng.fa"}, "fa-cup")}
    outcomes = []
    for params, rows in (
        (
            {"team_id": "819", "league_slug": "premier-league"},
            [game("1", "premier-league", 2026), game("2", "fa-cup", 2026)],
        ),
        ({"team_id": "819", "season_year": "2024"}, [game("1", "premier-league", 2026)]),
    ):
        schedule = _football_function(
            source,
            "get_team_schedule",
            {
                "_resolve_team_id": lambda team_id, params=None: team_id,
                "_resolve_competition": lambda wanted: competitions.get(wanted, (None, wanted)),
                "_espn_request": lambda slug, resource, query, max_retries=None, rows=rows: {
                    "events": [] if query.get("fixture") else rows
                },
                "_as_dict": lambda value: value if isinstance(value, dict) else {},
                "merge_schedule_pages": _espn_base.merge_schedule_pages,
                "normalize_team_schedule": _espn_base.normalize_team_schedule,
                "schedule_bookends": _espn_base.schedule_bookends,
                "_normalize_espn_schedule_row": lambda row, slug: {
                    "id": row["id"],
                    "status": "closed",
                    "start_time": row["date"],
                    "competition": {"id": row["competition"]},
                    "competitors": [],
                },
            },
        )
        result = schedule({"params": params})
        outcomes.append(None if result.get("error") else [event["id"] for event in result["events"]])
    return outcomes


def test_artifacts_ship_the_football_season_and_daily_schedule_reads(release_builds):
    football = _shipped_source(release_builds, FOOTBALL_CONNECTOR)
    assert "_ESPN_SCOREBOARD_LIMIT = 1000" in football
    assert 'if not isinstance(data, dict) or data.get("error") or incomplete_page(data):' in football
    assert "season_events = _espn_season_by_year(espn_slug, slug, year)" in football
    assert 'everything = _espn_scoreboard_all("all", date_key)' in football
    assert _daily_reads(football) == [(["1", "2"], 0), (["1", "2"], 1)]
    # The fixture fails when the fallback is skipped or removed.
    fallback = "            everything = None\n            break\n"
    assert fallback in football
    assert _daily_reads(football.replace(fallback, "            continue\n")) != _daily_reads(football)


def test_installed_probe_runs_the_installed_football_season_schedule_read():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert '"_espn_scoreboard_all", "_espn_season_by_year"' in probe
    assert "football season schedule read drift" in probe and "football daily schedule read drift" in probe
    assert probe.index("football season schedule read drift") < probe.index(
        "for operation, fixture_id, mode in successes:"
    )


def test_artifacts_ship_the_all_competitions_team_schedule_and_one_search(release_builds):
    football = _shipped_source(release_builds, FOOTBALL_CONNECTOR)
    assert 'espn_slug = "all"' in football
    assert _team_schedule_ids(football) == [["1"], None]
    # Each fixture fails on the pre-review lines.
    season = "mixed_seasons=not season)"
    league = "        for wanted in (league_slug, competition_id):\n            if wanted:\n"
    assert football.count(season) == 1 and football.count(league) == 1
    assert _team_schedule_ids(football.replace(season, 'mixed_seasons=not season or espn_slug == "all")'))[1]
    unfiltered = football.replace(league, "        for wanted in (competition_id,):\n            if wanted:\n")
    assert _team_schedule_ids(unfiltered)[0] == ["1", "2"]
    assert "schedule_bookends([] if partial else events + following)" in football and "def _espn_shootout(home, away):" in football
    assert "def _espn_search_teams(query):" in football and "def well_formed(item):" in football
    espn = _shipped_source(release_builds, ESPN_BASE)
    assert '{"shootoutScore": row["score"]["shootoutScore"]}' in espn
    assert "def merge_schedule_pages(pages, team_id, season=None, codes=(), mixed_seasons=False):" in espn


def test_installed_probe_runs_the_installed_team_schedule_checks_and_search():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    for message in (
        "football shootout drift",
        "football named season drift",
        "football team schedule filter drift",
        "football team search reply drift",
    ):
        assert message in probe
        assert probe.index(message) < probe.index("for operation, fixture_id, mode in successes:")
    assert 'node.name == "_espn_search_teams"' in probe


def test_artifacts_ship_the_f1_full_season_results(release_builds):
    f1 = _shipped_source(release_builds, F1_CONNECTOR)
    assert "def _season_results(kind, year):" in f1
    assert "def _result_rows(kind, year, rounds=None):" in f1
    assert 'season_rows = _result_rows("race_results", year)' in f1
    assert "did not take part in the" in f1
    assert 'return rows[column].fillna("").astype(str)' in f1


def test_installed_probe_checks_the_f1_full_season_results():
    probe = (ROOT / "packaging/probe_installed.py").read_text(encoding="utf-8")
    assert 'f1_source = (root / "sports_skills/f1/_connector.py")' in probe
    assert "f1 season results drift" in probe
    assert probe.index("f1 season results drift") < probe.index("for operation, fixture_id, mode in successes:")
