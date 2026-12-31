"""CLI entry point for sports-skills.

Usage:
    sports-skills <module> <command> [--param=value ...]

Examples:
    sports-skills football get_season_standings --season_id=premier-league-2025
    sports-skills polymarket get_sports_markets --limit=20
    sports-skills kalshi get_markets --series_ticker=KXNBA
    sports-skills news fetch_items --query="Arsenal" --limit=5
    sports-skills images find_images --name="Bukayo Saka" --min_long_edge=3840
    sports-skills f1 get_race_schedule --year=2025
    sports-skills nfl get_scoreboard
    sports-skills nfl get_standings --season=2025
    sports-skills golf get_leaderboard --tour=pga
"""

import argparse
import json
import sys

from sports_skills import _premium, _storefront

# Optional row-shaping params for wide/long endpoints (see sports_skills._shaping)
_SHAPING = ["sort_by", "descending", "limit", "fields"]

# Registry of modules → commands → functions (lazy-loaded)
_REGISTRY = {
    "football": {
        "get_current_season": {"required": ["competition_id"]},
        "get_competitions": {},
        "get_competition_seasons": {"required": ["competition_id"]},
        "get_season_schedule": {"required": ["season_id"]},
        "get_season_standings": {"required": ["season_id"]},
        "get_season_leaders": {"required": ["season_id"]},
        "get_season_teams": {"required": ["season_id"]},
        "search_player": {"required": ["query"]},
        "get_player_status": {"required": ["player_name"], "optional": ["timezone"]},
        "search_team": {"required": ["query"], "optional": ["competition_id"]},
        "get_team_profile": {"required": ["team_id"], "optional": ["league_slug"]},
        "get_daily_schedule": {"optional": ["date"]},
        "get_event_summary": {"required": ["event_id"]},
        "get_event_lineups": {"required": ["event_id"]},
        "get_event_statistics": {"required": ["event_id"]},
        "get_event_timeline": {"required": ["event_id"]},
        "get_team_schedule": {
            "required": ["team_id"],
            "optional": ["league_slug", "season_year", "competition_id"],
        },
        "get_head_to_head": {
            "required": ["team_id", "team_id_2"],
            "optional": ["league_slug", "max_seasons"],
        },
        "get_team_strength": {
            "required": ["team_id"],
            "optional": ["team_id_2", "date", "league_slug", "max_seasons"],
        },
        "get_match_forecast": {
            "required": ["team_id"],
            "optional": ["team_id_2", "league_slug"],
        },
        "get_event_xg": {"required": ["event_id"]},
        "get_event_players_statistics": {"required": ["event_id"]},
        "get_missing_players": {"required": ["season_id"]},
        "get_season_transfers": {
            "required": ["season_id"],
            "optional": ["tm_player_ids"],
        },
        "get_player_profile": {"optional": ["player_id", "fpl_id", "tm_player_id"]},
        "get_player_season_stats": {"required": ["player_id"], "optional": ["league_slug"]},
        "get_player_game_log": {
            "required": ["player_id", "league_slug"],
            "optional": ["season", "season_type", *_SHAPING],
        },
    },
    "polymarket": {
        "get_sports_markets": {
            "optional": [
                "limit",
                "offset",
                "sports_market_types",
                "game_id",
                "active",
                "closed",
                "order",
                "ascending",
            ]
        },
        "get_sports_events": {
            "optional": [
                "limit",
                "offset",
                "active",
                "closed",
                "order",
                "ascending",
                "series_id",
                "sport",
            ]
        },
        "get_series": {"optional": ["limit", "offset"]},
        "get_market_details": {"optional": ["market_id", "slug"]},
        "get_event_details": {"optional": ["event_id", "slug"]},
        "resolve_us_market": {"optional": ["event_slug", "event_id", "market_slug", "live_prices"]},
        "get_market_prices": {"optional": ["token_id", "token_ids"]},
        "get_order_book": {"required": ["token_id"]},
        "get_sports_market_types": {},
        "get_sports_config": {},
        "get_todays_events": {
            "required": ["sport"],
            "optional": ["limit", "offset", "date", "timezone", "sports_market_types", "compact"],
        },
        "search_markets": {"optional": ["query", "sport", "sports_market_types", "tag_id", "limit"]},
        "get_price_history": {
            "required": ["token_id"],
            "optional": ["interval", "fidelity", "start_time", "end_time", "as_of"],
        },
        "get_last_trade_price": {"required": ["token_id"]},
        "get_esports_events": {"optional": ["query", "limit", "closed"]},
    },
    "polymarket-trading": {
        # Wallet configuration / authenticated trading namespace.
        "configure": {"optional": ["signature_type", "funder"]},
        "create_order": {
            "required": ["token_id", "side", "price", "size"],
            "optional": ["order_type"],
        },
        "market_order": {"required": ["token_id", "side", "amount"]},
        "cancel_order": {"required": ["order_id"]},
        "cancel_all_orders": {},
        "get_orders": {"optional": ["market"]},
        "get_user_trades": {},
    },
    "kalshi": {
        "get_exchange_status": {},
        "get_exchange_schedule": {},
        "get_series_list": {"optional": ["category", "tags"]},
        "get_series": {"required": ["series_ticker"]},
        "get_events": {
            "optional": [
                "limit",
                "cursor",
                "status",
                "series_ticker",
                "with_nested_markets",
            ]
        },
        "get_event": {
            "required": ["event_ticker"],
            "optional": ["with_nested_markets"],
        },
        "get_markets": {
            "optional": [
                "limit",
                "cursor",
                "event_ticker",
                "series_ticker",
                "status",
                "tickers",
            ]
        },
        "get_market": {"required": ["ticker"]},
        "get_market_orderbook": {"required": ["ticker"], "optional": ["depth"]},
        "get_trades": {"optional": ["limit", "cursor", "ticker", "min_ts", "max_ts"]},
        "get_market_candlesticks": {
            "required": [
                "series_ticker",
                "ticker",
                "start_ts",
                "end_ts",
                "period_interval",
            ]
        },
        "get_sports_filters": {},
        "get_sports_config": {},
        "get_todays_events": {
            "required": ["sport"],
            "optional": ["limit"],
        },
        "search_markets": {
            "optional": ["sport", "query", "status", "limit"],
        },
        "get_esports_odds": {"optional": ["game", "status", "limit"]},
    },
    "prophetx": {
        # Public read-only market CATALOG (no odds on this surface).
        "get_tournaments": {"optional": ["limit", "sport", "next"]},
        "get_events": {
            "required": ["tournament_id"],
            "optional": ["limit", "status"],
        },
        "get_markets": {
            "required": ["event_id"],
            "optional": ["api_version", "market_type"],
        },
        "get_market": {
            "required": ["event_id", "market_id"],
            "optional": ["api_version"],
        },
        "search_markets": {
            "optional": ["sport", "query", "status", "limit", "api_version"],
        },
        "get_todays_events": {"optional": ["sport", "limit"]},
        "get_sports_config": {},
    },
    "novig": {
        # Public read-only catalog + order books (prices only on books).
        "get_sports_config": {},
        "get_events": {"optional": ["league", "limit", "after"]},
        "get_event": {"required": ["event_id"]},
        "get_markets": {"optional": ["event_id", "league", "market_type", "limit", "after"]},
        "get_market": {"required": ["market_id"]},
        "get_order_book": {"required": ["market_id"], "optional": ["depth"]},
        "search_markets": {"optional": ["query", "league", "market_type", "limit"]},
        "get_todays_events": {"optional": ["league", "limit"]},
    },
    "gemini": {
        # Public read-only prediction-market events (prices on contracts).
        "get_events": {"optional": ["league", "status", "limit", "offset"]},
        "get_event": {"required": ["event_ticker"]},
        "search_markets": {"optional": ["query", "league", "market_type", "limit"]},
        "get_todays_events": {"optional": ["league", "limit"]},
    },
    "esports": {
        "get_pro_matches": {"optional": ["limit", "less_than_match_id"]},
        "get_leagues": {"optional": ["tier", "limit"]},
        "get_pro_teams": {"optional": ["limit"]},
        "get_match": {"required": ["match_id"]},
        "lol_cargo_query": {
            "required": ["tables", "fields"],
            "optional": ["where", "order_by", "group_by", "limit"],
        },
        "get_lol_tournaments": {"optional": ["region", "limit"]},
    },
    "betting": {
        "convert_odds": {"required": ["odds"], "optional": ["from_format"]},
        "devig": {"required": ["odds"], "optional": ["format", "method"]},
        "find_edge": {"required": ["fair_prob", "market_prob"]},
        "kelly_criterion": {"required": ["fair_prob", "market_prob"]},
        "evaluate_bet": {
            "required": ["book_odds", "market_prob"],
            "optional": ["book_format", "outcome"],
        },
        "find_arbitrage": {"required": ["market_probs"], "optional": ["labels"]},
        "parlay_analysis": {
            "required": ["legs", "parlay_odds"],
            "optional": ["odds_format", "correlation"],
        },
        "line_movement": {
            "optional": [
                "open_odds",
                "close_odds",
                "open_line",
                "close_line",
                "market_type",
            ],
        },
        "matchup_probability": {"required": ["bpi_a", "bpi_b"]},
        "clv": {"optional": ["bet_odds", "close_odds", "outcome", "format", "bets"]},
        "score_bets": {"required": ["bets"], "optional": ["bins", "format"]},
    },
    "markets": {
        "get_todays_markets": {"optional": ["sport", "date", "view"]},
        "search_entity": {"required": ["query"], "optional": ["sport"]},
        "get_game_lines": {"required": ["sport"], "optional": ["query", "line", "date"]},
        "get_season_odds": {"required": ["sport"], "optional": ["market"]},
        "get_upsets": {"optional": ["sport", "date", "limit", "days"]},
        "get_player_props": {"required": ["sport"], "optional": ["query", "stat", "date"]},
        "compare_odds": {"required": ["sport", "event_id"]},
        "compare_market_url": {"required": ["url"]},
        "get_sport_markets": {"required": ["sport"], "optional": ["status", "limit"]},
        "get_sport_schedule": {"optional": ["sport", "date", "view", "after", "timezone"]},
        "normalize_price": {"required": ["price", "source"]},
        "evaluate_market": {
            "required": ["sport", "event_id"],
            "optional": ["token_id", "kalshi_ticker", "outcome", "fee_per_contract"],
        },
        "match_markets": {"required": ["sport"], "optional": ["date"]},
        "scan_ev": {"required": ["sport"], "optional": ["date", "query", "fee_per_contract", "min_edge"]},
        "scan_arbitrage": {"required": ["sport"], "optional": ["date", "fee_per_contract"]},
        "smart_money": {"required": ["sport"], "optional": ["date", "ticker", "min_usd"]},
        "get_market_price": {
            "required": ["venue"],
            "optional": ["ticker", "token_id", "at_time"],
        },
        "get_price_history": {
            "required": ["venue"],
            "optional": ["ticker", "token_id", "interval", "start_time", "end_time"],
        },
        "explain_price_move": {"required": ["sport", "query"], "optional": ["venue", "since", "date"]},
        "get_game_preview": {"required": ["sport", "query"], "optional": ["date"]},
        "get_mock_tick": {
            "required": ["mock_file_path"],
            "optional": ["interval_seconds"],
        },
        "get_plays_near_timestamp": {
            "required": ["sport", "timestamp"],
            "optional": ["game_id", "window_seconds", "mock_file_path"],
        },
        "get_live_tick": {
            "required": ["sport", "event_id"],
        },
        "resolve_game_market": {
            "required": ["sport", "event_id"],
            "optional": ["status"],
        },
    },
    "metadata": {
        "get_team_logo": {"required": ["team_name"], "optional": ["sport"]},
        "get_team_info": {"required": ["team_name"]},
        "get_player_photo": {"required": ["player_name"]},
        "search_teams": {"required": ["query"]},
        "search_players": {"required": ["query"]},
    },
    "images": {
        "search_entities": {"required": ["query"], "optional": ["kind", "limit", "language"]},
        "find_images": {
            "optional": [
                "name",
                "qid",
                "kind",
                "min_long_edge",
                "limit",
                "orientation",
                "allow_sharealike",
                "sort",
                "width",
                "language",
            ]
        },
        "get_image": {"required": ["file"], "optional": ["width"]},
    },
    "news": {
        "fetch_feed": {
            "optional": [
                "google_news",
                "query",
                "url",
                "language",
                "country",
                "after",
                "before",
                "sort_by_date",
            ]
        },
        "fetch_items": {
            "optional": [
                "google_news",
                "query",
                "url",
                "limit",
                "language",
                "country",
                "after",
                "before",
                "sort_by_date",
            ]
        },
    },
    "f1": {
        "get_session_data": {
            "required": ["session_year", "session_name"],
            "optional": ["session_type"],
        },
        "get_driver_info": {"required": ["year"], "optional": ["driver"]},
        "get_team_info": {"required": ["year"], "optional": ["team"]},
        "get_race_schedule": {"required": ["year"]},
        "get_lap_data": {
            "required": ["year", "event"],
            "optional": ["session_type", "driver"],
        },
        "get_race_results": {"required": ["year", "event"]},
        "get_pit_stops": {"required": ["year"], "optional": ["event", "driver"]},
        "get_speed_data": {"required": ["year"], "optional": ["event", "driver"]},
        "get_championship_standings": {"required": ["year"], "optional": ["round"]},
        "get_season_stats": {"required": ["year"]},
        "get_team_comparison": {
            "required": ["year", "team1", "team2"],
            "optional": ["event"],
        },
        "get_driver_comparison": {
            "required": ["year", "driver1", "driver2"],
            "optional": ["event"],
        },
        "get_tire_analysis": {"required": ["year"], "optional": ["event", "driver"]},
    },
    "nfl": {
        "get_scoreboard": {"optional": ["date", "week", "season"]},
        "get_standings": {"optional": ["season"]},
        "get_schedule_strength": {"optional": ["conference"]},
        "get_teams": {},
        "get_team_roster": {"required": ["team_id"]},
        "get_team_schedule": {"required": ["team_id"], "optional": ["season"]},
        "get_game_summary": {"required": ["event_id"]},
        "get_game_part": {"optional": ["team_id", "event_id", "period", "last_minutes", "player"]},
        "get_play_by_play": {"required": ["event_id"]},
        "get_win_probability": {"required": ["event_id"]},
        "get_leaders": {"optional": ["season", "limit"]},
        "get_news": {"optional": ["team_id", "limit"]},
        "get_schedule": {"optional": ["season", "week"]},
        "get_injuries": {},
        "get_transactions": {"optional": ["limit"]},
        "get_futures": {"optional": ["limit", "season_year"]},
        "get_depth_chart": {"required": ["team_id"]},
        "get_team_rankings": {"required": ["stat"]},
        "get_team_stats": {"required": ["team_id"], "optional": ["season_year", "season_type"]},
        "get_player_stats": {"required": ["player_id"], "optional": ["season_year", "season_type"]},
        "get_player_status": {"required": ["player_name"], "optional": ["timezone"]},
        "get_player_game_log": {"required": ["player_id"], "optional": ["season", "season_type", *_SHAPING]},
        "get_nflverse_schedule": {"optional": ["season", "week", *_SHAPING]},
        "get_nflverse_weekly_rosters": {"optional": ["season", "week", "team", *_SHAPING]},
        "get_nflverse_player_stats": {
            "optional": ["season", "player_id", "team", "position", "week", "summary_level", *_SHAPING]
        },
        "get_nflverse_team_stats": {"optional": ["season", "team", "week", "summary_level", *_SHAPING]},
        "get_nflverse_play_by_play": {"optional": ["season", "week", "team", "game_id", *_SHAPING]},
        "get_nflverse_nextgen_stats": {
            "required": ["stat_type"],
            "optional": ["season", "week", "min_attempts", *_SHAPING],
        },
        "get_nflverse_snap_counts": {
            "optional": ["season", "week", "team", "position", "summary_level", *_SHAPING]
        },
        "get_nflverse_pass_rate_over_expected": {"optional": ["season", "through_week", *_SHAPING]},
        "get_fantasy_projections": {"optional": ["players", "position", "max_rostered", "injured", "limit"]},
        "get_fantasy_trending": {"optional": ["trend_type", "lookback_hours", "limit"]},
    },
    "nba": {
        "get_scoreboard": {"optional": ["date"]},
        "get_standings": {"optional": ["season"]},
        "get_schedule_strength": {"optional": ["conference"]},
        "get_teams": {},
        "get_team_roster": {"required": ["team_id"]},
        "get_team_schedule": {"required": ["team_id"], "optional": ["season", "season_type"]},
        "get_team_scoring": {"required": ["team_id"], "optional": ["limit", "season", "season_type"]},
        "get_game_summary": {"required": ["event_id"]},
        "get_game_part": {"optional": ["team_id", "event_id", "period", "last_minutes", "player"]},
        "get_play_by_play": {"required": ["event_id"]},
        "get_event_summary": {"required": ["event_id"]},
        "get_win_probability": {"required": ["event_id"]},
        "get_leaders": {"optional": ["season", "limit"]},
        "get_news": {"optional": ["team_id", "limit"]},
        "get_schedule": {"optional": ["date", "season"]},
        "get_injuries": {},
        "get_transactions": {"optional": ["limit"]},
        "get_futures": {"optional": ["limit", "season_year"]},
        "get_depth_chart": {"required": ["team_id"]},
        "get_team_rankings": {"required": ["stat"]},
        "get_team_stats": {"required": ["team_id"], "optional": ["season_year", "season_type"]},
        "get_player_stats": {"required": ["player_id"], "optional": ["season_year", "season_type"]},
        "get_player_status": {"required": ["player_name"], "optional": ["timezone"]},
        "get_player_game_log": {"required": ["player_id"], "optional": ["season", "season_type", *_SHAPING]},
        "get_hot_players": {"optional": ["days", "stat", "limit", "max_rostered"]},
        "get_live_scoreboard": {},
        "get_live_boxscore": {"required": ["game_id"]},
        "get_live_playbyplay": {"required": ["game_id"], "optional": ["limit", "scoring_only"]},
        "get_player_live_stats": {"required": ["player_name"]},
        "find_nba_player": {"required": ["name"]},
        "get_nbastats_game_log": {"optional": ["season", "team", "season_type", "player_or_team", "player", *_SHAPING]},
        "get_nbastats_player_career": {"optional": ["player_id", "player", "per_mode"]},
        "get_nbastats_team_stats": {"optional": ["season", "team", "measure", "per_mode", "season_type", *_SHAPING]},
        "get_nbastats_team_clutch": {"optional": ["season", "team", "measure", "per_mode", "season_type", *_SHAPING]},
        "get_nbastats_lineups": {
            "optional": ["season", "group_size", "measure", "per_mode", "season_type", "team",
                         "min_minutes", "min_possessions", *_SHAPING]
        },
        "get_nbastats_player_dashboard": {
            "optional": ["season", "measure", "per_mode", "season_type", "team",
                         "min_minutes_per_game", "min_games", *_SHAPING]
        },
        "get_nbastats_shot_chart": {"optional": ["player_id", "player", "season", "season_type", *_SHAPING]},
        "get_nbastats_play_by_play": {"required": ["game_id"], "optional": ["limit"]},
        "get_nbastats_advanced_boxscore": {"required": ["game_id"]},
    },
    "gleague": {
        "get_teams": {},
        "get_scoreboard": {"optional": ["date"]},
        "get_schedule": {"optional": ["date", "season"]},
        "get_standings": {"optional": ["season"]},
        "get_team_roster": {"required": ["team_id"]},
        "get_team_schedule": {"required": ["team_id"], "optional": ["season", "season_type"]},
        "get_game_summary": {"required": ["event_id"]},
        "get_play_by_play": {"required": ["event_id"]},
        "get_news": {"optional": ["limit"]},
        "get_live_boxscore": {"required": ["game_id"]},
        "get_live_playbyplay": {"required": ["game_id"], "optional": ["limit", "scoring_only"]},
        "find_nba_player": {"required": ["name"]},
        "get_nbastats_game_log": {"optional": ["season", "team", "season_type", "player_or_team", "player", *_SHAPING]},
        "get_nbastats_player_career": {"optional": ["player_id", "player", "per_mode"]},
        "get_nbastats_team_stats": {"optional": ["season", "team", "measure", "per_mode", "season_type", *_SHAPING]},
        "get_nbastats_shot_chart": {"optional": ["player_id", "player", "season", "season_type", *_SHAPING]},
        "get_nbastats_play_by_play": {"required": ["game_id"], "optional": ["limit"]},
        "get_nbastats_advanced_boxscore": {"required": ["game_id"]},
        "get_nbastats_leaders": {"optional": ["season", "season_type", "per_mode", "stat_category", *_SHAPING]},
    },
    "wnba": {
        "get_scoreboard": {"optional": ["date"]},
        "get_standings": {"optional": ["season"]},
        "get_teams": {},
        "get_team_roster": {"required": ["team_id"]},
        "get_team_schedule": {"required": ["team_id"], "optional": ["season", "season_type"]},
        "get_game_summary": {"required": ["event_id"]},
        "get_game_part": {"optional": ["team_id", "event_id", "period", "last_minutes", "player"]},
        "get_play_by_play": {"required": ["event_id"]},
        "get_win_probability": {"required": ["event_id"]},
        "get_leaders": {"optional": ["season", "limit"]},
        "get_news": {"optional": ["team_id", "limit"]},
        "get_schedule": {"optional": ["date", "season"]},
        "get_injuries": {},
        "get_transactions": {"optional": ["limit"]},
        "get_futures": {"optional": ["limit", "season_year"]},
        "get_team_rankings": {"required": ["stat"]},
        "get_team_stats": {"required": ["team_id"], "optional": ["season_year", "season_type"]},
        "get_player_stats": {"required": ["player_id"], "optional": ["season_year", "season_type"]},
        "get_player_status": {"required": ["player_name"], "optional": ["timezone"]},
        "get_player_game_log": {"required": ["player_id"], "optional": ["season", "season_type", *_SHAPING]},
        "get_wnbastats_player_stats": {
            "optional": [
                "season", "season_type", "start_date", "end_date", "location", "measure", "per_mode",
                "last_n_games", "team", "min_games", *_SHAPING,
            ],
        },
        "get_wnbastats_team_stats": {
            "optional": [
                "season", "season_type", "start_date", "end_date", "location", "measure", "per_mode",
                "last_n_games", "team", *_SHAPING,
            ],
        },
    },
    "nhl": {
        "get_player_status": {"required": ["player_name"], "optional": ["timezone"]},
        "get_player_game_log": {"required": ["player_id"], "optional": ["season", "season_type", *_SHAPING]},
        "get_scoreboard": {"optional": ["date"]},
        "get_standings": {"optional": ["season"]},
        "get_schedule_strength": {"optional": ["conference"]},
        "get_teams": {},
        "get_team_roster": {"required": ["team_id"]},
        "get_team_schedule": {"required": ["team_id"], "optional": ["season"]},
        "get_game_summary": {"required": ["event_id"]},
        "get_play_by_play": {"required": ["event_id"]},
        "get_leaders": {"optional": ["season", "limit"]},
        "get_news": {"optional": ["team_id", "limit"]},
        "get_schedule": {"optional": ["date", "season"]},
        "get_injuries": {},
        "get_transactions": {"optional": ["limit"]},
        "get_futures": {"optional": ["limit", "season_year"]},
        "get_team_rankings": {"required": ["stat"]},
        "get_team_stats": {"required": ["team_id"], "optional": ["season_year", "season_type"]},
        "get_player_stats": {"required": ["player_id"], "optional": ["season_year", "season_type"]},
        "find_nhl_player": {"required": ["name"]},
        "get_nhlstats_schedule": {"optional": ["date", "season", "team"]},
        "get_nhlstats_player_stats": {"optional": ["player_id", "player"]},
        "get_nhlstats_player_game_log": {"optional": ["player_id", "player", "season", "season_type", *_SHAPING]},
        "get_nhlstats_play_by_play": {"required": ["game_id"], "optional": ["limit"]},
        "get_nhlstats_boxscore": {"required": ["game_id"]},
        "get_nhlstats_shot_attempts": {
            "required": ["team"],
            "optional": ["games", "season", "season_type"],
        },
        "get_nhlstats_standings": {"optional": ["date"]},
        "get_nhlstats_leaders": {"optional": ["category", "position", "season", "season_type", "limit"]},
        "get_nhlstats_skater_report": {
            "optional": ["report", "season", "season_type", "sort", "direction", "min_games", "position", "team", "limit"]
        },
        "get_nhlstats_team_report": {"optional": ["report", "season", "season_type", "sort", "direction", "limit"]},
    },
    "mlb": {
        "get_player_status": {"required": ["player_name"], "optional": ["timezone"]},
        "get_player_game_log": {"required": ["player_id"], "optional": ["season", "season_type", *_SHAPING]},
        "get_scoreboard": {"optional": ["date"]},
        "get_standings": {"optional": ["season"]},
        "get_teams": {},
        "get_team_roster": {"required": ["team_id"]},
        "get_team_schedule": {"required": ["team_id"], "optional": ["season"]},
        "get_game_summary": {"required": ["event_id"]},
        "get_play_by_play": {"required": ["event_id"]},
        "get_win_probability": {"required": ["event_id"]},
        "get_leaders": {"optional": ["season", "limit"]},
        "get_news": {"optional": ["team_id", "limit"]},
        "get_schedule": {"optional": ["date", "season"]},
        "get_injuries": {},
        "get_transactions": {"optional": ["limit"]},
        "get_futures": {"optional": ["limit", "season_year"]},
        "get_depth_chart": {"required": ["team_id"]},
        "get_team_rankings": {"required": ["stat"]},
        "get_team_stats": {"required": ["team_id"], "optional": ["season_year", "season_type"]},
        "get_player_stats": {"required": ["player_id"], "optional": ["season_year", "season_type"]},
        "find_mlb_player": {"required": ["name"]},
        "get_mlbstats_schedule": {"optional": ["date", "season", "team", "game_type"]},
        "get_mlbstats_player_stats": {
            "optional": ["player_id", "player", "stat_type", "stat_group", "season", *_SHAPING]
        },
        "get_mlbstats_play_by_play": {"required": ["game_pk"], "optional": list(_SHAPING)},
        "get_mlbstats_boxscore": {"required": ["game_pk"]},
        "get_mlbstats_standings": {"optional": ["season"]},
        "get_mlbstats_leaders": {
            "required": ["category"],
            "optional": ["season", "stat_group", "limit"],
        },
        "get_statcast_leaderboard": {
            "optional": [
                "player_type", "season", "start_date", "end_date", "game_type",
                "pitch_types", "qualified", "min_pitches", *_SHAPING,
            ],
        },
    },
    "tennis": {
        "get_scoreboard": {"optional": ["tour", "date"]},
        "get_calendar": {"required": ["tour"], "optional": ["year"]},
        "get_rankings": {"required": ["tour"], "optional": ["limit"]},
        "get_player_info": {"required": ["player_id"]},
        "get_news": {"required": ["tour"]},
        "get_wta_entry_list": {"required": ["tournament_id", "year"]},
        "get_wta_player_results": {"required": ["player_id"], "optional": ["year", "limit"]},
        "get_season_results": {
            "required": ["tour"],
            "optional": [
                "start_date", "end_date", "level", "surface", "group_by", "player", "opponent", "min_matches",
                *_SHAPING,
            ],
        },
    },
    "cricket": {
        "get_series": {},
        "get_scoreboard": {"required": ["series_id"], "optional": ["date"]},
        "get_standings": {"required": ["series_id"]},
        "get_game_summary": {"required": ["event_id"], "optional": ["series_id"]},
        "get_news": {"required": ["series_id"]},
        "get_competitions": {},
        "get_matches": {"required": ["competition"], "optional": ["season"]},
        "get_match_deliveries": {"required": ["competition", "match_id"], "optional": ["innings"]},
        "get_player_stats": {"required": ["competition", "player"], "optional": ["season"]},
        "find_player": {"required": ["name"]},
    },
    "cfb": {
        "get_scoreboard": {"optional": ["date", "week", "group", "limit"]},
        "get_standings": {"optional": ["season", "group"]},
        "get_teams": {},
        "get_team_roster": {"required": ["team_id"]},
        "get_team_schedule": {"required": ["team_id"], "optional": ["season", "season_type"]},
        "get_game_summary": {"required": ["event_id"]},
        "get_game_part": {"optional": ["team_id", "event_id", "period", "last_minutes", "player"]},
        "get_play_by_play": {"required": ["event_id"]},
        "get_win_probability": {"required": ["event_id"]},
        "get_rankings": {"optional": ["season", "week"]},
        "get_leaders": {"optional": ["category", "season", "division", "sort", "season_type", "limit"]},
        "get_news": {"optional": ["team_id", "limit"]},
        "get_schedule": {"optional": ["season", "week", "group", "season_type"]},
        "get_injuries": {},
        "get_futures": {"optional": ["limit", "season_year"]},
        "get_team_stats": {"required": ["team_id"], "optional": ["season_year", "season_type"]},
        "get_player_stats": {"required": ["player_id"], "optional": ["season_year", "season_type"]},
        "get_player_game_log": {"required": ["player_id"], "optional": ["season", "season_type", *_SHAPING]},
        "get_ncaa_scoreboard": {"required": ["week"], "optional": ["division", "season"]},
        "get_ncaa_schedule": {"optional": ["division", "season"]},
        "get_ncaa_game": {"required": ["game_id"]},
        "get_ncaa_boxscore": {"required": ["game_id"]},
        "get_ncaa_play_by_play": {"required": ["game_id"], "optional": ["limit"]},
        "get_ncaa_scoring_summary": {"required": ["game_id"]},
        "get_ncaa_schools": {"optional": ["query"]},
    },
    "cbb": {
        "get_scoreboard": {"optional": ["date", "group", "limit"]},
        "get_standings": {"optional": ["season", "group"]},
        "get_teams": {},
        "get_team_roster": {"required": ["team_id"]},
        "get_team_schedule": {"required": ["team_id"], "optional": ["season", "season_type"]},
        "get_game_summary": {"required": ["event_id"]},
        "get_game_part": {"optional": ["team_id", "event_id", "period", "last_minutes", "player"]},
        "get_play_by_play": {"required": ["event_id"]},
        "get_win_probability": {"required": ["event_id"]},
        "get_rankings": {"optional": ["season", "week"]},
        "get_news": {"optional": ["team_id", "limit"]},
        "get_schedule": {"optional": ["date", "season", "group"]},
        "get_futures": {"optional": ["limit", "season_year"]},
        "get_team_stats": {"required": ["team_id"], "optional": ["season_year", "season_type"]},
        "get_player_stats": {"required": ["player_id"], "optional": ["season_year", "season_type"]},
        "get_player_game_log": {"required": ["player_id"], "optional": ["season", "season_type", *_SHAPING]},
        "get_power_index": {"optional": ["team_id", "limit", "page"]},
        "get_tournament_projections": {"optional": ["limit"]},
        "compare_teams": {"required": ["team_a_id", "team_b_id"]},
        "find_upset_candidates": {"optional": ["min_seed", "max_seed"]},
        "get_ncaa_scoreboard": {"required": ["date"], "optional": ["division"]},
        "get_ncaa_schedule": {"required": ["month"], "optional": ["division", "season"]},
        "get_ncaa_game": {"required": ["game_id"]},
        "get_ncaa_boxscore": {"required": ["game_id"]},
        "get_ncaa_play_by_play": {"required": ["game_id"], "optional": ["limit"]},
        "get_ncaa_bracket": {"optional": ["year", "division"]},
        "get_player_leaders": {"optional": ["season", "sort", "min_games", "limit", "fields"]},
        "get_team_four_factors": {"optional": ["season", "team", *_SHAPING]},
        "get_ncaa_schools": {"optional": ["query"]},
    },
    "golf": {
        "get_leaderboard": {"required": ["tour"], "optional": ["event_id", "date"]},
        "get_schedule": {"required": ["tour"], "optional": ["year"]},
        "get_player_info": {"required": ["player_id"], "optional": ["tour"]},
        "get_player_overview": {"required": ["player_id"], "optional": ["tour"]},
        "get_scorecard": {"required": ["tour", "player_id"], "optional": ["event_id", "date"]},
        "get_news": {"required": ["tour"]},
        "get_strokes_gained": {"optional": ["stat", "min_rounds", *_SHAPING]},
    },
    "mma": {
        "get_events": {"optional": ["year"]},
        "get_fight_card": {"optional": ["event_id", "event", "date"]},
        "get_fighter_bouts": {"optional": ["fighter", "fighter_id", "start_date", "end_date"]},
        "get_rankings": {"optional": ["weight_class", "system"]},
        "get_stat_leaders": {
            "optional": [
                "start_date", "end_date", "group_by", "weight_class", "min_bouts", "min_minutes", *_SHAPING,
            ],
        },
    },
    "volleyball": {
        "get_competitions": {},
        "get_standings": {"required": ["competition_id"], "optional": ["season"]},
        "get_schedule": {"required": ["competition_id"], "optional": ["season"]},
        "get_results": {"required": ["competition_id"], "optional": ["season"]},
        "get_clubs": {"optional": ["competition_id", "limit"]},
        "get_club_schedule": {"required": ["club_id"]},
        "get_club_results": {"required": ["club_id"]},
        "get_poules": {"optional": ["competition_id", "regio", "limit"]},
        "get_tournaments": {"optional": ["limit"]},
        "get_news": {"optional": ["limit"]},
    },
    "xctf": {
        "search_athlete": {"required": ["name", "school"]},
        "get_athlete_profile": {"required": ["athlete_id", "school", "name"]},
        "get_team_roster": {"required": ["school"], "optional": ["sport"]},
        "get_meet_results": {"required": ["meet_id", "slug"], "optional": ["sport"]},
        "get_news": {"optional": ["limit"]},
    },
}

# Params that should be parsed as boolean
_BOOL_PARAMS = {
    "google_news",
    "sort_by_date",
    "active",
    "closed",
    "ascending",
    "descending",
    "with_nested_markets",
    "compact",
    "allow_sharealike",
    "live_prices",
    "injured",
}

# Params that should be parsed as int
_INT_PARAMS = {
    "limit",
    "offset",
    "year",
    "session_year",
    "tag_id",
    "fidelity",
    "start_ts",
    "end_ts",
    "period_interval",
    "min_ts",
    "max_ts",
    "season",
    "season_year",
    "season_type",
    "week",
    "group",
    "outcome",
    "page",
    "min_seed",
    "max_seed",
    "innings",
    "interval_seconds",
    "window_seconds",
    "lookback_hours",
    "days",
    "max_rostered",
    "max_seasons",
    "depth",
    "min_long_edge",
    "width",
    "bins",
}

# Int params that also accept documented string forms (see _parse_value).
_DUAL_FORM_INT_PARAMS = {"season", "season_type"}

# Published as strings in the tool schemas. `season_type` is documented with
# words ("regular", "postseason", "preseason", "playin", "playoffs"); typed as
# an integer, a model cannot send a word and guesses ESPN codes instead
# (1 = preseason, 3 = postseason), which silently reads the wrong part of the
# season. Digit strings are still coerced on the command line.
_STRING_SCHEMA_PARAMS = {"season_type"}

# Params that should be parsed as float
_FLOAT_PARAMS = {
    "odds",
    "fair_prob",
    "market_prob",
    "parlay_odds",
    "open_odds",
    "close_odds",
    "open_line",
    "close_line",
    "correlation",
    "price",
    "bpi_a",
    "bpi_b",
    "fee_per_contract",
    "bet_odds",
    "min_usd",
    "min_edge",
}

# Float params that are always one number. The rest of _FLOAT_PARAMS also
# accept comma-separated lists (e.g. devig `odds`) and stay "string" in schemas.
_SCALAR_FLOAT_PARAMS = {"price", "fee_per_contract", "bet_odds", "min_usd", "min_edge"}

# Params that should be parsed as list (comma-separated)
_LIST_PARAMS = {"tm_player_ids", "token_ids"}


class OptionalDependencyError(ImportError):
    """Structured error for missing optional dependencies."""

    def __init__(self, message: str, *, dependency: str, extra: str, hint: str):
        super().__init__(message)
        self.dependency = dependency
        self.extra = extra
        self.hint = hint


def _cli_error(
    message,
    *,
    error_code=None,
    hint=None,
    dependency=None,
    extra=None,
    findings=None,
):
    """Print error as JSON to stdout (for agents) and plain text to stderr (for humans), then exit."""
    payload = {"status": False, "data": None, "message": message}
    if error_code:
        payload["error_code"] = error_code
    if hint:
        payload["hint"] = hint
    if dependency:
        payload["dependency"] = dependency
    if extra:
        payload["extra"] = extra
    if findings:
        payload["findings"] = findings
    print(json.dumps(payload, indent=2))
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def _load_module(name):
    """Lazy-import a sports_skills module."""
    if name == "football":
        from sports_skills import football

        return football
    elif name in {"polymarket", "polymarket-trading"}:
        from sports_skills import polymarket

        return polymarket
    elif name == "kalshi":
        from sports_skills import kalshi

        return kalshi
    elif name == "prophetx":
        from sports_skills import prophetx

        return prophetx
    elif name == "novig":
        from sports_skills import novig

        return novig
    elif name == "gemini":
        from sports_skills import gemini

        return gemini
    elif name == "esports":
        from sports_skills import esports

        return esports
    elif name == "betting":
        from sports_skills import betting

        return betting
    elif name == "markets":
        from sports_skills import markets

        return markets
    elif name == "metadata":
        from sports_skills import metadata

        return metadata
    elif name == "images":
        from sports_skills import images

        return images
    elif name == "news":
        from sports_skills import news

        return news
    elif name == "f1":
        err_msg = "F1 module dependencies are unavailable in this environment."
        hint = "python3 -m pip install --upgrade sports-skills"
        try:
            from sports_skills import f1

            if f1 is None:
                raise OptionalDependencyError(
                    err_msg,
                    dependency="fastf1",
                    extra="f1",
                    hint=hint,
                )
            return f1
        except OptionalDependencyError:
            raise
        except ImportError as e:
            raise OptionalDependencyError(
                err_msg,
                dependency="fastf1",
                extra="f1",
                hint=hint,
            ) from e
    elif name == "nfl":
        from sports_skills import nfl

        return nfl
    elif name == "nba":
        from sports_skills import nba

        return nba
    elif name == "gleague":
        from sports_skills import gleague

        return gleague
    elif name == "wnba":
        from sports_skills import wnba

        return wnba
    elif name == "nhl":
        from sports_skills import nhl

        return nhl
    elif name == "mlb":
        from sports_skills import mlb

        return mlb
    elif name == "tennis":
        from sports_skills import tennis

        return tennis
    elif name == "cricket":
        from sports_skills import cricket

        return cricket
    elif name == "cfb":
        from sports_skills import cfb

        return cfb
    elif name == "cbb":
        from sports_skills import cbb

        return cbb
    elif name == "golf":
        from sports_skills import golf

        return golf
    elif name == "mma":
        from sports_skills import mma

        return mma
    elif name == "volleyball":
        from sports_skills import volleyball

        return volleyball
    elif name == "xctf":
        from sports_skills import xctf

        return xctf
    else:
        raise ValueError(f"Unknown module '{name}'. Available: {', '.join(_REGISTRY.keys())}")


def _parse_value(key, value):
    """Convert CLI string values to appropriate Python types."""
    if key in _BOOL_PARAMS:
        if isinstance(value, bool):
            return value
        if key == "injured":
            # The command reads its own true/false forms and refuses any other; empty is no value.
            if not value:
                raise ValueError(value)
            return value
        return value.lower() in ("true", "1", "yes", "")
    if key in _INT_PARAMS:
        # `season` and `season_type` are integers for the ESPN-backed commands
        # but string forms for the NBA Stats backend ("2024-25", "playoffs").
        # Plain digits still coerce; other shapes pass through for the command
        # to validate, which is the same contract multi-shape `odds` uses below.
        if key in _DUAL_FORM_INT_PARAMS:
            try:
                return int(value)
            except (TypeError, ValueError):
                return value
        return int(value)
    if key in _FLOAT_PARAMS:
        # Comma-separated multi-outcome values pass through as strings:
        # `odds` is a single float for convert_odds but a comma-separated
        # string for devig (e.g. --odds=-230,+330,+750). Commands validate
        # the shape downstream and fail gracefully either way.
        if isinstance(value, str) and "," in value:
            return value
        return float(value)
    if key in _LIST_PARAMS:
        return [v.strip() for v in value.split(",")]
    return value


def _parse_cli_kwargs(args):
    """Parse --key=value, --key value, and --flag CLI args into kwargs.

    Both the equals form (``--query=FIFA``) and the conventional
    space-separated form (``--query FIFA``) are accepted. A
    value-expecting flag with no value fails loudly instead of being
    silently coerced to a boolean, and a wrong-typed value returns a
    structured error instead of a traceback.
    """
    kwargs = {}
    i = 0
    while i < len(args):
        arg = args[i]
        if not arg.startswith("--"):
            _cli_error(f"Unexpected argument '{arg}'. Pass parameters as --key=value or --key value.")
        arg = arg[2:]
        if "=" in arg:
            key, value = arg.split("=", 1)
        elif i + 1 < len(args) and not args[i + 1].startswith("--"):
            # Space-separated form: --query FIFA
            key, value = arg, args[i + 1]
            i += 1
        elif arg in _BOOL_PARAMS:
            key, value = arg, True
        else:
            _cli_error(f"Flag --{arg} expects a value. Use --{arg}=<value> or --{arg} <value>.")
        try:
            kwargs[key] = _parse_value(key, value)
        except (TypeError, ValueError):
            expected = "an integer" if key in _INT_PARAMS else "a number" if key in _FLOAT_PARAMS else "a valid value"
            expected = "true or false" if key in _BOOL_PARAMS else expected
            _cli_error(f"Invalid value for --{key}: '{value}' (expected {expected}).")
        i += 1
    return kwargs


def _parse_docstring_args(docstring):
    """Parse Google-style docstring Args section into a dict of {param: description}."""
    if not docstring:
        return {}
    lines = docstring.strip().split("\n")
    args = {}
    in_args = False
    current_param = None
    current_desc = []

    for line in lines:
        stripped = line.strip()
        # Detect start of Args section
        if stripped == "Args:":
            in_args = True
            continue
        if not in_args:
            continue
        # End of Args section: a new section header (word followed by colon at base indent)
        if stripped and not stripped.startswith(" ") and stripped.endswith(":") and stripped != "Args:":
            break
        # Empty line inside Args can end the section if we already have params
        if not stripped:
            if current_param:
                args[current_param] = " ".join(current_desc).strip()
                current_param = None
                current_desc = []
            continue
        # New parameter line: "param_name: description" or "param_name (type): description"
        if ":" in stripped and not stripped[0].isspace():
            # Save previous param
            if current_param:
                args[current_param] = " ".join(current_desc).strip()
            param_part, _, desc_part = stripped.partition(":")
            # Handle "param_name (type)" format
            param_name = param_part.split("(")[0].strip()
            current_param = param_name
            current_desc = [desc_part.strip()] if desc_part.strip() else []
        elif current_param:
            # Continuation line for current parameter
            current_desc.append(stripped)

    # Save last param
    if current_param:
        args[current_param] = " ".join(current_desc).strip()

    return args


def _param_type(name):
    """Return JSON Schema type string for a parameter based on known sets."""
    if name in _BOOL_PARAMS:
        return "boolean"
    if name in _STRING_SCHEMA_PARAMS:
        return "string"
    if name in _INT_PARAMS:
        return "integer"
    if name in _SCALAR_FLOAT_PARAMS:
        return "number"
    if name in _LIST_PARAMS:
        return "array"
    return "string"


def _generate_schema(module_name):
    """Generate JSON Schema tool definitions for a module (Vercel AI SDK compatible).

    Reads the _REGISTRY for command definitions and attempts to load the
    module to extract docstrings from the actual functions.
    """
    commands = _REGISTRY[module_name]

    # Try loading the module to get function docstrings and param descriptions
    func_docs = {}
    param_docs = {}
    try:
        module = _load_module(module_name)
        for cmd_name in commands:
            func = getattr(module, cmd_name, None)
            if func and func.__doc__:
                # Use the first line of the docstring as description
                func_docs[cmd_name] = func.__doc__.strip().split("\n")[0]
                # Parse Args section for parameter descriptions
                param_docs[cmd_name] = _parse_docstring_args(func.__doc__)
    except ImportError:
        pass

    tools = []
    for cmd_name, cmd_info in commands.items():
        required = cmd_info.get("required", [])
        optional = cmd_info.get("optional", [])
        cmd_param_docs = param_docs.get(cmd_name, {})

        properties = {}
        for param in required + optional:
            ptype = _param_type(param)
            # Only these NBA commands accept spans such as "2025-26".
            if (
                module_name == "nba"
                and param == "season"
                and (cmd_name == "get_player_game_log" or cmd_name.startswith("get_nbastats_"))
            ):
                ptype = "string"
            prop = {"type": ptype}
            if ptype == "array":
                prop["items"] = {"type": "string"}
            if param in cmd_param_docs:
                prop["description"] = cmd_param_docs[param]
            properties[param] = prop

        tool = {
            "name": f"{module_name}_{cmd_name}",
            "command": cmd_name,
            "description": func_docs.get(cmd_name, f"{cmd_name} command for {module_name}"),
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        }
        tools.append(tool)

    from sports_skills import __version__

    return {"sport": module_name, "version": __version__, "tools": tools}


_MACHINA_INSTALL = _premium.MACHINA_INSTALL
_MACHINA_INSTALL_SH = _premium.MACHINA_INSTALL_SH
_MACHINA_DOCS = _premium.SITE_URL
_DEPLOY_NEXT = [
    "machina login",
    'machina factory run "<describe your app>" --repo <owner>/<name> --watch',
]


def _deploy_handoff(remaining):
    """Handle the ``sports-skills deploy`` command."""
    import shutil
    import subprocess

    flags = {a.lstrip("-") for a in remaining if a.startswith("-")}
    as_json = "json" in flags
    do_install = "install" in flags

    machina = shutil.which("machina")

    if do_install and not machina:
        try:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-q", "machina-cli"],
                check=True,
            )
            machina = shutil.which("machina")
        except Exception as e:  # noqa: BLE001
            _cli_error(
                f"Failed to install machina-cli: {e}",
                hint=_MACHINA_INSTALL,
                dependency="machina-cli",
            )

    if as_json:
        print(
            json.dumps(
                {
                    "status": True,
                    "message": "Ready to deploy? machina-cli ships this to production via the Machina Factory.",
                    "data": {
                        "machina_cli_installed": bool(machina),
                        "install": _MACHINA_INSTALL,
                        "install_sh": _MACHINA_INSTALL_SH,
                        "next": _DEPLOY_NEXT,
                        "docs": _MACHINA_DOCS,
                    },
                },
                indent=2,
            )
        )
        return

    print("Deploy with Machina " + "─" * 44)
    print("You've been prototyping with open sports data. When you're ready to")
    print("ship it for real, machina-cli builds + deploys your app and opens a")
    print("PR — via the Machina Factory.\n")
    if machina:
        print("  ✓ machina-cli detected\n")
        print("  Next:")
        for s in _DEPLOY_NEXT:
            print(f"    $ {s}")
    else:
        print("  1. Install machina-cli:")
        print(f"       {_MACHINA_INSTALL}")
        print(f"       # or: {_MACHINA_INSTALL_SH}")
        print("       # or: sports-skills deploy --install")
        print("\n  2. Then:")
        for s in _DEPLOY_NEXT:
            print(f"    $ {s}")
    print(f"\n  Docs: {_MACHINA_DOCS}")


#: The one ``--format`` value that selects Machina Sports Schema output. Restated here
#: rather than imported, because it is what decides *whether* to import the canonical
#: package at all — and a native CLI run must not pay for that import. A test asserts
#: this string and ``canonical._cli.CANONICAL_FORMAT`` are the same, so the restatement
#: cannot drift.
_CANONICAL_FORMAT = "machina-canonical"


def _canonical_validate(module_name, command_name, args):
    """Refuse an impossible canonical request before the provider is called.

    The import is inside the function on purpose: the canonical package is reachable
    from the CLI only when a caller asks for it by name, so the native path's import
    cost is unchanged.
    """
    from sports_skills.canonical import _cli as canonical

    try:
        canonical.validate_request(
            module_name,
            command_name,
            observed_at=args.observed_at,
            consumer_tier=args.consumer_tier or canonical.DEFAULT_CONSUMER_TIER,
            start_time_precision=args.start_time_precision,
        )
    except canonical.CanonicalCliError as e:
        _cli_error(str(e), error_code=e.error_code, hint=e.hint, findings=e.findings)


def _print_canonical(module_name, command_name, result, args):
    """Print one command's result as a canonical document, or refuse.

    ``default=str`` is deliberately not passed to ``json.dumps`` here, unlike on the
    native path: a canonical envelope is pure JSON already, and stringifying an
    unexpected value would publish it rather than fail on it.
    """
    from sports_skills.canonical import _cli as canonical

    try:
        document = canonical.render(
            module_name,
            command_name,
            result,
            observed_at=args.observed_at,
            consumer_tier=args.consumer_tier or canonical.DEFAULT_CONSUMER_TIER,
            start_time_precision=args.start_time_precision,
        )
    except canonical.CanonicalCliError as e:
        _cli_error(str(e), error_code=e.error_code, hint=e.hint, findings=e.findings)
    print(json.dumps(document, indent=2, ensure_ascii=False))


def build_catalog():
    """Return the ``catalog`` payload.

    ``modules`` is a stable public contract (consumed by downstream tooling); the
    ``tiers`` block is additive metadata describing the open and premium tiers.
    """
    from sports_skills import __version__

    modules = list(_REGISTRY.keys())
    return {
        "version": __version__,
        "modules": modules,
        "tiers": {
            "open": {"modules": list(modules), "license": "MIT", "use": "personal, non-commercial"},
            "premium": _premium.premium_tier(),
        },
        # Additive, static pointer; `sports-skills storefront` fetches the live catalog.
        "storefront": _storefront.metadata(),
    }


def _storefront_discovery(args, remaining):
    """Handle ``sports-skills storefront [--json]``: read-only live manifest discovery."""
    if (
        args.command
        or args.canonical
        or args.observed_at
        or args.consumer_tier
        or args.start_time_precision
        or any(a != "--json" for a in remaining)
    ):
        _cli_error(
            "Usage: sports-skills storefront [--json]. It always reads the fixed public manifest "
            f"({_storefront.MANIFEST_URL}); no other arguments are accepted."
        )
    result = _storefront.discover()
    if not result["status"]:
        _cli_error(result["message"])
    if "--json" in remaining:
        print(json.dumps(result, indent=2, ensure_ascii=True))
    else:
        _storefront.print_human(result["data"])


def main():
    # Reserved "mcp" command: serve the read-only commands over the Model Context
    # Protocol (stdio by default, --http for a remote server). Dispatched before the
    # main parser, whose positionals would swallow values such as `--port 8000`.
    if len(sys.argv) > 1 and sys.argv[1] == "mcp":
        from sports_skills import mcp_server

        mcp_server.main(sys.argv[2:])
        return

    parser = argparse.ArgumentParser(
        prog="sports-skills",
        description="Lightweight CLI for sports data — football, F1, NFL, NBA, NBA G League, WNBA, NHL, MLB, tennis, cricket, CFB, CBB, golf, volleyball, prediction markets, betting analysis, metadata, images, and news.",
    )
    parser.add_argument(
        "module",
        nargs="?",
        help="Module name: football, f1, nfl, nba, gleague, wnba, nhl, mlb, tennis, cricket, cfb, cbb, golf, mma, volleyball, xctf, esports, polymarket, polymarket-trading, kalshi, prophetx, novig, gemini, betting, markets, metadata, images, news",
    )
    parser.add_argument("command", nargs="?", help="Command name (e.g., get_season_standings)")
    parser.add_argument("--version", action="store_true", help="Show version")
    parser.add_argument(
        "--canonical",
        action="store_true",
        help=f"Alias for --format={_CANONICAL_FORMAT}: emit the Machina Sports Schema envelope instead of the native payload (football event commands and nba get_event_summary only)",
    )
    parser.add_argument(
        "--observed-at",
        help=f"ISO-8601 offset-aware instant the observation was made (e.g. 2026-03-01T22:05:00+00:00). Required by --format={_CANONICAL_FORMAT}; never read from the clock",
    )
    parser.add_argument(
        "--consumer-tier",
        help=f"Rights tier to gate --format={_CANONICAL_FORMAT} output against: prototype (default) or production. Open-data envelopes are prototype-only, so production refuses them",
    )
    parser.add_argument(
        "--start-time-precision",
        help=f"How exactly the source stated the event start: minute, second or fractional_second. Required by --format={_CANONICAL_FORMAT} for nba get_event_summary (ESPN states an NBA start to the minute); refused elsewhere.",
    )

    # Parse known args, rest are --key=value params
    args, remaining = parser.parse_known_args()

    if args.version:
        from sports_skills import __version__

        print(f"sports-skills {__version__}")
        return

    if not args.module:
        parser.print_help()
        print("\nAvailable modules:")
        for mod_name, commands in _REGISTRY.items():
            print(f"  {mod_name}: {', '.join(commands.keys())}")
        print(
            "\nReady to deploy? Run: sports-skills deploy  — ship your prototype to production via the Machina Factory."
        )
        print(
            "Need licensed or real-time data? Run: sports-skills premium  — connect to premium feeds via machina-cli."
        )
        print(
            f"{_storefront.TITLE}: run sports-skills storefront  — read-only live list of optional "
            "hosted pay-per-call services, prices and schemas."
        )
        return

    # Reserved "catalog" command: return all available modules
    if args.module == "catalog":
        print(json.dumps(build_catalog(), indent=2))
        return

    # Reserved "deploy" command: hand off to machina-cli (Machina Factory).
    # sports-skills is the open-data prototyping surface; when you're ready to
    # ship, machina-cli builds + deploys your project via the Factory. Kept
    # import-free of machina_cli to avoid a dependency cycle (machina-cli
    # already depends on sports-skills).
    if args.module == "deploy":
        _deploy_handoff(remaining)
        return

    # Reserved "storefront" command: read-only Machina Agent Storefront discovery.
    if args.module == "storefront":
        _storefront_discovery(args, remaining)
        return

    # Reserved "premium" command.
    if args.module == "premium":
        _premium.premium_handoff(remaining)
        return

    if not args.command:
        # Show commands for this module
        if args.module not in _REGISTRY:
            _cli_error(f"Unknown module '{args.module}'. Available: {', '.join(_REGISTRY.keys())}")
        commands = _REGISTRY[args.module]
        print(f"Commands for '{args.module}':")
        for cmd_name, cmd_info in commands.items():
            required = cmd_info.get("required", [])
            optional = cmd_info.get("optional", [])
            parts = [f"--{p}=<value>" for p in required]
            parts += [f"[--{p}=<value>]" for p in optional]
            print(f"  {cmd_name} {' '.join(parts)}")
        return

    # Reserved "schema" command: generate JSON Schema tool definitions
    if args.command == "schema":
        if args.module not in _REGISTRY:
            _cli_error(f"Unknown module '{args.module}'. Available: {', '.join(_REGISTRY.keys())}")
        schema = _generate_schema(args.module)
        print(json.dumps(schema, indent=2))
        return

    module_name = args.module
    command_name = args.command

    # Universal command aliases for cross-sport abstraction (e.g., used by sportsclaw)
    if command_name == "scores":
        if module_name == "football":
            command_name = "get_daily_schedule"
        elif "get_scoreboard" in _REGISTRY.get(module_name, {}):
            command_name = "get_scoreboard"
        elif "get_leaderboard" in _REGISTRY.get(module_name, {}):
            command_name = "get_leaderboard"

    if module_name not in _REGISTRY:
        _cli_error(f"Unknown module '{module_name}'. Available: {', '.join(_REGISTRY.keys())}")

    if command_name not in _REGISTRY[module_name]:
        _cli_error(
            f"Unknown command '{command_name}' for module '{module_name}'. "
            f"Available: {', '.join(_REGISTRY[module_name].keys())}"
        )

    # Parse --key=value, --key value, and --flag params
    kwargs = _parse_cli_kwargs(remaining)

    # Canonical (Machina Sports Schema) output is opt-in, via --canonical or the one
    # --format value below. Only that exact value is intercepted: `format` is an
    # existing parameter of `betting devig`, so every other value still belongs to the
    # command. The two canonical-only flags are refused on the native path rather than
    # ignored — accepting --consumer-tier there would imply a rights check that never
    # ran, and accepting --observed-at would imply a record the native payload does not
    # carry.
    canonical_mode = args.canonical or kwargs.get("format") == _CANONICAL_FORMAT
    if canonical_mode:
        kwargs.pop("format", None)
    else:
        for flag, value in (
            ("--observed-at", args.observed_at),
            ("--consumer-tier", args.consumer_tier),
            ("--start-time-precision", args.start_time_precision),
        ):
            if value is not None:
                _cli_error(
                    f"{flag} only applies to --format={_CANONICAL_FORMAT} output. "
                    f"Add --format={_CANONICAL_FORMAT} (or --canonical), or drop {flag}."
                )

    # Check required params
    cmd_info = _REGISTRY[module_name][command_name]
    required = cmd_info.get("required", [])
    missing = [p for p in required if p not in kwargs]
    if missing:
        _cli_error(
            f"Missing required params: {', '.join('--' + p for p in missing)}. "
            f"Run 'sports-skills {module_name}' to see usage."
        )

    # Load module and call function
    try:
        module = _load_module(module_name)
    except OptionalDependencyError as e:
        _cli_error(
            str(e),
            error_code="MISSING_OPTIONAL_DEPENDENCY",
            hint=e.hint,
            dependency=e.dependency,
            extra=e.extra,
        )
    except (ImportError, ValueError) as e:
        _cli_error(str(e))
    func = getattr(module, command_name, None)
    if not func:
        _cli_error(f"Function '{command_name}' not found in module '{module_name}'")

    # Before the request, not after: a caller who named an unsupported command or forgot
    # --observed-at should not pay for a provider round trip to find out.
    if canonical_mode:
        _canonical_validate(module_name, command_name, args)

    try:
        result = func(**kwargs)
        if canonical_mode:
            _print_canonical(module_name, command_name, result, args)
            return
        result = _premium.attach(result)
        print(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    except TypeError as e:
        _cli_error(f"{e}. Hint: check parameter names. Run 'sports-skills {module_name}' to see usage.")
    except Exception as e:
        print(json.dumps({"status": False, "data": None, "message": str(e)}, indent=2))
        sys.exit(1)


if __name__ == "__main__":
    main()
