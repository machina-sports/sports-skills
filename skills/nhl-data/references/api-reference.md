# NHL Data — API Reference

## Commands

### get_scoreboard
Get live/recent NHL scores.
- `date` (str, optional): Date in YYYY-MM-DD format. Defaults to today.

Returns `events[]` with game info, scores, status, and competitors.

### get_standings
Get NHL standings by conference and division.
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.

Returns `groups[]` with Eastern/Western conferences and division standings including W-L-OTL, points, regulation wins, goals for/against, and streak.

### get_schedule_strength
Rank remaining regular-season schedules by opponents' combined points percentage, hardest first.
- `conference` (str, optional): East or West, or a division such as Atlantic. Defaults to the whole league.

Returns `hardest`, `easiest` and `teams[]` with games left, home, away and neutral counts, opponents' records, back-to-backs left (Eastern dates) and rank. Repeat opponents count each time. Teams with no games left are omitted. A combined record with no games played has no percentage or rank.

Check `complete`, `warnings` and `note` for missing games or an assumed season end. If standings defaulted to last season, the call declines to rank and reports `season` and `defaulted_from`.

### get_teams
Get all NHL teams. No parameters.

Returns `teams[]` with id, name, abbreviation, logo, and location.

### get_team_roster
Get full roster for a team.
- `team_id` (str, required): ESPN team ID (e.g., "21" for Maple Leafs)

Returns `athletes[]` with name, position, jersey number, height, weight, experience, birthplace, and shoots/catches.

### get_team_schedule
Get schedule for a specific team.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `season_type` (str, optional): `regular`, `postseason` (alias `playoffs`), `preseason`, or `all` (regular + playoffs). Omitted, ESPN returns the regular season only, so playoff games need `postseason` or `all`.

Returns `events[]` with opponent, date, score (if played), and venue. `last_game` and `next_game` are the season's, playoffs included, also when `events` has the regular season only. A playoff game has its name in `event_note`, and `playoff_series[]` has the games each side won in every series. `other_team_games` has what a team of the same name in another league plays today or played yesterday, if anything: the Kings (NBA), the Panthers and Jets (NFL) and the Rangers (MLB).

### get_game_summary
Get detailed box score and scoring plays.
- `event_id` (str, required): ESPN event ID

Returns `game_info`, `competitors`, `player_tops`, `boxscore` (stats per player), `scoring_plays`, and `leaders`.

`player_tops` names who has the most goals, assists and points in the game (`game`) and on each team (`by_team`), with every player who is level. A player whose row has no goals or assists column, such as a goalie, is counted from the scoring plays, each credit a row's by the athlete id the play carries, or by its name when only one row has it; shootout attempts (period "SO") count for no one. A category whose box score and scoring plays do not agree, or with a credit no one row has, is left out and named in `player_tops_withheld`; so are all three when the plays' goals do not come to each team's score (a shootout winner's score has one more), as when a goal is not yet in the plays. `leaders` is ESPN's own list and names one player a team.

### get_leaders
Get NHL statistical leaders (goals, assists, points, etc.).
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.

Returns `categories[]` with leader rankings per stat category.

### get_news
Get NHL news articles.
- `team_id` (str, optional): Filter by team
- `limit` (int, optional): Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two

Returns `articles[]` with headline, description, published date, and link.

### get_play_by_play
Get full play-by-play data for a game.
- `event_id` (str, required): ESPN event ID

Returns play-by-play detail including period, clock, team, play type, and scoring plays.

### get_schedule
Get NHL games for a specific date.
- `date` (str, optional): Date in YYYY-MM-DD format
- `season` (int, optional): Not a filter: ESPN's scoreboard has none. With `date` it is ignored; alone it returns an error. For a season use `get_team_schedule(team_id, season)`.

Returns `events[]` for the specified date.

### get_injuries
Get current NHL injury reports across all teams. No parameters.

Returns `teams[]` with per-team injury lists including player name, position, status (Out/Day-To-Day/IR), injury type, and detail.

### get_transactions
Get recent NHL transactions (trades, signings, waivers).
- `limit` (int, optional): Max transactions to return. Defaults to 50.

Returns `transactions[]` with date, team, and description.

### get_futures
Get NHL futures/odds markets (Stanley Cup winner, Hart Trophy, etc.).
- `limit` (int, optional): Max entries per market. Defaults to 10.
- `season_year` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.

Returns `futures[]` with market name and entries (team/player name + odds value). Each market reports one provider: the group with usable entries and the lowest finite numeric priority. Numeric strings are accepted; missing/invalid priorities rank after numeric priorities, and ties use ESPN response order. `provider` is included only when the selected group has a name.

### get_team_rankings
Every NHL team ranked by one stat, from the teams' own figures. Current regular season only.
- `stat` (str, required): `goals`, `goals_allowed`, `shots`, `shots_allowed`, `shot_share` (shots on goal in all situations, not shot attempts), `power_play`, `penalty_kill`, `shooting_pct`, `save_pct`, `shutouts`, `penalty_minutes`

Returns `stat`, `order` (`highest first` or `lowest first`), `season` (such as `2026-27`), `season_type` and `teams[]` with `rank`, `team` and `value`. Teams that are level share a rank.

### get_team_stats
Get full team statistical profile for a season.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season_year` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `season_type` (int, optional): 2=regular (default), 3=postseason.

Returns `key_stats` (the main numbers, with a league rank where ESPN's ranks the league) and `categories[]` with detailed stats including value, rank, and per-game averages.
`season_leaders` has the top three in points, goals and assists, each with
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
- `season_year` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `season_type` (int, optional): 2=regular (default), 3=postseason.

Returns `categories[]` with detailed stats including value, rank, and per-game averages.

### get_nhlstats_player_game_log
Get one player's games in a season via the NHL API (`/v1/player/{id}/game-log/{season}/{type}`).
- `player_id` (str, optional): NHL player id (e.g. `8478402`). Find it with `find_nhl_player`.
- `player` (str, optional): Player name to resolve instead of `player_id`. Must match exactly one player.
- `season` (int or str, optional): Season starting year (`2025`) or NHL form (`"20252026"`). Defaults to current.
- `season_type` (str, optional): `regular` (default) or `playoffs`.
- `sort_by`, `descending`, `limit`, `fields` (optional): Row shaping (`sort_by` then `limit`; `fields` always keeps `game_id`, `game_date`, `team_abbreviation`, `opponent`). Stat keys (`points`, `toi`) are addressable directly. With any set, the response adds `total_rows` and `returned_rows`.

Returns `games[]`, oldest first: `game_id`, `game_date`, `opponent` (abbreviation), `home_away`, `result` (`W`/`L`), `decided_by` (`REG`/`OT`/`SO`), `team_score`, `opponent_score`, `team_abbreviation`, `team_abbreviation_espn`, and `stats` (skaters: `goals`, `assists`, `points`, `plusMinus`, `shots`, `toi`, ...; goalies: `decision`, `shotsAgainst`, `goalsAgainst`, `savePctg`, ...). The game log has no scores, so `result` and the scores come from each team's `club-schedule-season` (one more cached request per team); if that fails they are `null` and `warnings` says why. Connor McDavid (8478402) has 82 regular-season rows in 2025-26.

## Team IDs

| Team | ID | Team | ID |
|------|-----|------|-----|
| Anaheim Ducks | 25 | Nashville Predators | 27 |
| Boston Bruins | 1 | New Jersey Devils | 11 |
| Buffalo Sabres | 2 | New York Islanders | 12 |
| Calgary Flames | 3 | New York Rangers | 13 |
| Carolina Hurricanes | 7 | Ottawa Senators | 14 |
| Chicago Blackhawks | 4 | Philadelphia Flyers | 15 |
| Colorado Avalanche | 17 | Pittsburgh Penguins | 16 |
| Columbus Blue Jackets | 29 | San Jose Sharks | 18 |
| Dallas Stars | 9 | Seattle Kraken | 124292 |
| Detroit Red Wings | 5 | St. Louis Blues | 19 |
| Edmonton Oilers | 6 | Tampa Bay Lightning | 20 |
| Florida Panthers | 26 | Toronto Maple Leafs | 21 |
| Los Angeles Kings | 8 | Utah Mammoth | 129764 |
| Minnesota Wild | 30 | Vancouver Canucks | 22 |
| Montreal Canadiens | 10 | Vegas Golden Knights | 37 |
| | | Washington Capitals | 23 |
| | | Winnipeg Jets | 28 |

Use `get_teams` for the complete, authoritative list.
