"""Every team of the seven US leagues, by the names people use, through every lookup that takes a team.

``python tests/team_name_sweep.py`` prints what fails per league and lookup; ``test_team_names.py`` allows nothing.
No network: ``fixtures/espn_team_lists.json`` answers ESPN's team list, and every other request is only recorded.
"""

import collections
import importlib
import json
import pathlib
import re
import unicodedata

LISTS = json.loads((pathlib.Path(__file__).parent / "fixtures" / "espn_team_lists.json").read_text())
FIELDS = ("id", "abbreviation", "location", "name", "displayName", "shortDisplayName")
PATHS = {
    "nfl": "football/nfl", "nba": "basketball/nba", "wnba": "basketball/wnba", "nhl": "hockey/nhl", "mlb": "baseball/mlb",
    "cfb": "football/college-football", "cbb": "basketball/mens-college-basketball",
    "gleague": "basketball/nba-development",
}
COLLEGE = ("cfb", "cbb")
TEAMS = {league: [dict(zip(FIELDS, row)) for row in LISTS[path]] for league, path in PATHS.items()}

#: What fans and headlines say, by the team's abbreviation in ESPN's list.
SPOKEN = {
    "nfl": {"SF": ["Niners", "Forty Niners"], "NE": ["Pats"], "JAX": ["Jags"], "TB": ["Bucs"], "MIN": ["Vikes"],
            "WSH": ["Commies"], "MIA": ["Fins", "Phins"], "PHI": ["Philly"], "SEA": ["Hawks"], "ARI": ["Cards"]},
    "nba": {"PHI": ["Sixers", "Philly"], "CLE": ["Cavs"], "DAL": ["Mavs"], "MIN": ["Wolves", "T-Wolves", "Twolves"],
            "GS": ["Dubs"], "LAC": ["Clips"], "WSH": ["Wiz"], "NO": ["Pels"], "MEM": ["Grizz"], "NY": ["Knickerbockers"],
            "POR": ["Blazers"], "OKC": ["OKC Thunder"], "BOS": ["Celts"]},
    "wnba": {"GS": ["Valks"]},
    "gleague": {"WES": ["Westchester"]},
    "nhl": {"MTL": ["Habs", "Montréal", "Montréal Canadiens"], "PIT": ["Pens"], "WSH": ["Caps"], "TB": ["Bolts"],
            "COL": ["Avs"], "CAR": ["Canes"], "NSH": ["Preds"], "OTT": ["Sens"], "NYI": ["Isles"], "VGK": ["Knights", "Vegas"],
            "TOR": ["Leafs"], "CBJ": ["Jackets"], "PHI": ["Philly"], "CHI": ["Hawks"], "VAN": ["Nucks"]},
    "mlb": {"ARI": ["D-backs", "Dbacks", "D Backs"], "NYY": ["Yanks"], "STL": ["Cards"], "WSH": ["Nats"], "PHI": ["Phils", "Philly"],
            "BAL": ["O's", "Os"], "ATH": ["A's", "As", "Oakland Athletics", "Oakland A's"], "SEA": ["M's"], "CHC": ["Cubbies"],
            "TOR": ["Jays"], "HOU": ["Stros"], "PIT": ["Bucs", "Buccos"], "LAA": ["Halos"], "SD": ["Pads"]},
    "cfb": {"MISS": ["Ole Miss"], "PITT": ["Pitt"], "ALA": ["Bama"], "MIZ": ["Mizzou"], "UK": ["UK"], "UNC": ["UNC"],
            "MIA": ["Miami"], "SC": ["South Carolina Gamecocks"], "VAN": ["Vandy"], "CONN": ["UConn"], "TA&M": ["Texas A&M", "Texas A and M"],
            "HAW": ["Hawaii"], "SJSU": ["San Jose State"], "FSU": ["Florida St."], "MICH": ["Michigan"], "OSU": ["Ohio St"]},
    "cbb": {"MISS": ["Ole Miss"], "PITT": ["Pitt"], "ALA": ["Bama"], "MIZ": ["Mizzou"], "GONZ": ["Zags"], "SYR": ["Cuse"],
            "VILL": ["Nova"], "CONN": ["UConn"], "UNC": ["UNC"], "HAW": ["Hawaii"], "SJSU": ["San Jose State"],
            "SJU": ["St Johns", "St. John's", "Saint John's"], "MIA": ["Miami"], "VAN": ["Vandy"], "TA&M": ["Texas A and M"]},
}
#: The codes other sources print, by ESPN's abbreviation.
CODES = {
    "nfl": {"GB": "GNB", "KC": "KAN", "LV": "LVR", "NO": "NOR", "NE": "NWE", "SF": "SFO", "TB": "TAM", "WSH": "WAS", "JAX": "JAC", "LAR": "LA"},
    "nba": {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "PHX": "PHO", "UTAH": "UTA", "WSH": "WAS", "BKN": "BRK", "CHA": "CHO"},
    "wnba": {"LV": "LVA", "NY": "NYL", "LA": "LAS", "GS": "GSV", "WSH": "WAS", "PHX": "PHO"},
    "nhl": {"LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL", "UTAH": "UTA", "MTL": "MON", "WSH": "WAS", "VGK": "VEG"},
    "mlb": {"KC": "KCR", "SD": "SDP", "SF": "SFG", "TB": "TBR", "ARI": "AZ", "CHW": "CWS", "ATH": "OAK", "WSH": "WAS"},
}
#: One name, several teams of the league: say which, never pick.
SHARED = {
    "nfl": ["New York", "Los Angeles", "LA", "NY"], "nba": ["Los Angeles", "LA"], "nhl": ["New York", "NY"],
    "mlb": ["New York", "NY", "Los Angeles", "Chicago", "Sox"], "wnba": [], "cfb": ["Wildcats", "Tigers"], "cbb": ["Bulldogs", "Tigers"], "gleague": [],
}
#: Functions that read their team with the same step as one of the above.
SAME_STEP = {
    "get_game_part": "get_team_schedule",
    **dict.fromkeys(("get_nflverse_play_by_play", "get_nflverse_player_stats", "get_nflverse_snap_counts",
                     "get_nflverse_team_stats"), "get_nflverse_weekly_rosters"),
    **dict.fromkeys(("get_nbastats_lineups", "get_nbastats_player_dashboard", "get_nbastats_team_clutch",
                     "get_nbastats_team_stats"), "get_nbastats_game_log"),
    "get_wnbastats_player_stats": "get_wnbastats_team_stats",
    "get_nhlstats_skater_report": "get_nhlstats_schedule",
    "get_nhlstats_shot_attempts": "get_nhlstats_schedule",
}
#: ``(lookup, name)`` left out, and why.
EXCEPTIONS = {
    ("get_nflverse_weekly_rosters", "LA"),  # nflverse's own code for the Rams
    ("get_team_roster", "905"), ("get_team_schedule", "905"),  # a number is an id; "Raptors 905" works
    ("get_nbastats_game_log", "905"),
    ("get_nbastats_game_log", "MIS"),  # a guest team, whose name looks like a code
}
BY_TEAM_ID = ("get_team_roster", "get_team_schedule", "get_team_stats", "get_news")
LOOKUPS = {league: BY_TEAM_ID for league in PATHS}
LOOKUPS["nfl"] += ("get_depth_chart", "get_nflverse_weekly_rosters")
LOOKUPS["nba"] += ("get_depth_chart", "get_team_scoring", "get_nbastats_game_log")
LOOKUPS["mlb"] += ("get_depth_chart", "get_mlbstats_schedule")
LOOKUPS["nhl"] += ("get_nhlstats_schedule",)
LOOKUPS["wnba"] += ("get_wnbastats_team_stats",)
LOOKUPS["gleague"] = ("get_team_roster", "get_team_schedule", "get_nbastats_game_log")
LOOKUPS["cbb"] += ("get_power_index", "compare_teams", "get_team_four_factors")


def _plain(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def names(league):
    """``{name: ids}``: one id for a name of one team, several for a name that must be refused."""
    said = collections.defaultdict(set)
    for team in TEAMS[league]:
        full, name, place = team["displayName"], team["name"], team["location"]
        forms = {full, full.lower(), "the " + name, name, place, team["shortDisplayName"], team["abbreviation"], _plain(full), _plain(place)}
        forms |= {re.sub(r"[.'’]", "", f).replace("-", " ") for f in (full, place)}
        for long, short in (("New York", "NY"), ("Los Angeles", "LA"), ("Saint", r"St\."), ("State", "St")):
            forms |= {re.sub(rf"\b{long}\b", short.replace("\\", ""), full), re.sub(rf"\b{short}(?=\s)", long, full) if short != "St" else full}
        if league not in COLLEGE:
            forms.add(name.split()[-1])
        for form in forms:
            if form:
                said[form].add(team["id"])
    codes = collections.defaultdict(set)
    for team in TEAMS[league]:
        codes[team["abbreviation"].casefold()].add(team["id"])
    same = collections.defaultdict(set)
    for form, ids in said.items():
        same[form.casefold()] |= ids
    for form in said:  # An abbreviation comes before a name: TROY is also where another school is.
        said[form] = codes.get(form.casefold()) or same[form.casefold()]
    ids = {t["abbreviation"]: t["id"] for t in reversed(TEAMS[league])}
    for abbreviation, spoken in SPOKEN[league].items():
        for form in spoken:
            said[form] = {ids[abbreviation]}
    for abbreviation, code in CODES.get(league, {}).items():
        said[code] = {ids[abbreviation]}
    for form in SHARED[league]:
        said[form] = {"several", "teams"}
    return said


def _stats_team(league, lookup, name):
    """The team a filter on official statistics keeps, as ESPN's id, or ``None``."""
    module = importlib.import_module(f"sports_skills.{league}.{'_nflverse' if league == 'nfl' else '_season' if league == 'cbb' else '_stats'}")
    if league == "cbb":
        kept = module.get_team_four_factors({"params": {"team": name, "limit": 400}}).get("teams") or []
        return kept[0]["team_id"] if len(kept) == 1 else "several" if kept else None
    if league == "wnba":
        rows = [{"id": t["id"], "team_name": t["displayName"]}
                for t in TEAMS[league]]
        kept = module._keep_team(rows, name) if hasattr(module, "_keep_team") else [r for r in rows if module._team_match(r, name)]
        return kept[0]["id"] if len(kept) == 1 else "several" if kept else None
    if league == "mlb":
        return next(t["id"] for t in TEAMS["mlb"] if t["displayName"] == module._resolve_team(name)["name"])
    code = (module._team if league == "gleague" else module._normalize_team)(name)
    own = {"nfl": {"LAR": "LA", "WSH": "WAS"}, "nba": CODES["nba"], "nhl": {**CODES["nhl"], "MTL": "MTL", "WSH": "WSH", "VGK": "VGK"},
           "gleague": {}}[league]
    if league == "nba":
        own = {k: v for k, v in own.items() if k not in ("PHX", "BKN", "CHA")}
    if league == "gleague" and hasattr(module, "_ESPN_TO_GLEAGUE"):
        own = module._ESPN_TO_GLEAGUE
    return next((t["id"] for t in TEAMS[league] if own.get(t["abbreviation"], t["abbreviation"]) == code), None)


def install(patch):
    """Answer the team lists and record every other request, through ``patch(object, name, value)``."""
    from sports_skills import _espn_base

    asked = []

    def fetch(url, *args, **kwargs):
        listing = re.search(r"/sports/(\w+/[\w-]+)/teams\?", url)
        if listing:
            teams = [{"team": team} for league, path in PATHS.items() if path == listing[1] for team in TEAMS[league]]
            return json.dumps({"sports": [{"leagues": [{"teams": teams}]}]}).encode(), None
        if "/powerindex" in url:
            return json.dumps({"teams": [{"team": team} for team in TEAMS["cbb"]]}).encode(), None
        asked.append(url)
        return None, {"error": True, "status_code": 404, "message": "stop here"}

    patch(_espn_base, "_http_fetch", fetch)
    patch(_espn_base, "_cache", {})
    mlb, season = (importlib.import_module(f"sports_skills.{name}") for name in ("mlb._stats", "cbb._season"))
    codes = {"ARI": "AZ", "CHW": "CWS"}
    patch(mlb, "_request", lambda *a, **k: {"teams": [
        {"id": t["id"], "name": t["displayName"], "abbreviation": codes.get(t["abbreviation"], t["abbreviation"])} for t in TEAMS["mlb"]]})
    patch(season, "_fetch", lambda *a, **k: {"teams": [{"team": t} for t in TEAMS["cbb"]]})
    patch(season, "_stats_by_category", lambda *a: ({}, {}))
    patch(season, "_four_factors", lambda t, *a: {"team_id": t["id"], "team": t["displayName"], "abbreviation": t["abbreviation"], "net_efficiency": 0})
    return asked


def found(league, lookup, name, asked):
    """The team ids a lookup asks for when it is given ``name``; ``set()`` when it refuses."""
    from sports_skills import _espn_base

    if "stats_" in lookup or "nflverse" in lookup or lookup == "get_team_four_factors":
        try:
            return {_stats_team(league, lookup, name)} - {None}
        except Exception:
            return set()
    keep = {k: v for k, v in _espn_base._cache.items() if ":teams:" in k or "powerindex" in k}
    _espn_base._cache.clear()
    _espn_base._cache.update(keep)
    asked.clear()
    read = getattr(importlib.import_module(f"sports_skills.{league}"), lookup)
    rival = TEAMS["cbb"][name.casefold() in {v.casefold() for v in TEAMS["cbb"][0].values()}]["id"]
    result = read(team_a_id=name, team_b_id=rival) if lookup == "compare_teams" else read(team_id=name)
    if lookup == "get_power_index":
        return {t["team"]["id"] if "team" in t else t.get("team_id") or t.get("id") for t in (result.get("data") or {}).get("teams", [])}
    teams = set()
    for url in asked:
        teams |= set(re.findall(r"/teams/([^/?]+)", url)) | set(re.findall(r"[?&]team=([^&]+)", url))
    if lookup == "compare_teams":
        teams.discard(rival)
    by_code = collections.defaultdict(set)
    for t in TEAMS[league]:
        by_code[t["abbreviation"]].add(t["id"])
    return {next(iter(by_code[t])) if len(by_code[t]) == 1 else t for t in teams}


def failures(league, lookup, asked):
    """``[(name, wanted ids, ids asked for)]`` for every name the lookup gets wrong."""
    bad = []
    for name, ids in sorted(names(league).items()):
        if (lookup, name) in EXCEPTIONS:
            continue
        got = found(league, lookup, name, asked)
        if got != (ids if len(ids) == 1 else set()):
            bad.append((name, ids, got))
    return bad


if __name__ == "__main__":
    asked = install(setattr)
    real = {league: {t["id"] for t in TEAMS[league]} for league in PATHS}
    for league, lookups in LOOKUPS.items():
        total = len(names(league))
        for lookup in lookups:
            bad = failures(league, lookup, asked)
            wrong = [b for b in bad if b[2] & real[league] or "several" in b[2]]
            print(f"{league:8}{lookup:30}{total:6} names{len(bad):6} fail, of them wrong team {len(wrong)}   {[b[0] for b in bad[:6]]} {wrong[:2]}")
