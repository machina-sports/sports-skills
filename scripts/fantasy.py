"""Read-only round observations. Run with PYTHONPATH=src and jsonschema installed."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from statistics import median

from jsonschema import Draft202012Validator, FormatChecker

SCHEMA = Draft202012Validator(
    json.loads(Path(__file__).with_name("fantasy.schema.json").read_text()), format_checker=FormatChecker()
)
KEY = ("competition", "season", "round", "scoring", "athlete_id")
PROTOTYPE = {"data_class": "open-public", "commercial_use": False, "prototype_only": True}


def identity(row):
    return json.dumps([row[k] for k in KEY])


def validate(row):
    SCHEMA.validate(row)
    json.dumps(row, allow_nan=False)
    if row["source"] != "licensed" and (row["rights"]["commercial_use"] or not row["rights"]["prototype_only"]):
        raise ValueError("Public and fixture inputs are prototype only")
    event = row.get("machina_event")
    if event and ("espn:" + event["provider_id"] != row["event_id"] or event["rights"] != row["rights"]):
        raise ValueError("Conflicting event or rights")
    if row["source"] == "fpl" and row["status"] == "available" and row.get("chance") != 100:
        raise ValueError("FPL availability needs confirmation")
    if row.get("chance", 100) < 100 and row["status"] == "available":
        raise ValueError("Uncertain player")
    seen = set()
    for p in row["projections"]:
        if (
            p["source"] in seen
            or p["source"] == "median"
            or p["as_of"] > row["observed_at"]
            or p["as_of"] >= row["lock_at"]
        ):
            raise ValueError("Duplicate, reserved or late projection")
        seen.add(p["source"])


def compare(row):
    validate(row)
    values = [p["points"] for p in row["projections"]]
    return {
        "sources": len(values),
        "median": median(values) if values else None,
        "range": [min(values), max(values)] if values else None,
        "scoring": row["scoring"],
    }


def record(db, row, now):
    """Store immutable observations and return only status transitions."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        return _append(db, row, now)


def _append(db, row, now):
    validate(row)
    if row["observed_at"] > now:
        raise ValueError("Future observation")
    key = identity(row)
    payload = json.dumps(row, sort_keys=True)
    db.execute("""CREATE TABLE IF NOT EXISTS history (
        player TEXT, observed INTEGER, received INTEGER, payload TEXT, last_change TEXT,
        PRIMARY KEY(player,observed))""")
    prior = db.execute(
        "SELECT payload,last_change FROM history WHERE player=? ORDER BY observed DESC LIMIT 1", (key,)
    ).fetchone()
    change = None
    last = None
    if prior:
        old = json.loads(prior[0])
        last = prior[1]
        if prior[0] == payload:
            return None
        if (
            old["observed_at"] >= row["observed_at"]
            or old.get("event_id") != row.get("event_id")
            or old["source"] != row["source"]
            or old["rights"] != row["rights"]
        ):
            raise ValueError("Conflicting identity or stale observation")
        if old["status"] != row["status"]:
            digest = hashlib.sha256(payload.encode()).hexdigest()
            change = {k: row[k] for k in (*KEY, "observed_at", "lock_at", "source", "status", "rights")}
            change.update(change_id=digest, previous=old["status"], supersedes=last)
            for k in ("event_id", "machina_event"):
                if k in row:
                    change[k] = row[k]
            last = digest
    db.execute("INSERT INTO history VALUES (?,?,?,?,?)", (key, row["observed_at"], now, payload, last))
    return change


def grade(db, row, actual, now):
    """Use the latest board received before the deadline, never a backfilled forecast."""
    validate(row)
    if type(actual) not in (int, float) or not math.isfinite(actual) or now < row["lock_at"]:
        raise ValueError("Expected a finalized numeric result after lock")
    for (payload,) in db.execute(
        "SELECT payload FROM history WHERE player=? AND received<? ORDER BY observed DESC",
        (identity(row), row["lock_at"]),
    ):
        saved = json.loads(payload)
        if saved["lock_at"] != row["lock_at"] or saved.get("event_id") != row.get("event_id"):
            raise ValueError("Conflicting lock or game")
        if saved["projections"]:
            points = {p["source"]: p["points"] for p in saved["projections"]}
            points["median"] = median(points.values())
            report = {
                "observed_at": saved["observed_at"],
                "actual": actual,
                "absolute_error": {k: abs(v - actual) for k, v in points.items()},
            }
            with db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS grades(player TEXT PRIMARY KEY,competition TEXT,scoring TEXT,report TEXT)"
                )
                db.execute(
                    "INSERT OR REPLACE INTO grades VALUES(?,?,?,?)",
                    (identity(row), row["competition"], row["scoring"], json.dumps(report)),
                )
            return report
    raise ValueError("No pre-lock board")


def lineup(starter, bench, now, slot=None):
    """Independent alternatives for one occupied slot in an otherwise valid lineup."""
    players = [starter, *bench]
    for p in players:
        validate(p)
    if len({p["athlete_id"] for p in players}) != len(players) or any(
        any(p[k] != starter[k] for k in KEY[:-1]) or (p["competition"] == "fpl" and p["lock_at"] != starter["lock_at"])
        for p in bench
    ):
        raise ValueError("Duplicate player or mixed rounds")
    allowed = {"RB", "WR", "TE"} if slot == "FLEX" and starter["competition"] == "nfl" else {starter["position"]}
    if (
        starter["position"] not in allowed
        or slot not in (None, starter["position"], "FLEX")
        or (slot == "FLEX" and starter["competition"] != "nfl")
    ):
        raise ValueError("Unsupported slot")

    def fresh(p):
        return 0 <= now - p["observed_at"] <= 900 and now < p["lock_at"]

    if not fresh(starter) or starter["status"] != "out":
        return {"reason": "locked_stale_or_unconfirmed", "alternatives": []}
    candidates = [
        p["athlete_id"] for p in bench if fresh(p) and p["position"] in allowed and p["status"] == "available"
    ]
    return {"reason": "starter_out" if candidates else "no_verified_replacement", "alternatives": candidates}


def collect(competition, scoring):
    """Read the current provider window. Never infer a healthy player from absence."""
    base = dict(
        schema_version="machina-sports-schema/1",
        profile="machina-iptc-profile/1.2",
        extension="fantasy/1",
        competition=competition,
        scoring=scoring,
        rights=PROTOTYPE,
        projections=[],
        observed_at=int(time.time()),
    )
    rows = []
    if competition == "fpl":
        from sports_skills.football._connector import _get_fpl_bootstrap

        data = _get_fpl_bootstrap()
        if not data:
            raise ValueError("FPL unavailable")
        weeks = data["events"]
        (week,) = [e for e in weeks if e["is_next"]]
        season = int(min(e["deadline_time"] for e in weeks)[:4])
        lock = int(datetime.fromisoformat(week["deadline_time"].replace("Z", "+00:00")).timestamp())
        for p in data["elements"]:
            chance = p.get("chance_of_playing_next_round")
            status = "unknown"
            if p["status"] == "a" and chance == 100:
                status = "available"
            elif chance == 0 and p["status"] in ("i", "s", "u"):
                status = "out"
            elif chance is not None:
                status = "uncertain"
            row = dict(
                base,
                source="fpl",
                season=season,
                round=week["id"],
                lock_at=lock,
                athlete_id=f"fpl:{p['id']}",
                position={1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}[p["element_type"]],
                status=status,
                cost_tenths=p["now_cost"],
            )
            if p.get("ep_next") is not None and base["observed_at"] < lock:
                row["projections"] = [dict(source="fpl", as_of=base["observed_at"], points=float(p["ep_next"]))]
            if chance is not None:
                row["chance"] = chance
            rows.append(row)
    elif competition == "nfl":
        from sports_skills.nfl._connector import get_injuries, get_schedule

        schedule = get_schedule({})
        injuries = get_injuries()
        if schedule.get("error") or injuries.get("error"):
            raise ValueError("NFL unavailable")
        # ESPN can still be serving the completed week on Tuesday.
        week = schedule["week"]["number"]
        if (
            schedule["season"]["type"] == 2
            and 1 <= week < 18
            and schedule["events"]
            and all(g["status"] == "closed" for g in schedule["events"])
        ):
            schedule = get_schedule({"params": {"season": schedule["season"]["year"], "week": week + 1}})
            if schedule.get("error") or schedule["week"]["number"] != week + 1:
                raise ValueError("Upcoming week unavailable")
        games = {}
        for game in schedule["events"]:
            if game["status"] == "not_started" and game["season_type"] == "regular" and game["start_ts"]:
                for team in game["competitors"]:
                    games.setdefault(team["team"]["id"], []).append(game)
        for team in injuries["teams"]:
            if len(games.get(team["team_id"], [])) != 1:
                continue
            game = games[team["team_id"]][0]
            for p in team["injuries"]:
                if not p["athlete_id"] or p["position"] not in {"QB", "RB", "WR", "TE", "K"}:
                    continue
                rows.append(
                    dict(
                        base,
                        source="espn",
                        season=schedule["season"]["year"],
                        round=schedule["week"]["number"],
                        athlete_id="espn:" + p["athlete_id"],
                        position=p["position"],
                        event_id="espn:" + game["id"],
                        lock_at=game["start_ts"],
                        status="out" if p["status"].lower() == "out" else "uncertain",
                    )
                )
    if not rows or len({identity(r) for r in rows}) != len(rows):
        raise ValueError("No unambiguous coverage")
    for row in rows:
        validate(row)
    return rows


def nfl_baseline(row, gsis_by_athlete, weekly, as_of, now):
    """Three prior games, as observed now. Input is nflverse weekly player stats."""
    validate(row)
    if (
        row["competition"] != "nfl"
        or weekly["summary_level"] != "week"
        or weekly["provider"] != "nflverse"
        or weekly["season"] != row["season"]
        or not 0 <= now - as_of <= 900
        or not as_of <= row["observed_at"] <= now
        or now >= row["lock_at"]
    ):
        raise ValueError("Expected current NFL round and weekly data")
    gsis = gsis_by_athlete[row["athlete_id"]]
    if not gsis or list(gsis_by_athlete.values()).count(gsis) != 1:
        raise ValueError("Ambiguous player")
    games = {}
    for player in weekly["players"]:
        if player["player_id"] != gsis or player["season_type"] != "REG" or player["season"] != row["season"]:
            continue
        stats = player["stats"]
        week = stats["week"]
        if not 1 <= week < row["round"]:
            continue
        if week in games:
            raise ValueError("Ambiguous week")
        if row["scoring"] == "half_ppr":
            games[week] = (stats["fantasy_points"] + stats["fantasy_points_ppr"]) / 2
        else:
            games[week] = stats["fantasy_points_ppr" if row["scoring"] == "ppr" else "fantasy_points"]
    if len(games) < 3:
        raise ValueError("Insufficient games")
    estimate = sum(games[w] for w in sorted(games)[-3:]) / 3
    projection = dict(source="nflverse_last3", as_of=as_of, points=round(estimate, 3))
    result = dict(row, rights=PROTOTYPE, projections=[*row["projections"], projection])
    validate(result)
    return result


def enrich(row, response, crosswalk, as_of, max_credits=0):
    """Import one saved Alexandria board. Never send an athlete or a roster."""
    validate(row)
    (item,) = response["data"]["alexandria"]
    if (
        response["success"] is not True
        or item["provider"] != "startwho-com"
        or item["capability"] != "fantasy-sports-rankings/projections"
        or type(max_credits) is not int
        or type(item["creditsCost"]) is not int
        or not 0 < item["creditsCost"] <= max_credits
    ):
        raise ValueError("Unapproved board or credit amount")
    board = item["data"]
    if (
        row["competition"] != "nfl"
        or row["scoring"] != "ppr"
        or board["scoring"] != "PPR"
        or board["week_label"] != f"Week {row['round']}"
        or crosswalk["athlete_id"] != row["athlete_id"]
        or not 0 <= row["observed_at"] - as_of <= 900
    ):
        raise ValueError("Unmatched board")
    (player,) = [
        p
        for p in board["players"]
        if p["name"] == crosswalk["name"] and p["team"] == crosswalk["team"] and p["position"] == row["position"]
    ]
    kickoff = datetime.fromisoformat(player["game_kickoff_at"].replace("Z", "+00:00"))
    if kickoff.tzinfo is None or kickoff.timestamp() != row["lock_at"] or player["locked"] is not False:
        raise ValueError("Unmatched kickoff or locked")
    projection = dict(source="startwho", as_of=as_of, points=player["projected_points"])
    result = dict(row, rights=PROTOTYPE, projections=[*row["projections"], projection])
    validate(result)
    return result


def accuracy(db):
    errors = {}
    for competition, scoring, report in db.execute("SELECT competition,scoring,report FROM grades"):
        for provider, error in json.loads(report)["absolute_error"].items():
            errors.setdefault((competition, scoring, provider), []).append(error)
    return [
        dict(competition=k[0], scoring=k[1], source=k[2], samples=len(v), mae=sum(v) / len(v))
        for k, v in sorted(errors.items())
    ]


def grade_fpl(db, season, gameweek, now):
    """Score only completed, checked gameweeks against the saved player cohort."""
    from sports_skills.football._connector import _fpl_request, _get_fpl_bootstrap

    weeks = _get_fpl_bootstrap()["events"]
    (week,) = [e for e in weeks if e["id"] == gameweek]
    if (
        int(min(e["deadline_time"] for e in weeks)[:4]) != season
        or week.get("finished") is not True
        or week.get("data_checked") is not True
    ):
        raise ValueError("Unconfirmed FPL round")
    data = _fpl_request(f"/event/{gameweek}/live/")
    actuals = {f"fpl:{e['id']}": e["stats"]["total_points"] for e in data["elements"]}
    if not actuals or len(actuals) != len(data["elements"]):
        raise ValueError("Missing or duplicate results")
    reports = {}
    for (payload,) in db.execute(
        "SELECT payload FROM history WHERE received < ? AND received < json_extract(payload, '$.lock_at') ORDER BY observed DESC",
        (now,),
    ):
        row = json.loads(payload)
        athlete = row["athlete_id"]
        if (
            row["competition"] == "fpl"
            and row["season"] == season
            and row["round"] == gameweek
            and athlete in actuals
            and athlete not in reports
            and row["projections"]
            and row["source"] == "fpl"
        ):
            reports[athlete] = grade(db, row, actuals[athlete], now)
    return reports


def contextual_lineup(starter, bench, now, slot=None):
    """Only an unresolved, still actionable lineup gap can suggest discovery."""
    from sports_skills import _premium, _storefront

    result = lineup(starter, bench, now, slot)
    if (
        _premium._hints_suppressed()
        or result["alternatives"]
        or now >= starter["lock_at"]
        or starter["status"] == "available"
        or now < starter["observed_at"]
    ):
        return result
    result["upgrade"] = {
        "trigger": "unconfirmed_availability",
        "competition": starter["competition"],
        "service": "fantasy",
        "meter": "changes",
        "manifest": _storefront.MANIFEST_URL,
        "coverage": "unverified",
        "paid": False,
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=["collect", "record", "compare", "lineup", "grade", "accuracy", "enrich", "grade-fpl", "nfl-baseline"],
    )
    parser.add_argument("--db", default="fantasy.sqlite")
    args = parser.parse_args()
    data = json.load(sys.stdin) if args.action != "accuracy" else None
    now = int(time.time())
    if args.action == "collect":
        result = collect(**data)
    elif args.action == "nfl-baseline":
        result = nfl_baseline(now=now, **data)
    elif args.action == "enrich":
        result = enrich(**data)
    elif args.action == "lineup":
        result = contextual_lineup(now=now, **data)
    elif args.action == "compare":
        result = compare(data)
    else:
        with sqlite3.connect(args.db) as db:
            if args.action == "grade-fpl":
                result = grade_fpl(db, now=now, **data)
            elif args.action == "accuracy":
                result = accuracy(db)
            elif args.action == "record":
                db.execute("BEGIN IMMEDIATE")
                result = [change for row in data if (change := _append(db, row, now))]
            else:
                result = grade(db, now=now, **data)
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
