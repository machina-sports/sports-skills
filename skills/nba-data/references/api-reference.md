# NBA Data — API Reference

## Commands

### get_scoreboard
Get live/recent NBA scores.
- `date` (str, optional): Date in YYYY-MM-DD format. Defaults to today.

Returns `events[]` with game info, scores, status, and competitors, plus `day` (the slate's date). `start_time` is UTC, so an evening game carries the next day's date there; each event's `game_date` (YYYY-MM-DD) is its date on the league's US Eastern calendar, the date to match against `date`.

### get_standings
Get NBA standings by conference.
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.

Returns `groups[]` with Eastern/Western conferences and team standings including W-L, PCT, GB, streak, home/away/conference records, and PPG.

### get_schedule_strength
Rank remaining regular-season schedules by opponents' combined win percentage, hardest first.
- `conference` (str, optional): East or West, or a division such as Atlantic. Defaults to the whole league.

Returns `hardest`, `easiest` and `teams[]` with games left, home, away and neutral counts, opponents' records, back-to-backs left (Eastern dates) and rank. Repeat opponents count each time. Teams with no games left are omitted. A combined record with no games played has no percentage or rank.

Check `complete`, `warnings` and `note` for missing games or an assumed season end. If standings defaulted to last season, the call declines to rank and reports `season` and `defaulted_from`.

### get_teams
Get all 30 NBA teams. No parameters.

Returns `teams[]` with id, name, abbreviation, logo, and location.

### get_team_roster
Get full roster for a team.
- `team_id` (str, required): ESPN team ID (e.g., "13" for Lakers)

Returns `athletes[]` with name, position, jersey number, height, weight, experience.

### get_team_schedule
Get schedule for a specific team.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `season_type` (str, optional): `regular`, `postseason` (alias `playoffs`), `playin`, `preseason`, or `all` (regular + play-in + playoffs). Omitted, ESPN returns the regular season only, so playoff and play-in games need `postseason`/`playin` or `all`.

Returns `events[]` with opponent, date, score (if played), and venue. `last_game` and `next_game` are the season's, playoffs included, also when `events` has the regular season only. A playoff game has its name in `event_note`, and `playoff_series[]` has the games each side won in every series. `other_team_games` has what a team of the same name in another league plays today or played yesterday, if anything: the Kings (NHL).

### get_team_scoring
For a team's recent top scorers, use this instead of collecting and adding individual box scores.
- `team_id` (str, required): ESPN team ID from `get_teams`.
- `limit` (int, optional): Number of completed games, 1 to 10, default 5.
- `season` (int, optional): Season end year. Defaults to current. Does not cross seasons.
- `season_type` (str, optional): `all` (regular + play-in + playoffs, default), `regular`, `playin`, `postseason`, or `preseason`.

Returns `wins`, `losses` and `games[]` newest first with event ID, date, opponent, score and all tied team scoring leaders.
`players[]` ranks everyone who played for the team by total points, with ESPN athlete ID, games played, points per game
and points by event ID in `by_event` (games not played are absent).
All of these cover only the chosen games, as `note` says. Who leads the team over the season is in `season_leaders`, as
in `get_team_stats`; it is absent when it cannot be read, and for the preseason and the play-in.
The default season selection reads three ESPN schedules. Up to three box scores are read concurrently
under the shared ESPN rate limit. All schedule and box score reads share a 10-second budget.
The call returns an error if the deadline expires, too few games are final or player points do not
add up to the team score. It never returns a partial ranking.

### get_game_summary
Get detailed box score and scoring plays.
- `event_id` (str, required): ESPN event ID

Returns `game_info`, `competitors`, `player_tops`, `boxscore` (stats per player), `scoring_plays`, and `leaders`.

`player_tops` names who has the most points, rebounds and assists in the game (`game`) and on each team (`by_team`), with every player who is level. `leaders` is ESPN's own list and names one player a team.

### get_leaders
Get NBA statistical leaders (points, rebounds, assists, etc.).
- `season` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.

Returns `categories[]` with leader rankings per stat category.

### get_news
Get NBA news articles.
- `team_id` (str, optional): Filter by team
- `limit` (int, optional): Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two

Returns `articles[]` with headline, description, published date, and link.

### get_play_by_play
Get full play-by-play data for a game.
- `event_id` (str, required): ESPN event ID

Returns play-by-play detail including period, clock, team, play description, and scoring plays. `teams` names the `home` and `away` sides (`id`, `abbreviation`, `name`) that `home_score` and `away_score` refer to, and each play's `team` is the acting team's abbreviation (empty when no team acted). A live game served from the NBA CDN keeps its own `actions[]` shape.

### get_game_part
Get one part of a game: a quarter, the last minutes, or the last minutes of a quarter. Give `period`, `last_minutes` or both.
- `team_id` (str, optional): ESPN team ID, abbreviation or name, for the team's latest started game
- `event_id` (str, optional): ESPN event ID, for any other game. One of `team_id` and `event_id` is required.
- `period` (int, optional): Which quarter. `5` is the 1st overtime.
- `last_minutes` (int, optional): The last minutes of the game so far, or of `period`
- `player` (str, optional): Player name, such as "Jalen Brunson", for that player's numbers and plays only

Returns `game`, `part`, `score_before`, `score_after` and `plays[]`. A part with more than 60 plays gives its scoring plays only, and `plays_shown` says so. `top_scorers[]` has the five highest scorers of the part. `player` has `in_this_part`, counted from ESPN's plays: each number is there only when the same count over the whole game equals the box score, and `not_counted` names the others. For a player who sat out, `played` is false and `note` gives ESPN's reason.

### get_event_summary
Get one game as its scoreboard event plus its play-by-play, from one ESPN read.
- `event_id` (str, required): ESPN event ID

Returns `event`, the game exactly as `get_scoreboard` states one, and `plays`, what `get_play_by_play` returns on the ESPN path (omitted for a game with no plays yet). It never reads the NBA CDN, so the shape is the same before, during and after the game. This is the command `--format=machina-canonical` accepts for the NBA; that mode also requires `--observed-at` and `--start-time-precision`.

### get_win_probability
Get win probability chart data for a game.
- `event_id` (str, required): ESPN event ID

Returns timestamped home/away win probability percentages throughout the game.

### get_schedule
Get NBA games for a specific date.
- `date` (str, optional): Date in YYYY-MM-DD format
- `season` (int, optional): Not a filter: ESPN's scoreboard has none. With `date` it is ignored; alone it returns an error. For a season use `get_team_schedule(team_id, season)`.

Returns `events[]` for the specified date.

### get_injuries
Get current NBA injury reports across all teams. No parameters.

Returns `teams[]` with per-team injury lists including player name, position, status (Out/Doubtful/Questionable/Day-To-Day), injury type, and detail.

### get_transactions
Get recent NBA transactions (trades, signings, waivers).
- `limit` (int, optional): Max transactions to return. Defaults to 50.

Returns `transactions[]` with date, team, and description.

### get_futures
Get NBA futures/odds markets (Championship winner, MVP, etc.).
- `limit` (int, optional): Max entries per market. Defaults to 10.
- `season_year` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.

Returns `futures[]` with market name and entries (team/player name + odds value). Each market reports one provider: the group with usable entries and the lowest finite numeric priority. Numeric strings are accepted; missing/invalid priorities rank after numeric priorities, and ties use ESPN response order. `provider` is included only when the selected group has a name.

### get_depth_chart
Get depth chart for a specific team.
- `team_id` (str, required): ESPN team ID

Returns `charts[]` with positional depth and player depth order.

### get_team_rankings
Every NBA team ranked by one stat, from the teams' own figures. Current regular season only.
- `stat` (str, required): `points`, `points_allowed`, `point_differential`, `field_goal_pct`, `field_goal_pct_allowed`, `three_point_pct`, `threes_made`, `free_throw_pct`, `rebounds`, `assists`, `turnovers`, `steals`, `blocks`

Returns `stat`, `order` (`highest first` or `lowest first`), `season` (such as `2026-27`), `season_type` and `teams[]` with `rank`, `team` and `value`. Teams that are level share a rank.

### get_team_stats
Get full team statistical profile for a season.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season_year` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `season_type` (int, optional): 1=preseason, 2=regular (default), 3=postseason.

Returns `key_stats` (the main numbers, with a league rank where ESPN's ranks the league) and `categories[]` with detailed stats including value and per-game averages.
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
- `season_year` (int, optional): The year the season ends (`2027` = 2026-27). Defaults to current.
- `season_type` (int, optional): 1=preseason, 2=regular (default), 3=postseason.

Returns `categories[]` with detailed stats including value, rank, and per-game averages.

### get_player_game_log
For a player's latest game, use `season_type="all", sort_by="game_date", descending=True, limit=1`. Omit `fields` for the full stat line; ESPN uses `totalRebounds`, not `rebounds`, here.
Get one player's games in a season via ESPN's athlete gamelog (`site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{id}/gamelog`, one request). Unlike `get_nbastats_game_log`, it takes the ESPN athlete id and does not read stats.nba.com.
- `player_id` (str, required): ESPN athlete ID. Find it with `get_team_roster`.
- `season` (int or str, optional): Prefer the span `"2024-25"`, which means the same season on both game-log tools. A bare year is the year the season ends (`2025` for 2024-25), unlike the `get_nbastats_*` tools. Defaults to current. The response adds `season_label` (`"2024-25"`), and a warning for the current season’s starting year.
- `season_type` (str, optional): `regular` (default), `postseason`, `playin`, `preseason` or `all`. Play-in games are their own type, not regular-season games.
- `sort_by`, `descending`, `limit`, `fields` (optional): Row shaping (`sort_by` then `limit`; `fields` always keeps `game_id`, `game_date`, `team_abbreviation`, `opponent`). Stat keys are addressable directly. With any set, the response adds `total_rows` and `returned_rows`.

Returns `games[]`, oldest first: `game_id`, `game_date`, `team_abbreviation`, `opponent` (abbreviation), `opponent_id`, `opponent_name`, `home_away`, `result` (`W`/`L`), `team_score`, `opponent_score`, `season_type`, `note` (e.g. a playoff round), and `stats` keyed by ESPN's stat names (`points`, `totalRebounds`, `assists`, `minutes`, ...). An unknown `player_id` returns an error. Dyson Daniels (4869342) has 76 regular-season and 2 play-in rows in 2024-25.

### get_live_scoreboard
Get real-time NBA scores from NBA CDN, with ESPN as a fallback. No parameters.

Returns today's games with live status and scores.

### get_live_boxscore
Get a real-time NBA box score from NBA CDN, with ESPN as a fallback.
- `game_id` (str, required): NBA game ID, for example `0022400001`.

Returns game information and the current player box score. If cdn.nba.com fails
(it often answers HTTP 403), the NBA game id is mapped to its ESPN event id
(game date and teams from stats.nba.com, then the ESPN scoreboard for that date)
and the ESPN game summary is returned. If the mapping fails, the error says why
and names the ESPN command to call. `get_live_playbyplay` falls back the same way.

### get_live_playbyplay
Get real-time NBA play-by-play with the most recent plays first.
- `game_id` (str, required): NBA game ID.
- `limit` (int, optional): Maximum plays to return. Defaults to 25.
- `scoring_only` (bool, optional): Return only scoring plays. Defaults to false.

Returns recent play actions for the game.

### get_player_live_stats
Get real-time stats for one player in today's games.
- `player_name` (str, required): Full or partial player name.

Returns the matching player's current box-score line. When NBA.com cannot be read or has no line for the player, the answer is `get_player_status`: a game in progress is `next_game`, a finished one `last_game`.

### get_nbastats_game_log
Get the league game log via the NBA Stats backend (stats.nba.com): one row per team per game, or per player per game.
- `season` (int or str, optional): Prefer the NBA form (`"2024-25"`). A bare year is the season's starting year (`2024`); the current season’s end year also selects the current season. Defaults to current.
- `team` (str, optional): Team abbreviation filter; ESPN spellings (`GS`, `NY`, `NO`, `SA`, `UTAH`, `WSH`) are translated.
- `season_type` (str, optional): `regular` (default), `playoffs`, `preseason`, or `playin`.
- `player_or_team` (str, optional): `team` (default) or `player`. `player` without `player` returns every player's games (about 26,000 rows a season); narrow it with `team` or the shaping params.
- `player` (str, optional): Player name or NBA person id (`"LeBron James"`, `"2544"`). Returns that player's games from `playergamelog`, a request of a few KB. Implies `player_or_team="player"`.
- `sort_by`, `descending`, `limit`, `fields` (optional): Row shaping, see SKILL.md.

Returns `games[]` with NBA.com's lowercased columns: `game_id`, `game_date` (`YYYY-MM-DD`), `matchup` (`"LAL vs. HOU"` at home, `"LAL @ HOU"` away), `wl`, `min`, `pts`, `reb`, `ast`, `fg3m`, `plus_minus`, and the rest of the box line, plus `team_abbreviation` and `team_abbreviation_espn`. Player rows add `player_id`, `opponent` and `home_away` (`home`/`away`, parsed from `matchup`; `null` if it does not parse) (and `player_name`, `team_id`, `team_name`, `fantasy_pts` for league-wide player rows). With `player`, the response adds `player_id` and `player`. The default team log is unchanged.

## Team IDs

| Team | ID | Team | ID |
|------|-----|------|-----|
| Atlanta Hawks | 1 | Memphis Grizzlies | 29 |
| Boston Celtics | 2 | Miami Heat | 14 |
| Brooklyn Nets | 17 | Milwaukee Bucks | 15 |
| Charlotte Hornets | 30 | Minnesota Timberwolves | 16 |
| Chicago Bulls | 4 | New Orleans Pelicans | 3 |
| Cleveland Cavaliers | 5 | New York Knicks | 18 |
| Dallas Mavericks | 6 | Oklahoma City Thunder | 25 |
| Denver Nuggets | 7 | Orlando Magic | 19 |
| Detroit Pistons | 8 | Philadelphia 76ers | 20 |
| Golden State Warriors | 9 | Phoenix Suns | 21 |
| Houston Rockets | 10 | Portland Trail Blazers | 22 |
| Indiana Pacers | 11 | Sacramento Kings | 23 |
| LA Clippers | 12 | San Antonio Spurs | 24 |
| Los Angeles Lakers | 13 | Toronto Raptors | 28 |
| Utah Jazz | 26 | Washington Wizards | 27 |

Use `get_teams` for the complete, authoritative list.
