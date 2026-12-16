# Public market paper monitor

From the checkout with sports-skills dependencies installed, run
`PYTHONPATH=src python -m scripts.market_watch --db /tmp/paper.db --discover /tmp/coverage.json --cycles 3 --interval 120`.
Each cycle refreshes all competition scopes, sampling up to two series, three events per series and two contracts per scope. A missing series, empty page or missing fresh bid is a gap in this sample. Discovery can rotate contracts. To follow specific contracts, use `--watch /tmp/watch.json` with an array of rows such as the following, replacing example values with public IDs.

```json
[{"sport":"nba","league":"nba","venue":"kalshi","event":"EVENT","identifier":"EVENT-TEAM","trigger":{"kind":"lineup","source":"feed:revision-1","event":"EVENT","at":"2026-12-15T18:01:00Z"}}]
```

The watch file is reread every cycle. The optional caller-supplied trigger accepts injury, score, lineup or news updates from the last two minutes with a unique source revision. Use the venue event ID and either a Polymarket token ID or Kalshi ticker. Do not put personal data or tokens for authentication here.

Each entry tests one hypothetical long contract at the observed ask against the next eligible bid and, separately, the final payout. Baseline is the first observation. Price signals are ask changes of at least one cent. These observations are correlated, sampled at variable intervals and do not demonstrate predictive skill. Fees use the sports model for Polymarket and public series multipliers for Kalshi. Unknown fees exclude a result. No simulated fills beyond displayed one-contract depth, tax, latency or additional slippage assumptions.

Supply a verified binary resolution using `--settle result.json` with venue, identifier, event, resolved_at (ISO with offset after the last observation), source and integer payout 0 or 1. Never label a void as a loss. Settlement evidence is operator supplied. Run with just --db to rank groups by mean net paper payout, with later bid changes reported separately. The local database is not tamper proof. No order, payment or delivery to third parties occurs.
