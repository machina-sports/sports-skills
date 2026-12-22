# Football Data — API Reference

## ID Conventions

- **season_id**: `{league-slug}-{year}` e.g. `"premier-league-2025"`, `"la-liga-2025"` (year = start year of the season)
- **competition_id**: league slug e.g. `"premier-league"`, `"serie-a"`, `"champions-league"`
- **team_id**: ESPN team ID (numeric string) e.g. `"359"` (Arsenal), `"86"` (Real Madrid)
- **event_id**: ESPN event ID (numeric string) e.g. `"740847"`
- **fpl_id**: FPL element ID or code (PL players only)
- **tm_player_id**: Transfermarkt player ID e.g. `"433177"` (Saka), `"342229"` (Mbappe)

## Data Coverage by League

| Command | All 13 leagues | Top 5 only | PL only |
|---------|:-:|:-:|:-:|
| get_season_standings | x | | |
| get_daily_schedule | x | | |
| get_season_schedule | x | | |
| get_season_teams | x | | |
| search_team | x | | |
| get_team_schedule | x | | |
| get_team_profile | x | | |
| get_event_summary | x | | |
| get_event_lineups | x | | |
| get_event_statistics | x | | |
| get_event_timeline | x | | |
| get_current_season | x | | |
| get_competitions | x | | |
| get_event_xg | | x | |
| get_event_players_statistics (with xG) | | x | |
| get_season_leaders | x | | |
| get_missing_players | | | x |

**Top 5 leagues** (Understat): EPL, La Liga, Bundesliga, Serie A, Ligue 1.
**PL only** (FPL): Premier League — injury news, player stats, ownership, ICT index.
**All leagues**: via ESPN — scores, standings, schedules, match summaries, lineups, team stats.

## Data Sources

| Source | What it provides | League coverage |
|--------|-----------------|-----------------|
| ESPN | Scores, standings, schedules, lineups, match stats, timelines | All 13 leagues |
| openfootball | Schedules, standings, team lists (fallback) | 10 leagues (all except CL, Euros, World Cup) |
| Understat | xG per match, xG per shot, player xG/xA | Top 5 (EPL, La Liga, Bundesliga, Serie A, Ligue 1) |
| FPL | Top scorers, injuries, player stats, ownership | Premier League only |
| Transfermarkt | Market values, transfer history | Any player (requires tm_player_id) |
| football-data.co.uk | Head-to-head history, historical results + match stats | 12 European domestic leagues, 1993+; Liga MX, 2012+ |
| ClubElo | Team strength (Elo rating), fixture-difficulty control, match forecasts | European clubs |

## Commands (Detailed)

### get_current_season
Detect current season for a competition. Works for all leagues.
- `competition_id` (str, required): Competition slug

Returns `data.competition` and `data.season`:
```json
{"competition": {"id": "premier-league"}, "season": {"id": "premier-league-2025", "year": "2025"}}
```

### get_competitions
List available competitions. No params, no request. Works for all leagues.

Returns `data.competitions[]` with `id`, `name`, `category` (country) and `type`. For a competition's current season call `get_current_season`.

### get_competition_seasons
Get available seasons for a competition.
- `competition_id` (str, required): Competition slug

### get_season_schedule
Get full season match schedule.
- `season_id` (str, required): Season slug

Returns `data.schedules[]`.

### get_season_standings
Get league table for a season.
- `season_id` (str, required): Season slug

Returns `data.standings[].entries[]`:
```json
{
  "position": 1,
  "team": {"id": "359", "name": "Arsenal", "abbreviation": "ARS"},
  "played": 26, "won": 17, "drawn": 6, "lost": 3,
  "goals_for": 50, "goals_against": 18, "goal_difference": 32, "points": 57
}
```

### get_season_leaders
Get top scorers for a season: any league, past seasons included. The Premier League season in progress comes from FPL; everything else from ESPN.
- `season_id` (str, required): Season slug (e.g. `bundesliga-2025`, `world-cup-2026`)

Returns `data.leaders[]` with nested `player.name`, `team.name`, goals, assists, played_matches, plus `data.source` and, from ESPN, `data.assist_leaders[]`.

### get_season_teams
Get teams in a season.
- `season_id` (str, required): Season slug

### search_team
Search for a team by name across all leagues. Uses fuzzy matching.
- `query` (str, required): Team name
- `competition_id` (str, optional): Limit to one league

Returns `data.results[]` with `team`, `competition`, `season` for each match.

### get_player_status
One player's club, season, latest match, next match and injury listing in one call.
- `player_name` (str, required): Full name, or the name on the shirt ("Haaland", "Vinicius Junior")
- `timezone` (str, optional): IANA zone for the days and times. Defaults to "America/New_York".

Returns:
- `data.summary`: the answer in words.
- `data.player`, `data.team` (club and league) and `data.other_players` (others the name can mean; the summary names those with exactly the asked name).
- `data.last_game`: the club's latest match. `played` says whether the player was in it, with `role` ("Started" or "Sub") and `stats`; it is null when ESPN's list of the player's latest matches does not reach back to it or could not be read. `data.last_played` is the player's own latest match, for club or country, when it is another one.
- `data.next_game`: the club's next match, or the one being played.
- `data.club_conflict`: null, unless ESPN's player page names one club while the search and this season's league numbers name another. Then `team`, `last_game` and `next_game` are null and the injury list is not checked; `club_conflict` gives both (`player_page`, `season_stats`), and the season's numbers are for the `season_stats` club.
- `data.club_unconfirmed`: null, unless the season could not be read and ESPN's search names another club in the same league as the player page's club. Then `team`, `last_game` and `next_game` are null and the injury list is not checked; it gives both (`player_page`, `search`), and neither is confirmed. A search naming a national team (another league) does not count.
- `data.season_stats`: `for_team` (this season's competitive matches for the club, added up; null when the league's own totals could not be read or disagree with ESPN's list, and for Brazilian clubs, whose cups it covers in part: `cups_incomplete`), `competitions` and `league` (league totals). Null when the season could not be read.
- `data.injury` and `data.injury_checked`: the player's listing in Fantasy Premier League, among his own club's players only. It covers Premier League players only: when `injury_checked` is false (not listed for his club, two listings fit, or the list could not be read), nothing says whether the player is fit.
- `data.unavailable`: sources that could not be read, in this order: "player page", "season stats", "league totals", "team schedule", "team fixtures", "injury list". What they would have said is left out, never told as an absence. The lookup stops after 20 seconds, and the summary names any source that had not answered.

### search_player
Search for a football player by name.
- `query` (str, required): Player name

Returns `data.results[]` with `tm_player_id`, `espn_id`, `name`, `team`, `competition`.

### get_team_profile
Get team info (name, crest, venue) **and the current squad** from ESPN's roster endpoint.
- `team_id` (str, required): ESPN team ID
- `league_slug` (str, optional): League hint

Returns `data.team`, `data.venue` and `data.players[]` (`id`/`espn_athlete_id`, `name`, `position` letter G/D/M/F, `shirt_number`, `age`, `nationality`). `data.manager` is always `{}` today: no manager lookup is performed. The roster is the club's current squad, not a historical one.

### get_daily_schedule
Get all matches for a specific date across all leagues.
- `date` (str, optional): YYYY-MM-DD. Defaults to today.

Returns `data.date` and `data.events[]`:
```json
{
  "id": "748381", "status": "not_started", "start_time": "2026-02-16T20:00Z",
  "competition": {"id": "la-liga"}, "season": {"id": "la-liga-2025"},
  "competitors": [
    {"team": {"id": "9812", "name": "Girona", "abbreviation": "GIR"}, "qualifier": "home", "score": 0},
    {"team": {"id": "83", "name": "Barcelona", "abbreviation": "BAR"}, "qualifier": "away", "score": 0}
  ]
}
```
Status values: `"not_started"`, `"live"`, `"halftime"`, `"closed"`, `"postponed"`.

### get_event_summary
Get match summary with scores.
- `event_id` (str, required): Match/event ID

### get_event_lineups
Get match lineups.
- `event_id` (str, required): Match/event ID

Returns `data.lineups[]` with team, formation, starting players, and bench.

### get_event_statistics
Get match team statistics.
- `event_id` (str, required): Match/event ID

Returns `data.teams[]` with `statistics`: `ball_possession`, `shots_total`, `shots_on_target`, `shots_off_target` (derived), `shots_blocked`, `shot_pct`, `corner_kicks`, `fouls`, `offsides`, `yellow_cards`, `red_cards`, `passes_total`, `passes_accurate`, `pass_pct`, `long_balls_total`, `long_balls_accurate`, `crosses`, `crosses_accurate`, `tackles`, `tackles_effective`, `tackle_pct`, `interceptions`, `clearances`, `clearances_effective`, `penalty_kick_shots`, `penalty_kick_goals`, `goalkeeper_saves`. Values are strings as ESPN displays them. Team-level only: ESPN publishes no per-player passes, tackles or duels for soccer.


### get_event_timeline
Get match timeline/key events (goals, cards, substitutions).
- `event_id` (str, required): Match/event ID

Event `type` values: `goal`, `penalty_goal`, `own_goal`, `penalty_missed` (missed or saved), `yellow_card`, `red_card`, `yellow_red_card`, `substitution` (with `player_in`/`player_out`), plus ESPN's period markers (`kickoff`, `halftime`, …). Count `goal` + `penalty_goal` + `own_goal` to reconcile with the score; for an own goal `team` is the side credited with the goal.

### get_team_schedule
Get schedule for a specific team (past results + upcoming fixtures).
- `team_id` (str, required): ESPN team ID, or the team's name ("Flamengo"). `name_note` says how a shared ("Liverpool") or short ("Tottenham") name was read and what else it can mean; the men's side is taken over a women's side of the same name, and within a competition a name that is not exact is the one team there whose own name, short name, code and place carry every word of it, or else whose own name lies inside it with no side word ("Women", "Ladies", "II", "U21") left over ("Juventus Turin", "IR Iran"; "and", "&", "of", "de" and, in a women's competition, gender words are not counted), so "Arsenal Women" in the Premier League and "D.C. United" in the World Cup are no team. A name that fits several teams ("Inter"), or that teams in two covered competitions share ("Santos"), is an error whose message lists the candidates (name, id, league). A search that fails says so.
- `league_slug` (str, optional): League hint
- `season_year` (str, optional): Season year filter
- `competition_id` (str, optional): Filter to a single competition

### get_head_to_head
Head-to-head history between two teams via football-data.co.uk (free CSV).
**European domestic leagues and Liga MX** (see coverage below). Returns an informative
message for other leagues (MLS, Brazil, Champions League, Euros, World Cup).
- `team_id` (str, required): First team ESPN ID
- `team_id_2` (str, required): Second team ESPN ID
- `league_slug` (str, optional): League hint; inferred from the teams when omitted
- `max_seasons` (int, optional): Recent seasons to search (default 10, max 34)

Returns `data.events[]` (per meeting: `date`, `home_team`/`away_team`, `home_score`/
`away_score`, `result` H/D/A, and a `stats` block with shots/SoT/corners when the
source has them) plus `data.summary` (`total_meetings`, per-team `wins`+`goals`,
`draws`). Only counts meetings played in a shared division; ESPN stays the fixture
authority for live/recent scores.

Each entry in `data.teams[]` carries a `resolved` flag plus `matched_as` (the
football-data.co.uk label it resolved to) or a `reason` when it did not. A club
that could not be matched is reported as such — `total_meetings: 0` with an
unresolved club means "we could not look this pair up", not "they never met".

Coverage: Premier League, Championship, La Liga, Serie A, Serie B, Bundesliga, Ligue 1,
Eredivisie, Primeira Liga, Scottish Premiership, Belgian Pro League, Turkish Super Lig,
Liga MX. Liga MX is read from football-data.co.uk's all-seasons "extra leagues" file
(`new/MEX.csv`, 2012/2013 onward; results only, no shots/corners), where one season
(`2026/2027`) spans that year's Apertura and Clausura and turns over in July.

### get_team_strength
Team strength via ClubElo Elo rating (free CSV). **European clubs only** — a
strength / fixture-difficulty control, not an official result.
- `team_id` (str, required): First team ESPN ID
- `team_id_2` (str, optional): Second team ESPN ID → returns an Elo comparison
- `date` (str, optional): YYYY-MM-DD snapshot for historical Elo (default today)
- `league_slug` (str, optional): League hint; inferred from the teams when omitted
- `max_seasons` (int, optional): Seasons of history for the local-Elo fallback only
  (default 10, max 34); ignored while ClubElo is reachable

Returns `data.teams[]` with `elo`, `rank`, `country`, `level`, `as_of`, `matched_as`,
and a `resolved` flag. With two teams also returns `elo_difference` (team1 − team2)
and `favorite`. Team names are matched to ClubElo's labels (country-scoped, reserve
teams excluded); teams that cannot be confidently matched are reported, not guessed.
Coverage: the same European domestic leagues as `get_head_to_head`. **Liga MX** clubs
are rated by local Elo directly (ClubElo has no Mexican data), with
`fallback_reason` saying so rather than reporting an outage.

**Local-Elo fallback.** When ClubElo is unreachable the command does not fail: it
returns ratings computed here from the football-data.co.uk result CSVs (the same
files head-to-head uses), with `source: "local-elo"`, a `method` string naming the
parameters, and `fallback_reason`. Read `source` before comparing two responses.

`date` is honoured, not ignored: the fallback rates the division **as it stood on
that date** — both the seasons walked and the matches inside them stop there — so a
2020 request is answered with 2020 ratings. Each entry's `as_of` is the last match
actually counted, which is on or before the requested date. Clubs the provider has
renamed (Beveren -> Waasland-Beveren) are rated as one club, not two.

If football-data.co.uk is unreachable too, entries carry `reason:
"no_results_available"` and the message says both sources are down — that is an
outage, not a claim about the club or its name.

The fallback's scale is **division-local and not comparable to ClubElo's** — only
the gap between two ratings within one division carries meaning, so a comparison
across divisions is refused (no `favorite`, no `elo_difference`) rather than
guessed. Entries carry `division_rank` / `division_size` (among the division's
CURRENT members; a since-relegated club is rated but unranked), `games` (check it
— a promoted club may be rated off a handful of matches), and `div`. Two teams in
one division also get `outcome_probabilities`: home/draw/away read empirically off
that division's own history for the given Elo gap, with the `sample` it rests on.

### get_match_forecast
ClubElo win/draw/loss + scoreline forecast for a team's upcoming fixtures (free CSV).
**ClubElo forecasts only ~a week ahead** — empty between matchdays or off-season.
European clubs only; for a Liga MX team the message points to `get_team_strength`
(home as `team_id`, away as `team_id_2`), whose `outcome_probabilities` is the
equivalent W/D/L.
- `team_id` (str, required): Team ESPN ID
- `team_id_2` (str, optional): Opponent ESPN ID → filters to fixtures against that team
- `league_slug` (str, optional): League hint; inferred from the team when omitted

Returns `data.fixtures[]` with `date`, `competition`, home/away teams, `team_side`,
`win_prob`/`draw_prob`/`loss_prob` (team perspective), and `likely_scorelines`.
Model-free probabilities derived from ClubElo's goal-difference distribution — pairs
with the betting/odds skills. Empty results carry an explanatory `message`.

### get_event_xg
Get expected goals (xG) from Understat. **Top 5 leagues only.**
- `event_id` (str, required): Match/event ID

Returns `data.teams[]` with `xg` and `data.shots[]` per shot. May lag 24-48h after a match.

### get_event_players_statistics
Get player-level match statistics with optional xG enrichment.
- `event_id` (str, required): Match/event ID

Returns `data.teams[].players[]` with statistics including `xg` and `xa` (top 5 leagues only).

### get_missing_players
Get injured/missing/doubtful players. **Premier League only** (via FPL).
- `season_id` (str, required): Season slug (must be `premier-league-*`)

Returns `data.teams[].players[]` with status (injured/unavailable/doubtful/suspended), news, chance of playing.

### get_season_transfers
Get transfer history for specific players via Transfermarkt.
- `season_id` (str, required): Season slug
- `tm_player_ids` (list, required): Transfermarkt player IDs

### get_player_season_stats
Get a player's season totals and recent matches via ESPN.
- `player_id` (str, required): ESPN athlete ID
- `league_slug` (str, optional): sports-skills league slug (`serie-a-brazil`, `premier-league`, …) or ESPN code (`bra.1`, `eng.1`). Defaults to the Premier League.

Returns:
- `season_totals`: `competitions[]` (`competition`, `league` code, `team_id`, `stats` keyed by ESPN names: `starts`, `totalGoals`, `goalAssists`, `totalShots`, `shotsOnTarget`, `foulsCommitted`, `foulsSuffered`, `offsides`, `yellowCards`, `redCards`) from ESPN's overview, and `all_competitions`, their sum. National-team competitions count when ESPN lists them.
- `league_totals`: `{league, season, stats}` for the requested league's current season, from `sports.core.api.espn.com/v2/sports/soccer/leagues/{league}/seasons/{season}/types/1/athletes/{id}/statistics`: `appearances`, `starts`, `subIns`, `subOuts`, `minutes`, `totalGoals`, `goalAssists`, `totalShots`, `shotsOnTarget`, `penaltyKickGoals`, `headedGoals`, `shotAssists`, passes, fouls, offsides and cards. `null` with a `warnings` entry when ESPN has none; the call still answers.
- `matches`: ESPN's last ~5 matches across competitions, each with `event_id`, `game_date`, `competition`, `opponent`, `opponent_name`, `home_away`, `result`, `score`, `link` and `stats` (`appearances`, `totalGoals`, ...). Use `get_player_game_log` for every match in one league.

### get_player_game_log
Get one player's matches in one league and season via ESPN's athlete gamelog (`site.web.api.espn.com/apis/common/v3/sports/soccer/{league}/athletes/{id}/gamelog`). Unlike `get_player_season_stats`, every one of the named league's matches is returned, dated. ESPN splits a soccer season between the log without a season and `?season=N` (a Brazilian player's Serie A matches are in the first, their Libertadores matches in the second), so both are read, merged by event id, and only matches whose ESPN league code is the requested one are kept.
- `player_id` (str, required): ESPN athlete ID
- `league_slug` (str, required): sports-skills league slug (`premier-league`, …) or ESPN code (`usa.1`, `usa.nwsl`, `eng.w.1`). There is no default league.
- `season` (int, optional): Season year as ESPN files it (`2026` for MLS 2026, `2026` for the 2026-27 WSL). Without it, the season the unseasoned log names is used. Always two requests.
- `season_type` (str, optional): `regular` (default), `postseason` (conference or league playoffs), `preseason` or `all`. A cup inside a league's log (e.g. `2026 NWSL Challenge Cup`) has `season_type` `other` and appears only with `all`.
- `sort_by`, `descending`, `limit`, `fields` (optional): Row shaping, as in the other game logs.

Returns `games[]`, oldest first: `game_id`, `game_date`, `team_abbreviation`, `opponent`, `opponent_id`, `opponent_name`, `home_away`, `result` (`W`/`D`/`L`), `team_score`, `opponent_score`, `season_type`, `note`, `competition`, `empty_stat_line` (every stat is 0: how ESPN lists a match the player sat out on the bench; a warning counts them) and `stats` keyed by ESPN's stat names (`totalGoals`, `goalAssists`, `totalShots`, `shotsOnTarget`, `foulsCommitted`, `foulsSuffered`, `offsides`, `yellowCards`, `redCards`). Cavan Sullivan (384397) has 31 regular-season and 3 playoff rows in MLS 2025.

### get_player_profile
Get player profile via FPL and/or Transfermarkt.
- `fpl_id` (str, optional): FPL player ID (PL players only)
- `tm_player_id` (str, optional): Transfermarkt player ID (any league)

Returns market value, value history, transfer history. With `fpl_id`, also returns FPL stats.

## Supported Leagues

Premier League, La Liga, Bundesliga, Serie A, Ligue 1, MLS, Championship, Serie B, Eredivisie, Primeira Liga, Serie A Brazil, Champions League, European Championship, World Cup.
