"""Read-only live score capture. Never use a listing price as a sporting fact."""

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from scripts import extra_boards
from scripts.live_facts import ObservationTimeError, instant, live_event
from scripts.market_event import _competition, _participants, _text
from scripts.market_live import INDIVIDUAL, _rows, catalog
from scripts.repair_cases import competitions

from sports_skills import _ncaa, kalshi
from sports_skills._espn_base import _http_fetch
from sports_skills.kalshi._connector import _request
from sports_skills.mlb import _stats as mlb
from sports_skills.nba import _stats as nba
from sports_skills.nhl import _stats as nhl
from sports_skills.polymarket._connector import _gamma_request

EASTERN = ZoneInfo("America/New_York")
SIDES = ("home", "away")
CRICKET = {
    "cricbbl": "bbl",
    "abb": "bbl",
    "cricpsl": "psl",
    "cricsa20": "sat",
    "crict20blast": "ntb",
    "cricilt20": "ilt",
    "crict20lpl": "lpl",
    "cricwbbl": "wbb",
    "crichundred": "hnd",
    "criccpl": "cpl",
    "crwpl20": "wpl",
    "odi": "odis",
    "test": "tests",
    "t20": "t20s",
    "sasa": "sat",
}


class MissingGameIdentity(ValueError):
    """A listing carries no provider game ID, so it cannot be bound to a game."""


def game_identity(g, label=None):
    """Read the provider game ID; never substitute the listing ID or guess one."""
    value = g.get("gameId")
    if value is None or value == "":
        raise MissingGameIdentity("No provider game ID for " + (label or "listing " + str(g.get("id"))))
    return _text(value)


def now():
    return datetime.now(timezone.utc).isoformat()


def team(side, key, name, score):
    return dict(home_away=side, team=dict(id=_text(key), name=_text(name)), score=_text(score))


def capture(provider, code, league, key, start, stage, rows, received, updated=None):
    namespace = "sports-skills/" + provider
    event = dict(id=_text(key), start_time=_text(start), status="live", status_detail=_text(stage), competitors=rows)
    target = dict(
        provider_namespace=namespace,
        sport=code,
        league=league,
        event_id=event["id"],
        entrant_ids=[p["provider_id"] for p in _participants(rows)],
    )
    board = dict(provider_namespace=namespace, league=league, events=[event])
    source = dict(target=target, scoreboard=board, observed_at=updated or received, as_of=received)
    live_event(**source)
    return dict(source=source, observed={})


def ncaa_game(code, g, received):
    if g["status"] != "live":
        raise ValueError("Not live")
    start = datetime.strptime(g["start_date"] + " " + g["start_time"], "%m-%d-%Y %I:%M%p ET").replace(tzinfo=EASTERN)
    rows = [team(s, g[s + "_seo"], g[s + "_team"], g[s + "_score"]) for s in SIDES]
    return capture("ncaa", code, code, g["game_id"], start.isoformat(), g["period"], rows, received)


def ncaa_board(code):
    day = datetime.now(EASTERN).date().isoformat()
    if code == "cbb":
        return _ncaa.fetch_scoreboard("basketball-men", "d1", date=day)["games"]
    schedule = _ncaa.fetch_schedule("football", "fbs")
    weeks = [w["week"] for w in schedule["schedule"] if w["start_date"] <= day <= w["end_date"]]
    return [
        game
        for week in weeks
        for game in _ncaa.fetch_scoreboard("football", "fbs", year=schedule["season"], week=week)["games"]
    ]


def daily_scoreboard(league_id: str, day: str) -> dict:
    """League-specific public scoreboard, independent of the liveData CDN."""
    if league_id not in {"00", "20"}:
        raise ValueError("Unexpected basketball league")
    board = nba._request("scoreboardv3", {"LeagueID": league_id, "GameDate": day}, ttl=30, timeout=8)["scoreboard"]
    if board["leagueId"] != league_id or board["gameDate"] != day or not isinstance(board["games"], list):
        raise ValueError("Wrong basketball league or day")
    # A game without an ID is rejected on its own in pro_game; it must not drop the board.
    if any(
        game.get("gameId") not in (None, "") and not str(game["gameId"]).startswith(league_id)
        for game in board["games"]
    ):
        raise ValueError("Mismatched basketball game ID")
    return board


def pro_board(code):
    day = datetime.now(EASTERN).date().isoformat()
    if code in ("nba", "gleague"):
        board = daily_scoreboard("00" if code == "nba" else "20", day)
        return [g for g in board["games"] if g["gameStatus"] == 2]
    if code == "nhl":
        return [
            g
            for g in nhl._request(f"{nhl._API_BASE}/score/{day}", ttl=30)["games"]
            if g["gameState"] in ("LIVE", "CRIT")
        ]
    raw = mlb._request("schedule", dict(sportId=1, date=day, hydrate="linescore"), ttl=30)
    return [g for d in raw["dates"] for g in d["games"] if g["status"]["detailedState"] == "In Progress"]


def pro_game(code, g, received):
    if code == "mlb":
        if g["status"]["detailedState"] != "In Progress" or g["status"].get("startTimeTBD"):
            raise ValueError("Not live")
        stage = g["linescore"]["inningState"] + " " + g["linescore"]["currentInningOrdinal"]
        rows = [team(s, t["team"]["id"], t["team"]["name"], t["score"]) for s, t in g["teams"].items() if s in SIDES]
        return capture("mlb-stats", code, code, g["gamePk"], g["gameDate"], stage, rows, received)
    if code == "nhl":
        if g["gameState"] not in ("LIVE", "CRIT"):
            raise ValueError("Not live")
        stage = f"P{_text(g['periodDescriptor']['number'])} {g['clock']['timeRemaining']}"
        rows = [team(s, t["id"], t["abbrev"], t["score"]) for s in SIDES for t in [g[s + "Team"]]]
        return capture("nhl-stats", code, code, g["id"], g["startTimeUTC"], stage, rows, received)
    if g["gameStatus"] != 2:
        raise ValueError("Not live")
    game_id = game_identity(g, code + " game")
    rows = [
        team(s, t["teamId"], t["teamCity"] + " " + t["teamName"], t["score"]) for s in SIDES for t in [g[s + "Team"]]
    ]
    return capture(code + "-stats", code, code, game_id, g["gameTimeUTC"], g["gameStatusText"].strip(), rows, received)


def league_key(item):
    return CRICKET.get(item["league"], item["league"]) if item["module"] == "cricket" else item["league"]


def tennis_set(pair, *, current=False):
    match = re.fullmatch(r"([0-9]+)-([0-9]+)(?:\(([0-9]{1,3})-([0-9]{1,3})\))?", pair)
    if not match:
        raise ValueError("Unsupported set score")
    left, right, a, b = match.groups()
    if a is not None:
        if current and (left, right) == ("6", "6"):
            # During a live breaker the games stay level until someone wins by two.
            if max(int(a), int(b)) >= 7 and abs(int(a) - int(b)) >= 2:
                raise ValueError("Completed tiebreak on a tied set")
            return left, right
        if (left, right) == ("6", "7"):
            a, b = b, a
        elif (left, right) != ("7", "6"):
            raise ValueError(f"Unexpected tiebreak set: {pair}")
        if int(a) != max(7, int(b) + 2):
            raise ValueError("Conflicting tiebreak points")
    return left, right


def refresh_listing(item, game):
    event_id = _text(game["id"])
    if not re.fullmatch("[0-9]{1,20}", event_id):
        raise ValueError("Invalid listing ID")
    detail = _gamma_request("/events/" + event_id, ttl=10)
    game_identity(detail)
    if any(game[k] != detail[k] for k in ("id", "gameId", "startTime")) or [
        (t["id"], t["ordering"]) for t in game["teams"]
    ] != [(t["id"], t["ordering"]) for t in detail["teams"]]:
        raise ValueError("Conflicting detail identity")
    if instant(detail["updatedAt"]) <= instant(game["updatedAt"]):
        raise ValueError("No newer observation")
    case = gamma_game(item, detail, now())
    case.setdefault("recovery", {})["replaced_timestamp"] = game["updatedAt"]
    return case


def gamma_game(item, g, received):
    code = item["module"]
    league = league_key(item)
    sport, _ = _competition(code, league)
    game_id = game_identity(g)
    if (
        g["live"] is not True
        or g["ended"] is not False
        or g["sport"]["sport"] != item["code"]
        or str(g["sport"]["series"]) != item["series"]
    ):
        raise ValueError("Wrong series or phase")
    if instant(received) - instant(g["startTime"]) > timedelta(hours=24):
        raise ValueError("Old listing")
    period = _text(g["period"])
    stage = period + (" " + _text(g["elapsed"]) if g.get("elapsed") else "")
    left, right = g["teams"]
    if [left["ordering"], right["ordering"]] not in (["home", "away"], ["away", "home"]) or left["ordering"] != g[
        "sport"
    ]["ordering"]:
        raise ValueError("Ambiguous ordering")
    score = _text(g.get("score")) if sport != "mixed-martial-arts" else None
    if sport == "tennis":
        pairs = score.split(", ")
        sets = [tennis_set(pair, current=i == len(pairs) - 1) for i, pair in enumerate(pairs)]
        scores = [" ".join(side) for side in zip(*sets)]
        stage += " games by set"
    elif sport == "esports":
        match = re.fullmatch(r"\d+-\d+(?:,(?:missing|\d+-\d+))*\|(\d+)-(\d+)\|Bo(\d+)", score)
        if not match:
            raise ValueError("Unclear series score")
        scores = match.group(1, 2)
        stage += " series, best of " + match[3]
    elif sport == "mixed-martial-arts":
        scores = [None, None]
    elif sport in INDIVIDUAL:
        raise ValueError("Full field required")
    else:
        scores = score.split("-")
    rows = []
    left_score, right_score = scores
    for t, value in ((left, left_score), (right, right_score)):
        if t["league"] not in (item["code"], {"cs2": "csgo", "val": "valorant"}.get(item["code"], item["code"])):
            raise ValueError("Wrong entrant league")
        rows.append(
            dict(id=t["id"], name=t["name"], score=value)
            if sport in INDIVIDUAL
            else team(t["ordering"], t["id"], t["name"], value)
        )
    key = "game:" + item["code"] + ":" + game_id
    case = capture("polymarket", code, league, key, g["startTime"], stage, rows, received, _text(g["updatedAt"]))
    if sport == "tennis" and "(" in score:
        case["recovery"] = {"raw_score": score}
    return case


def cricket_game(m, reply, received):
    live = reply["live_data"]
    d = live["details"]
    result = d["cricket_result"]
    board = result["scoreboard"]
    if (
        live["milestone_id"] != m["id"]
        or live["type"] != "cricket_match"
        or d["status"] != "live"
        or d["side_orientation"] != "milestone"
        or d.get("winner")
        or not result["status_text"].startswith("Match in Progress")
    ):
        raise ValueError("Inconsistent cricket milestone")
    batting = d["batting"]
    if (
        batting not in SIDES
        or board["Current Batting Team"] != board[batting]
        or int(board["Current Innings Runs"]) != d[batting + "_score"]
    ):
        raise ValueError("Conflicting innings")
    if str(d["current_inning"]) != board["Current Innings"]:
        raise ValueError("Conflicting innings number")
    rows = [
        team(s, m["details"][s + "_team_id"], board[s], _text(d[s + "_score"]) + "/" + _text(d[s + "_wickets"]))
        for s in SIDES
    ]
    stage = f"Innings {d['current_inning']}, {board[batting]} batting, {d[batting + '_overs']} overs"
    return capture("kalshi", "cricket", m["details"]["league"], m["id"], m["start_date"], stage, rows, received)


def gamma_rows():
    for offset in range(0, 1000, 100):
        page = _rows(
            _gamma_request(
                "/events",
                params={
                    "tag_slug": "sports",
                    "active": "true",
                    "closed": "false",
                    "live": "true",
                    "order": "updatedAt",
                    "ascending": "false",
                    "limit": 100,
                    "offset": offset,
                },
                ttl=10,
            )
        )
        yield from page
        if len(page) < 100:
            return
    raise ValueError("Incomplete live listing pagination")


def soccer_game(m, reply, received, item, event):
    live = reply["live_data"]
    d = live["details"]
    details = m["details"]
    if (
        live["milestone_id"] != m["id"]
        or live["type"] != m["type"]
        or d["status"] != "live"
        or d["match_status"] != "Playing"
        or d.get("show_penalties")
        or event["event_ticker"] != details["main_game_event_ticker"]
        or event["series_ticker"] != item["code"]
    ):
        raise ValueError("Conflicting soccer match")
    rows = []
    for side in SIDES:
        identity = details[side + "_team_id"]
        (name,) = [
            r["yes_sub_title"]
            for r in event["markets"]
            if (r.get("custom_strike") or {}).get("soccer_team") == identity
        ]
        rows.append(team(side, identity, name, d[side + "_same_game_score"]))
    return capture(
        "kalshi",
        "football",
        item["league"],
        m["id"],
        m["start_date"],
        d["status_text"],
        rows,
        received,
        _text(d["last_frame_ts"]),
    )


def milestone_game(m, item):
    if not re.fullmatch("[a-f0-9-]{36}", _text(m["id"])):
        raise ValueError("Invalid milestone identity")
    kind = m["type"]
    if kind not in ("soccer_tournament_multi_leg", "cricket_match"):
        raise ValueError("Unknown live milestone")
    reply = _request(f"/live_data/{kind}/milestone/" + m["id"], ttl=10)
    received = now()
    if kind == "cricket_match":
        return cricket_game(m, reply, received)
    ticker = m["details"]["main_game_event_ticker"]
    if not re.fullmatch("[A-Z0-9-]+", ticker):
        raise ValueError("Invalid event ticker")
    event = kalshi.get_event(event_ticker=ticker, with_nested_markets=True)["data"]["event"]
    return soccer_game(m, reply, received, item, event)


def milestones():
    start = (datetime.now(timezone.utc) - timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = dict(category="Sports", minimum_start_date=start, limit=500)
    for _ in range(6):
        reply = _request("/milestones", params=params, ttl=15)
        for m in reply["milestones"]:
            if instant(m["start_date"]) > datetime.now(timezone.utc):
                return
            if (
                m["type"] == "cricket_match"
                and m["details"].get("status", "").startswith("Match in Progress")
                or m["type"] == "soccer_tournament_multi_leg"
                and m["details"].get("status") == "live"
            ):
                yield m
        if not reply.get("cursor"):
            return
        params["cursor"] = reply["cursor"]
    raise ValueError("Incomplete milestone pagination")


def openf1(resource, query):
    data, error = _http_fetch(f"https://api.openf1.org/v1/{resource}?{query}", max_retries=0, timeout=12)
    if error:
        raise ValueError(f"OpenF1 returned {error.get('status_code')}")
    return _rows(json.loads(data))


def race_case(session, drivers, positions, received):
    key = _text(session["session_key"])
    if not instant(session["date_start"]) <= instant(received) < instant(session["date_end"]):
        raise ValueError("Outside session")
    latest = {}
    for row in positions:
        if _text(row["session_key"]) != key:
            raise ValueError("Wrong session")
        number = row["driver_number"]
        stamp = instant(row["date"])
        if stamp < instant(session["date_start"]) or stamp > instant(received):
            raise ValueError("Invalid position timestamp")
        if number not in latest or stamp > instant(latest[number]["date"]):
            latest[number] = row
        elif stamp == instant(latest[number]["date"]) and row["position"] != latest[number]["position"]:
            raise ValueError("Conflicting position")
    if {r["position"] for r in latest.values()} != set(range(1, len(drivers) + 1)) or len(latest) != len(drivers):
        raise ValueError("Incomplete running order")
    rows = []
    for driver in drivers:
        if _text(driver["session_key"]) != key:
            raise ValueError("Wrong driver session")
        number = driver["driver_number"]
        rows.append(dict(id=key + "-" + _text(number), name=driver["full_name"], position=latest[number]["position"]))
    return capture(
        "openf1",
        "f1",
        "f1",
        key,
        session["date_start"],
        session["session_name"],
        rows,
        received,
        max(latest.values(), key=lambda r: instant(r["date"]))["date"],
    )


def race():
    (session,) = openf1("sessions", "session_key=latest")
    if instant(session["date_start"]) <= instant(now()) < instant(session["date_end"]):
        query = "session_key=" + str(int(session["session_key"]))
        return race_case(session, openf1("drivers", query), openf1("position", query), now())
    return None


def supplied_case(source):
    """Additional trusted provider snapshots use the same identity checks as replay."""
    target = source["target"]
    if target["provider_namespace"] in {"sports-skills/fixture", "sports-skills/espn"}:
        raise ValueError("Expected a non-ESPN provider capture")
    live_event(**source)
    source = dict(source, as_of=now())
    live_event(**source)
    return dict(source=source, observed={})


def supplemental(register, verify, issues):
    def check(provider, module, league, fetch):
        entry = register(module, league, provider)
        try:
            events = list(fetch())
            entry["live_candidates"] = len(events)
            for event in events:
                verify(provider, module, league, capture, provider, module, league, *event, now())
        except Exception as exc:
            issues.append(dict(provider=provider, league=league, reason=str(exc)[:120]))

    for code in extra_boards.TOURS:
        check("bbc", "golf", code, lambda code=code: extra_boards.golf(code))
    check("bbc", "cricket", "cch", extra_boards.county)
    for code in extra_boards.LEAGUES:
        check("nevobo", "volleyball", code, lambda code=code: extra_boards.nevobo(code))
    for code, league, provider, fetch in (
        ("cricket", "msl", "cricsheet", extra_boards.archive),
        ("xctf", "ncaa-xc", "ncaa", extra_boards.ncaa_window),
    ):
        entry = register(code, league, provider)
        entry["scope"] = "archive_only" if league == "msl" else "coverage_window_only"
        try:
            entry["evidence"] = fetch()
        except Exception as exc:
            issues.append(dict(provider=provider, league=league, reason=str(exc)[:120]))


def sweep(sources=()):
    coverage = {}

    def register(code, league, provider=None):
        sport, key = _competition(code, league)
        entry = coverage.setdefault((sport, key), dict(sport=sport, league=key, providers=[], verified=0))
        if provider and provider not in entry["providers"]:
            entry["providers"].append(provider)
        return entry

    for code, league in competitions():
        register(code, league)["registered"] = True
    issues = []
    accepted = {}
    conflicts = set()

    def verify(provider, code, league, adapter, *args):
        register(code, league, provider)
        try:
            case = adapter(*args)
            target = case["source"]["target"]
            key = (provider, target["event_id"])
            if key in conflicts:
                return
            if key in accepted:
                old = accepted[key]["source"]
                if old["scoreboard"] != case["source"]["scoreboard"]:
                    del accepted[key]
                    conflicts.add(key)
                    raise ValueError("Conflicting duplicate event")
                return
            accepted[key] = case
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            issues.append(dict(provider=provider, league=league, reason=str(exc)[:120]))

    def gamma():
        items = {item["code"]: item for item in catalog("polymarket")}
        for item in items.values():
            if item["module"] not in ("golf", "f1", "xctf"):
                register(item["module"], league_key(item), "polymarket")
        refreshes = 0

        def listing(item, game, received):
            nonlocal refreshes
            try:
                return gamma_game(item, game, received)
            except ObservationTimeError:
                if (
                    instant(game["updatedAt"]) >= instant(received)
                    or refreshes >= 4
                    or not register(item["module"], league_key(item)).get("registered")
                ):
                    raise
                refreshes += 1
                try:
                    return refresh_listing(item, game)
                except Exception as failure:
                    raise ValueError(f"Stale listing, refresh failed: {str(failure)[:80]}") from failure

        for game in gamma_rows():
            meta = game.get("sport") or {}
            item = items.get(meta.get("sport"))
            if item:
                if item["module"] in ("golf", "f1", "xctf"):
                    issues.append(dict(provider="polymarket", league=item["league"], reason="Full field required"))
                    continue
                verify("polymarket", item["module"], league_key(item), listing, item, game, now())

    def kalshi_scores():
        leagues = {i["code"]: i for i in catalog("kalshi") if i["module"] == "football"}
        for item in leagues.values():
            register("football", item["league"], "kalshi")
        for m in milestones():
            if m["type"] == "cricket_match":
                verify("kalshi", "cricket", _text(m["details"]["league"]), milestone_game, m, None)
            else:
                series = m["details"].get("main_game_event_ticker", "").split("-")[0]
                if series in leagues:
                    item = leagues[series]
                    verify("kalshi", "football", item["league"], milestone_game, m, item)

    def domestic(code):
        college = code in ("cbb", "cfb")
        provider = (
            "ncaa"
            if college
            else {"gleague": "gleague-stats", "mlb": "mlb-stats", "nhl": "nhl-stats", "nba": "nba-stats"}[code]
        )
        register(code, code, provider)
        games = ncaa_board(code) if college else pro_board(code)
        received = now()
        for game in games:
            if not college or game["status"] == "live":
                verify(provider, code, code, ncaa_game if college else pro_game, code, game, received)

    for feed in ("polymarket", "kalshi", "cbb", "cfb", "mlb", "nhl", "nba", "gleague", "openf1"):
        try:
            if feed == "polymarket":
                gamma()
            elif feed == "openf1":
                register("f1", "f1", "openf1")
                case = race()
                if case:
                    accepted[feed, case["source"]["target"]["event_id"]] = case
            elif feed == "kalshi":
                kalshi_scores()
            else:
                domestic(feed)
        except Exception as exc:
            # Isolate a provider outage without declaring its competitions verified.
            issues.append(dict(feed=feed, reason=str(exc)[:120]))
    supplemental(register, verify, issues)
    for source in sources:
        target = source["target"]
        name = target["provider_namespace"].removeprefix("sports-skills/")
        verify(name, target["sport"], target["league"], supplied_case, source)
    for case in accepted.values():
        target = case["source"]["target"]
        register(target["sport"], target["league"])["verified"] += 1
    for row in coverage.values():
        row["status"] = (
            "observed"
            if row["verified"]
            else row.get("scope", "no_verified_observation")
            if row["providers"]
            else "capture_required"
        )
    return dict(checked_at=now(), coverage=list(coverage.values()), issues=issues, cases=list(accepted.values()))


if __name__ == "__main__":
    supplied = json.load(sys.stdin) if sys.argv[1:] == ["--sources"] else []
    print(json.dumps(sweep(supplied), allow_nan=False))
