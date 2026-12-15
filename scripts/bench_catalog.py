"""Match explicit league keys in locally saved public catalogs, never infer missing coverage."""

import argparse
import csv
import json
import re
from pathlib import Path

from scripts.market_event import _competition
from scripts.repair_cases import competitions

BDL = {k: k for k in ["nba", "nfl", "mlb", "nhl", "wnba", "f1", "atp", "wta", "pga", "mls", "bundesliga", "lol"]}
BDL.update(
    {
        "cbb": "ncaab",
        "cfb": "ncaaf",
        "dota2": "dota",
        "la-liga": "laliga",
        "premier-league": "epl",
        "serie-a": "seriea",
        "world-cup": "fifa",
        "ligue-1": "ligue1",
        "champions-league": "ucl",
    }
)
ALEXANDRIA = {"nba": "nba-com", "nfl": "nfl-com", "mlb": "baseballsavant-mlb-com", "f1": "ergast-jolpi-ca"}
SPORTSTATS = dict(
    line.split()
    for line in """nfl american-football--usa--nfl
cfb american-football--usa--ncaa
nba basketball--usa--nba
wnba basketball--usa--wnba
cbb basketball--usa--ncaa
gleague basketball--usa--nba-g-league
nhl hockey--usa--nhl
mlb baseball--usa--mlb
atp tennis--world--atp-tour
wta tennis--world--wta-tour
bbl cricket--australia--big-bash-league
wbb cricket--australia--women-s-big-bash-league
sat cricket--south-africa--sa20
nevobo-eredivisie-dames volleyball--netherlands--eredivisie-women
nevobo-eredivisie-heren volleyball--netherlands--eredivisie
a-league australia--a-league
a-league-women australia--a-league-women
premier-league england--premier-league
wsl england--wsl
liga-argentina argentina--liga-profesional
liga-f spain--liga-f-women
ligue-1 france--ligue-1
mls usa--mls
nwsl usa--nwsl-women
championship england--championship
womens-champions-league europe--champions-league-women
champions-league europe--champions-league
europa-league europe--uefa-europa-league
conference-league europe--conference-league
premiere-ligue-feminine france--premiere-ligue-women
j-league japan--j1-league
liga-mx mexico--liga-mx
serie-a-brazil brazil--serie-a
la-liga spain--laliga
serie-a italy--serie-a
serie-b italy--serie-b
primeira-liga portugal--liga-portugal
eredivisie netherlands--eredivisie
belgian-pro-league belgium--jupiler-pro-league
bundesliga germany--bundesliga
russian-premier-league russia--premier-league
scottish-premiership scotland--premiership
super-lig turkey--super-lig
womens-world-cup world--world-cup-women""".splitlines()
)


def rows(index, coverage, providers):
    specs = set(re.findall(r"https://www\.balldontlie\.io/openapi/([a-z0-9]+)\.yml", index))
    listed = {x["key"]: x for x in coverage["data"]["leagues"]}
    if not specs or not listed or not providers:
        raise ValueError("Missing catalog")
    for code, league in competitions():
        sport, _ = _competition(code, league)
        spec = BDL.get(league)
        feed = listed.get(SPORTSTATS.get(league), {})
        provider = ALEXANDRIA.get(league)
        yield [
            sport,
            league,
            spec if spec in specs else "",
            feed.get("key", ""),
            feed.get("live", ""),
            provider if provider in providers else "",
        ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("openapi", "coverage", "alexandria", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    with args.alexandria.open() as source, args.output.open("w", newline="") as dest:
        writer = csv.writer(dest)
        writer.writerow(
            [
                "sport",
                "competition",
                "balldontlie_spec",
                "sportstats_key",
                "sportstats_live",
                "alexandria_dedicated_provider",
            ]
        )
        writer.writerows(
            rows(
                args.openapi.read_text(),
                json.loads(args.coverage.read_text()),
                {r["Provider"] for r in csv.DictReader(source)},
            )
        )
