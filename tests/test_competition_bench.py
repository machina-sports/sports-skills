import json
import sqlite3
from pathlib import Path

import pytest
from scripts import bench_catalog as catalog
from scripts import competition_bench as bench
from scripts import fantasy as f
from scripts import fantasy_shadow as shadow
from scripts.repair_cases import competitions


def sample():
    return json.loads(Path(__file__).with_name("fantasy-nfl.json").read_text())


def test_all_competitions():
    items = list(bench.questions())
    codes = set(competitions())
    assert len(codes) >= 75
    assert {q["id"].split("/")[1] for q, _ in items} == {league for _, league in codes}
    assert len({q["id"] for q, _ in items}) == len(codes) * 6
    answers = bench.run(items)
    report = bench.score(items, answers)
    assert report["correct"] == report["total"] == len(codes) * 6
    assert report["cost_per_correct_usd"] is None
    for i in range(0, len(items), 6):
        assert answers[i + 1]["answer"] != answers[i + 2]["answer"]


def test_submission():
    items = list(bench.questions())[:2]
    r = bench.run(items)
    assert len(bench.score(items, r[:1])["missing"]) == 1
    for bad in [r * 2, [dict(r[0], digest="different")], [dict(r[0], ms=-1)], [dict(r[0], cost_usd=float("nan"))]]:
        with pytest.raises(ValueError):
            bench.score(items, bad)
    result = bench.score(items, [dict(r[0], cost_usd=1), dict(r[1], answer="bad", cost_usd=2)])
    assert result["cost_per_correct_usd"] == 3 and result["errors"] == [r[1]["id"]]


def test_catalog_does_not_match_same_named_league():
    coverage = {"data": {"leagues": [{"key": "russia--premier-league", "live": "live"}]}}
    rows = list(catalog.rows("https://www.balldontlie.io/openapi/ncaab.yml", coverage, {"nfl-com"}))
    assert len(rows) == len(list(competitions()))
    assert next(r for r in rows if r[1] == "premier-league")[3] == ""
    assert next(r for r in rows if r[1] == "cbb")[2] == "ncaab"


def test_optional_discovery(monkeypatch):
    monkeypatch.delenv("SPORTS_SKILLS_NO_UPGRADE_HINTS", raising=False)
    row = dict(sample(), status="unknown")
    t = row["observed_at"]
    assert f.contextual_lineup(row, [], t)["upgrade"]["coverage"] == "unverified"
    assert "upgrade" not in f.contextual_lineup(row, [], row["lock_at"])
    assert "upgrade" not in f.contextual_lineup(dict(row, status="out"), [dict(sample(), athlete_id="espn:2")], t)
    monkeypatch.setenv("SPORTS_SKILLS_NO_UPGRADE_HINTS", "1")
    assert "upgrade" not in f.contextual_lineup(row, [], t)


def test_alerts_and_grading(monkeypatch):
    from sports_skills.nfl import _connector as nfl

    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE alerts(id TEXT PRIMARY KEY,note TEXT)")
    a = sample()
    b = dict(a, athlete_id="espn:2")
    roster = dict(sample=True, starters=["espn:1"], bench=["espn:2"])
    t = a["observed_at"]
    shadow.observe(db, [a, b], t, roster)
    changed = dict(a, observed_at=t + 1, status="out")
    for _ in range(2):
        shadow.observe(db, [changed, b], t + 1, roster)
    shadow.observe(db, [dict(a, observed_at=t + 2), b], t + 2, roster)
    change, correction = [json.loads(r[0]) for r in db.execute("SELECT note FROM alerts")]
    assert change["sample"] and change["lineup"]["alternatives"] == ["espn:2"]
    assert correction["change"]["supersedes"] == change["change"]["change_id"]
    event = dict(id="9001", status="live")
    monkeypatch.setattr(
        nfl, "get_schedule", lambda params: dict(season=dict(year=2026), week=dict(number=15), events=[event])
    )
    monkeypatch.setattr(
        shadow, "nfl_data", lambda *args: ({"espn:1": "A"}, {"A": [dict(stats=dict(week=15, fantasy_points_ppr=12))]})
    )
    shadow.score_nfl(db, None, 2026, 15, a["lock_at"] + 100)
    event["status"] = "closed"
    shadow.score_nfl(db, None, 2026, 15, a["lock_at"] + 100)
    assert f.accuracy(db)[0]["mae"] == 3
