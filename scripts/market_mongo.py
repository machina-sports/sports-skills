"""Machina worker storage for the same paper monitor. No account, execution or paid traffic."""

import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from scripts import market_watch as watch

from sports_skills.canonical._vendored.successor import _provider_scoped_id

COLLECTION = "sports_intelligence"
SNAPSHOT = "sports:market-snapshot"
PREDICTION = "sports:prediction"


def indexes(c):
    c.create_index(
        "created",
        name="expire_snapshots_90d",
        expireAfterSeconds=90 * 86400,
        partialFilterExpression={"name": SNAPSHOT},
    )
    c.create_index([("name", 1), ("league", 1), ("signal", 1), ("at", -1)])
    c.create_index([("contract", 1), ("source", 1)])
    c.create_index([("name", 1), ("ts", -1)])


def identity(row):
    sport, league = row["sport"], row["league"]
    venue, key, event = row["venue"], row["identifier"], row["event"]
    pattern = {"kalshi": r"[A-Z0-9-]{1,100}", "polymarket": r"[0-9]{1,90}"}.get(venue)
    if (
        (sport, league) not in watch.SCOPES
        or not pattern
        or not re.fullmatch(pattern, key)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", event)
    ):
        raise ValueError("invalid market identity")
    return dict(
        sport=sport,
        league=league,
        venue=venue,
        event=event,
        identifier=key,
        event_urn=_provider_scoped_id(venue, "event", event),
        contract=f"{venue}:{key}",
    )


def insert(c, key, doc):
    c.update_one({"_id": key}, {"$setOnInsert": doc}, upsert=True)


def flush(c, head):
    """Replay a pending write after a worker crash. The head cannot advance until materialized."""
    if not head or not head.get("pending"):
        return
    point = head["pending"]
    key = f"{point['contract']}:{point['at']}"
    insert(c, "snapshot:" + key, dict(point, name=SNAPSHOT))
    if point["signal"] != "quiet":
        insert(c, "prediction:" + key, dict(point, name=PREDICTION, side="long", quantity=1))
    if head.get("previous_prediction"):
        c.update_one(
            {"_id": head["previous_prediction"], "mark": {"$exists": False}},
            {"$set": {"mark": dict(at=point["at"], bid=point["bid"], fee=point["exit_fee"])}},
        )
    c.update_one({"_id": head["_id"], "at": point["at"]}, {"$unset": {"pending": ""}})


def observe(c, row, book, now):
    item = identity(row)
    contract = item["contract"]
    key = "market:" + contract
    head = c.find_one({"_id": key})
    flush(c, head)
    if head and head.get("resolution"):
        return "settled"
    previous = tuple(head[k] for k in ("sport", "league", "event", "at", "ask")) if head else None
    result = watch.evaluate(
        row, book, now, previous, lambda ref: c.find_one({"contract": contract, "source": ref}) is not None
    )
    if isinstance(result, str):
        return result
    point = dict(item, **result, created=now)
    insert(
        c,
        item["event_urn"],
        dict(name="sports:event", **{k: item[k] for k in ("event_urn", "event", "sport", "league", "venue")}),
    )
    state = dict(
        item,
        name="sports:market",
        at=result["at"],
        ask=result["ask"],
        pending=point,
        previous_prediction=head.get("prediction") if head else None,
        prediction=f"prediction:{contract}:{result['at']}" if result["signal"] != "quiet" else None,
    )
    # Atomic first-writer wins, including when a concurrent worker settles the contract.
    if not head:
        if c.update_one({"_id": key}, {"$setOnInsert": state}, upsert=True).upserted_id is None:
            return "concurrent"
    elif not c.update_one(
        {"_id": key, "at": head["at"], "pending": {"$exists": False}, "resolution": {"$exists": False}}, {"$set": state}
    ).matched_count:
        return "concurrent"
    flush(c, dict(state, _id=key))
    return result["signal"]


def settle(c, row, now):
    """Trusted operator input only. Never infer a binary payout from a final score."""
    item = identity(row)
    at = int(watch.stamp(row["resolved_at"]).timestamp())
    payout, source = row["payout"], row["source"]
    if (
        type(payout) is not int
        or payout not in (0, 1)
        or at > now.timestamp()
        or not isinstance(source, str)
        or not source.strip()
        or len(source) > 512
    ):
        raise ValueError("invalid resolution")
    key = "market:" + item["contract"]
    flush(c, c.find_one({"_id": key}))
    resolution = dict(name="sports:settlement", at=at, payout=payout, source=source)
    if not c.update_one(
        dict(item, _id=key, at={"$lt": at}, pending={"$exists": False}, resolution={"$exists": False}),
        {"$set": {"resolution": resolution}},
    ).matched_count:
        raise ValueError("unknown, stale or already resolved contract")


def rankings(c, league):
    """Per-contract paper USD after costs. Missing fees and unresolved payouts stay null."""
    if league not in {x[1] for x in watch.SCOPES}:
        raise ValueError("unknown competition")
    return list(
        c.aggregate(
            [
                {"$match": {"name": PREDICTION, "league": league}},
                {"$set": {"market_key": {"$concat": ["market:", "$contract"]}, "cost": {"$add": ["$ask", "$fee"]}}},
                {"$lookup": {"from": COLLECTION, "localField": "market_key", "foreignField": "_id", "as": "head"}},
                {
                    "$set": {
                        "settled": {"$subtract": [{"$arrayElemAt": ["$head.resolution.payout", 0]}, "$cost"]},
                        "markout": {"$subtract": [{"$subtract": ["$mark.bid", "$mark.fee"]}, "$cost"]},
                    }
                },
                {
                    "$group": {
                        "_id": "$signal",
                        "samples": {"$sum": 1},
                        "resolved": {"$sum": {"$cond": [{"$isNumber": "$settled"}, 1, 0]}},
                        "mean_settled": {"$avg": "$settled"},
                        "mean_markout": {"$avg": "$markout"},
                    }
                },
                {"$sort": {"mean_settled": -1, "mean_markout": -1}},
            ],
            maxTimeMS=5000,
        )
    )


def cycle(c, now):
    """Rotate five scopes per minute. Keep per-task network and Mongo writes bounded."""
    from pymongo import ReturnDocument

    # Claim one batch per minute across retries and overlapping workers. Missed ticks
    # do not skip competitions, and a failed batch returns on the next rotation.
    minute = int(now.timestamp()) // 60
    insert(c, "rotation", {"name": "sports:cursor", "minute": -1, "offset": -5})
    cursor = c.find_one_and_update(
        {"_id": "rotation", "minute": {"$lt": minute}},
        {"$inc": {"offset": 5}, "$set": {"minute": minute}},
        return_document=ReturnDocument.AFTER,
    )
    if cursor is None:
        return {"already_claimed": 1}
    start = cursor["offset"] % len(watch.SCOPES)
    scopes = (watch.SCOPES * 2)[start : start + 5]
    counts = Counter()
    multipliers = {}
    # A signal is fresh for only two minutes. Recheck a bounded number of
    # previously observed contracts before the slower competition rotation.
    rows = {}
    for update in (
        c.find({"name": "sports:signal", "ts": {"$gte": now - timedelta(seconds=120)}}).sort("ts", -1).limit(5)
    ):
        rows[update["contract"]] = update
    for group in watch.sweep(scopes):
        sport, league = group["sport"], group["league"]
        counts[group["coverage"]] += 1
        c.update_one(
            {"_id": f"coverage:{sport}:{league}"},
            {
                "$set": dict(
                    name="sports:coverage",
                    sport=sport,
                    league=league,
                    checked=now,
                    status=group["coverage"],
                    errors=group["errors"],
                    more=group.get("more_series", False),
                )
            },
            upsert=True,
        )
        for row in list(watch.contracts([group]))[:2]:
            rows.setdefault(row["venue"] + ":" + row["identifier"], row)
    for row in rows.values():
        try:
            row, book = watch.fetch(row, multipliers)
            trigger = c.find_one({"_id": "trigger:" + row["venue"] + ":" + row["identifier"], "event": row["event"]})
            if trigger:
                row = dict(row, trigger=trigger["trigger"])
            counts[observe(c, row, book, datetime.now(timezone.utc))] += 1
        except (ValueError, KeyError, TypeError, OSError, OverflowError, AttributeError):
            counts["invalid_or_unavailable"] += 1
    return dict(counts)


def trigger(c, row, now):
    """One trusted, fresh revision per contract. Never persist news text or user data."""
    item = identity(row)
    if not c.find_one(dict(item, _id="market:" + item["contract"], resolution={"$exists": False})):
        raise ValueError("unknown or settled contract")
    revision = row["trigger"]
    at = watch.stamp(revision["at"])
    if (
        revision["kind"] not in ("lineup", "injury", "score", "news")
        or revision["event"] != item["event"]
        or not re.fullmatch(r"[A-Za-z0-9._:-]{1,160}", revision["source"])
        or not 0 <= (now - at).total_seconds() <= 120
    ):
        raise ValueError("invalid signal")
    clean = {k: revision[k] for k in ("kind", "event", "source", "at")}
    key = "trigger:" + item["contract"]
    insert(c, key, dict(item, name="sports:signal"))
    c.update_one(
        dict(item, _id=key, **{"$or": [{"ts": {"$exists": False}}, {"ts": {"$lt": at}}]}),
        {"$set": {"trigger": clean, "ts": at}},
    )


if __name__ == "__main__":
    import argparse
    import json
    import os
    import sys

    from pymongo import MongoClient

    parser = argparse.ArgumentParser(description="Trusted operator input, never a public workflow")
    parser.add_argument("action", choices=("signal", "settle", "indexes", "rankings"))
    parser.add_argument("--league")
    args = parser.parse_args()
    with MongoClient(os.environ["MONGODB_CONNECTION_STRING"], serverSelectionTimeoutMS=5000) as client:
        collection = client[os.environ["MONGODB_CONNECTION_DATABASE"]][COLLECTION]
        if args.action == "indexes":
            indexes(collection)
        elif args.action == "rankings":
            print(json.dumps(rankings(collection, args.league)))
        else:
            (trigger if args.action == "signal" else settle)(
                collection, json.load(sys.stdin), datetime.now(timezone.utc)
            )
