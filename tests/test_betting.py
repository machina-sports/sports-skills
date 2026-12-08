"""Tests for betting analysis calculations."""

import json
import math

from sports_skills.betting._calcs import (
    clv,
    convert_odds,
    devig,
    evaluate_bet,
    find_arbitrage,
    find_edge,
    kelly_criterion,
    line_movement,
    parlay_analysis,
    score_bets,
)

# ============================================================
# Convert Odds
# ============================================================


class TestConvertOdds:
    def test_american_negative(self):
        # -150 → prob = 150/250 = 0.6
        result = convert_odds({"params": {"odds": -150, "from_format": "american"}})
        assert result["status"] is True
        assert abs(result["data"]["implied_probability"] - 0.6) < 0.001

    def test_american_positive(self):
        # +130 → prob = 100/230 ≈ 0.4348
        result = convert_odds({"params": {"odds": 130, "from_format": "american"}})
        assert result["status"] is True
        assert abs(result["data"]["implied_probability"] - 0.4348) < 0.001

    def test_american_even(self):
        # +100 → prob = 100/200 = 0.5
        result = convert_odds({"params": {"odds": 100, "from_format": "american"}})
        assert result["status"] is True
        assert abs(result["data"]["implied_probability"] - 0.5) < 0.001

    def test_american_heavy_favorite(self):
        # -500 → prob = 500/600 ≈ 0.8333
        result = convert_odds({"params": {"odds": -500, "from_format": "american"}})
        assert result["status"] is True
        assert abs(result["data"]["implied_probability"] - 0.8333) < 0.001

    def test_decimal(self):
        # 2.50 → prob = 1/2.5 = 0.4
        result = convert_odds({"params": {"odds": 2.50, "from_format": "decimal"}})
        assert result["status"] is True
        assert abs(result["data"]["implied_probability"] - 0.4) < 0.001

    def test_decimal_invalid(self):
        result = convert_odds({"params": {"odds": 0.5, "from_format": "decimal"}})
        assert result["status"] is False

    def test_probability(self):
        # 0.6 → american = -150, decimal = 1.6667
        result = convert_odds({"params": {"odds": 0.6, "from_format": "probability"}})
        assert result["status"] is True
        assert abs(result["data"]["american"] - (-150.0)) < 0.1
        assert abs(result["data"]["decimal"] - 1.6667) < 0.001

    def test_probability_invalid(self):
        result = convert_odds({"params": {"odds": 1.5, "from_format": "probability"}})
        assert result["status"] is False

    def test_unknown_format(self):
        result = convert_odds({"params": {"odds": 100, "from_format": "fractional"}})
        assert result["status"] is False

    def test_roundtrip_american(self):
        # Convert american → prob → american should be consistent
        r1 = convert_odds({"params": {"odds": -200, "from_format": "american"}})
        prob = r1["data"]["implied_probability"]
        r2 = convert_odds({"params": {"odds": prob, "from_format": "probability"}})
        assert abs(r2["data"]["american"] - (-200.0)) < 0.5


# ============================================================
# De-vig
# ============================================================


class TestDevig:
    def test_standard_spread(self):
        # -110/-110 → each side ~52.38% → fair 50%/50%
        result = devig({"params": {"odds": "-110,-110", "format": "american"}})
        assert result["status"] is True
        outcomes = result["data"]["outcomes"]
        assert len(outcomes) == 2
        assert abs(outcomes[0]["fair_prob"] - 0.5) < 0.001
        assert abs(outcomes[1]["fair_prob"] - 0.5) < 0.001
        assert result["data"]["vig_pct"] > 0

    def test_two_way_market(self):
        # -150/+130 → probs sum > 1, de-vig removes overround
        result = devig({"params": {"odds": "-150,+130", "format": "american"}})
        assert result["status"] is True
        outcomes = result["data"]["outcomes"]
        total_fair = sum(o["fair_prob"] for o in outcomes)
        assert abs(total_fair - 1.0) < 0.001

    def test_three_way_soccer(self):
        # Soccer 3-way moneyline
        result = devig({"params": {"odds": "-120,+250,+350", "format": "american"}})
        assert result["status"] is True
        outcomes = result["data"]["outcomes"]
        assert len(outcomes) == 3
        total_fair = sum(o["fair_prob"] for o in outcomes)
        assert abs(total_fair - 1.0) < 0.001

    def test_decimal_format(self):
        result = devig({"params": {"odds": "1.91,1.91", "format": "decimal"}})
        assert result["status"] is True
        outcomes = result["data"]["outcomes"]
        assert abs(outcomes[0]["fair_prob"] - 0.5) < 0.01

    def test_probability_format(self):
        result = devig({"params": {"odds": "0.55,0.50", "format": "probability"}})
        assert result["status"] is True
        total_fair = sum(o["fair_prob"] for o in result["data"]["outcomes"])
        assert abs(total_fair - 1.0) < 0.001

    def test_list_input(self):
        result = devig({"params": {"odds": [-150, 130], "format": "american"}})
        assert result["status"] is True

    def test_single_outcome_error(self):
        result = devig({"params": {"odds": "-150", "format": "american"}})
        assert result["status"] is False

    def test_missing_odds(self):
        result = devig({"params": {}})
        assert result["status"] is False

    def test_overround_positive(self):
        # Any real book odds should have positive vig
        result = devig({"params": {"odds": "-110,-110", "format": "american"}})
        assert result["data"]["overround"] > 1.0
        assert result["data"]["vig_pct"] > 0


# ============================================================
# Find Edge
# ============================================================


class TestFindEdge:
    def test_positive_edge(self):
        result = find_edge({"params": {"fair_prob": 0.60, "market_prob": 0.50}})
        assert result["status"] is True
        assert result["data"]["edge"] > 0
        assert result["data"]["ev_per_dollar"] > 0
        assert result["data"]["recommendation"] == "bet"

    def test_negative_edge(self):
        result = find_edge({"params": {"fair_prob": 0.40, "market_prob": 0.50}})
        assert result["status"] is True
        assert result["data"]["edge"] < 0
        assert result["data"]["ev_per_dollar"] < 0
        assert result["data"]["recommendation"] == "no bet"

    def test_zero_edge(self):
        result = find_edge({"params": {"fair_prob": 0.50, "market_prob": 0.50}})
        assert result["status"] is True
        assert result["data"]["edge"] == 0
        assert result["data"]["recommendation"] == "no bet"

    def test_known_values(self):
        # fair=0.60, market=0.50 → edge=0.10, EV=0.20, Kelly=0.20
        result = find_edge({"params": {"fair_prob": 0.60, "market_prob": 0.50}})
        assert abs(result["data"]["edge"] - 0.10) < 0.001
        assert abs(result["data"]["ev_per_dollar"] - 0.20) < 0.001
        assert abs(result["data"]["kelly_fraction"] - 0.20) < 0.001

    def test_invalid_fair_prob(self):
        result = find_edge({"params": {"fair_prob": 1.5, "market_prob": 0.50}})
        assert result["status"] is False

    def test_invalid_market_prob(self):
        result = find_edge({"params": {"fair_prob": 0.50, "market_prob": 0}})
        assert result["status"] is False


# ============================================================
# Kelly Criterion
# ============================================================


class TestKellyCriterion:
    def test_positive_edge(self):
        result = kelly_criterion({"params": {"fair_prob": 0.60, "market_prob": 0.50}})
        assert result["status"] is True
        assert result["data"]["kelly_fraction"] > 0
        assert result["data"]["recommendation"] == "bet"

    def test_negative_edge(self):
        result = kelly_criterion({"params": {"fair_prob": 0.40, "market_prob": 0.50}})
        assert result["status"] is True
        assert result["data"]["kelly_fraction"] < 0
        assert result["data"]["recommendation"] == "no bet"

    def test_known_kelly(self):
        # fair=0.60, market=0.50 → f* = (0.60-0.50)/(1-0.50) = 0.20
        result = kelly_criterion({"params": {"fair_prob": 0.60, "market_prob": 0.50}})
        assert abs(result["data"]["kelly_fraction"] - 0.20) < 0.001

    def test_small_edge(self):
        # fair=0.52, market=0.50 → f* = 0.02/0.50 = 0.04
        result = kelly_criterion({"params": {"fair_prob": 0.52, "market_prob": 0.50}})
        assert abs(result["data"]["kelly_fraction"] - 0.04) < 0.001

    def test_net_odds_computed(self):
        # market=0.40 → b = 1/0.40 - 1 = 1.5
        result = kelly_criterion({"params": {"fair_prob": 0.60, "market_prob": 0.40}})
        assert abs(result["data"]["net_odds"] - 1.5) < 0.001

    def test_invalid_fair_prob(self):
        result = kelly_criterion({"params": {"fair_prob": 0, "market_prob": 0.50}})
        assert result["status"] is False

    def test_invalid_market_prob(self):
        result = kelly_criterion({"params": {"fair_prob": 0.50, "market_prob": 1.0}})
        assert result["status"] is False


# ============================================================
# Evaluate Bet (all-in-one)
# ============================================================


class TestEvaluateBet:
    def test_basic_evaluation(self):
        result = evaluate_bet({
            "params": {
                "book_odds": "-150,+130",
                "market_prob": 0.52,
            }
        })
        assert result["status"] is True
        assert "devig" in result["data"]
        assert "edge" in result["data"]
        assert "recommendation" in result["data"]
        assert "summary" in result["data"]

    def test_no_edge_no_bet(self):
        # If market prob matches fair prob, should be no bet
        # -110/-110 → fair 50%/50%, market at 0.50 → no edge
        result = evaluate_bet({
            "params": {
                "book_odds": "-110,-110",
                "market_prob": 0.50,
            }
        })
        assert result["status"] is True
        assert abs(result["data"]["edge"]["edge"]) < 0.01

    def test_decimal_format(self):
        result = evaluate_bet({
            "params": {
                "book_odds": "1.67,2.30",
                "book_format": "decimal",
                "market_prob": 0.52,
            }
        })
        assert result["status"] is True

    def test_second_outcome(self):
        # Evaluate the second outcome (away team / underdog)
        result = evaluate_bet({
            "params": {
                "book_odds": "-150,+130",
                "market_prob": 0.52,
                "outcome": 1,
            }
        })
        assert result["status"] is True
        # The away side fair prob should be ~42%
        fair_prob = result["data"]["devig"]["outcomes"][1]["fair_prob"]
        assert 0.35 < fair_prob < 0.50

    def test_missing_book_odds(self):
        result = evaluate_bet({"params": {"market_prob": 0.50}})
        assert result["status"] is False

    def test_invalid_market_prob(self):
        result = evaluate_bet({
            "params": {"book_odds": "-150,+130", "market_prob": 1.5}
        })
        assert result["status"] is False

    def test_outcome_out_of_range(self):
        result = evaluate_bet({
            "params": {
                "book_odds": "-150,+130",
                "market_prob": 0.50,
                "outcome": 5,
            }
        })
        assert result["status"] is False


# ============================================================
# Find Arbitrage
# ============================================================


class TestFindArbitrage:
    def test_arbitrage_exists(self):
        # Sum = 0.97 < 1.0 → arbitrage
        result = find_arbitrage({"params": {"market_probs": "0.48,0.49"}})
        assert result["status"] is True
        assert result["data"]["arbitrage_found"] is True
        assert result["data"]["arbitrage_pct"] > 0
        assert result["data"]["total_implied"] < 1.0

    def test_no_arbitrage(self):
        # Sum = 1.05 > 1.0 → no arbitrage
        result = find_arbitrage({"params": {"market_probs": "0.55,0.50"}})
        assert result["status"] is True
        assert result["data"]["arbitrage_found"] is False
        assert result["data"]["overround_pct"] > 0

    def test_three_way(self):
        # 3-way soccer market with arb
        result = find_arbitrage({"params": {"market_probs": "0.35,0.25,0.30"}})
        assert result["status"] is True
        assert result["data"]["arbitrage_found"] is True
        assert len(result["data"]["allocations"]) == 3

    def test_labels(self):
        result = find_arbitrage({
            "params": {"market_probs": "0.48,0.49", "labels": "home,away"}
        })
        assert result["data"]["allocations"][0]["label"] == "home"
        assert result["data"]["allocations"][1]["label"] == "away"

    def test_labels_mismatch(self):
        result = find_arbitrage({
            "params": {"market_probs": "0.48,0.49", "labels": "home,draw,away"}
        })
        assert result["status"] is False

    def test_single_outcome_error(self):
        result = find_arbitrage({"params": {"market_probs": "0.50"}})
        assert result["status"] is False

    def test_prob_out_of_range(self):
        result = find_arbitrage({"params": {"market_probs": "0.50,1.5"}})
        assert result["status"] is False

    def test_missing_probs(self):
        result = find_arbitrage({"params": {}})
        assert result["status"] is False

    def test_allocations_sum_to_100(self):
        result = find_arbitrage({"params": {"market_probs": "0.48,0.49"}})
        total_alloc = sum(a["allocation_pct"] for a in result["data"]["allocations"])
        assert abs(total_alloc - 100.0) < 0.1

    def test_list_input(self):
        result = find_arbitrage({"params": {"market_probs": [0.48, 0.49]}})
        assert result["status"] is True


# ============================================================
# Parlay Analysis
# ============================================================


class TestParlayAnalysis:
    def test_plus_ev_parlay(self):
        # 3 legs with good odds offered
        result = parlay_analysis({
            "params": {"legs": "0.58,0.62,0.55", "parlay_odds": 600}
        })
        assert result["status"] is True
        assert result["data"]["is_plus_ev"] is True
        assert result["data"]["edge"] > 0
        assert result["data"]["num_legs"] == 3

    def test_minus_ev_parlay(self):
        # Low payout relative to fair odds
        result = parlay_analysis({
            "params": {"legs": "0.58,0.62,0.55", "parlay_odds": 200}
        })
        assert result["status"] is True
        assert result["data"]["is_plus_ev"] is False
        assert result["data"]["edge"] < 0

    def test_single_leg(self):
        result = parlay_analysis({
            "params": {"legs": "0.60", "parlay_odds": 100}
        })
        assert result["status"] is True
        assert result["data"]["num_legs"] == 1

    def test_correlation_increases_prob(self):
        # Positive correlation means legs are more likely to all hit together
        # combined = independent + corr * (min_leg - independent) > independent
        r1 = parlay_analysis({
            "params": {"legs": "0.58,0.62", "parlay_odds": 300, "correlation": 0.0}
        })
        r2 = parlay_analysis({
            "params": {"legs": "0.58,0.62", "parlay_odds": 300, "correlation": 0.2}
        })
        assert r2["data"]["combined_fair_prob"] > r1["data"]["combined_fair_prob"]

    def test_decimal_odds_format(self):
        result = parlay_analysis({
            "params": {"legs": "0.58,0.62", "parlay_odds": 5.0, "odds_format": "decimal"}
        })
        assert result["status"] is True

    def test_invalid_leg_prob(self):
        result = parlay_analysis({
            "params": {"legs": "0.58,1.5", "parlay_odds": 300}
        })
        assert result["status"] is False

    def test_missing_legs(self):
        result = parlay_analysis({"params": {"parlay_odds": 300}})
        assert result["status"] is False

    def test_invalid_correlation(self):
        result = parlay_analysis({
            "params": {"legs": "0.58,0.62", "parlay_odds": 300, "correlation": 0.8}
        })
        assert result["status"] is False

    def test_kelly_fraction_computed(self):
        result = parlay_analysis({
            "params": {"legs": "0.58,0.62,0.55", "parlay_odds": 600}
        })
        assert "kelly_fraction" in result["data"]

    def test_combined_prob_is_product(self):
        result = parlay_analysis({
            "params": {"legs": "0.50,0.50", "parlay_odds": 400}
        })
        assert abs(result["data"]["combined_fair_prob"] - 0.25) < 0.001


# ============================================================
# Line Movement
# ============================================================


class TestLineMovement:
    def test_basic_moneyline_movement(self):
        result = line_movement({
            "params": {"open_odds": -140, "close_odds": -160}
        })
        assert result["status"] is True
        assert result["data"]["moneyline"]["prob_shift"] > 0
        assert result["data"]["moneyline"]["moved_toward"] == "favorite"

    def test_no_movement(self):
        result = line_movement({
            "params": {"open_odds": -150, "close_odds": -150}
        })
        assert result["status"] is True
        assert result["data"]["moneyline"]["prob_shift"] == 0
        assert result["data"]["moneyline"]["direction"] == "no movement"

    def test_underdog_movement(self):
        result = line_movement({
            "params": {"open_odds": -150, "close_odds": -130}
        })
        assert result["status"] is True
        assert result["data"]["moneyline"]["prob_shift"] < 0
        assert result["data"]["moneyline"]["moved_toward"] == "underdog"

    def test_spread_only(self):
        result = line_movement({
            "params": {"open_line": -6.5, "close_line": -7.5, "market_type": "spread"}
        })
        assert result["status"] is True
        assert result["data"]["spread"]["line_change"] == -1.0
        assert result["data"]["spread"]["direction"] == "moved toward favorite"

    def test_total_movement(self):
        result = line_movement({
            "params": {"open_line": 220.5, "close_line": 223.5, "market_type": "total"}
        })
        assert result["status"] is True
        assert result["data"]["spread"]["direction"] == "total moved up"

    def test_both_ml_and_spread(self):
        result = line_movement({
            "params": {
                "open_odds": -140,
                "close_odds": -160,
                "open_line": -6.5,
                "close_line": -7.5,
            }
        })
        assert result["status"] is True
        assert "moneyline" in result["data"]
        assert "spread" in result["data"]

    def test_large_movement_steam_move(self):
        # 6%+ probability shift
        result = line_movement({
            "params": {"open_odds": -120, "close_odds": -200}
        })
        assert result["data"]["magnitude"] == "large"
        assert result["data"]["classification"] == "steam_move"

    def test_small_movement(self):
        # < 2% probability shift
        result = line_movement({
            "params": {"open_odds": -150, "close_odds": -155}
        })
        assert result["data"]["magnitude"] == "small"
        assert result["data"]["classification"] == "minor_adjustment"

    def test_missing_both_pairs(self):
        result = line_movement({"params": {"open_odds": -140}})
        assert result["status"] is False

    def test_reverse_line_movement(self):
        # ML moves toward favorite but spread moves toward underdog
        result = line_movement({
            "params": {
                "open_odds": -140,
                "close_odds": -160,
                "open_line": -7.5,
                "close_line": -6.5,
            }
        })
        assert result["data"]["classification"] == "reverse_line_movement"


# ============================================================
# Closing Line Value
# ============================================================


class TestClv:
    def test_devigged_close(self):
        # Took -110 → 110/210 = 11/21 = 0.523810.
        # Close -130/+110 → 13/23 + 10/21 = 503/483, so fair = (13/23) / (503/483) = 273/503 = 0.542744.
        # CLV = (273/503) / (11/21) - 1 = 200/5533 = 0.036147 (+3.61%).
        result = clv({"params": {"bet_odds": -110, "close_odds": "-130,+110"}})
        assert result["status"] is True
        d = result["data"]
        assert d["devigged"] is True
        assert d["basis"] == "devigged close"
        assert d["outcome"] == 0
        assert abs(d["bet_implied_prob"] - 0.523810) < 1e-6
        assert abs(d["close_implied_prob"] - 0.565217) < 1e-6
        assert abs(d["close_fair_prob"] - 0.542744) < 1e-6
        assert d["clv"] == round(200 / 5533, 6)
        assert d["clv_pct"] == "3.61%"
        assert d["beat_close"] is True
        assert d["close_vig_pct"] == 4.14

    def test_quoted_close_reads_high(self):
        # Only your side's close, -130 → 13/23, used as quoted (vig included).
        # CLV = (13/23) / (11/21) - 1 = 20/253 = 0.079051: higher than the devigged 3.61%.
        result = clv({"params": {"bet_odds": -110, "close_odds": -130}})
        assert result["status"] is True
        d = result["data"]
        assert d["devigged"] is False
        assert d["basis"] == "quoted close"
        assert d["outcome"] is None
        assert d["close_fair_prob"] is None
        assert d["close_vig_pct"] is None
        assert d["clv"] == round(20 / 253, 6)
        assert "quoted close" in result["message"]

    def test_exact_tie_is_zero(self):
        # Took -110; a no-vig close of -110/+110 gives your side 11/21 again. CLV must be 0, not 1e-6.
        result = clv({"params": {"bet_odds": -110, "close_odds": "-110,+110"}})
        assert result["data"]["clv"] == 0
        assert result["data"]["clv_pct"] == "0.00%"
        assert result["data"]["beat_close"] is False

    def test_even_money_tie(self):
        result = clv({"params": {"bet_odds": 100, "close_odds": "100,100"}})
        assert result["data"]["clv"] == 0
        assert result["data"]["beat_close"] is False

    def test_outcome_picks_the_other_side(self):
        # Took +120 → 100/220 = 5/11. Close "-130,+110", outcome 1: fair = (10/21) / (503/483) = 230/503.
        # CLV = (230/503) / (5/11) - 1 = 3/503 = 0.005964.
        result = clv({"params": {"bet_odds": 120, "close_odds": "-130,+110", "outcome": 1}})
        assert result["status"] is True
        assert abs(result["data"]["close_fair_prob"] - 230 / 503) < 1e-6
        assert result["data"]["clv"] == round(3 / 503, 6)

    def test_three_way_decimal(self):
        # Close 2/3/4 decimal → 1/2 + 1/3 + 1/4 = 13/12; outcome 2 fair = (1/4) / (13/12) = 3/13.
        # Took 4.5 → 2/9. CLV = (3/13) / (2/9) - 1 = 1/26 = 0.038462.
        result = clv({"params": {"bet_odds": 4.5, "close_odds": "2,3,4", "outcome": 2, "format": "decimal"}})
        assert result["status"] is True
        assert abs(result["data"]["close_fair_prob"] - 3 / 13) < 1e-6
        assert result["data"]["clv"] == round(1 / 26, 6)

    def test_negative_clv(self):
        # Took -150 (0.6), closed -110/-110 → fair 0.5. CLV = 0.5 / 0.6 - 1 = -1/6.
        result = clv({"params": {"bet_odds": -150, "close_odds": "-110,-110"}})
        assert result["data"]["clv"] == round(-1 / 6, 6)
        assert result["data"]["beat_close"] is False

    def test_probability_format(self):
        # Bought YES at 0.45; close YES 0.52 / NO 0.50 → fair YES = 0.52 / 1.02 = 26/51.
        # CLV = (26/51) / 0.45 - 1 = 0.132898.
        result = clv({"params": {"bet_odds": 0.45, "close_odds": "0.52,0.50", "format": "probability"}})
        assert abs(result["data"]["clv"] - 0.132898) < 1e-6

    def test_list_of_bets(self):
        # -110 vs close -130/+110 → 200/5533 = +0.036147 (devigged).
        # +150 (100/250) vs quoted close +140 (100/240) → 250/240 - 1 = 1/24 = +0.041667.
        # -150 (0.6) vs close -110/-110 → -1/6.
        # Mean of the unrounded values = (200/5533 + 1/24 - 1/6) / 3 = -0.029618; 2 of 3 beat the close.
        bets = [
            {"bet_odds": -110, "close_odds": "-130,+110"},
            {"bet_odds": 150, "close_odds": 140},
            {"bet_odds": -150, "close_odds": [-110, -110]},
        ]
        result = clv({"params": {"bets": json.dumps(bets)}})
        assert result["status"] is True
        d = result["data"]
        assert d["n"] == 3
        assert len(d["bets"]) == 3
        assert d["mean_clv"] == round((200 / 5533 + 1 / 24 - 1 / 6) / 3, 6)
        assert d["beat_close"] == 2
        assert d["beat_close_rate"] == round(2 / 3, 4)
        assert d["quoted_close"] == 1

    def test_list_accepts_python_list_and_per_bet_format(self):
        bets = [
            {"bet_odds": -110, "close_odds": "-130,+110"},
            {"bet_odds": 0.45, "close_odds": "0.52,0.50", "format": "probability"},
        ]
        result = clv({"params": {"bets": bets}})
        assert result["status"] is True
        assert abs(result["data"]["bets"][1]["clv"] - 0.132898) < 1e-6

    def test_list_error_names_the_bet(self):
        bets = [{"bet_odds": -110, "close_odds": -120}, {"bet_odds": 50, "close_odds": -120}]
        result = clv({"params": {"bets": bets}})
        assert result["status"] is False
        assert result["message"].startswith("bets[1]: bet_odds: Invalid American odds")
        # The hint names this command's parameter, not convert_odds' from_format.
        assert "format='decimal'" in result["message"]
        assert "from_format" not in result["message"]

    def test_bets_and_single_bet_together_rejected(self):
        result = clv({"params": {"bets": "[]", "bet_odds": -110, "close_odds": -120}})
        assert result["status"] is False
        assert "not both" in result["message"]

    def test_missing_close(self):
        result = clv({"params": {"bet_odds": -110}})
        assert result["status"] is False

    def test_outcome_out_of_range(self):
        result = clv({"params": {"bet_odds": -110, "close_odds": "-130,+110", "outcome": 2}})
        assert result["status"] is False
        assert "out of range" in result["message"]

    def test_fractional_outcome_rejected(self):
        # 0.9 must not truncate to outcome 0 and silently pick the other side.
        result = clv({"params": {"bet_odds": -110, "close_odds": "-130,+110", "outcome": 0.9}})
        assert result["status"] is False
        assert "outcome must be a whole number" in result["message"]

    def test_outcome_with_single_close_rejected(self):
        result = clv({"params": {"bet_odds": -110, "close_odds": -130, "outcome": 1}})
        assert result["status"] is False
        assert "every outcome of the closing market" in result["message"]

    def test_empty_close_slot_rejected(self):
        # "-130,,+110" would otherwise shift +110 to a different outcome index.
        for close in ("-130,,+110", "-130,+110,", [-130, None, 110]):
            result = clv({"params": {"bet_odds": -110, "close_odds": close}})
            assert result["status"] is False
            assert "empty slot" in result["message"]

    def test_invalid_close_odds(self):
        result = clv({"params": {"bet_odds": -110, "close_odds": "-130,50"}})
        assert result["status"] is False
        assert result["message"].startswith("close_odds: Invalid American odds")

    def test_overflowing_numbers_are_errors(self):
        result = clv({"params": {"bet_odds": 10**400, "close_odds": "-130,+110"}})
        assert result["status"] is False
        assert result["message"].startswith("bet_odds must be a number")
        result = clv({"params": {"bets": '[{"bet_odds": -110, "close_odds": "-130,+110", "outcome": 1e999}]'}})
        assert result["status"] is False
        assert result["message"].startswith("bets[0]: outcome must be a whole number")

    def test_non_finite_clv_is_an_error(self):
        # A tiny probability price makes close / taken overflow to infinity.
        result = clv({"params": {"bet_odds": 5e-324, "close_odds": "0.5,0.5", "format": "probability"}})
        assert result["status"] is False
        assert "finite" in result["message"]

    def test_bad_json(self):
        result = clv({"params": {"bets": "[{bet_odds: -110}"}})
        assert result["status"] is False
        assert "JSON array" in result["message"]


# ============================================================
# Score Bets
# ============================================================


class TestScoreBets:
    def test_coin_flip_forecasts(self):
        # A constant 50% forecast scores (0.5 - y)^2 = 0.25 and -ln(0.5) = ln 2 = 0.693147 whatever happens.
        bets = [{"prob": 0.5, "result": 1}, {"prob": 0.5, "result": 0}, {"prob": 0.5, "result": 0}]
        result = score_bets({"params": {"bets": bets}})
        assert result["status"] is True
        assert abs(result["data"]["brier"] - 0.25) < 1e-9
        assert abs(result["data"]["log_loss"] - math.log(2)) < 1e-6

    def test_perfect_forecasts(self):
        # Certain and right: Brier 0, log loss -ln(1 - 1e-15) ≈ 0.
        bets = [{"prob": 1, "result": 1}, {"prob": 0, "result": 0}]
        result = score_bets({"params": {"bets": bets}})
        assert result["data"]["brier"] == 0
        assert result["data"]["log_loss"] < 1e-9

    def test_certain_and_wrong_is_finite(self):
        # prob 1 that lost is clipped to 1 - 1e-15: log loss = -ln(1e-15) = 34.538776. Same for prob 0 that won.
        for bet in ({"prob": 1.0, "result": 0}, {"prob": 0.0, "result": 1}):
            result = score_bets({"params": {"bets": [bet]}})
            assert result["status"] is True
            assert result["data"]["brier"] == 1
            assert abs(result["data"]["log_loss"] - 34.538776) < 1e-3

    def test_hand_computed_log(self):
        bets = [
            {"prob": 0.60, "result": 1, "bet_odds": -110, "close_odds": "-130,+110"},
            {"prob": 0.55, "result": "loss", "bet_odds": 120, "close_odds": "-130,+110", "outcome": 1},
            {"prob": 0.70, "result": "win"},
            {"prob": 0.40, "result": "push", "bet_odds": 150, "close_odds": 140},
            {"prob": 0.50, "result": 0},
        ]
        result = score_bets({"params": {"bets": json.dumps(bets)}})
        assert result["status"] is True
        d = result["data"]
        # The push is left out of the scores: 4 settled bets, 2 wins.
        assert d["n"] == 4
        assert d["excluded"] == 1
        assert d["wins"] == 2
        # mean prob = (0.6 + 0.55 + 0.7 + 0.5) / 4 = 0.5875
        assert d["mean_prob"] == 0.5875
        # Brier = (0.4^2 + 0.55^2 + 0.3^2 + 0.5^2) / 4 = (0.16 + 0.3025 + 0.09 + 0.25) / 4 = 0.200625
        assert abs(d["brier"] - 0.200625) < 1e-9
        # Log loss = -(ln 0.6 + ln 0.45 + ln 0.7 + ln 0.5) / 4
        #          = (0.510826 + 0.798508 + 0.356675 + 0.693147) / 4 = 0.589789
        assert abs(d["log_loss"] - 0.589789) < 1e-6
        # Bins of 0.1: 0.50 and 0.55 share [0.5, 0.6) (mean 0.525, 0 wins); 0.6 and 0.7 sit alone.
        assert d["calibration"] == [
            {"bin": "0.50-0.60", "n": 2, "mean_prob": 0.525, "win_rate": 0.0, "gap": -0.525},
            {"bin": "0.60-0.70", "n": 1, "mean_prob": 0.6, "win_rate": 1.0, "gap": 0.4},
            {"bin": "0.70-0.80", "n": 1, "mean_prob": 0.7, "win_rate": 1.0, "gap": 0.3},
        ]
        # CLV counts the push too (see TestClv): (200/5533 + 3/503 + 1/24) / 3 = 0.027926.
        assert d["clv"]["n"] == 3
        assert d["clv"]["mean_clv"] == round((200 / 5533 + 3 / 503 + 1 / 24) / 3, 6)
        assert d["clv"]["beat_close"] == 3
        assert d["clv"]["quoted_close"] == 1

    def test_no_close_odds_means_no_clv(self):
        result = score_bets({"params": {"bets": [{"prob": 0.6, "result": 1, "bet_odds": -110}]}})
        assert result["data"]["clv"] is None

    def test_bin_edges(self):
        # Bins are [k/10, (k+1)/10): just below 0.3 is in 0.20-0.30, 0.3 itself in 0.30-0.40,
        # and 1.0 in the last bin, which is closed at 1.
        bets = [
            {"prob": 0.0, "result": 0},
            {"prob": 0.29999999999, "result": 0},
            {"prob": 0.3, "result": 0},
            {"prob": 0.9999, "result": 1},
            {"prob": 1.0, "result": 1},
        ]
        result = score_bets({"params": {"bets": bets}})
        rows = [(row["bin"], row["n"]) for row in result["data"]["calibration"]]
        assert rows == [("0.00-0.10", 1), ("0.20-0.30", 1), ("0.30-0.40", 1), ("0.90-1.00", 2)]

    def test_bin_edge_survives_float_rounding(self):
        # 0.29 * 100 = 28.999999999999996 in floating point; 0.29 still belongs in [0.29, 0.30).
        result = score_bets({"params": {"bets": [{"prob": 0.29, "result": 1}], "bins": 100}})
        assert result["data"]["calibration"][0]["bin"] == "0.29-0.30"

    def test_custom_bins(self):
        bets = [{"prob": 0.2, "result": 0}, {"prob": 0.5, "result": 1}, {"prob": 0.8, "result": 1}]
        result = score_bets({"params": {"bets": bets, "bins": 2}})
        assert [(row["bin"], row["n"]) for row in result["data"]["calibration"]] == [
            ("0.00-0.50", 1),
            ("0.50-1.00", 2),
        ]

    def test_all_pushes_and_voids_still_report_clv(self):
        # Nothing to score, but CLV is fixed when the bet is placed, so it is still reported.
        bets = [
            {"prob": 0.5, "result": "void", "bet_odds": -110, "close_odds": "-130,+110"},
            {"prob": 0.5, "result": "push"},
        ]
        result = score_bets({"params": {"bets": bets}})
        assert result["status"] is True
        d = result["data"]
        assert d["n"] == 0
        assert d["excluded"] == 2
        assert d["brier"] is None
        assert d["log_loss"] is None
        assert d["calibration"] == []
        assert d["clv"]["mean_clv"] == round(200 / 5533, 6)

    def test_void_is_excluded_like_a_push(self):
        bets = [{"prob": 0.6, "result": 1}, {"prob": 0.9, "result": "void"}]
        result = score_bets({"params": {"bets": bets}})
        assert result["data"]["n"] == 1
        assert result["data"]["excluded"] == 1
        assert abs(result["data"]["brier"] - 0.16) < 1e-9

    def test_missing_prob(self):
        result = score_bets({"params": {"bets": [{"result": 1}]}})
        assert result["status"] is False
        assert result["message"].startswith("bets[0]: prob is required")

    def test_bad_result(self):
        result = score_bets({"params": {"bets": [{"prob": 0.5, "result": "half-win"}]}})
        assert result["status"] is False
        assert "result must be" in result["message"]

    def test_prob_out_of_range(self):
        result = score_bets({"params": {"bets": [{"prob": 55, "result": 1}]}})
        assert result["status"] is False

    def test_overflowing_prob_is_an_error(self):
        result = score_bets({"params": {"bets": [{"prob": 10**400, "result": 1}]}})
        assert result["status"] is False
        assert result["message"].startswith("bets[0]: prob must be a number")

    def test_close_odds_without_bet_odds(self):
        result = score_bets({"params": {"bets": [{"prob": 0.5, "result": 1, "close_odds": -120}]}})
        assert result["status"] is False
        assert "bet_odds is required" in result["message"]

    def test_empty_list_shows_a_valid_example(self):
        result = score_bets({"params": {"bets": "[]"}})
        assert result["status"] is False
        example = result["message"].split("e.g. ")[1].strip("'")
        assert json.loads(example)[0] == {"prob": 0.6, "result": 1}

    def test_bins_out_of_range(self):
        result = score_bets({"params": {"bets": [{"prob": 0.5, "result": 1}], "bins": 0}})
        assert result["status"] is False

    def test_fractional_bins_rejected(self):
        result = score_bets({"params": {"bets": [{"prob": 0.5, "result": 1}], "bins": 2.5}})
        assert result["status"] is False
        assert "bins must be a whole number" in result["message"]
