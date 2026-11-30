"""Wikidata as the primary metadata source: teams and players.

Wikidata (CC0) carries a team's sport, league, country, home venue and its
capacity, founding year, website and — for many North American teams — the
logo; and a player's sport, current team, nationality, position and photo.
Images are files on Wikimedia Commons. Football (soccer) crests are mostly
non-free and absent; the connector fills those from TheSportsDB.

The HTTP client, rate limit and team/person classifier are shared with the
``images`` module, which already queries Wikidata under Wikimedia's policy.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from sports_skills.images._connector import WIKIDATA_API, _api_url, _entity_kind, _http_fetch

COMMONS_FILE = "https://commons.wikimedia.org/wiki/Special:FilePath/{name}"
_SEARCH_LIMIT = 10


class WikidataError(Exception):
    pass


def _fetch(params: dict[str, str]) -> dict[str, Any]:
    data = _http_fetch(_api_url(WIKIDATA_API, params))
    if data.get("error"):
        raise WikidataError(data.get("message") or "Wikidata request failed")
    return data


def _entities(qids: list[str], props: str = "claims|labels|descriptions|aliases|sitelinks") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for start in range(0, len(qids), 50):
        chunk = qids[start:start + 50]
        data = _fetch({"action": "wbgetentities", "ids": "|".join(chunk), "props": props, "languages": "en|mul"})
        out.update({k: v for k, v in (data.get("entities") or {}).items() if "missing" not in v})
    return out


def _label(entity: dict[str, Any]) -> str | None:
    labels = entity.get("labels") or {}
    return (labels.get("en") or labels.get("mul") or {}).get("value")


def _description(entity: dict[str, Any]) -> str | None:
    return ((entity.get("descriptions") or {}).get("en") or {}).get("value")


def _value(statement: dict[str, Any]) -> Any:
    return ((statement.get("mainsnak") or {}).get("datavalue") or {}).get("value")


def _current(claims: dict[str, Any], prop: str) -> list[dict[str, Any]]:
    """Statements in force: preferred rank if any, else those without an end time (P582)."""
    statements = [s for s in claims.get(prop) or [] if s.get("rank") != "deprecated"]
    preferred = [s for s in statements if s.get("rank") == "preferred"]
    if preferred:
        return preferred
    open_ended = [s for s in statements if not (s.get("qualifiers") or {}).get("P582")]
    return open_ended or statements


def _latest_start(statements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def start(s):
        quals = (s.get("qualifiers") or {}).get("P580") or [{}]
        return ((quals[0].get("datavalue") or {}).get("value") or {}).get("time", "")

    return sorted(statements, key=start, reverse=True)


def _first_id(claims: dict[str, Any], prop: str, latest: bool = False) -> str | None:
    statements = _current(claims, prop)
    if latest:
        statements = _latest_start(statements)
    for statement in statements:
        value = _value(statement)
        if isinstance(value, dict) and value.get("id"):
            return value["id"]
    return None


def _first_string(claims: dict[str, Any], prop: str) -> str | None:
    for statement in _current(claims, prop):
        value = _value(statement)
        if isinstance(value, str) and value:
            return value
    return None


def _commons_url(file_name: str | None) -> str | None:
    if not file_name:
        return None
    return COMMONS_FILE.format(name=urllib.parse.quote(file_name.replace(" ", "_")))


def _short_name(claims: dict[str, Any]) -> str | None:
    for statement in claims.get("P1813") or []:  # short name
        value = _value(statement)
        if isinstance(value, dict) and value.get("language") in ("en", "mul"):
            return value.get("text")
    return None


def _year(claims: dict[str, Any], prop: str) -> int | None:
    for statement in _current(claims, prop):
        value = _value(statement)
        match = re.match(r"[+-]?(\d{4})", (value or {}).get("time", "")) if isinstance(value, dict) else None
        if match:
            return int(match.group(1))
    return None


def _amount(claims: dict[str, Any], prop: str) -> int | None:
    for statement in _current(claims, prop):
        value = _value(statement)
        if isinstance(value, dict) and value.get("amount"):
            try:
                return int(float(value["amount"]))
            except ValueError:
                continue
    return None


def search(query: str, kind: str) -> list[tuple[str, dict[str, Any]]]:
    """(qid, entity) for Wikidata search hits that are teams or people ('team' / 'person')."""
    data = _fetch({"action": "wbsearchentities", "search": query, "language": "en", "uselang": "en",
                   "type": "item", "limit": str(_SEARCH_LIMIT)})
    qids = [hit["id"] for hit in data.get("search") or [] if re.fullmatch(r"Q\d+", str(hit.get("id", "")))]
    if not qids:
        return []
    entities = _entities(qids)
    found = []
    for qid in qids:
        entity = entities.get(qid)
        if entity and _entity_kind(entity.get("claims") or {}, _description(entity)) == kind:
            found.append((qid, entity))
    return found


def prominence(entity: dict[str, Any]) -> int:
    """How many Wikipedia editions cover the entity: the famous club beats a namesake."""
    return len(entity.get("sitelinks") or {})


def names(entity: dict[str, Any]) -> list[str]:
    """Label, short name and English aliases — what a query may be matched against."""
    claims = entity.get("claims") or {}
    aliases = [a.get("value") for a in (entity.get("aliases") or {}).get("en") or []]
    return [n for n in [_label(entity), _short_name(claims), *aliases] if n]


def _labels(qids: list[str]) -> dict[str, str | None]:
    wanted = sorted({q for q in qids if q})
    return {qid: _label(entity) for qid, entity in _entities(wanted, props="labels").items()} if wanted else {}


def teams(found: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Normalized team records, resolving linked items (sport, league, country, venue) in batches."""
    links = []
    for _, entity in found:
        claims = entity.get("claims") or {}
        links += [_first_id(claims, p) for p in ("P641", "P118", "P17", "P115")]
    labels = _labels(links)
    venues = _entities(sorted({v for v in links if v}), props="claims") if links else {}
    rows = []
    for qid, entity in found:
        claims = entity.get("claims") or {}
        venue = _first_id(claims, "P115")
        rows.append({
            "team_id": qid,
            "name": _label(entity),
            "short_name": _short_name(claims),
            "sport": labels.get(_first_id(claims, "P641")),
            "league": labels.get(_first_id(claims, "P118")),
            "country": labels.get(_first_id(claims, "P17")),
            "stadium": labels.get(venue),
            "capacity": _amount((venues.get(venue) or {}).get("claims") or {}, "P1083") if venue else None,
            "description": _description(entity),
            "logo": _commons_url(_first_string(claims, "P154")),
            "banner": None,
            "jersey": None,
            "website": _first_string(claims, "P856"),
            "year_formed": _year(claims, "P571"),
            "wikidata_url": f"https://www.wikidata.org/wiki/{qid}",
        })
    return rows


def players(found: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    links = []
    for _, entity in found:
        claims = entity.get("claims") or {}
        links += [_first_id(claims, "P54", latest=True), _first_id(claims, "P641"),
                  _first_id(claims, "P27"), _first_id(claims, "P413")]
    labels = _labels(links)
    rows = []
    for qid, entity in found:
        claims = entity.get("claims") or {}
        rows.append({
            "player_id": qid,
            "name": _label(entity),
            "team": labels.get(_first_id(claims, "P54", latest=True)),
            "sport": labels.get(_first_id(claims, "P641")),
            "nationality": labels.get(_first_id(claims, "P27")),
            "position": labels.get(_first_id(claims, "P413")),
            "photo": _commons_url(_first_string(claims, "P18")),
            "cutout": None,
            "wikidata_url": f"https://www.wikidata.org/wiki/{qid}",
        })
    return rows
