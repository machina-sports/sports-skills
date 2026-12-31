# College Football (CFB) — API Reference

## Commands

### get_scoreboard
Get live/recent college football scores.
- `date` (str, optional): Date in YYYY-MM-DD format. Defaults to today.
- `week` (int, optional): CFB week number. Ignored with `date`.
- `group` (int, optional): Conference group ID to filter.
- `limit` (int, optional): Max events to return.

Returns `events[]` with game info, scores, competitor names, and ranked status.

### get_standings
Get college football standings by conference.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `group` (int, optional): Conference ID to filter.

Returns conference standings with W-L records.

### get_teams
Get all FBS college football teams (750+ teams). No parameters.

Returns `teams[]` with id, name, abbreviation, logo, and location.

### get_team_roster
Get full roster for a college football team.
- `team_id` (str, required): ESPN team ID.

Returns `athletes[]` with name, position, jersey number, height, weight.

### get_team_schedule
Get schedule for a specific college football team.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `season_type` (str, optional): `regular`, `postseason` (alias `playoffs`), `preseason`, or `all` (regular + postseason). Omitted, ESPN returns the regular season, or during the bowls the bowl and CFP games alone; `all` has both.

Returns `events[]` with opponent, date, score (if played), and venue. `last_game` and `next_game` are the season's, bowls included, also when `events` has the regular season only. `other_team_games` has what the school's basketball team plays today or played yesterday, if anything.

### get_game_summary
Get detailed game summary with box score, scoring plays, and leaders.
- `event_id` (str, required): ESPN event ID.

Returns `game_info`, `competitors`, `player_points`, `boxscore`, `scoring_plays`, and `leaders`.

`player_points` lists every player's points, worked out from the scoring plays (a touchdown is for the player who scores it, not the passer), `most` names the top scorer or every player tied for it, and `most_by_team` does so for each team. When the plays do not add up to the score, `players` is empty and `note` says so.

### get_rankings
Get college football rankings — AP Top 25, Coaches Poll, CFP rankings.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `week` (int, optional): Week number for historical rankings.

Returns `polls[]` with poll name and `teams[]` containing rank, previous rank, record, points, and first-place votes.

### get_news
Get college football news articles.
- `team_id` (str, optional): ESPN team ID to filter news by team.
- `limit` (int, optional): Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two

Returns `articles[]` with headline, description, published date, and link.

### get_play_by_play
Get full play-by-play data for a game.
- `event_id` (str, required): ESPN event ID.

Returns `drives[]` with play-by-play detail including down, distance, yard line, play description, and scoring plays.
During a game the drive being played is included and flagged `is_current: true`; `current_drive_id` names it.
Drives and plays are merged by ESPN ID, so a drive ESPN repeats in `previous` and `current` appears once,
with the most recently modified copy of each play.

Each play adds `sequence_number`, `is_penalty`, and `start` / `end` situations (`down`, `distance`, `yard_line`,
`yards_to_endzone`, `down_distance_text`, `possession_text`, `team_id`; `null` when ESPN sends none).
`wallclock` is when ESPN says the play happened and `modified` when ESPN last revised it. The response's
`retrieved_at` is when sports-skills received the summary, and `game_state` is ESPN's `pre` / `in` / `post`.
A game in progress is cached for 10 seconds, a finished one for 5 minutes.

### get_game_part
Get one part of a game: a quarter, the last minutes, or the last minutes of a quarter. Give `period`, `last_minutes` or both.
- `team_id` (str, optional): ESPN team ID, abbreviation or name, for the team's latest started game
- `event_id` (str, optional): ESPN event ID, for any other game. One of `team_id` and `event_id` is required.
- `period` (int, optional): Which quarter. `5` is the 1st overtime.
- `last_minutes` (int, optional): The last minutes of the game so far, or of `period`. Overtime has no game clock, so it is refused there: pass `period` alone.

Returns `game`, `part`, `score_before`, `score_after` and `plays[]`. A part with more than 60 plays gives its scoring plays only, and `plays_shown` says so.

### get_win_probability
Get the win probability timeline for a college football game.
- `event_id` (str, required): ESPN event ID.

Returns `timeline[]` and `count`. Each timeline entry contains the ESPN `play_id`, `home_win_pct`, and `tie_pct`; percentages are on a 0–100 scale and rounded to one decimal place.

```json
{
  "timeline": [
    {
      "play_id": "4018644942",
      "home_win_pct": 59.0,
      "tie_pct": 0.0
    }
  ],
  "count": 1
}
```

If ESPN returns no summary for the event, the command returns an error with `No data found for event <event_id>`. If the summary has no win probability entries, it returns an error with `No win probability data available for this game` rather than an empty timeline.

### get_schedule
Get college football schedule by week.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `week` (int, optional): Regular-season week number.
- `group` (int, optional): Conference group ID to filter.
- `season_type` (str, optional): `postseason` for every bowl and playoff game, `playoff` for the College Football Playoff only. No week needed.

Returns `events[]` for the specified week/season. `event_note` names a game's bowl and playoff round. A week without games is an error that names the postseason options.

### get_injuries
Get current college football injury reports across all teams. No parameters.

Returns `teams[]` with per-team injury lists including player name, position, status, injury type, and detail.

### get_futures
Get college football futures/odds markets (National Championship, Heisman, etc.).
- `limit` (int, optional): Max entries per market. Defaults to 10.
- `season_year` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.

Returns `futures[]` with market name and entries (team/player name + odds value). Each market reports one provider: the group with usable entries and the lowest finite numeric priority. Numeric strings are accepted; missing/invalid priorities rank after numeric priorities, and ties use ESPN response order. `provider` is included only when the selected group has a name.

### get_team_stats
Get full team statistical profile for a season.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season_year` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `season_type` (int, optional): 2=regular (default), 3=postseason.

Returns `key_stats` (the main numbers, with a league rank where ESPN's ranks the league) and `categories[]` with detailed stats including value, rank, and per-game averages.
`season_leaders` has the top three in points scored, passing, rushing and receiving yards, each with
their season total and games. Players level with the third are listed too.
A college season is always the whole one, bowls included.

### get_player_stats
Get full player statistical profile for a season.
- `player_id` (str, required): ESPN athlete ID.
- `season_year` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `season_type` (int, optional): 2=regular (default), 3=postseason.

Returns `categories[]` with detailed stats including value, rank, and per-game averages.

### get_player_game_log
Get one player's games in a season via ESPN's athlete gamelog (`site.web.api.espn.com/apis/common/v3/sports/.../athletes/{id}/gamelog`, one request).
- `player_id` (str, required): ESPN athlete ID. Find it with `get_team_roster`.
- `season` (int, optional): Season year (e.g. `2025`). Defaults to current.
- `season_type` (str, optional): `regular` (default), `postseason`, `preseason` or `all`.
- `sort_by`, `descending`, `limit`, `fields` (optional): Row shaping (`sort_by` then `limit`; `fields` always keeps `game_id`, `game_date`, `team_abbreviation`, `opponent`). Stat keys are addressable directly. With any set, the response adds `total_rows` and `returned_rows`.

Returns `games[]`, oldest first: `game_id`, `game_date`, `team_abbreviation`, `opponent` (abbreviation), `opponent_id`, `opponent_name`, `home_away`, `result` (`W`/`L`), `team_score`, `opponent_score`, `season_type`, `note` (e.g. a bowl or tournament round), and `stats` keyed by ESPN's stat names (a quarterback's `passingYards`, `passingTouchdowns`, `rushingYards`, ...). The stat columns are the ones ESPN keeps for that player, so they differ by position. An unknown `player_id` returns an error. C.J. Stroud (4432577) has 12 regular-season rows and 1 postseason row in 2022.

## Conference IDs (group parameter)

| Conference | Group ID | Conference | Group ID |
|-----------|----------|-----------|----------|
| ACC | 1 | Big 12 | 4 |
| SEC | 8 | Big Ten | 5 |
| Pac-12 | 9 | American | 151 |
| Mountain West | 17 | Sun Belt | 37 |
| MAC | 15 | Conference USA | 12 |
| FBS Independents | 18 | | |

**Note:** Conference IDs may change across seasons. Use `get_standings` without a group to see all conferences and their current structure.

## Common Team IDs

| Team | ID | Team | ID |
|------|-----|------|-----|
| Alabama | 333 | Ohio State | 194 |
| Georgia | 61 | Michigan | 130 |
| Texas | 251 | USC | 30 |
| Oregon | 2483 | Penn State | 213 |
| Clemson | 228 | LSU | 99 |
| Florida State | 52 | Oklahoma | 201 |
| Notre Dame | 87 | Tennessee | 2633 |
| Florida | 57 | Auburn | 2 |

Use `get_teams` for all 750+ FBS team IDs.

## Season Structure

- **Regular Season**: Late August – early December (Weeks 1–15)
- **Conference Championships**: Early December
- **Bowl Season**: Mid-December – early January
- **College Football Playoff**: December – January
