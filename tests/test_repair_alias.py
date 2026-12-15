"""Only a complete, bijective pair of current catalogs can authorize an addition."""

import pytest
from scripts.repair_alias import match, propose


def test_only_missing_links_are_added():
    pair = match([("Team A", "AA"), ("Team B", "BB")], [("Team B", "BB"), ("Team A", "AAA")], 2)
    assert propose(pair, "AA", {}) == {"AA": "AAA"}
    assert propose(pair, "AA", {"AA": "AAA"}) is None
    assert propose(pair, "BB", {"AA": "AAA"}) is None
    for conflict in [{"AA": "BBB"}, {"XX": "AAA"}, {"AAA": "XX"}, {"BB": "CC"}]:
        with pytest.raises(ValueError):
            propose(pair, "AA", conflict)
    with pytest.raises(ValueError):
        propose(pair, "ZZ", {})


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [("A", "AA")],
        [("A", "AA"), ("A", "BB")],
        [("A", "AA"), ("B", "AA")],
        [("A", "AA"), ("C", "CC")],
        [("A", "AA"), ("B", "B;B")],
        [("A", "BB"), ("B", "AA")],
    ],
)
def test_untrusted_or_ambiguous_catalogs_stop(bad):
    with pytest.raises(ValueError):
        match([("A", "AA"), ("B", "BB")], bad, 2)


def test_only_a_structured_report_can_select_a_club():
    from scripts.repair_alias import issue_case

    assert issue_case("Team alias: nhl LA") == ("nhl", "LA")
    for title in [
        "Team alias: nhl LA -> LAK",
        "Team alias: nba LA",
        "Team alias: nhl LA\nother",
        "Team alias: mlb ../",
    ]:
        with pytest.raises(ValueError):
            issue_case(title)


@pytest.mark.parametrize("aliases", [{"AA": "AAA", "OLD": "AAA"}, {"AA": "AAA", "BB": "CC"}])
def test_unrelated_or_historical_collisions_stop_even_when_team_matches(aliases):
    with pytest.raises(ValueError):
        propose({"AA": "AAA", "BB": "BB"}, "AA", aliases)


def test_standings_refuses_external_redirects(monkeypatch, tmp_path):
    from unittest.mock import Mock

    from scripts import repair_alias

    ok = Mock(status_code=200, content=b"{}")
    redirect = Mock(status_code=307, headers={"Location": "https://example.org/2026-12-15"})
    get = Mock(side_effect=[ok, redirect])
    monkeypatch.setattr(repair_alias.requests, "get", get)
    with pytest.raises(ValueError, match="redirect"):
        repair_alias.catalogs("nhl", tmp_path, {})
    assert get.call_count == 2


def test_diacritics_are_normalized_before_uniqueness_checks():
    assert match([("Montreal", "MTL")], [("Montréal", "MTL")], 1) == {"MTL": "MTL"}
    with pytest.raises(ValueError, match="Ambiguous"):
        match([("Montreal", "MTL"), ("Montréal", "MTC")], [], 2)
