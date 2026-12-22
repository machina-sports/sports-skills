# Kalshi — API Reference

## Sport-Aware Commands

| Command | Required | Optional | Description |
|---|---|---|---|
| `get_sports_config` | | | Available sport codes and series tickers |
| `get_todays_events` | sport | limit | Today's events for a sport with nested markets |
| `search_markets` | | sport, query, status, limit | Find markets by sport and/or keyword |
| `get_esports_odds` | | game, status, limit | Esports implied probabilities (game: cs2/lol/dota2). Prices in cents (0-100) like other commands; adds `implied_probability` (0-1) and `decimal_odds` |

## Raw API Commands

| Command | Required | Optional | Description |
|---|---|---|---|
| `get_exchange_status` | | | Exchange trading status |
| `get_exchange_schedule` | | | Operating hours |
| `get_series_list` | | category, tags | All series (leagues) |
| `get_series` | series_ticker | | Series details |
| `get_events` | | limit, cursor, status, series_ticker, with_nested_markets | Event listing |
| `get_event` | event_ticker | with_nested_markets | Event details |
| `get_markets` | | limit, cursor, event_ticker, series_ticker, status, tickers | Market listing |
| `get_market` | ticker | | Market details |
| `get_market_orderbook` | ticker | depth | Order book — yes/no bid depth (dollar-string levels) |
| `get_trades` | | limit, cursor, ticker, min_ts, max_ts | Recent trades |
| `get_market_candlesticks` | series_ticker, ticker, start_ts, end_ts, period_interval | | OHLC data |
| `get_sports_filters` | | | Filter categories |

## Sport Codes

### US Sports

| Sport | Code | Series Ticker |
|---|---|---|
| NBA | `nba` | KXNBA, KXNBAGAME, KXNBASPREAD, KXNBATOTAL, KXNBATEAMTOTAL, KXNBAPTS, KXNBAPRA, KXNBAREB, KXNBAAST, KXNBA3PT, KXNBAEAST, KXNBAWEST, KXNBAMVP |
| NFL | `nfl` | KXNFLGAME, KXNFLSPREAD, KXNFLTOTAL, KXNFLTEAMTOTAL, KXNFLTD, KXNFL1HWINNER, KXNFL2HWINNER, KXSB, KXNFLAFCCHAMP, KXNFLNFCCHAMP, KXNFLMVP |
| MLB | `mlb` | KXMLB, KXMLBGAME, KXMLBSPREAD, KXMLBTOTAL, KXMLBTEAMTOTAL, KXMLBHR, KXMLB1H |
| NHL | `nhl` | KXNHL, KXNHLGAME, KXNHLSPREAD, KXNHLTOTAL, KXNHLTEAMTOTAL, KXNHLPTS, KXNHLGOAL |
| WNBA | `wnba` | KXWNBA, KXWNBAGAME, KXWNBASPREAD, KXWNBATOTAL, KXWNBAPTS |
| College Football | `cfb` | KXNCAAFGAME, KXNCAAFSPREAD, KXNCAAFTOTAL, KXNCAAF |
| College Basketball | `cbb` | KXNCAAMBGAME, KXNCAAMBSPREAD, KXNCAAMBTOTAL, KXMARMAD |

### Football (Soccer)

| League | Code | Series Tickers |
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

See `references/series-tickers.md` for the full series ticker list and `references/api.md` for raw API documentation.

## Price Scale

Kalshi prices are in cents, 0-100. `yes_bid` from `search_markets` keeps tenths of a cent near the ends (`6.6`):
- `last_price` of `20` = 20% implied probability
- `yes_bid` / `no_bid` = current bid prices for Yes and No sides
- `yes_ask` / `no_ask` (in `search_markets`) = what a buyer pays for each side: 100 minus the other side's best bid, read exactly. Given only when both bids are above 0 and under 100 and the book is not crossed (the bids add up to 100 at most); left out otherwise. `no_bid` from `search_markets` keeps tenths of a cent too, so a buy price is never below its own side's bid
- `metadata_updated_time` = when Kalshi last edited the listing, not when the price moved
- Always use `status="open"` to exclude settled/closed markets
