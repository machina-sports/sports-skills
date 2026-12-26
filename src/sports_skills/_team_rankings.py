"""Every team of a league ranked by one stat (ESPN).

ESPN's ``statistics/byteam`` returns each team's own figures (splitId 0) and
its opponents' (splitId 900) in one request. The order here comes from those
figures: the ranks ESPN sends beside them do not always rank the league (the
NBA's were up to 24 places off).
"""

import json

from sports_skills._espn_base import _USER_AGENT, _cache_get, _cache_set, _espn_rate_limiter, _http_fetch

_URL = "https://site.web.api.espn.com/apis/common/v3/sports/{path}/statistics/byteam?limit=50&seasontype=2"
_OWN, _OPPONENTS = "0", "900"



def _shot_share(of):
    taken, allowed = of("offensive", "shotsTotal"), of("defensive", "shotsAgainst")
    return 100 * taken / (taken + allowed)


# stat: (what it is, ESPN category, ESPN name, whose figure, whether the highest is first)
# A function in the name's place works the figure out from several of the team's own.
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
        "shots": ("shots on goal per game", None,
                  lambda of: of("offensive", "shotsTotal") / of("general", "games"), _OWN, True),
        "shots_allowed": ("shots on goal allowed per game", None,
                          lambda of: of("defensive", "shotsAgainst") / of("general", "games"), _OWN, False),
        "shot_share": ("share of the shots on goal in its games, in percent (all situations; not shot attempts)", None,
                       _shot_share, _OWN, True),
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


def _table(sport_path):
    url = _URL.format(path=sport_path)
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
    if _team_list(data):
        _cache_set(url, data, ttl=600)
    return data


def _team_list(data):
    """ESPN's team rows when every one names its team, else ``[]``."""
    rows = data.get("teams") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        return []
    for row in rows:
        team = row.get("team") if isinstance(row, dict) else None
        if not isinstance(team, dict) or not team.get("id") or not team.get("displayName"):
            return []
    return rows


def _figure(row, category, whose, i):
    """``(value, shown)`` of one team's figure, or ``None`` when its row does not carry it."""
    splits = row.get("categories")
    if not isinstance(splits, list):
        return None
    for split in splits:
        if isinstance(split, dict) and split.get("name") == category and str(split.get("splitId") or _OWN) == whose:
            values, totals = split.get("values"), split.get("totals")
            if not isinstance(values, list) or not isinstance(totals, list) or len(values) <= i or len(totals) <= i:
                return None
            value = values[i]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            return value, totals[i]
    return None


def team_rankings(sport_path, request_data):
    """All teams in order of one stat, a tie sharing its place."""
    params = request_data.get("params", {})
    stats = STATS[sport_path.split("/")[-1]]
    stat = "_".join(str(params.get("stat") or "").lower().replace("-", " ").replace("_", " ").split())
    chosen = stats.get(stat)
    rate = stats.get(stat.removesuffix("_per_game")) if stat.endswith("_per_game") else None
    if chosen is None and rate is not None:
        if not rate[0].endswith("per game"):
            base = stat.removesuffix("_per_game")
            return {
                "error": True,
                "message": f"ESPN ranks {rate[0]} as a season total, not per game: use stat '{base}'.",
            }
        chosen = rate
    if chosen is None:
        return {"error": True, "message": f"Unknown stat '{params.get('stat')}'. Use one of: {', '.join(stats)}."}
    label, category, name, whose, highest_first = chosen
    data = _table(sport_path)
    if isinstance(data, dict) and data.get("error"):
        return data
    unreadable = {"error": True, "message": f"ESPN's team {label} table could not be read."}
    rows = _team_list(data)
    if not rows:
        return unreadable
    columns = {
        c["name"]: c["names"]
        for c in reversed(data.get("categories") or [])
        if isinstance(c, dict) and c.get("name") and isinstance(c.get("names"), list)
    }
    if callable(name):

        def read(row):
            def of(category, name):
                return _figure(row, category, whose, columns[category].index(name))[0]

            try:
                value = name(of)
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                return None
            return value, f"{value:.1f}"

    elif category not in columns:
        return unreadable
    elif name not in columns[category]:
        return {"error": True, "message": f"ESPN has no {label} for this season."}
    else:
        i = columns[category].index(name)

        def read(row):
            return _figure(row, category, whose, i)

    found = []
    for row in rows:
        figure = read(row)
        if figure is None:
            return unreadable
        found.append((figure[0], row["team"]["displayName"], figure[1]))
    found.sort(key=lambda team: (-team[0] if highest_first else team[0], team[1]))
    order = [value for value, _, _ in found]
    season = data.get("requestedSeason") if isinstance(data.get("requestedSeason"), dict) else {}
    return {
        "stat": label,
        "order": "highest first" if highest_first else "lowest first",
        "season": season.get("displayName"),
        "season_type": (season.get("type") or {}).get("name", ""),
        "teams": [
            {"rank": order.index(value) + 1, "team": team, "value": shown} for value, team, shown in found
        ],
    }
