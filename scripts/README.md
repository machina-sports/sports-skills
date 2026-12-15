# scripts/

Maintenance and operational scripts for the sports-skills repo.

---

## nightly_health_check.py

Tests every upstream data source used by the skills and produces structured health reports.

### What it checks

| Source | Endpoint(s) |
|--------|-------------|
| **ESPN** (12 leagues) | `site.api.espn.com/apis/site/v2/sports/soccer/<id>/scoreboard` |
| **FPL** | `fantasy.premierleague.com/api/bootstrap-static/` |
| **Understat** (5 leagues) | `understat.com/getLeagueData/<slug>/<season>` (must return the season's JSON; a maintenance page served with HTTP 200 counts as down) |
| **TheSportsDB** | `thesportsdb.com/api/v1/json/123/searchteams.php` |
| **Wikidata**, **Wikipedia** | `wikidata.org/w/api.php`, `en.wikipedia.org/w/api.php` |
| **NHL stats** | `api.nhle.com/stats/rest/en/team` |
| **Baseball Savant** | `baseballsavant.mlb.com/statcast_search/csv` |
| **PGA Tour** | `pgatour.com/stats/detail/<statId>` |
| **ESPN MMA** | `site.api.espn.com/apis/site/v2/sports/mma/ufc/scoreboard` |
| **Kalshi** | `api.elections.kalshi.com/trade-api/v2/markets` |
| **Polymarket Gamma** | `gamma-api.polymarket.com/markets` |
| **Polymarket CLOB** | `clob.polymarket.com/sampling-markets` |
| **FastF1** | import check + `fastf1.get_event_schedule(2024)` probe |
| **BBC Sport RSS** | `feeds.bbci.co.uk/sport/rss.xml` |

### Running manually

```bash
# From the repo root
python scripts/nightly_health_check.py
```

No dependencies beyond the standard library (feedparser is **not** required for the health check — it uses raw urllib instead). FastF1 must be installed if you want its check to pass; otherwise it will report `down` with an import error.

### Output files

All reports are written to `reports/health/`:

| File | Contents |
|------|----------|
| `YYYY-MM-DD.json` | Structured JSON with status, latency, errors, and sample data per source |
| `YYYY-MM-DD.md` | Human-readable Markdown summary table |
| `YYYY-MM-DD-issue.md` | GitHub issue body (only created when failures are detected) |

### Exit codes

| Code | Meaning |
|------|---------|
| `0` | All sources OK |
| `1` | One or more sources degraded (slow but reachable) |
| `2` | One or more sources down (unreachable or returning errors) |

### Thresholds

- **Timeout:** 10 seconds per request
- **Degraded threshold:** 3000 ms — sources slower than this are marked `degraded` even if they return a valid response

### Scheduling with cron

```cron
# Run every night at 02:00 UTC
0 2 * * * cd /path/to/sports-skills && python scripts/nightly_health_check.py >> logs/health_check.log 2>&1
```

### Scheduling with GitHub Actions

```yaml
# .github/workflows/health_check.yml
name: Nightly Health Check
on:
  schedule:
    - cron: "0 2 * * *"
  workflow_dispatch:

jobs:
  health:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install fastf1
      - run: python scripts/nightly_health_check.py
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: health-reports
          path: reports/health/
```

### Match a scheduled market to Machina Sports Schema

Run offline from a checkout with the scoreboard capture time. The result is
prototype-only. Pass it to SportsClaw's `readMarketCardEvent(card, context)`.
The hosted card stays unchanged. Venue occurrence times never supply kickoff.

```sh
PYTHONPATH=src python scripts/market_event.py comparison.json scoreboard.json \
  --observed-at "$CAPTURE_TIME" > context.json
```

For Kalshi or global Polymarket, use a successful `markets.compare_market_url`
response with the same dated SDK scoreboard for NFL, NBA, MLB, NHL, WNBA,
CFB or CBB. For UCL use the raw ESPN soccer scoreboard. A single two-outcome
Polymarket contract returns side `market`. Kalshi game tickers resolve to
home or away via the SDK's ticker validator. UCL retains home, draw and away.
Polymarket US has no matching hosted card venue.

For any of the 33 soccer competitions you can also use the normalized
`football.get_daily_schedule` capture with the exact competition slug.

For other competitions use an **explicit, verified binding**. A listing alone
does not establish a match. Supply the event provider's stable ID and namespace,
the exact venue event and contract IDs, and a scheduled event from that provider.
Use a namespace where IDs are unique across competitions. The script never
searches by title. The following synthetic example also runs in the test suite.

`comparison.json`

```json
{"status":true,"data":{"sport":"pga","league":"pga","event_id":"12",
 "start_time":"2026-10-11T20:25Z","source_market":{"sport":"pga",
 "venue":"polymarket","event_slug":"fixture-12","event_id":"345",
 "market_id":"540","provider_namespace":"sports-skills/fixture","provider_event_id":"12"}}}
```

`scoreboard.json`

```json
{"provider_namespace":"sports-skills/fixture","league":"pga","events":[
 {"id":"12","start_time":"2026-10-11T20:25Z","status":"not_started",
 "competitors":[{"id":"1","name":"Player 1"},{"id":"2","name":"Player 2"},{"id":"3","name":"Player 3"}]}]}
```

- Use the soccer league slug from `football._connector.LEAGUES`, a tennis or golf tour
  code, or the SDK module name. Cricket, esports, volleyball, MMA and XCTF
  require the source league, series or competition ID in `league`.
- For teams, include `home_team` and `away_team` on the comparison and supply
  two rows like `{"home_away":"home","team":{"id":"26","name":"Home"}}`.
  For Kalshi supply `contracts` keyed by outcome with exact ticker values.
- For individual entrants, use identified competitors, a golf leaderboard,
  or fighters. Driver, fighter and athlete ID fields are accepted. When a
  feed omits IDs, start time, scheduled status or entrants, capture the missing
  evidence from the provider first. Names alone are insufficient.
- The [IPTC Media Topics](https://cv.iptc.org/newscodes/mediatopic/) mapping
  and league selection live in `scripts/market_event.py`. Run
  `python -m pytest tests/test_market_event.py tests/test_market_urls.py tests/test_ucl_market_urls.py`
  to check the SDK registry, recorded UCL case, synthetic competitions and negative controls.
