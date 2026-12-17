# Forward check for sports prediction markets

Run with sports-skills installed from this checkout. Use a new file for each capture. Keep snapshots private. These commands only read public endpoints.

```sh
python -m scripts.market_edge capture nba 2026-12-16 > nba-entry.json
# Repeat the grade at preselected intervals, for example 2, 15 and 60 minutes.
python -m scripts.market_edge grade nba-entry.json --quantity 100 > nba-later.json
```

Capture uses the existing pregame winner scan for nba, nfl, nhl, mlb, wnba, cfb and cbb. It retains every positive reference gap, including those below the normal one percentage point filter. This avoids silently discarding weak observations. Missing venues and empty slates are coverage issues. An empty result does not establish market efficiency.

Grade looks up the exact venue selection again. It checks displayed size at both ends, subtracts each side's modeled taker fee and reports the net per USD 1 contract for a hypothetical immediate entry at the original ask and exit at the later bid. The quantity is a depth filter. It does not model partial fills or quantity-specific fee rounding. Bid change compares two observed bids to separate movement from the cost of crossing the spread. The one-cent stress assumes an additional USD 0.01 cost per contract.

No orders are sent. Displayed depth can disappear. Kalshi uses read time and a 15-second book cache. Polymarket uses a venue timestamp and a 30-second cache. Grades inside the cache window are excluded. Missing or stale observations are skipped. The sportsbook reference can lag and is not a known outcome probability.

For research, keep every snapshot and skipped record, group by game to avoid counting correlated venue rows as independent events, and separate sports, horizons and pregame versus in-play populations. Short-horizon movement, closing-line value and final settlement are different targets. This script measures only the first. A positive gap does not show predictive alpha.
