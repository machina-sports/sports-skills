"""Division I men's college basketball season leaders and team four factors (ESPN).

ESPN's statistics API (``statistics/byathlete`` and ``statistics/byteam``,
``group=50`` = Division I) returns season totals for every player or team in
one call. Team rows carry two entries per category, splitId 0 for the team's own
totals and splitId 900 for its opponents', so the four factors can be computed
both ways. Teams outside Division I carry only their own.

These are raw season figures, not tempo- or opponent-adjusted ratings.
"""

from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any

from sports_skills._espn_base import _USER_AGENT, _cache_get, _cache_set, _espn_rate_limiter, _http_fetch
from sports_skills._shaping import ShapingError, shape_rows

_BASE = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/mens-college-basketball/statistics"
_DIVISION_I = 50
_OPPONENT_SPLIT = "900"
_TTL = 3600

# Sortable player stats and the category ESPN files each under.
_PLAYER_SORTS = {
    **{s: "general" for s in ("gamesPlayed", "avgMinutes", "minutes", "doubleDouble", "tripleDouble", "rebounds",
                              "avgRebounds", "PER")},
    **{s: "offensive" for s in ("points", "avgPoints", "fieldGoalPct", "threePointFieldGoalPct", "freeThrowPct",
                                "assists", "avgAssists", "turnovers", "avgTurnovers", "fieldGoalsMade",
                                "fieldGoalsAttempted", "threePointFieldGoalsMade", "threePointFieldGoalsAttempted",
                                "freeThrowsMade", "freeThrowsAttempted")},
    **{s: "defensive" for s in ("steals", "avgSteals", "blocks", "avgBlocks")},
}
_TEAM_IDENTITY = ("team_id", "team")
_PLAYER_IDENTITY = ("player_id", "player", "team")


class CbbSeasonError(Exception):
    pass


def _guard(fn):
    def wrapper(request_data: dict[str, Any]) -> dict[str, Any]:
        try:
            return fn(request_data)
        except (CbbSeasonError, ShapingError) as exc:
            return {"error": True, "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 — surface, never crash the agent
            return {"error": True, "message": f"College basketball stats error ({type(exc).__name__}): {exc}"}

    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


def _snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name).lower()


def _season(value: Any) -> int | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not re.fullmatch(r"\d{4}", text):
        raise CbbSeasonError(f"Invalid season {value!r}. Pass the year the season ends (2025 = 2024-25).")
    return int(text)


def _fetch(kind: str, query: dict[str, Any]) -> dict[str, Any]:
    url = f"{_BASE}/{kind}?{urllib.parse.urlencode(query)}"
    cached = _cache_get(f"cbbseason:{url}")
    if cached is not None:
        return cached
    raw, err = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter, timeout=60)
    if err:
        raise CbbSeasonError(f"ESPN request failed: {err.get('message', 'unknown error')}")
    data = json.loads(raw.decode("utf-8"))
    _cache_set(f"cbbseason:{url}", data, ttl=_TTL)
    return data


def _number(value: Any) -> float | None:
    try:
        return float(str(value).replace("+", ""))
    except (TypeError, ValueError):
        return None


def _stats_by_category(entry: dict[str, Any], keys: dict[str, list[str]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(own, opponents') totals: each category comes for the team (splitId 0), then its opponents (splitId 900)."""
    own: dict[str, Any] = {}
    opp: dict[str, Any] = {}
    for category in entry.get("categories") or []:
        values = category.get("totals") or category.get("values") or []
        target = opp if str(category.get("splitId")) == _OPPONENT_SPLIT else own
        target.update({k: _number(v) for k, v in zip(keys.get(category.get("name"), []), values)})
    return own, opp


@_guard
def get_player_leaders(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season = _season(params.get("season"))
    sort = str(params.get("sort") or "points")
    if sort not in _PLAYER_SORTS:
        raise CbbSeasonError(f"Invalid sort {sort!r}. Use one of: {', '.join(_PLAYER_SORTS)}.")
    try:
        limit = int(params.get("limit") or 25)
        min_games = int(params.get("min_games") or 0)
    except (TypeError, ValueError):
        raise CbbSeasonError("limit and min_games must be whole numbers.") from None
    if not 1 <= limit <= 200:
        raise CbbSeasonError("limit must be between 1 and 200.")
    query = {"group": _DIVISION_I, "limit": 200 if min_games else limit,
             "sort": f"{_PLAYER_SORTS[sort]}.{sort}:desc"}
    if season:
        query["season"] = season
    data = _fetch("byathlete", query)
    names = [c.get("names") or [] for c in data.get("categories") or []]
    rows = []
    for entry in data.get("athletes") or []:
        athlete = entry.get("athlete") or {}
        stats: dict[str, Any] = {}
        for i, category in enumerate(entry.get("categories") or []):
            values = category.get("totals") or category.get("values") or []
            stats.update({_snake(k): _number(v) for k, v in zip(names[i] if i < len(names) else [], values)})
        if (stats.get("games_played") or 0) < min_games:
            continue
        rows.append({"player_id": athlete.get("id"), "player": athlete.get("displayName"),
                     "team": athlete.get("teamShortName"), "position": (athlete.get("position") or {}).get(
                         "abbreviation"), **stats})
    shaped, meta = shape_rows(rows[:limit], {k: v for k, v in params.items() if k in ("fields",)},
                              identity=_PLAYER_IDENTITY)
    return {"source": "espn", "season": season or (data.get("requestedSeason") or {}).get("year"),
            "division": "I", "sort": sort, "players": shaped, "count": len(shaped), **meta,
            "notes": "Season totals and per-game averages, all games (regular season and postseason)."}


def _pct(numerator: float, denominator: float) -> float | None:
    return round(100 * numerator / denominator, 4) if denominator else None


def _four_factors(team: dict[str, Any], own: dict[str, Any], opp: dict[str, Any]) -> dict[str, Any] | None:
    def g(stats, key):
        return stats.get(key) or 0.0

    if not g(own, "fieldGoalsAttempted") or not g(opp, "fieldGoalsAttempted"):
        return None
    games = g(own, "gamesPlayed")

    def side(a, b):
        fga, fta, tov = g(a, "fieldGoalsAttempted"), g(a, "freeThrowsAttempted"), g(a, "turnovers")
        orb = g(a, "offensiveRebounds")
        possessions = fga - orb + tov + 0.44 * fta
        return {
            "efg": _pct(g(a, "fieldGoalsMade") + 0.5 * g(a, "threePointFieldGoalsMade"), fga),
            "tov": _pct(tov, fga + 0.44 * fta + tov),
            "orb": _pct(orb, orb + g(b, "defensiveRebounds")),
            "ftr": _pct(fta, fga),
            "possessions": possessions,
            "points": g(a, "points"),
        }

    us, them = side(own, opp), side(opp, own)
    possessions = (us["possessions"] + them["possessions"]) / 2
    row = {
        "team_id": team.get("id"), "team": team.get("displayName"), "abbreviation": team.get("abbreviation"),
        "games": int(games) if games else None,
        "points_per_game": round(us["points"] / games, 2) if games else None,
        "opp_points_per_game": round(them["points"] / games, 2) if games else None,
        "scoring_margin": round((us["points"] - them["points"]) / games, 2) if games else None,
        "efg_pct": us["efg"], "opp_efg_pct": them["efg"],
        "tov_pct": us["tov"], "opp_tov_pct": them["tov"],
        "orb_pct": us["orb"], "opp_orb_pct": them["orb"],
        "ft_rate": us["ftr"], "opp_ft_rate": them["ftr"],
        "possessions_per_game": round(possessions / games, 2) if games else None,
        "off_efficiency": round(100 * us["points"] / possessions, 2) if possessions else None,
        "def_efficiency": round(100 * them["points"] / possessions, 2) if possessions else None,
    }
    for factor in ("efg", "tov", "orb"):
        a, b = row[f"{factor}_pct"], row[f"opp_{factor}_pct"]
        row[f"{factor}_gap"] = round(a - b, 4) if a is not None and b is not None else None
    a, b = row["ft_rate"], row["opp_ft_rate"]
    row["ft_rate_gap"] = round(a - b, 4) if a is not None and b is not None else None
    if row["off_efficiency"] is not None and row["def_efficiency"] is not None:
        row["net_efficiency"] = round(row["off_efficiency"] - row["def_efficiency"], 2)
    return row


@_guard
def get_team_four_factors(request_data: dict[str, Any]) -> dict[str, Any]:
    params = request_data.get("params", {})
    season = _season(params.get("season"))
    query: dict[str, Any] = {"group": _DIVISION_I, "limit": 400}
    if season:
        query["season"] = season
    data = _fetch("byteam", query)
    # The top-level layout follows the first team, which may lack opponent rows: match categories by name.
    keys = {c["name"]: c["names"] for c in data.get("categories") or [] if c.get("name") and c.get("names")}
    rows = []
    for entry in data.get("teams") or []:
        own, opp = _stats_by_category(entry, keys)
        row = _four_factors(entry.get("team") or {}, own, opp)
        if row:
            rows.append(row)
    team = str(params.get("team") or "").strip().lower()
    if team:
        wanted = set(re.findall(r"[a-z0-9&']+", team))
        rows = [r for r in rows if team == str(r["abbreviation"] or "").lower()
                or wanted <= set(re.findall(r"[a-z0-9&']+", str(r["team"]).lower()))]
    shaping = {**params, "limit": params.get("limit") or 25}
    if not params.get("sort_by"):
        shaping["sort_by"] = "net_efficiency"
    shaped, meta = shape_rows(rows, shaping, identity=_TEAM_IDENTITY)
    return {"source": "espn", "season": season or (data.get("requestedSeason") or {}).get("year"),
            "division": "I", "teams": shaped, **meta,
            "notes": ("Raw season figures over all games, not tempo- or opponent-adjusted. efg_pct = (FGM + 0.5 x 3PM) "
                      "/ FGA; tov_pct = TOV / (FGA + 0.44 x FTA + TOV); orb_pct = ORB / (ORB + opponent DRB); "
                      "ft_rate = FTA / FGA; the opp_ columns are the same for opponents and each _gap is own minus "
                      "opponent. Possessions = FGA - ORB + TOV + 0.44 x FTA, averaged over both sides; efficiency is "
                      "points per 100 possessions.")}
