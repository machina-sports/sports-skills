# Markets Orchestration — API Reference

## Commands

| Command | Required | Optional | Description |
|---|---|---|---|
| `get_todays_markets` | | sport, date | Fetch ESPN schedule → search supported Kalshi, Polymarket, ProphetX, Novig and Gemini listings → unified dashboard |
| `get_game_lines` | sport | query, line, date | Kalshi over/unders and spreads: each game's line nearest an even price, or a named game's lines between 10 and 90 cents, with the one shown nearest an even price in `main_line`, left out when no line shown has both prices quoted and adding up to 120 cents or less. For `cfb` and `cbb`, a school's closing "State" is read as Kalshi's "St.", a school so named must be a whole side of the game, and a two-team query with such a name finds a game only when its two names are the game's two schools (otherwise the words are read as written), and a name that is one school's exactly gives that school's games only, never those of "<name> St." For `cfb`, a bowl's name ("New Orleans Bowl") is read as its two schools, from ESPN's page of bowls; a name that is not one bowl there says to ask again with the schools. For `nba`, `wnba`, `nfl`, `nhl` and `mlb`, a team's code or nickname ("LAL", "Dubs", "MIN vs GSW") gets the lines its full name does: when Kalshi's titles do not have the words, the game the team's ESPN schedule names is found by its date and the two teams' codes in Kalshi's tickers. A date between two of the team's listed games that has none says "This team has no game" (or "These teams do not meet") and gives the first game after it; a date after the last listed game is not called a day without a game. A past day without a game (its following game is over too) gets no line, and `last_game` and `next_game` are the finished games either side of it, with their scores; the day of a finished game gets its result. With two teams named, a game counts only when its other side, never the first team itself, goes by the second name, read as the team lookups read it ("UTA" is Utah, "LA" either Los Angeles team). |
| `get_season_odds` | sport | market | Kalshi prices (cents, exact, what a buyer pays) for a title, a conference or a season award: top 10 per open season, favorite first; `market` defaults to the champion and must be one of that sport's own; a listing not read whole, or a row that could not be read (named in `warnings`; the rows read are listed, `complete` is false), is an error with no favourite; a page with such a row is cached for 60 s, so its warning can repeat that long; a listed market without bids says so; a name bid on YES only has `yes_price` `null` and is listed after the priced names |
| `get_upsets` | | sport, date, limit, days | A day's finished games won by the underdog, or with `days` (2 to 7, one sport) those of the days ending on `date`: ESPN's winner flag and both scores (a score ESPN sends empty is no score, so no result), priced only from the game's own settled Kalshi listing (refused when none or more than one fits, or when it has no settled-yes market for the winner; only when ESPN's `neutralSite` is the JSON `true`, the two teams have no other game on that day's schedule (one without a start counts) and no listing in ESPN's order exists at all, may the game be listed the other way round; a college school is named by ESPN's abbreviation, location or short name, whole words, never one that another school that day, its opponent included, also goes by, and a listing whose label for a team names another school that day is refused whatever its code) at the winner's last trade in a Kalshi candle lying wholly within the 24 hours before the scheduled start: a candle ending at E is read only when start - 24 h <= E - its period and E <= start, so with a start of 00:15:30 a trade 30 s to 86369 s before it counts and one 29 s before does not. Minute candles cover everything after the whole hour at or before start - 1 h and, for a start off the hour, the part-hour that opens the 24 hours; hourly candles the whole hours between. `price_time` is the end of the candle the trade is in. Under 50 exactly is an upset; rows give `winner_price` (exact), `winner_chance_before` (percent), `price_time` and `start_time`, sorted by the exact price. `limit` (default 10) caps `upsets`, `total_upsets` counts them all; `ties`, `without_a_price` (with a reason) and `incomplete` (leagues whose schedule, listings or price history were not read whole, plus `listing_gaps`) are named. `date` is YYYY-MM-DD, default (omitted, `None` or `""`) yesterday in US Eastern, anything else refused; `sport` defaults to all. At most 50 Kalshi requests |
| `get_player_props` | sport | query, stat, date | Kalshi player lines (`nba`, `nfl`): each game's top players at the line nearest an even price, or every line for one player |
| `search_entity` | query | sport | Search Kalshi, Polymarket, ProphetX, Novig and Gemini for a team/player/event name; each venue retains its supported sport coverage |
| `compare_odds` | sport, event_id | | ESPN odds + prediction market prices → normalized side-by-side reference quotes (listed, not ranked) |
| `get_sport_markets` | sport | status, limit | Sport-filtered market listing on both platforms (uses sport code, not text query) |
| `get_sport_schedule` | | sport, date, view, after, timezone | Unified ESPN schedule across one or all sports. `view="board"` is the short list by league, with start times in `timezone`; `after` (HH:MM) keeps later games, those being played and those without a start time. `date` is ESPN's schedule day, which follows the US Eastern date whatever `timezone` is; without it the board reads today's, and until 05:00 Eastern the day before, whose late games are still being played. Soccer is on the board only with no sport or `all`, and only from the competitions the football module covers, so a day's count can be far below the matches ESPN lists worldwide. A score is shown as ESPN sent it: one it left out reads "no score sent", with a warning, never 0. `counts_cover` says what the counts cover, names any league that failed or came back incomplete, and says when the soccer games come from openfootball because none was read from ESPN; `status` is false only when every read failed |
| `normalize_price` | price, source | | Convert any source format to common {implied_prob, american, decimal} |
| `evaluate_market` | sport, event_id | token_id, kalshi_ticker, outcome, fee_per_contract | ESPN odds + executable ask → devig → fee-aware edge → Kelly |
| `match_markets` | sport | date | Pair the same game across Kalshi and Polymarket (date + team-code join, fuzzy title fallback), then add its Novig, ProphetX and Gemini event |
| `scan_ev` | sport | date, fee_per_contract, min_edge | Slate scan: executable Kalshi/Polymarket asks on identity-checked game-winner contracts vs ESPN's de-vigged line; only sides with positive edge |
| `scan_arbitrage` | sport | date, fee_per_contract | Slate scan: games whose cheapest home ask + cheapest away ask (Kalshi, Polymarket) cost under $1, with a settlement-equivalence warning |
| `smart_money` | sport | date, ticker, min_usd | Large (default $1,000+) and block trades on identity-checked game-winner contracts, summed per side and venue |
| `get_market_price` | venue, ticker (kalshi) or token_id (polymarket) | at_time | Live or point-in-time price — both sides as 0-1 probabilities, one shape for both venues |
| `get_price_history` | venue, ticker (kalshi) or token_id (polymarket) | interval, start_time, end_time | {timestamp, price} series (0-1 yes probability) at 1m/1h/1d resolution |
| `get_live_tick` | sport, event_id | | Live market tick for an in-progress game — Kalshi home price + ESPN frame |
| `get_mock_tick` | mock_file_path | interval_seconds | Deterministic timeline slice from a static mock game file |
| `get_game_preview` | sport, query (team) | date | One upcoming game: records, averages, last games, leaders, injuries, earlier meetings, winner markets, main spread and total |
| `explain_price_move` | sport, query (team) | venue, since, date | Why a team's chance to win moved: each swing of its price with the plays during it |
| `get_plays_near_timestamp` | sport, timestamp | game_id, window_seconds, mock_file_path | Plays in the window [timestamp - window_seconds, timestamp] |
| `resolve_game_market` | sport, event_id | status | Resolve one ESPN game to its Kalshi game-winner market (home side) |

### Kalshi `yes_price` and `no_price`

Each is what a buyer pays for that side, in cents: 100 less the best bid on the other side. When only one side has a bid, nobody sells the other side: its price is `null`, not its bid (for example YES bid 0 and NO bid 87 is `yes_price` 13, `no_price` `null`). This holds in every tool, college game prices and `get_season_odds` included. `get_game_lines` and `get_player_props` list only rows with a `yes_price` between 0 and 100, so a row nobody sells YES on is left out. `get_season_odds` keeps such a name: it is counted in `names_bid`, has `yes_price` `null`, and is listed after every priced name, the highest YES bid (the cheapest `no_price`) first, then by title and ticker; a season where only YES is bid says "nobody sells YES now". Rows are ranked by the middle of their market, to 4 decimals; a row with only YES for sale has no middle and is ranked at its `yes_price`, which is at or above the middle it would have. Rows tied on that are ordered by the narrower spread (a one-sided row last), then by title and ticker. With no bid on either side, or bids that add up to more than 100, the prices are the bids (or the last price) as Kalshi sent them.

### `get_season_odds` markets

`market` must be one of its sport's own keys (common spellings such as "MVP" or "Super Bowl" are accepted):

| Sport | Markets |
|---|---|
| `nba` | `champion`, `east`, `west`, `mvp`, `rookie`, `defensive_player`, `sixth_man`, `most_improved`, `coach` |
| `nfl` | `champion`, `afc`, `nfc`, `mvp`, `offensive_player`, `defensive_player`, `offensive_rookie`, `defensive_rookie`, `coach` |
| `nhl` | `champion`, `east`, `west`, `mvp`, `rookie`, `goalie`, `defenseman`, `top_goal_scorer`, `top_points`, `coach` |
| `mlb`, `cbb`, `epl`, `ucl`, `laliga`, `bundesliga`, `seriea`, `ligue1`, `mls` | `champion` |
| `wnba` | `champion`, `mvp` |
| `cfb` | `champion`, `heisman` |
| `f1` | `champion`, `constructors` |

### `get_todays_markets` notes

- `moneyline_board`: one row per game with exactly one validated Kalshi full-game winner market per side (`home`, `home_probability`, `home_ticker`, `away`, `away_probability`, `away_ticker`, `gap`, `start_time`, `status`), sorted by `gap`, closest first. Each such game also carries `kalshi_moneyline`. Answer slate-wide questions (closest odds, biggest favorite) from it instead of calling `compare_odds` per game.
- `view`: `"full"` (default) or `"board"`. The board view searches Kalshi only and returns `moneyline_board` plus one short summary per game (teams, abbreviations, score, status, `kalshi_market_count`). Ranked games include `kalshi_moneyline` and the two source winner contracts under `kalshi_markets`. Each team has its own Yes quote, not the complement of the other team's price.

- Each game is searched the way the venues title it, not by ESPN display name: Kalshi by the sport's `{series}GAME` ticker (team codes + date), the other venues by mascot (`"Heat 76ers"`). A game ESPN named no teams for keeps the display-name search.
- `kalshi_markets` holds the game's winner event when its ticker proves the matchup and the date. When the series has no event for the game — markets not open yet, a sport with no mapped series — the text search's results are kept instead, and those are not ticker-proven.
- Dashboard winners must match the scheduled away and home teams in order and the Eastern calendar date, even if only one event is listed. A 01:00 UTC start belongs to the previous evening. A time in the ticker must match the scheduled instant. MLB, numbered doubleheaders and repeat matchups on the same day require that time. Ambiguous fixtures are left off the ranking.

### `evaluate_market` notes

- Prices the side named by `outcome` (0 = home, default; 1 = away) at the **ask** from the venue's order book, plus `fee_per_contract`. A bid, a last trade or a midpoint is a reference price, not what a purchase costs.
- `fee_per_contract` is dollars per $1 contract. Without it the ask is still reported, but `evaluation` is `null` — the net edge and Kelly are refused rather than computed as if trading were free. Pass `0` to assert a zero-fee venue.
- The market must be provably this game's full-game winner market: series/slug family, both teams, the right date, and the right side. A wrong-team ticker, a first-half or spread market, a repeat matchup on another date, or a `token_id` naming the other side is refused — never swapped for a different bet.
- Fails closed on a missing ask or zero depth.
- `market_prob` is the effective executable cost (ask + fee) the evaluation used. `sources` reports per-venue outcomes (`ok` / `empty` / `error` / `unmatched`).

### `scan_ev` / `scan_arbitrage` / `smart_money` notes

- Informational only: every response has `disclaimer` ("Sports intelligence only, not betting, trading, financial or investment advice."). No row is a recommendation.
- Venues: Kalshi and Polymarket only (the two with executable order books and public trade feeds here). A contract counts only when it passes the same checks as `evaluate_market`: series/slug family, both teams, date and side. An ambiguous or failed venue is named in `skipped`; finished games are not scanned.
- Prices are top-of-book asks (Kalshi YES ask = 1 − best NO bid; Polymarket CLOB best ask) with `depth`. A Polymarket quote also names its market (`market_id`, `slug`) and, when known, what the other side costs (`other_ask`). Each quote has `fetched_at`: the Polymarket book's own timestamp (`time_source: "venue book timestamp"`), or for Kalshi, whose book has none, the time it was read (`"read time"`; the venue module may have cached it for up to `max_cache_age_seconds`: Kalshi 15, Polymarket 30). `quote_age_seconds` (per `scan_ev` row, per `scan_arbitrage` pair from its oldest leg) is computed when the answer is returned, so it stays true when a cached answer is reused.
- `fee_per_contract` (dollars per $1 contract), when passed, must be verified as for `evaluate_market` and applies to every venue. Without it each quote is charged its venue's published taker fee, read 2026-12-13: Kalshi `round up(M × 0.07 × P × (1−P))` to $0.0001 ([fee schedule](https://kalshi.com/docs/kalshi-fee-schedule.pdf), effective 2026-07-07; `M` and `fee_type` from the live `/series/{ticker}`), Polymarket Sports `0.05 × p × (1−p)` to 5 decimals ([fees](https://docs.polymarket.com/trading/fees)). If Kalshi's series fee cannot be read or is not quadratic, Kalshi is left out with a warning. Each quote has `fee_per_contract`, `fee_source` and `cost` (ask + fee). `scan_arbitrage` charges the fee on each leg.
- `scan_ev` prices pregame games only (`status: not_started` with an ESPN moneyline): a pregame line says nothing about a game under way. `games_started`, `games_over` and `games_left` count the date's games, and the message says when none is left to scan. `fair_prob` is the multiplicative de-vig of that line; `edge = fair_prob − cost`, listed only when at least `min_edge` (default 0.01).
- `scan_arbitrage` scans only games not started or in play (ESPN `not_started`, `live`, `halftime`, `period_break`, `1st_half`, `2nd_half`). Postponed, suspended, cancelled and delayed games are left out: they may not be played as scheduled, and venues may void or settle them differently.
- `scan_arbitrage` `settlement_check` is always present: no feed proves the two venues settle the game identically (ties, postponement, overtime, voids), so both legs can lose.
- `smart_money`: notional = contracts × the price the taker paid for the side counted. A Polymarket SELL at `p` backs the other side at `1 − p`, so its notional is `size × (1 − p)`, as for a Kalshi NO taker. A NO taker on a Kalshi team contract, or a SELL of a Polymarket team token, is counted for the other side (in a game that can tie, "not this team" and "the other team" differ). Kalshi: latest 3000 trades per contract, `scan_truncated` when more exist; Polymarket: Data API v2 `/v2/trades` by condition, up to 1000 trades at or above `min_usd`. `ticker` (Kalshi game or event ticker, Polymarket game slug) limits the scan to that game and supplies the date.

### `compare_odds` notes

- `sources` gives a per-source outcome (`ok` / `empty` / `error` / `unmatched`, or `partial` when a venue's listing was read only in part and found nothing; its gap is also in the top-level `warnings`) and `completeness` lists which sources actually priced this game's sides. `completeness.complete` is false when a source did not price them or when a venue's listing was read only in part (`completeness.read_in_part` names those venues), even if that venue still priced the game: the page that failed may have held a better price. A provider that errored is distinguishable from one with genuinely no markets. When nothing is usable the call fails instead of returning an empty success.
- `side_prices.home` / `side_prices.away` list every admitted reference quote with its provenance. They are not ranked: `lowest_reference` and `arbitrage_check` are always `null`.
- `ranking_status` is `insufficient_evidence` when quotes exist, or `no_quotes` when none were admitted. `ranking_reason` explains it: current feeds do not prove that the venues settle this game identically, that their prices mean the same thing, or that they were observed at the same moment. Coverage (`sources`, `completeness`) does not imply ranking eligibility.
- Kalshi quotes: `market_id` is the event ticker, `contract_id` the team's market ticker, and `price_kind` is `buy_yes` when the price is what a buyer pays (100 less the best NO bid). It is `null` when that book had no bids or crossed ones and the number shown is a bid or the last price.
- Polymarket US (`polymarket_us`) is attempted only when a global Polymarket moneyline was admitted. The US event comes from `polymarket.resolve_us_market` (confirmed by game ID, or by slug with agreeing game ID and kickoff) and must still be the single open, two-way moneyline of this ESPN game: same date and start, both teams named on distinct sides, each side with a bid and an ask in (0, 1). Quotes: `market_id` and `contract_id` are the US market slug, `outcome_id` is `long` or `short`, `price_kind` is `book_ask` (what a buyer pays: the cached best ask; the short side mirrors the long book). No confirmed US event is `empty`, a US API failure is `error`, and a refused market is `unmatched` with the reason in `sources.polymarket_us.detail`. The US event's moneyline markets are returned in `polymarket_us_markets`.

### Gemini coverage per command

| Command | Gemini |
|---|---|
| `search_entity` | Searched with no `sport` or `nba`, `wnba`, `nfl`, `cfb`, `mlb`, `nhl`, `epl`, `laliga`, `mls`, `ligamx`, `ufc`, `f1`, `golf`; results under `gemini` (grouped by game event, child markets included, soccer three-way outcomes kept as home/away/tie with no fabricated prices) |
| `get_todays_markets` | `gemini_markets` per game for `nba`, `wnba`, `nfl`, `cfb`, `mlb`, `nhl`; other scoreboard sports skip Gemini |
| `compare_odds` | `nba` only; other sports leave Gemini out of `sources`. See admission rules below |
| `normalize_price` | `source="gemini"`: 0-1 probability; values outside [0, 1] or NaN are an error |
| `match_markets` | Event listed per match under `gemini` (`event_ticker`, `title`, `start_time`) for leagues Gemini lists; listing only, not a settlement match |
| `evaluate_market`, `scan_ev`, `scan_arbitrage`, `smart_money`, `get_sport_markets`, `get_market_price`, `get_price_history`, `compare_market_url` | Not supported |

`compare_odds` admits a Gemini market only when it is the single active `moneyline`/`contest`/`full_contest` event of the same league, its `startTime` equals ESPN's start instant, and it has exactly two active, open, non-combo contracts whose sides agree with ESPN's teams and whose buy-YES prices are both in (0, 1). The quote is that buy-YES price from a cached public snapshot (`execution_guaranteed: false`). Everything else (spreads, totals, props, periods, combos, three-way markets, closed/settled contracts, missing/malformed prices, another start, duplicate candidates) is refused with a reason in `sources.gemini.detail`. A failed search is `error`; partial scans are reported in `sources.gemini.warnings`.

### `match_markets` notes

- `sport` must exist on both venues: mlb, nfl, nba, nhl, wnba, cfb, cbb, epl, ucl, laliga, bundesliga, seriea, ligue1, mls, worldcup.
- Each match returns `kalshi.market_tickers` and `polymarket.markets[]` (moneyline markets with `token_ids` and `outcomes`). US-league games have one moneyline market with team-named outcomes; soccer games have several binary ones (home/away/draw).
- `match_method` is `code` (deterministic identifier join) or `title` (fuzzy fallback — used when the venues' team codes differ, e.g. World Cup ISO vs FIFA country codes).
- `unmatched` covers Kalshi and Polymarket only.
- Each match also has `novig` and `prophetx` (`event_id`, `title`, `start_time`) and `gemini` (`event_ticker`, `title`, `start_time`). Each field is `null` without a unique match. Both teams must match, as must the Kalshi start time when present. A ticker without a time uses its Eastern calendar date. Multiple candidates or a failed listing add a warning.
- These are event references from bounded listings. They do not verify settlement rules or supply prices. Use `compare_odds` for prices.

### `get_market_price` / `get_price_history` notes

- `at_time`, `start_time`, `end_time` accept Unix timestamps or ISO 8601 datetimes.
- Historical Kalshi prices come from candlesticks (hourly within 7 days of `at_time`, daily within 31); Polymarket from CLOB price history.
- All prices are 0-1 probabilities for the YES side regardless of venue — no unit conversion needed downstream.

## Supported Sports

### US Sports (with ESPN schedules)

| Sport | Key | Kalshi Series | Polymarket Code |
|---|---|---|---|
| NFL | `nfl` | KXNFL | `nfl` |
| NBA | `nba` | KXNBA | `nba` |
| MLB | `mlb` | KXMLB | `mlb` |
| NHL | `nhl` | KXNHL | `nhl` |
| WNBA | `wnba` | KXWNBA | `wnba` |
| College Football | `cfb` | KXNCAAF | `cfb` |
| College Basketball | `cbb` | KXNCAAMB | `cbb` |

### Football (prediction markets only — no ESPN schedule)

| League | Key | Kalshi Series | Polymarket Code |
|---|---|---|---|
| English Premier League | `epl` | KXEPLGAME | `epl` |
| Champions League | `ucl` | KXUCL | `ucl` |
| La Liga | `laliga` | KXLALIGA | `lal` |
| Bundesliga | `bundesliga` | KXBUNDESLIGA | `bun` |
| Serie A | `seriea` | KXSERIEA | `sea` |
| Ligue 1 | `ligue1` | KXLIGUE1 | `fl1` |
| MLS | `mls` | KXMLSGAME | `mls` |
| FIFA World Cup 2026 | `worldcup` | KXWCGAME | `fifwc` |

## Price Normalization

Different sources use different formats. `normalize_price` converts any format to a common structure.

| Source | Format | Example | Meaning |
|---|---|---|---|
| ESPN | American odds | `-150` | Favorite, implied 60% |
| Polymarket | Probability (0-1) | `0.65` | 65% implied probability |
| Kalshi | Integer (0-100) | `65` | 65% implied probability |
| Gemini | Probability (0-1) | `0.51` | 51% implied probability (rejected outside [0, 1]) |

**Normalized output shape:**
```json
{
  "implied_probability": 0.65,
  "american": -185.7,
  "decimal": 1.5385,
  "source": "polymarket"
}
```

## Partial Results Behavior

If one source is unavailable, the module returns what it has with warnings:
```json
{
  "status": true,
  "data": {
    "games": [],
    "warnings": ["Kalshi search failed: connection timeout"]
  }
}
```
