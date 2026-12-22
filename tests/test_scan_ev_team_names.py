"""Which games a value scan's ``query`` names: every word asked must belong to one side.

A word belongs to a team when it is a word of ESPN's name, ESPN's abbreviation, or
one of the team's known nicknames or city initials ("LA", "NY", "OKC", "Sixers").
No word is dropped, so a team of another league, or another school, is never
matched on the words that are left.
"""

import pytest

from sports_skills.markets._connector import _games_of

# ESPN's teams of the five pro leagues: sport|displayName|abbreviation|location|name.
_TABLE = """
nba|Atlanta Hawks|ATL|Atlanta|Hawks
nba|Boston Celtics|BOS|Boston|Celtics
nba|Brooklyn Nets|BKN|Brooklyn|Nets
nba|Charlotte Hornets|CHA|Charlotte|Hornets
nba|Chicago Bulls|CHI|Chicago|Bulls
nba|Cleveland Cavaliers|CLE|Cleveland|Cavaliers
nba|Dallas Mavericks|DAL|Dallas|Mavericks
nba|Denver Nuggets|DEN|Denver|Nuggets
nba|Detroit Pistons|DET|Detroit|Pistons
nba|Golden State Warriors|GS|Golden State|Warriors
nba|Houston Rockets|HOU|Houston|Rockets
nba|Indiana Pacers|IND|Indiana|Pacers
nba|LA Clippers|LAC|LA|Clippers
nba|Los Angeles Lakers|LAL|Los Angeles|Lakers
nba|Memphis Grizzlies|MEM|Memphis|Grizzlies
nba|Miami Heat|MIA|Miami|Heat
nba|Milwaukee Bucks|MIL|Milwaukee|Bucks
nba|Minnesota Timberwolves|MIN|Minnesota|Timberwolves
nba|New Orleans Pelicans|NO|New Orleans|Pelicans
nba|New York Knicks|NY|New York|Knicks
nba|Oklahoma City Thunder|OKC|Oklahoma City|Thunder
nba|Orlando Magic|ORL|Orlando|Magic
nba|Philadelphia 76ers|PHI|Philadelphia|76ers
nba|Phoenix Suns|PHX|Phoenix|Suns
nba|Portland Trail Blazers|POR|Portland|Trail Blazers
nba|Sacramento Kings|SAC|Sacramento|Kings
nba|San Antonio Spurs|SA|San Antonio|Spurs
nba|Toronto Raptors|TOR|Toronto|Raptors
nba|Utah Jazz|UTAH|Utah|Jazz
nba|Washington Wizards|WSH|Washington|Wizards
nfl|Arizona Cardinals|ARI|Arizona|Cardinals
nfl|Atlanta Falcons|ATL|Atlanta|Falcons
nfl|Baltimore Ravens|BAL|Baltimore|Ravens
nfl|Buffalo Bills|BUF|Buffalo|Bills
nfl|Carolina Panthers|CAR|Carolina|Panthers
nfl|Chicago Bears|CHI|Chicago|Bears
nfl|Cincinnati Bengals|CIN|Cincinnati|Bengals
nfl|Cleveland Browns|CLE|Cleveland|Browns
nfl|Dallas Cowboys|DAL|Dallas|Cowboys
nfl|Denver Broncos|DEN|Denver|Broncos
nfl|Detroit Lions|DET|Detroit|Lions
nfl|Green Bay Packers|GB|Green Bay|Packers
nfl|Houston Texans|HOU|Houston|Texans
nfl|Indianapolis Colts|IND|Indianapolis|Colts
nfl|Jacksonville Jaguars|JAX|Jacksonville|Jaguars
nfl|Kansas City Chiefs|KC|Kansas City|Chiefs
nfl|Las Vegas Raiders|LV|Las Vegas|Raiders
nfl|Los Angeles Chargers|LAC|Los Angeles|Chargers
nfl|Los Angeles Rams|LAR|Los Angeles|Rams
nfl|Miami Dolphins|MIA|Miami|Dolphins
nfl|Minnesota Vikings|MIN|Minnesota|Vikings
nfl|New England Patriots|NE|New England|Patriots
nfl|New Orleans Saints|NO|New Orleans|Saints
nfl|New York Giants|NYG|New York|Giants
nfl|New York Jets|NYJ|New York|Jets
nfl|Philadelphia Eagles|PHI|Philadelphia|Eagles
nfl|Pittsburgh Steelers|PIT|Pittsburgh|Steelers
nfl|San Francisco 49ers|SF|San Francisco|49ers
nfl|Seattle Seahawks|SEA|Seattle|Seahawks
nfl|Tampa Bay Buccaneers|TB|Tampa Bay|Buccaneers
nfl|Tennessee Titans|TEN|Tennessee|Titans
nfl|Washington Commanders|WSH|Washington|Commanders
nhl|Anaheim Ducks|ANA|Anaheim|Ducks
nhl|Boston Bruins|BOS|Boston|Bruins
nhl|Buffalo Sabres|BUF|Buffalo|Sabres
nhl|Calgary Flames|CGY|Calgary|Flames
nhl|Carolina Hurricanes|CAR|Carolina|Hurricanes
nhl|Chicago Blackhawks|CHI|Chicago|Blackhawks
nhl|Colorado Avalanche|COL|Colorado|Avalanche
nhl|Columbus Blue Jackets|CBJ|Columbus|Blue Jackets
nhl|Dallas Stars|DAL|Dallas|Stars
nhl|Detroit Red Wings|DET|Detroit|Red Wings
nhl|Edmonton Oilers|EDM|Edmonton|Oilers
nhl|Florida Panthers|FLA|Florida|Panthers
nhl|Los Angeles Kings|LA|Los Angeles|Kings
nhl|Minnesota Wild|MIN|Minnesota|Wild
nhl|Montreal Canadiens|MTL|Montreal|Canadiens
nhl|Nashville Predators|NSH|Nashville|Predators
nhl|New Jersey Devils|NJ|New Jersey|Devils
nhl|New York Islanders|NYI|New York|Islanders
nhl|New York Rangers|NYR|New York|Rangers
nhl|Ottawa Senators|OTT|Ottawa|Senators
nhl|Philadelphia Flyers|PHI|Philadelphia|Flyers
nhl|Pittsburgh Penguins|PIT|Pittsburgh|Penguins
nhl|San Jose Sharks|SJ|San Jose|Sharks
nhl|Seattle Kraken|SEA|Seattle|Kraken
nhl|St. Louis Blues|STL|St. Louis|Blues
nhl|Tampa Bay Lightning|TB|Tampa Bay|Lightning
nhl|Toronto Maple Leafs|TOR|Toronto|Maple Leafs
nhl|Utah Mammoth|UTAH|Utah|Mammoth
nhl|Vancouver Canucks|VAN|Vancouver|Canucks
nhl|Vegas Golden Knights|VGK|Vegas|Golden Knights
nhl|Washington Capitals|WSH|Washington|Capitals
nhl|Winnipeg Jets|WPG|Winnipeg|Jets
mlb|Arizona Diamondbacks|ARI|Arizona|Diamondbacks
mlb|Athletics|ATH|Athletics|Athletics
mlb|Atlanta Braves|ATL|Atlanta|Braves
mlb|Baltimore Orioles|BAL|Baltimore|Orioles
mlb|Boston Red Sox|BOS|Boston|Red Sox
mlb|Chicago Cubs|CHC|Chicago|Cubs
mlb|Chicago White Sox|CHW|Chicago|White Sox
mlb|Cincinnati Reds|CIN|Cincinnati|Reds
mlb|Cleveland Guardians|CLE|Cleveland|Guardians
mlb|Colorado Rockies|COL|Colorado|Rockies
mlb|Detroit Tigers|DET|Detroit|Tigers
mlb|Houston Astros|HOU|Houston|Astros
mlb|Kansas City Royals|KC|Kansas City|Royals
mlb|Los Angeles Angels|LAA|Los Angeles|Angels
mlb|Los Angeles Dodgers|LAD|Los Angeles|Dodgers
mlb|Miami Marlins|MIA|Miami|Marlins
mlb|Milwaukee Brewers|MIL|Milwaukee|Brewers
mlb|Minnesota Twins|MIN|Minnesota|Twins
mlb|New York Mets|NYM|New York|Mets
mlb|New York Yankees|NYY|New York|Yankees
mlb|Philadelphia Phillies|PHI|Philadelphia|Phillies
mlb|Pittsburgh Pirates|PIT|Pittsburgh|Pirates
mlb|San Diego Padres|SD|San Diego|Padres
mlb|San Francisco Giants|SF|San Francisco|Giants
mlb|Seattle Mariners|SEA|Seattle|Mariners
mlb|St. Louis Cardinals|STL|St. Louis|Cardinals
mlb|Tampa Bay Rays|TB|Tampa Bay|Rays
mlb|Texas Rangers|TEX|Texas|Rangers
mlb|Toronto Blue Jays|TOR|Toronto|Blue Jays
mlb|Washington Nationals|WSH|Washington|Nationals
wnba|Atlanta Dream|ATL|Atlanta|Dream
wnba|Chicago Sky|CHI|Chicago|Sky
wnba|Dallas Wings|DAL|Dallas|Wings
wnba|Golden State Valkyries|GS|Golden State|Valkyries
wnba|Houston Comets|HOU|Houston|Comets
wnba|Indiana Fever|IND|Indiana|Fever
wnba|Las Vegas Aces|LV|Las Vegas|Aces
wnba|Los Angeles Sparks|LA|Los Angeles|Sparks
wnba|Minnesota Lynx|MIN|Minnesota|Lynx
wnba|New York Liberty|NY|New York|Liberty
wnba|Phoenix Mercury|PHX|Phoenix|Mercury
wnba|Portland Fire|POR|Portland|Fire
wnba|Seattle Storm|SEA|Seattle|Storm
wnba|Toronto Tempo|TOR|Toronto|Tempo
wnba|Washington Mystics|WSH|Washington|Mystics
"""

# How fans shorten a two-word city.
SHORT = {
    "Los Angeles": "LA",
    "LA": "LA",
    "New York": "NY",
    "San Francisco": "SF",
    "Kansas City": "KC",
    "Tampa Bay": "TB",
    "New Orleans": "NO",
    "Golden State": "GS",
    "Oklahoma City": "OKC",
    "Las Vegas": "LV",
}


def _league(sport):
    teams = [row.split("|")[1:] for row in _TABLE.strip().split("\n") if row.startswith(sport + "|")]
    # Pair the first half with the second, so clubs of one city (next to each other
    # alphabetically) play in different games and are both on the slate.
    half = len(teams) // 2
    pairs = [(teams[n], teams[n + half]) for n in range(half)]
    if len(teams) % 2:
        pairs.append((teams[-1], teams[0]))
    games = [
        {
            "event_id": f"{sport}{n}",
            "away": {"name": away[0], "abbreviation": away[1]},
            "home": {"name": home[0], "abbreviation": home[1]},
        }
        for n, (away, home) in enumerate(pairs)
    ]
    return teams, games


def _forms(name, abbreviation, location, nickname):
    forms = [name, f"{location} {nickname}", nickname, abbreviation, f"{abbreviation} {nickname}"]
    if location in SHORT:
        forms.append(f"{SHORT[location]} {nickname}")
    return forms


CASES = [
    (sport, team, form)
    for sport in ("nba", "nfl", "nhl", "mlb", "wnba")
    for team in _league(sport)[0]
    for form in _forms(*team)
]


@pytest.mark.parametrize("sport, team, form", CASES, ids=[f"{s}-{f}" for s, _t, f in CASES])
def test_every_form_a_fan_types_names_its_own_game_only(sport, team, form):
    _teams, games = _league(sport)
    own = [game["event_id"] for game in games if team[0] in (game["home"]["name"], game["away"]["name"])]
    assert [game["event_id"] for game in _games_of(form, games, sport)] == own


def _slate(*pairs):
    return [
        {"event_id": str(n), "away": {"name": away, "abbreviation": a}, "home": {"name": home, "abbreviation": h}}
        for n, ((away, a), (home, h)) in enumerate(pairs, 1)
    ]


@pytest.mark.parametrize(
    "sport, query, pairs, named",
    [
        # Another league's team of the same city is not this league's team.
        ("nba", "Los Angeles Rams", [(("Philadelphia 76ers", "PHI"), ("Los Angeles Lakers", "LAL"))], []),
        ("nfl", "Los Angeles Lakers", [(("Seattle Seahawks", "SEA"), ("Los Angeles Rams", "LAR"))], []),
        ("nba", "New York Giants", [(("San Antonio Spurs", "SA"), ("New York Knicks", "NY"))], []),
        ("nba", "Boston Bruins", [(("Detroit Pistons", "DET"), ("Boston Celtics", "BOS"))], []),
        # A city's other club, and the club itself in the forms fans use.
        ("nba", "OKC Thunder", [(("Detroit Pistons", "DET"), ("Oklahoma City Thunder", "OKC"))], ["1"]),
        (
            "nba",
            "LA Lakers",
            [
                (("Denver Nuggets", "DEN"), ("LA Clippers", "LAC")),
                (("Utah Jazz", "UTAH"), ("Los Angeles Lakers", "LAL")),
            ],
            ["2"],
        ),
        (
            "nba",
            "Los Angeles Clippers",
            [
                (("Denver Nuggets", "DEN"), ("LA Clippers", "LAC")),
                (("Utah Jazz", "UTAH"), ("Los Angeles Lakers", "LAL")),
            ],
            ["1"],
        ),
        ("nba", "the Sixers", [(("Philadelphia 76ers", "PHI"), ("Boston Celtics", "BOS"))], ["1"]),
        ("nba", "Philly 76ers", [(("Philadelphia 76ers", "PHI"), ("Boston Celtics", "BOS"))], ["1"]),
        ("nba", "Indy Pacers", [(("Detroit Pistons", "DET"), ("Indiana Pacers", "IND"))], ["1"]),
        ("nfl", "Indy Colts", [(("Houston Texans", "HOU"), ("Indianapolis Colts", "IND"))], ["1"]),
        ("nba", "Cavs", [(("Cleveland Cavaliers", "CLE"), ("Boston Celtics", "BOS"))], ["1"]),
        ("mlb", "Chicago White Sox", [(("Tampa Bay Rays", "TB"), ("Boston Red Sox", "BOS"))], []),
        (
            "mlb",
            "TB",
            [
                (("Tampa Bay Rays", "TB"), ("Boston Red Sox", "BOS")),
                (("Toronto Blue Jays", "TOR"), ("New York Yankees", "NYY")),
            ],
            ["1"],
        ),
        # Schools: one shared word is not the school.
        ("cbb", "Miami Hurricanes", [(("Wright State Raiders", "WRST"), ("Miami (OH) RedHawks", "M-OH"))], []),
        ("cbb", "South Carolina Gamecocks", [(("Duke Blue Devils", "DUKE"), ("North Carolina Tar Heels", "UNC"))], []),
        ("cbb", "Texas Tech Red Raiders", [(("Baylor Bears", "BAY"), ("Texas Longhorns", "TEX"))], []),
        ("cbb", "Virginia Tech Hokies", [(("Duke Blue Devils", "DUKE"), ("Virginia Cavaliers", "UVA"))], []),
        ("cfb", "Ohio State Buckeyes", [(("Ohio Bobcats", "OHIO"), ("Toledo Rockets", "TOL"))], []),
        ("cbb", "Miami Hurricanes", [(("Clemson Tigers", "CLEM"), ("Miami Hurricanes", "MIA"))], ["1"]),
    ],
)
def test_no_word_asked_is_dropped(sport, query, pairs, named):
    assert [game["event_id"] for game in _games_of(query, _slate(*pairs), sport)] == named
