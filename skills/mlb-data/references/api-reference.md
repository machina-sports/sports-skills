# MLB Data — API Reference

## Commands

### get_scoreboard
Get live/recent MLB scores.
- `date` (str, optional): Date in YYYY-MM-DD format. Defaults to today.

Returns `events[]` with game info, scores (by inning), status, and competitors.

### get_standings
Get MLB standings by league and division.
- `season` (int, optional): Season year

Returns `groups[]` with AL/NL leagues and East/Central/West division standings including W-L, PCT, GB, runs scored/allowed, run differential, and streak.

### get_teams
Get all 30 MLB teams. No parameters.

Returns `teams[]` with id, name, abbreviation, logo, and location.

### get_team_roster
Get full roster for a team.
- `team_id` (str, required): ESPN team ID (e.g., "10" for Yankees)

Returns `athletes[]` with name, position, jersey number, height, weight, experience, bats/throws, and birthplace.

### get_team_schedule
Get schedule for a specific team.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season` (int, optional): Season year
- `season_type` (str, optional): `regular`, `postseason` (alias `playoffs`), `preseason`, or `all` (regular + playoffs). Omitted, ESPN returns the regular season only, so playoff games need `postseason` or `all`.

Returns `events[]` with opponent, date, score (if played), and venue. `last_game` and `next_game` are the season's, playoffs included, also when `events` has the regular season only. A playoff game has its name in `event_note`, and `playoff_series[]` has the games each side won in every series. `other_team_games` has what a team of the same name in another league plays today or played yesterday, if anything: the Rangers (NHL) and the Cardinals and Giants (NFL).

### get_game_summary
Get detailed box score and scoring plays.
- `event_id` (str, required): ESPN event ID

Returns `game_info`, `competitors`, `boxscore` (batting/pitching stats per player), `scoring_plays`, and `leaders`.

### get_leaders
Get MLB statistical leaders (batting avg, home runs, ERA, etc.).
- `season` (int, optional): Season year

Returns `categories[]` with leader rankings per stat category.

### get_news
Get MLB news articles.
- `team_id` (str, optional): Filter by team
- `limit` (int, optional): Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two

Returns `articles[]` with headline, description, published date, and link.

### get_play_by_play
Get full play-by-play data for a game.
- `event_id` (str, required): ESPN event ID

Returns play-by-play detail including inning, outs, batter, pitcher, play description, and scoring plays.

### get_win_probability
Get win probability chart data for a game.
- `event_id` (str, required): ESPN event ID

Returns timestamped home/away win probability percentages throughout the game.

### get_schedule
Get MLB games for a specific date.
- `date` (str, optional): Date in YYYY-MM-DD format
- `season` (int, optional): Not a filter: ESPN's scoreboard has none. With `date` it is ignored; alone it returns an error. For a season use `get_team_schedule(team_id, season)`.

Returns `events[]` for the specified date.

### get_injuries
Get current MLB injury reports across all teams. No parameters.

Returns `teams[]` with per-team injury lists including player name, position, status (10-Day IL/15-Day IL/60-Day IL/Day-To-Day), injury type, and detail.

### get_transactions
Get recent MLB transactions (trades, signings, DFA, IL moves).
- `limit` (int, optional): Max transactions to return. Defaults to 50.

Returns `transactions[]` with date, team, and description.

### get_futures
Get MLB futures/odds markets (World Series winner, league pennants, division winners, etc.).
- `limit` (int, optional): Max entries per market. Defaults to 10.
- `season_year` (int, optional): Season year. Defaults to current.

Returns `futures[]` with market name and entries (team/player name + odds value). Each market reports one provider: the group with usable entries and the lowest finite numeric priority. Numeric strings are accepted; missing/invalid priorities rank after numeric priorities, and ties use ESPN response order. `provider` is included only when the selected group has a name.

### get_depth_chart
Get depth chart for a specific team.
- `team_id` (str, required): ESPN team ID

Returns `charts[]` with positional depth (lineup, rotation, bullpen) and player depth order.

### get_team_rankings
Every MLB team ranked by one stat, from the teams' own figures. Current regular season only.
- `stat` (str, required): `runs`, `home_runs`, `batting_average`, `on_base_pct`, `slugging`, `ops`, `stolen_bases`, `era`, `whip`, `strikeouts`, `opponent_average`, `errors`

Returns `stat`, `order` (`highest first` or `lowest first`), `season` (such as `2026-27`), `season_type` and `teams[]` with `rank`, `team` and `value`. Teams that are level share a rank.

### get_team_stats
Get full team statistical profile for a season.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season_year` (int, optional): Season year. Defaults to current.
- `season_type` (int, optional): 2=regular (default), 3=postseason.

Returns `key_stats` (the main numbers, with a league rank where ESPN's ranks the league) and `categories[]` (Batting, Pitching, Fielding) with detailed stats including value, rank, and per-game averages.
`season_leaders` has the top three in home runs, RBI, hits, pitching wins, strikeouts and saves, each with
their season total and games. Players level with the third are listed too.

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

### get_mlbstats_player_stats
Get a player's stats via the MLB Stats API (statsapi.mlb.com).
- `player_id` (str, optional): MLB person id (e.g. `660271`). Find it with `find_mlb_player`.
- `player` (str, optional): Player name to resolve instead of `player_id`. Must match exactly one player.
- `stat_type` (str, optional): `season` (default), `career`, `year_by_year`, or `game_log` (one split per game).
- `stat_group` (str, optional): `hitting` (default), `pitching`, or `fielding`.
- `season` (int, optional): Season year for `season` and `game_log`. Defaults to the most recent season.
- `sort_by`, `descending`, `limit`, `fields` (optional): Row shaping, see SKILL.md. Stat keys (`homeRuns`, `strikeOuts`) are addressable directly.

Returns `splits[]`, each with `season`, `team` and a `stats` bag in MLB's keys. `game_log` splits add `game_pk`, `game_date`, `game_type`, `opponent`, `home_away` (`home`/`away`) and `result` (`W`/`L`): 158 hitting splits for Shohei Ohtani (660271) in 2025.

## Team IDs

| Team | ID | Team | ID |
|------|-----|------|-----|
| Arizona Diamondbacks | 29 | Milwaukee Brewers | 8 |
| Atlanta Braves | 15 | Minnesota Twins | 9 |
| Baltimore Orioles | 1 | New York Mets | 21 |
| Boston Red Sox | 2 | New York Yankees | 10 |
| Chicago Cubs | 16 | Oakland Athletics | 11 |
| Chicago White Sox | 4 | Philadelphia Phillies | 22 |
| Cincinnati Reds | 17 | Pittsburgh Pirates | 23 |
| Cleveland Guardians | 5 | San Diego Padres | 25 |
| Colorado Rockies | 27 | San Francisco Giants | 26 |
| Detroit Tigers | 6 | Seattle Mariners | 12 |
| Houston Astros | 18 | St. Louis Cardinals | 24 |
| Kansas City Royals | 7 | Tampa Bay Rays | 30 |
| Los Angeles Angels | 3 | Texas Rangers | 13 |
| Los Angeles Dodgers | 19 | Toronto Blue Jays | 14 |
| Miami Marlins | 28 | Washington Nationals | 20 |

Use `get_teams` for the complete, authoritative list.
