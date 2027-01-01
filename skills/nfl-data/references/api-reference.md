# NFL Data — API Reference

## Commands

### get_scoreboard
Get live/recent NFL scores.
- `date` (str, optional): Date in YYYY-MM-DD format
- `week` (int, optional): Week number (1-18 regular season, 19-23 postseason). Ignored with `date`.
- `season` (int, optional): Season year for `week` (e.g. 2024). Defaults to current; ignored with `date`.

Returns `events[]` with game info, scores, status, and competitors.

### get_standings
Get NFL standings by conference and division.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.

Returns `groups[]` with AFC/NFC conferences, divisions, and team standings including W-L-T, PCT, PF, PA, `playoff_seed` and `clinch`. From 2020 each team has `in_playoff_position`: whether its seed is one of the seven that qualify. A team outside it can still be in contention.

### get_schedule_strength
Rank remaining regular-season schedules by opponents' combined win percentage, hardest first.
- `conference` (str, optional): AFC or NFC, or a division such as AFC East. Defaults to the whole league.

Returns `hardest`, `easiest` and `teams[]` with games left, home, away and neutral counts, opponents' records and rank. Repeat opponents count each time. Teams with no games left are omitted. A combined record with no games played has no percentage or rank.

Check `complete`, `warnings` and `note` for missing games or an assumed season end. If standings defaulted to last season, the call declines to rank and reports `season` and `defaulted_from`.

### get_teams
Get all 32 NFL teams. No parameters.

Returns `teams[]` with id, name, abbreviation, logo, location, `conference` (e.g. `"AFC"`) and `division` (e.g. `"AFC East"`).

### get_team_roster
Get full roster for a team.
- `team_id` (str, required): ESPN team ID (e.g., "12" for Chiefs)

Returns `athletes[]` with name, position, jersey number, height, weight, experience.

### get_team_schedule
Get schedule for a specific team.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.

Returns `events[]` with opponent, date, score (if played), and venue, plus a
`coverage` block. Coverage is `unknown` even when both regular- and
postseason requests succeed; a failed postseason request is `partial`. `other_team_games` has what a team of the same name in another league plays today or played yesterday, if anything: the Panthers and Jets (NHL) and the Cardinals and Giants (MLB).

### get_game_summary
Get detailed box score and scoring plays.
- `event_id` (str, required): ESPN event ID

Returns `game_info`, `competitors`, `player_points`, `boxscore` (passing/rushing/receiving stats), `scoring_plays`, and `leaders`.

`player_points` lists every player's points, worked out from the scoring plays (a touchdown is for the player who scores it, not the passer), `most` names the top scorer or every player tied for it, and `most_by_team` does so for each team. When the plays do not add up to the score, `players` is empty and `note` says so.

### get_leaders
Get NFL statistical leaders (passing, rushing, receiving).
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.

Returns `categories[]` with leader rankings per stat category.

### get_news
Get NFL news articles.
- `team_id` (str, optional): Filter by team
- `limit` (int, optional): Articles to ask ESPN for, up to 50. Its default is 6, often only the last day or two

Returns `articles[]` with headline, description, published date, and link, plus `count` and `total_articles`.

With `team_id`, articles are matched on ESPN's own team tags (`categories[]` of type `team`), not on the headline text — a league-wide story that covers the team is included, and a story that merely names it is not. `total_articles` is the unfiltered count. A malformed or unserved response is an error, distinct from a genuine empty feed (`count: 0`).

### get_game_summary odds
`get_game_summary` now returns an `odds` block (home/away American moneyline, `provider`, `line` = close/current/open, `captured_at: null` — ESPN publishes no capture time) and `game_info.start_time`. Both sides always come from one bookmaker; `odds` is `null` when no provider published a complete pair.

### get_play_by_play
Get full play-by-play data for a game.
- `event_id` (str, required): ESPN event ID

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
- `last_minutes` (int, optional): The last minutes of the game so far, or of `period`

Returns `game`, `part`, `score_before`, `score_after` and `plays[]`. A part with more than 60 plays gives its scoring plays only, and `plays_shown` says so.

### get_win_probability
Get win probability chart data for a game.
- `event_id` (str, required): ESPN event ID

Returns timestamped home/away win probability percentages throughout the game.

### get_schedule
Get one NFL season week, or ESPN's current window when no arguments are given.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `week` (int, optional): Week number (1-18 regular season, 19-23 postseason)

`season` without `week` is refused because ESPN's scoreboard does not return a
complete season. Returns `events[]` plus `coverage` with the requested scope,
returned count, observed seasons/weeks, warnings, and completeness
(`unknown` or `partial`, never `complete`). An empty week is not proof of a bye.

### get_injuries
Get current NFL injury reports across all teams. No parameters.

Returns `teams[]` with per-team injury lists including player name, position,
status (Out/Doubtful/Questionable/Day-To-Day), injury type, and detail. Each
record has `athlete_id`, `id_namespace`, and `identity_status`
(`provider-native` or `unresolved`); top-level `identity_summary` accounts for
all records. An unmatched or absent report does not establish that a player is
healthy.

### get_transactions
Get recent NFL transactions (trades, signings, waivers).
- `limit` (int, optional): Max transactions to return. Defaults to 50.

Returns `transactions[]` with date, team, and description.

### get_futures
Get NFL futures/odds markets (Super Bowl winner, MVP, etc.).
- `limit` (int, optional): Max entries per market. Defaults to 10.
- `season_year` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.

Returns `futures[]` with market name and entries (team/player name + odds value). Each market reports one provider: the group with usable entries and the lowest finite numeric priority. Numeric strings are accepted; missing/invalid priorities rank after numeric priorities, and ties use ESPN response order. `provider` is included only when the selected group has a name.

### get_depth_chart
Get depth chart for a specific team.
- `team_id` (str, required): ESPN team ID

Returns `charts[]` with offense/defense/special teams positions and player depth order.

### get_team_rankings
Every NFL team ranked by one stat, from the teams' own figures. Current regular season only.
- `stat` (str, required): `points`, `points_allowed`, `yards`, `yards_allowed`, `passing`, `passing_allowed`, `rushing`, `rushing_allowed`, `third_down`, `third_down_allowed`, `sacks`, `sacks_allowed`, `takeaways`, `giveaways`, `turnover_differential`

Returns `stat`, `order` (`highest first` or `lowest first`), `season` (such as `2026-27`), `season_type` and `teams[]` with `rank`, `team` and `value`. Teams that are level share a rank.

### get_team_stats
Get full team statistical profile for a season.
- `team_id` (str, required): ESPN team ID, abbreviation or name
- `season_year` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `season_type` (int, optional): 1=preseason, 2=regular (default), 3=postseason.

Returns `top_scorers` (the points each player scored himself for this team, from nflverse), `key_stats` (the main numbers, with a league rank where ESPN's ranks the league) and `categories[]` (Passing, Rushing, Receiving, etc.) with detailed stats including value, rank, and per-game averages.
`season_leaders` has the top three in passing, rushing and receiving yards, each with
their season total and games. Players level with the third are listed too. Points are in `top_scorers`.

### get_player_status
Find one player's current team, latest game, next game and injury listing in one call. Use it first for "is he playing tonight?", "how did he do?" or "what team is he on?": players change teams, so never assume the team.
- `player_name` (str, required): Full or partial name.
- `timezone` (str, optional): IANA zone for `day` and `local_start`. Defaults to `America/New_York`.

Returns `player` (`player_id` is ESPN's athlete id), `team`, `last_game` (the team's latest finished game; `played` says whether the player has a stat line from it, and `stats` is that line), `last_played` (the player's own latest game, when it is another one), `next_game` (once it has started it has `played` and `stats` too, with the numbers so far), `injury` (from the player's own page, or null), `season_stats` (ESPN's short line for `season`: `regular_season`, `career` and, when it has them, `postseason` and `last_5_games`; or null), `other_players` (other matches for the name) and `summary` in words. A source that could not be read is named in `unavailable`. No listed injury does not confirm that a player will play.
A team's name, code or nickname gets that team's injury listing (`player` null, `team`, `injuries`) when no player found has every word asked as a word of their own name, so "Kings" is Sacramento's listing while "Washington" or "KC" stays a player's; a name that several teams share is an error that names them.

### get_player_stats
Get full player statistical profile for a season.
- `player_id` (str, required): ESPN athlete ID
- `season_year` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `season_type` (int, optional): 1=preseason, 2=regular (default), 3=postseason.

Returns `categories[]` with detailed stats including value, rank, and per-game averages.

### get_player_game_log
Get one player's games in a season via ESPN's athlete gamelog (`site.web.api.espn.com/apis/common/v3/sports/football/nfl/athletes/{id}/gamelog`, one request).
- `player_id` (str, required): ESPN athlete ID. Find it with `get_team_roster`.
- `season` (int, optional): Season year (`2024` for the 2024 season and its playoffs). Defaults to current.
- `season_type` (str, optional): `regular` (default), `postseason`, `preseason` or `all`.
- `sort_by`, `descending`, `limit`, `fields` (optional): Row shaping (`sort_by` then `limit`; `fields` always keeps `game_id`, `game_date`, `team_abbreviation`, `opponent`). Stat keys are addressable directly. With any set, the response adds `total_rows` and `returned_rows`.

Returns `games[]`, oldest first: `game_id`, `game_date`, `team_abbreviation`, `opponent`, `opponent_id`, `opponent_name`, `home_away`, `result`, `team_score`, `opponent_score`, `season_type`, `note` (e.g. `Super Bowl LIX`), and `stats` keyed by ESPN's stat names (`passingYards`, `rushingYards`, `receivingYards`, ...), which differ by position. Patrick Mahomes (3139477) has 16 regular-season and 3 playoff rows in 2024.

### get_nflverse_schedule
Get schedules/results through the nflverse backend.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `week` (int, optional): NFL week filter
- `sort_by` (str, optional): Column to sort by, e.g. `total`. Numeric-aware; missing values last
- `descending` (bool, optional): Sort direction with `sort_by`; default `true`
- `limit` (int, optional): Max rows to return, applied after `sort_by`
- `fields` (str, optional): Comma-separated columns to keep; always keeps `game_id`, `week`, `away_team`, `home_team`

Returns `events[]` with `game_id`, teams, scores, date/time, line fields, and location.

Cross-provider identifiers on each event:
- `espn_event_id` — the ESPN event ID for the same game. Pass it as `event_id` to `get_game_summary`, `get_play_by_play`, or `get_win_probability`.
- `pfr_game_id`, `gsis_game_id` — Pro-Football-Reference and GSIS identifiers.

Score vs. market fields: `total` is the combined points actually scored; `total_line` is the betting over/under. `result` is the home margin, `spread_line` the closing spread.

### get_nflverse_weekly_rosters
Get weekly roster snapshots through the nflverse backend.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `week` (int, optional): NFL week filter
- `team` (str, optional): Team abbreviation filter (e.g. `KC`)
- `sort_by` (str, optional): Column to sort by, e.g. `weight`. Numeric-aware; missing values last
- `descending` (bool, optional): Sort direction with `sort_by`; default `true`
- `limit` (int, optional): Max rows to return, applied after `sort_by`
- `fields` (str, optional): Comma-separated columns to keep; always keeps `player_id`, `player_name`, `team`, `position`

Returns `players[]` with normalized roster fields: team, player_id, player_name, position, jersey_number, status, college, and experience fields when available.

### get_nflverse_player_stats
Get normalized nflverse player stat rows. **Returns regular-season totals by default.**
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `player_id` (str, optional): nflverse/GSIS player identifier
- `team` (str, optional): Team abbreviation filter
- `position` (str, optional): Position filter
- `week` (int, optional): NFL week filter. Implies per-game rows.
- `summary_level` (str, optional): `reg` (default), `post`, `reg+post`, or `week`
- `sort_by` (str, optional): Column to sort by, e.g. `passing_yards`. Numeric-aware; missing values last
- `descending` (bool, optional): Sort direction with `sort_by`; default `true`
- `limit` (int, optional): Max rows to return, applied after `sort_by`
- `fields` (str, optional): Comma-separated columns to keep; always keeps `player_id`, `player_name`, `position`, `team`, `week`

Returns `players[]`, each with identity fields (`player_id`, `player_name`, `position`, `team`) plus a `stats` object containing backend columns (completions, passing_yards, passing_tds, rushing_yards, etc.). Season aggregates include `games`; only `summary_level="week"` rows carry `week`, `game_id`, and `opponent_team`. `points_scored` is what the player scored himself: a touchdown pass is the catcher's. A season row has all of a player's games, under his last team: for a team's top scorers use `get_team_stats`.

### get_nflverse_team_stats
Get normalized nflverse team stat rows. **Returns regular-season totals by default.**
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `team` (str, optional): Team abbreviation filter
- `week` (int, optional): NFL week filter. Implies per-game rows.
- `summary_level` (str, optional): `reg` (default), `post`, `reg+post`, or `week`
- `sort_by` (str, optional): Column to sort by, e.g. `passing_yards`. Numeric-aware; missing values last
- `descending` (bool, optional): Sort direction with `sort_by`; default `true`
- `limit` (int, optional): Max rows to return, applied after `sort_by`
- `fields` (str, optional): Comma-separated columns to keep; always keeps `team`, `season`, `week`, `game_id`

Returns `teams[]`, each with team/season context plus a `stats` object containing backend columns. Requires the `nflreadpy` backend (Python 3.10+); on `nfl_data_py` this returns an explanatory error, because that backend has no team-stat table.

### get_nflverse_play_by_play
Get normalized nflverse play-by-play rows.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `week` (int, optional): Week filter
- `team` (str, optional): Team abbreviation filter
- `game_id` (str, optional): nflverse game identifier
- `limit` (int, optional): Max rows to return, applied after `sort_by`
- `sort_by` (str, optional): Column to sort by, e.g. `epa`. Numeric-aware; missing values last
- `descending` (bool, optional): Sort direction with `sort_by`; default `true`
- `fields` (str, optional): Comma-separated columns to keep; always keeps `play_id`, `game_id`

Returns `plays[]` with game/play identifiers, quarter/clock, teams, down/distance, description, EPA, WP/WPA, and score state.

Notes:
- `sort_by`/`limit`/`fields` apply after the fetch. When any is set the response adds `total_rows` (before `limit`) and `returned_rows`; an unknown column returns an error listing the valid ones. Stat columns inside `stats` are addressable by name.
- The nflverse backend requires the `[nfl]` optional extra: `pip install sports-skills[nfl]`. On Python 3.10+ this installs `nflreadpy` (preferred); on Python 3.9 it installs `nfl_data_py`, which cannot serve `get_nflverse_team_stats`.
- These commands keep `nfl-data` as the user-facing skill while exposing table-style datasets under the same module.
- The ESPN-backed commands (e.g. `get_scoreboard`, `get_standings`) work with zero extra dependencies. The nflverse commands provide deeper historical/analytical data (seasonal aggregates, EPA, win probability per play) but require the optional install.
- Parquet support (`pyarrow` or `fastparquet`) is needed for most nflverse data beyond schedules.
- Team abbreviations: the `team` filters accept ESPN spellings (`LAR`, `WSH`) and translate them to nflverse's (`LA`, `WAS`). A `team` filter that matches nothing returns a `warnings[]` entry rather than a silently empty list.
- Player IDs are not portable between the two backends: ESPN athlete IDs and nflverse GSIS IDs (`00-0033873`) are unrelated and there is no crosswalk. Match on name plus team.

### get_nflverse_nextgen_stats
Get NFL Next Gen Stats (player tracking metrics) from nflverse. Seasons 2016 onward.
- `stat_type` (str, required): `passing`, `rushing` or `receiving`
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `week` (int, optional): One week. Without it, each player's regular-season totals
- `min_attempts` (int, optional): Minimum attempts (passing), rush attempts (rushing) or targets (receiving)
- `sort_by`, `descending`, `limit`, `fields`: as on the other nflverse commands

Returns `players[]` with a `stats` object. Passing has `completion_percentage_above_expectation`, `avg_intended_air_yards`, `avg_time_to_throw`, `aggressiveness`; rushing has `rush_yards_over_expected`, `rush_yards_over_expected_per_att`, `efficiency`; receiving has `avg_separation`, `avg_cushion`, `avg_yac_above_expectation`. Team abbreviations are the source's (`LAR`, not nflverse's `LA`).

### get_nflverse_snap_counts
Get offense, defense and special-teams snap counts from nflverse.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `week` (int, optional): One week; returns per-game rows
- `team` (str, optional): Team abbreviation filter
- `position` (str, optional): Position as the source lists it (e.g. `QB`, `WR`, `T`, `LB`)
- `summary_level` (str, optional): `reg` (default), `post`, `reg+post`, or `week` for per-game rows
- `sort_by`, `descending`, `limit`, `fields`: as on the other nflverse commands

Returns `players[]`. The season aggregate has `games`, `offense_snaps`, `defense_snaps`, `st_snaps`, the team's snaps in the games the player appeared in (`team_offense_snaps`, ...) and his share of them (`offense_pct`, ..., 0-1). Players are keyed by `pfr_player_id` (Pro Football Reference), not the GSIS id the other nflverse commands use.

### get_nflverse_pass_rate_over_expected
Get each team's pass rate over expected for a regular season, from nflverse play-by-play.
- `season` (int, optional): The year the season starts (`2026` has its games of January 2027). Defaults to current.
- `through_week` (int, optional): Count plays through this week only
- `sort_by`, `descending`, `limit`, `fields`: as on the other nflverse commands; sorted by `pass_rate_over_expected` by default

Returns `teams[]` with `plays`, `pass_rate`, `expected_pass_rate` and `pass_rate_over_expected`, all in percentage points. Plays are those the nflverse model gives an expected pass probability.

### get_fantasy_projections
Get this week's fantasy football players by ESPN projected points (PPR), for start/sit, flex and waiver questions, or the injured ones. Public ESPN fantasy API, no key.
- `players` (str, optional): Names to compare, separated by commas. The other options are then not used
- `position` (str, optional): `QB`, `RB`, `WR`, `TE`, `K`, `DST` or `FLEX` (running backs, receivers and tight ends)
- `max_rostered` (int, optional): Only players rostered in at most this percent of ESPN leagues, 1-100. Without a `position`, up to 3 for each
- `injured` (bool, optional): Players questionable, doubtful or out. Those not expected to play (out, doubtful, or projected for 0 points or none) come first, the most rostered on top. `true`/`false`, `1`/`0` or `yes`/`no`; any other value is refused
- `limit` (int, optional): Players to return, 1-100. Default 10

Returns `season`, `week`, `scoring` and `players[]` with `name`, `position`, `team`, `game` ("vs ..." at home, "at ..." away, "bye week" when ESPN lists the team on a bye and the week's schedule accounts for every team, or "could not be read"), `start_time`, `game_status` (once the game has started), `projected_points`, `season_average`, `rostered_percent` and `injury_status` (when not active). `not_found` lists names that are not among ESPN's 500 most rostered players; `ambiguous` lists names that several players share. Players are ranked on ESPN's unrounded numbers, a player without a projection last; numbers are rounded to one decimal only where shown. Outside the regular season, or when an ESPN fantasy reply could not be read, it returns an error.

### get_fantasy_trending
Get NFL players trending in Sleeper fantasy adds or drops. Public Sleeper API, no key.
- `trend_type` (str, optional): `add` (default) or `drop`
- `lookback_hours` (int, optional): Lookback window in whole hours, 1-168. Default 24
- `limit` (int, optional): Players to return, 1-100. Default 10

Booleans, floats (even `24.0`) and out-of-range values return an error before any request is made. Digit strings (`"48"`) are accepted.

Upstream:
- `GET https://api.sleeper.app/v1/players/nfl/trending/{add|drop}?lookback_hours=<h>&limit=<n>` — rows of `{player_id, count}`
- `GET https://api.sleeper.app/v1/players/nfl` — the player catalog used to resolve names, keyed by Sleeper player ID

Returns:
```json
{
  "provider": "sleeper",
  "sport": "nfl",
  "trend_type": "add",
  "lookback_hours": 24,
  "limit": 10,
  "players": [
    {
      "rank": 1,
      "sleeper_player_id": "90001",
      "name": "Example Player",
      "name_resolved": true,
      "team": "KC",
      "position": "RB",
      "count": 12345
    }
  ],
  "count": 1,
  "unresolved_count": 0,
  "catalog_status": "loaded",
  "source": {
    "trending_url": "https://api.sleeper.app/v1/players/nfl/trending/add?lookback_hours=24&limit=10",
    "trending_fetched_at": "2026-10-05T12:00:00Z",
    "players_url": "https://api.sleeper.app/v1/players/nfl",
    "players_fetched_at": "2026-10-05T08:00:00Z"
  },
  "note": "count is the add/drop tally Sleeper's trending API reports ..."
}
```

Notes:
- `count` (per player) is the add/drop tally Sleeper's trending API reports for the window, passed through as given — popularity among Sleeper users, not a projection, ranking, or betting edge. Top-level `count` is the number of rows.
- `sleeper_player_id` is Sleeper's ID; keep it as the identifier. No ESPN or nflverse ID is attached, none should be inferred, and a name or team match against another provider is not a confirmed identity.
- `name_resolved: false` means the catalog had no name for that ID; it is listed in `warnings[]`. `team` and `position` are resolved independently, so they can still be set when `name` is null; all three are null when the ID is missing from the catalog. Free agents have `team: null`.
- `catalog_status`: `loaded`, `unavailable` (catalog fetch failed or changed shape; every row is unresolved and `warnings[]` gives the reason), or `not_needed` (no trending rows).
- Caching: trending results are cached in memory for 5 minutes, per process only (each CLI call re-fetches them). The player catalog, trimmed to IDs, names, teams and positions, is cached in memory and on disk at `$XDG_CACHE_HOME/sports-skills/sleeper/players-nfl.json` (default `~/.cache/sports-skills/sleeper/`), so separate processes share it until 24 hours after it was fetched (Sleeper asks for at most one catalog fetch a day). Expired, future-dated, corrupt or unreadable cache files are ignored and the catalog is fetched again. Disk writes are best effort: a write failure does not fail the call, and the next process simply re-fetches. The `*_fetched_at` timestamps are when the data was fetched, so they stay the same on a cache hit. With `SPORTS_SKILLS_REPLAY` set, the memory and disk caches are neither read nor written, so every request is recorded or replayed, and a warning notes that `fetched_at` is the replay time.
- Errors: HTTP failures (including 429 after retries), invalid JSON, or a trending payload that is not a list of `{player_id, count}` objects return `status: false` with a message naming the problem — never an empty success.

## Team IDs

| Team | ID | Team | ID |
|------|-----|------|-----|
| Cardinals | 22 | Rams | 14 |
| Falcons | 1 | Ravens | 33 |
| Bills | 2 | Bears | 3 |
| Panthers | 29 | Bengals | 4 |
| Cowboys | 6 | Browns | 5 |
| Broncos | 7 | Lions | 8 |
| Packers | 9 | Texans | 34 |
| Colts | 11 | Jaguars | 30 |
| Chiefs | 12 | Raiders | 13 |
| Chargers | 24 | Dolphins | 15 |
| Vikings | 16 | Patriots | 17 |
| Saints | 18 | Giants | 19 |
| Jets | 20 | Eagles | 21 |
| Steelers | 23 | 49ers | 25 |
| Seahawks | 26 | Buccaneers | 27 |
| Titans | 10 | Commanders | 28 |

Use `get_teams` for the complete, authoritative list.

## Week Numbers

Regular season: weeks 1-18. Postseason unified numbering: Wild Card=19, Divisional=20, Conference Championship=21, Pro Bowl=22, Super Bowl=23. The connector translates these to ESPN's internal `seasontype=3` automatically.
