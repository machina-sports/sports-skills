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

## Machina Mongo worker

The optional worker imports the same discovery, depth, time and fee helpers as SQLite. Use the pod's existing PyMongo 4.15.3 and Mongo environment. The released sports-skills wheel stays unchanged. Install the matching worker scripts from this checkout with the Sports Intelligence template overlay. There is no network listener or public write API.

Run `python -m scripts.market_mongo indexes` once with the intended database selected, then `python -m scripts.market_mongo rankings --league nba`. Only the dedicated sports_intelligence collection is used. The 90-day partial TTL covers raw snapshots. Permanent one-unit paper predictions retain their entry, signal and first subsequent mark. Settlements are embedded on markets. Rankings are computed on demand to avoid stale copies. Event URNs are provider scoped. Matching names alone never link venues.

Trusted operators can pipe one JSON record into `python -m scripts.market_mongo signal` or `python -m scripts.market_mongo settle`. Both require the complete watch row identity (sport, league, venue, event and identifier). Signal input uses the trigger structure above and must reference an observed contract. Settlement adds resolved_at, payout and source. Only verified binary outcomes belong here. No automatic news interpretation, cross-venue identity inference or paid calls.

One worker tick checks up to five recent signals and five rotating competition scopes. A complete pass needs fifteen distinct minute ticks for 75 scopes. It samples the first two discovered contracts per scope, so there is no continuous guarantee for any particular game. An interrupted batch comes around again on the next rotation.

For integration tests set SPORTS_TEST_MONGO_PORT to a disposable local MongoDB 8 port, install pymongo in the test environment and run `scripts/verify-sdlc`. Tests use unique temporary databases on 127.0.0.1 and remove only those databases.
