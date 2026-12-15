"""Public scoreboard adapters for the supplemental competition registry."""

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from scripts.market_event import _text

from sports_skills._espn_base import _http_fetch
from sports_skills.cricket import _cricsheet
from sports_skills.volleyball import LEAGUES, _nevobo, _poule_path

TOURS = {"pga": "uspga-tour", "eur": "european-tour", "lpga": "lpga-tour"}


def page(url):
    raw, err = _http_fetch(url, timeout=12, max_retries=0)
    if err:
        raise ValueError(f"Scoreboard unavailable ({err.get('status_code')})")
    return raw.decode()


def bbc(path, kind):
    html = page("https://www.bbc.com/sport/" + path)
    encoded = json.JSONDecoder().raw_decode(html.split("window.__INITIAL_DATA__=", 1)[1])[0]
    (result,) = [v["data"] for k, v in json.loads(encoded)["data"].items() if k.startswith(kind + "?")]
    return result


def golf(code):
    tour = TOURS[code]
    board = bbc(f"golf/{tour}/leaderboard", "golf-leaderboard")["leaderboard"]
    if board["tournament"]["urn"] != "urn:bbc:sportsdata:golf:tournament:" + tour:
        raise ValueError("Unexpected tour")
    if board["status"] not in ("InPlay", "Live"):
        return []
    if board["type"] != "strokeplay":
        raise ValueError("Unsupported tournament format")
    rows = []
    for player in board["participants"]:
        value = player.get("totalScore", {}).get("value")
        if value not in (None, "-", "CUT", "WD", "DQ"):
            rows.append(dict(id=player["id"], name=player["name"]["fullName"], score=value))
    return [(board["id"], board["startDateTime"], "Round " + _text(board["currentRound"]), rows)]


def county():
    data = bbc("cricket/scores-fixtures", "sport-data-scores-fixtures")
    for group in data["eventGroups"]:
        for section in group["secondaryGroups"]:
            for event in section["events"]:
                title = event["tournament"]["name"].casefold()
                if "county championship" not in title or event["status"] != "InPlay":
                    continue
                rows = []
                for side in ("home", "away"):
                    t = event["participants"][side + "Team"]
                    if t["alignment"] != side:
                        raise ValueError("Conflicting team alignment")
                    innings = t["innings"] or []
                    # An unplayed innings is not a zero. Keep each innings separate.
                    scores = [_text(i["runs"]) + "/" + _text(i["wickets"]) for i in innings]
                    rows.append(
                        dict(
                            home_away=side,
                            team=dict(id=t["id"], name=t["name"]),
                            score=" & ".join(scores) or "yet to bat",
                        )
                    )
                yield event["id"], event["startDateTime"], event["tournament"]["name"], rows


def nevobo(code):
    path = _poule_path(LEAGUES[code])
    day = datetime.now(ZoneInfo("Europe/Amsterdam")).date().isoformat()
    poule = "/competitie/poules/" + path
    data = _nevobo._hydra_request(
        "/competitie/wedstrijden", {"poule": poule, "datum[after]": day, "datum[before]": day}
    )
    games = data["hydra:member"]
    if len(games) != data["hydra:totalItems"]:
        raise ValueError("Incomplete competition day")
    for game in games:
        if game["poule"] != poule or not game["tijdstip"].startswith(day):
            raise ValueError("Wrong competition or date")
        status = game["status"]["waarde"].lower()
        if status in ("gepland", "gespeeld", "afgelast", "vervallen", "uitgesteld"):
            continue
        if status not in ("bezig", "live", "in_spel", "gestart"):
            raise ValueError("Unrecognized volleyball phase")
        last = game["setstanden"][-1]
        rows = []
        home, away = game["teams"]
        for ref, side, key in ((home, "home", "puntenA"), (away, "away", "puntenB")):
            if not re.fullmatch(r"/competitie/pouleindelingen/" + re.escape(path) + r"/[a-z0-9-]+", ref):
                raise ValueError("Wrong team pool")
            data = _nevobo._hydra_request(ref)
            if data["@id"] != ref or data["poule"] != poule:
                raise ValueError("Conflicting pool entry")
            rows.append(
                dict(team=dict(id=data["team"], name=data["omschrijving"]), home_away=side, score=_text(last[key]))
            )
        yield game["uuid"], game["tijdstip"], "Set " + _text(last["set"]) + " points", rows


def archive():
    result = _cricsheet.get_matches({"params": {"competition": "msl"}})
    return dict(
        last_match=result["matches"][0]["date"], count=len(result["matches"]), attribution=result["attribution"]
    )


def ncaa_window():
    html = page("https://www.ncaa.com/sports/cross-country-men/d1")
    paths = re.findall(r'href="(/live-updates/cross-country-(?:women|men)/d1/[0-9]{4}-[a-z0-9-]+)"', html)
    if not paths:
        raise ValueError("No NCAA cross-country coverage link")
    article = page("https://www.ncaa.com" + paths[0])
    start, end = re.search(r'"coverageStartTime":"([^"]+)","coverageEndTime":"([^"]+)"', article).groups()
    return dict(start=start, end=end, url="https://www.ncaa.com" + paths[0])
