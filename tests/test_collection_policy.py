"""Tests for repository-wide pytest collection policy."""

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("collection_policy", Path(__file__).with_name("conftest.py"))
assert SPEC and SPEC.loader
collection_policy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collection_policy)


def test_non_release_paths_defer_to_other_ignore_hooks():
    assert collection_policy.pytest_ignore_collect(Path("tests/test_markets.py"), None) is None


def test_active_release_proof_defers_to_other_ignore_hooks(monkeypatch):
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_036", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_037", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_038", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_039", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_040", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0401", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0402", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0403", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0404", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0405", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0406", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0407", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0408", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0409", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0410", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_041", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0411", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0412", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0413", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0420", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0430", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0440", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0450", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0451", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0452", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0453", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0454", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0455", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0456", raising=False)
    monkeypatch.delenv("SPORTS_SKILLS_VERIFY_RELEASE_0457", raising=False)
    # The next release's proof is not listed yet, so it is collected by default.
    assert collection_policy.pytest_ignore_collect(Path("tests/test_release_0458.py"), None) is None


@pytest.mark.parametrize(
    ("name", "variable", "other"),
    [
        ("test_release_036.py", "SPORTS_SKILLS_VERIFY_RELEASE_036", "SPORTS_SKILLS_VERIFY_RELEASE_037"),
        ("test_release_037.py", "SPORTS_SKILLS_VERIFY_RELEASE_037", "SPORTS_SKILLS_VERIFY_RELEASE_036"),
        ("test_release_038.py", "SPORTS_SKILLS_VERIFY_RELEASE_038", "SPORTS_SKILLS_VERIFY_RELEASE_037"),
        ("test_release_039.py", "SPORTS_SKILLS_VERIFY_RELEASE_039", "SPORTS_SKILLS_VERIFY_RELEASE_038"),
        ("test_release_040.py", "SPORTS_SKILLS_VERIFY_RELEASE_040", "SPORTS_SKILLS_VERIFY_RELEASE_039"),
        ("test_release_0401.py", "SPORTS_SKILLS_VERIFY_RELEASE_0401", "SPORTS_SKILLS_VERIFY_RELEASE_040"),
        ("test_release_0402.py", "SPORTS_SKILLS_VERIFY_RELEASE_0402", "SPORTS_SKILLS_VERIFY_RELEASE_0401"),
        ("test_release_0403.py", "SPORTS_SKILLS_VERIFY_RELEASE_0403", "SPORTS_SKILLS_VERIFY_RELEASE_0402"),
        ("test_release_0404.py", "SPORTS_SKILLS_VERIFY_RELEASE_0404", "SPORTS_SKILLS_VERIFY_RELEASE_0403"),
        ("test_release_0405.py", "SPORTS_SKILLS_VERIFY_RELEASE_0405", "SPORTS_SKILLS_VERIFY_RELEASE_0404"),
        ("test_release_0406.py", "SPORTS_SKILLS_VERIFY_RELEASE_0406", "SPORTS_SKILLS_VERIFY_RELEASE_0405"),
        ("test_release_0407.py", "SPORTS_SKILLS_VERIFY_RELEASE_0407", "SPORTS_SKILLS_VERIFY_RELEASE_0406"),
        ("test_release_0408.py", "SPORTS_SKILLS_VERIFY_RELEASE_0408", "SPORTS_SKILLS_VERIFY_RELEASE_0407"),
        ("test_release_0409.py", "SPORTS_SKILLS_VERIFY_RELEASE_0409", "SPORTS_SKILLS_VERIFY_RELEASE_0408"),
        ("test_release_0410.py", "SPORTS_SKILLS_VERIFY_RELEASE_0410", "SPORTS_SKILLS_VERIFY_RELEASE_0409"),
        ("test_release_041.py", "SPORTS_SKILLS_VERIFY_RELEASE_041", "SPORTS_SKILLS_VERIFY_RELEASE_0410"),
        ("test_release_0411.py", "SPORTS_SKILLS_VERIFY_RELEASE_0411", "SPORTS_SKILLS_VERIFY_RELEASE_041"),
        ("test_release_0412.py", "SPORTS_SKILLS_VERIFY_RELEASE_0412", "SPORTS_SKILLS_VERIFY_RELEASE_0411"),
        ("test_release_0413.py", "SPORTS_SKILLS_VERIFY_RELEASE_0413", "SPORTS_SKILLS_VERIFY_RELEASE_0412"),
        ("test_release_0420.py", "SPORTS_SKILLS_VERIFY_RELEASE_0420", "SPORTS_SKILLS_VERIFY_RELEASE_0413"),
        ("test_release_0430.py", "SPORTS_SKILLS_VERIFY_RELEASE_0430", "SPORTS_SKILLS_VERIFY_RELEASE_0420"),
        ("test_release_0440.py", "SPORTS_SKILLS_VERIFY_RELEASE_0440", "SPORTS_SKILLS_VERIFY_RELEASE_0430"),
        ("test_release_0450.py", "SPORTS_SKILLS_VERIFY_RELEASE_0450", "SPORTS_SKILLS_VERIFY_RELEASE_0440"),
        ("test_release_0451.py", "SPORTS_SKILLS_VERIFY_RELEASE_0451", "SPORTS_SKILLS_VERIFY_RELEASE_0450"),
        ("test_release_0452.py", "SPORTS_SKILLS_VERIFY_RELEASE_0452", "SPORTS_SKILLS_VERIFY_RELEASE_0451"),
        ("test_release_0453.py", "SPORTS_SKILLS_VERIFY_RELEASE_0453", "SPORTS_SKILLS_VERIFY_RELEASE_0452"),
        ("test_release_0454.py", "SPORTS_SKILLS_VERIFY_RELEASE_0454", "SPORTS_SKILLS_VERIFY_RELEASE_0453"),
        ("test_release_0455.py", "SPORTS_SKILLS_VERIFY_RELEASE_0455", "SPORTS_SKILLS_VERIFY_RELEASE_0454"),
        ("test_release_0456.py", "SPORTS_SKILLS_VERIFY_RELEASE_0456", "SPORTS_SKILLS_VERIFY_RELEASE_0455"),
        ("test_release_0457.py", "SPORTS_SKILLS_VERIFY_RELEASE_0457", "SPORTS_SKILLS_VERIFY_RELEASE_0456"),
    ],
)
def test_historical_release_proof_is_opt_in(monkeypatch, name, variable, other):
    path = Path("tests") / name
    monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv(other, "1")
    assert collection_policy.pytest_ignore_collect(path, None) is True

    monkeypatch.setenv(variable, "1")
    assert collection_policy.pytest_ignore_collect(path, None) is False
