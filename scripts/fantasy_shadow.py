"""One local, read-only tick. No wallet, model, notifications or lineup writes."""

import argparse
import csv
import json
import sqlite3
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests
from scripts import fantasy as f

RELEASES = "https://github.com/nflverse/nflverse-data/releases/download"


def feed(root, asset, now):
    path = root / Path(asset).name
    if not path.exists() or now - path.stat().st_mtime > 21600:
        with requests.Session() as client:
            client.trust_env = False
            response = client.get(f"{RELEASES}/{asset}", timeout=35)
            response.raise_for_status()
            if not response.content.startswith((b"gsis_id,", b"player_id,")):
                raise ValueError("Unexpected nflverse format")
            tmp = path.with_suffix(".new")
            tmp.write_bytes(response.content)
            tmp.replace(path)
    with path.open(encoding="utf8") as handle:
        return list(csv.DictReader(handle))


def nfl_data(root, season, week, now):
    players = feed(root, "players/players.csv", now)
    stats = feed(root, f"stats_player/stats_player_week_{season}.csv", now)
    counts = Counter(p["espn_id"] for p in players)
    reverse = Counter(p["gsis_id"] for p in players)
    mapping = {
        "espn:" + p["espn_id"]: p["gsis_id"]
        for p in players
        if p["espn_id"] and p["gsis_id"] and counts[p["espn_id"]] == reverse[p["gsis_id"]] == 1
    }
    games = {}
    for p in stats:
        if (
            p["season"] != str(season)
            or p["season_type"] != "REG"
            or not p["player_id"]
            or not p["fantasy_points_ppr"]
            or int(p["week"]) > week
        ):
            continue
        games.setdefault(p["player_id"], []).append(
            dict(
                player_id=p["player_id"],
                season=season,
                season_type="REG",
                stats=dict(week=int(p["week"]), fantasy_points_ppr=float(p["fantasy_points_ppr"])),
            )
        )
    return mapping, games


def project(rows, mapping, games, now):
    for i, row in enumerate(rows):
        history = games.get(mapping.get(row["athlete_id"]), [])
        weeks = [p["stats"]["week"] for p in history if p["stats"]["week"] < row["round"]]
        if len(weeks) < 3 or len(set(weeks)) != len(weeks) or now >= row["lock_at"]:
            continue
        weekly = dict(provider="nflverse", season=row["season"], summary_level="week", players=history)
        rows[i] = f.nfl_baseline(row, mapping, weekly, now, now)


def observe(db, rows, now, roster):
    by_id = {r["athlete_id"]: r for r in rows}
    with db:
        db.execute("BEGIN IMMEDIATE")
        for row in rows:
            change = f._append(db, row, now)
            if change:
                note = {"change": change}
                if row["athlete_id"] in roster["starters"]:
                    note["lineup"] = f.lineup(row, [by_id[k] for k in roster["bench"] if k in by_id], now)
                    note["sample"] = roster["sample"]
                db.execute("INSERT INTO alerts VALUES (?,?)", (change["change_id"], json.dumps(note)))
    return {
        "observed": len(rows),
        "projected": sum(bool(r["projections"]) for r in rows),
        "availability": dict(Counter(r["status"] for r in rows)),
    }


def score_nfl(db, root, season, week, now):
    from sports_skills.nfl._connector import get_schedule

    schedule = get_schedule({"params": {"season": season, "week": week}})
    if schedule["season"]["year"] != season or schedule["week"]["number"] != week:
        raise ValueError("Unexpected NFL week")
    closed = {"espn:" + g["id"] for g in schedule["events"] if g["status"] == "closed"}
    if not closed:
        return
    mapping, games = nfl_data(root, season, week, now)
    graded = set()
    for (payload,) in db.execute(
        "SELECT payload FROM history WHERE received < json_extract(payload,'$.lock_at') ORDER BY observed DESC"
    ):
        row = json.loads(payload)
        athlete = row["athlete_id"]
        if (
            row["competition"] != "nfl"
            or row["season"] != season
            or row["round"] != week
            or row["event_id"] not in closed
            or not row["projections"]
            or athlete in graded
        ):
            continue
        actual = [
            r["stats"]["fantasy_points_ppr"] for r in games.get(mapping.get(athlete), []) if r["stats"]["week"] == week
        ]
        if len(actual) == 1:
            f.grade(db, row, actual[0], now)
            graded.add(athlete)


def tick(root, db, league, config, now):
    season, week = config["season"], config["round"]
    if now >= config["last_lock"]:
        # Allow corrections, but avoid re-scanning thousands of frozen forecasts every poll.
        marker = root / f"{league}.graded"
        if marker.exists() and 0 <= now - marker.stat().st_mtime < 21600:
            return {"phase": "waiting_for_recheck"}
        if league == "fpl":
            from sports_skills.football._connector import _get_fpl_bootstrap

            (event,) = [e for e in _get_fpl_bootstrap()["events"] if e["id"] == week]
            if not (event.get("finished") and event.get("data_checked")):
                return {"phase": "awaiting_checked_result"}
            f.grade_fpl(db, season, week, now)
        else:
            score_nfl(db, root, season, week, now)
        marker.touch()
        return {"phase": "grading"}
    rows = f.collect(league, "ppr" if league == "nfl" else "fpl")
    if any(r["season"] != season or r["round"] != week for r in rows):
        raise ValueError("Unexpected round")
    rows = [r for r in rows if r["lock_at"] > r["observed_at"]]
    if not rows:
        return {"phase": "awaiting_results"}
    observed = rows[0]["observed_at"]
    if league == "nfl":
        mapping, games = nfl_data(root, season, week, now)
        project(rows, mapping, games, observed)
    roster_file = root / f"{league}-roster.json"
    if not roster_file.exists():
        # Watch one position for an illustrative substitution. No personal roster inference.
        position = "WR" if league == "nfl" else "MID"
        pool = [
            r["athlete_id"] for r in rows if r["position"] == position and r["status"] in ("available", "uncertain")
        ]
        roster_file.write_text(json.dumps({"starters": pool[:2], "bench": pool[2:5], "sample": True}))
    received = int(time.time())
    return {"phase": "tracking", **observe(db, rows, received, json.loads(roster_file.read_text()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    root = parser.parse_args().state
    config = json.loads((root / "rounds.json").read_text())
    now = int(time.time())
    if now > config["end"]:
        return
    report = {"utc": datetime.fromtimestamp(now, timezone.utc).isoformat()}
    with sqlite3.connect(root / "shadow.sqlite") as db:
        db.execute("CREATE TABLE IF NOT EXISTS alerts(id TEXT PRIMARY KEY,note TEXT)")
        for league in ("nfl", "fpl"):
            try:
                report[league] = tick(root, db, league, config[league], now)
            except Exception as exc:
                report[league] = {"error": type(exc).__name__}
        report["alerts"] = [json.loads(r[0]) for r in db.execute("SELECT note FROM alerts ORDER BY rowid")]
        report["accuracy"] = (
            f.accuracy(db) if db.execute("SELECT 1 FROM sqlite_master WHERE name='grades'").fetchone() else []
        )
    report["lineup_alerts"] = sum("lineup" in a for a in report["alerts"])
    report["sample_lineups"] = [
        league
        for league in ("nfl", "fpl")
        if (root / f"{league}-roster.json").exists()
        and json.loads((root / f"{league}-roster.json").read_text()).get("sample") is True
    ]
    tmp = root / "report.tmp"
    tmp.write_text(json.dumps(report, indent=2))
    tmp.replace(root / "report.json")
    print(json.dumps({**report, "alerts": len(report["alerts"])}), flush=True)
    if any("error" in report[league] for league in ("nfl", "fpl")):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
