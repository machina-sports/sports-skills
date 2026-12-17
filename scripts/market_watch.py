"""Local paper observations only. Never submits orders or calls a paid gateway."""

import argparse
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from scripts import market_live
from scripts.market_edge import best_bid, read_book, stamp
from scripts.repair_cases import competitions

from sports_skills import kalshi
from sports_skills.markets._connector import _book_levels, _kalshi_yes_ask, _taker_fee

SCOPES = tuple(competitions())


def sweep(scopes=SCOPES):
    """One bounded sample per competition. Preserve venue gaps as coverage evidence."""
    for sport, league in scopes:
        try:
            result = market_live.discover(sport, league, limit=3, series_limit=2)
            yield dict(
                sport=sport,
                league=league,
                coverage=result["coverage"],
                listings=result["data"],
                errors=list(result["errors"]),
                more_series=result["next_offset"] is not None,
            )
        except (ValueError, KeyError, TypeError, OSError) as exc:
            yield dict(sport=sport, league=league, coverage="error", errors=[type(exc).__name__], listings=[])


def contracts(rows):
    for row in rows:
        for event in row["listings"]:
            for market in event["markets"]:
                ids = (
                    [market["ticker"]]
                    if event["venue"] == "kalshi"
                    else [o.get("clob_token_id") for o in market["outcomes"]]
                )
                for key in ids:
                    if key:
                        yield dict(
                            sport=row["sport"],
                            league=row["league"],
                            event=event["event_id"],
                            venue=event["venue"],
                            identifier=key,
                        )


def ledger(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS observations (
        venue TEXT, contract TEXT, sport TEXT, league TEXT, event TEXT, at INTEGER,
        bid REAL, ask REAL, signal TEXT, fee REAL, exit_fee REAL, source TEXT,
        PRIMARY KEY(venue,contract,at))""")
    db.execute("""CREATE TABLE IF NOT EXISTS settlements (
        venue TEXT, contract TEXT, at INTEGER, payout INTEGER, source TEXT,
        PRIMARY KEY(venue,contract))""")
    return db


def observe(db, row, book, now):
    venue, key = row["venue"], row["identifier"]
    scope = row["sport"], row["league"]
    event = row["event"]
    if scope not in SCOPES or not isinstance(event, str) or not event.strip():
        raise ValueError("invalid scope")
    pair = venue, key
    if db.execute("SELECT 1 FROM settlements WHERE venue=? AND contract=?", pair).fetchone():
        return "settled"
    previous = db.execute(
        "SELECT sport,league,event,at,ask FROM observations WHERE venue=? AND contract=? ORDER BY at DESC LIMIT 1", pair
    ).fetchone()

    def seen(ref):
        return db.execute(
            "SELECT 1 FROM observations WHERE venue=? AND contract=? AND source=?", (*pair, ref)
        ).fetchone()

    result = evaluate(row, book, now, previous, seen)
    if isinstance(result, str):
        return result
    db.execute(
        "INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            *pair,
            *scope,
            event,
            result["at"],
            result["bid"],
            result["ask"],
            result["signal"],
            result["fee"],
            result["exit_fee"],
            result["source"],
        ),
    )
    return result["signal"]


def evaluate(row, book, now, previous, seen):
    """Same one-contract rules for the local ledger and the Machina worker."""
    venue, key = row["venue"], row["identifier"]
    scope = row["sport"], row["league"]
    event = row["event"]
    if previous and previous[:3] != (*scope, event):
        raise ValueError("contract remapped")
    at = int(now.timestamp())
    if previous and at - previous[3] <= 30:
        return "cached"
    bid = best_bid(venue, key, book, now)
    if not bid or bid[1] < 1:
        return "no_bid"
    if venue == "kalshi":
        offer, _ = _kalshi_yes_ask(book["orderbook"])
        if not offer or offer["depth"] < 1:
            return "no_ask"
        ask = offer["ask"]
    else:
        if previous and float(book["timestamp"]) / 1000 <= previous[3]:
            return "cached"
        levels = _book_levels([(p["price"], p["size"]) for p in book["asks"]])
        if not levels or min(levels)[1] < 1:
            return "no_ask"
        ask = min(levels)[0]
    if not bid[0] <= ask < 1:
        return "invalid_book"
    signal = "baseline"
    if previous:
        move = round(ask - previous[4], 6)
        signal = "price_up" if move >= 0.01 else "price_down" if move <= -0.01 else "quiet"
    source = None
    if "trigger" in row:
        trigger = row["trigger"]
        if trigger["kind"] not in ("lineup", "injury", "score", "news") or trigger["event"] != event:
            raise ValueError("invalid trigger")
        ref = trigger["source"]
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError("missing source")
        if 0 <= (now - stamp(trigger["at"])).total_seconds() <= 120 and not seen(ref):
            signal, source = trigger["kind"], ref
    # A Kalshi series multiplier must be supplied from its published schedule.
    multiplier = row.get("fee_multiplier")
    if multiplier is not None and (type(multiplier) not in (float, int) or not 0 <= multiplier <= 100):
        raise ValueError("invalid fee")
    fees = (
        [None, None]
        if venue == "kalshi" and multiplier is None
        else [_taker_fee(venue, p, multiplier) for p in (ask, bid[0])]
    )
    return dict(at=at, bid=bid[0], ask=ask, signal=signal, fee=fees[0], exit_fee=fees[1], source=source)


def settle(db, row, now):
    pair = row["venue"], row["identifier"]
    latest = db.execute(
        "SELECT event,at FROM observations WHERE venue=? AND contract=? ORDER BY at DESC LIMIT 1", pair
    ).fetchone()
    at = int(stamp(row["resolved_at"]).timestamp())
    if (
        not latest
        or latest[0] != row["event"]
        or not latest[1] < at <= now.timestamp()
        or type(row["payout"]) is not int
        or row["payout"] not in (0, 1)
        or not row["source"].strip()
    ):
        raise ValueError("invalid settlement")
    db.execute("INSERT INTO settlements VALUES (?,?,?,?,?)", (*pair, at, row["payout"], row["source"]))


def rankings(db):
    sql = """WITH marks AS (SELECT *, lead(bid-exit_fee) OVER
        (PARTITION BY venue,contract ORDER BY at) AS next_net FROM observations)
        SELECT sport,league,signal,count(*) AS samples,count(distinct event) AS events,
        count(next_net-fee) AS marked,round(avg(next_net-ask-fee),6) AS mean_markout,
        count(payout-fee) AS resolved,round(avg(payout-ask-fee),6) AS mean_settled
        FROM marks LEFT JOIN settlements USING(venue,contract)
        WHERE signal!='quiet' GROUP BY sport,league,signal ORDER BY mean_settled DESC,mean_markout DESC"""
    cur = db.execute(sql)
    return [dict(zip([c[0] for c in cur.description], r)) for r in cur]


def series_multiplier(series):
    reply = kalshi.get_series(series_ticker=series)
    data = reply.get("data") or {}
    if reply.get("status") and data.get("ticker") == series and str(data.get("fee_type")).startswith("quadratic"):
        return data.get("fee_multiplier")
    return None


def fetch(row, multipliers):
    book = read_book(row["venue"], row["identifier"])
    if book and row["venue"] == "kalshi":
        series = row["identifier"].split("-", 1)[0]
        if series not in multipliers:
            multipliers[series] = series_multiplier(series)
        row = dict(row, fee_multiplier=multipliers[series])
    return row, book


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", required=True)
    p.add_argument("--watch", type=Path, help="JSON array of contracts")
    p.add_argument("--discover", type=Path, help="Write bounded coverage and sample each scope")
    p.add_argument("--settle", type=Path, help="One sourced settlement JSON")
    p.add_argument("--cycles", type=int, default=1)
    p.add_argument("--interval", type=int, default=120)
    args = p.parse_args()
    if args.interval < 60 or args.cycles < 1 or (args.settle and args.cycles != 1):
        p.error("interval >=60, cycles >=1 and settle only once")
    db = ledger(args.db)
    if args.settle:
        with db:
            settle(db, json.loads(args.settle.read_text()), datetime.now(timezone.utc))
    for i in range(args.cycles):
        if i:
            time.sleep(args.interval)
        rows = json.loads(args.watch.read_text()) if args.watch else []
        if args.discover:
            coverage = list(sweep())
            args.discover.write_text(json.dumps(coverage))
            for group in coverage:
                rows.extend(list(contracts([group]))[:2])
        multipliers = {}
        for row in rows:
            try:
                row, book = fetch(row, multipliers)
                with db:
                    status = observe(db, row, book, datetime.now(timezone.utc))
            except (ValueError, KeyError, TypeError, OSError, OverflowError, AttributeError) as exc:
                status = type(exc).__name__
            print(json.dumps(dict(contract=row.get("identifier"), status=status)), flush=True)
        print(json.dumps(rankings(db)), flush=True)


if __name__ == "__main__":
    main()
