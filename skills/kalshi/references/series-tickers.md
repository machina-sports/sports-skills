# Sport Codes & Series Tickers

## Sport Codes (use with search_markets, get_todays_events)

### US Sports

| Sport | Code | Series Ticker(s) |
|---|---|---|
| NBA | `nba` | KXNBA, KXNBAGAME, KXNBASPREAD, KXNBATOTAL, KXNBATEAMTOTAL, KXNBAPTS, KXNBAPRA, KXNBAREB, KXNBAAST, KXNBA3PT, KXNBAEAST, KXNBAWEST, KXNBAMVP |
| NFL | `nfl` | KXNFLGAME, KXNFLSPREAD, KXNFLTOTAL, KXNFLTEAMTOTAL, KXNFLANYTD, KXNFL1HWINNER, KXNFL2HWINNER, KXSB, KXNFLAFCCHAMP, KXNFLNFCCHAMP, KXNFLMVP |
| MLB | `mlb` | KXMLB, KXMLBGAME, KXMLBSPREAD, KXMLBTOTAL, KXMLBTEAMTOTAL, KXMLBHR, KXMLB1H |
| NHL | `nhl` | KXNHL, KXNHLGAME, KXNHLSPREAD, KXNHLTOTAL, KXNHLTEAMTOTAL, KXNHLPTS, KXNHLGOAL |
| WNBA | `wnba` | KXWNBA, KXWNBAGAME, KXWNBASPREAD, KXWNBATOTAL, KXWNBAPTS |
| College Football | `cfb` | KXNCAAFGAME, KXNCAAFSPREAD, KXNCAAFTOTAL, KXNCAAF |
| College Basketball | `cbb` | KXNCAAMBGAME, KXNCAAMBSPREAD, KXNCAAMBTOTAL, KXMARMAD |

### Football

| League | Code | Series Ticker(s) |
|---|---|---|
| English Premier League | `epl` | KXEPLGAME, KXEPLTOTAL, KXEPLBTTS, KXEPLSPREAD, KXEPLGOAL, KXPREMIERLEAGUE |
| Champions League | `ucl` | KXUCLGAME, KXUCLTOTAL, KXUCLBTTS, KXUCL |
| La Liga | `laliga` | KXLALIGAGAME, KXLALIGATOTAL, KXLALIGABTTS, KXLALIGA |
| Bundesliga | `bundesliga` | KXBUNDESLIGAGAME, KXBUNDESLIGATOTAL, KXBUNDESLIGABTTS, KXBUNDESLIGA |
| Serie A | `seriea` | KXSERIEAGAME, KXSERIEATOTAL, KXSERIEABTTS, KXSERIEA |
| Ligue 1 | `ligue1` | KXLIGUE1GAME, KXLIGUE1TOTAL, KXLIGUE1BTTS, KXLIGUE1 |
| MLS | `mls` | KXMLSGAME, KXMLSCUP |
| All of the above | `football` | Each league's game series, then its champion series |
| FIFA World Cup 2026 | `worldcup` | KXMENWORLDCUP, KXWCGAME, KXWCGROUPQUAL, KXWCGROUPORDER, KXWCSTAGE, KXWCHOSTSTAGE, KXWCBESTHOST, KXWCNOEURSA, KXWCREGIONKO, KXWCEVERYTEAMGOAL |

### Motorsport

| Series | Code | Series Tickers |
|---|---|---|
| Formula 1 | `f1` | KXF1, KXF1CONSTRUCTORS, KXF1RACE, KXF1RACEPODIUM, KXF1TOP5, KXF1TOP10, KXF1FASTLAP, KXF1TOPCONSTRUCTOR, KXF1POLE, KXF1H2H, KXF1RACESPRINT, KXF1SPRINTPOLE |

Use `get_sports_config()` to see all available codes.

**Football leagues have multiple series per league.** The `sport` parameter queries all of them automatically. For example, `search_markets(sport='epl')` queries KXEPLGAME, KXEPLTOTAL, KXEPLBTTS, KXEPLSPREAD, KXEPLGOAL, and KXPREMIERLEAGUE in one call.

## Other Football Series Tickers (raw API only)

**Note:** On Kalshi's API, "Football" = American Football (NFL). Football leagues are categorized under "Soccer" in Kalshi's taxonomy.

| League | Series Ticker | Notes |
|---|---|---|
| FA Cup | `KXFACUP` | Futures |
| Europa League | `KXUEL` | Futures |
| Conference League | `KXUECL` | Futures |

Not all football leagues have futures/winner markets. Use `get_sports_filters()` to discover all available competitions.
