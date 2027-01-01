# WNBA Data — API Reference

## Commands

### get_scoreboard
Get live/recent WNBA scores.
- `date` (str, optional): Date in YYYY-MM-DD format. Defaults to today.

Returns `events[]` with game info, scores, status, and competitors.

### get_standings
Get WNBA standings by conference.
- `season` (int, optional): Season year

Returns `groups[]` with Eastern/Western conferences and team standings including W-L, PCT, GB, and streak.

### get_teams
Get all WNBA teams. No parameters.

Returns `teams[]` with id, name, abbreviation, logo, and location.

### get_team_roster
Get full roster for a team.
- `team_id` (str, required): ESPN team ID (e.g., "5" for Indiana Fever)

Returns `athletes[]` with name, position, jersey number, height, weight, experience.

### get_team_schedule
Get schedule for a specific team.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season` (int, optional): Season year
- `season_type` (str, optional): `regular`, `postseason` (alias `playoffs`), `preseason`, or `all` (regular + postseason). Omitted, ESPN returns every game (preseason and exhibitions included); each row's `season_type` says which.

Returns `events[]` with opponent, date, score (if played), and venue. `last_game` and `next_game` are the season's, playoffs included, also when `events` has the regular season only.

### get_game_summary
Get detailed box score and scoring plays.
- `event_id` (str, required): ESPN event ID

Returns `game_info`, `competitors`, `player_tops`, `boxscore` (stats per player), `scoring_plays`, and `leaders`.

`player_tops` names who has the most points, rebounds and assists in the game (`game`) and on each team (`by_team`), with every player who is level. `leaders` is ESPN's own list and names one player a team.

### get_leaders
Get WNBA statistical leaders (points, rebounds, assists, etc.).
- `season` (int, optional): Season year. Defaults to most recently completed season.

Returns `categories[]` with leader rankings per stat category.

### get_news
Get WNBA news articles.
- `team_id` (str, optional): Filter by team
- `limit` (int, optional): Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two

Returns `articles[]` with headline, description, published date, and link.

### get_play_by_play
Get full play-by-play data for a game.
- `event_id` (str, required): ESPN event ID

Returns play-by-play detail including period, clock, team, play description, and scoring plays.

### get_game_part
Get one part of a game: a quarter, the last minutes, or the last minutes of a quarter. Give `period`, `last_minutes` or both.
- `team_id` (str, optional): ESPN team ID, abbreviation or name, for the team's latest started game
- `event_id` (str, optional): ESPN event ID, for any other game. One of `team_id` and `event_id` is required.
- `period` (int, optional): Which quarter. `5` is the 1st overtime.
- `last_minutes` (int, optional): The last minutes of the game so far, or of `period`
- `player` (str, optional): Player name, such as "Sabrina Ionescu", for that player's numbers and plays only

Returns `game`, `part`, `score_before`, `score_after` and `plays[]`. A part with more than 60 plays gives its scoring plays only, and `plays_shown` says so. `top_scorers[]` has the five highest scorers of the part. `player` has `in_this_part`, counted from ESPN's plays: each number is there only when the same count over the whole game equals the box score, and `not_counted` names the others. For a player who sat out, `played` is false and `note` gives ESPN's reason.

### get_win_probability
Get win probability chart data for a game.
- `event_id` (str, required): ESPN event ID

Returns timestamped home/away win probability percentages throughout the game.

### get_schedule
Get WNBA schedule for a specific date or season.
- `date` (str, optional): Date in YYYY-MM-DD format
- `season` (int, optional): Season year (used only if no date provided)

Returns `events[]` for the specified date.

### get_injuries
Get current WNBA injury reports across all teams. No parameters.

Returns `teams[]` with per-team injury lists including player name, position, status, injury type, and detail.

### get_transactions
Get recent WNBA transactions (trades, signings, waivers).
- `limit` (int, optional): Max transactions to return. Defaults to 50.

Returns `transactions[]` with date, team, and description.

### get_futures
Get WNBA futures/odds markets (Championship winner, MVP, etc.).
- `limit` (int, optional): Max entries per market. Defaults to 10.
- `season_year` (int, optional): Season year. Defaults to current.

Returns `futures[]` with market name and entries (team/player name + odds value). Each market reports one provider: the group with usable entries and the lowest finite numeric priority. Numeric strings are accepted; missing/invalid priorities rank after numeric priorities, and ties use ESPN response order. `provider` is included only when the selected group has a name.

### get_team_rankings
Every WNBA team ranked by one stat, from the teams' own figures. Current regular season only.
- `stat` (str, required): `points`, `points_allowed`, `point_differential`, `field_goal_pct`, `field_goal_pct_allowed`, `three_point_pct`, `threes_made`, `free_throw_pct`, `rebounds`, `assists`, `turnovers`, `steals`, `blocks`

Returns `stat`, `order` (`highest first` or `lowest first`), `season` (such as `2026-27`), `season_type` and `teams[]` with `rank`, `team` and `value`. Teams that are level share a rank.

### get_team_stats
Get full team statistical profile for a season.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season_year` (int, optional): Season year. Defaults to current.
- `season_type` (int, optional): 2=regular (default), 3=postseason.

Returns `key_stats` (the main numbers, with a league rank where ESPN's ranks the league) and `categories[]` with detailed stats including value, rank, and per-game averages.
`season_leaders` has the top three in points, rebounds and assists by average per game, each with the season's total and
games. When somebody else has the most in total, its `note` names both and the games of each.

### get_player_status
Find one player's current team, latest game, next game and injury listing in one call. Use it first for "is he playing tonight?", "how did he do?" or "what team is he on?": players change teams, so never assume the team.
- `player_name` (str, required): Full or partial name.
- `timezone` (str, optional): IANA zone for `day` and `local_start`. Defaults to `America/New_York`.

Returns `player` (`player_id` is ESPN's athlete id), `team`, `last_game` (the team's latest finished game; `played` says whether the player has a stat line from it, and `stats` is that line), `last_played` (the player's own latest game, when it is another one), `next_game` (once it has started it has `played` and `stats` too, with the numbers so far), `injury` (from the player's own page, or null), `season_stats` (ESPN's short line for `season`: `regular_season`, `career` and, when it has them, `postseason` and `last_5_games`; or null), `other_players` (other matches for the name) and `summary` in words. A source that could not be read is named in `unavailable`. No listed injury does not confirm that a player will play.
A team's name, code or nickname gets that team's injury listing (`player` null, `team`, `injuries`) when no player found has every word asked as a word of their own name, so "Kings" is Sacramento's listing while "Washington" or "KC" stays a player's; a name that several teams share is an error that names them.

### get_player_stats
Get full player statistical profile for a season.
- `player_id` (str, required): ESPN athlete ID
- `season_year` (int, optional): Season year. Defaults to current.
- `season_type` (int, optional): 2=regular (default), 3=postseason.

Returns `categories[]` with detailed stats including value, rank, and per-game averages.

### get_player_game_log
Get one player's games in a season via ESPN's athlete gamelog (`site.web.api.espn.com/apis/common/v3/sports/.../athletes/{id}/gamelog`, one request).
- `player_id` (str, required): ESPN athlete ID. Find it with `get_team_roster`.
- `season` (int, optional): Season year (e.g. `2025`). Defaults to current.
- `season_type` (str, optional): `regular` (default), `postseason`, `preseason` or `all`.
- `sort_by`, `descending`, `limit`, `fields` (optional): Row shaping (`sort_by` then `limit`; `fields` always keeps `game_id`, `game_date`, `team_abbreviation`, `opponent`). Stat keys are addressable directly. With any set, the response adds `total_rows` and `returned_rows`.

Returns `games[]`, oldest first: `game_id`, `game_date`, `team_abbreviation`, `opponent` (abbreviation), `opponent_id`, `opponent_name`, `home_away`, `result` (`W`/`L`), `team_score`, `opponent_score`, `season_type`, `note` (e.g. a bowl or tournament round), and `stats` keyed by ESPN's stat names (`points`, `totalRebounds`, `assists`, `minutes`, ...). The stat columns are the ones ESPN keeps for that player, so they differ by position. An unknown `player_id` returns an error. Jonquel Jones (2999101) has 31 regular-season rows in 2025.

## Team IDs

| Team | ID |
|------|----|
| Atlanta Dream | 3 |
| Chicago Sky | 4 |
| Connecticut Sun | 6 |
| Dallas Wings | 8 |
| Indiana Fever | 5 |
| Las Vegas Aces | 9 |
| Los Angeles Sparks | 14 |
| Minnesota Lynx | 16 |
| New York Liberty | 17 |
| Phoenix Mercury | 21 |
| Seattle Storm | 26 |
| Washington Mystics | 30 |

Use `get_teams` for the complete, authoritative list.
