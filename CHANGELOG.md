## [0.45.48]

0.45.10 to 0.45.47 were tagged but not published. Their changes, listed below, are first published in 0.45.48.

### Added
- **US leagues: `get_news` takes `limit`,** up to 50 articles, in nfl, nba, mlb, nhl, wnba, cfb and cbb. Without it ESPN gives 6, which for a busy team covers a day or two.

### Fixed
- **markets: a finished game gets its own market** when two games share a team or a city. `resolve_game_market` took any Kalshi listing with both team codes, on any day, so Memphis at the Clippers could show the prices of Memphis at the Lakers the day after.
- **markets: `explain_price_move` and `get_game_preview` read the team from the league's team list.** "Ohio State" no longer finds Oklahoma State, and a name that fits several teams that play, such as "New York", is asked back.

## [0.45.47]

0.45.10 to 0.45.46 were tagged but not published. Their changes, listed below, are first published in 0.45.47.

### Fixed
- **markets: a finished game's Kalshi market is found in one read,** among the markets that closed around the game. Reading the league's whole settled list was refused by Kalshi (429) when several callers did it at once, so `explain_price_move` and `resolve_game_market` had no market to show.

## [0.45.46]

0.45.10 to 0.45.45 were tagged but not published. Their changes, listed below, are first published in 0.45.46.

### Added
- **markets: `get_game_preview` previews one game in one call:** both teams' records, season averages, last games, leaders and full injury report, their earlier meetings, the winner market on each venue, and the main spread and total.

### Changed
- **markets: `explain_price_move` finds a US evening game by its day in Europe,** when the team has no game on the date asked.

## [0.45.45]

0.45.10 to 0.45.44 were tagged but not published. Their changes, listed below, are first published in 0.45.45.

### Added
- **markets: `explain_price_move` says why a team's chance to win moved:** each swing of its price, with the score and the plays during it. One call finds the game, its market, the minute prices and the play-by-play.
- **polymarket: `get_price_history` takes `as_of`** for the last price at or before a time.

### Fixed
- **polymarket: price history works again.** The old address was retired (410); prices now come from the Data API v2. This also restores `markets get_price_history` and `get_market_price --at_time` for Polymarket.
- **markets: `get_plays_near_timestamp` finds football plays,** which are listed by drive.
- **markets: a finished LA Clippers home game has its market again.** `resolve_game_market` looked for "LA", which Kalshi writes out.

## [0.45.44]

0.45.10 to 0.45.43 were tagged but not published. Their changes, listed below, are first published in 0.45.44.

### Added
- **Injury reports say when each entry was last updated** (`reported_at`).
- **images: a player lookup gives `birth_year`** and lists other people of the same name, so a photo of a namesake can be told apart.

### Changed
- **markets: `get_game_lines` says why a team has no open line:** its game is over, is being played, is postponed, or is on another day. It gives the result, or the next game with its lines or winner prices.

## [0.45.43]

0.45.10 to 0.45.42 were tagged but not published. Their changes, listed below, are first published in 0.45.43.

### Changed
- **markets: the day's board reads only each sport's game-winner list** and reads the leagues side by side, so it answers in about a second instead of several.
- **markets: `get_game_lines` says where a game's winner price is** when its spread and total are not open yet.

## [0.45.42]

0.45.10 to 0.45.41 were tagged but not published. Their changes, listed below, are first published in 0.45.42.

### Added
- **nhl: `get_nhlstats_shot_attempts` gives one team's Corsi and Fenwick,** counted from the NHL's play-by-play over its latest games.

## [0.45.41]

0.45.10 to 0.45.40 were tagged but not published. Their changes, listed below, are first published in 0.45.41.

### Added
- **nhl: `get_team_rankings` ranks teams by `shots`, `shots_allowed` and `shot_share`** (shots on goal in all situations, not shot attempts).

### Fixed
- **nhl: `get_nhlstats_skater_report` and `get_nhlstats_team_report` say that the NHL stats site refuses them,** and name the lookups that still answer.
- **cricket: `get_player_stats` says that a whole career needs no season.**

## [0.45.40]

0.45.10 to 0.45.39 were tagged but not published. Their changes, listed below, are first published in 0.45.40.

### Fixed
- **Teams, in every league: each lookup that takes a team finds it by its full name, nickname, city or abbreviation.** Rosters, depth charts, scoring, ratings and official statistics read names their own way or not at all. A name that several teams share is answered with the teams it can mean.
- **Players: a spelling that is not the listed one is searched again by surname** ("JaMarr Chase", "Vlad Guerrero"), and `mma.get_fighter_bouts` names the fighters a surname can mean.
- **cricket: `find_player` and `get_player_stats` take full names** ("Virat Kohli"), where the source writes initials.
- **football: `get_team_profile`, `get_head_to_head`, `get_team_strength` and `get_match_forecast` no longer take the first club a search returns.**

## [0.45.39]

0.45.10 to 0.45.38 were tagged but not published. Their changes, listed below, are first published in 0.45.39.

### Fixed
- **nfl, nba, wnba, nhl, mlb, cfb, cbb: `get_news` finds a team by its name or abbreviation,** as `get_team_schedule` does. A name got HTTP 400, and an abbreviation an empty list that reads as no news.

## [0.45.38]

0.45.10 to 0.45.37 were tagged but not published. Their changes, listed below, are first published in 0.45.38.

### Added
- **mma: `get_rankings`** gives the champion and the 15 contenders of every UFC division with their records, and the men's and women's pound-for-pound lists. `weight_class` takes one division, `system` the media panel's lists or the Meta rankings. Source: Wikipedia.

## [0.45.37]

0.45.10 to 0.45.36 were tagged but not published. Their changes, listed below, are first published in 0.45.37.

### Fixed
- **tennis: `get_season_results` counts the ATP and WTA Finals** in its default level, and has them as a level of their own, `finals`. The men's Canadian Open, listed under its sponsor's name, has its level and surface.

## [0.45.36]

0.45.10 to 0.45.35 were tagged but not published. Their changes, listed below, are first published in 0.45.36.

### Changed
- **mma: `get_fighter_bouts` reads a career's bouts several at a time.** A fighter with 38 bouts took 38 seconds, now about 8.
- **nba, wnba, nfl, nhl, mlb: `get_player_status` answers a team's name** with that team's injury listing, `player: null` and a summary that says so. It was an error.

## [0.45.35]

0.45.10 to 0.45.34 were tagged but not published. Their changes, listed below, are first published in 0.45.35.

### Added
- **wnba, nhl, mlb, nfl, cfb, cbb: `get_team_stats` has `season_leaders`,** as it does for the NBA since 0.45.34: the players who lead the team over the season, each with total and games.
- **football: `get_head_to_head` has a `note`** that names the league and the seasons it counts, and those that could not be read. It is not the all-time record.

### Changed
- **nba, wnba, nhl, mlb, nfl, cfb, cbb: a league's schedule or scoreboard of a day gives up after twelve seconds** when ESPN hangs. It could take 65.

### Fixed
- **f1: a driver comparison counts each driver's whole season.** Points, wins and podiums covered only the races both drove: 340 points for a driver who had 356.
- **nhl: `get_scoreboard` names every player level with the day's best** in points and assists. ESPN has one player a team.
- **cfb, nfl: a numbered week is the regular season's,** also during the bowls and the playoffs. Week 1 returned the bowls, other weeks nothing.

## [0.45.34]

0.45.10 to 0.45.33 were tagged but not published. Their changes, listed below, are first published in 0.45.34.

### Added
- **nba: `get_team_scoring` and `get_team_stats` have `season_leaders`:** the top three of the team in points, rebounds and assists by average per game, each with the season's total and games. When somebody else has the most in total, the note names that player.
- **nba: `get_team_scoring` gives `points_per_game` for each player,** so a player who missed games is not behind on points alone.

### Fixed
- **nba: `get_team_scoring` says that its wins, losses, games and players cover only the team's last games.** Their sum was read as the season's: "268 points in 10 games this season". When the season's leaders cannot be read, the note says so.
- **nba, nhl, nfl, mlb, cfb, cbb: a past season without games no longer has today's games of the other team,** and its note says that the last game is there only when there is one.

## [0.45.33]

0.45.10 to 0.45.32 were tagged but not published. Their changes, listed below, are first published in 0.45.33.

### Added
- **nfl: `get_team_stats` has `top_scorers`:** the points each player scored himself for this team in the season, and through which week. They are added up from nflverse's game rows, so a traded player's points stay with the team he scored them for. When nflverse does not answer in six seconds, the field is left out.
- **nfl: `get_nflverse_player_stats` rows have `points_scored`.** A touchdown pass is the catcher's.
- **nfl, cfb: `get_schedule` has a `season_note` for a past season,** as `get_team_schedule` has.
- **nba, nhl, nfl, mlb: `get_team_schedule` has `other_team_games` for the Kings, Panthers, Jets, Rangers, Cardinals and Giants:** what the team of the same name in another league plays today or played yesterday.
- **markets: `not_listed_are` on the board of all sports:** what the college games are that are only counted, and when the first and last of them start.

### Changed
- **markets: the board of all sports lists up to ten college games without a ranked team in full.** Bigger days still count them.
- **`get_team_schedule` has twelve seconds in all.** With ESPN hanging, it took 66 seconds.

### Fixed
- **nfl: the nflverse functions take an empty text and week 0 as "not given".** A season's stats were refused with "has no week column".
- **nhl: a goalie's goals and assists count in `player_tops`.** They come from the scoring plays, by athlete id. When the plays and the box score disagree, the category is left out and `player_tops_withheld` says why.

## [0.45.32]

0.45.10 to 0.45.31 were tagged but not published. Their changes, listed below, are first published in 0.45.32.

### Added
- **cfb, cbb: `get_team_schedule` has `other_team_games`:** what the school's other team, basketball or football, plays today or played yesterday, with the result. ESPN gives a school one team id for both sports. When that page cannot be read, its `note` says so.
- **nfl, cfb, mlb, wnba, and earlier seasons of nba, nhl and cbb: `get_team_schedule` has a `season_note` for a past season:** which season is being played now and the `season` to ask for. While a season is being played, it also names the team's last game, with its result and day.
- **markets: a game on neutral ground has `home_team_on_paper`** in `get_sport_schedule(view="board")`.

### Changed
- **mlb, wnba, nba, nhl, cbb: `last_game`, `next_game` and `playoff_series` of `get_team_schedule` are the whole season's, playoffs included,** as they are for college football since 0.45.31. `events` is still the part asked for.

### Fixed
- **`season` of a team schedule is the season of its games.** A past season's schedule carried the current one.
- **Standings asked for a season that has not started keep the season they are from,** with a note. They carried the season asked for.
- **A regular-season doubleheader is not a playoff series.** ESPN names its games "Doubleheader - Game 1".

## [0.45.31]

0.45.10 to 0.45.30 were tagged but not published. Their changes, listed below, are first published in 0.45.31.

### Added
- **nba, wnba, nhl, cbb: `get_game_summary` has `player_tops`:** who has the most points, rebounds and assists (goals, assists and points in hockey) in the game and on each team, everyone level named. ESPN's own `leaders` name one player a team.
- **nfl, cfb: `player_points` has `most_by_team`,** the top scorer of each team or everyone tied for it.
- **A game that neither team hosts has `neutral_site`:** `true` in the `game_info` of `get_game_summary`, and the place's name in `get_sport_schedule(view="board")`.
- **markets: `get_game_lines` for `cfb` finds a bowl by its name,** such as "New Orleans Bowl". A name that is not one bowl on ESPN's page says to ask with the two schools, not that the line is not open.

### Changed
- **A game that ESPN marks as on neutral ground is titled "A vs B", not "A at B" or "A @ B".** Every other game keeps its title. Home and away, tickers and prices stay the same.
- **nba, nhl, cbb, nfl, cfb: the season fields of the team schedule, standings, futures and season statistics say which year names the season:** the year it ends for the NBA, NHL and college basketball (2027 is 2026-27), the year it starts for the NFL and college football.
- **nba, nhl, cbb: `get_team_schedule` has a `season_note`** when last season is asked for: which season it is, and that no game of the current one is in it.
- **`get_game_lines` for a bowl asked by its name says first which two schools play in it.** Arizona, Texas, Liberty and New Mexico are bowls and also schools that play in another one.

### Fixed
- **cfb: `last_game` and `next_game` of `get_team_schedule` are the whole season's, bowls included.** The regular season alone said that a team had no next game on the day of its bowl, and named its last regular game after the bowl. `events` is still the part asked for.

## [0.45.30]

0.45.10 to 0.45.29 were tagged but not published. Their changes, listed below, are first published in 0.45.30.

### Added
- **markets: a league on `get_sport_schedule(view="board")` that leaves games out has `not_listed_status`:** how many of them are finished, being played or still to come.
- **nfl, cfb: `get_game_summary` has `player_points`:** every player's points, worked out from the scoring plays, and the top scorer or everyone tied for it. The box score has a points column for kickers only. When the plays do not add up to the score, it names nobody and says so.

### Changed
- **markets: `get_game_lines` names a spread's favorite only when its line says so:** both prices from 40 to 60 cents, and not within a cent of the other team's line at the same number. Many NHL main lines are neither, and the winner price tells who is favored.
- **polymarket: `spread` comes from the same order book read as the prices beside it.**
- **Recorded replies to requests with a body are kept apart by the body.** Order-book reads recorded with 0.45.29 or earlier have to be recorded again.

### Fixed
- **nfl, cfb: `get_scoreboard` ignores `week` when a `date` is given.** Asked for both, ESPN sent an empty list for a day with games, or a whole bowl season for week 1.
- **`best_of_day` says in `note` only what its answer has.** A hockey day before its first goal got a note about points and rebounds. While a game is being played, the note says that saves count finished games only.

## [0.45.29]

0.45.10 to 0.45.28 were tagged but not published. Their changes, listed below, are first published in 0.45.29.

### Added
- **`get_scoreboard` of nba, wnba, nhl and cbb has `best_of_day`:** the most points, rebounds and assists of the day (goals, assists, points and saves in hockey), its biggest win and its closest game, worked out from every game. Players of different teams who are level are all listed; a teammate level with the leader is not, except for goals, and `note` says so. `games` says how many games are final.
- **cbb: scoreboards have `day`.** nfl and cfb scoreboards have it when a date is asked for, also when the day has no game.

### Changed
- **markets: `get_game_lines` titles NBA, NFL and NHL games "Portland at Boston".** Kalshi writes "Portland vs Boston", which does not say who is at home. The Super Bowl, college games and soccer keep Kalshi's title.

## [0.45.28]

0.45.10 to 0.45.27 were tagged but not published. Their changes, listed below, are first published in 0.45.28.

### Added
- **polymarket: `search_markets` finds futures by their usual names.** "Super Bowl" finds "Pro Football: 2027 Champion". When the lists have fewer than `limit` markets with the keyword in their name, or only futures, it also asks Polymarket's own search. `lists_only` skips that. A game's winner comes before its other lines.
- **polymarket: each listed market has `price_at`,** when its prices were true.
- **markets: `scan_ev` says how many games have started, are over or are left,** in `games_started`, `games_over` and `games_left`.

### Changed
- **polymarket: every listing takes its prices from the order books at the time of the call.** The listing service's own prices can be five minutes old. They stay, with their own time, when the books cannot be read within 3 seconds.
- **An empty Polymarket search says that none was found,** not that there is none. `search_entity` says the same.
- **markets: `get_game_lines` says what its main lines mean:** an over/under with both prices near 50 cents favors neither side, and the team named in a spread is the favorite.

### Fixed
- **markets: `scan_ev` no longer reads as if no game had a price** when every game of the date has started.

## [0.45.27]

0.45.10 to 0.45.26 were tagged but not published. Their changes, listed below, are first published in 0.45.27.

### Added
- **`get_player_status` has a player's numbers while the game is on and right after it.** A game in progress has `score`, `played` and `stats` in `next_game`, from ESPN's box score. A game that has just ended has the player's line in `last_game` before ESPN's game log gets it.

### Changed
- **The summary of `get_player_status` names both teams with a live score,** says the clock is the time left, and says "Just finished" when the game is over.
- **markets: `main_line` of `get_game_lines` is always one of the lines shown,** with both prices quoted and adding up to 120 cents or less. A game without such a line has no `main_line`.

### Fixed
- **nba: `get_player_live_stats` answers when NBA.com cannot be read,** with `get_player_status`.
- **nba: the official injury report also counts during the game,** not only before it.
- **`playoff_series` counts a series by its two teams,** as ESPN can label one series two ways ("AL Wild Card - Game 1", "ALWC - Game 2"). A series is left out when its count is not certain.

## [0.45.26]

0.45.10 to 0.45.25 were tagged but not published. Their changes, listed below, are first published in 0.45.26.

### Added
- **nba, nhl, mlb, wnba: `get_team_schedule` says who won a playoff series and by how much,** in `playoff_series` of `schedule_bookends`. A playoff game carries its name in `event_note` ("NBA Finals - Game 5"). NHL and MLB schedules also take `season_type`.
- **markets: `get_game_lines` names a game's `main_line`,** the line nearest an even price, when one game is asked for.
- **A scoring play has `score_value`,** the points it was worth, in game summaries.

### Changed
- **`get_schedule_strength` names who comes next** in most and fewest back-to-backs left.
- **markets: `scan_ev` asked about two teams rules out a game that one of them is not in** ("Boston vs Lakers" on a day they play others).

### Fixed
- **`get_team_schedule` no longer refuses a season with a postponed or canceled game.** Such a game has no score, where ESPN sends 0-0.
- **football: a team's sooner game in `get_team_schedule` is called suspended when it is,** and is no longer said to be in another competition when it is not.

## [0.45.25]

0.45.10 to 0.45.24 were tagged but not published. Their changes, listed below, are first published in 0.45.25.

### Added
- **polymarket: a two-way market's outcomes also carry `buy_price`,** what a buyer pays. `price` is still the middle of the book. `buy_price` is missing when the book is one-sided or more than 10 cents wide.

### Changed
- **markets: `search_entity` gives Polymarket at what a buyer pays** when its book gives a price to buy at. `price_kind` on its Polymarket rows says which price it is: `book_ask`, or `outcome_price` for the listing's own.

### Fixed
- **markets: `get_game_lines` finds a college team asked with its mascot** ("Washington Huskies").

## [0.45.24]

0.45.10 to 0.45.23 were tagged but not published. Their changes, listed below, are first published in 0.45.24.

### Added
- **football: `get_team_schedule` for one competition also names a sooner game in another,** in `next_game_any_competition`.

### Changed
- **markets: `compare_odds` prices Polymarket and Polymarket US at what a buyer pays,** the book's best ask, as it does Kalshi. `price_kind` is `book_ask`; it was `book_mid`.
- **markets: `scan_ev` asked about one game prices that game or says why it can't,** and matches both teams to it.
- **Kalshi: a book with sellers on one side only is priced from that side,** and says when there is no price to buy at.

### Fixed
- **markets: `get_game_lines` finds college schools named with "State"** ("Arizona State" is Kalshi's "Arizona St."), and a plain name no longer returns its "St." namesake.
- **football: `get_team_schedule` no longer guesses between clubs of one name.** "Santos", shared by teams in two competitions, lists both, and "Arsenal Women" in the men's league is an error instead of Arsenal.
- **nfl: `get_fantasy_projections --injured` refuses anything but true or false.**

## [0.45.23]

0.45.10 to 0.45.22 were tagged but not published. Their changes, listed below, are first published in 0.45.23.

### Added
- **markets: Polymarket rows of `scan_ev` name their market,** with `market_id`, `slug` and what the other side costs (`other_ask`).

### Changed
- **markets: a bookmaker's line that is behind the news is no value.** A game that both venues sell 4 or more points under the line is left out of `scan_ev`, with the reason in `skipped`, or in `line_behind` when asked for by name.
- **nfl: `get_fantasy_projections` ranks on ESPN's own numbers,** refuses replies it can't read, and says "bye week" only for a team ESPN lists on a bye.

### Fixed
- **College prices** also match a game listed home team first, or a school under another spelling whose code is its own that day.
- **`get_game_part`: the last minutes of a game won in overtime.**

## [0.45.22]

0.45.10 to 0.45.21 were tagged but not published. Their changes, listed below, are first published in 0.45.22.

### Added
- **nfl: `get_fantasy_projections`.** This week's fantasy players by ESPN's projected points: who to start, waiver pickups, and the injuries that matter most.
- **nfl, nba, wnba, college: `get_game_part`.** One quarter, one half or the last minutes of a game.
- **markets: a week of upsets.** `get_upsets` takes `days`, up to 7 for one sport, and `limit`.
- **Kalshi listings and boards name what they could not read,** in `listing_gaps`, `incomplete` and warnings.

### Changed
- **markets: `get_season_odds` reads each market word in its own sport and gives one list per season.** `names_listed` is now on each season, rows lose `status` and `volume`, and a list that can't be read whole is an error with no favorite named.
- **markets: `get_upsets` prices each winner from its own game's listing** at the last trade before the start, and lists games without a price with the reason.
- **An outage at a venue or a league's site is an error or a warning,** no longer an empty result.
- **nfl, nba, wnba, nhl, mlb, football: a player's name that several players share is listed,** not guessed.
- **nhl: `get_team_rankings` leaves out goal difference.**

### Fixed
- **Kalshi prices quoted in tenths of a cent** show what a buyer pays.
- **College basketball and football prices** are matched by the whole school name, so a contract for another school's game is refused.
- **football: a match decided on penalties, a team found by name, and a player's domestic league.**
- **`get_schedule_strength`, `get_hot_players`, player status, NBA injuries, league leaders and F1 days off** say only what was read.

## [0.45.21]

0.45.10 to 0.45.20 were tagged but not published. Their changes, listed below, are first published in 0.45.21.

### Added
- **nfl, nba, wnba, nhl, mlb: `get_team_rankings`.** Every team of the league ranked by one stat, from the teams' own figures, for the current regular season.
- **nfl, nba, wnba, nhl, mlb: `playoff_race`.** `get_standings` lists who has clinched and who is out, in ESPN's own words.
- **US leagues: `key_stats`.** `get_team_stats` starts with a team's main numbers.

### Changed
- **US leagues: `get_team_schedule` and `get_team_stats` take a team's name or abbreviation** as well as its ESPN id.
- **markets: a value scan and a slate of game lines describe themselves:** the order, whose odds, what depth counts, and that no game is missing.
- **nba: stats.nba.com is left alone for an hour after a timeout,** up from ten minutes.

### Fixed
- **nba: team ranks.** ESPN's ranks in `get_team_stats` were up to 24 places off the league order and are left out.

## [0.45.20]

0.45.10 to 0.45.19 were tagged but not published. Their changes, listed below, are first published in 0.45.20.

### Added
- **football: a shootout's winner.** A match decided on penalties gives each side's `shootout_score` and `winner`.
- **mma: `next_event`.** `get_events` for the running year names the next card, next year's first after the last one.

### Changed
- **markets: `yes_price` and `no_price` on Kalshi game, line, player and season markets are what a buyer pays.** They were the best bids, about a cent lower.
- **football: `get_team_schedule` takes a team's name,** and says so. An unknown team and an unknown competition are each named.

### Fixed
- **football: the next game after a season that is over.** Asked for that season, `get_team_schedule` had no `next_game`.
- **football: days off within one competition.** `get_team_schedule` for one competition no longer calls a day free on which the team may play in another.
- **markets: the value scan.** A side shown at the minimum edge is no longer left out, and the message names that minimum.

## [0.45.19]

0.45.10 to 0.45.18 were tagged but not published. Their changes, listed below, are first published in 0.45.19.

### Added
- **football: `get_player_status`.** One soccer player's club, season numbers, latest match, next match and Premier League injury listing in one call, as the NBA, WNBA, NFL, NHL and MLB modules have.
- **markets: `get_upsets`.** A day's finished games ranked by how unlikely the winner was at the start.
- **markets: `get_sport_schedule` takes `view="board"`.** A short list of a day's games by league, soccer included, with local start times, TV channels and the number of games it leaves out.

### Fixed
- **ESPN reads that stall** are asked again after 3 seconds. They could wait up to 30.
- **football: `search_player`** no longer waits 30 seconds on the third search in a row for a second site's rate limit.

## [0.45.18]

0.45.10 to 0.45.17 were tagged but not published. Their changes, listed below, are first published in 0.45.18.

### Added
- **nfl, nba, nhl: `get_schedule_strength`.** Every team's remaining schedule ranked by its opponents' records, for the league, a conference or a division. The NBA and NHL ones also count each team's back-to-backs left.
- **markets: `get_season_odds`.** Kalshi's prices for a title, a conference or a season award, favorite first, from one request.

### Changed
- **markets: `get_sport_schedule` takes `sport="all"`,** as `get_todays_markets` does.
- **football: `get_daily_schedule` names the competitions without a match that day,** so an idle competition is not read as one that failed.

### Fixed
- **kalshi: rows that share a title.** Every row of the NHL MVP market was "Who will win Hart Memorial Trophy?". Such rows now end with the name they are for.

## [0.45.17]

0.45.10 to 0.45.16 were tagged but not published. Their changes, listed below, are first published in 0.45.17.

### Added
- **nba: `get_hot_players`.** Players ranked by their averages over the last 7, 15 or 30 days, next to their season averages, with the biggest rises. `max_rostered` finds fantasy waiver pickups. It takes one request to ESPN, and works where the NBA's own stats service does not answer.

### Fixed
- **football: a player's league.** `get_player_profile` named the Premier League for players in other leagues, and `get_player_season_stats` without a league looked for a Premier League season. Both read the player's own league.
- **nba, wnba: total points.** `get_leaders` names the season's sum "Total Points", so it is not read as the scoring leader, who is first in "Points Per Game".

## [0.45.16]

0.45.10 to 0.45.15 were tagged but not published. Their changes, listed below, are first published in 0.45.16.

### Added
- **nba: the official injury report.** `get_injuries` has the league's own report as `official_report`, and `get_player_status` says how it lists the player. The report comes out every 15 minutes and often has a status before ESPN does.
- **nba, wnba, nfl, nhl, mlb, football, cfb, cbb: `days_off` in a team's schedule.** It says in words which days between the last game and the next one have no game.
- **markets: `scan_ev` for one team or every sport.** `query` checks one team's price, and `sport="all"` scans every sport in one call. `closest` names the sides nearest to a fair price when none is good value.
- **markets: `get_todays_markets` takes `sport="all"`.**

### Changed
- **nba, wnba, nfl, nhl, mlb: `get_player_status` says when a player is on track to play.** It does so when no injury is listed and the player was in the last game. A "Rest" listing for the last game no longer counts as an injury.
- **markets: `scan_ev` leaves out sides under a 10% fair probability**, and counts them in `longshots_left_out`. Removing the bookmaker's margin in proportion overstates longshots.
- **markets: faster value scans.** Polymarket's order books are read together. On a one-processor server, 87 college games take 2.8 seconds instead of 12.1.
- **espn, kalshi, polymarket: one TLS context for every request.** Python 3.11 and older loaded the system's certificates again for each one.

## [0.45.15]

0.45.10 to 0.45.14 were tagged but not published. Their changes, listed below, are first published in 0.45.15.

### Added
- **markets: `get_player_props`.** A night's NBA and NFL player lines on Kalshi in one call, by player, market or matchup.
- **markets: `get_game_lines`.** Kalshi's over/unders and spreads for 14 leagues: each game's line nearest an even price, or a named game's whole ladder.
- **nba, wnba, nfl, nhl, mlb: season and career numbers in `get_player_status`.** `season_stats` has the regular season, the career, the playoffs and the last five games, as far as the feed has them.
- **Stats results name their subject.** A team or player stats result opens with the team or player it is about.
- **`line_movement` in a game's `odds`.** The opening and latest spread and moneyline, with each team's name.
- **markets: `start_time` in every `moneyline_board` row.**

### Changed
- **markets: faster slates.** `scan_ev` for 87 college games reads Kalshi's order books together: 5.6 seconds instead of 11.8. A slate's exchange listings take fewer requests, and a stored response is decoded once per process.
- **markets: `scan_ev` rounds `fair_prob`, `edge` and `ev_per_dollar` to three decimals.** `min_edge` is still compared with the unrounded edge.
- **nba, wnba, nfl, nhl, mlb: player facts written the way people read them.** Averages keep the decimals their sport uses, an old game has its year, and an injury's return date says it is ESPN's estimate.

### Fixed
- **nba, wnba, nfl, nhl, mlb: a rest day is not the next game.** `get_player_status` says when a "Rest" listing is about the last game.
- **markets: the next games once the last ones are over.** An undated price board moves on to today's games, or to the NFL's next week, instead of being empty.
- **markets: prices for more college games.** A game is matched by school name when Kalshi and ESPN abbreviate a school differently.
- **kalshi, markets: a search reads every listing.** It stopped at the first 50 events of a list. Words that name no team or player, such as "bowl game", no longer hide the match.
- **kalshi: names with accents.** "Luka Doncic" finds "Luka Dončić".
- **kalshi: a rate-limited request is retried twice**, after 1 and 2 seconds.

## [0.45.14]

0.45.10 to 0.45.13 were tagged but not published. Their changes, listed below, are first published in 0.45.14.

### Added
- **nfl: `in_playoff_position`.** `get_standings` says whether a team's seed is a playoff place (seeds 1 to 7, for seasons from 2020 on). The feed ranks all 16 teams of a conference.
- **football: the round of a cup match.** A match has `round_name`, such as "Final" or "Semifinals", when the feed names one.

### Fixed
- **f1: championship standings when the source is busy.** The results source allows four requests a second. A "Too Many Requests" answer is now asked again after 1, 2 and 3 seconds instead of failing the whole table.

## [0.45.13]

0.45.10, 0.45.11 and 0.45.12 were tagged but not published. Their changes, listed below, are first published in 0.45.13.

### Added
- **nba, wnba, nfl, nhl, mlb: `get_player_status`.** One player by name: current team, the latest game with the stat line, the next game with its local start, and the injury report entry.
- **f1: the next race.** For the running season `get_race_schedule` returns `next_race`, which is next season's first race once the season is over. Every race has `race_start`, its start in UTC. A season FastF1 does not have yet comes from ESPN's calendar, and a year without a calendar is an error instead of an empty list.
- **cfb: bowls and the College Football Playoff.** `get_schedule` takes `season_type`: `postseason` for every bowl and playoff game, `playoff` for the playoff only. `event_note` names each game's bowl and round. A week without games is an error that says so.
- Game summaries give the UTC time of each scoring play (`wallclock` in `scoring_plays`).
- NBA and NHL `get_leaders` name their season (`season_name`, such as "2025-26").

### Fixed
- **kalshi, markets: markets reported as missing.** `search_markets` and `search_entity` find a team by its city, nickname or short name, and accept league names such as "La Liga" or "soccer". The list of game and champion series is corrected, a rate-limited request is retried, and series that could not be read are listed in `failed_series`.
- **markets: long shots keep their price.** A Kalshi price of 6.6 cents is no longer rounded.
- **nhl: `season` is the year the season ends.** The docs said "season year", so 2026 was used for 2026-27 and returned 2025-26.

### Changed
- **kalshi: `updated_time` is now `metadata_updated_time`.** It is when Kalshi last changed a market's description, not its price.

## [0.45.12]

0.45.10 and 0.45.11 were tagged but not published. Their changes, listed below, are first published in 0.45.12.

### Fixed
- **markets: Polymarket prices from a valid, tight order book only.** `compare_odds` uses the order book midpoint (`price_kind` `book_mid`) only when the best bid and best ask are both real prices between 0 and 1, the bid is not above the ask, and the midpoint is between 0 and 1. A book with a price of 0, 1 or more, a negative price, a crossed book, or a value that is not a number falls back to the listing price (`price_kind` `outcome_price`).
- **markets: a spread of exactly 10 cents counts as tight.** A book such as 0.30 / 0.40 is priced at 0.35 and 0.65. Floating-point error no longer makes the spread look wider than it is.
- **markets: listed Polymarket rows keep their listing prices.** When the book prices a game, `polymarket_markets` still shows the prices the listing returned; only the quotes use the book.

## [0.45.11]

### Fixed
- **markets: Polymarket prices follow the order book.** `compare_odds` prices a game's Polymarket sides from the midpoint of the order book (`price_kind` `book_mid`) when its spread is 10 cents or less. The listing price it used before trails the book by several cents while a game is being played. It is still used, as `price_kind` `outcome_price`, when the book is wide or empty.

## [0.45.10]

### Changed
- **football: faster season and daily schedules.** `get_season_schedule` reads a season from the two calendar years it spans instead of one request per team, and `get_daily_schedule` reads every covered league in one request instead of one per league. When either read is incomplete, cut off, or has a game that cannot be matched to its league, the previous per-team or per-league reads are used instead.
- **football: a club's schedule across all competitions.** `get_team_schedule` covers league, cup, continental and friendly games and adds `last_game` and `next_game`, as the other ESPN team schedules do. Extra-time and penalty finals count as finished, and cup ties decided on penalties include `shootout`. `league_slug` and `competition_id` keep only that competition's games. With `season_year`, only that season's games are returned, or an error when the reply cannot confirm them.
- **football: `search_team` uses one search.** A team name or nickname is looked up with one ESPN search instead of reading every league. When the search is unavailable or its reply cannot be read, every league is read as before.
- **f1: standings, season stats and comparisons from full-season results.** `get_championship_standings`, `get_season_stats`, `get_team_comparison` and `get_driver_comparison` read the season's race and sprint results in pages instead of one request per race, and return an error if a results page fails to load. They work for seasons without sprints (every season before 2021).
- **markets: moneyline board tickers.** Each `moneyline_board` row from `get_todays_markets` now includes `home_ticker` and `away_ticker`, the Kalshi market behind each price, so a ranked price leads to its market without another lookup.

### Fixed
- Return the team names supplied by OpenDota in match details, including the winning side when available.
- **f1:** a driver code no longer matches another driver whose name contains it, lapped cars no longer count as retirements, and the second team in a comparison keeps its race points when lap timing is unavailable. A driver comparison for one race says when a driver did not take part instead of comparing someone else.

## [0.45.9]

### Added
- MLB and NHL player game logs through `get_player_game_log` in the SDK and CLI (#390).

## [0.45.8]

### Added
- **NBA team scoring.** `nba.get_team_scoring` returns player totals by event, tied game leaders and team results over one to ten completed games. ESPN schedule and box score reads share a ten-second deadline. A missing or unreconciled game returns an error without partial rankings (#388).
- **Compact market boards.** Ranked games now include both source winner contracts in `kalshi_markets`, preserving each team's Yes quote from the same read (#387).

### Fixed
- Validate per-contract availability, cents and duplicate quotes across scoreboard leagues. Omit ambiguous matches and flag incomplete schedules.
- Verify schedule identities, game status and scores across team sports. Require a matching opponent and final result before aggregating a scoring window.
- Dashboard winners must match the Eastern date and the scheduled away and home teams in order. Timed tickers must match the scheduled instant. MLB games, numbered doubleheaders and repeated matchups require an exact start (#387).

## [0.45.7]

### Fixed
- **kalshi: `search_markets` finds season champion events.** Kalshi titles the NBA title event "2027 Pro Basketball Champion", and every query word had to appear in the title, so "NBA champion", "NBA championship", "NBA title" and "2027 winner" returned nothing for `sport=nba`. With a sport given, a query word that is just the sport code is now ignored (the sport already picks the series), and "championship", "champions", "title" and "winner" also match "champion" (#385).

## [0.45.6]

### Added
- **markets: `get_todays_markets` ranks the slate.** `moneyline_board` lists each game with one validated Kalshi full-game winner market per side, with both implied probabilities and their `gap`, closest first; each such game also carries `kalshi_moneyline`. "Which games tonight have the closest odds?" took one `compare_odds` per game (18 tool calls, ~32 s); it is now one call. `view="board"` returns only that board plus a short per-game summary from Kalshi alone, small enough to answer from without paging through the full listing.
- **markets: `scan_ev`, `scan_arbitrage` and `smart_money` slate scans.** For a sport's slate they use only Kalshi and Polymarket contracts that pass `evaluate_market`'s identity checks. `scan_ev` lists pregame sides whose executable ask plus taker fee is below ESPN's de-vigged line. The fee is `fee_per_contract` when given, otherwise each venue's published taker fee (Kalshi fee schedule effective 2026-07-07 with the series' live multiplier; Polymarket Sports 0.05 × p × (1−p)). `scan_arbitrage` lists games whose cheapest home and away asks cost under $1, each row with a settlement-equivalence warning and the quote age. `smart_money` sums trades of at least `min_usd` (default $1,000) and Kalshi block trades per side (volume, count, average price, last trade), from Kalshi's trade feed and Polymarket's Data API v2. Every response says it is information, not betting advice.
- **markets: `match_markets` adds Novig, ProphetX and Gemini.** Each Kalshi–Polymarket match now includes the game's `novig`, `prophetx` and `gemini` event when available. Listings must match both teams and the Kalshi start time or, for untimed tickers, the Eastern date. Ambiguous or failed lookups return `null` with a warning. Prices and settlement checks are unchanged.
- **skills: `game-data` and `sports-video`.** `game-data` (opt-in) reads bounded local file excerpts or resolves provider identifiers against fixed endpoints, and `sports-video` declares approval-gated local media jobs for an operator-installed renderer. Both live in `skills/`; the Python package is unchanged by them.

### Changed
- **markets: one fetch per missing venue response, across processes.** Each CLI call is a new process, so a dozen parallel `compare_odds` calls on a cold machine each fetched the same Kalshi, Polymarket, ProphetX, Novig and Gemini catalogs and queued on each venue's rate limit. The shared cache now lets one process fetch a missing response while the others wait for it (up to `SPORTS_SKILLS_SHARED_CACHE_WAIT` seconds, default 8; `0` turns waiting off). A waiter that runs out of time, or whose fetcher failed or exited, fetches by itself, so waiting never fails a call.
- **markets: `compare_odds` and `get_todays_markets` reuse a whole answer for 60 s.** Successful results are kept per game (`sport`, `event_id`) and per slate (`sport`, `date`) in the shared cache, and concurrent calls for the same game wait for the first one. `SPORTS_SKILLS_ODDS_CACHE_SECONDS` sets the time (`0` turns it off). Requests with extra inputs such as US market data bypass this cache. Errors and partial results with source failures are retried.

### Fixed
- NHL faceoffs identify the winner and loser when the feed provides roster IDs.
- College basketball projections scan the rankings for seeded teams before applying the requested limit.
- Market timestamps with hour-only UTC offsets parse on Python 3.9 and 3.10.
- **football: timelines keep the goal finish, assist credit and field position** ESPN reports, with coordinates normalized.
- **mlb, golf: schedules roll over with the calendar.** A golf schedule or MLB team schedule without a year reads the current UTC year instead of a fixed 2026 or last season. MLB games whose first pitch is TBD keep their date, set `start_time_tbd`, and leave `start_time` empty instead of a placeholder time. Golf player profiles and overviews are cached per tour and carry `requested_tour`, `source_tour` and a warning when another tour's data was returned.
- **nba: one season, two year counts.** ESPN tools count an NBA season by the year it ends and the `get_nbastats_*` tools by the year it starts, so a bare `2026` read last season on one side and this season on the other, with no sign of it. Now:
  - `get_nbastats_*` read a bare year that names a season not yet started (`2027` in December 2026) as its end year, the current season, instead of an empty future one.
  - `get_player_game_log` adds `season_label` (`"2025-26"`) and, for the one ambiguous value (the current season's start year), a warning naming the season it returned and how to ask for the current one.
  - The ESPN player game log and NBA Stats tools recommend a season span (`"2025-26"`) and accept it in their generated NBA schemas.

## [0.45.5]

### Fixed
- **`season_type` is published as a string in the tool schemas** (#357). It was typed `integer` while its description lists words (`regular`, `postseason`, `preseason`, `playin`). An agent could not send a word, so it guessed ESPN codes and sometimes sent `1` (preseason) or `3` (postseason): a team's "last game" came back as a preseason game, or no game at all. This affected 42 tools (NBA, WNBA, NFL, NHL, college team schedules, game logs and stats reports). Digit strings are still accepted as codes.

## [0.45.4]

### Added
- **ESPN team schedules name the last and next game** (#352). `get_team_schedule` (nba, wnba, nfl, mlb, nhl, cfb, cbb) adds `last_game` (the finished game with the latest start) and `next_game` (the earliest game not finished; a live game counts). The schedule lists games oldest first, so an agent reading "the last game" off the top of the list sometimes answered with the season opener. Existing fields are unchanged; either is `null` when there is no such game.

### Fixed
- **ESPN game logs accept a season span** (#353; nba, wnba, cbb, nfl, cfb, soccer). `season="2024-25"` (or `"2024/2025"`) returned "Invalid season" and cost the caller a retry. A span now becomes the year ESPN files the season under: the end year for basketball and hockey, the start year elsewhere.
- **nba: `get_player_game_log` explains an NBA.com id** (#353). ESPN answers 404 for the ids `find_nba_player` and the `get_nbastats_*` tools return; the error now says so and points to `get_nbastats_game_log(player=...)`.

## [0.45.3]

### Changed
- **markets: venue searches run side by side** (#348). `search_entity`, `compare_odds` and `get_todays_markets` searched Kalshi, Polymarket, ProphetX, Novig and Gemini one after another (and `get_todays_markets` one game after another). They now run in a small thread pool, so a call takes as long as its slowest venue. Output order is unchanged.
- **Prediction-market responses are shared across processes** (#349). Each CLI call is a new process, so the in-memory caches of the Kalshi, Polymarket, ProphetX, Novig and Gemini connectors never served a second call. Their responses are now also kept on disk, for the same TTLs, under the user cache directory (`$SPORTS_SKILLS_CACHE_DIR`, else `$XDG_CACHE_HOME/sports-skills/shared`). Entries older than an hour are swept, and the oldest go while it holds more than 64 MB. `SPORTS_SKILLS_SHARED_CACHE=off` turns it off; it is never used while `SPORTS_SKILLS_REPLAY` is active.
- **novig, gemini: at most one request per 0.1 s (was 0.25 s)** (#349). With the venue searches side by side, a day's slate queued ~33 Novig and ~15 Gemini waits (~11 s) on these locks.
- **prophetx: rate limiter raised to 8 requests, 4 per second** (#349). At 2 per second one NBA lookup (~23 requests) spent about 6 s waiting, with no 429 ever observed. 429s and 5xx are still retried with backoff.

### Fixed
- **nba: `find_nba_player` answers when stats.nba.com does not** (#349). When the host is throttling, the search falls back to ESPN and returns ESPN athlete ids (labelled `espn_athlete_id`, `provider: "espn"`), which `get_player_stats` takes, instead of only the throttled error. It waits 5 s for the NBA registry (not 12 s), and that shorter timeout does not start the stats.nba.com cool-down.

## [0.45.2]

### Added
- **football: `get_player_season_stats` returns season totals** (#345). `season_totals` has this season's totals per competition (starts, goals, assists, shots, cards...) from ESPN's overview, plus `all_competitions`; `league_totals` has the requested league's season from ESPN's core statistics (appearances, starts, sub-ins, minutes, goals, assists, shots...). If the core read fails the call still answers, with a warning. Each recent match now carries its date, competition and opponent. Existing fields are unchanged.

### Fixed
- **ESPN game logs accept ESPN's numeric season types** (#343). `season_type` takes `1`/`2`/`3`/`5` (preseason, regular, postseason, play-in), as the team schedule already does, instead of an error that cost a retry.
- **football: `get_player_game_log` reads the whole league season** (#345). ESPN splits a soccer season between its log without a season and `?season=N`: for a Brazilian Serie A player the second held only Libertadores matches, so the log showed cup games labelled regular and dropped the league. Both logs are now read and merged by event id, and only the requested league's matches are kept (by the league code in each event). Rows carry `empty_stat_line` for matches ESPN lists with every stat at 0, usually an unused substitute, and a warning counts them.

## [0.45.1]

### Fixed
- **Blank shaping params count as not given** (#340). `fields`, `sort_by` and `limit` passed as `""` (as agents often fill optional params) now mean the param was not given, instead of an error that cost a retry.
- **ESPN game logs name each row's competition** (#340). Every game log row carries `competition`, the event's league name, so a soccer log that mixes league and cup matches can tell them apart. Field selection always keeps it.

## [0.45.0]

### Added
- **betting: `devig` methods.** Select additive, power or Shin alongside the default multiplicative method, with fitted parameters for power and Shin.

### Changed
- **Faster startup: sport modules import on first use** (#338). `import sports_skills` no longer imports every sport module (F1 pulled in fastf1 and pandas), so each CLI call starts about 1.5 s sooner. `sports_skills.f1` is still `None` without the F1 extra.

### Fixed
- **nba: stats.nba.com calls fail fast while the host is throttling** (#338). After a timeout, calls in the next 10 minutes return the same throttled error at once instead of each waiting the 12 s timeout. The marker lives in the user cache directory, so it holds across CLI processes.
- **cbb: four factors match categories by name and split** (#337). When ESPN listed a team without opponent rows first, the opponent figures were read from the wrong categories; categories are now matched by name, with splitId 900 as the opponents' totals.

## [0.44.0]

### Added
- **betting: `score_bets`.** Scores settled bets that carry a stated probability: Brier score, log loss, a calibration table over equal-width bins and, for bets with closing odds, mean CLV. Pushes and voids are left out of the forecast scores but still count toward CLV.
- **betting: `clv`.** Closing-line value of one bet, or of a list of bets with the mean: the odds taken against the closing price, devigged when every outcome of the closing market is given (`outcome` picks your side). A single closing price is used as quoted, and the result says so. Pure computation, standard library only.
- **ChatGPT / Codex plugin.** A root `plugin.json` in the Agent Plugins format and a marketplace at `.agents/plugins/marketplace.json`: `codex plugin marketplace add machina-sports/sports-skills`, then `codex plugin add sports-skills@machina-sports`.
- **Gemini CLI extension.** A root `gemini-extension.json`: `gemini extensions install https://github.com/machina-sports/sports-skills` installs the latest GitHub release, which carries the manifest from this release on. It ships the skills in `skills/` and loads `AGENTS.md` as context.

### Changed
- **`polymarket-trading` is opt-in and no longer ships in the plugins.** It places orders and needs a wallet, so it moved from `skills/` to `opt-in-skills/polymarket-trading/`. The Claude Code plugin, the Codex plugin and the Gemini extension load only `skills/`, so none of them carries it, and `npx skills add machina-sports/sports-skills` no longer lists it. Install it on purpose with `npx skills add https://github.com/machina-sports/sports-skills/tree/main/opt-in-skills/polymarket-trading`. The `sports-skills polymarket-trading` CLI module is unchanged. A test keeps any skill the catalog marks as moving money out of `skills/`.

### Fixed
- **polymarket-trading: proxy and Safe wallets sign with the right signature type** (#331). `proxy` and `gnosis-safe` had their `SignatureTypeV2` codes swapped (1 and 2), so every order from those wallets was rejected with `invalid signature`. `configure --signature_type` also accepts `0` to `3` from the CLI, and rejects other values with a text error.
- **prophetx: league codes keep only their league.** `search_markets` and `get_todays_events` with `nba` returned College Basketball games, because a league code resolved to its whole sport. Now a league code keeps only the tournaments named for that league, read from every page of ProphetX's ~480 tournaments, so `cfb` and `wnba` (past the first 200) are found. `mls` matches ProphetX's "Major League Soccer", and `seriea` and `worldcup` no longer take "Brazilian Serie A" and "Club World Cup". Sport codes (`basketball`) are unchanged.

## [0.43.0]

### Added
- **Claude Code plugin.** The repository is now a plugin marketplace: `/plugin marketplace add machina-sports/sports-skills`, then `/plugin install sports-skills@machina-sports`. It ships the same skills as `npx skills add`.
- **polymarket: `resolve_us_market`.** Finds the Polymarket US event for a global Polymarket event (by `event_slug`, `event_id` or `market_slug`) through the public Polymarket US gateway. A match is confirmed by the same game ID, or by the same slug when game IDs and kickoff times agree; anything else is reported as no match, and a US API failure is an error rather than a no-match. Returns the polymarket.us event URL and its moneyline markets with bid, ask and mid for each side, where the short side mirrors the long side's order book. `live_prices=true` reads the live best bid/offer, last trade and depth for each market (#319).
- **markets: Polymarket US in `compare_odds` and `compare_market_url`.** `compare_odds` lists Polymarket US as its own venue (`polymarket_us`) when the game's global Polymarket moneyline has a confirmed US event, priced at the US book's mid for each team, with its own entry in `sources` and `polymarket_us_markets`. `compare_market_url` accepts `https://polymarket.us/event/<slug>` links for single games of nfl, nba, mlb, nhl, wnba, cfb and cbb.

### Fixed
- **mcp: a feed redirect can no longer reach a private address.** The feed URL was checked before the fetch only, so a public URL that redirected to the server's own network was followed. Feeds fetched through the MCP server are now read over http(s) only, and every connection made for them, the first and each redirect, must reach a public address (#311).
- **tennis: `get_season_results` reads older ATP calendars.** Wikipedia seasons that spell the tiers "ATP Tour 500" or "ATP Tour Masters 1000" no longer drop those tournaments (#316).
- **tennis: `get_season_results` no longer gives an event another event's tier.** An ESPN event was matched to a calendar entry by city alone, so the WTA's Wimbledon came back as Queen's (WTA 500) and the 2025 and 2026 Paris Masters, listed in Nanterre, as the French Open (Grand Slam on clay, scored best of five). An entry now matches by city or by name, and only within two weeks of the event's start (the same or the adjacent month for ATP entries). The 2024 Olympics, which were matched to the French Open, now carry no tier (#317).

## [0.42.0]

### Added
- **mma: new module.** UFC events, fight cards, a fighter's bouts and stat leaders over a date window, from ESPN with a Wikipedia fallback for results (#297).
- **MCP server.** `sports-skills mcp` serves the read-only commands to any MCP client over stdio, or over HTTP with `--http`, through four tools: `list_sports`, `search_commands`, `list_commands` and `run_command`. Install with `pip install "sports-skills[mcp]"` (Python 3.10+). The trading module is not served, parameters that name a local file are refused, and a feed URL must be a public http(s) address (#294).
- **football: `get_season_leaders` for every league and past seasons.** Top 50 scorers and `assist_leaders` from ESPN; the Premier League season in progress still comes from FPL. The response names its `source` (#304).
- **nfl: `get_nflverse_nextgen_stats`, `get_nflverse_snap_counts` and `get_nflverse_pass_rate_over_expected`.** NFL Next Gen Stats (completion percentage above expectation, intended air yards, time to throw, rush yards over expected, separation), snap counts and shares, and each team's pass rate over expected, all from nflverse (#305).
- **nhl: `get_nhlstats_skater_report` and `get_nhlstats_team_report`.** League-wide reports from the NHL stats site: 5-on-5 scoring, shot attempts, per-60 rates, hits, takeaways and more (#290).
- **nba: `get_nbastats_team_clutch`, `get_nbastats_lineups` and `get_nbastats_player_dashboard`.** Clutch team stats, lineup combinations and a league-wide player dashboard, usage included (#291).
- **wnba: `get_wnbastats_player_stats` and `get_wnbastats_team_stats`.** League dashboards over a date window (#299).
- **mlb: `get_statcast_leaderboard`.** Baseball Savant leaderboards over a date window, optionally limited to MLB's qualified players (#293).
- **tennis: `get_season_results`.** Win-loss records, tiebreaks, deciding sets, head-to-heads and champions across a season's tournaments, by tournament level and surface (#298).
- **cfb: `get_leaders`.** Season player leaders by division (#292).
- **cbb: `get_player_leaders` and `get_team_four_factors`.** Division I season leaders and team four factors (#300).
- **golf: `get_strokes_gained`.** The PGA Tour's season strokes-gained leaderboards (#295).

### Fixed
- **metadata: the skill works again.** TheSportsDB retired the test key the skill used, so every command failed. Facts now come from Wikidata first, and TheSportsDB is read with its current public key (#296).
- **f1: results, lap times and pit stops without F1 live timing.** Seasons whose live timing is unavailable are served from the results source instead of failing (#288).
- **cbb, cfb: `get_rankings` labels each poll.** A past season without a week returned its postseason poll labelled with the current season's week. The response now reports the returned polls' own week, `week_label`, `season_type` and `regular_season_weeks`, and each poll carries its `date` and `headline` (#302).
- **football: an Understat outage is reported as one.** `get_event_xg` answered "Match not found on Understat" while Understat was serving its maintenance page, and cached that for an hour (#303).

### Changed
- **football: `get_competitions` no longer reports `current_season`.** Detecting it took one ESPN request per league, about 16 seconds for the 33 leagues on a cold call; the list now returns at once. Use `get_current_season` for one competition's season (#286).
- The nightly health check requires real data from Understat instead of an HTTP 200, and covers TheSportsDB, Wikidata, Wikipedia, the NHL stats API, Baseball Savant, pgatour.com and ESPN's MMA scoreboard (#303).
- The site publishes `llms.txt`, a plain-text index of the skills for AI assistants (#289).
- The published 0.41.3 release proof is opt-in (`SPORTS_SKILLS_VERIFY_RELEASE_0413=1`), like earlier releases (#301).

## [0.41.3]

### Changed
- Cache ESPN-detected football seasons on disk for one hour so separate CLI calls can reuse a lookup. Invalid entries are refetched, and estimated seasons are not written to disk (#285).

## [0.41.2]

### Fixed
- Read golf leaderboard positions from ESPN's leaderboard endpoint: tied golfers share a position (`"T2"`, `is_tie`), and a missed cut or a withdrawal is reported as such instead of a row number. Each golfer also carries `position_rank` and a `status` (#281).
- Search the daily markets dashboard the way each venue titles a game — Kalshi by its game-series ticker, the others by mascot — instead of by ESPN display name, which matched neither. Teams meeting on consecutive days are told apart by the day the game is played (#282).

## [0.41.1]

### Fixed
- Populate the current team in MLB player search when MLB provides it (#274).
- Populate ESPN football timeline periods and wall-clock timestamps when available (#275).
- Recover missing ESPN football substitution minutes from the first readable substitution play in provider order (#276).

## [0.41.0]

### Added
- Add the `images` Python and CLI commands for finding open-licensed sports photos on Wikimedia Commons, with attribution and license metadata (#263).
- Include per-quote market and outcome identity, price type, and observation and retrieval timestamps where available (#265).

### Fixed
- Exclude ambiguous Kalshi and ProphetX moneylines without dropping valid quotes from other venues (#264).
- Preserve comparison quotes but withhold lowest-price and arbitrage conclusions when contract terms, quote types, or timing cannot be verified (#266).
- Skip malformed Polymarket points and Kalshi candles. As-of reads do not use observations after the cutoff (#267, #268).
- Request explicit Polymarket history bounds for windows up to 15 days; keep the local cutoff and label wider-window coverage as possibly partial (#269).

## [0.40.10]

### Fixed
- Use the Polymarket scheduled start to distinguish consecutive games between the same teams.
- Match Gemini’s abbreviated Clippers and Lakers team labels.

## [0.40.9]

### Fixed
- **polymarket: large event pages.** Polymarket answers `/events` requests with `limit` above 50 with `406 gzip_required` unless the client accepts gzip, so `search_markets`, `get_sports_events(limit=100)` and `compare_odds` found no Polymarket markets. Requests now accept gzip and decompress the reply; uncompressed replies are read as before.
- **markets: Kalshi games in `compare_odds`.** Kalshi titles NFL and NHL games by city ("Miami vs Buffalo"), so the team-name search found nothing. `compare_odds` now reads the sport's Kalshi game series and keeps the event whose ticker names this matchup and date, and falls back to the text search when none does. ESPN abbreviations that differ from Kalshi's (NBA `GS`, `NO`, `NY`, `SA`, `UTAH`, `WSH`; NFL `JAX`, `WSH`; NHL `UTAH`) are mapped, which also fixes `evaluate_market` and `compare_market_url` for those teams.

## [0.40.8]

### Added
- **nba, nfl, football: `get_player_game_log`.** The ESPN athlete gamelog that 0.40.7 added for WNBA, CFB and CBB, now for NBA, NFL and soccer. It takes the ESPN athlete id and returns the same rows: the game, `opponent`, `home_away`, `result`, `team_score` and `opponent_score` from the player's side, `season_type`, ESPN's `note` (a playoff round, `Super Bowl LIX`), and `stats` keyed by ESPN's stat names (`points`, `receivingYards`, `passingYards`, `totalGoals`, ...). NBA's `season` is the year the season ends; `get_nbastats_game_log` still reads stats.nba.com with NBA.com ids, which does not answer from datacenter IPs. Soccer requires `league_slug` (no default league) and returns only that league's matches, each dated, unlike `get_player_season_stats` (the last ~5 across competitions, undated); `result` can be `D`. Without a `season`, the soccer call reads ESPN's season for the player first and then asks for it, because ESPN's unseasoned answer can be partial.

### Changed
- **Game logs: `season_type` for play-in, playoffs and cups.** NBA's play-in tournament (`"2024-25 Play In Regular Season"`) is `playin`, a new value and filter, instead of regular season. Soccer playoff rounds (`"Eastern Conference Playoffs - Round One"`) are `postseason` instead of `other`. A league named for its season (`"2026-27 English Women's Super League"`) is `regular` instead of `other`. A cup inside a league's log (`"2026 NWSL Challenge Cup"`) stays `other`, only in `all`. WNBA, CFB and CBB rows are unchanged.

## [0.40.7]

### Added
- **wnba, cfb, cbb: `get_player_game_log`.** One player's season, game by game, from ESPN's athlete gamelog in one request. Each row has the game, `opponent`, `home_away`, `result`, `team_score` and `opponent_score` from the player's side, `season_type`, ESPN's `note` (bowl or tournament round), and `stats` keyed by ESPN's stat names, so a college quarterback's `passingYards` and `rushingYards` stay apart. `season_type` is `regular` (default), `postseason`, `preseason` or `all`, and `sort_by`, `descending`, `limit` and `fields` shape the rows as in the NBA, MLB and NHL game logs. Bad arguments, an unknown player and unknown columns return text errors. No existing output changes.

## [0.40.6]

### Changed
- **`get_leaders` returns 10 leaders per category by default.** ESPN names each leader only by a link, one request per athlete, so a call made 175 to 251 requests. NFL, NBA, WNBA, NHL and MLB `get_leaders` take a new `limit` (CLI `--limit`); pass `limit=25` for the old depth. Team names come from one league-wide request, so NFL leaders now take 109 requests and NBA 91. CBB `get_futures` drops from 131 requests to 12.
- **cbb: BPI `win_pct` is renamed `conf_title_pct`.** The column is ESPN's chance to win or tie the conference title, not a win percentage.
- **nhl: box-score `SOG` is renamed `shootoutGoals`.** ESPN sends shootout goals under that label, not shots on goal.
- **cfb, cbb: `get_schedule` with only a season returns an error** that points to `get_team_schedule`, as NFL already does. ESPN returns only a slice of a college season, so the old answer was silently incomplete.
- **injuries: players listed as `Active` are left out.** ESPN's NFL feed lists about 600 players already cleared to play.

### Fixed
- **standings: ESPN's renamed stats.** Last ten games, division record, NHL regulation wins and goal difference are read again in NBA, NHL, WNBA and MLB standings.
- **summaries: team logos and records.** Team `logo` is filled in summaries and team schedules in all seven ESPN leagues (ESPN sends `logos[].href` there), and summary `record` reads like `11-3` instead of ESPN's raw list.
- **scoreboards: `season` and `day` for a dated slate.** ESPN sends the season only in `leagues[0].season` for an explicit date. CFB and CBB rankings report `season` and `week` from `latestSeason`/`latestWeek`.
- **leaders: `rank`.** ESPN's leaders carry no rank, and every rank was empty. It is the leader's position.
- **mlb: game summary team stats.** ESPN groups them now; `team_stats` holds 59 batting, 77 pitching and 35 fielding stats per team, keyed by ESPN's stat name. Player groups read `type`.
- **wnba: season schedule.** `get_schedule` with a season returns every game (374) instead of ESPN's default 100.
- **nba: `get_event_summary`.** The event carries its name, short name, venue and odds.
- **play-by-play: placeholder coordinates.** NBA, WNBA and CBB plays drop ESPN's `-214748340` placeholder shot coordinates.
- **football: event summary venue and lineup formation.**
- **golf: player date of birth, status and birthplace.**
- **tennis: past winners and player country.** ESPN's new `previousWinners` shape and `citizenshipCountry` are read.
- **cricket: match status and note.** ESPN's status sends `state` and moves the note to `summary`; both are read.
- **box scores: jersey number.** Box-score player rows keep `jersey`.

## [0.40.5]

### Added
- **nba: `get_event_summary`.** One game as its scoreboard event plus its play-by-play, from a single ESPN summary read that never consults the live CDN, so the shape is the same before, during and after a game. `--format machina-canonical` accepts it through the NBA adapter and requires the new `--start-time-precision` flag (`minute`, `second` or `fractional_second`), which every other command refuses. Other NBA commands are still refused by name in canonical mode, and no existing output changes.

### Fixed
- **news: team news in six leagues.** `get_news(team_id=...)` in NBA, NHL, MLB, WNBA, CFB and CBB read `teams/{id}/news`, which ESPN answers with `{}`, so every team returned 0 articles. It now reads the league feed with `news?team={id}` and keeps the articles tagged with that team, as NFL already did.
- **schedule: broadcasts and records from team schedules.** `get_team_schedule` events carry `broadcasts` and each competitor's `record` in all seven ESPN leagues. The schedule sends them as `media.shortName` and `record[].displayValue`, not the scoreboard's `names` and `records[].summary`, and both shapes are read now. A schedule record is the team's record after that game, NHL's reads like `1-0-0, 2 PTS`, and MLB schedules carry no record. Scoreboard output is unchanged.
- **injuries: athlete ids and injury types.** `get_injuries` records take `athlete_id` from the player-page links when ESPN's feed sends no `athlete.id`, or an empty one. Only `/player/` links count, so a team link can never supply the id. `type` reads `details.type` (for example `Toe`) and falls back to the previous field.
- **nfl: `get_leaders` defaults to the current season.** Without `season`, it read ESPN's all-time career leaders. It now reads the current regular season, and steps back a year while ESPN does not serve that season yet. A named season is never substituted.
- **cbb: standings stay on the season in progress.** CBB standings repeat `wins`/`losses` for each split, and the last pair hid games already played, so `get_standings` fell back to the previous season. The first pair, the season total, is read now.
- **mlb: roster `bats_throws`.** It read NHL's `hand` field and was always `""`. It is built from ESPN's `bats` and `throws`, for example `L/R`, or `B/R` for a switch hitter.
- **nba: tool descriptions.** `season` says it is the year the season ends and can be omitted, `team_id` says to get it from `get_teams` instead of guessing, and the scoreboard says it carries team scores only, with player stats in `get_game_summary`.

## [0.40.4]

### Added
- **football: Liga MX head-to-head and local Elo.** `get_head_to_head` and `get_team_strength` now cover Liga MX, read from football-data.co.uk's all-seasons "extra leagues" file (`new/MEX.csv`, 2012/2013 onward). Each season is re-shaped into the mmz4281 CSV the existing H2H and Elo code reads, so outputs keep their shape. Liga MX seasons turn over in July (`start_month`), not August. Liga MX strength is rated by local Elo directly (`source: "local-elo"`, with a `fallback_reason` that says ClubElo does not cover the league instead of reporting an outage), and `get_match_forecast` points Liga MX callers to `get_team_strength`. Name overrides map "León" to `Club Leon` (not the defunct Leones Negros) and "Atlético de San Luis" to `Atl. San Luis`. Liga MX results carry no shots/corners in this source.

### Fixed
- **cbb: BPI reads follow every page.** `get_power_index`, `compare_teams` and `get_tournament_projections` read ESPN's `pagination.pages` instead of `pageCount`, a key ESPN does not send, which stopped every read after the first page. A `team_id` lookup now finds teams ranked past the first page, `compare_teams` works for any two teams, projections return the full 68-team field, and `page_count` reports ESPN's page count.

## [0.40.3]

### Fixed
- **nba: game dates on the league calendar.** `get_scoreboard`, `get_schedule` and `get_team_schedule` events add `game_date` (YYYY-MM-DD), the start time's date in US Eastern time; `start_time` stays UTC, where a 7:30 PM ET game on Nov 2 reads `2026-11-03T00:30Z`. When ESPN leaves `day` empty for an explicit `date`, `get_scoreboard` reports that date instead of `""`.
- **nba: play-by-play names its teams.** `get_play_by_play` (ESPN path) adds `teams`, the `home` and `away` sides' `id`, `abbreviation` and `name`, and each play adds `team`, the acting team's abbreviation, so `home_score`/`away_score` and `team_id` read without a second lookup. G League play-by-play shares the normalizer. Existing fields are unchanged.
- **betting: non-finite inputs are rejected.** Odds, probabilities and line values that are NaN or infinite return an error across the calculations instead of a misleading result.
- **f1: events resolve by circuit name.** A circuit name such as "Monza" resolves to its event when exactly one event ran there that season.
- **skills: shorter routing descriptions.** The ESPN API, football-data and ProphetX skill descriptions are trimmed, with their routing guardrails kept and description lengths validated.

## [0.40.2]

### Fixed
- **markets: unified schedules keep observed scores.** `markets.get_sport_schedule` now carries each home and away competitor's `score` from the sport scoreboard for NBA, NFL, MLB, NHL, WNBA, CFB and CBB. A score of `0` (or `"0"`) stays as sent, and a score the scoreboard does not provide is `null`. Market coverage, matching and prices are unchanged.

## [0.40.1]

### Fixed
- **polymarket: date- and timezone-correct `get_todays_events`.** Events are kept by game kickoff (event `startTime`, else a consistent market `gameStartTime`) on `date` (YYYY-MM-DD, default today) in `timezone` (IANA, default `UTC`), never by listing date. Each call reads one bounded provider page (`limit` up to 100, validated `offset`); `limit`, `offset`, `date`, `timezone`, `compact` and `sports_market_types` are validated, and a malformed provider page is an error, never an empty day. Markets known to be closed, inactive or not accepting orders are dropped; `sports_market_types` keeps one exact market type.
- **polymarket: honest coverage.** Responses report `scanned`, `truncated` and `next_offset` for a full page, `unknown_start` for events without a usable kickoff, `unknown_market_state` for missing market or order flags (status `unknown`), and `complete` only when the page proves the date's full listing. An empty result is not "no games" unless `complete` is true.
- **polymarket: opt-in `compact` output.** `compact=True` keeps identity, kickoff, status, order flags, outcomes and token IDs without descriptions; the default output is unchanged.
- **polymarket, markets: broad listings keep future fixtures.** `get_sports_events` accepts `sport`, resolved to its league series (unknown codes and a conflicting `series_id` fail instead of widening to every sport), with no date filter. `markets.match_markets` and UCL counterpart discovery use it, so upcoming games are no longer dropped by the date-scoped read.

## [0.40.0]

### Added
- **gleague: NBA G League data** (#199). 19 read-only commands from three sources that are never mixed within a command: ESPN (`basketball/nba-development`) for scores, standings, current rosters, team schedules by phase (Tip-Off Tournament, regular season, playoffs), game summaries, play-by-play and news; NBA Stats (`LeagueID=20`) for NBA-shaped game logs, careers, team stats, shot charts, play-by-play, advanced box scores and leaders; and the G League CDN (cdn-gleague.nba.com) for box scores and play-by-play. ESPN and official NBA.com ids are not interchangeable. Official game ids are validated for the G League; NBA.com player ids may be shared across leagues. Nothing falls back to an NBA path. There is no G League live scoreboard. Access: stats.nba.com is undocumented and throttles by client and volume, and a CDN refusal (e.g. 403/429) is returned as an error with no ESPN fallback. The `nba` module is unchanged.
- **storefront: `sports-skills storefront [--json]`** (#195). Read-only discovery of the Machina Agent Storefront manifest. It never signs, pays, POSTs, follows redirects or uses credentials, and refuses to run when `SPORTS_SKILLS_REPLAY` is not `off`.

### Fixed
- **espn: current season defaults for NBA, NHL and CBB** (#197). Leaders, futures, team stats and player stats use the ending year of the season in progress, advancing in October. Explicit seasons still win; NFL, CFB, MLB and WNBA behavior is unchanged.

### Docs
- **tennis: API reference matches the callable parameters** (#198). `get_scoreboard` documents optional `tour` and `date`, including both tours when omitted; `get_player_info` no longer advertises an unsupported `tour` argument.

## [0.39.0]

### Added
- **football: Italian Serie B.** Register `serie-b` with ESPN `ita.2` and football-data.co.uk `I2`, including standings, schedules and historical head-to-head coverage.
- **nfl, cfb: situation and source times on each play.** Plays add `sequence_number`, `is_penalty`, `start` / `end` down-distance-field-position (`null` when ESPN sends none; a 0 stays 0), and ESPN's `wallclock` and `modified`. The response adds `game_state` and `retrieved_at`.

### Fixed
- **football: team-name matching.** Require containment to start at a word boundary, including punctuation, so `Remo` does not match `Cremonese` while `Glimt` still matches `Bodo/Glimt`.
- **nfl, cfb: play-by-play now includes the drive being played.** `get_play_by_play` read only ESPN's `drives.previous` and ignored `drives.current`, so during a game the plays of the drive in progress were missing until the drive ended, and a summary carrying only `current` returned no drives. Drives and plays are now merged by ESPN ID (never by description or clock): a drive repeated in `previous` and `current` appears once, a revised play keeps its most recently `modified` copy, and the drive in progress is flagged `is_current` with `current_drive_id` at the top level. Plays with missing or null IDs remain distinct.
- **espn: live game summaries are no longer cached for five minutes.** `espn_summary` now caches a game in progress (`state: in`) for 10 seconds; finished and scheduled games keep 5 minutes. Each summary records `retrieved_at`, the time sports-skills received it, separately from ESPN's own play times. Malformed competition containers no longer raise during game-state extraction.

## [0.38.0]

### Added
- **gemini: read-only Gemini Predictions data.** Four credential-free commands (`get_events`, `get_event`, `search_markets`, `get_todays_events`) cover public sports events for nba/wnba/nfl/cfb/mlb/nhl/epl/laliga/mls/ligamx/ufc/f1/golf. Contract prices are 0-1 cached snapshots, not executable quotes; missing prices are `null`. GET only, no credentials, redirects refused, 403/429 reported without retries. Bounded scans report `truncated` and `warnings`.
- **markets: Gemini as a provider.** Gemini joins search, today's dashboard (NBA/WNBA/NFL/CFB/MLB/NHL) and `normalize_price`. Comparison includes Gemini for NBA only until settlement equivalence is verified elsewhere; `compare_market_url`, `get_market_price` and `get_price_history` do not support Gemini.

### Fixed
- **gemini: resilient event search.** Malformed event titles no longer fail the full search; participant-name matching and unaffected results remain available (#194).

## [0.37.2]

### Fixed
- **markets: UCL game links.** Resolve Polymarket sports/event URLs and Kalshi `KXUCLGAME` URLs to the exact ESPN fixture. Preserve home, draw and away reference prices with explicit regulation-time settlement. Reject mismatched rules and duplicate contract identities. Report missing prices and incomplete searches as partial coverage.
- **polymarket: bounded UCL discovery pagination.** Add an optional validated `offset` to `get_todays_events` and complete bounded counterpart discovery before declaring a unique match. Prices remain non-executable references, not settlement-equivalence or arbitrage claims.

## [0.37.1]

### Fixed
- **nfl: broken NFLverse providers are reported, not hidden.** An installed `nflreadpy` or `nfl_data_py` that fails on a nested import now returns an error naming the provider and the import failure instead of falling through to the other backend or claiming nothing is installed. The `nfl_data_py` fallback is used only when `nflreadpy` itself is genuinely absent. The missing-backend message gives an install command for the running interpreter (`<python> -m pip install sports-skills[nfl]`), quoted for the platform's shell.

## [0.37.0]

### Added
- **novig: credential-free public exchange data** (#187). Eight read-only commands cover events, markets and order books. Ordinary Requests uses a bounded timeout and never sends netrc credentials; redirects, 403 and 429 fail without retries. Two-outcome derived asks are cached reference snapshots, not guaranteed fills.
- **markets: compare a market link** (#187). `compare_market_url` accepts supported Kalshi and Polymarket full-game two-way moneyline URLs for nfl/nba/mlb/nhl/wnba/cfb/cbb. URLs are parsed, never fetched; ambiguous identities and unsupported markets are refused. Novig and ProphetX input URLs and EPL three-way markets are not supported.
- **markets: per-side reference comparison** (#187). Novig joins comparison/search/today; `side_prices` and `lowest_reference` expose admitted home/away references without extra provider calls. Coverage varies by event. Prices are not fee-adjusted, executable quotes or proof of settlement equivalence.

### Fixed
- **markets: wrong-game prices** (#187). Novig and ProphetX require exactly equal scheduled instants after timezone normalization. Missing timestamps, schedule drift and ambiguous identical-time candidates abstain rather than mixing adjacent games or doubleheaders.
- **polymarket: search filtering** (#187). Exclude closed/inactive nested markets, deduplicate before limits and prevent sport searches from being filled with unrelated markets.
- **markets: Kalshi browsing and numeric schema** (#187). Reuse multi-series sport search; declare scalar price and fee parameters as numbers.
- **site: Novig quickstart** (#187). Register the actual Novig CLI module rather than falling back to football examples.

### Docs
- **world-cup: standalone ZeroClick discovery** (#185, #186). Credential-free discovery links to existing hosted offerings; companion skills are optional and spending still requires explicit approval.

## [0.36.0]

### Changed
- **nfl schedules now expose their coverage and reject unsafe season-only queries.** `get_schedule(season=…)` previously returned a truncated, season-mixed scoreboard window. It now requires `week` with `season`, sends explicit regular/postseason semantics, and schedule responses add a `coverage` block that never claims completeness. Injury records also expose provider-native versus unresolved identity and preserve every unresolved record instead of inviting name-only assumptions (#183).

### Fixed
- **football: season schedules left out upcoming fixtures** (#182). ESPN team schedules return only played matches, so a season in progress lacked its remaining fixtures. They are now added from ESPN's `fixture=true` feed, after results, so a played match is never replaced. That feed ignores `season`, so a fixture is kept only when at least one season marker is present and every available marker matches the requested season; a feed for another season is skipped.
- **schema probe: no checked source no longer reads as "no drift"** (#180). The nightly schema check (`scripts/nightly_improve.py`) now reports `inconclusive` when no source could be checked and `baseline_error` when the reviewed baseline is missing or invalid, with checked / failed / inconclusive counts. The reviewed `scripts/schema_baseline.json` is never modified by the job; new sources are proposed in the report for review.

### Added
- **nfl: `get_fantasy_trending`** (#178). Players trending in Sleeper fantasy adds or drops (`trend_type` `add` / `drop`, `lookback_hours` 1-168, `limit` 1-100), from Sleeper's public API, no key. `count` is Sleeper's add/drop tally for the window: popularity, not a projection or betting edge. Players carry `sleeper_player_id` (not an ESPN id), with name, team and position from Sleeper's player catalog and `name_resolved: false` where it has no match.
- **tennis: `get_wta_entry_list` and `get_wta_player_results`** (#179). The entry list (singles players and doubles teams) for one WTA tournament edition, and a player's most recent matches, newest first (`limit` 1-200, optional `year`; a bounded window, not full history). Both take native WTA ids, not ESPN ids.

### Docs and site
- **espn-api is a reference skill, not runtime coverage** (#175, #176). README and catalog copy say the prompt-only `espn-api` skill has no CLI command or Python module, returns raw provider-native ESPN JSON, and its league-slug list is a reference inventory, not integrated leagues.
- **site** (#177, #181). The site build workflow can be run by hand (`workflow_dispatch`), and sports-skills.sh has a redesigned site. Neither changes the Python package.

## [0.35.0]

### Changed
- **nba / nhl / mlb: `get_schedule(season=…)` without a `date` is now an error** (#159). ESPN's scoreboard has no season filter: it ignored `season` and returned the next game day, so `nba.get_schedule(season=2026)` and `season=2025` both answered with a 2026-27 preseason game. The error says so and points to `get_schedule(date=…)` for a day and `get_team_schedule(team_id, season)` for a season. With a `date`, the request is unchanged.
- **nba: `get_nbastats_shot_chart` `game_date` is now `YYYY-MM-DD`** ([#160](https://github.com/machina-sports/sports-skills/issues/160)). stats.nba.com's shotchartdetail sends `"20241122"` while its game logs send `"2024-10-22"`, so shots could not be joined to games on the date. Shot rows now read `"2024-11-22"`, the same format as `get_nbastats_game_log`. Code that parsed the eight-digit form must change.
- **cfb / cbb: `get_ncaa_schedule` rows have a new shape** ([#165](https://github.com/machina-sports/sports-skills/issues/165)). The GraphQL schedule query (see Fixed) lists date ranges and counts, not the old feed's rows.
- **cfb / cbb: `get_ncaa_scoreboard` `home_conference` / `away_conference` are conference slugs** (#165). Before: the display name (`"MAC"`). After: the slug (`"mac"`, `"sun-belt"`). The GraphQL scoreboard carries no conference name. Every other row value keeps its old format: `start_date` `"11-19-2024"`, `start_time` `"07:00PM ET"` (or the source's `"TBA"`), scores as strings, `null` before kickoff.

### Fixed
- **mlb: standings `run_diff` was the per-game average** (#159). It read ESPN's `differential` (`"+0.9"` for the 2026 Yankees), which is runs per game; it now reads `pointDifferential`, the season total (`"+138"` = 739 scored − 601 allowed), falling back to `differential` when ESPN omits it.
- **wnba: team schedules mixed preseason, exhibitions and playoffs with the regular season, with no way to tell them apart** (#159). ESPN's WNBA `teams/{id}/schedule` returns every game by default (Atlanta 2025: 44 regular, 3 postseason, 2 preseason). Schedule and scoreboard rows in all seven ESPN leagues now carry `season_type` (`preseason` / `regular` / `postseason` / `playin`, from ESPN's `seasonType` or `season.type`), and WNBA `get_team_schedule` takes the same optional `season_type` filter as NBA/CFB/CBB (`all` = regular + postseason). Omitted, the WNBA request is unchanged.
- **cfb / cbb docs: wrong conference ids** (#159). The CFB table gave the Big Ten as group 9 and the Pac-12 as 15. ESPN's ids are 5 (Big Ten), 9 (Pac-12) and 15 (MAC), so a Big Ten standings request returned the two-team 2025 Pac-12. The CBB table gave the West Coast Conference as 26, which is the SWAC; it is 29. The CFB table also lists FBS Independents (18). The `get_standings` docstring's examples are corrected too.
- **cfb / cbb: `get_rankings(season, week)` returned no polls** ([#159](https://github.com/machina-sports/sports-skills/issues/159)). The site API answers a week with that week of the *current* season and nothing for any other, so `cfb.get_rankings(season=2025, week=5)` was empty. A season plus a week is now read from ESPN's core API (the poll list, each poll, and the team list to name the ranked teams), so 2025 week 5 gives Ohio State first at 3-0. The output shape is unchanged, and `week` alone or `season` alone makes the same request as before.
- **nba / nfl / mlb / nhl / wnba / cfb / cbb: schedule and scoreboard rows add `start_ts`** ([#152](https://github.com/machina-sports/sports-skills/issues/152)), the `start_time` instant as epoch seconds (`null` without a date), as MLB Stats, NHL Stats and openfootball rows already have. ESPN's scoreboard, team-schedule and summary payloads carry no venue time zone, so these rows have no `venue_timezone`.
- **nba / nfl / mlb / nhl / wnba / cfb / cbb: offseason `get_standings()` returned next season's empty table** ([#153](https://github.com/machina-sports/sports-skills/issues/153)). Between seasons ESPN's default standings are the upcoming season, so `nba.get_standings()` on 2026-09-25 gave `season: 2027` with every team `0-0`, and NHL gave preseason records. With no `season`, a table whose regular season has not started (by ESPN's dates, a preseason table, or no team with a win or loss) is replaced by the previous season's, and the response adds `defaulted_from: 2027` and a `note`. An explicit `season` is always returned as asked. Every response now carries `season_type` (`preseason` / `regular` / `postseason`) and `season_status` (`not_started` / `in_progress` / `complete`, from ESPN's regular-season dates). `season` is now the tables' own season when none was requested: MLB reported `2027` over the finished 2026 tables.
- **mlb: `get_mlbstats_player_stats(player_id=…)` put the id in `player`.** `player` was `"660271"` when called with an id. It now takes the name from the splits MLB returns (`"Shohei Ohtani"`); it stays the id only when MLB returns no splits (#160).
- **mlb: `get_mlbstats_schedule` with a postseason `game_type` on another date returned nothing and gave no hint.** `game_type="worldseries"` with `date="2024-07-10"` still returns no games, but now with a `warnings` entry naming the game type and date, and saying to drop `game_type` or pass `team` + `season` with it to list the round's dates (#160).
- **nba: `per_mode="per_36"` got HTTP 400.** `get_nbastats_team_stats` and `get_nbastats_player_career` sent `PerMode=Per36Minutes`, which stats.nba.com rejects. They now send `Per36`, which it accepts (#160).
- **nba: `get_live_boxscore` fell back to ESPN with the NBA game id.** When cdn.nba.com answered 403, the ESPN summary was requested with `0022400001`, which ESPN cannot resolve. The NBA id is now mapped to its ESPN event id (date and teams from stats.nba.com's `boxscoresummaryv3`, then the ESPN scoreboard for that date: `0022400001` is ATL @ BOS on 2024-11-12, ESPN `401703370`). If the mapping fails, an error gives the CDN failure and the reason, and points to `get_scoreboard` plus `get_game_summary`. `get_live_playbyplay` had the same fallback and is fixed the same way. An ESPN event id is still passed straight to ESPN (#160).
- **nhl: play-by-play blocked-shot rows did not match the box score.** On a `blocked-shot` event the NHL's `eventOwnerTeamId` is the shooting team (checked live on games from 2024 to 2025), while the box score's `blockedShots` credits the defender. `team_id` and `player` stay the shooter's, and blocked-shot rows gain `blocking_player` and `blocking_team_id`. Counting blocks by `blocking_team_id` matches the box score (#160).
- **f1: `get_pit_stops` dropped every stop outside 15-60 s** (#161). At Monza 2026 it returned 9 stops although the race had 30 stint changes (52 tyre stints over 22 drivers). The other 21 were tyre changes during the lap-3 red flag, whose pit-lane time covers the whole stoppage (about 1840 s). Every pit entry followed by a pit exit on the next lap is now listed, and each stop has `red_flag` (the in-lap's TrackStatus shows a red flag). Red-flag stops count in `total_stops` but are left out of `team_summary`. A pit entry with no exit (a retirement) is still not a stop. `duration_seconds` is pit-lane time (pit entry to pit exit), not stationary time, which FastF1 does not provide, and the response now says so with `duration_type: "pit_lane_time"`.
- **f1: `get_race_results` had `fastest_lap: false` and an empty `fastest_lap_time` for every driver** (#161). FastF1's results frame has no `FastestLapTime` column (only the old Ergast backend had one). Each driver's best timed lap, with deleted laps excluded, now comes from the session laps, so Monza 2026 gives Antonelli `fastest_lap: true` at `1:23.504`.
- **f1: `get_session_data` metadata was wrong** (#161). FastF1's `session.event` is a pandas Series, so `.name` returned its row index: `event_name` was `14` for the 2026 Italian GP, while `event_date`, `session_type` and `track_name` were always "Unknown". They now come from the event's `EventName`, `EventDate` and `Location` and the session's name (`"Italian Grand Prix"`, `"2026-09-06"`, `"Race"`, `"Monza"`). New fields `round` (13) and `session_date` give the round number and the session's local start time from `Session*Date`, which matters for sprints (the Chinese sprint is `2026-03-14T11:00:00+08:00`, a day before the Grand Prix).
- **polymarket: `search_markets("2026 Men's US Open")` found nothing** (#162), while `"US Open"` found the markets. The event title is `2026 Men’s US Open Winner (Tennis)` with a curly apostrophe, and the slug drops it (`2026-mens-us-open-winner-tennis`), so a typed `Men's` matched neither. Apostrophes are now ignored on both sides, so `Men's`, `Men’s` and `Mens` all match. Multi-word queries still require every word (#120).
- **kalshi: the `KXATP-26-` tickers in the US Open are Kalshi's own** (#162). Event `KXATP-26USO` holds 13 markets such as `KXATP-26-SHA` (Denis Shapovalov) beside `KXATP-26USO-SIN`, and `get_market("KXATP-26-SHA")` resolves upstream, so the SDK passes them through unchanged. The skill docs now say to group markets by `event_ticker`, never by parsing the ticker.
- **football: `get_event_summary` fetched La Liga / Bundesliga summaries twice** ([#163](https://github.com/machina-sports/sports-skills/issues/163)). Without a league hint the event is probed under each league, `eng.1` first, and ESPN serves any soccer event under any league path, so Real Madrid at Atlético Madrid (401882865) was fetched, and recorded, under `eng.1` and again under `esp.1`. The probe's answer is now kept under the league it names, so one request is made.
- **football: the timeline dropped stoppage time** (#163). ESPN's clock `"45'+3'"` became `minute: 45` with the `+3` lost. Entries gain `added_time` (`3` here, `0` outside stoppage time); `minute` and the order are unchanged.
- **golf: `get_schedule` downloaded every event's full field** (#163). The season calendar comes with any scoreboard response, so the request now adds `limit=1`: 13 KB instead of 26 MB for the 2026 PGA season, with the same 49 tournaments.
- **golf: unplayed rounds had `strokes: 0`** (#163). A missed-cut round (`"-"`) now has `strokes` / `total_strokes` `null`. Round rows in `get_leaderboard` and `get_scorecard` gain `holes_played` (holes in ESPN's card, `null` when it sent none), because a withdrawal's round keeps only the holes played: Collin Morikawa's 2026 PLAYERS round 1 is `4` strokes, `"E"`, after one hole.
- **golf: `recent_tournaments` was grouped by tour, not ordered by date** (#163). ESPN lists PGA Tour events, then DP World Tour events, so Rory McIlroy's September BMW PGA Championship came sixth, after his July Open. The list is newest first now.
- **tennis: `get_calendar` refetched the full-year scoreboard on every call** (#163). ESPN has no light tennis calendar (`dates=2026` is 19 MB for the ATP and 25 MB for the WTA, `limit=1` keeps one tournament, the core API returns only refs), so the result is cached for 6 hours per tour and year. ESPN publishes no per-match tennis statistics (aces, double faults): scoreboard `statistics` are empty and the stats endpoint returns "No competitor stats found" even for the 2026 Wimbledon final. The skill docs say so.
- **cricket: Cricsheet season stats counted super overs** (#163). `get_player_stats` now skips super-over innings, as official records do, and each `get_match_deliveries` innings carries `super_over` (true for innings 3 and 4 of IPL 2017 match 1082625, Gujarat Lions v Mumbai Indians).
- **volleyball: unscheduled and cancelled matches leaked their title prefix into `home_team`** ([#164](https://github.com/machina-sports/sports-skills/issues/164)). Nevobo titles a match with no date yet `": VCN DS 2 - Sport Pride US DS 1"` and a cancelled one `"Vervallen: 19 sep 12:10: Lycurgus L3 2 - LSV L3 1"`, so `home_team` came out as `": VCN DS 2"` or `"Vervallen: 19 sep 12:10: Lycurgus L3 2"`. Both prefixes are stripped, an undated row has `date: null` instead of no `date` key, and every schedule/result row gains `status` from the feed (`gepland`, `gespeeld`, `vervallen` = cancelled).
- **volleyball: club feeds listed intra-club matches twice** (#164). A match between two teams of the same club (LSV L3 1 - LSV L3 2) appears once per team in `get_club_results` / `get_club_schedule`; rows are now deduplicated by the feed's match link.
- **xctf: `get_meet_results` marks were decoy columns and `score` was the wind** (#164). TFRRS pads every event with hidden decoy TIME/MARK columns (hidden by a per-event `<style>` block), and the parser also dropped empty cells before reading columns by position. At the 2026 NCAA East First Rounds, Kanyinsola Ajayi's 100 m semifinal had `marks` of six times and `score` `"0.7"` (the wind); it now reads `marks: ["9.84"]`, `wind: "0.7"`, `score: null` (no team scoring at that meet). Columns are matched by header, so relay rows have `team` and a new `athletes` list instead of the team in `name` and the runners in `year`, and DNF/DQ/FOUL rows (empty place) no longer shift one column. `score` is the SC column only, `conversion` holds the imperial field mark, and decathlon `marks` is the points total.
- **xctf: athlete profiles dropped meets dated like `Apr  3- 4, 2026`** (#164). The date pattern missed the padded single-digit range, so the meet was skipped and a PR could match no result (Jane Hedengren's 10,000 m 30:46.80 at the Stanford Invitational). Such dates are read and tidied to `Apr 3-4, 2026`, on profiles and meet pages.
- **esports: `get_leagues` returned the oldest leagues** (#164). OpenDota's `/leagues` serves old ids first (212, 214, 2840, ...), so `limit` kept leagues from years ago. Leagues are sorted newest first by `league_id` before `tier` and `limit` apply (65019 BanglaGamer Dota 2 Championship first on 2026-09-29).
- **esports: `get_lol_tournaments` never succeeded** (#164). Leaguepedia has been answering Cargo queries that carry `order_by` with its in-band `ratelimited` body, and this command always sorted by `DateStart DESC`. It now asks for tournaments starting since the first of the month two months back (from 2026-07-01 on 2026-09-29; the bound moves monthly so replay keys stay stable), up to 500 rows, and sorts newest first itself.
- **esports: `lol_cargo_query` row keys had spaces** (#164). Cargo returns `DateTime_UTC` as `"DateTime UTC"`; keys now use the underscore names that were requested.
- **cfb / cbb: `get_ncaa_scoreboard` and `get_ncaa_schedule` served a frozen feed** (#165). They read `data.ncaa.com/casablanca`, which stopped updating (football on 2025-08-29, so every later 2025 game stayed `pre` with no score; basketball in early 2025) and returns `NoSuchKey` for 2026, the FCS playoffs and recent dates. Both now use the NCAA GraphQL scoreboard and schedule queries that ncaa.com itself uses (2025 week 10: 54 `final` games; 2026 and FCS playoff weeks resolve). Scoreboard rows keep their keys and value formats, except the conference fields and the schedule rows (see Changed).
- **cfb: Army-Navy 2025 "No game found"** (#165). The casablanca scoreboard listed it under a stale id (6455327) that the game endpoints no longer know. The GraphQL scoreboard gives the current id (6458979), and "No game found" now says ids are reissued and to take one from `get_ncaa_scoreboard`.
- **cbb: `get_ncaa_bracket(year=2020)` returned 67 TBA placeholder games as a success** (#165). A bracket in which no game has teams is now an error; for 2020 it says the tournaments were cancelled (COVID-19), otherwise that the field has not been announced.
- **cfb: `get_ncaa_scoring_summary` field goals had no distance** (#165). The NCAA summary text is "Smith,Garrison Field Goal is good."; the distance exists only in the play-by-play ("field goal attempt from 43 yards GOOD"). Each made field goal now carries `distance_yards` from the play-by-play (one extra request, only when the game has field goals), or `null` if no attempt matches. If the play-by-play request fails, the summary is still returned, with a `warnings` entry.
- **metadata: TheSportsDB 429s** (#165). The free key returns HTTP 429 from the 31st request in a minute and then locks out for about 2 minutes (`Retry-After: 119`), but the limiter allowed about 300 requests a minute, retried 429s after 1-2 s, and reported "Request failed after 3 attempts". The limiter now allows 30 a minute (bursts of 5), cache hits no longer wait on it, and a 429 (upstream, or the limiter running out of tokens) is returned at once as an error with `status_code: 429`, the wait time and the `rate_limited` `upgrade` hint.

### Added
- **nba: standings `neutral_record`** (#159). ESPN's home and road records leave out neutral-site games (NBA Cup knockout games in Las Vegas, international games), so the Knicks' 30-10 home and 22-19 road added up to 81 of their 82 games. Each entry now carries `neutral_record` (overall − home − road, `"1-0"` for the 2025-26 Knicks; `""` when a record is missing). Seven teams played at a neutral site in 2025-26.
- **nfl: `get_teams` names each team's `conference` and `division`** (#159), from ESPN's `groups` resource (one more request). If that request fails, both are `""` and the teams are still returned.
- **nfl: `season` on `get_scoreboard`** (#159). `get_scoreboard(week=N)` only reached the current season; `get_scoreboard(season=2024, week=5)` now returns that week (14 games), postseason weeks 19-23 included. Omitted, the request is unchanged.
- **mlb: `venue_timezone` on `get_mlbstats_schedule` rows** (#160). The request now asks for `hydrate=venue(timezone)`, and each row carries the ballpark's IANA zone from `venue.timeZone.id` (Yankee Stadium: `"America/New_York"`), or `null` when MLB omits it.
- **nhl: `decided_by` on schedule rows and box scores** (#160). `status` is `OFF` for any final. `decided_by` is `gameOutcome.lastPeriodType`: `"REG"`, `"OT"` or `"SO"`, and `null` before the game ends. `status` is unchanged. Shootout scores are unchanged too: PHI at TBL on 2024-11-07 (1-1 after overtime) stays 2-1, the official score that the NHL's schedule, score and box-score feeds all report, because the shootout winner is credited one goal. `decided_by: "SO"` marks those games.
- **f1: `get_championship_standings` takes an optional `round`** ([#161](https://github.com/machina-sports/sports-skills/issues/161)). It sums races and sprints up to and including that round, so `round=2` of 2026 gives Russell 51 points (two Grands Prix plus the Chinese sprint's 8). Available in Python and as `--round` on the CLI; the response echoes `after_round` (`null` when omitted). A non-numeric `round` returns an error message.
- **kalshi: Formula 1 sport code `f1`** ([#162](https://github.com/machina-sports/sports-skills/issues/162)). `get_sports_config` had no F1 entry, so `search_markets(sport="f1")` and `get_todays_events(sport="f1")` returned "Unknown sport". `f1` now maps to the series found on Kalshi's `/series?category=Sports`: `KXF1` (drivers' champion), `KXF1CONSTRUCTORS`, and the per-Grand-Prix `KXF1RACE`, `KXF1RACEPODIUM`, `KXF1TOP5`, `KXF1TOP10`, `KXF1FASTLAP`, `KXF1TOPCONSTRUCTOR`, `KXF1POLE`, `KXF1H2H`, `KXF1RACESPRINT` and `KXF1SPRINTPOLE`.
- **golf: `event_id` and `date` on `get_leaderboard` and `get_scorecard`** (#163). Completed tournaments were unreachable: both read only the current scoreboard, which between events shows the next, unplayed one (empty `holes`). ESPN's golf scoreboard ignores an `event` parameter, so the event's start date is read from the core API and the scoreboard is requested for that day, picking the event by id (the Puerto Rico Open, not the Arnold Palmer Invitational played the same week). `date` alone (`YYYY-MM-DD`) returns that day's tournament. An unknown id or a malformed date returns an error message.
- **cricket: `scorecards[]` in `get_game_summary`** (#163). ESPN's `matchcards` hold only the latest innings and the summary takes no innings parameter, so a Test's first three innings were missing. `scorecards[]` rebuilds batting and bowling for every innings from the rosters' per-innings figures (India A v Australia A, 1535672: four innings). `matchcards` is unchanged. ESPN's scoreboard `date` does work within a series' current season; an earlier season (IPL 2025 on `8048`) returns no events, which the docs now say.
- **volleyball: optional `season` on `get_standings`, `get_schedule` and `get_results`** (#164). Nevobo lists earlier seasons' competitions, but their poules can no longer be queried (HTTP 400) and their RSS exports return 404, so only the current season exists upstream. `season` ("2026-2027" or 2026) is checked against the season Nevobo serves, and a past one returns an explicit message ("Season 2025-2026 is not available: Nevobo only serves the current season (2026-2027) ...") instead of the current season's data.
- **xctf: `sport="xc"` on `get_meet_results`** (#164). Cross-country meets live at `tfrrs.org/results/xc/{id}/{slug}` in their own id range, so XC id 28714 (Gans Creek Classic) on the track path returned the 2013 Greyhound Relays. `sport="xc"` reads the XC page: `team_scores` keyed by race name and one event per race with place, name, year, team, time and score. A track request whose returned meet shares no word with the slug carries a `warnings` entry suggesting `sport="xc"`.
- **esports: `less_than_match_id` on `get_pro_matches`** (#164). OpenDota's `/proMatches` has no date filter and returns the latest 100; pass the response's new `next_less_than_match_id` to page back to older matches. The skill docs also say to join Dota teams on `team_id`: the name-case differences between `proMatches` and `teams` are separate OpenDota records (`mouz` 161707 from 2013, `MOUZ` 9338413 now), not one team spelled two ways.
- **nba: player game logs in `get_nbastats_game_log`** ([#150](https://github.com/machina-sports/sports-skills/issues/150)). `player_or_team="player"` returns stats.nba.com's player rows (every player's games, 26,306 rows for 2024-25; narrow with `team` or the shaping params). `player="LeBron James"` (or `"2544"`) returns one player's games from `playergamelog`, a few KB instead of about 5 MB: 70 rows for 2024-25, such as `0022401185` on 2025-04-11, `LAL vs. HOU`, `W`, 14 points. Player rows keep NBA.com's columns (`matchup`, `wl` the result) and add `opponent` and `home_away` parsed from `matchup` (`"LAL vs. HOU"` is `HOU`, `home`; `"LAL @ HOU"` is `HOU`, `away`; `null` if it does not parse). Omitted, the team log request and output are unchanged.
- **mlb: `stat_type="game_log"` on `get_mlbstats_player_stats`** (#150). It reads the Stats API's `stats=gameLog`, one split per game: 158 hitting splits for Shohei Ohtani (660271) in 2025, the first `game_pk` `778563` on 2025-03-18 away to the Chicago Cubs, `result` `W`, 2 hits. Game-log splits add `game_pk`, `game_date`, `game_type`, `opponent`, `home_away` and `result`. The command also takes `sort_by` / `descending` / `limit` / `fields`; other stat types return the same splits as before.
- **nhl: `get_nhlstats_player_game_log`** (#150). One player's games in a season from `/v1/player/{id}/game-log/{season}/{type}`, oldest first: 82 regular-season rows for Connor McDavid (8478402) in 2025-26, the last `2025021311` on 2026-04-16 at home to VAN, `W` 6-1 (`decided_by` `REG`), 0 goals and 4 assists. The game log has no scores, so `result`, `decided_by`, `team_score` and `opponent_score` come from each team's schedule (one more cached request per team). Takes `player_id` or `player`, `season`, `season_type` (`regular` / `playoffs`) and the shaping params.

## [0.34.0]

### Changed
- **markets: `evaluate_market` prices the chosen side from the order book and needs a fee** ([#137](https://github.com/machina-sports/sports-skills/pull/137)). It reads the executable ask (with positive depth) for the selected outcome only, never a bid, last trade, midpoint or the other outcome. A new `fee_per_contract` argument (Python and CLI) is passed to `betting.evaluate_bet`; without it the ask is reported and `evaluation` is `null` rather than computed as if trading were free. A ticker or `token_id` naming another team, another date, or a derivative market (first half, spread) is refused, not substituted.
- **markets: matchup discovery and `compare_odds` report per-source outcomes** (#137). Candidates are found through team aliases and then checked on both teams, the event date and full-game market identity; wrong-date, derivative-only and ambiguous candidates are rejected. Each source reports `ok` / `empty` / `error` / `unmatched`, the response carries `completeness`, validated Kalshi references now contribute, and arbitrage figures are marked `price_basis: "reference"` (not executable).
- **markets: only moneyline Polymarket markets join the `compare_odds` arbitrage pool** ([#120](https://github.com/machina-sports/sports-skills/pull/120)). Same-game props and totals had pushed `total_implied` to about 21.
- **futures: `get_futures` reports one sportsbook per market** ([#133](https://github.com/machina-sports/sports-skills/pull/133)). Once ESPN priced some markets with two books, each competitor appeared twice at different odds (the Lynx at both `+250` and `-110`). Only the book with ESPN's lowest `provider.priority` is kept, and each market gains a `provider` key. `limit` now bounds entries per market (`limit=10` had returned 18), and the reference docs give its real default of 10.

### Fixed
- **kalshi / polymarket: multi-word searches found nothing** (#120). `compare_odds` queries `"<away> <home>"` ("Orioles Rays"), whose words are never adjacent in venue titles, so both venues' sections were empty. A multi-word query now matches when every word appears (Polymarket: across title, description and slug).
- **football: `get_head_to_head` returned no meetings for clubs whose football-data.co.uk label differs** ([#127](https://github.com/machina-sports/sports-skills/pull/127)), e.g. `FC Koln`, `M'gladbach`, `Ein Frankfurt`, and it counted Paris SG's meetings for Paris FC. Names resolve once, through a new `fduk` override table and then fuzzy matching, and meetings match on the exact label. Each `teams[]` entry carries `resolved` plus `matched_as` or `reason`, and an unresolvable club gets its own message instead of "may not have shared a division". The ClubElo override for Paris FC could never be looked up and is fixed.
- **ESPN summaries: `pickcenter` moneylines** (#137) are read as one bookmaker's pair, with provider, line and game start time, for NFL, NBA, WNBA, MLB, NHL, CFB and CBB; null odds structures no longer raise.
- **nfl: team news** comes from the league feed filtered by team category tags, and a malformed feed is reported as an error rather than as no news (#137).
- **nfl extra on Python 3.10+ now installs `pandas`**, which nflreadpy needs to hand frames back as pandas (#137). Python 3.9 is unchanged.
- **f1: team and driver comparisons left out sprint points.** `get_team_comparison` and `get_driver_comparison` summed Grand Prix results only, like the standings did before #149. Their `points` now include the sprint sessions of the compared weekends (the whole season, or only the given `event`), and each team/driver summary carries `sprint_points`. `wins`, `podiums`, `races` and `per_race` points still count Grands Prix only.
- **metadata: `get_team_logo` returned a different team for a loose match.** It took the first result in the requested sport, then the first result of any sport, so "St. Louis Cardinals" could return Louisville's badge. It now uses the same name matching as `get_team_info` (#149), preferring a close match in the requested sport, then in any sport, and returns the same error naming what TheSportsDB offered when nothing is close.
- **Schedule start times: MLB Stats and NHL Stats dropped them, openfootball labelled local time as UTC** ([#152](https://github.com/machina-sports/sports-skills/issues/152)). openfootball kickoffs are the league's local time, so Liverpool v Bournemouth (2025-08-15, 20:00 BST) came out as `20:00:00Z`, an hour late. Each openfootball league now has a `timezone` in its config (capital-city time for the European leagues and Brazil, US Eastern for MLS, checked against ESPN kickoffs), and `start_time` is converted to UTC (`19:00:00Z`). Evening kickoffs in Brazil and MLS can now fall on the next UTC date (the daily fallback still filters on the local date). Where no time-zone database is available, the local time is kept with no `Z` and `start_ts` is `null`; Windows installs now pull in `tzdata` for this. `get_mlbstats_schedule` rows gain `start_time` (MLB `gameDate`) and `local_date` (`officialDate`; `game_date` stays the UTC date). `get_nhlstats_schedule` rows gain `start_time` (`startTimeUTC`), `venue_timezone` and `venue_utc_offset`. All three add `start_ts` (epoch seconds). No existing field is renamed or removed.
- **nfl / nba / mlb / nhl / wnba: standings entries had no division, no clinch flag, and an empty `conference_record`** ([#147](https://github.com/machina-sports/sports-skills/issues/147)). ESPN's default standings are conference tables with no division, so every group had `"division": ""`. The output shape is unchanged (same conference/league groups, same order); NFL, NBA, MLB and NHL `get_standings` make a second, `level=3` request and set a `division` on each team entry (e.g. `"AFC East"`). If that request fails, `division` is `""` and the standings are still returned. The WNBA has no divisions and makes no extra request. Each entry gains `clinch` (ESPN's `clincher`, e.g. `"z"`, `"y"`, `"x"`, `"e"`), and NFL, NBA and WNBA `conference_record` falls back to ESPN's `vs. Conf.` stat, as cfb/cbb already do.
- **nfl / nba / wnba / mlb / nhl / cfb / cbb: `get_team_schedule` scores were objects** ([#151](https://github.com/machina-sports/sports-skills/issues/151)). ESPN's `teams/{id}/schedule` sends each competitor's score as `{"value": 27.0, "displayValue": "27"}`, while scoreboards send `"27"`, and `_normalize_event` passed either through, so `score` changed type by endpoint. It is now always the string (`displayValue`), via `normalize_score` in `_espn_base`.
- **cricket: `get_game_summary` says what `series_id` is when ESPN returns nothing.** The bare "ESPN summary request failed" led agents to try match-like numbers as `series_id` (up to 10 guesses for one IPL final in Sports Agent Bench v1). The error now names both ids, says `series_id` is the series (league) id (e.g. 8048 for the IPL), not a match id, and points to `get_series`.
- **football: scored penalties were labelled `red_card`.** `_map_espn_event_type` matched `"red"` inside ESPN's `"Penalty - Scored"` before the goal check, so every converted penalty left the timeline as a red card (in a full Brasileirão season, 50 of them) and never as a goal. They are now `penalty_goal`.
- **football: `get_event_statistics` returned "0" for shots, passes, tackles and blocked shots.** The normalizer read `shotsTotal`/`completedPasses`/`tackles`/`shotsBlocked`, names ESPN's soccer boxscore does not emit (it uses `totalShots`, `accuratePasses`, `totalTackles`, `blockedShots` in every league checked). Both spellings are accepted now.
- **football: `shots_off_target` is derived as total − on target − blocked** (ESPN's `totalShots` includes blocked attempts), and a `displayValue: null` no longer raises inside the normalizer.
- **football: `get_player_season_stats` accepts the sports-skills league slug** (`serie-a-brazil` → `bra.1`) like every other command, instead of requiring ESPN's code.
- **f1: championship standings and season stats left out sprint points.** `get_championship_standings` and `get_season_stats` summed Grand Prix results only, so Norris's 2026 total came out as 154 instead of 186 (Sports Agent Bench v1.1). Sprint sessions of sprint weekends are now added to driver and constructor `points`, and each driver row carries `sprint_points`. `wins`, `podiums` and `races` still count Grands Prix only.
- **f1: pit in/out laps were `is_accurate: true`.** `get_lap_data` now sets `is_accurate: false` on laps with a FastF1 `PitInTime`/`PitOutTime` and adds `is_pit_in_lap` / `is_pit_out_lap`.
- **cfb / cbb: standings `wins`, `losses` and `points_for` were not season totals.** ESPN repeats those stat names for every split (home, away, vs. conference, vs. ranked) and the normalizer kept the last one, so North Texas's 12-2, 631-point 2025 read as 1 win and 52 points (the vs. USA-ranked split). The first (season-total) entry is used now; CFB `losses` and `win_pct`, which ESPN only publishes as the overall record, are derived from it. CBB had the same bug (conference record reported as overall).
- **metadata: `get_team_info` returned a different team for a loose match.** TheSportsDB's free search returns one fuzzy guess, so "St. Louis Cardinals" came back as "Louisville". An exact name or alternate name now wins, a result whose words are all in the query (or vice versa) is accepted, and anything looser returns an error naming what TheSportsDB offered.
- **mlb: postponed games appeared twice under one `game_pk`.** `get_mlbstats_schedule` rows now carry `rescheduled` (true on the superseded original-date row of a postponed or suspended game), `rescheduled_to` and `rescheduled_from`, so the duplicate can be dropped.
- **football: `get_team_schedule(season_year=...)` mixed in the current season.** ESPN's `fixture=true` call ignores `season`, so Arsenal's 2024 schedule had 71 events running to 2027. Fixtures from a season other than the requested one are no longer merged.
- **football: `get_season_leaders` ignored `season_id`.** Its only source, FPL, has the current Premier League season only; for any other season it now returns no leaders and a message saying which season FPL has, instead of the current season's scorers.

### Added
- **mlb: `get_futures`** (World Series, pennant and division markets), matching NHL's (#142).
- **nba / cfb / cbb: `season_type` on `get_team_schedule`.** ESPN team schedules return the regular season unless asked, so NBA playoff, bowl/CFP and NCAA-tournament games were missing. `season_type` takes `regular`, `postseason` (alias `playoffs`), `preseason`, `playin` (NBA), `all` (regular + postseason, plus play-in for the NBA, merged in date order) or ESPN's codes; an unknown value returns an error. Omitted, the request is unchanged. The shared `espn_team_schedule` in `_espn_base` builds the requests.
- **nhl: `is_nhl` and traded-player totals in `get_nhlstats_player_stats`.** Every season row has `is_nhl` (and `is_total`), so Olympic, 4 Nations and minor-league rows cannot be read as NHL rows. When a player has several NHL rows for one season and game type (a mid-season trade), a `team: "TOTAL"` row follows them with the counting stats summed and a `teams` list; rate stats (percentages, averages, TOI) are left out rather than recomputed.
- **nba: `season_type` aliases for the stats.nba.com commands.** `get_nbastats_game_log`, `get_nbastats_team_stats` and `get_nbastats_shot_chart` accept "Regular Season", "Playoffs", "PlayIn", "Play-In", "postseason", "Pre Season" and the game-id digits 1/2/4/5 besides the existing values; an unknown value still lists the canonical ones.
- **cricket: `series_id` is optional in `get_game_summary`.** When omitted it is resolved from the event through ESPN's active-series list; when that fails (older matches) the error keeps the #148 hint about what `series_id` is.
- **Replay `fill` mode.** `SPORTS_SKILLS_REPLAY=fill` serves recorded entries and fetches + records only missing ones, never rewriting what is already recorded, so a benchmark corpus can grow with the calls agents make without its data drifting (`record` rewrites existing entries).
- **`sort_by` / `descending` / `limit` / `fields` on wide endpoints** ([#143](https://github.com/machina-sports/sports-skills/issues/143)). One week of `get_nflverse_player_stats` is ~960 rows and 4.2M characters, so agents whose harness caps tool output (~30k) never saw the leader. `get_nflverse_player_stats`, `get_nflverse_team_stats`, `get_nflverse_play_by_play`, `get_nflverse_weekly_rosters`, `get_nflverse_schedule`, `get_nbastats_game_log`, `get_nbastats_team_stats`, `get_nbastats_shot_chart` and `get_mlbstats_play_by_play` now take optional `sort_by` (one column, numeric-aware, missing values last), `descending` (default true), `limit` (after sort) and `fields` (comma-separated keep-list; each endpoint's identity columns and the sort column are always kept; nflverse `stats` keys are addressable directly). An unknown column returns an error listing the valid ones. When any is set the response adds `total_rows` and `returned_rows`. Shaping runs on the normalized rows after the fetch, so upstream requests and record/replay keys are unchanged, and without these params output is byte-for-byte unchanged. The existing `limit` on the play-by-play and shot-chart commands now applies after `sort_by` and rejects values below 1. The params are in the CLI registry and `sports-skills <sport> schema`, with descriptions.
- **Record/replay for reproducible runs.** `SPORTS_SKILLS_REPLAY=record` saves every upstream response to `SPORTS_SKILLS_REPLAY_DIR`; `SPORTS_SKILLS_REPLAY=replay` serves only from that directory with no network, rate-limit wait, or retry, and returns a `replay_miss` error for anything never recorded. Successful bodies are stored byte-for-byte with a SHA-256 integrity check; deterministic 4xx errors are recorded so fallbacks (e.g. the ESPN mirror host) replay exactly; transient failures (5xx, 429, timeouts) are never recorded. Covers every request made through the shared ESPN `_http_fetch` and the football `_http_fetch` (ESPN soccer, Understat, FPL, Transfermarkt). Default `off` leaves behaviour unchanged.
- **Record/replay for nflverse, FastF1, Kalshi and Polymarket.** Kalshi and Polymarket (Gamma + CLOB) public GETs go through the same `_replay.fetch` as ESPN; Polymarket trading (`py_clob_client_v2`) is untouched. nflverse and FastF1, which fetch through their libraries, are recorded at the connector's loaders: each returned DataFrame is stored as Parquet plus a JSON sidecar (namespace, loader, arguments, provider and version, row/column counts, SHA-256, columns Parquet could not hold exactly), keyed by (namespace, loader, arguments). Replay loads the frame, verifies its hash, and never calls nflreadpy/nfl_data_py or FastF1; a miss or corrupt entry returns the module's normal error with `replay_miss`/`replay_error`, and FastF1's per-race season loops no longer skip a missing race silently in replay. Public error envelopes now keep the `replay_miss`/`replay_error` flag. Needs `pyarrow` for these two providers. Default `off` leaves behaviour unchanged.
- **Record/replay for the remaining providers** ([#139](https://github.com/machina-sports/sports-skills/issues/139)): OpenDota and Leaguepedia (incl. `lol_cargo_query`), Cricsheet, Nevobo (Hydra API and RSS), TFRRS and The Stride Report, TheSportsDB, ProphetX public reads, the football openfootball fallback, and Google News / RSS feeds now go through `_replay.fetch`, so a replay run no longer touches the network anywhere. Feeds are fetched as bytes and parsed from memory in record/replay; off mode still hands feedparser the URL. Cricsheet zips are stored base64 and, in record/replay, bypass the on-disk cache and stale fallback. Loops and fallbacks that skip a failed page (ProphetX scans and pagination, TFRRS rosters and meets, Nevobo poule resolution, openfootball) now fail with `replay_miss` instead of returning a silently shorter answer. Leaguepedia's HTTP-200 `ratelimited` body is treated as transient and never recorded (new `recordable` hook on `_replay.fetch`). Default `off` leaves behaviour unchanged.
- **football: richer team statistics** from the same boxscore: `interceptions`, `clearances`, `clearances_effective`, `tackles_effective`, `tackle_pct`, `crosses_accurate`, `long_balls_total`, `long_balls_accurate`, `pass_pct`, `shot_pct`, `penalty_kick_shots`, `penalty_kick_goals`; `shots_off_target` is derived when ESPN omits it.
- **cfb: `get_win_probability`** ([#132](https://github.com/machina-sports/sports-skills/pull/132)), the last US-major sport without it; same shape as NFL's.
- **football: local Elo when ClubElo is down** ([#134](https://github.com/machina-sports/sports-skills/pull/134)). `get_team_strength` computes ratings from the football-data.co.uk results it already fetches and labels them `source: "local-elo"` with `method` and `fallback_reason`. The scale is per division, so a cross-division comparison returns no `favorite` or `elo_difference`. Two teams in one division get `outcome_probabilities` read from that division's own history, with the `sample` size. `get_match_forecast` has no fallback yet.
- **docs: 14 registered commands were missing from their skill docs** ([#129](https://github.com/machina-sports/sports-skills/pull/129)) (cbb, nba, tennis, betting, markets). A test now fails when a command in the CLI registry is not documented in its skill folder.
- **docs:** `get_team_profile` documents the squad it already returned; timeline event types and the gamelog window are documented.

## [0.33.0]

### Added
- **Provider-attested Arena Step 10 operations:** nine prototype-only, synthetic, provider-data-free event and longitudinal operations cover 12 deterministic successes and 11 stable refusals for soccer, NFL, and NBA without network or cache activity.
- **Canonical owner 0.4.1 trust closure:** the released standard-library-only runtime, all required data, and all 27 canonical records are byte-vendored from owner commit `bf96c8d84b308e2e23d7dd7ec8942e2da82f6c14`; no external canonical dependency is introduced.
- **Closed package evidence:** nine independent descriptors, package links, local fixture-selector schemas, prototype-only rights profiles, fixture manifests, adapter entrypoints, and immutable synthetic source and identity-authority fixtures are digest-bound inside the wheel.

### Changed
- **No native or legacy path change:** existing sports APIs, native normalization, legacy canonical `/1.1` output, exports, wrapper signatures, and non-Phase-1 cache behavior remain unchanged.
- **Exact negative validation:** source-representation and unpromised-collection refusals now travel through their attested semantic and collection validation paths instead of selecting outcomes by fixture name.
- **Uncached Phase 1 graph boundary:** graph operations read fresh pinned context bytes without consulting or mutating the vendored serializer cache, restore owner module state after every outcome, and run under fail-closed socket/DNS/HTTP regression coverage.

## [0.32.0]

### Added
- **Canonical Evidence Contract Phase 1 consumer:** the complete reviewed canonical 0.3.0 owner runtime and required resources are byte-vendored with exact owner inventories, and the two additive successor wrappers preserve the existing native and legacy paths.
- **Release-safe artifact pipeline:** reproducible wheel and sdist builds use the reviewed Step 8 source commit's fixed epoch, a checked-in two-artifact checksum authority, clean installed-artifact probes on Python 3.9 and current Python, and a reviewer-gated trusted-publishing workflow that uploads the build job's verified bytes without rebuilding them.

### Changed
- **No Step 8 runtime change:** 0.32.0 changes distribution metadata and publishing controls only; canonical wrappers, adapters, and vendored owner bytes remain exactly as reviewed at `f2f2de1334f6c8fed177e7d34babdc3f23e48171`.

## [0.31.0]

### Added
- **NBA Phase-1A canonical adapter:** `canonical.to_nba_observation(...)` and `canonical.canonicalize_nba_event(...)` map normalized NBA event identity, teams, scores, explicit closed-game winners, and normalized plays without changing native output. `start_time_precision` is required: minute precision emits auditable 60-second UTC bounds and no exact graph, while second and fractional-second values are preserved exactly. Coordinates, shots, players, career data, completeness, odds, and leaders remain outside the canonical projection.
- **Canonical runtime 0.2.0 contract:** the approved byte-exact vendored runtime now emits `canonical-observation/1.1` and outer profile `machina-iptc-profile/1.2`, adds bounded-start capability vocabulary, and deterministically refuses an interoperability graph when no exact event start exists. Existing exact football projections change only in the schema declaration, outer profile, and capability vocabulary.
- **Machina Sports Schema canonical output, opt-in on the CLI and the SDK:** football event commands can emit one provider's observation of one event as a JSON-LD envelope conforming to the IPTC Sport Schema 1.1 profile — graph, compact event view, provider-id crosswalk, capability report, provenance block citing the pinned upstream commit, and rights block. `sports-skills football get_event_summary --event_id=<id> --format=machina-canonical --observed-at=<instant>` prints the envelope directly; `sports-skills football scores --canonical --observed-at=<instant>` (i.e. `get_daily_schedule`) prints a three-key `provider`/`format`/`events` wrapper whose every member is a full envelope. `--canonical` is an alias for the format value. From Python: `canonical.canonicalize_event(event, observed_at=...)`, with `to_observation` and `to_envelope` separately callable because they fail for different reasons. Every other command refuses the flag by name and says which are supported, rather than wrapping data the schema does not describe.
- **`--observed-at` is required in canonical mode, must carry a UTC offset, and is never read from the clock:** it is the only input that makes the document reproducible, and the cross-repository reference fixtures the output is compared against byte-for-byte depend on it being stated. `Z` is accepted and carried through verbatim rather than rewritten. A timestamp with no offset names no instant and is refused; so is a request that omits the flag, *before* the provider is called, so a caller who forgot it does not pay for an ESPN round trip to find out.
- **`--consumer-tier prototype|production` rights gate:** every canonical envelope this package produces carries `data_class: "open-public"`, `prototype_only: true`, `commercial_use: false` — `open-public` classifies the source (ESPN's public endpoints), not an entitlement. `prototype` (the default) is served; `production` refuses with one actionable finding (`rights-prototype-only`) and a nonzero exit status, deduplicated by code so a whole scoreboard reports one licence problem rather than one per match. The tier is decided against the adapter's rights constant *before* the provider is called, so the refusal does not depend on the result set: an empty scoreboard is refused for `production` too, because "may this integration consume this adapter?" is a property of the licence and not of how many matches were on that day. The rule is also callable as `canonical.rights_findings(document, consumer_tier=...)`, and it is the function vendored from `machina-templates` rather than a second implementation of it — asserted by identity, because two copies of one licence rule diverge and the copy that drifts is the one deciding whether prototype-only data reaches a commercial surface.
- **The canonical runtime is vendored byte-exact, not reimplemented:** the serializer, observation validator, vocabulary tables, identifier resolver and rights gate are copied from `machina-templates` and pinned by sha256 in `VENDORED.json`; only the native→canonical reading for `sports-skills/espn` is written here, because this is the repository that publishes the native payload. Editing the copy is a drift bug rather than a fix, and the tests are what make that instruction enforceable: hashes, an import boundary (standard library only, no `tools.*`), a Python 3.9 syntax check, and — when a `machina-templates` checkout carrying the pinned commit is at hand — a byte comparison against the blob that commit recorded.
- **Tests:** `tests/test_canonical_*.py` and `tests/test_cli_canonical.py` — 157 offline tests. The cross-repository reference observation and envelope are reproduced byte-for-byte from a synthetic native payload; the four native placeholders `_normalize_espn_event` emits (`matchday: null`, `round: ""`, `round_name: ""`, `odds: null`) are asserted to be dropped rather than forwarded; an unmapped ESPN status raises instead of reaching the graph as an unresolvable term; no invented identifier reaches a resource id. No network, no credential, no clock anywhere in the suite.

### Changed
- **Nothing on the default path.** The native payload of every existing command is byte-for-byte unchanged, and three independent tests hold that rather than one claim: no module on the native output path imports the canonical package (static, so it covers unexercised branches); importing `sports_skills`, `sports_skills.football` or `sports_skills.cli` in a fresh subprocess leaves `sys.modules` free of it, so a consumer who never asks for canonical output does not pay for it; and `_normalize_espn_event` returns identical bytes before and after an envelope is built from its output. `--format` was deliberately *not* made a global CLI argument — it is an existing parameter of `betting devig`, so only the exact value `machina-canonical` is intercepted and every other value still reaches the command.

## [0.30.1]

### Fixed
- **`football.get_season_schedule` could label today's fixtures as a historical season:** when ESPN had no standings for the requested season (so no team list), the function fell back to the *current* scoreboard — mid-season, asking for `premier-league-1888` would have returned today's games as that season's schedule. The branch now tries the openfootball file for the requested year and otherwise returns an explained empty. Found during the football-data e2e on the 0.30.0 release artifact.
- **Season queries neither source can serve now say so:** `get_season_schedule` and `get_season_standings` returned a bare empty success for seasons predating all available data, indistinguishable from an empty table; both now explain that ESPN has nothing and no openfootball fallback file exists.

## [0.30.0]

### Added
- **NBA Stats backend (7 new commands):** the analytics layer for NBA that nflverse provides for NFL, consumed directly from stats.nba.com with the stdlib — no new dependencies, works on Python 3.9. `get_nbastats_game_log` (league game log with 10-digit NBA game ids; history back to 1946), `get_nbastats_player_career`, `get_nbastats_team_stats` (advanced ratings/pace/four-factors, measures ESPN does not carry), `get_nbastats_shot_chart` (per-shot court x/y), `get_nbastats_play_by_play` (coordinates, past seasons — the live CDN feed only covers the current one), `get_nbastats_advanced_boxscore`, and `find_nba_player` (all-era registry; ASCII queries match accented names — "jokic" finds "Nikola Jokić"). Team filters accept both ESPN and NBA spellings of the six abbreviations that differ (`GS/GSW`, `NO/NOP`, `NY/NYK`, `SA/SAS`, `UTAH/UTA`, `WSH/WAS`), and rows carry both systems for joining against the ESPN-backed commands — the id systems are unrelated, so the join key is game date plus team abbreviations, documented in the skill.
- **Tests:** `tests/test_nba_stats.py` — 60 offline tests running the normalizers against trimmed real payloads captured from the live endpoints, plus season coercion (including the 1999-00 century boundary), alias inverses, name folding, truncation flags, the no-retry contract, and the header invariants below.
- **`tests/test_espn_transport.py`:** offline coverage for User-Agent construction and the env override, HTML and JSON error collapsing, host-fallback behaviour (including that a 404 does not retry and that query params survive), the season-fallback contract, and echoed-season resolution across all 7 sports.
- **`tests/test_nfl.py`:** the NFL skill had no functional tests, which is why the above went unnoticed. Offline coverage for team-abbreviation translation, identifier coercion, summary-level resolution, the season-fallback contract, the schedule id bridge, empty-filter warnings, provider selection, and graceful failure.
- **Skill docs:** `nfl-data/SKILL.md` gains a "Using ESPN and nflverse Together" section covering the `espn_event_id` bridge, the two abbreviations that differ, the absence of any player-ID crosswalk, and the `total` vs `total_line` distinction.
- **`tests/test_betting_validation.py`:** the American odds domain check at every entry point, including that even money (±100) still works, that the decimal and probability formats are unaffected, and that negative odds still mean a favourite. Adds a drift guard comparing every CLI registry entry against its function signature — that registry bug was the only mismatch across all 272 commands, and the guard keeps it that way.
- **`tests/test_volleyball.py`:** offline coverage for poule resolution — the current-suffix lookup, distinguishing poule codes, tolerating a counter on the competition slug itself, ignoring same-named regional competitions, falling back on an unknown code or an unreachable API, and caching. Also guards that every configured league carries the keys resolution needs and that no two leagues resolve to the same poule.
- **`tests/test_xctf.py`:** offline coverage for name-slug conversion (including doubled underscores and multi-word surnames), roster parsing and deduplication, links with and without the `.html` suffix, the bad-slug error, partial-failure warnings, and single-sport filtering.
- **MLB Stats API backend (7 new commands):** the analytics layer for MLB, consumed directly from statsapi.mlb.com — MLB's own, genuinely open API (no key, no required headers, no bot wall) — with the stdlib and zero new dependencies. `get_mlbstats_schedule` (gamePk-keyed games, history verified to 1927 and reaching 1901), `get_mlbstats_play_by_play` (**pitch-level**: velocity, spin rate, plate coordinates, plus exit velocity/launch angle/distance on balls in play — data the ESPN-backed commands don't carry), `get_mlbstats_player_stats` (season/career/year-by-year by hitting/pitching/fielding group), `get_mlbstats_boxscore`, `get_mlbstats_standings`, `get_mlbstats_leaders`, and `find_mlb_player` (ASCII queries match accented names — "acuna" finds "Ronald Acuña Jr."). Team filters accept both ESPN and MLB spellings of the two abbreviations that differ (`ARI/AZ`, `CHW/CWS`) and rows carry both systems; the id systems are unrelated, so the ESPN join key is game date plus teams, documented in the skill. Passing an ESPN event id where a gamePk belongs is caught before the wire with the join recipe. Leader rows are labelled by `stat_group` (filter with `stat_group=`), because a category like `homeRuns` exists for hitting, catching, *and* pitching (home runs allowed) — flattening those unlabelled would silently mix batters' homers with pitchers' homers allowed. MLB's `copyright` notice is passed through in every response.
- **Tests:** `tests/test_mlb_stats.py` — 43 offline tests running the normalizers against trimmed real payloads captured from the live endpoints, plus season/game-type/group validation, the two-team alias inverses, gamePk shape guidance, truncation flags, and the leaders group-labelling contract.
- **`tests/test_espn_transport.py`:** offline coverage for User-Agent construction and the env override, HTML and JSON error collapsing, host-fallback behaviour (including that a 404 does not retry and that query params survive), the season-fallback contract, and echoed-season resolution across all 7 sports.
- **`tests/test_nfl.py`:** the NFL skill had no functional tests, which is why the above went unnoticed. Offline coverage for team-abbreviation translation, identifier coercion, summary-level resolution, the season-fallback contract, the schedule id bridge, empty-filter warnings, provider selection, and graceful failure.
- **Skill docs:** `nfl-data/SKILL.md` gains a "Using ESPN and nflverse Together" section covering the `espn_event_id` bridge, the two abbreviations that differ, the absence of any player-ID crosswalk, and the `total` vs `total_line` distinction.
- **`tests/test_betting_validation.py`:** the American odds domain check at every entry point, including that even money (±100) still works, that the decimal and probability formats are unaffected, and that negative odds still mean a favourite. Adds a drift guard comparing every CLI registry entry against its function signature — that registry bug was the only mismatch across all 272 commands, and the guard keeps it that way.
- **`tests/test_volleyball.py`:** offline coverage for poule resolution — the current-suffix lookup, distinguishing poule codes, tolerating a counter on the competition slug itself, ignoring same-named regional competitions, falling back on an unknown code or an unreachable API, and caching. Also guards that every configured league carries the keys resolution needs and that no two leagues resolve to the same poule.
- **`tests/test_xctf.py`:** offline coverage for name-slug conversion (including doubled underscores and multi-word surnames), roster parsing and deduplication, links with and without the `.html` suffix, the bad-slug error, partial-failure warnings, and single-sport filtering.
- **NHL API backend (7 new commands):** the analytics layer for NHL, consumed directly from api-web.nhle.com — the NHL's current API; the retired `statsapi.web.nhl.com` that most community documentation still describes no longer resolves at all — with the stdlib and zero new dependencies. `get_nhlstats_schedule` (NHL game ids; team seasons verified back to 1962-63), `get_nhlstats_play_by_play` (**on-ice x/y coordinates**, zone, and shot type per event, with player names resolved from the same payload's roster — data the ESPN-backed commands don't carry), `get_nhlstats_player_stats` (career season-by-season across every league a player appeared in, each row labelled with `league` so junior/European seasons can't silently inflate NHL numbers), `get_nhlstats_boxscore` (skaters + goalies), `get_nhlstats_standings` (any historical date — the 1967 Original Six table normalizes), `get_nhlstats_leaders` (skater and goalie categories, validated per position), and `find_nhl_player` (ASCII queries match accented names — "stutzle" finds "Tim Stützle"). Team filters accept both ESPN and NHL spellings of the five abbreviations that differ (`LA/LAK`, `NJ/NJD`, `SJ/SJS`, `TB/TBL`, `UTAH/UTA`) and rows carry both systems; the id systems are unrelated, so the ESPN join key is game date plus teams, documented in the skill. Passing an ESPN event id where an NHL game id belongs is caught before the wire with the join recipe. api-web.nhle.com rejects exactly the `Python-urllib/*` User-Agent prefix — the third distinct edge policy in this package, and the inverse of ESPN's — so this connector identifies itself honestly as `sports-skills/<version>` rather than sharing the ESPN User-Agent.
- **Tests:** `tests/test_nhl_stats.py` — 51 offline tests running the normalizers against trimmed real payloads captured from the live endpoints, plus season coercion (including the eight-digit form and non-consecutive-year rejection), the five-team alias inverses, game-id shape guidance, localized-string unwrapping, roster-based name resolution in play-by-play, per-position leader category validation, and the User-Agent policy invariants.
- **`tests/test_espn_transport.py`:** offline coverage for User-Agent construction and the env override, HTML and JSON error collapsing, host-fallback behaviour (including that a 404 does not retry and that query params survive), the season-fallback contract, and echoed-season resolution across all 7 sports.
- **`tests/test_nfl.py`:** the NFL skill had no functional tests, which is why the above went unnoticed. Offline coverage for team-abbreviation translation, identifier coercion, summary-level resolution, the season-fallback contract, the schedule id bridge, empty-filter warnings, provider selection, and graceful failure.
- **Skill docs:** `nfl-data/SKILL.md` gains a "Using ESPN and nflverse Together" section covering the `espn_event_id` bridge, the two abbreviations that differ, the absence of any player-ID crosswalk, and the `total` vs `total_line` distinction.
- **`tests/test_betting_validation.py`:** the American odds domain check at every entry point, including that even money (±100) still works, that the decimal and probability formats are unaffected, and that negative odds still mean a favourite. Adds a drift guard comparing every CLI registry entry against its function signature — that registry bug was the only mismatch across all 272 commands, and the guard keeps it that way.
- **`tests/test_volleyball.py`:** offline coverage for poule resolution — the current-suffix lookup, distinguishing poule codes, tolerating a counter on the competition slug itself, ignoring same-named regional competitions, falling back on an unknown code or an unreachable API, and caching. Also guards that every configured league carries the keys resolution needs and that no two leagues resolve to the same poule.
- **`tests/test_xctf.py`:** offline coverage for name-slug conversion (including doubled underscores and multi-word surnames), roster parsing and deduplication, links with and without the `.html` suffix, the bad-slug error, partial-failure warnings, and single-sport filtering.
- **Official NCAA backend for the college skills (13 new commands across cfb + cbb):** consumed directly from the NCAA's own endpoints with the stdlib — the same one-skill-many-sources shape the nba module uses for ESPN + the live CDN + stats.nba.com. A shared sport-parameterized core (`_ncaa.py`, the `_espn_base` pattern) serves both modules: `cfb` gains FBS **and FCS** scoreboards, the official schedule index, game info, box scores, play-by-play with drive context, scoring summaries, and the ~1,200-school index; `cbb` gains D1/**D2/D3** scoreboards, the schedule index, game detail, and the **March Madness bracket with live scores**. Scoreboards and schedules ride `data.ncaa.com` (plain JSON, stable); game detail and brackets only exist on `sdataprod.ncaa.com`, NCAA's GraphQL API addressed by persisted-query hashes pinned to ncaa.com's frontend build — the hashes live in one table, and when ncaa.com redeploys and rotates them those commands fail with an explanatory message naming the still-working layer and where current hashes are published (`henrygd/ncaa-api`, the endpoint reference for this work). The legacy `casablanca/game` endpoints most community docs mention are gone (404), which is why the GraphQL layer exists here at all. NCAA game ids share nothing with ESPN event ids — join on game date plus team names, documented in both skills; an ESPN id passed as `game_id` is caught before the wire. Football and basketball play-by-play arrive in structurally different shapes (nested drive blocks vs flat event rows) and normalize to one row format.
- **NCAA TLS trust anchors:** every NCAA host serves a leaf-only certificate chain, and some platform root bundles (e.g. the 128-root `/etc/ssl/cert.pem` some Python builds read) predate GlobalSign Root R46 — so plain OpenSSL clients fail verification through no fault of their own. The connector ships the missing intermediate *and* the root (byte-identical to certifi's Mozilla-trusted copy; SHA256 fingerprints pinned in tests), loaded only into this module's SSL context alongside the system defaults. Verification stays fully on — no unverified-context shortcuts.
- **Tests:** `tests/test_ncaa.py` — 36 offline tests against trimmed real payloads from both upstreams, covering sport/division validation (football's fbs/fcs split vs basketball's d1-d3), both play-by-play shapes, hash-rotation errors, the trust-anchor fingerprints, zero-padded week paths, and wrapper sport-pinning.
- **`tests/test_espn_transport.py`:** offline coverage for User-Agent construction and the env override, HTML and JSON error collapsing, host-fallback behaviour (including that a 404 does not retry and that query params survive), the season-fallback contract, and echoed-season resolution across all 7 sports.
- **`tests/test_nfl.py`:** the NFL skill had no functional tests, which is why the above went unnoticed. Offline coverage for team-abbreviation translation, identifier coercion, summary-level resolution, the season-fallback contract, the schedule id bridge, empty-filter warnings, provider selection, and graceful failure.
- **Skill docs:** `nfl-data/SKILL.md` gains a "Using ESPN and nflverse Together" section covering the `espn_event_id` bridge, the two abbreviations that differ, the absence of any player-ID crosswalk, and the `total` vs `total_line` distinction.
- **`tests/test_betting_validation.py`:** the American odds domain check at every entry point, including that even money (±100) still works, that the decimal and probability formats are unaffected, and that negative odds still mean a favourite. Adds a drift guard comparing every CLI registry entry against its function signature — that registry bug was the only mismatch across all 272 commands, and the guard keeps it that way.
- **`tests/test_volleyball.py`:** offline coverage for poule resolution — the current-suffix lookup, distinguishing poule codes, tolerating a counter on the competition slug itself, ignoring same-named regional competitions, falling back on an unknown code or an unreachable API, and caching. Also guards that every configured league carries the keys resolution needs and that no two leagues resolve to the same poule.
- **`tests/test_xctf.py`:** offline coverage for name-slug conversion (including doubled underscores and multi-word surnames), roster parsing and deduplication, links with and without the `.html` suffix, the bad-slug error, partial-failure warnings, and single-sport filtering.

### Fixed
- **openfootball list-shaped scores crashed the football fallback:** some seasons ship `score` as a bare `[home, away]` list instead of `{"ft": [home, away]}` (en.1 2025-26 mixes 353 dicts with 27 bare lists), which raised `AttributeError` in `get_season_schedule` — and, found in review, in the standings builder too, which read the same field the same way. Both now go through one shared extractor that accepts dict, list, and absent shapes; `premier-league-2025` returns its full 380 events and standings again. (#112)
- **stats.nba.com silently tarpits clients that look like bots — handled, not fought:** the host requires a Chrome User-Agent *accompanied by* the `Sec-Ch-Ua` client-hint headers (a Chrome UA without them is a bot tell and the connection just times out), throttles by per-IP volume, and punishes retries. The connector sends the client-hint trio (a pinned test keeps the hint version in step with the UA), never retries a stats request, caches responses for 10 minutes (registry 6 hours), fails fast at 12 seconds with an error that says what happened and what still works (ESPN-backed and `get_live_*` commands), and attaches the premium upgrade hint on throttle errors.
- **Cross-id-system mistakes are caught before the wire:** passing an ESPN event id where the 10-digit NBA game id belongs previously produced a bare `HTTP 400 from stats.nba.com`; it now returns the id-system explanation and the join recipe. And the CLI coerced `season`/`season_type` to integers unconditionally (correct for the ESPN-backed commands), which rejected the NBA Stats backend's documented string forms (`--season=2024-25`, `--season_type=playoffs`) before they reached the function — those two params now fall back to the string when the value isn't plain digits, keeping strict coercion for everything else.
- **Every `site.api.espn.com`-backed command returned "Access Denied" (11 skills):** the shared `_USER_AGENT` was a partial browser string, which ESPN's edge rejects with a 403 while serving honest client User-Agents normally. Verified across `nfl`, `nba`, `wnba`, `nhl`, `mlb`, `cfb`, `cbb`, `golf`, `tennis`, `football`, and `cricket` — 41 zero-argument commands were failing, plus `golf.get_leaderboard`/`get_schedule` and `cricket.get_news`. Only `site.api.espn.com` was affected; `site.web.api`, `sports.core.api`, `www.espn.com`, and `cdn.espn.com` were fine, which is why `get_standings` was the lone survivor. The User-Agent is now derived from the running interpreter (so it never misreports the client), identifies the project, and is overridable per deployment via `SPORTS_SKILLS_USER_AGENT`. `football` no longer carries a duplicate copy of the constant; `polymarket` deliberately keeps its own, because its edge rejects what ESPN's requires.
- **A single denied host took out every ESPN command:** `espn_request` (and football's private equivalent) now retry a denied request against `site.web.api.espn.com`, which serves the identical `/apis/site/v2/...` surface — same paths, query semantics, and response shapes, verified across 7 resources and 3 sports. Only access-denial codes trigger the retry; a 404 does not, since a missing resource is missing everywhere.
- **`tennis.get_scoreboard` reported success on total failure:** the combined ATP+WTA path logged each tour's error and returned `status=True` with `count=0`, indistinguishable from "no tournaments today". It now errors when every tour fails, and flags `partial=True` with `warnings[]` when only some do.
- **`football.get_daily_schedule` silently served ~55% of fixtures:** when the ESPN leg failed it fell through to the openfootball fallback, which covers far fewer competitions, and reported plain success (43 events / 8 competitions vs. 95 / 19 for the same date). Degraded responses now carry `partial=True` and a `warnings[]` entry naming what was lost.
- **Upstream error bodies reached callers verbatim:** an HTML block page arrived as several hundred bytes of markup, and a JSON envelope as `{"error":{"message":"No stats found.","code":404}}` — which reads as data rather than a failure. Both are now collapsed to one line carrying the status, host, and the upstream's own sentence. `kalshi` shared the JSON leak and routes through the same helper.
- **Season-scoped stats returned nothing for months every offseason (7 sports, 20 call sites):** `get_team_stats`, `get_player_stats`, and `get_futures` derived their season from the calendar year, so between a season's end and its successor's first game they queried a year with no data and returned a bare upstream 404. A shared `fetch_season` helper now steps an *implied* season back one year and reports the substitution in `warnings[]`, while an explicitly requested season still surfaces its own error rather than quietly answering about a different year.
- **`get_team_schedule`, `get_standings`, and `get_rankings` reported the wrong season (7 sports, 16 call sites):** the echoed `season` came from ESPN's response envelope, which always names the *current* season regardless of the filter applied to the events. Requesting 2024 returned correct 2024 events labelled `season: 2026` (2027 for basketball). The requested season now wins.
- **`pip install sports-skills[nfl]` failed outright on Python 3.12+:** `nfl-data-py` pins `pandas<2`, whose last release has no wheels for 3.12/3.13, so installation died building pandas from source. It also silently downgraded pandas to 1.5.3 on 3.11, and the `[all]` extra demanded `pandas>=2.0` and `nfl-data-py` simultaneously — an unsatisfiable pair. `nfl-data-py` is now scoped to `python_version < '3.10'`, where it is the only available backend; 3.10+ installs `nflreadpy` and keeps pandas 2.x.
- **`get_nflverse_player_stats` / `get_nflverse_team_stats` returned weekly rows labelled as season stats:** both passed `stat_type="season"`, which is not a parameter of nflreadpy's loaders (the keyword is `summary_level`), so the `except TypeError` branch swallowed it and silently fell back to per-game rows. Both now return regular-season aggregates by default and accept `summary_level` (`reg`/`post`/`reg+post`/`week`) plus a `week` filter; an aggregate level combined with `week` is reported rather than silently dropped. Both new params are exposed through the CLI.
- **`get_nflverse_team_stats` returned schedule rows as team stats on the `nfl_data_py` backend:** that backend has no team-stat table, and the loader substituted `import_schedules`, so callers got game metadata (`gameday`, `weekday`, moneylines) inside a `stats` object with `status=True`. It now returns an explanatory error.
- **Four `get_nflverse_*` functions failed on their default season every offseason:** nflverse publishes the upcoming season's schedule months before its rosters, player stats, team stats, and play-by-play exist for it, so the derived tables failed with a raw `ValueError: Season must be between 1999 and 2025`. An implied season now steps back a year and reports the substitution; an explicitly requested season still surfaces the upstream error.
- **nflverse and ESPN data could not be joined:** nflverse schedules carry an `espn` column holding the exact ESPN event ID, but the normalizer discarded it along with `pfr` and `gsis`. Schedule events now expose `espn_event_id`, `pfr_game_id`, and `gsis_game_id`, so an nflverse row feeds straight into `get_game_summary` / `get_play_by_play` / `get_win_probability`. Numeric ids are coerced so the float-valued backend yields `"401671789"` rather than `"401671789.0"`.
- **ESPN team abbreviations matched nothing in nflverse filters:** ESPN spells two clubs `LAR` and `WSH` where nflverse uses `LA` and `WAS`, so those filters returned an empty success. The `team` filters now translate both spellings. Relocations (`OAK`/`LV`, `SD`/`LAC`, `STL`/`LA`) are deliberately not aliased, since nflverse uses the era-correct abbreviation and mapping them would corrupt historical queries. A `team` filter matching no rows now reports `warnings[]` instead of an empty list, and `limit` on play-by-play flags `truncated`.
- **Schedule rows exposed the result total as a betting field:** `total` (combined points scored) sat beside `spread_line` and the moneylines while `total_line` (the actual over/under) was dropped, so market code de-vigged against the wrong number. Both fields are now present and documented.
- **`get_nflverse_*` raised on a missing optional dependency:** the `ImportError` from the provider loader propagated as an unhandled traceback, contrary to the project rule that agent-facing skills fail with readable messages. All five now return `status=False` with the install hint.
- **Invalid American odds produced confident, wrong numbers (`betting`):** the conversion accepted values strictly between -100 and +100, which are not American prices, and the formula degrades inside that band — it even inverts the sign convention, reporting `-50` as a 33% chance when negative odds must mean a favourite (>50%). `0` returned an even-money 50%. Decimal odds passed as American (`1.91` → 98%) hit the same path, which is the most common way to trigger it. All four entry points (`convert_odds`, `devig`, `parlay_analysis`, `line_movement`) now reject the band with a message pointing at `from_format='decimal'` / `'probability'`.
- **`sports-skills betting convert_odds --odds=-110` was rejected outright:** the CLI registry marked `from_format` as required though it defaults to `"american"`, so the documented invocation failed on the interface the skill docs recommend using.
- **The entire `volleyball` skill was dead:** `get_standings`, `get_schedule`, and `get_results` returned HTTP 404 for **all 8 configured leagues** — 0 of 24 combinations worked. Nevobo embeds a season counter in both halves of a poule path (`competitie-eredivisie-1/…-eh-11` became `competitie-eredivisie/…-eh-12`), so the hardcoded paths expired when the season turned over and would expire again every year. Paths are now resolved from the Nevobo API by the parts that stay put — the competition family and the poule's letter code — and cached for 6 hours, with the configured path kept only as a fallback for when the API is unreachable. All 8 leagues serve standings (8–10 teams) and schedules (56–90 fixtures) again; `results` is legitimately empty until the 2026/27 season plays its first match.
- **`xctf.get_team_roster` emitted URL slugs its own search could not match:** rosters returned `name: "Amaya_Bharadwaj"` — the TFRRS name slug — so feeding a roster entry straight into `search_athlete` found nothing. Athletes now carry a readable `display_name` alongside the slug (which is still needed to build athlete URLs), closing the round trip.
- **A wrong `school` value returned a silently empty roster:** the parameter takes a TFRRS team slug (e.g. `CA_college_m_Stanford`), but a plain school name produced `status=True` with `count=0`, indistinguishable from a team with no athletes. When every roster page misses, the call now explains the expected format and quotes the upstream failure. A partial failure returns the data it did get plus a `warnings[]` entry.
- **Every `site.api.espn.com`-backed command returned "Access Denied" (11 skills):** the shared `_USER_AGENT` was a partial browser string, which ESPN's edge rejects with a 403 while serving honest client User-Agents normally. Verified across `nfl`, `nba`, `wnba`, `nhl`, `mlb`, `cfb`, `cbb`, `golf`, `tennis`, `football`, and `cricket` — 41 zero-argument commands were failing, plus `golf.get_leaderboard`/`get_schedule` and `cricket.get_news`. Only `site.api.espn.com` was affected; `site.web.api`, `sports.core.api`, `www.espn.com`, and `cdn.espn.com` were fine, which is why `get_standings` was the lone survivor. The User-Agent is now derived from the running interpreter (so it never misreports the client), identifies the project, and is overridable per deployment via `SPORTS_SKILLS_USER_AGENT`. `football` no longer carries a duplicate copy of the constant; `polymarket` deliberately keeps its own, because its edge rejects what ESPN's requires.
- **A single denied host took out every ESPN command:** `espn_request` (and football's private equivalent) now retry a denied request against `site.web.api.espn.com`, which serves the identical `/apis/site/v2/...` surface — same paths, query semantics, and response shapes, verified across 7 resources and 3 sports. Only access-denial codes trigger the retry; a 404 does not, since a missing resource is missing everywhere.
- **`tennis.get_scoreboard` reported success on total failure:** the combined ATP+WTA path logged each tour's error and returned `status=True` with `count=0`, indistinguishable from "no tournaments today". It now errors when every tour fails, and flags `partial=True` with `warnings[]` when only some do.
- **`football.get_daily_schedule` silently served ~55% of fixtures:** when the ESPN leg failed it fell through to the openfootball fallback, which covers far fewer competitions, and reported plain success (43 events / 8 competitions vs. 95 / 19 for the same date). Degraded responses now carry `partial=True` and a `warnings[]` entry naming what was lost.
- **Upstream error bodies reached callers verbatim:** an HTML block page arrived as several hundred bytes of markup, and a JSON envelope as `{"error":{"message":"No stats found.","code":404}}` — which reads as data rather than a failure. Both are now collapsed to one line carrying the status, host, and the upstream's own sentence. `kalshi` shared the JSON leak and routes through the same helper.
- **Season-scoped stats returned nothing for months every offseason (7 sports, 20 call sites):** `get_team_stats`, `get_player_stats`, and `get_futures` derived their season from the calendar year, so between a season's end and its successor's first game they queried a year with no data and returned a bare upstream 404. A shared `fetch_season` helper now steps an *implied* season back one year and reports the substitution in `warnings[]`, while an explicitly requested season still surfaces its own error rather than quietly answering about a different year.
- **`get_team_schedule`, `get_standings`, and `get_rankings` reported the wrong season (7 sports, 16 call sites):** the echoed `season` came from ESPN's response envelope, which always names the *current* season regardless of the filter applied to the events. Requesting 2024 returned correct 2024 events labelled `season: 2026` (2027 for basketball). The requested season now wins.
- **`pip install sports-skills[nfl]` failed outright on Python 3.12+:** `nfl-data-py` pins `pandas<2`, whose last release has no wheels for 3.12/3.13, so installation died building pandas from source. It also silently downgraded pandas to 1.5.3 on 3.11, and the `[all]` extra demanded `pandas>=2.0` and `nfl-data-py` simultaneously — an unsatisfiable pair. `nfl-data-py` is now scoped to `python_version < '3.10'`, where it is the only available backend; 3.10+ installs `nflreadpy` and keeps pandas 2.x.
- **`get_nflverse_player_stats` / `get_nflverse_team_stats` returned weekly rows labelled as season stats:** both passed `stat_type="season"`, which is not a parameter of nflreadpy's loaders (the keyword is `summary_level`), so the `except TypeError` branch swallowed it and silently fell back to per-game rows. Both now return regular-season aggregates by default and accept `summary_level` (`reg`/`post`/`reg+post`/`week`) plus a `week` filter; an aggregate level combined with `week` is reported rather than silently dropped. Both new params are exposed through the CLI.
- **`get_nflverse_team_stats` returned schedule rows as team stats on the `nfl_data_py` backend:** that backend has no team-stat table, and the loader substituted `import_schedules`, so callers got game metadata (`gameday`, `weekday`, moneylines) inside a `stats` object with `status=True`. It now returns an explanatory error.
- **Four `get_nflverse_*` functions failed on their default season every offseason:** nflverse publishes the upcoming season's schedule months before its rosters, player stats, team stats, and play-by-play exist for it, so the derived tables failed with a raw `ValueError: Season must be between 1999 and 2025`. An implied season now steps back a year and reports the substitution; an explicitly requested season still surfaces the upstream error.
- **nflverse and ESPN data could not be joined:** nflverse schedules carry an `espn` column holding the exact ESPN event ID, but the normalizer discarded it along with `pfr` and `gsis`. Schedule events now expose `espn_event_id`, `pfr_game_id`, and `gsis_game_id`, so an nflverse row feeds straight into `get_game_summary` / `get_play_by_play` / `get_win_probability`. Numeric ids are coerced so the float-valued backend yields `"401671789"` rather than `"401671789.0"`.
- **ESPN team abbreviations matched nothing in nflverse filters:** ESPN spells two clubs `LAR` and `WSH` where nflverse uses `LA` and `WAS`, so those filters returned an empty success. The `team` filters now translate both spellings. Relocations (`OAK`/`LV`, `SD`/`LAC`, `STL`/`LA`) are deliberately not aliased, since nflverse uses the era-correct abbreviation and mapping them would corrupt historical queries. A `team` filter matching no rows now reports `warnings[]` instead of an empty list, and `limit` on play-by-play flags `truncated`.
- **Schedule rows exposed the result total as a betting field:** `total` (combined points scored) sat beside `spread_line` and the moneylines while `total_line` (the actual over/under) was dropped, so market code de-vigged against the wrong number. Both fields are now present and documented.
- **`get_nflverse_*` raised on a missing optional dependency:** the `ImportError` from the provider loader propagated as an unhandled traceback, contrary to the project rule that agent-facing skills fail with readable messages. All five now return `status=False` with the install hint.
- **Invalid American odds produced confident, wrong numbers (`betting`):** the conversion accepted values strictly between -100 and +100, which are not American prices, and the formula degrades inside that band — it even inverts the sign convention, reporting `-50` as a 33% chance when negative odds must mean a favourite (>50%). `0` returned an even-money 50%. Decimal odds passed as American (`1.91` → 98%) hit the same path, which is the most common way to trigger it. All four entry points (`convert_odds`, `devig`, `parlay_analysis`, `line_movement`) now reject the band with a message pointing at `from_format='decimal'` / `'probability'`.
- **`sports-skills betting convert_odds --odds=-110` was rejected outright:** the CLI registry marked `from_format` as required though it defaults to `"american"`, so the documented invocation failed on the interface the skill docs recommend using.
- **The entire `volleyball` skill was dead:** `get_standings`, `get_schedule`, and `get_results` returned HTTP 404 for **all 8 configured leagues** — 0 of 24 combinations worked. Nevobo embeds a season counter in both halves of a poule path (`competitie-eredivisie-1/…-eh-11` became `competitie-eredivisie/…-eh-12`), so the hardcoded paths expired when the season turned over and would expire again every year. Paths are now resolved from the Nevobo API by the parts that stay put — the competition family and the poule's letter code — and cached for 6 hours, with the configured path kept only as a fallback for when the API is unreachable. All 8 leagues serve standings (8–10 teams) and schedules (56–90 fixtures) again; `results` is legitimately empty until the 2026/27 season plays its first match.
- **`xctf.get_team_roster` emitted URL slugs its own search could not match:** rosters returned `name: "Amaya_Bharadwaj"` — the TFRRS name slug — so feeding a roster entry straight into `search_athlete` found nothing. Athletes now carry a readable `display_name` alongside the slug (which is still needed to build athlete URLs), closing the round trip.
- **A wrong `school` value returned a silently empty roster:** the parameter takes a TFRRS team slug (e.g. `CA_college_m_Stanford`), but a plain school name produced `status=True` with `count=0`, indistinguishable from a team with no athletes. When every roster page misses, the call now explains the expected format and quotes the upstream failure. A partial failure returns the data it did get plus a `warnings[]` entry.
- **Every `site.api.espn.com`-backed command returned "Access Denied" (11 skills):** the shared `_USER_AGENT` was a partial browser string, which ESPN's edge rejects with a 403 while serving honest client User-Agents normally. Verified across `nfl`, `nba`, `wnba`, `nhl`, `mlb`, `cfb`, `cbb`, `golf`, `tennis`, `football`, and `cricket` — 41 zero-argument commands were failing, plus `golf.get_leaderboard`/`get_schedule` and `cricket.get_news`. Only `site.api.espn.com` was affected; `site.web.api`, `sports.core.api`, `www.espn.com`, and `cdn.espn.com` were fine, which is why `get_standings` was the lone survivor. The User-Agent is now derived from the running interpreter (so it never misreports the client), identifies the project, and is overridable per deployment via `SPORTS_SKILLS_USER_AGENT`. `football` no longer carries a duplicate copy of the constant; `polymarket` deliberately keeps its own, because its edge rejects what ESPN's requires.
- **A single denied host took out every ESPN command:** `espn_request` (and football's private equivalent) now retry a denied request against `site.web.api.espn.com`, which serves the identical `/apis/site/v2/...` surface — same paths, query semantics, and response shapes, verified across 7 resources and 3 sports. Only access-denial codes trigger the retry; a 404 does not, since a missing resource is missing everywhere.
- **`tennis.get_scoreboard` reported success on total failure:** the combined ATP+WTA path logged each tour's error and returned `status=True` with `count=0`, indistinguishable from "no tournaments today". It now errors when every tour fails, and flags `partial=True` with `warnings[]` when only some do.
- **`football.get_daily_schedule` silently served ~55% of fixtures:** when the ESPN leg failed it fell through to the openfootball fallback, which covers far fewer competitions, and reported plain success (43 events / 8 competitions vs. 95 / 19 for the same date). Degraded responses now carry `partial=True` and a `warnings[]` entry naming what was lost.
- **Upstream error bodies reached callers verbatim:** an HTML block page arrived as several hundred bytes of markup, and a JSON envelope as `{"error":{"message":"No stats found.","code":404}}` — which reads as data rather than a failure. Both are now collapsed to one line carrying the status, host, and the upstream's own sentence. `kalshi` shared the JSON leak and routes through the same helper.
- **Season-scoped stats returned nothing for months every offseason (7 sports, 20 call sites):** `get_team_stats`, `get_player_stats`, and `get_futures` derived their season from the calendar year, so between a season's end and its successor's first game they queried a year with no data and returned a bare upstream 404. A shared `fetch_season` helper now steps an *implied* season back one year and reports the substitution in `warnings[]`, while an explicitly requested season still surfaces its own error rather than quietly answering about a different year.
- **`get_team_schedule`, `get_standings`, and `get_rankings` reported the wrong season (7 sports, 16 call sites):** the echoed `season` came from ESPN's response envelope, which always names the *current* season regardless of the filter applied to the events. Requesting 2024 returned correct 2024 events labelled `season: 2026` (2027 for basketball). The requested season now wins.
- **`pip install sports-skills[nfl]` failed outright on Python 3.12+:** `nfl-data-py` pins `pandas<2`, whose last release has no wheels for 3.12/3.13, so installation died building pandas from source. It also silently downgraded pandas to 1.5.3 on 3.11, and the `[all]` extra demanded `pandas>=2.0` and `nfl-data-py` simultaneously — an unsatisfiable pair. `nfl-data-py` is now scoped to `python_version < '3.10'`, where it is the only available backend; 3.10+ installs `nflreadpy` and keeps pandas 2.x.
- **`get_nflverse_player_stats` / `get_nflverse_team_stats` returned weekly rows labelled as season stats:** both passed `stat_type="season"`, which is not a parameter of nflreadpy's loaders (the keyword is `summary_level`), so the `except TypeError` branch swallowed it and silently fell back to per-game rows. Both now return regular-season aggregates by default and accept `summary_level` (`reg`/`post`/`reg+post`/`week`) plus a `week` filter; an aggregate level combined with `week` is reported rather than silently dropped. Both new params are exposed through the CLI.
- **`get_nflverse_team_stats` returned schedule rows as team stats on the `nfl_data_py` backend:** that backend has no team-stat table, and the loader substituted `import_schedules`, so callers got game metadata (`gameday`, `weekday`, moneylines) inside a `stats` object with `status=True`. It now returns an explanatory error.
- **Four `get_nflverse_*` functions failed on their default season every offseason:** nflverse publishes the upcoming season's schedule months before its rosters, player stats, team stats, and play-by-play exist for it, so the derived tables failed with a raw `ValueError: Season must be between 1999 and 2025`. An implied season now steps back a year and reports the substitution; an explicitly requested season still surfaces the upstream error.
- **nflverse and ESPN data could not be joined:** nflverse schedules carry an `espn` column holding the exact ESPN event ID, but the normalizer discarded it along with `pfr` and `gsis`. Schedule events now expose `espn_event_id`, `pfr_game_id`, and `gsis_game_id`, so an nflverse row feeds straight into `get_game_summary` / `get_play_by_play` / `get_win_probability`. Numeric ids are coerced so the float-valued backend yields `"401671789"` rather than `"401671789.0"`.
- **ESPN team abbreviations matched nothing in nflverse filters:** ESPN spells two clubs `LAR` and `WSH` where nflverse uses `LA` and `WAS`, so those filters returned an empty success. The `team` filters now translate both spellings. Relocations (`OAK`/`LV`, `SD`/`LAC`, `STL`/`LA`) are deliberately not aliased, since nflverse uses the era-correct abbreviation and mapping them would corrupt historical queries. A `team` filter matching no rows now reports `warnings[]` instead of an empty list, and `limit` on play-by-play flags `truncated`.
- **Schedule rows exposed the result total as a betting field:** `total` (combined points scored) sat beside `spread_line` and the moneylines while `total_line` (the actual over/under) was dropped, so market code de-vigged against the wrong number. Both fields are now present and documented.
- **`get_nflverse_*` raised on a missing optional dependency:** the `ImportError` from the provider loader propagated as an unhandled traceback, contrary to the project rule that agent-facing skills fail with readable messages. All five now return `status=False` with the install hint.
- **Invalid American odds produced confident, wrong numbers (`betting`):** the conversion accepted values strictly between -100 and +100, which are not American prices, and the formula degrades inside that band — it even inverts the sign convention, reporting `-50` as a 33% chance when negative odds must mean a favourite (>50%). `0` returned an even-money 50%. Decimal odds passed as American (`1.91` → 98%) hit the same path, which is the most common way to trigger it. All four entry points (`convert_odds`, `devig`, `parlay_analysis`, `line_movement`) now reject the band with a message pointing at `from_format='decimal'` / `'probability'`.
- **`sports-skills betting convert_odds --odds=-110` was rejected outright:** the CLI registry marked `from_format` as required though it defaults to `"american"`, so the documented invocation failed on the interface the skill docs recommend using.
- **The entire `volleyball` skill was dead:** `get_standings`, `get_schedule`, and `get_results` returned HTTP 404 for **all 8 configured leagues** — 0 of 24 combinations worked. Nevobo embeds a season counter in both halves of a poule path (`competitie-eredivisie-1/…-eh-11` became `competitie-eredivisie/…-eh-12`), so the hardcoded paths expired when the season turned over and would expire again every year. Paths are now resolved from the Nevobo API by the parts that stay put — the competition family and the poule's letter code — and cached for 6 hours, with the configured path kept only as a fallback for when the API is unreachable. All 8 leagues serve standings (8–10 teams) and schedules (56–90 fixtures) again; `results` is legitimately empty until the 2026/27 season plays its first match.
- **`xctf.get_team_roster` emitted URL slugs its own search could not match:** rosters returned `name: "Amaya_Bharadwaj"` — the TFRRS name slug — so feeding a roster entry straight into `search_athlete` found nothing. Athletes now carry a readable `display_name` alongside the slug (which is still needed to build athlete URLs), closing the round trip.
- **A wrong `school` value returned a silently empty roster:** the parameter takes a TFRRS team slug (e.g. `CA_college_m_Stanford`), but a plain school name produced `status=True` with `count=0`, indistinguishable from a team with no athletes. When every roster page misses, the call now explains the expected format and quotes the upstream failure. A partial failure returns the data it did get plus a `warnings[]` entry.
- **`cbb.get_scoreboard` and `get_schedule` silently returned Top-25 games only:** the un-grouped ESPN scoreboard defaults to its Top-25 view, so an ordinary Friday showed 1 game instead of the 23 Division I games actually played — found by comparing sources during the NCAA-backend e2e. Both functions now default to ESPN group 50 (all of Division I); an explicit `group` still wins. This is a behaviour change: callers who relied on the undocumented Top-25 default should pass their grouping explicitly.
- **Every `site.api.espn.com`-backed command returned "Access Denied" (11 skills):** the shared `_USER_AGENT` was a partial browser string, which ESPN's edge rejects with a 403 while serving honest client User-Agents normally. Verified across `nfl`, `nba`, `wnba`, `nhl`, `mlb`, `cfb`, `cbb`, `golf`, `tennis`, `football`, and `cricket` — 41 zero-argument commands were failing, plus `golf.get_leaderboard`/`get_schedule` and `cricket.get_news`. Only `site.api.espn.com` was affected; `site.web.api`, `sports.core.api`, `www.espn.com`, and `cdn.espn.com` were fine, which is why `get_standings` was the lone survivor. The User-Agent is now derived from the running interpreter (so it never misreports the client), identifies the project, and is overridable per deployment via `SPORTS_SKILLS_USER_AGENT`. `football` no longer carries a duplicate copy of the constant; `polymarket` deliberately keeps its own, because its edge rejects what ESPN's requires.
- **A single denied host took out every ESPN command:** `espn_request` (and football's private equivalent) now retry a denied request against `site.web.api.espn.com`, which serves the identical `/apis/site/v2/...` surface — same paths, query semantics, and response shapes, verified across 7 resources and 3 sports. Only access-denial codes trigger the retry; a 404 does not, since a missing resource is missing everywhere.
- **`tennis.get_scoreboard` reported success on total failure:** the combined ATP+WTA path logged each tour's error and returned `status=True` with `count=0`, indistinguishable from "no tournaments today". It now errors when every tour fails, and flags `partial=True` with `warnings[]` when only some do.
- **`football.get_daily_schedule` silently served ~55% of fixtures:** when the ESPN leg failed it fell through to the openfootball fallback, which covers far fewer competitions, and reported plain success (43 events / 8 competitions vs. 95 / 19 for the same date). Degraded responses now carry `partial=True` and a `warnings[]` entry naming what was lost.
- **Upstream error bodies reached callers verbatim:** an HTML block page arrived as several hundred bytes of markup, and a JSON envelope as `{"error":{"message":"No stats found.","code":404}}` — which reads as data rather than a failure. Both are now collapsed to one line carrying the status, host, and the upstream's own sentence. `kalshi` shared the JSON leak and routes through the same helper.
- **Season-scoped stats returned nothing for months every offseason (7 sports, 20 call sites):** `get_team_stats`, `get_player_stats`, and `get_futures` derived their season from the calendar year, so between a season's end and its successor's first game they queried a year with no data and returned a bare upstream 404. A shared `fetch_season` helper now steps an *implied* season back one year and reports the substitution in `warnings[]`, while an explicitly requested season still surfaces its own error rather than quietly answering about a different year.
- **`get_team_schedule`, `get_standings`, and `get_rankings` reported the wrong season (7 sports, 16 call sites):** the echoed `season` came from ESPN's response envelope, which always names the *current* season regardless of the filter applied to the events. Requesting 2024 returned correct 2024 events labelled `season: 2026` (2027 for basketball). The requested season now wins.
- **`pip install sports-skills[nfl]` failed outright on Python 3.12+:** `nfl-data-py` pins `pandas<2`, whose last release has no wheels for 3.12/3.13, so installation died building pandas from source. It also silently downgraded pandas to 1.5.3 on 3.11, and the `[all]` extra demanded `pandas>=2.0` and `nfl-data-py` simultaneously — an unsatisfiable pair. `nfl-data-py` is now scoped to `python_version < '3.10'`, where it is the only available backend; 3.10+ installs `nflreadpy` and keeps pandas 2.x.
- **`get_nflverse_player_stats` / `get_nflverse_team_stats` returned weekly rows labelled as season stats:** both passed `stat_type="season"`, which is not a parameter of nflreadpy's loaders (the keyword is `summary_level`), so the `except TypeError` branch swallowed it and silently fell back to per-game rows. Both now return regular-season aggregates by default and accept `summary_level` (`reg`/`post`/`reg+post`/`week`) plus a `week` filter; an aggregate level combined with `week` is reported rather than silently dropped. Both new params are exposed through the CLI.
- **`get_nflverse_team_stats` returned schedule rows as team stats on the `nfl_data_py` backend:** that backend has no team-stat table, and the loader substituted `import_schedules`, so callers got game metadata (`gameday`, `weekday`, moneylines) inside a `stats` object with `status=True`. It now returns an explanatory error.
- **Four `get_nflverse_*` functions failed on their default season every offseason:** nflverse publishes the upcoming season's schedule months before its rosters, player stats, team stats, and play-by-play exist for it, so the derived tables failed with a raw `ValueError: Season must be between 1999 and 2025`. An implied season now steps back a year and reports the substitution; an explicitly requested season still surfaces the upstream error.
- **nflverse and ESPN data could not be joined:** nflverse schedules carry an `espn` column holding the exact ESPN event ID, but the normalizer discarded it along with `pfr` and `gsis`. Schedule events now expose `espn_event_id`, `pfr_game_id`, and `gsis_game_id`, so an nflverse row feeds straight into `get_game_summary` / `get_play_by_play` / `get_win_probability`. Numeric ids are coerced so the float-valued backend yields `"401671789"` rather than `"401671789.0"`.
- **ESPN team abbreviations matched nothing in nflverse filters:** ESPN spells two clubs `LAR` and `WSH` where nflverse uses `LA` and `WAS`, so those filters returned an empty success. The `team` filters now translate both spellings. Relocations (`OAK`/`LV`, `SD`/`LAC`, `STL`/`LA`) are deliberately not aliased, since nflverse uses the era-correct abbreviation and mapping them would corrupt historical queries. A `team` filter matching no rows now reports `warnings[]` instead of an empty list, and `limit` on play-by-play flags `truncated`.
- **Schedule rows exposed the result total as a betting field:** `total` (combined points scored) sat beside `spread_line` and the moneylines while `total_line` (the actual over/under) was dropped, so market code de-vigged against the wrong number. Both fields are now present and documented.
- **`get_nflverse_*` raised on a missing optional dependency:** the `ImportError` from the provider loader propagated as an unhandled traceback, contrary to the project rule that agent-facing skills fail with readable messages. All five now return `status=False` with the install hint.
- **Invalid American odds produced confident, wrong numbers (`betting`):** the conversion accepted values strictly between -100 and +100, which are not American prices, and the formula degrades inside that band — it even inverts the sign convention, reporting `-50` as a 33% chance when negative odds must mean a favourite (>50%). `0` returned an even-money 50%. Decimal odds passed as American (`1.91` → 98%) hit the same path, which is the most common way to trigger it. All four entry points (`convert_odds`, `devig`, `parlay_analysis`, `line_movement`) now reject the band with a message pointing at `from_format='decimal'` / `'probability'`.
- **`sports-skills betting convert_odds --odds=-110` was rejected outright:** the CLI registry marked `from_format` as required though it defaults to `"american"`, so the documented invocation failed on the interface the skill docs recommend using.
- **The entire `volleyball` skill was dead:** `get_standings`, `get_schedule`, and `get_results` returned HTTP 404 for **all 8 configured leagues** — 0 of 24 combinations worked. Nevobo embeds a season counter in both halves of a poule path (`competitie-eredivisie-1/…-eh-11` became `competitie-eredivisie/…-eh-12`), so the hardcoded paths expired when the season turned over and would expire again every year. Paths are now resolved from the Nevobo API by the parts that stay put — the competition family and the poule's letter code — and cached for 6 hours, with the configured path kept only as a fallback for when the API is unreachable. All 8 leagues serve standings (8–10 teams) and schedules (56–90 fixtures) again; `results` is legitimately empty until the 2026/27 season plays its first match.
- **`xctf.get_team_roster` emitted URL slugs its own search could not match:** rosters returned `name: "Amaya_Bharadwaj"` — the TFRRS name slug — so feeding a roster entry straight into `search_athlete` found nothing. Athletes now carry a readable `display_name` alongside the slug (which is still needed to build athlete URLs), closing the round trip.
- **A wrong `school` value returned a silently empty roster:** the parameter takes a TFRRS team slug (e.g. `CA_college_m_Stanford`), but a plain school name produced `status=True` with `count=0`, indistinguishable from a team with no athletes. When every roster page misses, the call now explains the expected format and quotes the upstream failure. A partial failure returns the data it did get plus a `warnings[]` entry.

### Improved
- **Docs and discovery caught up with the new backends:** the README gains an Analytics Coverage matrix (deep source, unique data, and history depth per US-sport skill — nflverse 1999+, NBA Stats 1946+, MLB Stats API 1901+, NHL API 1917+, NCAA for FCS/D2/D3 and the bracket) and refreshed skill/source/acknowledgment tables including the endpoint references the direct integrations were mapped from; the PyPI readme gains the analytics-backend summary; and the five upgraded skills' frontmatter descriptions and `skills/catalog.json` entries now name their second source and its capabilities, so agents route "shot chart", "pitch speed", "FCS", "D2/D3", and "bracket" requests to the right skill. The premium section now describes the upgrade hints as they behave after the handoff work (both interfaces, throttles and structural gaps, not just HTTP 429).
- **Premium handoff coverage:** upgrade hints now reach both interfaces and both trigger types. Previously a hint appeared only on CLI responses with a 429 — an event the package's own client-side throttling works to prevent — so the Python SDK path never saw one and structural coverage gaps produced plain errors. `wrap()` now attaches the same hints as the CLI (same `SPORTS_SKILLS_NO_UPGRADE_HINTS` opt-out), and connectors can flag responses the free sources structurally cannot serve via an internal marker that becomes a `licensed_data` hint. Wired at the seven football coverage refusals (competitions without an ESPN source, xG outside Understat's five leagues, missing-player data outside the Premier League). Requests the free tier does serve are untouched. Docs links emitted by hints, `sports-skills premium`, and the catalog now carry a per-surface `ref` parameter so visits are attributable server-side — the package itself still sends nothing anywhere.
- **Premium handoff coverage:** upgrade hints now reach both interfaces and both trigger types. Previously a hint appeared only on CLI responses with a 429 — an event the package's own client-side throttling works to prevent — so the Python SDK path never saw one and structural coverage gaps produced plain errors. `wrap()` now attaches the same hints as the CLI (same `SPORTS_SKILLS_NO_UPGRADE_HINTS` opt-out), and connectors can flag responses the free sources structurally cannot serve via an internal marker that becomes a `licensed_data` hint. Wired at the seven football coverage refusals (competitions without an ESPN source, xG outside Understat's five leagues, missing-player data outside the Premier League). Requests the free tier does serve are untouched. Docs links emitted by hints, `sports-skills premium`, and the catalog now carry a per-surface `ref` parameter so visits are attributable server-side — the package itself still sends nothing anywhere.
- **Premium handoff coverage:** upgrade hints now reach both interfaces and both trigger types. Previously a hint appeared only on CLI responses with a 429 — an event the package's own client-side throttling works to prevent — so the Python SDK path never saw one and structural coverage gaps produced plain errors. `wrap()` now attaches the same hints as the CLI (same `SPORTS_SKILLS_NO_UPGRADE_HINTS` opt-out), and connectors can flag responses the free sources structurally cannot serve via an internal marker that becomes a `licensed_data` hint. Wired at the seven football coverage refusals (competitions without an ESPN source, xG outside Understat's five leagues, missing-player data outside the Premier League). Requests the free tier does serve are untouched. Docs links emitted by hints, `sports-skills premium`, and the catalog now carry a per-surface `ref` parameter so visits are attributable server-side — the package itself still sends nothing anywhere.
- **Premium handoff coverage:** upgrade hints now reach both interfaces and both trigger types. Previously a hint appeared only on CLI responses with a 429 — an event the package's own client-side throttling works to prevent — so the Python SDK path never saw one and structural coverage gaps produced plain errors. `wrap()` now attaches the same hints as the CLI (same `SPORTS_SKILLS_NO_UPGRADE_HINTS` opt-out), and connectors can flag responses the free sources structurally cannot serve via an internal marker that becomes a `licensed_data` hint. Wired at the seven football coverage refusals (competitions without an ESPN source, xG outside Understat's five leagues, missing-player data outside the Premier League). Requests the free tier does serve are untouched. Docs links emitted by hints, `sports-skills premium`, and the catalog now carry a per-surface `ref` parameter so visits are attributable server-side — the package itself still sends nothing anywhere.
## [0.29.0]

### Added
- **`markets` momentum data layer (4 new commands):** primitives for detecting a prediction-market price swing mid-game and resolving the play that caused it, across NFL, MLB, NBA, NHL, WNBA, CFB, and CBB. `get_live_tick` fuses an ESPN summary (teams, clock) with the live Kalshi home price for an in-progress game; `resolve_game_market` resolves an ESPN event to its open/settled Kalshi winner-market ticker, structurally rather than by fuzzy title (both sides of a winner market share one location-based title, so the home side is identified from the ticker suffix), handling doubleheaders by embedded start time; `get_plays_near_timestamp` returns the ESPN play window `[timestamp - window, timestamp]` parsed from real UTC wallclocks; `get_mock_tick` is a deterministic timeline-slice reader for fixtures. MLB and WNBA are verified against live ESPN + Kalshi data; the other five leagues were out of season and are covered by unit tests and fixtures.
- **`football` head-to-head (`get_head_to_head`):** historical H2H results plus match stats (shots, corners, cards) via football-data.co.uk, with an aggregated win/draw/goal summary. Covers 11 European domestic leagues (EPL, Championship, La Liga, Serie A, Bundesliga, Ligue 1, Eredivisie, Primeira Liga, Scottish, Belgian, Turkish); same-division meetings only. Replaces the old "unavailable" stub. ESPN remains the fixture authority.
- **`football` team strength (`get_team_strength`):** ClubElo Elo rating for one team or a two-team comparison (Elo difference + favorite). European clubs; country-scoped name resolution that drops reserve teams and reports unresolved teams rather than guessing.
- **`football` match forecast (`get_match_forecast`):** ClubElo win/draw/loss + most-likely-scoreline forecast for a team's upcoming fixtures (~week-ahead horizon); a model-free baseline that pairs with the `kalshi`/`polymarket` skills.
- **Russian Premier League competition:** ESPN (standings/schedule/teams/match data) + ClubElo strength. Understat has no RFPL data, so xG is intentionally disabled.

### Improved
- **Coverage-aware skill docs:** `football-data/SKILL.md` gains a Coverage & Source Map (which endpoint has data where), a Combining Endpoints playbook (match preview, report, form, rivalry, odds check), and gotchas (pass IDs not ambiguous names, ClubElo off-season snapshot gaps, forecast horizon, H2H same-division-only).
- **Name resolution:** consolidated free-source name matching into one documented, per-provider overrides map (exceptions only, not a full team DB), backed by an offline drift-guard test over a committed ClubElo snapshot fixture. `_normalize_name` now strips apostrophes ("Nott'm Forest" → "Nottingham Forest").

### Fixed
- **Kalshi winner-market prices could be inverted (`markets`):** a `yes_cents <= 1 → ×100` shim meant to tolerate 0-1 probabilities also caught a genuine **1 cent** price and rescaled it to 100c. Real settled Kalshi markets quote the losing side at exactly 1c, so `resolve_game_market` reported teams that **lost** at a 100% win probability — verified against four real MLB games (COL@MIL, CHC@PIT, NYY@PHI, LAD@NYM, all home losses, all reported as 100c). Now reuses the migration-tolerant `_price_cents` helper already used by `get_market_price`/`get_live_tick`, so integer-cent and `*_dollars` payloads share one unit.
- **A Kalshi market from a different date could be paired with the game (`markets`):** the start-time disambiguation only ran when more than one candidate matched, so a lone candidate was accepted regardless of its date. Asking for a finished game returned the same teams' *next* game (the only market still open) fused with the finished game's ESPN frame. Candidates whose embedded start is more than 12h from the ESPN start are now rejected, and no match returns a clean error rather than a plausible tick built from two different games.
- **Time-less Kalshi event tickers failed to parse (`markets`):** the ticker-tail pattern required a 4-digit HHMM segment, but some series omit it (e.g. the real `KXWNBAGAME-26JUL17SEAIND`), so those tails yielded no team pair and matching silently fell back to title-only. The time segment is now optional; only start-time doubleheader disambiguation degrades for such series.
- **`uv` could not resolve the project on Python 3.9:** `nflreadpy` requires >=3.10 while the project declared >=3.9, so locking failed outright. `nflreadpy` is now gated behind a `python_version >= '3.10'` marker (3.9 falls back to `nfl-data-py`, which the provider loader already prefers-then-falls-back through), and `requires-python` is `>=3.9.10` because `py-clob-client-v2` requires it.
- **`nflverse` commands returned no data on Python >=3.10:** `nflreadpy` returns polars frames and the normalizer converts them with `.to_pandas()`, which needs `pyarrow` — undeclared, so every `get_nflverse_*` call raised `ModuleNotFoundError`. `pyarrow` now ships with the `nfl`/`all` extras under the same >=3.10 marker, and a declaration guard test keeps the pairing from drifting again.
- **Soccer summary normalizers could raise on a null boxscore (`football`):** `summary.get("boxscore", {})` returns `None` when the key is present with a null value, so `.get` on it would raise. Both the statistics and lineup normalizers now coerce defensively. ESPN's soccer endpoints send a stub `boxscore: {"teams": [...]}` rather than a null, so this is a defensive guard rather than a fix for observed behavior.
- Uncovered leagues on the new football endpoints degrade gracefully with an informative message instead of returning empty/erroring silently.

## [0.28.1]

### Improved
- **Agent/Hermes safety contract:** added root `AGENTS.md` and `.hermes.md`, plus machine-readable `skills/catalog.json`, so autonomous agents can default to read-only sports data and identify high-risk premium/trading workflows.
- **Polymarket namespace split:** kept `polymarket` read-only for market discovery/prices/order books, and moved wallet-backed order management to the explicit `polymarket-trading` skill and CLI namespace.
- **Premium install guidance:** replaced default `curl | bash` instructions with `pipx` / `uv tool` / pip installs and an inspect-before-run fallback.

### Fixed
- **Agent contract regression tests:** added tests that ensure read-only catalog skills do not expose financial-execution verbs and that read-only Polymarket docs do not include wallet-secret guidance.

## [0.28.0]

### Added
- **`esports` skill (keyless, stdlib-only):** Dota 2 via OpenDota (`get_pro_matches`, `get_leagues`, `get_pro_teams`, `get_match`) and League of Legends esports via Leaguepedia Cargo (`get_lol_tournaments` + a generic `lol_cargo_query`). Handles Leaguepedia's in-body `ratelimited` response on HTTP 200 and its CC-BY-SA / custom-User-Agent requirements; token-bucket rate limiting and a TTL cache throughout.
- **Esports odds on the prediction-market skills:** `kalshi.get_esports_odds` (CS2/LoL/Dota2 — implied probability + derived decimal odds; prices on the same 0-100 cent scale as every other kalshi command via the migration-tolerant `_price_cents`/`_volume_units` helpers) and `polymarket.get_esports_events` (`tag_slug=esports`, prices via the existing `_normalize_event`).

### Fixed
- **`get_game_summary` returned a hollow box score and empty scoring plays across ESPN sports:** player rows live under `boxscore["players"]` (not `boxscore["teams"]`, which carries only team aggregates), and ESPN omits the top-level `scoringPlays` key for basketball/hockey/baseball — so the box score `athletes` and `scoring_plays` came back empty while the call still reported success. Added shared `normalize_boxscore` / `normalize_scoring_plays` helpers in `_espn_base.py` (box score now reads the `players` sub-tree and preserves team aggregates as `team_stats`; scoring plays fall back to the `plays[]` array, backfilling team identity) and routed **all seven** ESPN game-summary connectors through them — NBA, NHL, MLB, WNBA, and now NFL, CFB, and CBB. The helpers also tolerate `null` `boxscore`/`plays` payloads (not-started games) instead of raising. Thanks @Squidy247-goat for the original NBA/NHL/MLB/WNBA fix.

## [0.27.1]

### Added
- **`catalog` advertises the premium tier:** `sports-skills catalog` gains an additive `tiers` block describing the `open` (MIT) and `premium` (Machina) tiers alongside the existing `modules` list. Top-level `modules` is unchanged — byte-identical, back-compat verified — so downstream consumers (e.g. sportsclaw's `discoverAvailableSkills`) are unaffected. `premium_tier()` is static metadata only (skills, `activate`, `requires`, a local `which machina` check, docs URL); no secrets, no network.
- **`licensed_data` upgrade trigger:** registered in `_premium.TRIGGERS`, so `build_hint("licensed_data")` returns a structured upgrade block (the stub previously returned `None`). Not yet auto-emitted at runtime — `attach()` still fires only on HTTP 429.

### Fixed
- **Machina docs URL now uses HTTPS** (`http://docs.machina.gg/` → `https://docs.machina.gg/`).

## [0.27.0]

### Added
- **`sports-skills premium` command:** detects `machina-cli` (or installs it with `--install`) and prints the next setup steps to connect to licensed and real-time data feeds. Supports `--json` for machine-readable output.
- **`upgrade` field on rate-limited responses:** when a public API returns HTTP 429, the JSON response now includes an additive `upgrade` field pointing at `sports-skills premium`. Existing response data is unchanged. Suppress with `SPORTS_SKILLS_NO_UPGRADE_HINTS=1`.

## [0.26.6]

### Fixed
- **Polymarket WC (and other sports) winner markets were invisible — only props returned:** `search_markets`, `get_todays_events`, and the keyword event search queried Gamma `/events` with `order=startDate&ascending=false`. Many Polymarket events carry placeholder start dates (a World Cup 1X2 event for a June 15 game shows an April date), so startDate-desc sorting buried the liquid moneyline/1X2 winner events past the 100-event limit — callers got only the prop events (first-to-score, corners, totals) and concluded "no winner market exists." Empirically, `/events?series_id=11433&order=startDate&ascending=false` returned **0** events with a moneyline market while `order=volume` returned **56**. Switched those event queries to `order=volume&ascending=false`, which surfaces the liquid tradeable markets first (also a better default for traders). `get_todays_events(sport="fifwc")` now returns 33 moneyline markets where it returned 0; `search_markets(query="Spain", sport="fifwc", sports_market_types="moneyline")` now returns "Will Spain win on 2026-06-15?" @ 0.925 etc. with CLOB token ids.

## [0.26.5]

### Fixed
- **Polymarket trading was completely broken by the CLOB v2 migration:** every order through `polymarket.create_order` / `market_order` died with `order_version_mismatch` ("invalid order version, please use the latest clob-client") after Polymarket's late-April-2026 CLOB v2 migration. The old `py_clob_client` SDK was archived and is permanently broken against the migrated backend. Migrated all trading to **`py-clob-client-v2`** (the `polymarket` extra now depends on `py-clob-client-v2>=1.0.1` instead of `py_clob_client`). API changes handled internally: `create_and_post_order` / `create_and_post_market_order` with `PartialCreateOrderOptions(tick_size=...)`, `Side`/`OrderType` enums, `create_or_derive_api_key`, `get_open_orders`, `cancel_orders([id])`. Verified end-to-end with real matched on-chain orders (EOA, signature_type 0). Also adds `funder` support (env `POLYMARKET_FUNDER_ADDRESS` or `configure(funder=...)`) for proxy/email wallets. Read-only market data (prices, order books, events) was unaffected and is unchanged.

## [0.26.4]

### Fixed
- **`polymarket get_order_book` reported garbage best prices on liquid books:** the CLOB `/book` endpoint returns price levels with the BEST price at the END of each array (bids ascending, asks descending), but the parser took index 0 of both — so a deeply liquid 0.23/0.24 book (618k shares at the bid) was reported as `best_bid=0.01 / best_ask=0.99 / spread=0.98`. Any consumer using the tool for liquidity checks (e.g. trading agents gating on spread) would wrongly reject every liquid market. Best bid/ask are now computed as max(bids)/min(asks) with no ordering assumption, and the returned `bids`/`asks` arrays are sorted best-first so consumers reading `[0]` get the touch.

## [0.26.3]

### Fixed
- **`betting devig` was unusable through the CLI:** the CLI's `_FLOAT_PARAMS` coercion force-floated every `--odds` value, but `devig` takes comma-separated odds for ALL outcomes (e.g. `--odds=-230,+330,+750`), so any multi-outcome call died with `Invalid value for --odds … (expected a number)` — including for agents calling through tool bridges (the sportsclaw engine invokes commands via this CLI). Comma-separated values now pass through as strings; single values still coerce to float for `convert_odds`. Commands validate the shape downstream and fail gracefully either way.
- **Kalshi `/events` pagination — the soonest games were silently dropped:** `kalshi.search_markets` and `kalshi.get_todays_events` fetched a single un-paged `/events` page per series (Kalshi caps pages at 200 items) and clamped `limit` at 200 total. For multi-series sports like `worldcup` (500+ open markets) the tail of the response — the EARLIEST matchdays, e.g. Brazil vs Morocco on 2026-06-13 with $300k+ volume — never appeared in results while later matchdays did. Both commands now follow Kalshi's cursor until each series is exhausted, and `limit` accepts up to 1000 (default unchanged at 50). A later-page failure returns the partial result instead of nothing.

## [0.26.2]

### Added
- **`world-cup` premium skill (prompt-only):** routes agents to the hosted World Cup Intelligence project's MCP server via `machina-cli` — read-only fixtures/standings/squads/injuries + live Kalshi/Polymarket market state + AI-grounded briefs, joined under canonical machina URNs. Mirrors the `machina` gateway pattern: free MIT SKILL.md, no local code, no shipped keys, metered server-side.

### Improved
- **F1 session loading:** `get_session_data`, `get_driver_info`, `get_team_info`, `get_driver_comparison` (error path), and `get_race_results` now load sessions with `laps=False, telemetry=False, weather=False, messages=False` — the heavy lap/telemetry downloads were fetched and never used. `get_lap_data` keeps lap loading but skips telemetry/weather/messages. `get_session_data` now also returns a `results` list (position, driver, team, status, grid, Q1-Q3/points/time where applicable).

## [0.26.1]

### Improved
- **Tool schemas: 100% param descriptions (was 77%):** the generated tool schemas (`sports-skills <module> schema`) are what agents read to decide arguments — 107 params across betting, kalshi, polymarket, football, and f1 had no description, so models guessed argument shapes (issue #69 item 3). Every wrapper now carries a Google-style `Args:` section that flows into the schemas; a new test guard fails CI if a future command ships an undocumented param.

### Fixed
- **`polymarket.get_price_history` fidelity documented as seconds — it is minutes:** verified empirically (fidelity=60 → hourly points, 1440 → daily).

## [0.26.0]

### Added
- **`markets.match_markets(sport, date)` — cross-venue game matching:** pairs the same game across Kalshi and Polymarket. Single-game markets encode `{date, away, home}` deterministically in Kalshi event tickers (`KXMLBGAME-26JUN062210NYMSD`) and Polymarket slugs (`mlb-nym-sd-2026-06-06`); games are joined on date + team codes, with fuzzy title matching as a fallback for leagues where the venues use different code conventions (e.g. World Cup ISO vs FIFA country codes). Each match carries the Kalshi market tickers and the Polymarket moneyline token IDs, so prices can be compared directly without keyword searching.
- **`markets.get_market_price(venue, ..., at_time)` — unified point-in-time prices:** one shape for both venues — `yes`/`no` sides as 0-1 probabilities. Live price by default; pass `at_time` (Unix or ISO 8601) for the price as of any past moment (backed by Kalshi candlesticks / Polymarket price history).
- **`markets.get_price_history(venue, ..., interval)` — unified price history:** `{timestamp, price}` points (0-1 yes probability) at `1m`/`1h`/`1d` resolution, same shape regardless of venue.

### Fixed
- **CLI silently dropped space-separated flag values:** `--query FIFA` parsed the flag as a boolean and discarded the value (searching for `"true"`), returning silently-empty results. Both `--flag=value` and `--flag value` forms now work, and a value-expecting flag with no value fails loudly.
- **CLI raised a raw traceback on wrong-typed values:** `--season_year=premier-league-2026` crashed with `ValueError`. Bad values now return a structured error (`{"status": false, "message": "Invalid value for --season_year: ... (expected an integer)."}`) with exit code 1.
- **`polymarket.get_event_details(slug=...)` returned a 422:** the Gamma API resolves slugs via the `?slug=` query param, not the path (which must be a numeric id). Slug lookups now work.

## [0.25.3]

### Added
- **`kalshi.get_market_orderbook(ticker, depth)`:** wraps Kalshi's public `/markets/{ticker}/orderbook` endpoint. Returns the yes/no bid depth, preferring the current `orderbook_fp` dollar-string levels with a fallback to the legacy integer-cent `orderbook` form.

## [0.25.2]

### Fixed
- **Kalshi compact prices were all zero:** Kalshi's API migrated from integer-cent price fields (`yes_bid: 29`) to dollar-string fields (`yes_bid_dollars: "0.2900"`), and nested market objects on `/events` now carry only the dollar form — so `search_markets`' compact records returned `yes_bid`/`no_bid`/`last_price`/`volume` as 0 for **every sport**. Prices now fall back to converting the `*_dollars` strings to cents (keeping the documented 0-100 unit) and volume falls back to `volume_fp`.
- **`get_todays_events` nested markets:** the same migration left nested markets without the documented cent fields; they are now re-injected (`yes_bid`/`no_bid`/`last_price`/`volume`) alongside the raw `*_dollars` form.
- **`markets.evaluate_market` with `kalshi_ticker`:** read the dead legacy field off raw `get_market` payloads — market probability was silently 0.0, which both failed the evaluation and blocked the Polymarket search fallback. Now reads either field form, and a zero/missing price falls through to the search fallback.

## [0.25.1]

### Added
- **`worldcup` sport key for Kalshi:** FIFA World Cup 2026 markets live in dedicated series (`KXMENWORLDCUP`, `KXWCGAME`, `KXWCGROUPQUAL`, `KXWCSTAGE`, …) that were unreachable before — `kalshi.search_markets` without a sport scans a single unfiltered `/events` page (all of Kalshi: politics, weather, …), so World Cup queries always returned 0. `search_markets(sport="worldcup")` and `get_todays_events(sport="worldcup")` now fan out across 10 World Cup series.
- **`worldcup` in the cross-venue markets module:** `KALSHI_SERIES["worldcup"] = "KXWCGAME"` (match winners), `POLYMARKET_SPORTS["worldcup"] = "fifwc"` (Polymarket's FIFA World Cup sport code), and `worldcup` joins the `football`/`soccer` meta-sport fan-out — `get_sport_markets(sport="football")` now surfaces World Cup match markets on both venues.

## [0.25.0]

### Added
- **`cricket` module + `cricket-data` skill:** new sport coverage across two data planes.
  - **ESPN live-ish:** `get_series` (active series discovery), `get_scoreboard` (live/completed match scores), `get_standings` (tournament tables), `get_game_summary` (full event detail), `get_news` (series-scoped headlines).
  - **Cricsheet historical:** `get_competitions` (supported competition registry), `get_matches` (match-level results with optional season filter), `get_match_deliveries` (ball-by-ball delivery data, innings-filterable), `get_player_stats` (aggregated batting + bowling stats across a competition), `find_player` (fuzzy name lookup against the Cricsheet player registry).
  - Data is downloaded on first use and cached locally; Cricsheet data carries required ODC-BY 1.0 attribution in every response envelope.
  - CLI registered under `sports-skills cricket <command>`; skill documentation at `skills/cricket-data/SKILL.md`.

## [0.24.4]

### Added
- **`machina` skill restored:** restored the prompt-only `machina` gateway skill to the open-source repository and documentation.

## [0.24.2]

### Fixed
- **Site footer:** corrected the Discord invite URL from the broken `discord.gg/machina` placeholder to the canonical `discord.gg/PBYd6FbBSK` (matches the link in README.md).
- **Site footer:** removed the self-referential `skills.sh` link — the page is already at sports-skills.sh, so the link was a no-op.

## [0.24.1]

### Added
- **`site/build.py` — Jinja2 marketplace generator.** Replaces the hand-maintained `site/index.html` with a build system that reads SKILL.md frontmatter and emits a 21-skill marketplace under `site/dist/`. Editing a SKILL.md now auto-propagates to the published site on the next release.
- **CLI registry augmentation.** When `sports_skills` is importable in the build environment, `build.py` merges CLI-registered commands into each skill's table — so `kalshi`, `polymarket`, `nba-data`, `cbb-data`, and friends now show their full surface (e.g. polymarket: 12 → 20 commands, kalshi: 8 → 14) without anyone having to hand-edit individual SKILL.md tables.
- **`machina-templates` integration in CI.** The site build workflow now checks out the public `machina-sports/machina-templates` sibling repo so pro-tier skills (`mkn-constructor` etc.) appear in the marketplace.

### Fixed
- **`extract_commands()` handles 4-column tables.** `sports-news` and `metadata` use a wider table shape (`| Command | Required | Optional | Description |`) that the original 2-column regex skipped — now takes first cell as name + last as description.
- **`extract_commands()` falls back to Quick Start parsing.** `betting` and `markets` document commands as bash one-liners rather than tables; a fallback parser now picks up `sports-skills <module> <cmd>` invocations.
- **Templates render "prompt-only" for skills without a CLI surface** (`machina`, `sports-reporter`, `mkn-constructor`) instead of "0 commands".

## [0.24.0]

### Added
- **`skills/metadata/SKILL.md`** — restored the missing SKILL.md for the metadata module. The Python module and CLI commands have shipped since PR #31 but the SKILL.md was never written, so agents couldn't discover the skill via the standard SKILL.md spec.

### Changed
- **`skills/machina/SKILL.md`** — rewrote to add the required YAML frontmatter (was the only SKILL.md in the repo missing it), explicit project-selection step, common-errors recovery table, and an honest description of how the Machina MCP server is reached (via the agent harness's MCP config, not via `machina-cli`).
- **README** — aligned every per-skill command table with the current CLI surface. Counts updated across football, NFL (now includes nflverse-backed commands), NBA (live commands), WNBA, NHL, MLB, CFB, CBB (March Madness BPI tools), golf, F1 (telemetry / comparisons), Polymarket (CLOB trading), Kalshi, plus full sections for the previously undocumented `betting`, `markets`, `sports-reporter`, `machina`, and `metadata` skills.
- **`site/index.html`** — refreshed hero badges, stats, all 15 existing skill cards, added 6 new skill cards (xctf, metadata, betting, markets, sports-reporter, machina), and added XC&Track / Volleyball / Tools&Workflows / Metadata cards to the Coverage section.

### Fixed
- **CI:** Migrated the `Sports Skills Site Build` workflow from Docker Hub to GitHub Container Registry (ghcr.io). Pushes now use the auto-provisioned `GITHUB_TOKEN` instead of long-lived `DOCKER_USERNAME` / `DOCKER_PASSWORD` / `REGISTRY_URL` secrets, which had been rejecting pushes since v0.20.0 (five consecutive release failures). The AKS deployment's `imagePullSecret` needs to be updated cluster-side to authenticate against ghcr.io.

## [0.9.4]

### Changed
- **Docs:** Added dedicated README_PYPI.md for PyPI users showing pip/uv install and Python SDK usage

## [0.9.3] - 2026-02-25

### Fixed
- **Football:** Refactored `_params()` return shape to `{"params": {...}}` to strictly conform to the Machina sports connector contract (PR #27).

# Changelog

All notable changes to this project will be documented in this file.

## [0.7.0] - 2026-02-21

### Added
- **Cross-Sport ESPN Commands:** Added 34 new command functions across 7 US team sports (NFL, NBA, WNBA, NHL, MLB, CFB, CBB) via shared normalizers.
  - New endpoints include `get_injuries`, `get_transactions`, `get_futures`, `get_depth_chart`, `get_team_stats`, and `get_player_stats`.
- **Expanded Football Coverage:** Added 17 new leagues to the `football-data` skill, bringing the total to 30 competitions.
  - New coverage includes Men's (Liga MX, Liga Argentina, Scottish Premiership, Belgian Pro League, Turkish Super Lig, J.League, A-League Men), Women's (NWSL, WSL, Liga F, Premiere Ligue, A-League Women, UEFA Women's Champions League, FIFA Women's World Cup), and European competitions (Europa League, Conference League, Copa Libertadores).

### Changed
- **Anthropic Level-3 Skill Architecture:** Major refactor to align with Anthropic's Level-3 architecture.
  - Extracted large payloads (team IDs, season schemas) into a new `references/` directory for on-demand loading.
  - Added deterministic bash/python param validators in the `scripts/` directory to prevent hallucinated API requests.
  - Migrated `SKILL.md` files from command lists to workflow recipes to improve agent reasoning.

## [0.6.0] - 2026-02-20

### ⚠️ Breaking Changes

- **`odds` field schema change** — The `odds` field in all ESPN scoreboard responses (NFL, NBA, WNBA, NHL, MLB, CBB, CFB) has changed from a **list of dicts** to a **single dict or `None`**.

  **Before (`0.5.x`):**
  ```python
  game["odds"]  # → [{"provider": "DraftKings", "details": "NE -6.5", "over_under": 220.5}]
  ```

  **After (`0.6.0`):**
  ```python
  game["odds"]  # → {"provider": "DraftKings", "details": "NE -6.5", "moneyline": {...}, "spread_line": {...}, "total": {...}, "open": {...}} or None
  ```

  **Migration:** Replace `game["odds"][0]["over_under"]` with `game["odds"]["over_under"]` (guard with `if game["odds"]`). ESPN only ever returns one provider (DraftKings), so the list wrapper was unnecessary abstraction.

### Added
- **Enriched ESPN odds parsing** across all 7 ESPN sport connectors (NFL, NBA, WNBA, NHL, MLB, CBB, CFB) via shared `normalize_odds()` in `_espn_base`
- Full DraftKings data now extracted: moneyline (home/away), spread with juice, total with juice, opening lines for line movement tracking, and favorite/underdog designation
- Three-way moneyline support for soccer (home/draw/away)
- `normalize_odds()` returns `None` when no odds are available (games in progress, final, or pre-odds)
- **CI infrastructure** — GitHub Actions workflow running lint and tests on PRs and pushes to main
- **ruff** linting (Python 3.10 target, line-length 120)
- **pytest** suite — 56 tests covering module imports, CLI registry, response envelope, cache, retry logic, and `normalize_odds` edge cases
- `py.typed` marker for PEP 561 compliance

## [0.4.0] - 2026-02-18

### Added
- **NBA data** — 8 commands via ESPN: scoreboard, standings, teams, roster, schedule, game summary, leaders, news
- **WNBA data** — 8 commands via ESPN: scoreboard, standings, teams, roster, schedule, game summary, leaders, news
- **NFL data** — 9 commands via ESPN: scoreboard, standings, teams, roster, schedule, team schedule, game summary, leaders, news
- Season-aware statistical leaders for NBA and WNBA — auto-derives current season from system date, avoids offseason 404s
- Postseason support for NFL schedule and scoreboard (Wild Card through Super Bowl as weeks 19-23)

### Fixed
- NFL `get_teams` connector now accepts optional `request_data` arg — previously caused a positional arg error via CLI
- NBA `get_schedule` season/date param collision — `date` now takes priority over `season` (were writing to same ESPN param key)
- WNBA `get_leaders` offseason 404 — switched to season-scoped ESPN core API endpoint with regular season type

## [0.2.0] - 2026-02-16

### Added
- HTTP retry with exponential backoff across all data sources (ESPN, Understat, FPL, Transfermarkt)
- Smart retry classification: transient errors (5xx, 429, timeouts) retry up to 3 attempts; client errors (4xx) fail immediately
- Extra backoff for 429 rate-limit responses
- Structured logging via `logging` module for request failures
- Upcoming fixtures in `get_team_schedule` — ESPN's `fixture=true` param now fetched and merged with past results

### Fixed
- CLI errors now output JSON on stdout (for agents) alongside stderr text (for humans) — agents no longer see silent failures
- Standardized error dicts across all HTTP helpers (`{"error": True, "status_code": N, "message": "..."}`)
- League-probing requests (team schedule, team profile, event resolution) skip retries to avoid wasting 60+ requests on ESPN 500s for wrong team/league combos

## [0.1.0] - 2026-02-01

Initial release.

- Football data: 20 commands across 12 leagues (ESPN, FPL, Understat, Transfermarkt)
- Formula 1: 6 commands via FastF1
- Prediction markets: Kalshi (12 commands) and Polymarket (11 commands)
- Sports news: RSS/Atom feeds and Google News
- CLI (`sports-skills`) and Python SDK
