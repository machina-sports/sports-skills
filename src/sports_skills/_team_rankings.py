"""Every team of a league ranked by one stat (ESPN).

ESPN's ``statistics/byteam`` returns each team's own figures (splitId 0) and
its opponents' (splitId 900) in one request. The order here comes from those
figures: the ranks ESPN sends beside them do not always rank the league (the
NBA's were up to 24 places off).
"""

import json
import urllib.parse

from sports_skills._espn_base import _USER_AGENT, _cache_get, _cache_set, _espn_rate_limiter, _http_fetch

_URL = "https://site.web.api.espn.com/apis/common/v3/sports/{path}/statistics/byteam?{query}"
_OWN, _OPPONENTS = "0", "900"

# stat: (what it is, ESPN category, ESPN name, whose figure, whether the highest is first)
_BASKETBALL = {
    "points": ("points per game", "offensive", "avgPoints", _OWN, True),
    "points_allowed": ("points allowed per game", "offensive", "avgPoints", _OPPONENTS, False),
    "point_differential": ("point differential per game", "differential", "avgPointsDifferential", _OWN, True),
    "field_goal_pct": ("field-goal percentage", "offensive", "fieldGoalPct", _OWN, True),
    "field_goal_pct_allowed": ("field-goal percentage allowed", "offensive", "fieldGoalPct", _OPPONENTS, False),
    "three_point_pct": ("three-point percentage", "offensive", "threePointFieldGoalPct", _OWN, True),
    "threes_made": ("threes made per game", "offensive", "avgThreePointFieldGoalsMade", _OWN, True),
    "free_throw_pct": ("free-throw percentage", "offensive", "freeThrowPct", _OWN, True),
    "rebounds": ("rebounds per game", "general", "avgRebounds", _OWN, True),
    "assists": ("assists per game", "offensive", "avgAssists", _OWN, True),
    "turnovers": ("turnovers per game", "offensive", "avgTurnovers", _OWN, False),
    "steals": ("steals per game", "defensive", "avgSteals", _OWN, True),
    "blocks": ("blocks per game", "defensive", "avgBlocks", _OWN, True),
}
STATS = {
    "nba": _BASKETBALL,
    "wnba": _BASKETBALL,
    "nfl": {
        "points": ("points per game", "passing", "totalPointsPerGame", _OWN, True),
        "points_allowed": ("points allowed per game", "passing", "totalPointsPerGame", _OPPONENTS, False),
        "yards": ("yards per game", "passing", "netYardsPerGame", _OWN, True),
        "yards_allowed": ("yards allowed per game", "passing", "netYardsPerGame", _OPPONENTS, False),
        "passing": ("net passing yards per game", "passing", "netPassingYardsPerGame", _OWN, True),
        "passing_allowed": (
            "net passing yards allowed per game", "passing", "netPassingYardsPerGame", _OPPONENTS, False),
        "rushing": ("rushing yards per game", "rushing", "rushingYardsPerGame", _OWN, True),
        "rushing_allowed": ("rushing yards allowed per game", "rushing", "rushingYardsPerGame", _OPPONENTS, False),
        "third_down": ("third-down conversion percentage", "miscellaneous", "thirdDownConvPct", _OWN, True),
        "third_down_allowed": (
            "third-down conversion percentage allowed", "miscellaneous", "thirdDownConvPct", _OPPONENTS, False),
        "sacks": ("sacks by the defense", "passing", "sacks", _OPPONENTS, True),
        "sacks_allowed": ("sacks allowed", "passing", "sacks", _OWN, False),
        "takeaways": ("takeaways", "miscellaneous", "totalTakeaways", _OWN, True),
        "giveaways": ("giveaways", "miscellaneous", "totalGiveaways", _OWN, False),
        "turnover_differential": ("turnover differential", "miscellaneous", "turnOverDifferential", _OWN, True),
    },
    "nhl": {
        "goals": ("goals per game", "offensive", "avgGoals", _OWN, True),
        "goals_allowed": ("goals allowed per game", "defensive", "avgGoalsAgainst", _OWN, False),
        "power_play": ("power-play percentage", "offensive", "powerPlayPct", _OWN, True),
        "penalty_kill": ("penalty-kill percentage", "defensive", "penaltyKillPct", _OWN, True),
        "shooting_pct": ("shooting percentage", "offensive", "shootingPct", _OWN, True),
        "save_pct": ("save percentage", "defensive", "savePct", _OWN, True),
        "shutouts": ("shutouts", "defensive", "shutouts", _OWN, True),
        "penalty_minutes": ("penalty minutes", "penalties", "penaltyMinutes", _OWN, True),
    },
    "mlb": {
        "runs": ("runs scored", "batting", "runs", _OWN, True),
        "home_runs": ("home runs", "batting", "homeRuns", _OWN, True),
        "batting_average": ("batting average", "batting", "avg", _OWN, True),
        "on_base_pct": ("on-base percentage", "batting", "onBasePct", _OWN, True),
        "slugging": ("slugging percentage", "batting", "slugAvg", _OWN, True),
        "ops": ("OPS", "batting", "OPS", _OWN, True),
        "stolen_bases": ("stolen bases", "batting", "stolenBases", _OWN, True),
        "era": ("earned run average", "pitching", "ERA", _OWN, False),
        "whip": ("WHIP", "pitching", "WHIP", _OWN, False),
        "strikeouts": ("strikeouts by the pitchers", "pitching", "strikeouts", _OWN, True),
        "opponent_average": ("opponents' batting average", "pitching", "opponentAvg", _OWN, False),
        "errors": ("errors", "fielding", "errors", _OWN, False),
    },
}


def _table(sport_path, season):
    query = {"limit": 50, "seasontype": 2, **({"season": season} if season else {})}
    url = _URL.format(path=sport_path, query=urllib.parse.urlencode(query))
    cached = _cache_get(url)
    if cached is not None:
        return cached
    raw, error = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, rate_limiter=_espn_rate_limiter)
    if error:
        return error
    try:
        data = json.loads(raw.decode())
    except ValueError:
        return {"error": True, "message": "ESPN returned invalid JSON"}
    _cache_set(url, data, ttl=600)
    return data


def team_rankings(sport_path, request_data):
    """All teams in order of one stat, a tie sharing its place."""
    params = request_data.get("params", {})
    stats = STATS[sport_path.split("/")[-1]]
    stat = "_".join(str(params.get("stat") or "").lower().replace("-", " ").replace("_", " ").split())
    chosen = stats.get(stat) or stats.get(stat.removesuffix("_per_game"))
    if chosen is None:
        return {"error": True, "message": f"Unknown stat '{params.get('stat')}'. Use one of: {', '.join(stats)}."}
    label, category, name, whose, highest_first = chosen
    data = _table(sport_path, params.get("season"))
    if data.get("error"):
        return data
    names = next((c["names"] for c in data.get("categories") or [] if c["name"] == category and c.get("names")), [])
    found = []
    for row in data.get("teams") or []:
        for split in row["categories"]:
            if name in names and split["name"] == category and str(split.get("splitId") or _OWN) == whose:
                i = names.index(name)
                found.append((split["values"][i], row["team"]["displayName"], split["totals"][i]))
    if not found:
        return {"error": True, "message": f"ESPN has no {label} for this season."}
    found.sort(key=lambda team: (-team[0] if highest_first else team[0], team[1]))
    order = [value for value, _, _ in found]
    season = data.get("requestedSeason") or {}
    return {
        "stat": label,
        "order": "highest first" if highest_first else "lowest first",
        "season": season.get("year"),
        "season_type": (season.get("type") or {}).get("name", ""),
        "teams": [
            {"rank": order.index(value) + 1, "team": team, "value": shown} for value, team, shown in found
        ],
    }
