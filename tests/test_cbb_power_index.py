"""CBB BPI reads follow ESPN's powerindex pagination past the first page.

ESPN reports the page count as ``pagination.pages`` (365 teams, 50 per page,
pages=8). Reading a key ESPN doesn't send stopped every loop after page one.
"""

import pytest

from sports_skills.cbb import _connector as cbb

PAGE_SIZE = 50
TEAM_COUNT = 120


def _entry(rank):
    return {
        "team": {"id": str(1000 + rank), "displayName": f"Team {rank}", "abbreviation": f"T{rank}"},
        "categories": [],
    }


@pytest.fixture
def served(monkeypatch):
    calls = []

    def fake_fitt(sport_path, resource, params=None):
        calls.append(params["page"])
        limit, page = params["limit"], params["page"]
        start = (page - 1) * limit
        ranks = range(start + 1, min(start + limit, TEAM_COUNT) + 1)
        return {
            "teams": [_entry(r) for r in ranks],
            "pagination": {
                "count": TEAM_COUNT,
                "limit": limit,
                "page": page,
                "pages": -(-TEAM_COUNT // limit),
            },
        }

    monkeypatch.setattr(cbb, "espn_fitt_request", fake_fitt)
    return calls


def test_team_lookup_finds_a_team_past_the_first_page(served):
    result = cbb.get_power_index({"params": {"team_id": "1110"}})

    assert result.get("error") is not True
    assert result["teams"][0]["team"]["id"] == "1110"
    assert served == [1, 2, 3]


def test_page_count_comes_from_espn_pages(served):
    result = cbb.get_power_index({"params": {"limit": PAGE_SIZE, "page": 1}})

    assert result["page_count"] == 3


# ESPN sends a tournament category for every team, with null values for teams
# outside the field. Seeded teams run deep into the BPI order (a 16 seed at
# BPI #113 in the 2026 field), so the projections have to read every page.
SEEDED_RANKS = [*range(1, 5), *range(6, 69), 113]


def _bracket_entry(rank, seed=None, proj_seed=None):
    entry = _entry(rank)
    entry["categories"] = [
        {"name": "resume", "values": [rank, proj_seed, proj_seed]},
        {
            "name": "tournament",
            "values": [seed, seed, None],
            "totals": ["-", "-", "East" if seed else "-"],
        },
    ]
    return entry


def _serve_bracket(monkeypatch, team_count, seeds, proj_seeds=None):
    proj_seeds = seeds if proj_seeds is None else proj_seeds

    def fake_fitt(sport_path, resource, params=None):
        limit, page = params["limit"], params["page"]
        start = (page - 1) * limit
        ranks = range(start + 1, min(start + limit, team_count) + 1)
        return {
            "teams": [_bracket_entry(r, seeds.get(r), proj_seeds.get(r)) for r in ranks],
            "pagination": {"count": team_count, "limit": limit, "page": page, "pages": -(-team_count // limit)},
        }

    monkeypatch.setattr(cbb, "espn_fitt_request", fake_fitt)


def test_projections_return_the_seeded_field_from_every_page(monkeypatch):
    _serve_bracket(monkeypatch, 365, {r: min(16, i // 4 + 1) for i, r in enumerate(SEEDED_RANKS)})

    result = cbb.get_tournament_projections({"params": {}})

    ids = {t["team"]["id"] for t in result["teams"]}
    assert ids == {str(1000 + r) for r in SEEDED_RANKS}
    assert result["count"] == 68


def test_projections_are_empty_before_espn_seeds_the_field(monkeypatch):
    _serve_bracket(monkeypatch, 365, {})

    result = cbb.get_tournament_projections({"params": {}})

    assert result["teams"] == []
    assert result["count"] == 0
    assert "not published" in result["message"]


def test_projections_limit_keeps_the_best_seeds_not_the_best_bpi(monkeypatch):
    # The fourth 1 seed sits below a 2 seed in BPI.
    _serve_bracket(monkeypatch, 365, {1: 1, 2: 1, 3: 1, 4: 2, 6: 1})

    result = cbb.get_tournament_projections({"params": {"limit": 4}})

    assert {t["team"]["id"] for t in result["teams"]} == {"1001", "1002", "1003", "1006"}


def test_projections_sort_a_bracket_seed_without_a_projected_seed(monkeypatch):
    # Rank 6 has its bracket seed but no resume proj_seed.
    seeds = {1: 1, 2: 1, 3: 1, 4: 2, 6: 1}
    _serve_bracket(monkeypatch, 365, seeds, {r: s for r, s in seeds.items() if r != 6})

    result = cbb.get_tournament_projections({"params": {"limit": 4}})

    assert {t["team"]["id"] for t in result["teams"]} == {"1001", "1002", "1003", "1006"}


def test_projections_require_real_seeds(monkeypatch):
    _serve_bracket(monkeypatch, 6, {1: "-", 2: 17, 3: -1, 4: 1.5, 5: 16, 6: 3}, {6: "TBD"})
    result = cbb.get_tournament_projections()
    assert [t["team"]["id"] for t in result["teams"]] == ["1006", "1005"]


def test_projections_propagate_late_page_error(monkeypatch):
    def fetch(sport_path, resource, params):
        if params["page"] == 1:
            return {"teams": [_bracket_entry(1, seed=1)], "pagination": {"pages": 2}}
        return {"error": True, "message": "page unavailable"}

    monkeypatch.setattr(cbb, "espn_fitt_request", fetch)
    assert cbb.get_tournament_projections() == {"error": True, "message": "page unavailable"}
