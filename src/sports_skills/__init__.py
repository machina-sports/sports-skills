"""sports-skills: Lightweight Python SDK for sports data."""

import importlib

__version__ = "0.45.10"

__all__ = [
    "football",
    "f1",
    "polymarket",
    "kalshi",
    "betting",
    "markets",
    "metadata",
    "images",
    "news",
    "nfl",
    "nba",
    "gleague",
    "wnba",
    "nhl",
    "mlb",
    "tennis",
    "cfb",
    "cbb",
    "golf",
    "volleyball",
]


def __getattr__(name):
    """Import a sport module on first use (PEP 562).

    Each CLI call starts a new process and needs one module, so importing all
    of them up front (F1 pulls in fastf1 and pandas) made every call slower.
    """
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    try:
        module = importlib.import_module(f"{__name__}.{name}")
    except ImportError:
        # F1 is optional: it needs fastf1 + pandas.
        if name != "f1":
            raise
        module = None
    globals()[name] = module
    return module


def __dir__():
    return sorted(list(globals()) + __all__)
