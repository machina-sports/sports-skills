"""Find scheduled venue links by competition, local day and participant. No checkout."""

import argparse
import json
from datetime import date
from zoneinfo import ZoneInfo

from scripts import market_live
from scripts.market_event import _competition
from scripts.repair_cases import competitions

from sports_skills import _premium, _storefront


def names(league, participant):
    aliases = {" ".join(participant.casefold().split())}
    if not participant.strip() or len(participant) > 100:
        raise ValueError("Expected participant name")
    if league == "nba":
        from sports_skills.nba._stats import _TEAM_NAMES

        for code, name in _TEAM_NAMES.items():
            nickname = name.split()[-1]
            if participant.casefold() in (code.casefold(), name.casefold(), nickname.casefold()):
                aliases.update((code.casefold(), name.casefold(), nickname.casefold()))
    return aliases


def find(league, day, participant, timezone="UTC", *, offset=0, venue=None, series=None, cursor=None, skip=0):
    (code,) = [c for c, key in competitions() if key == league]
    sport, _ = _competition(code, league)
    wanted = date.fromisoformat(day)
    zone = ZoneInfo(timezone)
    aliases = names(league, participant) if participant is not None else set()
    if skip < 0:
        raise ValueError("Negative candidate offset")
    batch = market_live.discover(code, league, limit=50, offset=offset, venue=venue, series=series, cursor=cursor)
    candidates = [r for r in batch["data"] if not aliases or any(alias in r["title"].casefold() for alias in aliases)][
        skip:
    ]
    events = {}
    rejected = 0
    for candidate in candidates[:12]:
        try:
            context = market_live.resolve(candidate["url"])["context"]["data"]
            start = market_live._timestamp(context["start_time"])
            ref = context["source_market"]
            view = context["machina_sports_schema"]["event_view"]
            entrants = sorted(p["name"] for p in view.get("participants", []))
            if (
                context["sport_key"] != sport
                or context["league"] != league
                or start.astimezone(zone).date() != wanted
                or ref["venue"] != candidate["venue"]
                or ref["url"] != candidate["url"]
                or str(ref["event_id"]) != candidate["event_id"]
                or (aliases and not aliases.intersection(n.casefold() for n in entrants))
            ):
                rejected += 1
                continue
            key = (start, tuple(n.casefold() for n in entrants) or (view["event_id"],))
            event = events.setdefault(key, dict(start=context["start_time"], participants=entrants, links=[]))
            event["links"].append(dict(venue=ref["venue"], url=ref["url"], event_id=view["event_id"]))
        except (KeyError, ValueError, TypeError, AttributeError, OSError):
            rejected += 1
    result = dict(
        sport=sport,
        league=league,
        date=day,
        timezone=timezone,
        events=list(events.values()),
        status="ambiguous" if len(events) > 1 else "candidate" if events else "unverified",
        coverage=batch["coverage"],
        checked_at=batch["checked_at"],
        next_offset=batch.get("next_offset"),
        next_skip=skip + 12 if len(candidates) > 12 else None,
        pages=[
            dict(venue=s["venue"], series=s["code"], cursor=s["next_cursor"])
            for s in batch["series"]
            if s.get("next_cursor")
        ],
        rejected=rejected,
        truncated=batch.get("next_offset") is not None
        or len(candidates) > 12
        or any(s.get("next_cursor") for s in batch["series"]),
        settlement_verified=False,
        paid=False,
    )
    if aliases and len(events) == 1 and not _premium._hints_suppressed():
        result["optional_quote"] = dict(
            manifest=_storefront.MANIFEST_URL,
            service="market-link-snapshot",
            meter="market_link_snapshot",
            coverage="verify_url_before_purchase",
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("league")
    parser.add_argument("day")
    parser.add_argument("participant", nargs="?")
    parser.add_argument("--timezone", default="UTC")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--venue")
    parser.add_argument("--series")
    parser.add_argument("--cursor")
    try:
        print(json.dumps(find(**vars(parser.parse_args())), indent=2))
    except (ValueError, KeyError, TypeError, OSError):
        parser.error("Check the competition, ISO date, timezone and venue availability")
