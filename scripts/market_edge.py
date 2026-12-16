"""Forward-only public market research. Compare a pregame ask with a later bid, without orders."""

from __future__ import annotations

import argparse
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

from sports_skills import kalshi, markets, polymarket
from sports_skills.markets._connector import (
    SCOREBOARD_SPORTS,
    _book_levels,
    _kalshi_fee_multiplier,
    _taker_fee,
)


def stamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("UTC offset required")
    return dt


def capture(sport, day):
    response = markets.scan_ev(sport=sport, date=day, min_edge=0)
    if not response["status"]:
        raise ValueError("scan failed")
    data = response["data"]
    observed = datetime.now(timezone.utc)
    signals = []
    for quote in data["opportunities"]:
        venue, key = quote["venue"], quote["identifier"]
        book = read_book(venue, key)
        now = datetime.now(timezone.utc)
        bid = best_bid(venue, key, book, now)
        signals.append({**quote, "initial_bid": bid[0] if bid else None, "initial_read": now.isoformat()})
    return {
        "sport": sport,
        "day": day,
        "observed": observed.isoformat(),
        "games_priced": data["games_priced"],
        "warnings": data.get("warnings", []),
        "skipped": data["skipped"],
        "signals": signals,
    }


def read_book(venue, key):
    if venue == "kalshi" and re.fullmatch(r"[A-Z0-9-]{1,100}", key):
        reply = kalshi.get_market_orderbook(ticker=key)
    elif venue == "polymarket" and re.fullmatch(r"[0-9]{1,90}", key):
        reply = polymarket.get_order_book(token_id=key)
    else:
        raise ValueError("invalid market identifier")
    return reply.get("data") if reply.get("status") else None


def best_bid(venue, key, book, now):
    if not book:
        return None
    if venue == "kalshi":
        if book["ticker"] != key:
            return None
        side = book["orderbook"]
        dollars = "yes_dollars" in side
        levels = _book_levels(side.get("yes_dollars" if dollars else "yes"))
        factor = 1 if dollars else 0.01
    elif venue == "polymarket":
        if (
            book["token_id"] != key
            or not book.get("timestamp")
            or not 0 <= now.timestamp() - float(book["timestamp"]) / 1000 <= 60
        ):
            return None
        levels = _book_levels([(p["price"], p["size"]) for p in book["bids"]])
        factor = 1
    else:
        return None
    if not levels or any(not 0 < p * factor < 1 or size <= 0 for p, size in levels):
        return None
    price, depth = max(levels)
    return round(price * factor, 6), depth


def measure(row, book, now, multiplier, quantity, observed):
    venue = row["venue"]
    start = stamp(row["start_time"])
    values = (row["depth"], row["ask"], row["fair_prob"], row["fee_per_contract"])
    if (
        not all(type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in values)
        or not 0 < row["ask"] < 1
        or row["fair_prob"] > 1
        or row["fee_per_contract"] > 1
    ):
        return {"skip": "invalid_entry"}
    if not 0 <= (observed - stamp(row["fetched_at"])).total_seconds() <= 60:
        return {"skip": "stale_entry"}
    if not observed < now < start:
        return {"skip": "outside_pregame_window"}
    if (now - stamp(row.get("initial_read", observed.isoformat()))).total_seconds() <= 30:
        return {"skip": "inside_cache_window"}
    if (
        venue == "polymarket"
        and book
        and book.get("timestamp")
        and float(book["timestamp"]) / 1000 <= observed.timestamp()
    ):
        return {"skip": "unchanged_observation"}
    bid = best_bid(venue, row["identifier"], book, now)
    if not bid:
        return {"skip": "no_fresh_bid"}
    price, size = bid
    if min(size, row["depth"]) < quantity:
        return {"skip": "insufficient_depth"}
    if venue == "kalshi" and multiplier is None:
        return {"skip": "unknown_fee"}
    exit_fee = _taker_fee(venue, price, multiplier)
    cost = row["ask"] + row["fee_per_contract"]
    gap = round(row["fair_prob"] - cost, 6)
    return {
        "reference_gap": gap,
        "survives_one_cent": gap > 0.01,
        "later_bid": price,
        "bid_change": round(price - row["initial_bid"], 6) if row.get("initial_bid") is not None else None,
        "exit_fee": exit_fee,
        "net_per_contract": round(price - exit_fee - cost, 6),
        "seconds": round((now - observed).total_seconds()),
    }


def grade(batch, quantity):
    sport = batch["sport"]
    if sport not in SCOREBOARD_SPORTS or quantity < 1:
        raise ValueError("invalid sport or quantity")
    observed = stamp(batch["observed"])
    multiplier = None
    if any(r["venue"] == "kalshi" for r in batch["signals"]):
        multiplier, _ = _kalshi_fee_multiplier(sport)
    rows = []
    for row in batch["signals"]:
        now = datetime.now(timezone.utc)
        try:
            book = read_book(row["venue"], row["identifier"])
            now = datetime.now(timezone.utc)
            result = measure(row, book, now, multiplier, quantity, observed)
        except (TypeError, ValueError, KeyError, OverflowError):
            result = {"skip": "invalid_observation"}
        rows.append(
            {
                "event_id": row["event_id"],
                "side": row["side"],
                "venue": row["venue"],
                "identifier": row["identifier"],
                "checked": now.isoformat(),
                **result,
            }
        )
    return {"sport": sport, "quantity": quantity, "paper_only": True, "results": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    scan = commands.add_parser("capture")
    scan.add_argument("sport", choices=sorted(SCOREBOARD_SPORTS))
    scan.add_argument("day", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date().isoformat())
    check = commands.add_parser("grade")
    check.add_argument("file", type=Path)
    check.add_argument("--quantity", type=int, default=100)
    args = parser.parse_args()
    result = (
        capture(args.sport, args.day)
        if args.mode == "capture"
        else grade(json.loads(args.file.read_bytes()), args.quantity)
    )
    print(json.dumps(result, allow_nan=False))
