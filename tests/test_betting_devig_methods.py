"""Devig methods: closed-form markets, solver accuracy, edge cases, and command wiring."""

import json
import math

import pytest

from sports_skills import betting, cli
from sports_skills.betting._calcs import devig

METHODS = ["multiplicative", "additive", "power", "shin"]
# Twenty decimal prices with a 20.6% overround.
BOOK_20 = "5,6,8,9,11,13,15,17,19,21,26,29,34,41,51,61,67,81,101,101"


def run(odds, method, fmt="probability"):
    return betting.devig(odds=odds, format=fmt, method=method)


def fair(result):
    return [o["fair_prob"] for o in result["data"]["outcomes"]]


def american(result):
    return [o["fair_american"] for o in result["data"]["outcomes"]]


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("multiplicative", [0.545455, 0.272727, 0.181818]),
        ("additive", [0.566667, 0.266667, 0.166667]),
        ("power", [0.568024, 0.263672, 0.168304]),
        ("shin", [0.561065, 0.268096, 0.170839]),
    ],
)
def test_three_way(method, expected):
    result = run("0.6,0.3,0.2", method)
    assert result["status"]
    assert result["data"]["method"] == method
    assert fair(result) == expected
    assert sum(fair(result)) == pytest.approx(1, abs=1.5e-6)


# Roots from an 80-digit Decimal bisection of the same parsed floats.
@pytest.mark.parametrize(
    ("odds", "fmt", "power_k", "shin_z"),
    [
        ("0.6,0.3,0.2", "probability", 1.1072093830752250, 5.0670960845103433e-02),
        ("0.97,0.05", "probability", 1.1302928366957730, 2.2160947712418270e-02),
        ("-150,+130", "american", 1.0529699492310047, 3.4815418704795320e-02),
        (BOOK_20, "decimal", 1.0766457321696683, 1.1627750754892710e-02),
        ("0.9999999999999999,1e-8", "probability", 1.9578512594252999, 1.4999999597444252e-08),
        ("0.5,0.5,1e-300", "probability", 1.0, 5.3518375848799647e-301),
    ],
)
def test_solver_tolerance(odds, fmt, power_k, shin_z):
    # Documented tolerance: 1e-12 relative error in power_k and shin_z.
    assert run(odds, "power", fmt)["data"]["power_k"] == pytest.approx(power_k, rel=1e-12, abs=0)
    assert run(odds, "shin", fmt)["data"]["shin_z"] == pytest.approx(shin_z, rel=1e-12, abs=0)


def test_power_two_way_pythagorean():
    # 0.8² + 0.6² = 1, so k = 2 exactly.
    data = run("0.8,0.6", "power")["data"]
    assert data["power_k"] == pytest.approx(2, abs=1e-15)
    assert [o["fair_prob"] for o in data["outcomes"]] == [0.64, 0.36]


def test_shin_two_way_closed_form():
    # For two outcomes Shin equals additive: p = (1 + r1 - r2)/2.
    # Substitute p in r1²/S = (1-z)p² + zp to get z.
    r1, r2 = 0.6, 0.5
    p = (1 + r1 - r2) / 2
    z = (r1**2 / (r1 + r2) - p**2) / (p * (1 - p))
    data = run("0.6,0.5", "shin")["data"]
    assert data["shin_z"] == pytest.approx(z, rel=1e-12)
    assert [o["fair_prob"] for o in data["outcomes"]] == [0.55, 0.45]


def test_equal_three_way_parameters():
    # Each fair probability is 1/3. Substitution gives z=0.1 and k=log(1/3)/log(.4).
    power = run("0.4,0.4,0.4", "power")["data"]
    shin = run("0.4,0.4,0.4", "shin")["data"]
    assert power["power_k"] == pytest.approx(math.log(1 / 3) / math.log(0.4), rel=1e-12)
    assert shin["shin_z"] == pytest.approx(0.1, rel=1e-12)
    for data in (power, shin):
        assert [o["fair_prob"] for o in data["outcomes"]] == [0.333333] * 3


@pytest.mark.parametrize(
    ("method", "expected", "prices"),
    [
        ("multiplicative", [0.95098, 0.04902], [-1940.0, 1940.0]),
        ("additive", [0.96, 0.04], [-2400.0, 2400.0]),
        ("power", [0.966158, 0.033842], [-2854.9, 2854.9]),
        ("shin", [0.96, 0.04], [-2400.0, 2400.0]),
    ],
)
def test_heavy_favourite(method, expected, prices):
    result = run("0.97,0.05", method)
    assert fair(result) == expected
    assert american(result) == prices


@pytest.mark.parametrize(
    ("method", "picked"),
    [
        ("multiplicative", (0.165814, 0.03948, 0.008209)),
        ("power", (0.17679, 0.037708, 0.006951)),
        ("shin", (0.177387, 0.038126, 0.004927)),
    ],
)
def test_twenty_way_book(method, picked):
    result = run(BOOK_20, method, "decimal")
    probs = fair(result)
    assert len(probs) == 20
    assert (probs[0], probs[9], probs[19]) == picked
    assert sum(probs) == pytest.approx(1, abs=1e-5)
    assert result["data"]["overround"] == 1.206171


def test_twenty_way_additive_rejects_longshot():
    # The equal margin share, 0.206171 / 20 = 0.0103, exceeds the 1/101 longshots' 0.0099.
    assert run(BOOK_20, "additive", "decimal")["message"] == "additive method produces a negative fair probability"


@pytest.mark.parametrize(
    ("odds", "fmt", "expected"),
    [
        (
            "-150,+130",
            "american",
            {
                "multiplicative": [0.579832, 0.420168],
                "additive": [0.582609, 0.417391],
                "power": [0.583983, 0.416017],
                "shin": [0.582609, 0.417391],
            },
        ),
        (
            "1.6,2.45",
            "decimal",
            {
                "multiplicative": [0.604938, 0.395062],
                "additive": [0.608418, 0.391582],
                "power": [0.61014, 0.38986],
                "shin": [0.608418, 0.391582],
            },
        ),
        (
            "0.62,0.43",
            "probability",
            {
                "multiplicative": [0.590476, 0.409524],
                "additive": [0.595, 0.405],
                "power": [0.597348, 0.402652],
                "shin": [0.595, 0.405],
            },
        ),
    ],
)
def test_every_odds_format(odds, fmt, expected):
    for method in METHODS:
        result = run(odds, method, fmt)
        assert result["data"]["format"] == fmt
        assert fair(result) == expected[method], method


@pytest.mark.parametrize(("odds", "method"), [("0.8,0.6,1e-155", "power"), ("0.7,0.5,1e-160", "shin")])
def test_unrepresentable_result_is_an_error(odds, method):
    result = run(odds, method)
    assert result == {
        "status": False,
        "data": None,
        "message": f"{method} gives outcome 2 a fair probability too close to 0 or 1 to express as finite odds",
    }
    # Omitting method keeps the default multiplicative response.
    assert betting.devig(odds=odds, format="probability")["status"]


def test_explicit_multiplicative_checks_representability():
    result = run("0.5,0.6,1e-310", "multiplicative")
    assert not result["status"]
    assert "outcome 2" in result["message"]
    # Without method the response stays as on origin/main, non-finite price included.
    legacy = betting.devig(odds="0.5,0.6,1e-310", format="probability")
    assert legacy["status"]
    assert math.isinf(legacy["data"]["outcomes"][2]["fair_american"])


def test_additive_exact_zero():
    # 0.9 + 0.9 + 0.4 - 1 = 1.2 exactly in the parsed floats, so outcome 2 is 0.4 - 0.4 = 0.
    result = run("0.9,0.9,0.4", "additive")
    assert fair(result) == [0.5, 0.5, 0.0]
    # Same price the default method gives a zero probability.
    assert american(result) == [-100.0, -100.0, 0.0]
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("method", ["additive", "power", "shin"])
def test_fair_and_underround(method):
    data = run("0.5,0.3,0.2", method)["data"]
    assert [o["fair_prob"] for o in data["outcomes"]] == [0.5, 0.3, 0.2]
    if method == "power":
        assert data["power_k"] == 1
    if method == "shin":
        assert data["shin_z"] == 0
    assert run("0.4,0.3,0.2", method)["message"] == (
        f"{method} requires an overround or fair book (sum of implied probabilities >= 1)"
    )
    # Short of 1 by less than float rounding of the sum: still an underround.
    assert not run("0.9999999999999999,6e-17", method)["status"]


@pytest.mark.parametrize(
    ("odds", "fmt", "message"),
    [
        ("0,2", "decimal", "Decimal odds must be greater than 1.0"),
        ("-2,2", "decimal", "Decimal odds must be greater than 1.0"),
        ("0,0.5", "probability", "Probability must be between 0 and 1 (exclusive)"),
        ("-0.1,0.5", "probability", "Probability must be between 0 and 1 (exclusive)"),
        ("0,+100", "american", "Invalid American odds: 0."),
        ("inf,2", "decimal", "Odds must be finite numbers"),
        ("nan,0.5", "probability", "Odds must be finite numbers"),
        ("-inf,+100", "american", "Odds must be finite numbers"),
        ("0.5", "probability", "Need at least 2 outcome odds to de-vig"),
        ("+100", "american", "Need at least 2 outcome odds to de-vig"),
    ],
)
def test_invalid_odds(odds, fmt, message):
    for method in METHODS:
        result = run(odds, method, fmt)
        assert not result["status"]
        assert result["message"].startswith(message), method


def test_unknown_method_and_extreme_price():
    assert run("0.6,0.5", "other")["message"] == "Unknown method. Use 'multiplicative', 'additive', 'power', or 'shin'"
    assert not betting.devig(odds="-1e300,+100", method="power")["status"]
    assert run("0.4,0.3,0.2", "multiplicative")["status"]


def test_default_response_is_unchanged():
    result = devig({"params": {"odds": "-110,-110"}})
    assert json.dumps(result) == json.dumps(
        {
            "status": True,
            "data": {
                "outcomes": [
                    {
                        "outcome": 0,
                        "input_odds": -110.0,
                        "implied_prob": 0.52381,
                        "fair_prob": 0.5,
                        "fair_american": -100.0,
                    },
                    {
                        "outcome": 1,
                        "input_odds": -110.0,
                        "implied_prob": 0.52381,
                        "fair_prob": 0.5,
                        "fair_american": -100.0,
                    },
                ],
                "overround": 1.047619,
                "vig_pct": 4.76,
                "format": "american",
            },
            "message": "Vig: 4.76% | Fair probs: 50.0%, 50.0%",
        }
    )
    assert betting.devig(odds="-110,-110") == result
    assert run("0.6,0.5", "SHIN")["data"]["method"] == "shin"


def test_registry_schema_and_mcp():
    from sports_skills.mcp_server import list_commands

    schema = cli._generate_schema("betting")
    tool = next(t for t in schema["tools"] if t["command"] == "devig")
    assert tool["parameters"]["properties"]["method"]["type"] == "string"
    command = next(c for c in list_commands("betting")["data"] if c["command"] == "devig")
    assert command["parameters"]["method"]["type"] == "string"
    assert "method" not in command["required"]
