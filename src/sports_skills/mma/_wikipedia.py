"""Wikipedia for UFC rankings, and the fallback for events and fight-card results (MediaWiki API).

ESPN's UFC rankings stopped in 2021, so rankings come only from here. Events
and cards are used only when ESPN fails or has no answer. Wikipedia's event pages list each
bout in a structured ``{{MMAevent bout}}`` template — weight class, winner,
loser, method, round and time — but carry no fight statistics. Content is
CC BY-SA 4.0; results say so.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from datetime import date
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from sports_skills._espn_base import RateLimiter, _cache_get, _cache_set, _http_fetch

_API = "https://en.wikipedia.org/w/api.php"


def _user_agent() -> str:
    """Wikimedia's robot policy asks for a client name, version and contact URL."""
    try:
        release = version("sports-skills")
    except PackageNotFoundError:
        release = "dev"
    return f"sports-skills/{release} (https://github.com/machina-sports/sports-skills)"


_HEADERS = {"User-Agent": _user_agent()}
_rate_limiter = RateLimiter(max_tokens=2, refill_rate=1.0)
_TTL = 3600
LICENSE = "Wikipedia contributors, CC BY-SA 4.0"
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


class WikipediaError(Exception):
    pass


def _wikitext(title: str) -> tuple[str, str]:
    """Return (resolved title, wikitext) for a page, following redirects."""
    query = {"action": "parse", "page": title, "prop": "wikitext", "format": "json",
             "formatversion": 2, "redirects": 1}
    url = f"{_API}?{urllib.parse.urlencode(query)}"
    cached = _cache_get(f"wiki:{url}")
    if cached is not None:
        return cached
    raw, err = _http_fetch(url, headers=_HEADERS, rate_limiter=_rate_limiter)
    if err:
        raise WikipediaError(f"Wikipedia request failed: {err.get('message', 'unknown error')}")
    data = json.loads(raw.decode("utf-8"))
    if "error" in data:
        raise WikipediaError(f"Wikipedia has no page {title!r}.")
    result = (data["parse"]["title"], data["parse"]["wikitext"])
    _cache_set(f"wiki:{url}", result, ttl=_TTL)
    return result


def _plain(text: str) -> str:
    """Strip links, refs, templates and markup from one wikitext cell."""
    text = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"'{2,}|<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _dts(cell: str) -> str | None:
    match = re.search(r"\{\{dts\|(\d{4})\|(\w+)\|(\d{1,2})", cell, re.I)
    if not match:
        return None
    month = _MONTHS.get(match.group(2)[:3].lower())
    return date(int(match.group(1)), month, int(match.group(3))).isoformat() if month else None


def events(year: int) -> list[dict[str, Any]]:
    """UFC events in a calendar year from 'List of UFC events' (dates are local event dates)."""
    _, text = _wikitext("List of UFC events")
    rows = []
    for block in re.split(r"\n\|-", text):
        link = re.search(r"\n\|\s*\[\[([^|\]]+)(?:\|([^\]]+))?\]\]", block)
        when = _dts(block)
        if not link or not when or not when.startswith(str(year)):
            continue
        rows.append({"event_id": None, "event": (link.group(2) or link.group(1)).strip(),
                     "wiki_title": link.group(1).strip(), "date": when})
    rows.sort(key=lambda r: r["date"])
    return rows


def _template_fields(body: str) -> list[str]:
    """Split a template body on top-level pipes (ignoring pipes inside links and templates)."""
    fields, depth, current = [], 0, ""
    i = 0
    while i < len(body):
        pair = body[i:i + 2]
        if pair in ("[[", "{{"):
            depth += 1
            current += pair
            i += 2
            continue
        if pair in ("]]", "}}"):
            depth -= 1
            current += pair
            i += 2
            continue
        if body[i] == "|" and depth == 0:
            fields.append(current)
            current = ""
        else:
            current += body[i]
        i += 1
    fields.append(current)
    return fields


def fight_card(title: str) -> dict[str, Any]:
    """Results for one event page: card segment, weight class, winner, loser, method, round, time."""
    resolved, text = _wikitext(title)
    bouts, card = [], None
    for match in re.finditer(r"\{\{MMAevent (card|bout)((?:[^{}]|\{\{[^{}]*\}\})*)\}\}", text):
        fields = [f.strip() for f in _template_fields(match.group(2))[1:]]
        if match.group(1) == "card":
            card = _plain(fields[0]) if fields else None
            continue
        fields += [""] * (8 - len(fields))
        weight, first, verb, second, method, rnd, clock = (_plain(f) for f in fields[:7])
        decided = verb.lower().startswith("def")
        bouts.append({
            "card": card,
            "weight_class": weight,
            "winner": first if decided else None,
            "fighters": [first, second],
            "result": "win" if decided else (verb.lower() or None),
            "method": method or None,
            "round": int(rnd) if rnd.isdigit() else None,
            "time": clock or None,
        })
    if not bouts:
        raise WikipediaError(f"Wikipedia's {resolved!r} page lists no bouts.")
    return {"event": resolved, "bouts": bouts}


def _cell(line: str) -> str:
    """One table cell's text, without its attributes ("align=center| 15–2<br>(1 NC)" is "15-2 (1 NC)")."""
    text = re.sub(r"^[|!]\s*(?:[a-z]+\s*=[^|\[{]*\|)?", "", line.strip())
    text = re.sub(r"\{\{(?:nowrap|small)\|([^{}]*)\}\}", r"\1", re.sub(r"<br ?/?>", " ", text))
    return _plain(re.sub(r"\{\{tooltip\|([^|{}]*)\|[^{}]*\}\}", r"\1", text, flags=re.I)).replace("–", "-")


def _ranked(section: str) -> list[dict[str, Any]]:
    """The fighters of one list in order, or none when its ranks don't run 1, 2, 3 (a page half edited)."""
    fighters, last = [], 0
    for block in re.split(r"\n\|-[^\n]*", section):
        lines = [line for line in block.split("\n") if line.startswith(("|", "!"))]
        if len(lines) < 4 or "{{flagicon" not in lines[1]:
            continue
        rank, name, record = _cell(lines[0]).split(" ")[0], _cell(lines[2]), _cell(lines[3])
        if not name or not re.match(r"\d+-\d+", record):
            return []
        if rank.isdigit():
            place = len([f for f in fighters if f["rank"].isdigit()]) + 1
            # Tied fighters share a place: 12, 12, 14.
            if int(rank) not in (place, last):
                return []
            last = int(rank)
        elif last or rank not in ("C", "IC"):
            return []
        fighters.append({"rank": rank, "name": name, "record": record})
    return fighters if last else []


def rankings() -> list[dict[str, Any]]:
    """Every list on 'UFC rankings': its system (media or meta), weight class, release date and fighters."""
    _, text = _wikitext("UFC rankings")
    lists, system = [], None
    for part in re.split(r"\n(?===)", text):
        heading = re.match(r"(=+)\s*(.+?)\s*=+\s*(?:\n|$)", part)
        if not heading:
            continue
        if len(heading.group(1)) == 2:
            named = re.search(r"\b(media|meta)\b", heading.group(2), re.I)
            system = named.group(1).lower() if named else None
        elif system:
            when = re.search(r"released on (\w+) (\d{1,2}), (\d{4})", part)
            month = _MONTHS.get(when.group(1)[:3].lower()) if when else None
            lists.append({
                "system": system,
                "weight_class": " ".join(w[0].upper() + w[1:] for w in _plain(heading.group(2)).split()),
                "released": date(int(when.group(3)), month, int(when.group(2))).isoformat() if when and month else None,
                "fighters": _ranked(part),
            })
    return lists
