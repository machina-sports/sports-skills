"""Pytest collection policy for immutable historical release proofs."""

import itertools
import os
from pathlib import Path

import pytest

HISTORICAL_RELEASE_TESTS = {
    "test_release_036.py": "SPORTS_SKILLS_VERIFY_RELEASE_036",
    "test_release_037.py": "SPORTS_SKILLS_VERIFY_RELEASE_037",
    "test_release_038.py": "SPORTS_SKILLS_VERIFY_RELEASE_038",
    "test_release_039.py": "SPORTS_SKILLS_VERIFY_RELEASE_039",
    "test_release_040.py": "SPORTS_SKILLS_VERIFY_RELEASE_040",
    "test_release_0401.py": "SPORTS_SKILLS_VERIFY_RELEASE_0401",
    "test_release_0402.py": "SPORTS_SKILLS_VERIFY_RELEASE_0402",
    "test_release_0403.py": "SPORTS_SKILLS_VERIFY_RELEASE_0403",
    "test_release_0404.py": "SPORTS_SKILLS_VERIFY_RELEASE_0404",
    "test_release_0405.py": "SPORTS_SKILLS_VERIFY_RELEASE_0405",
    "test_release_0406.py": "SPORTS_SKILLS_VERIFY_RELEASE_0406",
    "test_release_0407.py": "SPORTS_SKILLS_VERIFY_RELEASE_0407",
    "test_release_0408.py": "SPORTS_SKILLS_VERIFY_RELEASE_0408",
    "test_release_0409.py": "SPORTS_SKILLS_VERIFY_RELEASE_0409",
    "test_release_0410.py": "SPORTS_SKILLS_VERIFY_RELEASE_0410",
    "test_release_041.py": "SPORTS_SKILLS_VERIFY_RELEASE_041",
    "test_release_0411.py": "SPORTS_SKILLS_VERIFY_RELEASE_0411",
    "test_release_0412.py": "SPORTS_SKILLS_VERIFY_RELEASE_0412",
    "test_release_0413.py": "SPORTS_SKILLS_VERIFY_RELEASE_0413",
    "test_release_0420.py": "SPORTS_SKILLS_VERIFY_RELEASE_0420",
    "test_release_0430.py": "SPORTS_SKILLS_VERIFY_RELEASE_0430",
    "test_release_0440.py": "SPORTS_SKILLS_VERIFY_RELEASE_0440",
    "test_release_0450.py": "SPORTS_SKILLS_VERIFY_RELEASE_0450",
    "test_release_0451.py": "SPORTS_SKILLS_VERIFY_RELEASE_0451",
    "test_release_0452.py": "SPORTS_SKILLS_VERIFY_RELEASE_0452",
    "test_release_0453.py": "SPORTS_SKILLS_VERIFY_RELEASE_0453",
    "test_release_0454.py": "SPORTS_SKILLS_VERIFY_RELEASE_0454",
    "test_release_0455.py": "SPORTS_SKILLS_VERIFY_RELEASE_0455",
    "test_release_0456.py": "SPORTS_SKILLS_VERIFY_RELEASE_0456",
    "test_release_04543.py": "SPORTS_SKILLS_VERIFY_RELEASE_04543",
    "test_release_0457.py": "SPORTS_SKILLS_VERIFY_RELEASE_0457",
}


def pytest_ignore_collect(collection_path, config):
    """Keep published release proofs opt-in after their immutable releases.

    The historical checksum tests rebuild the current source tree, so any later
    feature correctly changes their artifacts. Release verification can enable a
    frozen proof explicitly without disabling pytest's other ignore hooks.
    """
    path = Path(str(collection_path))
    variable = HISTORICAL_RELEASE_TESTS.get(path.name)
    if variable is None:
        return None
    return os.environ.get(variable) != "1"


_cache_homes = itertools.count()


@pytest.fixture(scope="session")
def _cache_root(tmp_path_factory):
    return tmp_path_factory.mktemp("xdg-cache")


@pytest.fixture(autouse=True)
def _private_cache_home(monkeypatch, _cache_root):
    """Disk caches (football seasons, Sleeper, cricsheet) never touch the real home directory.

    Each test gets its own path under one session directory, kept apart from ``tmp_path``
    since the replay tests count files there. The caches create it on first write.
    """
    monkeypatch.setenv("XDG_CACHE_HOME", str(_cache_root / str(next(_cache_homes))))


@pytest.fixture(autouse=True)
def _offline_polymarket_us(monkeypatch):
    """compare_odds never reaches the Polymarket US gateway from unrelated tests.

    The US leg is looked up from an admitted global moneyline; fixtures that
    exercise it patch ``_lookup_poly_us_event`` themselves. The resolver's own
    tests (test_polymarket_us.py) stub HTTP and are left alone.
    """
    monkeypatch.setattr(
        "sports_skills.markets._connector._lookup_poly_us_event",
        lambda _slug: (None, "empty", "No confirmed Polymarket US market for this game"),
    )


@pytest.fixture(autouse=True)
def _offline_polymarket_book(monkeypatch):
    """compare_odds never reads a Polymarket order book from unrelated tests."""
    monkeypatch.setattr("sports_skills.markets._connector._poly_buy_prices", lambda _token: None)


@pytest.fixture(autouse=True)
def _offline_team_schedule(monkeypatch):
    """get_game_lines never reads a team's ESPN schedule from unrelated tests."""
    monkeypatch.setattr("sports_skills.markets._connector._team_schedule", lambda _sport, _team: {})


@pytest.fixture(autouse=True)
def _no_odds_answer_cache(monkeypatch):
    """Tests call compare_odds for one game several times with different stubs.

    The whole-answer odds cache would serve the first stub's result to the rest;
    its own tests (test_odds_cache.py) turn it back on.
    """
    monkeypatch.setenv("SPORTS_SKILLS_ODDS_CACHE_SECONDS", "0")
