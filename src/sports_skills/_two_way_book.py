"""The prices to buy at in a two-way market, from its one order book."""

import math

#: The best bid and ask of a book with real interest are at most this far apart.
MAX_BOOK_SPREAD = 0.10


def buy_prices(bid, ask):
    """What a buyer pays for a two-way market's first outcome and for the other one, or None without a price to buy at.

    One book serves both outcomes: buying the second one meets the first one's best bid. A book quoted on
    one side, crossed, or more than ``MAX_BOOK_SPREAD`` wide has no price that means anything.
    """
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (bid, ask)):
        return None
    # Compare in cents, so a spread of exactly the limit is not lost to float error (0.40 - 0.30).
    if not 0 < bid <= ask < 1 or round((ask - bid) * 100, 6) > round(MAX_BOOK_SPREAD * 100, 6):
        return None
    prices = round(ask, 4), round(1 - bid, 4)
    return prices if all(0 < price < 1 for price in prices) else None
