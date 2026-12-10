# Betting Analysis — API Reference

## Odds Formats

| Format | Example | Description |
|---|---|---|
| American | `-150`, `+130` | US sportsbook standard. Negative = favorite, positive = underdog |
| Decimal | `1.67`, `2.30` | European standard. Payout per $1 (includes stake) |
| Probability | `0.60`, `0.43` | Direct implied probability (0-1). Polymarket uses this format |

**Conversion rules:**
- American negative: prob = -odds / (-odds + 100). Example: -150 → 150/250 = 0.600
- American positive: prob = 100 / (odds + 100). Example: +130 → 100/230 = 0.435
- Decimal: prob = 1 / odds. Example: 1.67 → 0.599
- Kalshi prices (0-100 integer): divide by 100 to get probability format

## Commands

| Command | Required | Optional | Description |
|---|---|---|---|
| `convert_odds` | odds, from_format | | Convert between American, decimal, probability |
| `devig` | odds | format, method | Remove vig from sportsbook odds → fair probabilities |
| `find_edge` | fair_prob, market_prob | | Compute edge, EV, and Kelly from two probabilities |
| `kelly_criterion` | fair_prob, market_prob | | Kelly fraction for optimal bet sizing |
| `evaluate_bet` | book_odds, market_prob | book_format, outcome | Full pipeline: devig → edge → Kelly |
| `find_arbitrage` | market_probs | labels | Detect arbitrage across outcomes from multiple sources |
| `parlay_analysis` | legs, parlay_odds | odds_format, correlation | Multi-leg parlay EV and Kelly analysis |
| `line_movement` | | open_odds, close_odds, open_line, close_line, market_type | Analyze open-to-close line movement |
| `matchup_probability` | bpi_a, bpi_b | | Win probability from two BPI ratings using a logistic model |
| `clv` | | bet_odds, close_odds, outcome, format, bets | Closing-line value of one bet, or of a JSON list in `bets` with the mean |
| `score_bets` | bets | bins, format | Brier score, log loss, calibration table, and mean CLV for settled bets |

## Devig methods

`method` accepts `multiplicative` (default), `additive`, `power`, or `shin`.
Explicit selection returns `method`; power also returns `power_k` and Shin returns
`shin_z`. Omitting `method` preserves the existing response. Additive subtracts
an equal share of the margin and rejects negative fair probabilities. Power fits
an exponent and Shin fits an insider fraction. These three methods require a
sum of implied probabilities of at least 1; multiplicative also accepts an
underround. Output probabilities are rounded to six decimals. `power_k` and
`shin_z` are solved to within 1e-12 relative error of the exact root.
With an explicit `method`, a fair probability too close to 0 or 1 to express
as finite American odds returns an error naming the outcome. An additive fair
probability of exactly 0 is returned with `fair_american` 0.0, the value the
default method already gives a zero probability.

## Key Concepts

- **Vig/Juice**: The sportsbook's margin. A -110/-110 line implies 52.4% + 52.4% = 104.8% total (4.8% overround). De-vigging removes this to get fair probabilities.
- **Edge**: The difference between your estimated true probability and the market price. Positive edge = profitable in expectation.
- **Kelly Criterion**: Optimal bet sizing. f* = (fair_prob - market_prob) / (1 - market_prob). For conservative sizing, use half-Kelly (×0.5) or quarter-Kelly (×0.25).
- **Expected Value (EV)**: Average return per dollar bet. EV = fair_prob / market_prob - 1.
- **Arbitrage**: When prices across sources don't sum to 100%, you can bet all outcomes and guarantee profit regardless of the result.
- **Parlay**: Multi-leg bet where all legs must win. Combined probability = product of individual leg probabilities. Higher risk, higher reward.
- **Line Movement**: How odds change between open and close. Large moves toward one side suggest sharp/professional money. Reverse line movement (ML and spread moving opposite directions) suggests a public vs sharp split.
- **Closing-Line Value (CLV)**: How the price you took compares with the closing price. CLV = close_prob / bet_implied_prob - 1, the return per $1 staked if the closing probability is the true one (for markets that can push or void, conditional on a decisive result). `close_odds` must list every outcome of the same closing market, in a fixed order, with `outcome` as your side's 0-based index; the close is then devigged (multiplicative). A single closing price is used as quoted (`basis: "quoted close"`), and its vig makes CLV read high. Example: took -110 (11/21 = 52.38%); close -130/+110 devigs to 273/503 = 54.27%; CLV = (273/503) / (11/21) - 1 = +3.61%. Against the quoted -130 alone it would read +7.91%.
- **Brier score**: mean of (prob - result)^2 over settled bets, with result 1 for a win and 0 for a loss. 0 is perfect; a constant 50% forecast scores 0.25. **Log loss** is -mean(result·ln(prob) + (1-result)·ln(1-prob)), with prob clipped to [1e-15, 1 - 1e-15]; it punishes confident misses harder. Pushes and voids are left out of both; if every bet is a push or void they are `null`, and CLV is still reported.
- **Calibration table**: settled bets in `bins` equal-width bins, [k/bins, (k+1)/bins), with the last bin closed at 1. Each non-empty bin compares the mean stated probability with the actual win rate (`gap` = win_rate - mean_prob).

## `bets` Format (`clv`, `score_bets`)

A JSON array of objects, one per bet. Pass it as a JSON string on the CLI and over MCP, or as a list in Python. Examples: `clv` takes `[{"bet_odds": -110, "close_odds": "-130,+110"}, {"bet_odds": 120, "close_odds": "-130,+110", "outcome": 1}]`; `score_bets` takes `[{"prob": 0.6, "result": 1, "bet_odds": -110, "close_odds": "-130,+110"}, {"prob": 0.55, "result": 0}]`.

| Field | Used by | Description |
|---|---|---|
| `prob` | score_bets (required) | Your probability for the bet, 0-1 |
| `result` | score_bets (required) | `1`/`0`, `win`/`loss`, or `push`/`void` (left out of the scores, still counted for CLV) |
| `bet_odds` | clv (required), score_bets | Odds taken; in score_bets, needed with `close_odds` for CLV |
| `close_odds` | clv (required), score_bets | Every outcome of the same closing market (comma-separated string or list), or only your side's closing price |
| `outcome` | both | Your side's 0-based index in `close_odds` (default 0); must be a whole number |
| `format` | both | Odds format for this bet, overriding the top-level `format` |
