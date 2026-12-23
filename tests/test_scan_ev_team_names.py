"""Which games a value scan's ``query`` names.

The scan keeps the base rule: the teams with every word asked, or else the teams with
its last word ("Indy Pacers" is the Pacers). The last word alone may name two clubs
("Sox"), so the clubs a query names by nickname ("CHW White Sox", "Thunder vs Lakers")
must each be a side of a game kept. Around one "vs", "v", "at" or "@", a side that names a
team as a whole rules out every game that team is not in ("Boston vs Lakers" is no game
unless they meet), and two sides naming teams must name both of a game's; a side that names
no team ("Philly", "LA") rules nothing out. The result is never more than the base rule.
"""

import pytest

from sports_skills.markets._connector import _games_of, _normalize_name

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
    forms = [name, f"{location} {nickname}", nickname, abbreviation, f"{abbreviation} {nickname}", f"the {nickname}"]
    forms.append(f"{location}'s {nickname}")
    if location in SHORT:
        forms.append(f"{SHORT[location]} {nickname}")
    return forms


# The other nicknames fans use, written out here rather than read from the code under test.
ALIASES = {
    "nba": {
        "cavs": "Cleveland Cavaliers",
        "mavs": "Dallas Mavericks",
        "wolves": "Minnesota Timberwolves",
        "okc": "Oklahoma City Thunder",
        "sixers": "Philadelphia 76ers",
        "blazers": "Portland Trail Blazers",
    },
    "nfl": {
        "jags": "Jacksonville Jaguars",
        "pats": "New England Patriots",
        "niners": "San Francisco 49ers",
        "bucs": "Tampa Bay Buccaneers",
    },
    "nhl": {
        "canes": "Carolina Hurricanes",
        "avs": "Colorado Avalanche",
        "habs": "Montreal Canadiens",
        "preds": "Nashville Predators",
        "pens": "Pittsburgh Penguins",
        "leafs": "Toronto Maple Leafs",
        "knights": "Vegas Golden Knights",
        "caps": "Washington Capitals",
    },
    "mlb": {"dbacks": "Arizona Diamondbacks", "jays": "Toronto Blue Jays", "nats": "Washington Nationals"},
}


def _base(query, games, last=True):
    """The rule before the guard: every word, or else (``last``) the last word."""
    words = _normalize_name(query).split()

    def named(team, asked):
        name = _normalize_name(team.get("name") or "").split()
        return asked == [_normalize_name(team.get("abbreviation") or "")] or set(asked) <= set(name)

    def of(asked):
        return [game for game in games if any(named(game[side], asked) for side in ("home", "away"))]

    return of(words) or (of(words[-1:]) if last else [])


def _halves(query):
    """The two sides of one "vs", "v", "at" or "@" (a leading "the" dropped), or None."""
    tokens = query.lower().replace("@", " at ").split()
    cuts = [n for n, token in enumerate(tokens) if token in ("vs", "vs.", "v", "at")]
    if len(cuts) != 1:
        return None
    halves = [_normalize_name(" ".join(half)).split() for half in (tokens[: cuts[0]], tokens[cuts[0] + 1 :])]
    return [half[1:] if half[:1] == ["the"] else half for half in halves]


def _named(half, teams, nicknames):
    """The league's teams a half names as a whole: name, code, city and nickname words, or a nickname.

    "Philly" or "LA" names none (Kalshi's table writes the Clippers' city "Los Angeles").
    """
    asked = f" {' '.join(half)} "
    found = {club for nickname, club in nicknames if f" {nickname} " in asked}
    for name, abbreviation, location, nickname in teams:
        words = _normalize_name(f"{'Los Angeles' if location == 'LA' else location} {nickname}").split()
        if half and (half in (_normalize_name(name).split(), [_normalize_name(abbreviation)]) or set(half) <= set(words)):
            found.add(name)
    return found


def _pair_keeps(game, halves, teams, nicknames):
    """A half naming teams vetoes a game none of them plays in; two halves need two sides."""
    sides = {game["home"]["name"], game["away"]["name"]}
    named = [_named(half, teams, nicknames) for half in halves]
    if any(teams_named and not teams_named & sides for teams_named in named):
        return False
    hit = [teams_named & sides for teams_named in named]
    return not (hit[0] and hit[1] and len(hit[0] | hit[1]) == 1)


def _queries(sport):
    """Every form of every team, and both teams of each game (and of two games that do not meet)."""
    teams, games = _league(sport)
    forms = {team[0]: _forms(*team) for team in teams}
    for team in teams:
        yield from forms[team[0]]
    for n, game in enumerate(games):
        home, away = forms[game["home"]["name"]], forms[game["away"]["name"]]
        rival = forms[games[(n + 1) % len(games)]["home"]["name"]]
        for first, second in ((away, home), (home, away), (home, rival)):
            for kind in range(4):
                for between in (" ", " vs ", " at ", " @ ", " v ", " vs. "):
                    yield f"{first[kind]}{between}{second[kind]}"
        # A city on one side, a nickname on the other ("Boston vs Lakers"), in both orders.
        city = {team[0]: team[2] for team in teams}
        for first, second in ((city[game["home"]["name"]], rival[2]), (city[game["away"]["name"]], home[2])):
            for between in (" vs ", " at ", " @ ", " v ", " vs. "):
                yield f"{first}{between}{second}"
                yield f"{second}{between}{first}"


@pytest.mark.parametrize("sport", ["nba", "nfl", "nhl", "mlb", "wnba"])
def test_a_query_drops_from_the_base_rule_only_games_a_club_it_names_is_not_in(sport):
    """The clubs a query names are those whose ESPN nickname it has as whole words.

    Each game the base rule found is kept when every such club is one of its sides,
    and dropped otherwise; with no such club the base rule stands.
    """
    teams, games = _league(sport)
    nicknames = [(_normalize_name(team[3]), team[0]) for team in teams] + list(ALIASES.get(sport, {}).items())
    wrong = []
    for query in _queries(sport):
        asked = f" {_normalize_name(query)} "
        clubs = {team for nickname, team in nicknames if f" {nickname} " in asked}
        base = _base(query, games)
        expected = base
        if clubs and not _base(query, games, last=False):
            expected = [g for g in base if all(team in (g["home"]["name"], g["away"]["name"]) for team in clubs)]
        halves = _halves(query)
        if halves and not _base(query, games, last=False):
            expected = [g for g in expected if _pair_keeps(g, halves, teams, nicknames)]
        got = _games_of(query, games, sport)
        if got != expected:
            wrong.append((query, [g["event_id"] for g in base], [g["event_id"] for g in got]))
    assert wrong == []


def _slate(*pairs):
    return [
        {"event_id": str(n), "away": _side(*away), "home": _side(*home)}
        for n, (away, home) in enumerate(pairs, 1)
    ]


def _side(name, abbreviation, location=None):
    return {"name": name, "abbreviation": abbreviation, **({"location": location} if location else {})}


RED = (("New York Yankees", "NYY"), ("Boston Red Sox", "BOS"))
WHITE = (("Detroit Tigers", "DET"), ("Chicago White Sox", "CHW"))
THUNDER = (("Detroit Pistons", "DET"), ("Oklahoma City Thunder", "OKC"))
LAKERS = (("Philadelphia 76ers", "PHI"), ("Los Angeles Lakers", "LAL"))
CLIPPERS = (("Los Angeles Lakers", "LAL"), ("LA Clippers", "LAC"))
WIZARDS = (("Washington Wizards", "WSH"), ("New York Knicks", "NY"))
RAMS = (("Los Angeles Rams", "LAR"), ("Seattle Seahawks", "SEA"))


@pytest.mark.parametrize(
    "sport, query, pairs, named",
    [
        # One club of the two the last word names.
        ("mlb", "the Red Sox", [RED, WHITE], ["1"]),
        ("mlb", "BOS Red Sox", [RED, WHITE], ["1"]),
        ("mlb", "the White Sox", [RED, WHITE], ["2"]),
        ("mlb", "Chicago White Sox", [RED], []),
        ("mlb", "Boston Red Sox", [WHITE], []),
        ("mlb", "the Sox", [RED, WHITE], ["1", "2"]),
        # A club asked by its nickname must be a side, whatever its city or code.
        ("mlb", "CHW White Sox", [RED], []),
        ("mlb", "Chicago's White Sox", [RED], []),
        ("mlb", "CHW Sox", [RED], ["1"]),
        # With no nickname asked, the one club every word belongs to.
        ("mlb", "BOS Sox", [RED, WHITE], ["1"]),
        ("mlb", "the Chicago Sox", [RED, WHITE], ["2"]),
        # A club asked by another nickname fans use must be a side too.
        ("nba", "Cavs vs Celtics", [(("Cleveland Cavaliers", "CLE"), ("Boston Celtics", "BOS"))], ["1"]),
        (
            "nba",
            "Cavs vs Celtics",
            [
                (("Chicago Bulls", "CHI"), ("Cleveland Cavaliers", "CLE")),
                (("Miami Heat", "MIA"), ("Boston Celtics", "BOS")),
            ],
            [],
        ),
        ("nba", "Mavs at Warriors", [(("Dallas Mavericks", "DAL"), ("Golden State Warriors", "GS"))], ["1"]),
        ("nba", "Mavs at Warriors", [(("Denver Nuggets", "DEN"), ("Golden State Warriors", "GS"))], []),
        ("mlb", "D-backs Padres", [(("Arizona Diamondbacks", "ARI"), ("San Diego Padres", "SD"))], ["1"]),
        ("mlb", "D-backs Padres", [(("Colorado Rockies", "COL"), ("San Diego Padres", "SD"))], []),
        # Two clubs that both play, but not each other, are no game.
        ("nba", "Thunder vs Lakers", [THUNDER, LAKERS], []),
        ("nba", "Lakers vs Thunder", [THUNDER, LAKERS], []),
        ("nba", "Lakers vs Knicks", [LAKERS, WIZARDS], []),
        ("nba", "Knicks vs Lakers", [LAKERS, WIZARDS], []),
        (
            "nfl",
            "Chicago Bears vs Los Angeles Rams",
            [(("Green Bay Packers", "GB"), ("Chicago Bears", "CHI")), RAMS],
            [],
        ),
        (
            "nfl",
            "Los Angeles Rams vs Chicago Bears",
            [(("Green Bay Packers", "GB"), ("Chicago Bears", "CHI")), RAMS],
            [],
        ),
        ("nba", "Lakers Clippers", [LAKERS, (("Denver Nuggets", "DEN"), ("LA Clippers", "LAC"))], []),
        ("nba", "Lakers Clippers", [LAKERS, CLIPPERS], ["2"]),
        # A name every word matches is kept, even when the club's table name is newer.
        ("nhl", "Utah", [(("Vegas Golden Knights", "VGK"), ("Utah Hockey Club", "UTA"))], ["1"]),
        # The forms fans type, both teams of a game in either order, as before.
        ("nba", "OKC Thunder", [THUNDER], ["1"]),
        ("nba", "Oklahoma City's Thunder", [THUNDER], ["1"]),
        ("nba", "LA Lakers", [LAKERS], ["1"]),
        ("nba", "NYK Knicks", [WIZARDS], ["1"]),
        ("nba", "DC Wizards", [WIZARDS], ["1"]),
        ("nba", "Indy Pacers", [(("Detroit Pistons", "DET"), ("Indiana Pacers", "IND"))], ["1"]),
        ("nba", "Pistons vs Thunder", [THUNDER], ["1"]),
        ("nba", "Thunder vs Pistons", [THUNDER], ["1"]),
        ("nba", "76ers Lakers", [LAKERS], ["1"]),
        ("nba", "Lakers 76ers", [LAKERS], ["1"]),
        ("nba", "Lakers vs Clippers", [CLIPPERS], ["1"]),
        ("nba", "Clippers vs Lakers", [CLIPPERS], ["1"]),
        ("nfl", "Rams vs Seahawks", [RAMS], ["1"]),
        ("nfl", "Seahawks vs Rams", [RAMS], ["1"]),
        # Another league's team, or another school, is no game.
        ("nba", "Los Angeles Rams", [LAKERS], []),
        ("nfl", "Los Angeles Lakers", [RAMS], []),
        ("nba", "New York Giants", [WIZARDS], []),
        ("nba", "Boston Bruins", [(("Detroit Pistons", "DET"), ("Boston Celtics", "BOS"))], []),
        ("cbb", "Miami Hurricanes", [(("Wright State Raiders", "WRST"), ("Miami (OH) RedHawks", "M-OH"))], []),
        ("cfb", "Ohio State Buckeyes", [(("Ohio Bobcats", "OHIO"), ("Toledo Rockets", "TOL"))], []),
    ],
)
def test_the_games_a_query_names(sport, query, pairs, named):
    assert [game["event_id"] for game in _games_of(query, _slate(*pairs), sport)] == named


@pytest.mark.parametrize("between", [" ", " vs ", " at ", " @ "])
@pytest.mark.parametrize("first, second", [("Pistons", "Thunder"), ("Thunder", "Pistons")])
def test_two_clubs_that_meet_name_their_game(first, second, between):
    games = _slate(THUNDER, LAKERS, CLIPPERS)
    assert [game["event_id"] for game in _games_of(f"{first}{between}{second}", games, "nba")] == ["1"]


CELTICS = (("Miami Heat", "MIA"), ("Boston Celtics", "BOS"))


@pytest.mark.parametrize("between", [" vs ", " vs. ", " v ", " at ", " @ "])
@pytest.mark.parametrize(
    "first, second, named",
    [
        # A city on one side, a nickname on the other: no game unless the two meet.
        ("Boston", "Lakers", []),
        ("Lakers", "Boston", []),
        ("Philadelphia", "Celtics", []),
        ("Boston", "Heat", ["1"]),
        ("Miami", "Boston", ["1"]),
        ("Philadelphia", "Lakers", ["2"]),
        ("Los Angeles", "76ers", ["2"]),
        # Kalshi's code for a club is one of its names.
        ("WAS", "Raptors", ["3"]),
    ],
)
def test_each_side_of_a_vs_names_a_team_of_the_game(between, first, second, named):
    games = _slate(CELTICS, LAKERS, (("Toronto Raptors", "TOR"), ("Washington Wizards", "WSH")))
    assert [game["event_id"] for game in _games_of(f"{first}{between}{second}", games, "nba")] == named


GSW = (("Golden State Warriors", "GS"), ("Denver Nuggets", "DEN"))


@pytest.mark.parametrize(
    "sport, query, pairs, named",
    [
        # A side the scan does not know as a team rules nothing out, as before.
        ("nba", "Philly vs Lakers", [CELTICS, LAKERS], ["2"]),
        ("nba", "LA vs 76ers", [CELTICS, LAKERS], ["2"]),
        ("nba", "L.A. vs 76ers", [CELTICS, LAKERS], ["2"]),
        ("nfl", "LA vs Seahawks", [RAMS], ["1"]),
        ("nba", "the GSW vs Nuggets", [GSW], ["1"]),
        # Kalshi's code names its club, which then rules out a game it is not in.
        ("nba", "GSW vs Celtics", [CELTICS, GSW], []),
        # A side names a club of the league even when it does not play that day.
        ("nba", "Boston vs Lakers", [LAKERS], []),
        ("nba", "the Boston vs Lakers", [LAKERS], []),
        ("nba", "BOS Celtics vs Lakers", [LAKERS], []),
        # A club's ESPN name is not a word of a city: "LA" is not the Clippers.
        ("nba", "LA vs 76ers", [CELTICS, LAKERS, (("Denver Nuggets", "DEN"), ("LA Clippers", "LAC"))], ["2"]),
        # A school is named by some of its words; "A&T" is not "at".
        # A school's code names no one school: "Ohio" leaves Miami (OH) at Toledo, as before.
        ("cfb", "Ohio vs Toledo", [(("Ohio Bobcats", "OHIO"), ("Kent State Golden Flashes", "KENT")), (("Miami (OH) RedHawks", "M-OH"), ("Toledo Rockets", "TOL"))], ["2"]),
        (
            "cbb",
            "North Carolina A&T vs Howard",
            [
                (("Howard Bison", "HOW", "Howard"), ("Morgan State Bears", "MORG", "Morgan State")),
                (("North Carolina A&T Aggies", "NCAT", "North Carolina A&T"), ("Elon Phoenix", "ELON", "Elon")),
            ],
            [],
        ),
        ("cfb", "WSU vs Washington State Cougars", [(("Washington Huskies", "WASH"), ("Washington State Cougars", "WSU"))], ["1"]),
        ("cbb", "Murray St vs Mountaineers", [(("Murray State Racers", "MUR"), ("Mount St. Mary's Mountaineers", "MSM"))], ["1"]),
        ("cfb", "Washington St vs Bears", [(("Washington St. Louis Bears", "WUSL"), ("Washington State Cougars", "WSU"))], ["1"]),
        # Two sides naming teams name both teams of the game.
        ("nba", "Los Angeles vs Lakers", [CLIPPERS], ["1"]),
        ("nba", "Boston vs Celtics", [CELTICS], []),
        ("nba", "GSW vs Warriors", [GSW], []),
        ("nba", "BOS Celtics vs Boston", [CELTICS], []),
        # Two separators: the rules before stand.
        ("nba", "Boston at Philadelphia vs Lakers", [CELTICS, LAKERS], ["2"]),
    ],
)
def test_a_side_rules_out_only_the_games_its_team_is_not_in(sport, query, pairs, named):
    assert [game["event_id"] for game in _games_of(query, _slate(*pairs), sport)] == named


@pytest.mark.parametrize(
    "sport, query, pairs, named",
    [
        # "A&T", "(OH)" and "&" inside a name are not a "vs".
        ("cbb", "North Carolina A&T vs Howard", [(("Howard Bison", "HOW"), ("North Carolina A&T Aggies", "NCAT"))], ["1"]),
        ("cbb", "NC A&T Aggies vs Howard", [(("Howard Bison", "HOW"), ("North Carolina A&T Aggies", "NCAT"))], ["1"]),
        (
            "cbb",
            "NC A&T Aggies",
            [
                (("Howard Bison", "HOW"), ("North Carolina A&T Aggies", "NCAT")),
                (("Alabama Crimson Tide", "ALA"), ("Texas A&M Aggies", "TA&M")),
            ],
            ["1", "2"],
        ),
        ("cbb", "Miami (OH) at Toledo", [(("Miami (OH) RedHawks", "M-OH"), ("Toledo Rockets", "TOL"))], ["1"]),
        ("cfb", "Texas A&M v LSU", [(("LSU Tigers", "LSU"), ("Texas A&M Aggies", "TA&M"))], ["1"]),
        ("epl", "Brighton & Hove Albion vs Arsenal", [(("Arsenal", "ARS"), ("Brighton & Hove Albion", "BHA"))], ["1"]),
        ("epl", "Brighton & Hove Albion v Chelsea", [(("Arsenal", "ARS"), ("Brighton & Hove Albion", "BHA"))], []),
    ],
)
def test_a_name_with_a_and_or_brackets_is_not_split(sport, query, pairs, named):
    assert [game["event_id"] for game in _games_of(query, _slate(*pairs), sport)] == named


_KEYS = ("name", "abbreviation", "location", "mascot", "short_name")


def _espn(event_id, away, home):
    return {"event_id": event_id, "away": dict(zip(_KEYS, away)), "home": dict(zip(_KEYS, home))}


# Rows as ESPN gives them on those dates.
_JAN16 = [
    _espn("401917616", ("Saint Mary's Gaels", "SMC", "Saint Mary's", "Gaels", "Saint Mary's"), ("Pepperdine Waves", "PEPP", "Pepperdine", "Waves", "Pepperdine")),
    _espn("401920934", ("Fairfield Stags", "FAIR", "Fairfield", "Stags", "Fairfield"), ("Mount St. Mary's Mountaineers", "MSM", "Mount St. Mary's", "Mountaineers", "Mount St Marys")),
    _espn("401902336", ("Ole Miss Rebels", "MISS", "Ole Miss", "Rebels", "Ole Miss"), ("Auburn Tigers", "AUB", "Auburn", "Tigers", "Auburn")),
    _espn("401902339", ("Mississippi State Bulldogs", "MSST", "Mississippi State", "Bulldogs", "Mississippi St"), ("Georgia Bulldogs", "UGA", "Georgia", "Bulldogs", "Georgia")),
]
_DEC22 = [
    _espn("401917585", ("Harvard Crimson", "HARV", "Harvard", "Crimson", "Harvard"), ("Saint Mary's Gaels", "SMC", "Saint Mary's", "Gaels", "Saint Mary's")),
    _espn("401926156", ("Saint Mary of the Woods Pomeroys", "SMWC", "Saint Mary of the Woods", "Pomeroys", "St Mary's"), ("Southeast Missouri State Redhawks", "SEMO", "Southeast Missouri State", "Redhawks", "SE Missouri")),
    _espn("401917179", ("Saint Joseph's Hawks", "JOES", "Saint Joseph's", "Hawks", "Saint Joseph's"), ("Penn State Nittany Lions", "PSU", "Penn State", "Nittany Lions", "Penn State")),
]
_OCT3 = [
    _espn("401858252", ("Syracuse Orange", "SYR", "Syracuse", "Orange", "Syracuse"), ("UConn Huskies", "CONN", "UConn", "Huskies", "UConn")),
    _espn("401867899", ("Wagner Seahawks", "WAG", "Wagner", "Seahawks", "Wagner"), ("Central Connecticut Blue Devils", "CCSU", "Central Connecticut", "Blue Devils", "C Connecticut")),
]
_MAR6 = [
    _espn("401918251", ("Duke Blue Devils", "DUKE", "Duke", "Blue Devils", "Duke"), ("North Carolina Tar Heels", "UNC", "North Carolina", "Tar Heels", "North Carolina")),
    _espn("401927328", ("Duquesne Dukes", "DUQ", "Duquesne", "Dukes", "Duquesne"), ("Davidson Wildcats", "DAV", "Davidson", "Wildcats", "Davidson")),
]
_NOV28 = [
    _espn("401858312", ("Duke Blue Devils", "DUKE", "Duke", "Blue Devils", "Duke"), ("Wake Forest Demon Deacons", "WAKE", "Wake Forest", "Demon Deacons", "Wake Forest")),
    _espn("401869947", ("Coastal Carolina Chanticleers", "CCU", "Coastal Carolina", "Chanticleers", "Coastal"), ("James Madison Dukes", "JMU", "James Madison", "Dukes", "James Madison")),
]
_SPARKS = [
    _espn("401857075", ("Los Angeles Sparks", "LA"), ("Chicago Sky", "CHI")),
    _espn("401857076", ("Connecticut Sun", "CON"), ("Phoenix Mercury", "PHX")),
]
_MIAMIS = [
    _espn("401918139", ("Virginia Cavaliers", "UVA", "Virginia", "Cavaliers", "Virginia"), ("Miami Hurricanes", "MIA", "Miami", "Hurricanes", "Miami")),
    _espn("401911096", ("Miami (OH) RedHawks", "M-OH", "Miami (OH)", "RedHawks", "Miami OH"), ("Kent State Golden Flashes", "KENT", "Kent State", "Golden Flashes", "Kent State")),
]
_DEC26 = [
    _espn("401910187", ("Portland Trail Blazers", "POR", "Portland", "Trail Blazers", "Trail Blazers"), ("Washington Wizards", "WSH", "Washington", "Wizards", "Wizards")),
    _espn("401910194", ("Memphis Grizzlies", "MEM", "Memphis", "Grizzlies", "Grizzlies"), ("LA Clippers", "LAC", "LA", "Clippers", "Clippers")),
]
_DEC25 = [
    _espn("401909098", ("Miami Heat", "MIA", "Miami", "Heat", "Heat"), ("Boston Celtics", "BOS", "Boston", "Celtics", "Celtics")),
    _espn("401909101", ("Denver Nuggets", "DEN", "Denver", "Nuggets", "Nuggets"), ("Golden State Warriors", "GS", "Golden State", "Warriors", "Warriors")),
]
_DEC29 = [
    _espn("401921824", ("South Carolina State Bulldogs", "SCST", "South Carolina State", "Bulldogs", "SC State"), ("South Carolina Gamecocks", "SC", "South Carolina", "Gamecocks", "South Carolina")),
]
_CHARGERS = [
    _espn("401873150", ("Los Angeles Chargers", "LAC"), ("Miami Dolphins", "MIA")),
    _espn("401873152", ("Tennessee Titans", "TEN"), ("Las Vegas Raiders", "LV")),
]


@pytest.mark.parametrize(
    "sport, slate, query, named",
    [
        # Words of a longer name are not that name: St. Mary's is not Mount St. Mary's.
        ("cbb", _JAN16, "St. Mary's vs Pepperdine", ["401917616"]),
        ("cbb", _JAN16, "St Mary's vs Pepperdine", ["401917616"]),
        ("cbb", _JAN16, "Pepperdine @ St. Mary's", ["401917616"]),
        ("cbb", _JAN16, "Saint Mary's vs Pepperdine", ["401917616"]),
        # Another school's short name is "St Mary's": it does not rule out the game of Saint Mary's.
        ("cbb", _DEC22, "St. Mary's vs Harvard", ["401917585"]),
        ("cbb", _DEC22, "Harvard at St Mary's", ["401917585"]),
        ("cbb", _DEC22, "St. Mary's vs SE Missouri", ["401926156"]),
        ("cbb", _DEC22, "St. Joseph's vs Penn State", ["401917179"]),
        ("cbb", _DEC22, "St. Mary's vs Penn State", []),
        # Connecticut is not Central Connecticut, Mississippi is not Mississippi State.
        ("cfb", _OCT3, "Connecticut at Syracuse", ["401858252"]),
        ("cbb", _JAN16, "Mississippi vs Auburn", ["401902336"]),
        # A possessive is the team: "LA's" is LA, not Las Vegas; "Duke's" is Duke, not the Dukes.
        ("wnba", _SPARKS, "LA's vs Chicago Sky", ["401857075"]),
        ("nfl", _CHARGERS, "LA's vs Miami Dolphins", ["401873150"]),
        ("cbb", _MAR6, "Duke's vs North Carolina", ["401918251"]),
        ("cbb", _MAR6, "Duke\u2019s @ North Carolina", ["401918251"]),
        ("cfb", _NOV28, "Duke's vs Wake Forest", ["401858312"]),
        # A whole name still rules out the games its team is not in.
        ("cbb", _JAN16, "Saint Mary's vs Auburn", []),
        ("cbb", _JAN16, "Mount St. Mary's vs Pepperdine", []),
        ("cbb", _JAN16, "Mississippi State vs Auburn", []),
        ("cbb", _JAN16, "Mississippi St vs Auburn", []),
        ("cfb", _OCT3, "Central Connecticut vs Syracuse", []),
        ("cbb", _MAR6, "Duquesne vs North Carolina", []),
        ("cbb", _MAR6, "Dukes vs North Carolina", []),
        ("nfl", _CHARGERS, "Las Vegas vs Miami Dolphins", []),
        ("cbb", _MAR6, "Duke's vs Davidson", ["401927328"]),
        ("nba", _DEC25, "Boston's vs Celtics", []),
        # "Tar Heel's" is no name with an "'s", so it does not rule out games as "Tar Heels" would.
        ("cbb", _MAR6, "Tar Heel's vs Davidson", ["401927328"]),
        ("cbb", _MIAMIS, "Miami's vs Kent State", ["401911096"]),
        ("nba", _DEC25, "LA Lakers vs Celtics", []),
        # A whole name of one school leaves a school it is a word of ("Miami" of Miami (OH)).
        ("cbb", _MIAMIS, "Miami vs Kent State", ["401911096"]),
        # ESPN's "LA" of the Clippers is no one club, and a side that is no whole name is not a second name.
        ("nba", _DEC26, "LA vs Wizards", ["401910187"]),
        ("nba", _DEC25, "Golden vs Warriors", ["401909101"]),
        # A code of one side that is also a word of the other side's name is not the same team twice.
        ("cbb", _DEC29, "SC vs South Carolina Gamecocks", ["401921824"]),
        ("cbb", _DEC29, "South Carolina Gamecocks @ SC", ["401921824"]),
        ("cbb", _DEC29, "SC vs South Carolina", ["401921824"]),
    ],
)
def test_a_side_rules_games_out_only_by_a_whole_name(sport, slate, query, named):
    assert [game["event_id"] for game in _games_of(query, slate, sport)] == named


def _pair(*rows):
    return [_espn(event_id, away, home) for event_id, (away, home) in rows]


_SC = ("South Carolina Gamecocks", "SC", "South Carolina", "Gamecocks", "South Carolina")
_USC = ("USC Trojans", "USC", "USC", "Trojans", "USC")
_OHIO_STATE = ("Ohio State Buckeyes", "OSU", "Ohio State", "Buckeyes", "Ohio State")
_OKLAHOMA_STATE = ("Oklahoma State Cowboys", "OKST", "Oklahoma State", "Cowboys", "Oklahoma St")
_MICHIGAN = ("Michigan Wolverines", "MICH", "Michigan", "Wolverines", "Michigan")
_MICHIGAN_STATE = ("Michigan State Spartans", "MSU", "Michigan State", "Spartans", "Michigan St")
_BOSTON_U = ("Boston University Terriers", "BU", "Boston University", "Terriers", "Boston U")
_ARMY = ("Army Black Knights", "ARMY", "Army", "Black Knights", "Army")


# A code or short word several schools are written by ("USC", "OSU", "MSU", "BU", "NU",
# "OU", "CSU", "Jax") rules out no game, though one school on the slate has it as its code.
@pytest.mark.parametrize(
    "sport, query, rows, named",
    [
        ("cfb", "USC vs Clemson", [("401856764", (_SC, ("Clemson Tigers", "CLEM", "Clemson", "Tigers", "Clemson"))), ("401858543", (_USC, ("UCLA Bruins", "UCLA", "UCLA", "Bruins", "UCLA")))], ["401856764"]),
        ("cfb", "SC vs Washington", [("401858478", (("Washington Huskies", "WASH", "Washington", "Huskies", "Washington"), _USC)), ("401856709", (("Kentucky Wildcats", "UK", "Kentucky", "Wildcats", "Kentucky"), _SC))], ["401858478"]),
        ("cbb", "USC vs Missouri", [("401902337", (_SC, ("Missouri Tigers", "MIZ", "Missouri", "Tigers", "Missouri"))), ("401921860", (("Wisconsin Badgers", "WIS", "Wisconsin", "Badgers", "Wisconsin"), _USC))], ["401902337"]),
        ("cfb", "OSU vs Kansas", [("401856877", (("Kansas Jayhawks", "KU", "Kansas", "Jayhawks", "Kansas"), _OKLAHOMA_STATE)), ("401858540", (_MICHIGAN, _OHIO_STATE))], ["401856877"]),
        ("cfb", "OSU vs Fresno State", [("401860927", (("Oregon State Beavers", "ORST", "Oregon State", "Beavers", "Oregon St"), ("Fresno State Bulldogs", "FRES", "Fresno State", "Bulldogs", "Fresno St"))), ("401858540", (_MICHIGAN, _OHIO_STATE))], ["401860927"]),
        ("cfb", "MSU vs Liberty", [("401871063", (("Liberty Flames", "LIB", "Liberty", "Flames", "Liberty"), ("Missouri State Bears", "MOST", "Missouri State", "Bears", "Missouri St"))), ("401858542", (_MICHIGAN_STATE, ("Rutgers Scarlet Knights", "RUTG", "Rutgers", "Scarlet Knights", "Rutgers")))], ["401871063"]),
        ("cbb", "MSU vs Georgia", [("401902339", (("Mississippi State Bulldogs", "MSST", "Mississippi State", "Bulldogs", "Mississippi St"), ("Georgia Bulldogs", "UGA", "Georgia", "Bulldogs", "Georgia"))), ("401921921", (("Oregon Ducks", "ORE", "Oregon", "Ducks", "Oregon"), _MICHIGAN_STATE))], ["401902339"]),
        ("cbb", "BU vs UCF", [("401922707", (("UCF Knights", "UCF", "UCF", "Knights", "UCF"), ("Baylor Bears", "BAY", "Baylor", "Bears", "Baylor"))), ("401923412", (_BOSTON_U, _ARMY))], ["401922707"]),
        ("cbb", "BU vs Xavier", [("401920636", (("Xavier Musketeers", "XAV", "Xavier", "Musketeers", "Xavier"), ("Butler Bulldogs", "BTLR", "Butler", "Bulldogs", "Butler"))), ("401923412", (_BOSTON_U, _ARMY))], ["401920636"]),
        ("cbb", "NU vs Iowa", [("401921922", (("Iowa Hawkeyes", "IOWA", "Iowa", "Hawkeyes", "Iowa"), ("Nebraska Cornhuskers", "NEB", "Nebraska", "Cornhuskers", "Nebraska"))), ("401921923", (("Rutgers Scarlet Knights", "RUTG", "Rutgers", "Scarlet Knights", "Rutgers"), ("Northwestern Wildcats", "NU", "Northwestern", "Wildcats", "Northwestern")))], ["401921922"]),
        ("cbb", "OU vs EMU", [("401911098", (("Eastern Michigan Eagles", "EMU", "Eastern Michigan", "Eagles", "E Michigan"), ("Ohio Bobcats", "OHIO", "Ohio", "Bobcats", "Ohio"))), ("401902342", (("Oklahoma Sooners", "OU", "Oklahoma", "Sooners", "Oklahoma"), ("Texas Longhorns", "TEX", "Texas", "Longhorns", "Texas")))], ["401911098"]),
        ("cbb", "CSU vs UC Irvine", [("401917457", (("Cal State Northridge Matadors", "CSUN", "Cal State Northridge", "Matadors", "CSU Northridge"), ("UC Irvine Anteaters", "UCI", "UC Irvine", "Anteaters", "UC Irvine"))), ("401927791", (("Oregon State Beavers", "ORST", "Oregon State", "Beavers", "Oregon St"), ("Colorado State Rams", "CSU", "Colorado State", "Rams", "Colorado St")))], ["401917457"]),
        ("cbb", "Jax vs Sam Houston", [("401905627", (("Jacksonville State Gamecocks", "JXST", "Jacksonville State", "Gamecocks", "Jax State"), ("Sam Houston Bearkats", "SHSU", "Sam Houston", "Bearkats", "Sam Houston"))), ("401905414", (("Jacksonville Dolphins", "JAX", "Jacksonville", "Dolphins", "Jacksonville"), ("West Florida Argonauts", "UWF", "West Florida", "Argonauts", "West Florida")))], ["401905627"]),
        # A school's whole name still rules out the games it is not in.
        ("cfb", "South Carolina vs Washington", [("401858478", (("Washington Huskies", "WASH", "Washington", "Huskies", "Washington"), _USC)), ("401856709", (("Kentucky Wildcats", "UK", "Kentucky", "Wildcats", "Kentucky"), _SC))], []),
        ("cfb", "Ohio State vs Kansas", [("401856877", (("Kansas Jayhawks", "KU", "Kansas", "Jayhawks", "Kansas"), _OKLAHOMA_STATE)), ("401858540", (_MICHIGAN, _OHIO_STATE))], []),
        ("cbb", "Boston University vs Xavier", [("401920636", (("Xavier Musketeers", "XAV", "Xavier", "Musketeers", "Xavier"), ("Butler Bulldogs", "BTLR", "Butler", "Bulldogs", "Butler"))), ("401923412", (_BOSTON_U, _ARMY))], []),
    ],
)
def test_a_code_schools_share_rules_out_no_game(sport, query, rows, named):
    assert [game["event_id"] for game in _games_of(query, _pair(*rows), sport)] == named
