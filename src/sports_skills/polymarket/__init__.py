"""Polymarket sports prediction markets — prices, order books, events, and series.

Uses Gamma API (public, no auth) and CLOB API (public reads) via stdlib only.
Trading operations use the ``py_clob_client_v2`` Python SDK (no CLI binary needed).
"""
from __future__ import annotations

from sports_skills.polymarket._cli import (
    cancel_all_orders as _cli_cancel_all_orders,
)
from sports_skills.polymarket._cli import (
    cancel_order as _cli_cancel_order,
)
from sports_skills.polymarket._cli import (
    configure as configure,
)
from sports_skills.polymarket._cli import (
    create_order as _cli_create_order,
)
from sports_skills.polymarket._cli import (
    get_orders as _cli_get_orders,
)
from sports_skills.polymarket._cli import (
    get_user_trades as _cli_get_user_trades,
)
from sports_skills.polymarket._cli import (
    is_cli_available as is_cli_available,
)
from sports_skills.polymarket._cli import (
    market_order as _cli_market_order,
)
from sports_skills.polymarket._connector import (
    get_esports_events as _get_esports_events,
)
from sports_skills.polymarket._connector import (
    get_event_details as _get_event_details,
)
from sports_skills.polymarket._connector import (
    get_last_trade_price as _get_last_trade_price,
)
from sports_skills.polymarket._connector import (
    get_market_details as _get_market_details,
)
from sports_skills.polymarket._connector import (
    get_market_prices as _get_market_prices,
)
from sports_skills.polymarket._connector import (
    get_order_book as _get_order_book,
)
from sports_skills.polymarket._connector import (
    get_price_history as _get_price_history,
)
from sports_skills.polymarket._connector import (
    get_series as _get_series,
)
from sports_skills.polymarket._connector import (
    get_sports_config as _get_sports_config,
)
from sports_skills.polymarket._connector import (
    get_sports_events as _get_sports_events,
)
from sports_skills.polymarket._connector import (
    get_sports_market_types as _get_sports_market_types,
)
from sports_skills.polymarket._connector import (
    get_sports_markets as _get_sports_markets,
)
from sports_skills.polymarket._connector import (
    get_todays_events as _get_todays_events,
)
from sports_skills.polymarket._connector import (
    resolve_us_market as _resolve_us_market,
)
from sports_skills.polymarket._connector import (
    search_markets as _search_markets,
)


def _req(**kwargs):
    """Build request_data dict from kwargs."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


# ============================================================
# Connector Commands (Gamma/CLOB API — no auth needed)
# ============================================================


def get_sports_markets(
    *,
    limit: int = 50,
    offset: int = 0,
    sports_market_types: str | None = None,
    game_id: str | None = None,
    active: bool = True,
    closed: bool = False,
    order: str = "volume",
    ascending: bool = False,
) -> dict:
    """Get active sports prediction markets with optional filtering.

    Args:
        limit: Max markets to return (default: 50, max: 100).
        offset: Pagination offset (default: 0).
        sports_market_types: Filter by type — 'moneyline', 'spreads', 'totals'.
        game_id: Filter to one game's markets.
        active: Only active markets (default: True).
        closed: Include closed markets (default: False).
        order: Sort field (default: 'volume').
        ascending: Sort ascending (default: False = highest first).
    """
    return _get_sports_markets(
        _req(
            limit=limit,
            offset=offset,
            sports_market_types=sports_market_types,
            game_id=game_id,
            active=active,
            closed=closed,
            order=order,
            ascending=ascending,
        )
    )


def get_sports_events(
    *,
    limit: int = 50,
    offset: int = 0,
    active: bool = True,
    closed: bool = False,
    order: str = "volume",
    ascending: bool = False,
    series_id: str | None = None,
    sport: str | None = None,
) -> dict:
    """Get sports events (each event groups related markets).

    Args:
        limit: Max events to return (default: 50, max: 100).
        offset: Pagination offset (default: 0).
        active: Only active events (default: True).
        closed: Include closed events (default: False).
        order: Sort field (default: 'volume').
        ascending: Sort ascending (default: False = highest first).
        series_id: Filter to one series/league (from get_sports_config()).
        sport: Sport code (e.g. 'nba', 'ucl') resolved to its league series;
            unknown codes fail. No date filtering — future fixtures are kept.
    """
    return _get_sports_events(
        _req(
            limit=limit,
            offset=offset,
            active=active,
            closed=closed,
            order=order,
            ascending=ascending,
            series_id=series_id,
            sport=sport,
        )
    )


def get_series(*, limit: int = 100, offset: int = 0) -> dict:
    """Get all series (leagues, recurring event groups).

    Args:
        limit: Max series to return (default: 100).
        offset: Pagination offset (default: 0).
    """
    return _get_series(_req(limit=limit, offset=offset))


def get_market_details(
    *, market_id: str | None = None, slug: str | None = None
) -> dict:
    """Get detailed information for a specific market.

    Args:
        market_id: Numeric market ID. Provide this or slug.
        slug: Market slug (URL identifier). Provide this or market_id.
    """
    return _get_market_details(_req(market_id=market_id, slug=slug))


def get_event_details(*, event_id: str | None = None, slug: str | None = None) -> dict:
    """Get detailed information for a specific event (includes nested markets).

    Args:
        event_id: Numeric event ID. Provide this or slug.
        slug: Event slug (e.g. "mlb-nym-sd-2026-06-06"). Provide this or event_id.
    """
    return _get_event_details(_req(event_id=event_id, slug=slug))


def get_market_prices(
    *, token_id: str | None = None, token_ids: list[str] | None = None
) -> dict:
    """Get current prices for one or more markets from the CLOB API.

    Args:
        token_id: Single CLOB token ID (the long numeric outcome identifier).
        token_ids: Multiple CLOB token IDs for a batch lookup (max 20).
    """
    return _get_market_prices(_req(token_id=token_id, token_ids=token_ids))


def get_order_book(*, token_id: str) -> dict:
    """Get the full order book for a market.

    Args:
        token_id: CLOB token ID (the long numeric outcome identifier).
    """
    return _get_order_book(_req(token_id=token_id))


def get_sports_market_types() -> dict:
    """Get all valid sports market types (moneyline, spreads, totals, props, etc.)."""
    return _get_sports_market_types(_req())


def get_sports_config() -> dict:
    """Get available sports and their series IDs for filtering.

    Returns sport codes you can use with search_markets(sport=...) and
    get_todays_events(sport=...). Examples: 'nba', 'epl', 'nfl', 'nhl',
    'mlb', 'bun', 'fl1', 'ucl', 'mls', 'atp', 'wta'.
    """
    return _get_sports_config(_req())


def get_todays_events(
    *,
    sport: str,
    limit: int = 30,
    offset: int = 0,
    date: str | None = None,
    timezone: str = "UTC",
    sports_market_types: str | None = None,
    compact: bool = False,
) -> dict:
    """Get one sport's games kicking off on a calendar date (default: today, UTC).

    Reads one provider page and filters it by game kickoff (never the listing
    date). Check ``complete``/``truncated``/``next_offset``/``unknown_start``
    and ``unknown_market_state`` before treating an empty result as "no games". Closed, inactive and
    not-accepting markets are dropped; unknown order flags stay None. Outcome
    prices are indicative — use get_order_book for executable bid/ask.
    For upcoming fixtures on any date use get_sports_events(sport=...).

    Args:
        sport: Sport code — e.g. 'nba', 'epl', 'nfl', 'nhl', 'mlb',
            'bun', 'fl1', 'ucl', 'mls', 'atp', 'wta', 'lal'.
        limit: Provider page size (default: 30, max: 100).
        offset: Events to skip, to page past a full result (default: 0).
        date: Calendar date YYYY-MM-DD (default: today in ``timezone``).
        timezone: IANA zone for ``date`` (default: 'UTC').
        sports_market_types: Keep only this market type (e.g. 'moneyline').
        compact: Summary fields only, no descriptions (default: False).
    """
    return _get_todays_events(
        _req(
            sport=sport,
            limit=limit,
            offset=offset,
            date=date,
            timezone=timezone,
            sports_market_types=sports_market_types,
            compact=compact,
        )
    )


def search_markets(
    *,
    query: str | None = None,
    sport: str | None = None,
    sports_market_types: str | None = None,
    tag_id: int | None = None,
    limit: int = 20,
    lists_only: bool = False,
) -> dict:
    """Find sports markets, games and futures, by keyword, sport, or market type.

    Args:
        query: Keyword to match (e.g. 'Lakers', 'Leeds', 'Super Bowl').
        sport: Sport code to filter by league (e.g. 'nba', 'epl', 'nfl').
            Use get_sports_config() to see all available codes.
        sports_market_types: Filter by type ('moneyline', 'spreads', 'totals').
        tag_id: Tag ID (default: 1 = Sports).
        limit: Max results (default: 20, max: 100).
        lists_only: Never ask Polymarket's own search, which finds a future the lists do not name.
    """
    return _search_markets(
        _req(
            query=query,
            sport=sport,
            sports_market_types=sports_market_types,
            tag_id=tag_id,
            limit=limit,
            lists_only=lists_only,
        )
    )


def get_price_history(
    *,
    token_id: str,
    interval: str = "max",
    fidelity: int = 120,
    start_time: int | None = None,
    end_time: int | None = None,
    as_of: int | None = None,
) -> dict:
    """Get historical price data for a market over time.

    Args:
        token_id: CLOB token ID (the long numeric outcome identifier).
        interval: Time range — "1d", "1w", "1m", or "max" (default: "max").
            Ignored when start_time, end_time or as_of is given.
        fidelity: Resolution of data points in minutes (default: 120). "max" has
            12-hour points at the finest, and an old window may have only coarser ones.
        start_time: Optional window start, Unix seconds.
        end_time: Optional window end, Unix seconds, at most 15 days after the start.
        as_of: Optional Unix seconds: only the last price at or before that time.
    """
    return _get_price_history(
        _req(
            token_id=token_id,
            interval=interval,
            fidelity=fidelity,
            start_time=start_time,
            end_time=end_time,
            as_of=as_of,
        )
    )


def get_last_trade_price(*, token_id: str) -> dict:
    """Get the most recent trade price for a market.

    Args:
        token_id: CLOB token ID (the long numeric outcome identifier).
    """
    return _get_last_trade_price(_req(token_id=token_id))


def get_esports_events(
    *, query: str | None = None, limit: int = 30, closed: bool = False
) -> dict:
    """Esports prediction markets on Polymarket (CS2, LoL, Dota2, Valorant). Implied probabilities via outcome prices.

    Args:
        query: Optional keyword filter matched against event title/slug (e.g. 'LoL', 'CS2', a team name).
        limit: Max events (default: 30, max: 100).
        closed: Include closed/resolved events (default: False).
    """
    return _get_esports_events(_req(query=query, limit=limit, closed=closed))


def resolve_us_market(
    *,
    event_slug: str | None = None,
    event_id: str | None = None,
    market_slug: str | None = None,
    live_prices: bool = False,
) -> dict:
    """Find the Polymarket US event matching a global Polymarket event.

    Returns ``matched``, ``match_method`` ('game_id' or 'slug'), ``reason``,
    the ``global_event`` and, when matched, the ``us_event`` with its
    polymarket.us URL and moneyline markets. Only confirmed matches (same
    game ID, or same slug with agreeing game ID and kickoff) are returned;
    ``matched: false`` means no confirmed US contract, not proof none exists.
    Slugs differ between venues, so never build a US link by swapping hosts.

    Each moneyline market has ``sides`` (long and short) with ``bid``,
    ``ask`` and ``mid`` (= ``implied_probability``). A US market is one
    order book quoted on the long side; the short side is its mirror.
    ``price_source`` is 'catalog' (cached listing quote) or 'live_bbo'.

    Args:
        event_slug: Global event slug (e.g. 'nba-lal-nop-2026-12-02').
        event_id: Global event ID (alternative to event_slug).
        market_slug: Global market slug; its parent event is resolved.
        live_prices: Read the live best bid/offer for each moneyline market
            (adds last trade, sizes and open interest).
    """
    return _resolve_us_market(
        _req(event_slug=event_slug, event_id=event_id, market_slug=market_slug, live_prices=live_prices)
    )


# ============================================================
# Trading Commands (requires py_clob_client_v2 + wallet)
# ============================================================


def create_order(
    *,
    token_id: str,
    side: str,
    price: str,
    size: str,
    order_type: str = "GTC",
) -> dict:
    """Place a limit order. Auth required: configure wallet credentials outside the agent transcript before use.

    Args:
        token_id: Market token ID.
        side: Order side — "buy" or "sell".
        price: Limit price (0.01–0.99).
        size: Number of shares.
        order_type: Order type — "GTC" (default), "FOK", or "GTD".
    """
    return _cli_create_order(
        token_id=token_id, side=side, price=price, size=size, order_type=order_type
    )


def market_order(*, token_id: str, side: str, amount: str) -> dict:
    """Place a market order. Auth required: configure wallet credentials outside the agent transcript before use.

    Args:
        token_id: Market token ID.
        side: Order side — "buy" or "sell".
        amount: USDC amount to spend.
    """
    return _cli_market_order(token_id=token_id, side=side, amount=amount)


def cancel_order(*, order_id: str) -> dict:
    """Cancel a specific order. Auth required: configure wallet credentials outside the agent transcript before use.

    Args:
        order_id: ID of the order to cancel (from create_order/get_orders).
    """
    return _cli_cancel_order(order_id=order_id)


def cancel_all_orders() -> dict:
    """Cancel all open orders. Auth required: configure wallet credentials outside the agent transcript before use."""
    return _cli_cancel_all_orders()


def get_orders(*, market: str | None = None) -> dict:
    """View open orders. Auth required: configure wallet credentials outside the agent transcript before use.

    Args:
        market: Optional condition ID to filter orders to one market.
    """
    return _cli_get_orders(market=market)


def get_user_trades() -> dict:
    """View your recent trades. Auth required: configure wallet credentials outside the agent transcript before use."""
    return _cli_get_user_trades()
