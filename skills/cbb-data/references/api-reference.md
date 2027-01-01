# College Basketball (CBB) — API Reference

## Commands

### get_scoreboard
Get live/recent college basketball scores.
- `date` (str, optional): Date in YYYY-MM-DD format. Defaults to today.
- `group` (int, optional): Conference group ID to filter.
- `limit` (int, optional): Max events to return.

Returns `events[]` with game info, scores, competitor names, and ranked status.

### get_standings
Get college basketball standings by conference.
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `group` (int, optional): Conference ID to filter.

Returns conference standings with W-L records.

### get_teams
Get all D1 men's college basketball teams (360+ teams). No parameters.

Returns `teams[]` with id, name, abbreviation, logo, and location.

### get_team_roster
Get full roster for a college basketball team.
- `team_id` (str, required): ESPN team ID.

Returns `athletes[]` with name, position, jersey number, height, weight.

### get_team_schedule
Get schedule for a specific college basketball team.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `season_type` (str, optional): `regular`, `postseason` (alias `playoffs`), `preseason`, or `all` (regular + postseason). Omitted, ESPN returns the regular season only, so NCAA-tournament (and NIT/CBI) games need `postseason` or `all`.

Returns `events[]` with opponent, date, score (if played), and venue. `last_game` and `next_game` are the season's, tournament included, also when `events` has the regular season only. `other_team_games` has what the school's football team plays today or played yesterday, if anything.

### get_game_summary
Get detailed game summary with box score and player stats.
- `event_id` (str, required): ESPN event ID.

Returns `game_info`, `competitors`, `player_tops`, `boxscore` (stats per player), `scoring_plays`, and `leaders`.

`player_tops` names who has the most points, rebounds and assists in the game (`game`) and on each team (`by_team`), with every player who is level. `leaders` is ESPN's own list and names one player a team.

### get_rankings
Get college basketball rankings — AP Top 25, Coaches Poll.
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `week` (int, optional): Week number for historical rankings.

Returns `polls[]` with poll name and `teams[]` containing rank, previous rank, record, points, and first-place votes.

### get_news
Get college basketball news articles.
- `team_id` (str, optional): ESPN team ID to filter news by team.
- `limit` (int, optional): Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two

Returns `articles[]` with headline, description, published date, and link.

### get_play_by_play
Get full play-by-play data for a game.
- `event_id` (str, required): ESPN event ID.

Returns play-by-play detail including period, clock, team, play description, and scoring plays.

### get_game_part
Get one part of a game: a half, the last minutes, or the last minutes of a half. Give `period`, `last_minutes` or both.
- `team_id` (str, optional): ESPN team ID, abbreviation or name, for the team's latest started game
- `event_id` (str, optional): ESPN event ID, for any other game. One of `team_id` and `event_id` is required.
- `period` (int, optional): Which half. `3` is the 1st overtime.
- `last_minutes` (int, optional): The last minutes of the game so far, or of `period`
- `player` (str, optional): Player name, such as "Cooper Flagg", for that player's numbers and plays only

Returns `game`, `part`, `score_before`, `score_after` and `plays[]`. A part with more than 60 plays gives its scoring plays only, and `plays_shown` says so. `top_scorers[]` has the five highest scorers of the part. `player` has `in_this_part`, counted from ESPN's plays: each number is there only when the same count over the whole game equals the box score, and `not_counted` names the others. For a player who sat out, `played` is false and `note` gives ESPN's reason.

### get_win_probability
Get win probability chart data for a game.
- `event_id` (str, required): ESPN event ID.

Returns timestamped home/away win probability percentages throughout the game.

### get_schedule
Get college basketball schedule.
- `date` (str, optional): Date in YYYY-MM-DD format.
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `group` (int, optional): Conference group ID to filter.

Returns `events[]` for the specified date or season.

### get_futures
Get college basketball futures/odds markets (National Championship, Player of the Year, etc.).
- `limit` (int, optional): Max entries per market. Defaults to 10.
- `season_year` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.

Returns `futures[]` with market name and entries (team/player name + odds value). Each market reports one provider: the group with usable entries and the lowest finite numeric priority. Numeric strings are accepted; missing/invalid priorities rank after numeric priorities, and ties use ESPN response order. `provider` is included only when the selected group has a name.

### get_team_stats
Get full team statistical profile for a season.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season_year` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `season_type` (int, optional): 2=regular (default), 3=postseason.

Returns `key_stats` (the main numbers, with a league rank where ESPN's ranks the league) and `categories[]` with detailed stats including value, rank, and per-game averages.
`season_leaders` has the top three in points, rebounds and assists by average per game, each with the season's total and
games. When somebody else has the most in total, its `note` names both and the games of each.
A college season is always the whole one, tournaments included.

### get_player_stats
Get full player statistical profile for a season.
- `player_id` (str, required): ESPN athlete ID.
- `season_year` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `season_type` (int, optional): 2=regular (default), 3=postseason.

Returns `categories[]` with detailed stats including value, rank, and per-game averages.

### get_player_game_log
Get one player's games in a season via ESPN's athlete gamelog (`site.web.api.espn.com/apis/common/v3/sports/.../athletes/{id}/gamelog`, one request).
- `player_id` (str, required): ESPN athlete ID. Find it with `get_team_roster`.
- `season` (int, optional): Year the season ends (`2025` = 2024-25). Defaults to current.
- `season_type` (str, optional): `regular` (default), `postseason`, `preseason` or `all`.
- `sort_by`, `descending`, `limit`, `fields` (optional): Row shaping (`sort_by` then `limit`; `fields` always keeps `game_id`, `game_date`, `team_abbreviation`, `opponent`). Stat keys are addressable directly. With any set, the response adds `total_rows` and `returned_rows`.

Returns `games[]`, oldest first: `game_id`, `game_date`, `team_abbreviation`, `opponent` (abbreviation), `opponent_id`, `opponent_name`, `home_away`, `result` (`W`/`L`), `team_score`, `opponent_score`, `season_type`, `note` (e.g. a bowl or tournament round), and `stats` keyed by ESPN's stat names (`points`, `totalRebounds`, `fieldGoalsMade-fieldGoalsAttempted`, ...). The stat columns are the ones ESPN keeps for that player, so they differ by position. An unknown `player_id` returns an error. Cooper Flagg (5041939) has 32 regular-season rows and 5 postseason rows in 2025 (2024-25).

### get_power_index
Get BPI (Basketball Power Index) ratings for D1 teams.
- `team_id` (str, optional): ESPN team ID to filter to one team.
- `limit` (int, optional): Max teams to return. Defaults to 25.
- `page` (int, optional): Page number for pagination. Defaults to 1.

Returns BPI ratings and rankings for the selected teams.

### get_tournament_projections
Get NCAA tournament projections with seeds, regions, and advancement probabilities.
- `limit` (int, optional): Max teams to return. Defaults to the 68-team tournament field.

Returns projected tournament teams with seed, region, and advancement probabilities.

### compare_teams
Compare two teams using BPI ratings and season stats.
- `team_a_id` (str, required): ESPN team ID for team A.
- `team_b_id` (str, required): ESPN team ID for team B.

Returns a side-by-side comparison of both teams.

### find_upset_candidates
Find potential upsets based on BPI versus seed differential.
- `min_seed` (int, optional): Minimum seed to consider. Defaults to 10.
- `max_seed` (int, optional): Maximum seed to consider. Defaults to 16.

Returns potential upset candidates and their BPI-versus-seed differential.

## Conference IDs (group parameter)

| Conference | Group ID | Conference | Group ID |
|-----------|----------|-----------|----------|
| ACC | 2 | Big 12 | 8 |
| SEC | 23 | Big Ten | 7 |
| Big East | 4 | Pac-12 | 21 |
| American | 62 | Mountain West | 44 |
| Atlantic 10 | 3 | West Coast | 29 |
| Missouri Valley | 18 | Colonial | 10 |

**Note:** Conference IDs are different from CFB conference IDs.

## Common Team IDs

| Team | ID | Team | ID |
|------|-----|------|-----|
| Duke | 150 | Kansas | 2305 |
| Kentucky | 96 | North Carolina | 153 |
| UConn | 41 | Gonzaga | 2250 |
| Villanova | 222 | UCLA | 26 |
| Michigan State | 127 | Arizona | 12 |
| Purdue | 2509 | Houston | 248 |
| Tennessee | 2633 | Auburn | 2 |
| Baylor | 239 | Creighton | 156 |

Use `get_teams` for the complete list of all 360+ D1 teams.

## Season Structure

- **Non-Conference Season**: November – December
- **Conference Play**: January – early March
- **Conference Tournaments**: Early–mid March
- **NCAA Tournament (March Madness)**: Mid-March – early April (First Four, First/Second Round, Sweet 16, Elite 8, Final Four, Championship)
