import json
import sqlite3
from pathlib import Path

import pytest
from jsonschema import ValidationError
from scripts import fantasy as f


def sample(league):
    return json.loads(Path(__file__).with_name(f"fantasy-{league}.json").read_text())


@pytest.mark.parametrize("league", ["nfl", "fpl"])
def test_replay(league):
    db = sqlite3.connect(":memory:")
    a = sample(league)
    t = a["observed_at"]
    assert f.record(db, a, t) is None
    scratch = dict(a, status="out", observed_at=t + 1)
    first = f.record(db, scratch, t + 1)
    assert first["previous"] == "available" and first["status"] == "out"
    assert f.record(db, scratch, t + 1) is None
    corrected = f.record(db, dict(a, observed_at=t + 2), t + 2)
    assert corrected["supersedes"] == first["change_id"]
    with pytest.raises(ValueError):
        f.record(db, a, t + 3)
    assert f.compare(a)["median"] == 9
    assert f.grade(db, a, 10, a["lock_at"] + 1)["absolute_error"] == {"model_a": 3, "model_b": 1, "median": 1}


@pytest.mark.parametrize("league", ["nfl", "fpl"])
@pytest.mark.parametrize(
    "state",
    [
        "ok",
        "stale",
        "locked",
        "uncertain",
        "wrong_position",
        "unknown",
        "future",
        "out",
        "starter_locked",
        "not_out",
        "duplicate",
        "mixed",
        "unconfirmed",
        "mixed_scoring",
        "stale_starter",
    ],
)
def test_lineups(league, state):
    a = sample(league)
    t = a["observed_at"]
    b = dict(a, athlete_id=a["athlete_id"][:-1] + "2")
    a["status"] = "out"
    if state in ("uncertain", "unknown", "out"):
        b["status"] = state
    if state == "stale":
        b.update(observed_at=t - 901, projections=[])
    if state == "stale_starter":
        a.update(observed_at=t - 901, projections=[])
    if state == "future":
        b.update(observed_at=t + 1)
    if state == "wrong_position":
        b["position"] = "QB" if league == "nfl" else "GK"
    if state == "not_out":
        a["status"] = "available"
    if state == "unconfirmed":
        a["status"] = "uncertain"
    if state == "locked":
        b["lock_at"] = t
    if state == "starter_locked":
        a["lock_at"] = t
    if state == "duplicate":
        b["athlete_id"] = a["athlete_id"]
    if state == "mixed":
        b["round"] += 1
    if state == "mixed_scoring":
        b["scoring"] = "standard" if league == "nfl" else "ppr"
    if state in ("duplicate", "mixed", "mixed_scoring") or (league == "fpl" and state in ("locked", "starter_locked")):
        with pytest.raises((ValueError, ValidationError)):
            f.lineup(a, [b], t)
    else:
        assert f.lineup(a, [b], t)["alternatives"] == ([b["athlete_id"]] if state == "ok" else [])


def test_no_backfill_and_grade_corrections():
    a = sample("nfl")
    db = sqlite3.connect(":memory:")
    f.record(db, a, a["lock_at"])
    with pytest.raises(ValueError):
        f.grade(db, a, 9, a["lock_at"] + 60)
    db = sqlite3.connect(":memory:")
    f.record(db, a, a["observed_at"])
    for value in (7, 9):
        f.grade(db, a, value, a["lock_at"] + 60)
    summary = f.accuracy(db)
    assert len(summary) == 3 and summary[0]["samples"] == 1 and summary[0]["mae"] == 0


def test_saved_board():
    a = sample("nfl")
    player = dict(
        name="Example",
        team="Team",
        position="WR",
        game_kickoff_at="2026-12-15T17:00:00Z",
        locked=False,
        projected_points=10,
    )
    board = dict(players=[player], week_label="Week 15", scoring="PPR")
    item = dict(provider="startwho-com", capability="fantasy-sports-rankings/projections", creditsCost=5, data=board)
    args = [
        a,
        dict(success=True, data=dict(alexandria=[item])),
        dict(athlete_id="espn:1", name="Example", team="Team"),
        a["observed_at"],
    ]
    with pytest.raises(ValueError):
        f.enrich(*args)
    enriched = f.enrich(*args, max_credits=5)
    assert f.compare(enriched)["median"] == 10
    assert not enriched["rights"]["commercial_use"]
    player["locked"] = True
    with pytest.raises(ValueError):
        f.enrich(*args, max_credits=5)


def test_nfl_rollover(monkeypatch):
    from sports_skills.nfl import _connector as nfl

    def schedule(query):
        week = query.get("params", {}).get("week", 14)
        return dict(
            week=dict(number=week),
            season=dict(type=2, year=2026),
            events=[
                dict(
                    status="closed" if week == 14 else "not_started",
                    id="12",
                    season_type="regular",
                    start_ts=1797800700,
                    competitors=[dict(team=dict(id="1"))],
                )
            ],
        )

    monkeypatch.setattr(nfl, "get_schedule", schedule)
    monkeypatch.setattr(
        nfl,
        "get_injuries",
        lambda: dict(teams=[dict(team_id="1", injuries=[dict(position="WR", athlete_id="2", status="Questionable")])]),
    )
    (row,) = f.collect("nfl", "ppr")
    assert row["round"] == 15 and row["status"] == "uncertain"


def test_null_chance(monkeypatch):
    from sports_skills.football import _connector as football

    monkeypatch.setattr(
        football,
        "_get_fpl_bootstrap",
        lambda: dict(
            events=[dict(is_next=True, id=1, deadline_time="2026-08-01T00:00:00Z")],
            elements=[dict(id=1, element_type=2, status="a", now_cost=40, chance_of_playing_next_round=None)],
        ),
    )
    (row,) = f.collect("fpl", "fpl")
    assert row["status"] == "unknown" and "chance" not in row


def test_fpl_checked_round(monkeypatch):
    from sports_skills.football import _connector as football

    db = sqlite3.connect(":memory:")
    a = dict(sample("fpl"), source="fpl", rights=f.PROTOTYPE, chance=100)
    f.record(db, a, a["observed_at"])
    week = dict(id=15, deadline_time="2026-12-15T17:00:00Z", finished=True, data_checked=False)
    monkeypatch.setattr(football, "_get_fpl_bootstrap", lambda: dict(events=[week]))
    monkeypatch.setattr(
        football, "_fpl_request", lambda endpoint: dict(elements=[dict(id=1, stats=dict(total_points=9))])
    )
    with pytest.raises(ValueError):
        f.grade_fpl(db, 2026, 15, a["lock_at"] + 3600)
    week["data_checked"] = True
    assert f.grade_fpl(db, 2026, 15, a["lock_at"] + 3600)["fpl:1"]["absolute_error"]["median"] == 0


@pytest.mark.parametrize(("scoring", "expected"), [("standard", 5), ("half_ppr", 6), ("ppr", 7)])
def test_nfl_baseline(scoring, expected):
    row = dict(sample("nfl"), scoring=scoring, projections=[])
    players = [
        dict(
            player_id="gsis1",
            season_type="REG",
            season=2026,
            stats=dict(week=w, fantasy_points=p, fantasy_points_ppr=p + 2),
        )
        for w, p in [(10, 100), (11, 4), (13, 5), (14, 6), (15, 99)]
    ]
    data = dict(provider="nflverse", season=2026, summary_level="week", players=players)
    args = (row, {"espn:1": "gsis1"}, data, row["observed_at"], row["observed_at"])
    assert f.compare(f.nfl_baseline(*args))["median"] == expected
    players.append(players[1])
    with pytest.raises(ValueError):
        f.nfl_baseline(*args)
