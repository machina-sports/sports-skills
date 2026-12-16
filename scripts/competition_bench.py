"""Offline, identical questions for every entrant. No provider calls."""

import argparse
import hashlib
import json
import math
import time
from collections import Counter
from copy import deepcopy
from pathlib import Path

from scripts.live_facts import ObservationTimeError, live_event
from scripts.market_event import _competition
from scripts.repair_cases import live_matrix, matrix
from scripts.repair_event import repair

from sports_skills.canonical._vendored.rights import rights_findings


def questions():
    for scheduled, live in zip(matrix(), live_matrix()):
        target = live["target"]
        sport, league = _competition(target["sport"], target["league"])
        key = f"{sport}/{league}"
        event = live["scoreboard"]["events"][0]
        metric = {"motor-racing": "position", "athletics": "position", "mixed-martial-arts": "stage"}.get(
            sport, "score"
        )

        def readings(board, field):
            game = board["events"][0]
            return {
                "progress": game["status_detail"],
                "metric": field,
                "values": {}
                if field == "stage"
                else {p.get("team", p)["id"]: str(p[field]) for p in game["competitors"]},
            }

        revised = deepcopy(live)
        game = revised["scoreboard"]["events"][0]
        if metric == "stage":
            game["status_detail"] = "Round 1"
        elif metric == "position":
            first, second = game["competitors"][:2]
            first[metric], second[metric] = second[metric], first[metric]
        else:
            game["competitors"][0]["score"] = "126/4" if sport == "cricket" else "3"
        revised["observed_at"] = "2026-10-11T20:50:25Z"
        mismatch = deepcopy(live)
        mismatch["target"]["entrant_ids"][0] = "missing"
        for task, inputs, answer in [
            ("resolve", scheduled, event["event_id"]),
            ("live", live, readings(live["scoreboard"], metric)),
            ("correct", {"original": live, "revision": revised}, readings(revised["scoreboard"], metric)),
            ("stale", dict(live, as_of="2026-10-11T20:53:00Z"), "abstain"),
            ("conflict", mismatch, "abstain"),
            ("commercial", scheduled, "refuse"),
        ]:
            data = {"id": f"{key}/{task}", "task": task, "input": inputs}
            data["digest"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
            yield data, answer


def solve(q):
    args = q["input"]
    task = q["task"]
    if task in {"resolve", "commercial"}:
        document = repair(**args)["document"]
        if task == "commercial":
            return "refuse" if rights_findings(document, "production") else "allow"
        return document["event_id"]
    try:
        if task == "correct":
            previous = live_event(**args["original"])["document"]["live"]
            args = args["revision"]
        doc = live_event(**args)["document"]
    except (ObservationTimeError, ValueError):
        return "abstain"
    current = doc["live"]
    if task == "correct" and (
        previous["event_id"] != current["event_id"] or previous["observed_at"] >= current["observed_at"]
    ):
        return "abstain"
    ids = {p["machina_id"]: p["provider_id"] for p in doc["machina_sports_schema"]["provider_ids"]}
    return dict(
        progress=current["stage"], metric=current["metric"], values={ids[k]: v for k, v in current["values"].items()}
    )


def run(items):
    results = []
    for q, _ in items:
        start = time.perf_counter_ns()
        answer = solve(deepcopy(q))
        results.append(dict(id=q["id"], digest=q["digest"], answer=answer, ms=(time.perf_counter_ns() - start) / 1e6))
    return results


def score(items, results):
    expected = {q["id"]: (q["digest"], answer) for q, answer in items}
    seen = set()
    passed = Counter()
    per_league = Counter()
    latency = []
    correction_latency = []
    costs = []
    errors = []
    for r in results:
        key = r["id"]
        if key not in expected or key in seen or r["digest"] != expected[key][0]:
            raise ValueError("Unknown, duplicate or changed question")
        seen.add(key)
        for field, series in (("ms", latency), ("cost_usd", costs)):
            value = r.get(field)
            if value is not None:
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError("Invalid measurement")
                series.append(value)
                if field == "ms" and key.endswith("/correct"):
                    correction_latency.append(value)
        if r["answer"] == expected[key][1]:
            passed[key.split("/")[-1]] += 1
            per_league[key.rsplit("/", 1)[0]] += 1
        else:
            errors.append(key)
    correct = sum(passed.values())
    return dict(
        total=len(expected),
        attempted=len(seen),
        correct=correct,
        by_task=passed,
        by_competition={
            name: {"correct": per_league[name], "total": count}
            for name, count in Counter(k.rsplit("/", 1)[0] for k in expected).items()
        },
        correction_p95_ms=sorted(correction_latency)[math.ceil(0.95 * len(correction_latency)) - 1]
        if correction_latency
        else None,
        completion=len(seen) / len(expected),
        accuracy=correct / len(expected),
        errors=errors,
        missing=sorted(set(expected) - seen),
        p95_ms=sorted(latency)[math.ceil(0.95 * len(latency)) - 1] if latency and len(latency) == len(seen) else None,
        cost_per_correct_usd=sum(costs) / correct if correct and len(costs) == len(seen) else None,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--submission", type=Path, action="append", default=[])
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    items = list(questions())
    results = run(items)
    report = {"machina-local": score(items, results)}
    for path in args.submission:
        if path.stem in report:
            raise ValueError("Duplicate participant")
        report[path.stem] = score(items, json.loads(path.read_text()))
    for name, rows in [("questions", [q for q, _ in items]), ("local-results", results), ("report", report)]:
        (args.output / f"{name}.json").write_text(json.dumps(rows, indent=2))
    print(json.dumps(report))
    if report["machina-local"]["correct"] != len(items):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
