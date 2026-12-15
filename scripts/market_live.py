"""Read-only live venue discovery and event URL resolution for the checkout."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit

from scripts.market_event import ALIASES, LEAGUES, MODULES, TOURS, _competition, market_event

from sports_skills import kalshi
from sports_skills.kalshi._connector import _request
from sports_skills.markets._connector import _URL_HOSTS, _URL_SEGMENT_RE, _URL_TRACKING_KEYS
from sports_skills.polymarket._connector import _gamma_request, _normalize_market

# Venue codes are not interchangeable. In particular KXGLGGAME is lacrosse.
# An empty code still allows discovery by an exact official catalog name.
CODES = {
    "nba": ("nba", "KXNBAGAME"),
    "nfl": ("nfl", "KXNFLGAME"),
    "mlb": ("mlb", "KXMLBGAME"),
    "nhl": ("nhl", "KXNHLGAME"),
    "wnba": ("wnba", "KXWNBAGAME"),
    "cfb": ("cfb", "KXNCAAFGAME"),
    "cbb": ("cbb", "KXNCAABGAME"),
    "gleague": ("", ""),
    "premier-league": ("epl", "KXEPLGAME"),
    "la-liga": ("lal", "KXLALIGAGAME"),
    "bundesliga": ("bun", "KXBUNDESLIGAGAME"),
    "serie-a": ("sea", "KXSERIEAGAME"),
    "serie-b": ("itsb", "KXSERIEBGAME"),
    "ligue-1": ("fl1", "KXLIGUE1GAME"),
    "championship": ("elc", "KXEFLCHAMPIONSHIPGAME"),
    "eredivisie": ("ere", "KXEREDIVISIEGAME"),
    "primeira-liga": ("por", "KXLIGAPORTUGALGAME"),
    "serie-a-brazil": ("bra", "KXBRASILEIROGAME"),
    "mls": ("mls", "KXMLSGAME"),
    "liga-mx": ("mex", "KXLIGAMXGAME"),
    "liga-argentina": ("arg", "KXARGPREMDIVGAME"),
    "scottish-premiership": ("scop", "KXSCOTTISHPREMGAME"),
    "belgian-pro-league": ("bel1", "KXBELGIANPLGAME"),
    "super-lig": ("tur", "KXSUPERLIGGAME"),
    "russian-premier-league": ("rus", ""),
    "j-league": ("jap", "KXJLEAGUEGAME"),
    "a-league": ("aus", "KXALEAGUEGAME"),
    "nwsl": ("nwsl", "KXNWSLGAME"),
    "wsl": ("wsl", "KXEWSLGAME"),
    "liga-f": ("", "KXLIGAFGAME"),
    "premiere-ligue-feminine": ("", "KXFRAPLWGAME"),
    "a-league-women": ("", "KXALEAGUEWGAME"),
    "womens-champions-league": ("uwcl", "KXUCLWGAME"),
    "womens-world-cup": ("fifaw", ""),
    "champions-league": ("ucl", "KXUCLGAME"),
    "europa-league": ("uel", "KXUELGAME"),
    "conference-league": ("col", "KXUECLGAME"),
    "european-championship": ("euc", ""),
    "copa-libertadores": ("lib", "KXCONMEBOLLIBGAME"),
    "world-cup": ("fifwc", "KXWCGAME"),
    "international-friendly": ("fif", "KXINTLFRIENDLYGAME"),
    "pga": ("pga", "KXPGATOUR"),
    "lpga": ("lpga", "KXLPGADAYWINNER"),
    "eur": ("dpwt", ""),
    "atp": ("atp", "KXATPMATCH"),
    "wta": ("wta", "KXWTAMATCH"),
    "f1": ("f1", "KXF1RACE"),
}
# Open-ended competitions come from the venue catalogs instead of a fixed list.
TAGS = {"517": "cricket", "64": "esports", "102883": "volleyball", "279": "mma"}
DYNAMIC = {"cricket", "esports", "volleyball", "mma", "xctf"}
KALSHI_KEYS = {
    "KXIPLGAME": "ipl",
    "KXLOLGAME": "lol",
    "KXDOTA2GAME": "dota2",
    "KXCS2GAME": "cs2",
    "KXVALORANTGAME": "val",
    "KXTFWORLDRECORD": "track-and-field",
    "KXMMAFIGHT": "mma",
    "KXVOLLEYBALLMATCH": "volleyball",
}
INDIVIDUAL = {"athletics", "motor-racing", "mixed-martial-arts", "tennis", "golf"}
VENUES = ("polymarket", "kalshi")


def _data(reply):
    if not reply.get("status"):
        raise ValueError(reply.get("message") or "Venue request failed")
    return reply["data"]


def _rows(reply):
    if not isinstance(reply, list) or not all(isinstance(row, dict) for row in reply):
        raise ValueError(
            "Invalid venue response" if not isinstance(reply, dict) else reply.get("message", "Venue error")
        )
    return reply


def _module(key):
    return next((m for m, leagues in TOURS.items() if key in leagues), key)


def _classify(venue, row):
    poly = venue == "polymarket"
    code = row.get("sport" if poly else "ticker", "")
    if not isinstance(code, str) or not _URL_SEGMENT_RE.fullmatch(code):
        return None
    name = row.get("name" if poly else "title", "")
    league = next((key for key, codes in CODES.items() if code == codes[0 if poly else 1]), None)
    # An exact name alone can cross sports (both soccer and basketball
    # have a series called "International Friendly Game").
    if not league:
        tags = set((row.get("tags") or "").split(",")) if poly else set(row.get("tags") or [])
        label = re.sub(r" (game|match)$", "", name.casefold())
        if ("100350" if poly else "Soccer") in tags:
            league = next(
                (k for k, v in LEAGUES.items() if v["name"].casefold() == label and not CODES[k][0 if poly else 1]),
                None,
            )
        if label in {"nba g league", "g league"} and (poly or "Basketball" in tags):
            league = "gleague"
    if league:
        module = _module(league)
    elif poly:
        tags = set(row.get("tags", "").split(","))
        module = next((m for tag, m in TAGS.items() if tag in tags), None)
        if name.casefold() in {"track and field", "track & field", "cross country running"}:
            module = "xctf"
        league = "ipl" if code == "cricipl" else code
    else:
        tags = {tag.lower() for tag in row.get("tags") or []}
        module = next((m for m in sorted(DYNAMIC) if m in tags), None)
        if code == "KXTFWORLDRECORD":
            module = "xctf"
        league = KALSHI_KEYS.get(code, code.lower())
    if module not in MODULES:
        return None
    return dict(
        venue=venue,
        module=module,
        league=league,
        code=code,
        name=name,
        series=str(row.get("series") or "") if poly else code,
    )


def catalog(venue):
    if venue == "polymarket":
        rows = _rows(_gamma_request("/sports", ttl=600))
    else:
        rows = _data(kalshi.get_series_list(category="Sports"))["series"]
    return [item for row in rows if (item := _classify(venue, row)) and item["series"]]


def _parse(url):
    if not isinstance(url, str) or len(url) > 512 or any(ord(c) < 33 or ord(c) == 127 for c in url):
        raise ValueError("Malformed market URL")
    parts = urlsplit(url)
    venue = _URL_HOSTS.get(parts.netloc.lower())
    if parts.scheme != "https" or venue not in VENUES or parts.fragment:
        raise ValueError("Expected a public global Polymarket or Kalshi HTTPS link")
    for key, _ in parse_qsl(parts.query, keep_blank_values=True):
        if key.lower() not in _URL_TRACKING_KEYS and not key.lower().startswith("utm_"):
            raise ValueError("Unrecognized URL selection")
    path = parts.path.removesuffix("/").split("/")[1:]
    if not path or not all(_URL_SEGMENT_RE.fullmatch(p) for p in path):
        raise ValueError("Malformed venue path")
    if venue == "kalshi" and len(path) == 4 and path[0] == "markets":
        series, ticker = path[1].upper(), path[3].upper()
        if ticker.startswith(series + "-"):
            return venue, series, ticker, None
    if venue == "polymarket":
        if path[0] == "event" and len(path) in (2, 3):
            return venue, None, path[1], path[2] if len(path) == 3 else None
        if path[0] == "sports" and len(path) in (3, 4):
            return venue, path[1], path[2], path[3] if len(path) == 4 else None
    raise ValueError("Unsupported event path")


def _timestamp(value):
    when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not when.tzinfo:
        raise ValueError("Missing start timezone")
    return when


def _listing(item, event, selected=None):
    poly = item["venue"] == "polymarket"
    now = datetime.now(timezone.utc)
    if poly:
        slug = event["slug"]
        if (
            event.get("active") is not True
            or event.get("closed") is not False
            or event.get("archived")
            or event.get("ended")
        ):
            return None
        meta = event.get("sport") or {}
        if meta.get("sport") != item["code"] or (meta.get("series") and str(meta["series"]) != item["series"]):
            return None
        url = "https://polymarket.com/event/" + slug
        if selected:
            url += "/" + selected
    else:
        slug = event["event_ticker"]
        if event.get("series_ticker") != item["code"] or not slug.startswith(item["code"] + "-"):
            return None
        label = re.sub("[^a-z0-9]+", "-", item["name"].lower()).strip("-") or "sports"
        url = f"https://kalshi.com/markets/{item['code'].lower()}/{label}/{slug.lower()}"
    if not _URL_SEGMENT_RE.fullmatch(slug) or (poly and not event.get("id")):
        return None
    markets = []
    for m in event.get("markets") or []:
        if poly:
            if (
                (selected and m.get("slug") != selected)
                or m.get("active") is not True
                or m.get("closed") is not False
                or m.get("archived")
                or m.get("acceptingOrders") is False
                or (not event.get("live") and m.get("endDate") and _timestamp(m["endDate"]) <= now)
            ):
                continue
            if not m.get("id") or not _URL_SEGMENT_RE.fullmatch(m.get("slug") or ""):
                continue
            market = _normalize_market(m)
            markets.append(
                dict(
                    id=str(m["id"]),
                    question=market["question"],
                    slug=market["slug"],
                    outcomes=market["outcomes"],
                    status=market["status"],
                    game_start_time=market["game_start_time"],
                )
            )
        elif (
            m.get("status") == "active"
            and (not m.get("close_time") or _timestamp(m["close_time"]) > now)
            and m.get("event_ticker") == slug
            and m.get("ticker", "").startswith(slug + "-")
        ):
            markets.append(
                dict(
                    id=m["ticker"],
                    ticker=m["ticker"],
                    title=m.get("title"),
                    status=m["status"],
                    last_price_dollars=m.get("last_price_dollars"),
                )
            )
    if not markets:
        return None
    if (
        len({m["id"] for m in markets}) != len(markets)
        or (poly and len({m["slug"] for m in markets}) != len(markets))
        or (selected and len(markets) != 1)
    ):
        raise ValueError("Ambiguous contract selection")
    return dict(
        venue=item["venue"],
        module=item["module"],
        league=item["league"],
        url=url,
        event_id=str(event["id"]) if poly else slug,
        **({"slug": slug} if poly else {"event_ticker": slug}),
        title=event["title"],
        markets=markets,
    )


def _page(item, limit, cursor):
    if item["venue"] == "polymarket":
        rows = _rows(
            _gamma_request(
                "/events",
                params={
                    "series_id": item["series"],
                    "active": "true",
                    "closed": "false",
                    "limit": limit,
                    "offset": int(cursor or 0),
                    "order": "startTime",
                    "ascending": "false",
                },
                ttl=60,
            )
        )
        more = str(int(cursor or 0) + len(rows)) if len(rows) == limit else None
    else:
        page = _data(
            kalshi.get_events(
                series_ticker=item["code"], status="open", limit=limit, cursor=cursor, with_nested_markets=True
            )
        )
        rows, more = page["events"], page.get("cursor") or None
    return [listing for row in rows if (listing := _listing(item, row))][:limit], more


def discover(
    sport, league=None, *, limit=10, venue=None, offset=0, series_limit=12, series=None, cursor=None, catalog_only=False
):
    """Fetch one bounded batch. Continue at next_offset for large sports."""
    key = ALIASES.get(sport, sport)
    module = _module(key)
    if (
        module not in MODULES
        or venue not in (*VENUES, None)
        or not 1 <= limit <= 100
        or not 1 <= series_limit <= 32
        or offset < 0
    ):
        raise ValueError("Invalid sport, venue or bounds")
    if cursor and (not series or not venue or catalog_only or offset or len(cursor) > 2048):
        raise ValueError("Use a venue and series when paging events")
    if key != module:
        if league and ALIASES.get(league, league) != key:
            raise ValueError("Conflicting league")
        league = key
    if league:
        league = ALIASES.get(league, league)
        _competition(module, league)
    errors = {}
    groups = []
    for name in [venue] if venue else VENUES:
        try:
            items = [
                x
                for x in catalog(name)
                if x["module"] == module
                and (not league or x["league"] == league)
                and (not series or x["code"] == series)
            ]
            groups.append(
                sorted(
                    items,
                    key=lambda x: (
                        x["code"] not in KALSHI_KEYS and x["code"] not in {"cricbbl", "dota2", "vbcl"},
                        x["code"],
                    ),
                )
            )
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            errors[name] = str(exc)
    # Interleave venues so large catalogs do not starve either source.
    items = [group[i] for i in range(max(map(len, groups), default=0)) for group in groups if i < len(group)]
    if catalog_only:
        return dict(status=not errors or bool(items), series=items, errors=errors)
    batch = items[offset : offset + series_limit]
    listings = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [(x, pool.submit(_page, x, limit, cursor)) for x in batch]
        for item, job in jobs:
            try:
                events, item["next_cursor"] = job.result()
                for event in events:
                    listings[event["url"]] = event
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
                errors[item["code"]] = str(exc)
    end = offset + len(batch)
    return dict(
        status=not errors or bool(listings),
        coverage=(
            "partial"
            if errors and listings
            else "error"
            if errors
            else "no_series"
            if not items
            else "listings"
            if listings
            else "no_open_contracts_in_batch"
        ),
        data=list(listings.values()),
        series=batch,
        errors=errors,
        next_offset=end if end < len(items) else None,
        checked_at=datetime.now(timezone.utc).isoformat(),
    )


def _context(item, event, listing, now, *, capture=None):
    """Only bind scheduled events that carry stable entrant IDs and an explicit start."""
    venue = item["venue"]
    module = item["module"]
    individual = MODULES[module] in INDIVIDUAL
    entrants = []
    if venue == "polymarket":
        start = event["startTime"]
        if event.get("live") or event.get("ended"):
            raise ValueError("Event already underway or ended")
        ordering = event["sport"].get("ordering")
        if not individual and (ordering not in ("home", "away") or len(event["teams"]) != 2):
            raise ValueError("No authoritative team alignment")
        for i, team in enumerate(event["teams"]):
            if team.get("league") and team["league"] != item["code"]:
                raise ValueError("Conflicting participant league")
            person = {"id": team["id"], "name": team["name"]}
            side = ordering if not i else ("away" if ordering == "home" else "home")
            entrants.append(person if individual else {"team": person, "home_away": side})
        # A venue game and a venue listing use distinct ID spaces.
        provider_id = f"game:{item['code']}:{event['gameId']}" if event.get("gameId") else f"event:{event['id']}"
        contracts = {m["slug"]: m["id"] for m in listing["markets"]}
    else:
        ticker = event["event_ticker"]
        reply = _request("/milestones", params={"limit": 20, "related_event_ticker": ticker}, ttl=60)
        if reply.get("error") or reply.get("cursor"):
            raise ValueError("Incomplete milestone lookup")
        milestones = [m for m in reply.get("milestones", []) if m["details"].get("main_game_event_ticker") == ticker]
        if len(milestones) != 1 or milestones[0]["details"].get("status") not in {"not_started", "scheduled"}:
            raise ValueError("No unique scheduled game milestone")
        milestone = milestones[0]
        provider_id = milestone["id"]
        start = milestone["start_date"]
        details = milestone["details"]
        contracts = {}
        allowed = {m["id"] for m in listing["markets"]}
        for role in ("home", "away", "tie"):
            entrant = (
                details.get(role + "_team_id") or details.get(role + "_competitor_id") or details.get(role + "_id")
            )
            if role == "tie" and not entrant:
                continue
            matches = [
                m
                for m in event["markets"]
                if m["ticker"] in allowed and entrant and entrant in (m.get("custom_strike") or {}).values()
            ]
            if len(matches) != 1:
                raise ValueError("Missing or ambiguous participant contract")
            market = matches[0]
            contracts["draw" if role == "tie" else role] = market["ticker"]
            if role != "tie":
                person = {"id": entrant, "name": market["yes_sub_title"]}
                entrants.append(person if individual else {"team": person, "home_away": role})
        if set(contracts.values()) != allowed:
            raise ValueError("Unmatched venue contracts")
    if _timestamp(start) <= now:
        raise ValueError("Start is in the past")
    namespace = "sports-skills/" + venue
    source = dict(
        venue=venue,
        sport=module,
        provider_event_id=provider_id,
        provider_namespace=namespace,
        event_id=listing["event_id"],
        contracts=contracts,
        url=listing["url"],
    )
    if venue == "polymarket":
        source["event_slug"] = event["slug"]
    data = dict(sport=module, league=item["league"], event_id=provider_id, start_time=start, source_market=source)
    if not individual:
        for entrant in entrants:
            data[entrant["home_away"] + "_team"] = entrant["team"]["name"]
    board = dict(
        league=item["league"],
        provider_namespace=namespace,
        events=[dict(id=provider_id, status="not_started", start_time=start, competitors=entrants)],
    )
    comparison = dict(status=True, data=data)
    result = market_event(comparison, board, observed_at=now.isoformat())
    if capture is not None:
        capture.update(
            comparison=comparison,
            scoreboard=board,
            observed_at=now.isoformat(),
            entrant_ids=[row.get("team", row)["id"] for row in entrants],
        )
    return result


def resolve(url, *, capture=None):
    """Resolve venue identity first. Never fetch the pasted URL or infer an ESPN ID."""
    venue, code, slug, selected = _parse(url)
    if venue == "polymarket":
        rows = _rows(_gamma_request("/events", params={"slug": slug}, ttl=60))
        matches = [e for e in rows if e.get("slug") == slug]
        if len(matches) != 1:
            raise ValueError("No unique event for this slug")
        event = matches[0]
        meta = event.get("sport") or {}
        item = _classify(venue, meta)
        if not item or (code and item["code"] != code):
            raise ValueError("Unknown or conflicting Polymarket competition")
    else:
        reply = _data(kalshi.get_event(event_ticker=slug, with_nested_markets=True))
        event = reply["event"]
        if event.get("event_ticker") != slug or event.get("series_ticker") != code or event.get("category") != "Sports":
            raise ValueError("Conflicting Kalshi event or series")
        item = next((x for x in catalog(venue) if x["code"] == code), None)
        if not item:
            raise ValueError("No supported sport for this series")
        event = {**event, "markets": event.get("markets") or reply["markets"]}
    listing = _listing(item, event, selected)
    if not listing:
        raise ValueError("No active contract for this link")
    now = datetime.now(timezone.utc)
    result = dict(status=True, data=listing, checked_at=now.isoformat())
    try:
        result["context"] = _context(item, event, listing, now, capture=capture)
    except (KeyError, TypeError, ValueError, AttributeError, OSError) as exc:
        result["context"] = None
        result["context_error"] = f"Unverified scheduled event: {exc}"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("resolve").add_argument("url")
    search = commands.add_parser("discover")
    search.add_argument("sport")
    search.add_argument("--league")
    search.add_argument("--catalog-only", action="store_true")
    search.add_argument("--series")
    search.add_argument("--cursor")
    search.add_argument("--venue", choices=VENUES)
    search.add_argument("--limit", type=int, default=10, help="Maximum events per series")
    search.add_argument("--offset", type=int, default=0)
    search.add_argument("--series-limit", type=int, default=12)
    args = vars(parser.parse_args())
    try:
        output = (resolve if args.pop("command") == "resolve" else discover)(**args)
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        output = {"status": False, "message": str(exc)}
    print(json.dumps(output, indent=2, allow_nan=False))
    raise SystemExit(0 if output["status"] else 1)
