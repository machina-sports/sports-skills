"""Betting analysis — odds conversion, de-vigging, edge detection, Kelly criterion.

Pure-computation module (no network calls). Uses stdlib only.
Works with odds from any source: ESPN (American), Polymarket (decimal prob),
Kalshi (integer prob), or raw decimal odds.

Functions:
1. convert_odds     — convert between American, decimal, and probability formats
2. devig            — strip vig/juice from sportsbook odds to get fair probabilities
3. find_edge        — compare fair probability to market price, compute edge + EV
4. kelly_criterion  — optimal bet sizing from two probabilities (no user estimation)
5. evaluate_bet     — all-in-one: book odds + market price → full risk profile
6. find_arbitrage   — detect guaranteed-profit opportunities across sources
7. parlay_analysis  — multi-leg parlay EV and Kelly analysis
8. line_movement    — quantify open→close line shifts
9. matchup_probability — win probability from two BPI ratings
10. clv             — closing-line value of a bet (or a list of bets)
11. score_bets      — Brier score, log loss, calibration and CLV of a settled bet log
"""

from __future__ import annotations

import json
import math
from fractions import Fraction

# ============================================================
# Response Helpers
# ============================================================


def _success(data, message=""):
    return {"status": True, "data": data, "message": message}


def _error(message, data=None):
    return {"status": False, "data": data, "message": message}


# ============================================================
# Internal: American odds ↔ implied probability
# ============================================================


_MIN_AMERICAN = 100


def _invalid_american(*values: float, format_param: str = "from_format") -> str | None:
    """Return an error message if any value is not a valid American price.

    The American scale runs from +100 (even money) upward for underdogs and from
    -100 downward for favorites; nothing lies between. The conversion formula
    degrades silently inside that band and even inverts the sign convention —
    -50 comes out as a 33% chance when negative odds must mean a favorite — so a
    value there is rejected rather than answered with a confident number. Decimal
    odds passed as American land here too, which is the common way to hit it.
    """
    if not all(math.isfinite(v) for v in values):
        return "Odds must be finite numbers"
    bad = [v for v in values if -_MIN_AMERICAN < v < _MIN_AMERICAN]
    if not bad:
        return None
    shown = ", ".join(f"{v:g}" for v in bad)
    return (
        f"Invalid American odds: {shown}. American prices must be <= -100 or >= +100 "
        "(nothing lies between). If these are decimal odds or probabilities, pass "
        f"them with {format_param}='decimal' or {format_param}='probability'."
    )


def _american_to_prob(odds: float) -> float:
    """Convert American odds to implied probability (0-1).

    Callers must validate with :func:`_invalid_american` first; this assumes a
    price already on the scale.
    """
    if odds < 0:
        return -odds / (-odds + 100)
    elif odds > 0:
        return 100 / (odds + 100)
    else:
        # Unreachable for validated input; even money rather than a ZeroDivision.
        return 0.5


def _prob_to_american(prob: float) -> float:
    """Convert implied probability (0-1) to American odds."""
    if prob <= 0 or prob >= 1:
        return 0.0
    if prob >= 0.5:
        return -(prob / (1 - prob)) * 100
    else:
        return ((1 - prob) / prob) * 100


def _decimal_to_prob(odds: float) -> float:
    """Convert decimal odds (e.g. 2.5) to implied probability."""
    if odds <= 0:
        return 0.0
    return 1.0 / odds


def _prob_to_decimal(prob: float) -> float:
    """Convert implied probability to decimal odds."""
    if prob <= 0:
        return 0.0
    return 1.0 / prob


def _implied_probs(
    odds_list: list[float], fmt: str, format_param: str = "from_format"
) -> tuple[list[float] | None, str | None]:
    """Implied probabilities of finite prices in ``fmt``, or an error message."""
    if fmt == "american":
        bad = _invalid_american(*odds_list, format_param=format_param)
        if bad:
            return None, bad
        raw_probs = [_american_to_prob(o) for o in odds_list]
    elif fmt == "decimal":
        if any(o <= 1.0 for o in odds_list):
            return None, "Decimal odds must be greater than 1.0"
        raw_probs = [_decimal_to_prob(o) for o in odds_list]
    elif fmt == "probability":
        if not all(0 < o < 1 for o in odds_list):
            return None, "Probability must be between 0 and 1 (exclusive)"
        raw_probs = list(odds_list)
    else:
        return None, f"Unknown format '{fmt}'. Use 'american', 'decimal', or 'probability'"
    if any(p <= 0 for p in raw_probs):
        return None, "All implied probabilities must be positive"
    return raw_probs, None


def _multiplicative_fair(raw_probs: list[float]) -> tuple[list[float], float]:
    """Multiplicative de-vig: fair[i] = raw[i] / sum(raw). Returns (fair_probs, overround)."""
    overround = sum(raw_probs)
    return [p / overround for p in raw_probs], overround


def _bisect(residual, lo: float, hi: float) -> float:
    """Root of a decreasing ``residual`` on [lo, hi], narrowed to adjacent floats."""
    for _ in range(2200):
        mid = (lo + hi) / 2
        if not lo < mid < hi:
            break
        if residual(mid) > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _devig_power(raw_probs: list[float], excess: Fraction) -> tuple[list[float], float]:
    """Solve sum(r_i ** k) = 1 by bisection (Štrumbelj, 2014).

    ``excess`` is the exact sum(r_i) - 1. The residual writes the largest term as
    ``expm1`` and adds the rest with ``fsum``, so it is centred on zero and keeps
    its accuracy when one price is close to 1.
    """
    if excess == 0:
        return list(raw_probs), 1.0
    logs = [math.log1p(p - 1) if p >= 0.5 else math.log(p) for p in raw_probs]
    top = max(range(len(logs)), key=logs.__getitem__)

    def residual(k: float) -> float:
        return math.fsum([math.expm1(k * logs[top])] + [math.exp(k * v) for i, v in enumerate(logs) if i != top])

    hi = 2.0
    while residual(hi) > 0 and hi < 2.0**60:
        hi *= 2
    k = _bisect(residual, 1.0, hi)
    return [math.exp(k * v) for v in logs], k


def _devig_shin(raw_probs: list[float], excess: Fraction) -> tuple[list[float], float]:
    """Solve Shin's insider model for z (Shin, 1993; Štrumbelj, 2014).

    For r_i, S = sum(r) and m_i = r_i / S, p_i = (sqrt(z² + 4(1-z) r_i m_i) - z)
    / (2(1-z)). The residual is sum(p_i - m_i), with each difference rewritten so
    it carries no cancellation: p_i - m_i = 4 m_i r_i (r_i e - z(1 - r_i + e))
    / (S (2r_i - z + D_i)(D_i + z)), where e = S - 1 exactly and D_i is the
    square root. That keeps z accurate to relative precision even when it is tiny.
    """
    if excess == 0:
        return list(raw_probs), 0.0
    e = float(excess)
    total = float(1 + excess)
    shares = [p / total for p in raw_probs]

    def root(p: float, z: float) -> float:
        return math.hypot(z, 2 * p * math.sqrt((1 - z) / total))

    def residual(z: float) -> float:
        terms = []
        for p, m in zip(raw_probs, shares):
            d = root(p, z)
            gap = (p * e - z * ((1 - p) + e)) / total
            terms.append(m * (4 * p / (2 * p + max(d - z, 0.0))) / (d + z) * gap)
        return math.fsum(terms)

    z = _bisect(residual, 0.0, 1.0)
    return [m * (2 * p / (root(p, z) + z)) for p, m in zip(raw_probs, shares)], z


# ============================================================
# 1. Convert Odds
# ============================================================


def convert_odds(request_data: dict) -> dict:
    """Convert odds between American, decimal, and probability formats.

    Params:
        odds (float): The odds value to convert.
        from_format (str): Source format — "american", "decimal", or "probability".
    """
    params = request_data.get("params", {})
    try:
        odds = float(params.get("odds", 0))
    except (TypeError, ValueError) as e:
        return _error(f"Invalid odds value: {e}")
    if not math.isfinite(odds):
        return _error("Odds must be a finite number")

    from_format = str(params.get("from_format", "american")).lower()

    if from_format == "american":
        bad = _invalid_american(odds)
        if bad:
            return _error(bad)
        prob = _american_to_prob(odds)
        decimal_odds = _prob_to_decimal(prob)
        american = odds
    elif from_format == "decimal":
        if odds <= 1.0:
            return _error("Decimal odds must be greater than 1.0")
        prob = _decimal_to_prob(odds)
        american = _prob_to_american(prob)
        decimal_odds = odds
    elif from_format == "probability":
        if not 0 < odds < 1:
            return _error("Probability must be between 0 and 1 (exclusive)")
        prob = odds
        american = _prob_to_american(prob)
        decimal_odds = _prob_to_decimal(prob)
    else:
        return _error(
            f"Unknown format '{from_format}'. Use 'american', 'decimal', or 'probability'"
        )

    return _success(
        {
            "implied_probability": round(prob, 6),
            "american": round(american, 1),
            "decimal": round(decimal_odds, 4),
            "from_format": from_format,
            "input_odds": odds,
        },
        f"Implied probability: {prob:.1%}",
    )


# ============================================================
# 2. De-vig
# ============================================================


def devig(request_data: dict) -> dict:
    """Remove vig/juice from sportsbook odds to get fair probabilities.

    Multiplicative is the default; additive, power and Shin are also available.
    Additive rejects negative probabilities. Non-multiplicative methods require
    a book with sum of implied probabilities at least one. With an explicit
    method, a fair probability that cannot be expressed as finite American odds
    is an error, except an exact additive zero, reported with fair_american 0.0.

    Params:
        odds (str): Comma-separated odds for all outcomes
                     (e.g. "-150,+130" for a 2-way, or "-110,-110" for spread/total).
        format (str): Odds format — "american" (default), "decimal", or "probability".
        method (str): "multiplicative", "additive", "power", or "shin".
    """
    params = request_data.get("params", {})
    raw = params.get("odds", "")
    if not raw:
        return _error("odds is required (comma-separated, e.g. '-150,+130')")

    try:
        if isinstance(raw, str):
            odds_list = [float(o.strip()) for o in raw.split(",")]
        elif isinstance(raw, list):
            odds_list = [float(o) for o in raw]
        else:
            return _error("odds must be a comma-separated string or list")
    except (TypeError, ValueError) as e:
        return _error(f"Invalid odds format: {e}")

    if len(odds_list) < 2:
        return _error("Need at least 2 outcome odds to de-vig")
    if not all(math.isfinite(o) for o in odds_list):
        return _error("Odds must be finite numbers")

    fmt = str(params.get("format", "american")).lower()

    # Convert all to implied probabilities
    raw_probs, err = _implied_probs(odds_list, fmt)
    if err:
        return _error(err)

    method = str(params.get("method", "multiplicative")).lower()
    if method not in ("multiplicative", "additive", "power", "shin"):
        return _error("Unknown method. Use 'multiplicative', 'additive', 'power', or 'shin'")
    fair_probs, overround = _multiplicative_fair(raw_probs)
    # Exact sum(r) - 1 of the parsed floats, so boundaries are decided before rounding.
    excess = sum(map(Fraction, raw_probs)) - 1
    if method != "multiplicative" and excess < 0:
        return _error(f"{method} requires an overround or fair book (sum of implied probabilities >= 1)")
    if method in ("power", "shin") and any(p >= 1 for p in raw_probs):
        return _error(f"{method} requires implied probabilities strictly between 0 and 1")
    parameter = {}
    exact_zero = set()
    if method == "additive":
        exact = [Fraction(p) - excess / len(raw_probs) for p in raw_probs]
        if any(p < 0 for p in exact):
            return _error("additive method produces a negative fair probability")
        exact_zero = {i for i, p in enumerate(exact) if p == 0}
        fair_probs = [float(p) for p in exact]
    elif method == "power":
        fair_probs, k = _devig_power(raw_probs, excess)
        parameter["power_k"] = k
    elif method == "shin":
        fair_probs, z = _devig_shin(raw_probs, excess)
        parameter["shin_z"] = z
    if "method" in params:
        # An exact additive zero keeps the 0.0 price the default path gives a zero
        # probability; any other probability must convert to finite American odds.
        for i, p in enumerate(fair_probs):
            if i not in exact_zero and not (0 < p < 1 and math.isfinite(_prob_to_american(p))):
                return _error(
                    f"{method} gives outcome {i} a fair probability too close to 0 or 1 to express as finite odds"
                )
    metadata = {"method": method, **parameter} if "method" in params else {}
    vig_pct = (overround - 1.0) * 100

    outcomes = []
    for i, (odds_val, raw_p, fair_p) in enumerate(zip(odds_list, raw_probs, fair_probs)):
        outcomes.append(
            {
                "outcome": i,
                "input_odds": odds_val,
                "implied_prob": round(raw_p, 6),
                "fair_prob": round(fair_p, 6),
                "fair_american": round(_prob_to_american(fair_p), 1),
            }
        )

    return _success(
        {
            "outcomes": outcomes,
            "overround": round(overround, 6),
            "vig_pct": round(vig_pct, 2),
            "format": fmt,
            **metadata,
        },
        f"Vig: {vig_pct:.2f}% | Fair probs: {', '.join(f'{p:.1%}' for p in fair_probs)}",
    )


# ============================================================
# 3. Find Edge
# ============================================================


def find_edge(request_data: dict) -> dict:
    """Compare fair probability to market price — compute edge, EV, and Kelly.

    The agent provides both values from data it already has:
    - fair_prob: from de-vigged sportsbook odds (ESPN/DraftKings)
    - market_prob: from a prediction market (Polymarket, Kalshi)

    Params:
        fair_prob (float): True/fair probability of the outcome (0-1).
        market_prob (float): Market price / implied probability to bet at (0-1).
    """
    params = request_data.get("params", {})
    try:
        fair_prob = float(params.get("fair_prob", 0))
        market_prob = float(params.get("market_prob", 0))
    except (TypeError, ValueError) as e:
        return _error(f"Invalid parameters: {e}")

    if not 0 < fair_prob < 1:
        return _error("fair_prob must be between 0 and 1 (exclusive)")
    if not 0 < market_prob < 1:
        return _error("market_prob must be between 0 and 1 (exclusive)")

    edge = fair_prob - market_prob
    ev_per_dollar = fair_prob / market_prob - 1.0  # ROI per $1 bet
    kelly = (fair_prob - market_prob) / (1.0 - market_prob) if market_prob < 1 else 0.0

    if edge > 0:
        recommendation = "bet"
        rating = "positive edge"
    elif edge == 0:
        recommendation = "no bet"
        rating = "no edge"
    else:
        recommendation = "no bet"
        rating = "negative edge"

    return _success(
        {
            "edge": round(edge, 6),
            "edge_pct": f"{edge * 100:.2f}%",
            "ev_per_dollar": round(ev_per_dollar, 6),
            "kelly_fraction": round(kelly, 6),
            "fair_prob": fair_prob,
            "market_prob": market_prob,
            "recommendation": recommendation,
        },
        f"Edge: {edge * 100:.2f}% ({rating}) | EV: {ev_per_dollar * 100:.2f}% | Kelly: {kelly:.4f}",
    )


# ============================================================
# 4. Kelly Criterion
# ============================================================


def kelly_criterion(request_data: dict) -> dict:
    """Compute the Kelly fraction from fair probability and market probability.

    f* = (fair_prob - market_prob) / (1 - market_prob)

    Equivalent to the classical f* = (p*b - q) / b where:
      p = fair_prob, b = (1/market_prob) - 1

    Params:
        fair_prob (float): True/fair probability of winning (0-1).
        market_prob (float): Market price you'd buy at (0-1).
    """
    params = request_data.get("params", {})
    try:
        fair_prob = float(params.get("fair_prob", 0))
        market_prob = float(params.get("market_prob", 0))
    except (TypeError, ValueError) as e:
        return _error(f"Invalid parameters: {e}")

    if not 0 < fair_prob < 1:
        return _error("fair_prob must be between 0 and 1 (exclusive)")
    if not 0 < market_prob < 1:
        return _error("market_prob must be between 0 and 1 (exclusive)")

    edge = fair_prob - market_prob
    f_star = edge / (1.0 - market_prob)
    b = (1.0 / market_prob) - 1.0  # net odds equivalent
    ev_per_dollar = fair_prob / market_prob - 1.0

    return _success(
        {
            "kelly_fraction": round(f_star, 6),
            "edge": round(edge, 6),
            "ev_per_dollar": round(ev_per_dollar, 6),
            "fair_prob": fair_prob,
            "market_prob": market_prob,
            "net_odds": round(b, 4),
            "recommendation": "bet" if f_star > 0 else "no bet",
        },
        f"Kelly fraction: {f_star:.4f} ({'positive edge' if f_star > 0 else 'negative edge'})",
    )


# ============================================================
# 5. Evaluate Bet (all-in-one)
# ============================================================


def evaluate_bet(request_data: dict) -> dict:
    """Full bet evaluation: convert book odds → de-vig → edge → Kelly.

    Takes sportsbook odds and a prediction market price, computes everything
    without requiring the user to estimate probabilities.

    Params:
        book_odds (str): Comma-separated sportsbook odds for all outcomes
                         (e.g. "-150,+130" for a 2-way market).
        market_prob (float): Prediction market price for the outcome you're
                             evaluating (0-1). This is the first outcome in book_odds.
        book_format (str): Format of book_odds — "american" (default), "decimal",
                           or "probability".
        outcome (int): Which outcome to evaluate (0-indexed, default: 0 = first).
    """
    params = request_data.get("params", {})

    # Step 1: De-vig the book odds
    book_odds = params.get("book_odds", "")
    if not book_odds:
        return _error("book_odds is required (e.g. '-150,+130')")

    book_format = str(params.get("book_format", "american")).lower()
    devig_result = devig({"params": {"odds": book_odds, "format": book_format}})
    if not devig_result["status"]:
        return devig_result

    # Step 2: Get fair probability for the target outcome
    outcome_idx = int(params.get("outcome", 0))
    outcomes = devig_result["data"]["outcomes"]
    if outcome_idx < 0 or outcome_idx >= len(outcomes):
        return _error(
            f"outcome index {outcome_idx} out of range (0-{len(outcomes) - 1})"
        )
    fair_prob = outcomes[outcome_idx]["fair_prob"]

    # Step 3: Get market probability
    try:
        market_prob = float(params.get("market_prob", 0))
    except (TypeError, ValueError) as e:
        return _error(f"Invalid market_prob: {e}")

    if not 0 < market_prob < 1:
        return _error("market_prob must be between 0 and 1 (exclusive)")

    # Step 4: Edge + Kelly
    edge_result = find_edge(
        {"params": {"fair_prob": fair_prob, "market_prob": market_prob}}
    )
    if not edge_result["status"]:
        return edge_result

    # Build response
    edge = edge_result["data"]["edge"]
    kelly = edge_result["data"]["kelly_fraction"]
    ev = edge_result["data"]["ev_per_dollar"]

    data = {
        "devig": devig_result["data"],
        "edge": edge_result["data"],
        "recommendation": "bet" if kelly > 0 else "no bet",
        "summary": (
            f"Fair: {fair_prob:.1%} | Market: {market_prob:.1%} | "
            f"Edge: {edge * 100:.2f}% | Kelly: {kelly:.4f} | EV: {ev * 100:.2f}%"
        ),
    }

    return _success(data, data["summary"])


# ============================================================
# 6. Arbitrage Detection
# ============================================================


def find_arbitrage(request_data: dict) -> dict:
    """Detect arbitrage opportunities across outcomes.

    If the sum of market probabilities for all outcomes is less than 1.0,
    there is a guaranteed-profit arbitrage opportunity. When no arbitrage
    exists, reports the overround (vig embedded in the prices).

    Params:
        market_probs (str): Comma-separated market probabilities for ALL outcomes
                            (0-1 each), e.g. "0.48,0.49" for 2-way or "0.40,0.25,0.30"
                            for 3-way.
        labels (str): Optional comma-separated outcome labels, e.g. "home,away".
    """
    params = request_data.get("params", {})
    raw = params.get("market_probs", "")
    if not raw:
        return _error("market_probs is required (comma-separated, e.g. '0.48,0.49')")

    try:
        if isinstance(raw, str):
            probs = [float(p.strip()) for p in raw.split(",")]
        elif isinstance(raw, list):
            probs = [float(p) for p in raw]
        else:
            return _error("market_probs must be a comma-separated string or list")
    except (TypeError, ValueError) as e:
        return _error(f"Invalid market_probs format: {e}")

    if len(probs) < 2:
        return _error("Need at least 2 outcome probabilities")
    if not all(0 < p < 1 for p in probs):
        return _error("All probabilities must be between 0 and 1 (exclusive)")

    # Parse labels
    raw_labels = params.get("labels", "")
    if raw_labels:
        if isinstance(raw_labels, str):
            labels = [l.strip() for l in raw_labels.split(",")]
        elif isinstance(raw_labels, list):
            labels = [str(l) for l in raw_labels]
        else:
            labels = None
        if labels and len(labels) != len(probs):
            return _error(
                f"labels count ({len(labels)}) must match market_probs count ({len(probs)})"
            )
    else:
        labels = None

    total_implied = sum(probs)
    arb_found = total_implied < 1.0

    if arb_found:
        arb_pct = (1.0 / total_implied - 1.0) * 100
    else:
        arb_pct = 0.0

    overround_pct = (total_implied - 1.0) * 100

    allocations = []
    for i, prob in enumerate(probs):
        alloc_pct = (prob / total_implied) * 100
        entry = {
            "outcome": i,
            "market_prob": prob,
            "allocation_pct": round(alloc_pct, 2),
        }
        if labels:
            entry["label"] = labels[i]
        allocations.append(entry)

    data = {
        "arbitrage_found": arb_found,
        "total_implied": round(total_implied, 6),
        "arbitrage_pct": round(arb_pct, 2),
        "overround_pct": round(overround_pct, 2),
        "allocations": allocations,
    }

    if arb_found:
        msg = f"Arbitrage found: {arb_pct:.2f}% guaranteed ROI"
    else:
        msg = f"No arbitrage (overround: {overround_pct:.2f}%)"

    return _success(data, msg)


# ============================================================
# 7. Parlay Analysis
# ============================================================


def parlay_analysis(request_data: dict) -> dict:
    """Analyze a multi-leg parlay: combined probability, EV, and Kelly.

    Computes the combined fair probability from independent legs, compares
    to the offered parlay odds, and determines if the parlay is +EV.

    Params:
        legs (str): Comma-separated fair probabilities per leg (0-1 each),
                     e.g. "0.58,0.62,0.55".
        parlay_odds (float): Offered parlay payout (American by default, e.g. 600
                              for +600, or decimal like 7.0).
        odds_format (str): Format of parlay_odds — "american" (default) or "decimal".
        correlation (float): Correlation adjustment (0.0 = independent, max 0.5). Positive
                              values increase combined probability since correlated legs
                              are more likely to co-occur (e.g. same-game parlays).
    """
    params = request_data.get("params", {})

    # Parse legs
    raw = params.get("legs", "")
    if not raw:
        return _error("legs is required (comma-separated fair probs, e.g. '0.58,0.62,0.55')")
    try:
        if isinstance(raw, str):
            leg_probs = [float(l.strip()) for l in raw.split(",")]
        elif isinstance(raw, list):
            leg_probs = [float(l) for l in raw]
        else:
            return _error("legs must be a comma-separated string or list")
    except (TypeError, ValueError) as e:
        return _error(f"Invalid legs format: {e}")

    if not all(0 < p < 1 for p in leg_probs):
        return _error("All leg probabilities must be between 0 and 1 (exclusive)")

    # Parse parlay odds
    try:
        parlay_odds = float(params.get("parlay_odds", 0))
    except (TypeError, ValueError) as e:
        return _error(f"Invalid parlay_odds: {e}")

    odds_format = str(params.get("odds_format", "american")).lower()
    if odds_format == "american":
        bad = _invalid_american(parlay_odds)
        if bad:
            return _error(bad)
        implied_prob = _american_to_prob(parlay_odds)
        offered_american = parlay_odds
        offered_decimal = _prob_to_decimal(implied_prob)
    elif odds_format == "decimal":
        if not (math.isfinite(parlay_odds) and parlay_odds > 1.0):
            return _error("Decimal parlay_odds must be greater than 1.0")
        implied_prob = _decimal_to_prob(parlay_odds)
        offered_decimal = parlay_odds
        offered_american = _prob_to_american(implied_prob)
    else:
        return _error(f"Unknown odds_format '{odds_format}'. Use 'american' or 'decimal'")

    # Correlation
    try:
        correlation = float(params.get("correlation", 0.0))
    except (TypeError, ValueError):
        correlation = 0.0
    if not 0 <= correlation <= 0.5:
        return _error("correlation must be between 0 and 0.5")

    # Combined fair probability
    # For independent legs: product of probs.
    # Correlation adjustment: blend between independent (product) and
    # "perfectly correlated" (min leg prob).  This gives a reasonable
    # approximation for same-game parlays without requiring a full
    # copula model.
    independent_prob = 1.0
    for p in leg_probs:
        independent_prob *= p
    if correlation > 0 and len(leg_probs) >= 2:
        min_leg = min(leg_probs)
        combined_adjusted = independent_prob + correlation * (min_leg - independent_prob)
    else:
        combined_adjusted = independent_prob

    fair_american = _prob_to_american(combined_adjusted)
    fair_decimal = _prob_to_decimal(combined_adjusted)

    # Edge and EV
    edge = combined_adjusted - implied_prob
    ev_per_dollar = combined_adjusted / implied_prob - 1.0 if implied_prob > 0 else 0.0
    is_plus_ev = edge > 0

    # Kelly on the parlay
    kelly = (combined_adjusted - implied_prob) / (1.0 - implied_prob) if implied_prob < 1 else 0.0

    # Build legs detail
    legs_detail = []
    for i, p in enumerate(leg_probs):
        legs_detail.append({
            "leg": i,
            "fair_prob": p,
            "fair_american": round(_prob_to_american(p), 1),
        })

    data = {
        "num_legs": len(leg_probs),
        "legs": legs_detail,
        "combined_fair_prob": round(combined_adjusted, 6),
        "fair_parlay_american": round(fair_american, 1),
        "fair_parlay_decimal": round(fair_decimal, 4),
        "offered_parlay_american": round(offered_american, 1),
        "offered_parlay_decimal": round(offered_decimal, 4),
        "implied_parlay_prob": round(implied_prob, 6),
        "edge": round(edge, 6),
        "edge_pct": f"{edge * 100:.2f}%",
        "ev_per_dollar": round(ev_per_dollar, 6),
        "is_plus_ev": is_plus_ev,
        "kelly_fraction": round(kelly, 6),
        "correlation_applied": correlation,
    }

    if is_plus_ev:
        recommendation = f"+EV parlay (edge: {edge * 100:.2f}%)"
    else:
        recommendation = f"-EV parlay (edge: {edge * 100:.2f}%). No bet."

    data["recommendation"] = recommendation

    msg = (
        f"{len(leg_probs)}-leg parlay | "
        f"Fair: {combined_adjusted:.1%} | "
        f"Offered: {'+' if offered_american > 0 else ''}{offered_american:.0f} ({implied_prob:.1%}) | "
        f"Edge: {edge * 100:.2f}% | "
        f"{'+ EV' if is_plus_ev else '- EV'}"
    )

    return _success(data, msg)


# ============================================================
# 8. Line Movement Analysis
# ============================================================


def line_movement(request_data: dict) -> dict:
    """Analyze line movement between open and close.

    Quantifies how a line has moved and classifies the movement. Works with
    moneyline odds, spread lines, or both. ESPN provides open and close data
    in its odds structure.

    Params:
        open_odds (float): Opening American odds (e.g. -140).
        close_odds (float): Closing American odds (e.g. -160).
        open_line (float): Opening spread/total line (e.g. -6.5).
        close_line (float): Closing spread/total line (e.g. -7.5).
        market_type (str): "moneyline", "spread", or "total" (default: "moneyline").
    """
    params = request_data.get("params", {})

    has_ml = params.get("open_odds") is not None and params.get("close_odds") is not None
    has_spread = params.get("open_line") is not None and params.get("close_line") is not None

    if not has_ml and not has_spread:
        return _error(
            "Need at least one pair: open_odds + close_odds, or open_line + close_line"
        )

    market_type = str(params.get("market_type", "moneyline")).lower()
    data = {"market_type": market_type}

    prob_shift = 0.0
    ml_direction = None
    spread_direction = None

    # Moneyline analysis
    if has_ml:
        try:
            open_odds = float(params["open_odds"])
            close_odds = float(params["close_odds"])
        except (TypeError, ValueError) as e:
            return _error(f"Invalid odds values: {e}")

        bad = _invalid_american(open_odds, close_odds)
        if bad:
            return _error(bad)
        open_prob = _american_to_prob(open_odds)
        close_prob = _american_to_prob(close_odds)
        prob_shift = close_prob - open_prob

        if prob_shift > 0:
            direction = "shortened"
            moved_toward = "favorite"
        elif prob_shift < 0:
            direction = "lengthened"
            moved_toward = "underdog"
        else:
            direction = "no movement"
            moved_toward = "none"

        ml_direction = direction

        data["moneyline"] = {
            "open_odds": open_odds,
            "close_odds": close_odds,
            "open_implied_prob": round(open_prob, 6),
            "close_implied_prob": round(close_prob, 6),
            "prob_shift": round(prob_shift, 6),
            "prob_shift_pct": f"{prob_shift * 100:.2f}%",
            "direction": direction,
            "moved_toward": moved_toward,
        }

    # Spread/total analysis
    if has_spread:
        try:
            open_line = float(params["open_line"])
            close_line = float(params["close_line"])
        except (TypeError, ValueError) as e:
            return _error(f"Invalid line values: {e}")
        if not (math.isfinite(open_line) and math.isfinite(close_line)):
            return _error("Line values must be finite numbers")

        line_change = close_line - open_line

        if market_type == "total":
            if line_change > 0:
                direction = "total moved up"
            elif line_change < 0:
                direction = "total moved down"
            else:
                direction = "no movement"
        else:
            # Spread: more negative = favorite giving more points
            if line_change < 0:
                direction = "moved toward favorite"
            elif line_change > 0:
                direction = "moved toward underdog"
            else:
                direction = "no movement"

        spread_direction = direction

        data["spread"] = {
            "open_line": open_line,
            "close_line": close_line,
            "line_change": round(line_change, 2),
            "direction": direction,
        }

    # Magnitude classification (based on moneyline prob shift if available)
    abs_shift = abs(prob_shift)
    if has_ml:
        if abs_shift < 0.02:
            magnitude = "small"
        elif abs_shift < 0.05:
            magnitude = "moderate"
        else:
            magnitude = "large"
    elif has_spread:
        abs_line = abs(close_line - open_line)
        if market_type == "total":
            # Totals move in larger increments (e.g., 220 → 223)
            if abs_line <= 1.0:
                magnitude = "small"
            elif abs_line <= 3.0:
                magnitude = "moderate"
            else:
                magnitude = "large"
        else:
            # Spread: 0.5 = half-point move (minor), 1-2 = moderate, 3+ = large
            if abs_line <= 0.5:
                magnitude = "small"
            elif abs_line <= 2.0:
                magnitude = "moderate"
            else:
                magnitude = "large"
    else:
        magnitude = "unknown"

    data["magnitude"] = magnitude

    # Classification
    if has_ml and has_spread:
        # Check for reverse line movement (ML and spread move opposite ways)
        ml_fav = ml_direction == "shortened"
        spread_fav = spread_direction == "moved toward favorite"
        if ml_fav != spread_fav and ml_direction != "no movement" and spread_direction != "no movement":
            classification = "reverse_line_movement"
        elif magnitude == "large":
            classification = "steam_move"
        elif magnitude == "moderate":
            classification = "sharp_action"
        else:
            classification = "minor_adjustment"
    elif magnitude == "large":
        classification = "steam_move"
    elif magnitude == "moderate":
        classification = "sharp_action"
    else:
        classification = "minor_adjustment"

    data["classification"] = classification

    # Build interpretation
    parts = []
    if has_ml:
        sign = "+" if close_odds > 0 else ""
        parts.append(
            f"Moneyline moved from {'+' if open_odds > 0 else ''}{open_odds:.0f} "
            f"to {sign}{close_odds:.0f} ({prob_shift * 100:+.2f}% probability shift)"
        )
    if has_spread:
        parts.append(
            f"{'Total' if market_type == 'total' else 'Spread'} moved from "
            f"{open_line} to {close_line} ({line_change:+.1f})"
        )

    classification_labels = {
        "steam_move": "Large, one-directional move suggesting coordinated sharp money.",
        "sharp_action": "Moderate move suggesting professional action.",
        "minor_adjustment": "Small adjustment, normal market balancing.",
        "reverse_line_movement": "Moneyline and spread moving in opposite directions — possible sharp vs public split.",
    }
    parts.append(classification_labels.get(classification, ""))

    data["interpretation"] = " ".join(parts)

    # Message
    if has_ml:
        msg = (
            f"Line movement: {'+' if open_odds > 0 else ''}{open_odds:.0f} → "
            f"{'+' if close_odds > 0 else ''}{close_odds:.0f} | "
            f"Shift: {prob_shift * 100:+.2f}% | "
            f"{magnitude.title()} ({classification.replace('_', ' ')})"
        )
    else:
        msg = (
            f"Line movement: {open_line} → {close_line} | "
            f"{magnitude.title()} ({classification.replace('_', ' ')})"
        )

    return _success(data, msg)


# ============================================================
# 9. Matchup Probability (BPI-based)
# ============================================================


def matchup_probability(request_data: dict) -> dict:
    """Compute win probability from BPI ratings using a logistic model.

    Pure computation, no network calls. Input two BPI ratings and get the
    head-to-head win probability.

    Formula: P(A wins) = 1 / (1 + 10^(-(bpi_a - bpi_b) / scale))
    where scale = 10 is calibrated to BPI's typical range.

    Params:
        bpi_a (float): BPI rating for team A.
        bpi_b (float): BPI rating for team B.
    """
    params = request_data.get("params", {})
    try:
        bpi_a = float(params.get("bpi_a", 0))
        bpi_b = float(params.get("bpi_b", 0))
    except (TypeError, ValueError) as e:
        return _error(f"Invalid parameters: {e}")

    bpi_diff = bpi_a - bpi_b
    win_prob_a = 1.0 / (1.0 + 10 ** (-bpi_diff / 10.0))
    win_prob_b = 1.0 - win_prob_a

    return _success(
        {
            "win_prob_a": round(win_prob_a, 6),
            "win_prob_b": round(win_prob_b, 6),
            "bpi_a": bpi_a,
            "bpi_b": bpi_b,
            "bpi_diff": round(bpi_diff, 2),
        },
        f"Team A: {win_prob_a:.1%} | Team B: {win_prob_b:.1%} (BPI diff: {bpi_diff:+.1f})",
    )


# ============================================================
# 10. Closing Line Value (CLV)
# ============================================================


_CLV_EXAMPLE = 'e.g. \'[{"bet_odds": -110, "close_odds": "-130,+110"}]\''
# A CLV closer to zero than this is float noise from an exact tie and reads as 0.
_CLV_TIE = 1e-12


def _shown(value) -> str:
    """A short repr for error messages (inputs can be huge integers)."""
    try:
        text = repr(value)
    except ValueError:  # int too large to print
        return "a number too large to use"
    return text if len(text) <= 40 else text[:37] + "..."


def _to_float(value, field: str) -> tuple[float | None, str | None]:
    """A finite float, or a field-specific error message."""
    if isinstance(value, bool):
        return None, f"{field} must be a number (got {_shown(value)})"
    try:
        number = float(value.strip() if isinstance(value, str) else value)
    except (TypeError, ValueError, OverflowError):
        return None, f"{field} must be a number (got {_shown(value)})"
    if not math.isfinite(number):
        return None, f"{field} must be a finite number"
    return number, None


def _to_int(value, field: str) -> tuple[int | None, str | None]:
    """A whole number (int, integral float, or digit string), or an error message."""
    if isinstance(value, bool):
        return None, f"{field} must be a whole number (got {_shown(value)})"
    if isinstance(value, int):
        return value, None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value), None
    if isinstance(value, str):
        try:
            return int(value.strip()), None
        except ValueError:
            pass
    return None, f"{field} must be a whole number (got {_shown(value)})"


def _parse_bets(raw, example: str) -> tuple[list | None, str | None]:
    """Parse ``bets`` from a JSON string (CLI/MCP) or a list (Python)."""
    if raw is None or raw == "":
        return None, f"bets is required: a JSON array of objects, {example}"
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as e:
            return None, f"bets must be a JSON array of objects ({e}), {example}"
    if not isinstance(raw, list) or not raw:
        return None, f"bets must be a non-empty JSON array of objects, {example}"
    for i, bet in enumerate(raw):
        if not isinstance(bet, dict):
            return None, f"bets[{i}] must be an object, {example}"
    return raw, None


def _parse_close_odds(close_odds) -> tuple[list[float] | None, str | None]:
    """Closing prices as floats; an empty slot would shift every later outcome index."""
    if close_odds is None or close_odds == "":
        return None, (
            "close_odds is required: every outcome of the closing market comma-separated "
            "(e.g. '-130,+110') to de-vig it, or just your side's closing price (e.g. -125)"
        )
    if isinstance(close_odds, str):
        parts = close_odds.split(",")
    elif isinstance(close_odds, (list, tuple)):
        parts = list(close_odds)
    else:
        parts = [close_odds]
    closes = []
    for j, part in enumerate(parts):
        if part is None or (isinstance(part, str) and not part.strip()):
            return None, (
                f"close_odds has an empty slot at position {j}. List every outcome of the same "
                "closing market, e.g. '-130,+110'"
            )
        number, err = _to_float(part, "close_odds")
        if err:
            return None, err
        closes.append(number)
    if not closes:
        return None, "close_odds is required"
    return closes, None


def _clv_one(bet_odds, close_odds, outcome, fmt: str) -> tuple[dict | None, float, str | None]:
    """CLV of one bet. Returns (row, unrounded clv, error)."""
    if bet_odds is None or bet_odds == "":
        return None, 0.0, "bet_odds is required (the price you took, e.g. -110)"
    bet, err = _to_float(bet_odds, "bet_odds")
    if err:
        return None, 0.0, err
    bet_probs, err = _implied_probs([bet], fmt, format_param="format")
    if err:
        return None, 0.0, f"bet_odds: {err}"
    bet_prob = bet_probs[0]

    closes, err = _parse_close_odds(close_odds)
    if err:
        return None, 0.0, err
    idx, err = _to_int(0 if outcome is None else outcome, "outcome")
    if err:
        return None, 0.0, err
    close_raw, err = _implied_probs(closes, fmt, format_param="format")
    if err:
        return None, 0.0, f"close_odds: {err}"

    if len(closes) == 1:
        if idx != 0:
            msg = f"outcome {idx} needs every outcome of the closing market in close_odds; only one price was given"
            return None, 0.0, msg
        devigged = False
        close_prob = close_raw[0]
        fair_prob = None
        vig_pct = None
        basis_prob = close_prob
    else:
        if not 0 <= idx < len(closes):
            return None, 0.0, f"outcome index {idx} out of range (0-{len(closes) - 1})"
        fair_probs, overround = _multiplicative_fair(close_raw)
        devigged = True
        close_prob = close_raw[idx]
        fair_prob = fair_probs[idx]
        vig_pct = round((overround - 1.0) * 100, 2)
        basis_prob = fair_prob

    # Return per $1 staked if the closing probability is the true one:
    # basis_prob * decimal_taken - 1 = basis_prob / bet_prob - 1. Computed unrounded.
    clv_value = basis_prob / bet_prob - 1.0
    if not math.isfinite(clv_value):
        return None, 0.0, "bet_odds: price is too long to compute a finite CLV"
    if abs(clv_value) < _CLV_TIE:
        clv_value = 0.0
    return (
        {
            "bet_odds": bet,
            "bet_implied_prob": round(bet_prob, 6),
            "close_odds": closes,
            "outcome": idx if devigged else None,
            "close_implied_prob": round(close_prob, 6),
            "close_fair_prob": round(fair_prob, 6) if devigged else None,
            "close_vig_pct": vig_pct,
            "devigged": devigged,
            "basis": "devigged close" if devigged else "quoted close",
            "clv": round(clv_value, 6),
            "clv_pct": f"{clv_value * 100:.2f}%",
            "clv_prob": round(basis_prob - bet_prob, 6),
            "beat_close": clv_value > 0,
            "format": fmt,
        },
        clv_value,
        None,
    )


def _clv_summary(rows: list[dict], values: list[float]) -> dict:
    """Mean CLV from the unrounded per-bet values."""
    n = len(rows)
    mean = sum(values) / n
    beat = sum(1 for r in rows if r["beat_close"])
    return {
        "n": n,
        "mean_clv": round(mean, 6),
        "mean_clv_pct": f"{mean * 100:.2f}%",
        "beat_close": beat,
        "beat_close_rate": round(beat / n, 4),
        "quoted_close": sum(1 for r in rows if not r["devigged"]),
    }


def clv(request_data: dict) -> dict:
    """Closing-line value: the odds you took versus the closing price.

    clv = close_prob / bet_implied_prob - 1, the return per $1 staked if the closing
    probability is the true one. When close_odds lists every outcome of the same
    closing market, the close is de-vigged (multiplicative, as in ``devig``) and
    ``outcome`` picks your side. A single closing price is used as quoted; its vig
    makes CLV read high.

    Params:
        bet_odds (float): Odds you took (one bet).
        close_odds (str): Every outcome of the closing market, comma-separated
                          (e.g. "-130,+110"), or only your side's closing price.
        outcome (int): Your side's 0-based index in close_odds (default: 0).
        format (str): Odds format — "american" (default), "decimal", or "probability".
        bets (str | list): Instead of the above, a JSON array of
                           {"bet_odds", "close_odds", "outcome"?, "format"?} objects.
    """
    params = request_data.get("params", {})
    fmt = str(params.get("format", "american")).lower()
    raw_bets = params.get("bets")

    if raw_bets is not None and raw_bets != "":
        if params.get("bet_odds") is not None or params.get("close_odds") is not None:
            return _error("Pass either bets (a list) or bet_odds + close_odds (one bet), not both")
        bets, err = _parse_bets(raw_bets, _CLV_EXAMPLE)
        if err:
            return _error(err)
        rows, values = [], []
        for i, bet in enumerate(bets):
            row, value, err = _clv_one(
                bet.get("bet_odds"),
                bet.get("close_odds"),
                bet.get("outcome", 0),
                str(bet.get("format", fmt)).lower(),
            )
            if err:
                return _error(f"bets[{i}]: {err}")
            rows.append(row)
            values.append(value)
        summary = _clv_summary(rows, values)
        return _success(
            {"bets": rows, **summary},
            f"Mean CLV: {summary['mean_clv_pct']} over {summary['n']} bets | "
            f"Beat the close: {summary['beat_close']}/{summary['n']}",
        )

    if params.get("bet_odds") is None or params.get("close_odds") is None:
        return _error(
            "Need bet_odds + close_odds for one bet (e.g. bet_odds=-110, close_odds='-130,+110'), "
            f"or bets for a list, {_CLV_EXAMPLE}"
        )
    row, _, err = _clv_one(params["bet_odds"], params["close_odds"], params.get("outcome", 0), fmt)
    if err:
        return _error(err)
    if row["devigged"]:
        msg = (
            f"CLV: {row['clv_pct']} vs devigged close | Close fair prob "
            f"{row['close_fair_prob']:.1%} vs taken {row['bet_implied_prob']:.1%}"
        )
    else:
        msg = (
            f"CLV: {row['clv_pct']} vs quoted close (vig included, so CLV reads high) | Quoted close prob "
            f"{row['close_implied_prob']:.1%} vs taken {row['bet_implied_prob']:.1%}"
        )
    return _success(row, msg)


# ============================================================
# 11. Score a Bet Log (Brier, log loss, calibration, CLV)
# ============================================================


_SCORE_EXAMPLE = 'e.g. \'[{"prob": 0.6, "result": 1}, {"prob": 0.55, "result": 0}]\''
_LOG_LOSS_EPS = 1e-15
_RESULT_WORDS = {
    "win": 1,
    "won": 1,
    "w": 1,
    "1": 1,
    "loss": 0,
    "lost": 0,
    "lose": 0,
    "l": 0,
    "0": 0,
    "push": None,
    "void": None,
}


def _parse_result(value) -> tuple[int | None, str | None]:
    """1 for a win, 0 for a loss, None for a push/void; or an error message."""
    if isinstance(value, bool):
        return int(value), None
    if isinstance(value, (int, float)) and value in (0, 1):
        return int(value), None
    if isinstance(value, str) and value.strip().lower() in _RESULT_WORDS:
        return _RESULT_WORDS[value.strip().lower()], None
    return None, f"result must be 1/0, win/loss, or push/void (got {_shown(value)})"


def _calibration_bin(prob: float, bins: int) -> int:
    """Index k with k/bins <= prob < (k+1)/bins; the last bin also holds 1.0."""
    k = min(int(prob * bins), bins - 1)
    # prob * bins can round across an edge; settle it against the edges themselves.
    while k > 0 and prob < k / bins:
        k -= 1
    while k < bins - 1 and prob >= (k + 1) / bins:
        k += 1
    return k


def score_bets(request_data: dict) -> dict:
    """Score a settled bet log: Brier score, log loss, calibration table, and mean CLV.

    brier = mean((prob - result)^2); log_loss = -mean(result*ln(prob) + (1-result)*ln(1-prob)),
    with prob clipped to [1e-15, 1 - 1e-15]. Calibration bins are equal-width,
    [k/bins, (k+1)/bins), with the last bin closed at 1. Pushes and voids are left out
    of the forecast scores but still count toward CLV, which does not depend on the result.

    Params:
        bets (str | list): JSON array of objects, one per bet:
                           prob (your probability, 0-1), result (1/0, win/loss, push/void),
                           and optionally bet_odds, close_odds, outcome, format (as in clv).
        bins (int): Number of calibration bins over [0, 1] (default: 10).
        format (str): Default odds format for bet_odds/close_odds (default: "american").
    """
    params = request_data.get("params", {})
    bets, err = _parse_bets(params.get("bets"), _SCORE_EXAMPLE)
    if err:
        return _error(err)
    fmt = str(params.get("format", "american")).lower()
    bins, err = _to_int(params.get("bins", 10), "bins")
    if err:
        return _error(err)
    if not 1 <= bins <= 100:
        return _error("bins must be between 1 and 100")

    scored = []  # (prob, result) for settled win/loss bets
    clv_rows, clv_values = [], []
    excluded = 0
    for i, bet in enumerate(bets):
        if bet.get("prob") is None:
            return _error(f"bets[{i}]: prob is required (your probability for the bet, 0-1)")
        prob, err = _to_float(bet["prob"], "prob")
        if err:
            return _error(f"bets[{i}]: {err}")
        if not 0 <= prob <= 1:
            return _error(f"bets[{i}]: prob must be between 0 and 1")
        result, err = _parse_result(bet.get("result"))
        if err:
            return _error(f"bets[{i}]: {err}")
        if bet.get("close_odds") is not None:
            row, value, err = _clv_one(
                bet.get("bet_odds"),
                bet["close_odds"],
                bet.get("outcome", 0),
                str(bet.get("format", fmt)).lower(),
            )
            if err:
                return _error(f"bets[{i}]: {err}")
            clv_rows.append(row)
            clv_values.append(value)
        if result is None:
            excluded += 1
        else:
            scored.append((prob, result))

    clv_summary = _clv_summary(clv_rows, clv_values) if clv_rows else None
    data = {
        "n": len(scored),
        "excluded": excluded,
        "wins": None,
        "win_rate": None,
        "mean_prob": None,
        "brier": None,
        "log_loss": None,
        "calibration": [],
        "clv": clv_summary,
    }
    if not scored:
        msg = f"No settled win/loss bets to score ({excluded} pushes/voids)"
        if clv_summary:
            msg += f" | Mean CLV {clv_summary['mean_clv_pct']} (n={clv_summary['n']})"
        return _success(data, msg)

    n = len(scored)
    wins = sum(y for _, y in scored)
    brier = sum((p - y) ** 2 for p, y in scored) / n
    log_loss = 0.0
    for p, y in scored:
        q = min(max(p, _LOG_LOSS_EPS), 1.0 - _LOG_LOSS_EPS)
        log_loss -= math.log(q) if y else math.log(1.0 - q)
    log_loss /= n

    buckets = [[] for _ in range(bins)]
    for p, y in scored:
        buckets[_calibration_bin(p, bins)].append((p, y))
    for k, bucket in enumerate(buckets):
        if not bucket:
            continue
        mean_prob = sum(p for p, _ in bucket) / len(bucket)
        win_rate = sum(y for _, y in bucket) / len(bucket)
        data["calibration"].append(
            {
                "bin": f"{k / bins:.2f}-{(k + 1) / bins:.2f}",
                "n": len(bucket),
                "mean_prob": round(mean_prob, 4),
                "win_rate": round(win_rate, 4),
                "gap": round(win_rate - mean_prob, 4),
            }
        )

    data.update(
        {
            "wins": wins,
            "win_rate": round(wins / n, 4),
            "mean_prob": round(sum(p for p, _ in scored) / n, 4),
            "brier": round(brier, 6),
            "log_loss": round(log_loss, 6),
        }
    )
    msg = f"Scored {n} bet{'s' if n != 1 else ''} | Brier {brier:.4f} | Log loss {log_loss:.4f}"
    if clv_summary:
        msg += f" | Mean CLV {clv_summary['mean_clv_pct']} (n={clv_summary['n']})"
    return _success(data, msg)
