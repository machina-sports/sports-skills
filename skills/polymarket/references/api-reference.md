# Polymarket — API Reference (Read-Only)

## Core Commands (no dependencies needed)

| Command | Required | Optional | Description |
|---|---|---|---|
| `get_sports_config` | | | Available sport codes (nba, epl, nfl, bun, etc.) |
| `get_todays_events` | sport | limit, offset, date, timezone, sports_market_types, compact | One league's games kicking off on `date` (default today) in `timezone` (default UTC), from ONE volume-sorted page — see coverage fields below |
| `search_markets` | | query, sport, sports_market_types, tag_id, limit | Find markets, games and futures, by sport, keyword, and type |
| `get_sports_markets` | | limit, offset, sports_market_types, game_id, active, closed, order, ascending | Browse all sports markets |
| `get_sports_events` | | limit, offset, active, closed, order, ascending, series_id, sport | Browse sports events; `sport` resolves to the league series (unknown codes error), no date filter |
| `get_series` | | limit, offset | List series (leagues) |
| `get_market_details` | | market_id, slug | Single market details |
| `get_event_details` | | event_id, slug | Single event details |
| `get_market_prices` | | token_id, token_ids | Current CLOB prices |
| `get_order_book` | token_id | | Full order book |
| `get_sports_market_types` | | | Valid market types |
| `get_price_history` | token_id | interval, fidelity, start_time, end_time, as_of | Historical prices |
| `get_last_trade_price` | token_id | | Most recent trade |
| `resolve_us_market` | | event_slug, event_id, market_slug, live_prices | Confirmed Polymarket US event for a global event: `matched`, `match_method` (`game_id` or `slug`), `reason`, `global_event`, `us_event` (url, moneyline_markets with per-side bid/ask/mid) |
| `get_esports_events` | | query, limit, closed | Esports prediction markets (implied probabilities via outcome prices) |

### `get_todays_events` coverage

- Kickoff is the event `startTime` (else the nested markets' `gameStartTime` when they all agree), exposed as `game_start_time`. The listing `start_date`, `end_date` and a bare `eventDate` are never used as the game time.
- Events with no usable kickoff are listed in `unknown_start`, not guessed onto a date.
- `scanned` is the rows read from the one provider page; when the page was full, `truncated` is true and `next_offset` is the offset for the next call. No hidden paging.
- `complete` is true only for a short first page with every kickoff and required market state known. `unknown_market_state` lists market IDs with missing or non-boolean active/closed/order-acceptance/order-book flags or event IDs whose markets were not supplied. An empty `events` list with `complete: false` is NOT proof that no games exist.
- Markets the provider marks closed, inactive or not accepting orders are dropped. `accepting_orders` / `enable_order_book` are the provider's booleans, or `null` when not reported — `null` is unknown, not tradable.
- `sports_market_types` keeps one exact type (e.g. `moneyline`). `compact=true` returns identity, kickoff, status, order flags, outcomes and token IDs without descriptions.
- Every listing (`search_markets`, `get_todays_events`, `get_sports_events`, `get_event_details`, `get_sports_markets`, `get_market_details`, `get_esports_events`) reads the order books of its open two-outcome markets, up to 1,000 of them. Then `price` is the middle of the book, `buy_price` what a buyer pays, and `price_at` the time of the read.
- A book without a seller for both outcomes gives no `buy_price`. When a book is more than 10 cents wide, or the books cannot be read, the listing's price stays, and `price_at` is the listing's own time, which can be minutes old. Give that time with such a price.
- Use `get_order_book` / `get_market_prices` for the bid, the ask and the depth.
- `search_markets` reads Polymarket's lists first. When fewer than `limit` markets there have the keyword in their name, it also asks Polymarket's own search, which knows futures by their usual names: "Super Bowl" finds "Pro Football: 2027 Champion". From that search it leaves out a market quoted more than 10 cents wide, and the message names its event: nobody is really pricing it yet. When the highest bid is on such a market, the message says that there is no clear favorite. An empty result means that none was found, not that Polymarket has none.
- A malformed provider response or API error returns `status: false`, never an empty success.

Financial execution commands are intentionally omitted from this read-only reference. If a user explicitly asks to place/cancel orders, load the separate `polymarket-trading` skill and require explicit confirmation.

## Sport Codes (Common)

| Code | League | Code | League |
|---|---|---|---|
| `nba` | NBA | `epl` | English Premier League |
| `nfl` | NFL | `bun` | Bundesliga |
| `nhl` | NHL | `lal` | La Liga |
| `mlb` | MLB | `fl1` | Ligue 1 |
| `wnba` | WNBA | `sea` | Serie A |
| `cfb` | College Football | `ucl` | Champions League |
| `cbb` | College Basketball | `uel` | Europa League |
| `atp` | ATP Tennis | `mls` | MLS |
| `wta` | WTA Tennis | `fifwc` | FIFA World Cup 2026 |

Run `get_sports_config()` for the full list of 120+ sport codes.

## Price Format

Prices on Polymarket are probabilities on a 0-1 scale:
- Price of `0.65` = 65% implied probability
- No conversion needed
- `token_id` (CLOB) is required for price/orderbook endpoints — use `get_market_details` to get `clobTokenIds` from a `market_id`

See `references/api.md` and `references/commands.md` for extended read-only documentation.

### `resolve_us_market` matching

- Polymarket US (`polymarket.us`) is a separate venue with its own event and market slugs, read from the public gateway `https://gateway.polymarket.us` (no auth).
- A match is confirmed when the US event has the same provider game ID, or the same slug with no conflicting game ID and kickoff times within 6 hours. Titles are never fuzzy-matched.
- `matched: false` means no confirmed US contract, not proof that none exists (season futures usually use different slugs on each venue).
- A Polymarket US API failure returns `status: false`, never `matched: false`.
- `us_event.moneyline_markets[].sides` has the `long` and `short` outcome, each with `bid`, `ask` and `mid` (= `implied_probability`, 0 to 1). A US market is one order book quoted on the long side; the short side is its mirror (short bid = 1 - long ask, short ask = 1 - long bid). US `outcomePrices` change meaning by endpoint and are not used.
- `price_source` is `catalog` (the event listing's best bid/ask, cached for up to 60s) or `live_bbo`. Pass `live_prices=true` to read each moneyline market's live best bid/offer from `/v1/markets/{slug}/bbo` (cached 5s); it adds `live` with `last_trade_price`, `bid_shares`, `ask_shares`, `shares_traded`, `open_interest`, `state` and `quoted_at`. If the live read fails, the catalog prices are kept and `price_error` explains why.
