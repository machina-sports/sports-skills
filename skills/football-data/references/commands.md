# Football Data — Valid Commands & Common Mistakes

## Valid Commands

These are the ONLY valid commands. Do not invent or guess command names:
- `get_current_season`
- `get_competitions`
- `get_competition_seasons`
- `get_season_schedule`
- `get_season_standings`
- `get_season_leaders`
- `get_season_teams`
- `search_team`
- `get_team_profile`
- `get_daily_schedule`
- `get_event_summary`
- `get_event_lineups`
- `get_event_statistics`
- `get_event_timeline`
- `get_team_schedule`
- `get_head_to_head`
- `get_event_xg`
- `get_event_players_statistics`
- `get_missing_players`
- `get_season_transfers`
- `get_player_season_stats`
- `get_player_profile`

## Commands That DO NOT Exist (Commonly Hallucinated)

- ~~`get_standings`~~ — the correct command is `get_season_standings` (requires `season_id`).
- ~~`get_live_scores`~~ — not available. Use `get_daily_schedule()` for today's matches; status field shows "live" for in-progress games.
- ~~`get_team_squad`~~ / ~~`get_team_roster`~~ — use `get_team_profile`: `data.players[]` is the current roster with ESPN athlete IDs.
- ~~`get_transfers`~~ — the correct command is `get_season_transfers` (requires `season_id` + `tm_player_ids`).
- ~~`get_match_results`~~ / ~~`get_match`~~ — use `get_event_summary` with an `event_id`.
- ~~`get_player_stats`~~ — use `get_event_players_statistics` for match-level stats, or `get_player_profile` for career data.

## Other Common Mistakes

- Using `get_missing_players` on non-PL leagues — it returns empty. Check the Data Coverage table.
- Using `get_event_xg` on leagues outside the top 5 — returns empty. Only works for EPL, La Liga, Bundesliga, Serie A, Ligue 1.
- Guessing `team_id` or `event_id` instead of discovering them via `search_team`, `get_daily_schedule`, or `get_season_schedule`.

If you're unsure whether a command exists, check this list. Do not try commands that aren't listed above.

## Command Parameter Reference

### get_current_season
- `competition_id` (str, required): Competition slug

### get_competitions
No parameters.

### get_competition_seasons
- `competition_id` (str, required): Competition slug

### get_season_schedule
- `season_id` (str, required): Season slug (e.g., "premier-league-2025")

### get_season_standings
- `season_id` (str, required): Season slug

### get_season_leaders
- `season_id` (str, required): Season slug, any league, past seasons included (e.g. `bundesliga-2025`, `world-cup-2026`)

### get_season_teams
- `season_id` (str, required): Season slug

### search_team
- `query` (str, required): Team name to search
- `competition_id` (str, optional): Limit search to one league

### get_team_profile
- `team_id` (str, required): ESPN team ID
- `league_slug` (str, optional): League hint

Returns `data.team`, `data.venue`, and `data.players[]` for the current squad.

### get_daily_schedule
- `date` (str, optional): Date in YYYY-MM-DD format. Defaults to today.

### get_event_summary
- `event_id` (str, required): Match/event ID

### get_event_lineups
- `event_id` (str, required): Match/event ID

### get_event_statistics
- `event_id` (str, required): Match/event ID

### get_event_timeline
- `event_id` (str, required): Match/event ID

### get_team_schedule
- `team_id` (str, required): ESPN team ID
- `league_slug` (str, optional): League hint
- `season_year` (str, optional): Season year filter
- `competition_id` (str, optional): Filter to a single competition

### get_head_to_head
Head-to-head history between two teams via football-data.co.uk (free CSV).
**European domestic leagues only** (Premier League, Championship, La Liga, Serie A,
Serie B, Bundesliga, Ligue 1, Eredivisie, Primeira Liga, Scottish Premiership, Belgian Pro
League, Turkish Super Lig) **and Liga MX** (2012+). Returns an informative message for
other leagues.
- `team_id` (str, required): First team ESPN ID
- `team_id_2` (str, required): Second team ESPN ID
- `league_slug` (str, optional): League hint; inferred from the teams when omitted
- `max_seasons` (int, optional): Recent seasons to search (default 10, max 34)

Returns `data.events[]` (per meeting: date, home/away team+score, result, shots/corners
when available) and `data.summary` (total meetings, per-team wins + goals, draws).
Only counts meetings in a shared division. ESPN remains the fixture authority.
`data.teams[]` reports `resolved` + `matched_as` per club: zero meetings with an
unresolved club means the lookup failed, not that the clubs never met.

### get_team_strength
Team strength via ClubElo Elo rating (free CSV). **European clubs only** — a
strength/fixture-difficulty control, not an official result. Teams that cannot be
confidently matched to ClubElo are reported (`resolved: false`), never guessed.
- `team_id` (str, required): First team ESPN ID
- `team_id_2` (str, optional): Second team ESPN ID → returns an Elo comparison
- `date` (str, optional): YYYY-MM-DD snapshot for historical Elo (default today)
- `league_slug` (str, optional): League hint; inferred from the teams when omitted

Returns `data.teams[]` (per team: `elo`, `rank`, `country`, `level`, `as_of`,
`matched_as`). With two teams also returns `elo_difference` (team1 − team2) and
`favorite`. Covers the same leagues as `get_head_to_head`; Liga MX is always rated by
local Elo (ClubElo has no Mexican data).

`max_seasons` (int, optional) additionally tunes the local-Elo fallback used when
ClubElo is unreachable (default 10, max 34). The fallback sets `source: "local-elo"`
and a division-local scale — see `api-reference.md`.

### get_match_forecast
ClubElo win/draw/loss + scoreline forecast for a team's upcoming fixtures (free CSV).
**ClubElo only forecasts ~a week ahead**, so this is empty between matchdays or in the
off-season. European clubs only (for Liga MX use `get_team_strength`).
- `team_id` (str, required): Team ESPN ID
- `team_id_2` (str, optional): Opponent ESPN ID → filters to fixtures against that team
- `league_slug` (str, optional): League hint; inferred from the team when omitted

Returns `data.fixtures[]` (per fixture: `date`, `competition`, home/away teams,
`team_side`, `win_prob`/`draw_prob`/`loss_prob` from the team's perspective, and
`likely_scorelines`). Model-free probabilities — useful alongside the betting/odds
skills. Empty result carries an explanatory `message`.

### get_event_xg
- `event_id` (str, required): Match/event ID. Top 5 leagues only.

### get_event_players_statistics
- `event_id` (str, required): Match/event ID

### get_missing_players
- `season_id` (str, required): Season slug (must be `premier-league-*`)

### get_season_transfers
- `season_id` (str, required): Season slug
- `tm_player_ids` (list, required): Transfermarkt player IDs

### get_player_season_stats
- `player_id` (str, required): ESPN athlete ID
- `league_slug` (str, optional): sports-skills league slug (for example,
  `serie-a-brazil` or `premier-league`) or ESPN code (for example, `bra.1` or
  `eng.1`). Defaults to the Premier League.

Returns `season_totals` (this season per competition, from ESPN's overview, with
`all_competitions` summed), `league_totals` (the requested league's season from
ESPN's core statistics: appearances, starts, subIns, minutes, goals, assists,
shots; `null` with a `warnings` entry when unavailable) and `matches`, ESPN's
last ~5 matches across competitions, each with `game_date`, `competition` and
`opponent_name`. For every match in one league use `get_player_game_log`.

### get_player_profile
- `fpl_id` (str, optional): FPL player ID (PL players only)
- `tm_player_id` (str, optional): Transfermarkt player ID (any league)
At least one ID required.
