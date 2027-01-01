"""Markets orchestration — connects ESPN schedules with Kalshi & Polymarket.

Bridges live sports schedules with prediction markets for unified dashboards,
odds comparison, entity search, and bet evaluation. Reuses betting module for
odds conversion and arbitrage detection.

No extra dependencies — uses existing sport modules and prediction market modules.
"""

from __future__ import annotations

from sports_skills.markets._connector import (
    compare_market_url as _compare_market_url,
)
from sports_skills.markets._connector import (
    compare_odds as _compare_odds,
)
from sports_skills.markets._connector import (
    evaluate_market as _evaluate_market,
)
from sports_skills.markets._connector import (
    explain_price_move as _explain_price_move,
)
from sports_skills.markets._connector import (
    get_game_lines as _get_game_lines,
)
from sports_skills.markets._connector import (
    get_game_preview as _get_game_preview,
)
from sports_skills.markets._connector import (
    get_live_tick as _get_live_tick,
)
from sports_skills.markets._connector import (
    get_market_price as _get_market_price,
)
from sports_skills.markets._connector import (
    get_mock_tick as _get_mock_tick,
)
from sports_skills.markets._connector import (
    get_player_props as _get_player_props,
)
from sports_skills.markets._connector import (
    get_plays_near_timestamp as _get_plays_near_timestamp,
)
from sports_skills.markets._connector import (
    get_price_history as _get_price_history,
)
from sports_skills.markets._connector import (
    get_season_odds as _get_season_odds,
)
from sports_skills.markets._connector import (
    get_sport_markets as _get_sport_markets,
)
from sports_skills.markets._connector import (
    get_sport_schedule as _get_sport_schedule,
)
from sports_skills.markets._connector import (
    get_todays_markets as _get_todays_markets,
)
from sports_skills.markets._connector import (
    get_upsets as _get_upsets,
)
from sports_skills.markets._connector import (
    match_markets as _match_markets,
)
from sports_skills.markets._connector import (
    normalize_price as _normalize_price,
)
from sports_skills.markets._connector import (
    resolve_game_market as _resolve_game_market,
)
from sports_skills.markets._connector import (
    scan_arbitrage as _scan_arbitrage,
)
from sports_skills.markets._connector import (
    scan_ev as _scan_ev,
)
from sports_skills.markets._connector import (
    search_entity as _search_entity,
)
from sports_skills.markets._connector import (
    smart_money as _smart_money,
)


def _req(**kwargs):
    """Build request_data dict from kwargs."""
    return {"params": {k: v for k, v in kwargs.items() if v is not None}}


def get_todays_markets(*, sport: str | None = None, date: str | None = None, view: str | None = None) -> dict:
    """Today's games with prediction-market listings; view="board" ranks the slate by Kalshi odds, closest first.

    Searches Kalshi, Polymarket, ProphetX, Novig and Gemini per game (view="full").
    Gemini discovery covers nba, wnba, nfl, cfb, mlb and nhl; other scoreboard sports skip it.

    ``moneyline_board`` ranks the slate from one call: each game with one validated
    Kalshi full-game winner market per side, with both implied probabilities and their
    ``gap``, closest game first and biggest favorite last. Use it for "closest odds",
    "biggest favorite" or "which games are toss-ups" instead of compare_odds per game,
    with ``view="board"``: it searches only Kalshi and returns a short summary per game
    (a few KB instead of hundreds).

    Both views require an upcoming or live game and one active whole-cent bid
    (1 to 99 cents) per side. A repeated usable bid, conflicting status, missing
    side or ambiguous matchup excludes the game from the ranking. A placeholder
    bid at 0 or 100 cents does not replace a usable bid. The full view retains
    discovery listings with their own statuses. When a schedule is incomplete,
    ``incomplete_sports`` lists the affected sports excluded from the ranking.

    Args:
        sport: Sport key (nba, nfl, mlb, nhl, wnba, cfb, cbb). Omit, or "all", for all sports.
        date: Date in YYYY-MM-DD format. Defaults to today.
        view: "board" for slate-wide questions (closest odds, biggest favorite, toss-ups),
            Kalshi only, a short summary per game and moneyline_board ranked by the gap
            between the two sides' win probabilities, a few KB. "full" (default) adds every
            venue's listings per game, often hundreds of KB.
    """
    return _get_todays_markets(_req(sport=sport, date=date, view=view))


def search_entity(*, query: str, sport: str | None = None) -> dict:
    """Search Kalshi, Polymarket, ProphetX, Novig and Gemini for a team, player, or event name.

    A Polymarket row's ``price_kind`` is "book_ask" when its prices are what a buyer pays. With
    "outcome_price" they are the listing's own: its book is one-sided or too wide to give a price to buy at.
    Gemini discovery accepts no sport or nba, wnba, nfl, cfb, mlb, nhl, epl,
    laliga, mls, ligamx, ufc, f1 or golf; other sports skip it.

    Args:
        query: Search query (e.g. "Lakers", "Patrick Mahomes", "Super Bowl").
        sport: Optional sport key or league name ("nba", "la-liga", "soccer") to scope the search.
    """
    return _search_entity(_req(query=query, sport=sport))


def get_game_lines(
    *, sport: str, query: str | None = None, line: str | None = None, date: str | None = None
) -> dict:
    """Over/unders and spreads with prices: "good over bets", "Lakers spread", "favored by how much?", "will they cover?".

    Without ``query`` each game gives its total and its spread nearest an even price. With a
    team's name it gives that game's other lines too, except the ones priced below 10 or above 90 cents,
    and ``main_line`` says which one shown is nearest an even price, with no line named when none has both
    prices quoted and adding up to 120 cents or less.

    Args:
        sport: "nba", "wnba", "nfl", "nhl", "mlb", "cbb", "cfb", "epl", "ucl", "laliga",
            "bundesliga", "seriea", "ligue1" or "mls".
        query: Optional team name (e.g. "Lakers"). For nba, wnba, nfl, nhl and mlb a code or a nickname
            ("LAL", "Dubs", "MIN vs GSW") gets the lines the full name does, once the team's schedule names the game.
            For cfb and cbb, "Arizona State" is read as Kalshi's "Arizona St.", a side of the game
            ("Arizona State vs Washington" is that game's two schools), and "Arizona" gives Arizona's
            games, not Arizona St.'s. A mascot is fine too ("Washington Huskies"), and so is a bowl's
            name in cfb ("New Orleans Bowl").
        line: Optional, "total" (over/under) or "spread". Both when omitted.
        date: Optional US Eastern game date in YYYY-MM-DD. Omit for every game with open lines.

    Returns ``kalshi``: one entry per game and line, whose ``markets`` hold ``title``
    ("Full Game: Over 228.5 points scored", "Denver wins by over 1.5 points") and ``yes_price``
    in cents, what a buyer pays and about the market's chance in percent. ``no_price`` is
    None when nobody sells NO, and a line nobody sells YES on is left out. ``dates_listed``
    has the game dates with open lines; Kalshi opens them a few days ahead at most.

    When a professional US team named has no open line, ``last_game`` and ``next_game`` say why: the game is over,
    with its score, or is still to come, with its winner prices in ``kalshi_moneyline``. On a day without a game the
    lines are those of the team's next one, and the message says so; a day after the last game listed is not said
    to have no game, since a season's page can leave out its playoffs. A past day without a game, one whose following
    game is over too, gets no line: ``last_game`` and ``next_game`` are then the finished games either side of it,
    with their scores. With two teams named, a game counts only when its other side, never the first team itself,
    goes by the second name, read as the team lookups read it ("UTA" is Utah, "LA" either Los Angeles team).
    """
    return _get_game_lines(_req(sport=sport, query=query, line=line, date=date))


def get_upsets(
    *, sport: str | None = None, date: str | None = None, limit: int | None = None, days: int | None = None
) -> dict:
    """Biggest upsets of a day ("last night's upsets"), or of a week for one sport with days=7 ("NFL upsets this week"): finished games won by the underdog, by its last Kalshi trade before the start.

    Covers the NBA, NFL, NHL, MLB, WNBA and college football and basketball in one call. Each game is
    priced only from its own settled Kalshi listing, at the winner's last trade in a Kalshi candle
    lying wholly within the 24 hours before ESPN's scheduled start (by the minute from the whole hour
    at or before start - 1 h, by the hour before that); each upset gives that price exactly
    (winner_price), in percent (winner_chance_before) and the end of its candle (price_time). A
    neutral-site game (ESPN's neutralSite true) listed with its teams the other way round is still
    its own listing when the two teams have no other game and no listing in ESPN's order exists. A
    finished game without a provable
    listing or a recent trade is named in without_a_price with the reason; a tie is a finished game
    with no upset. A league whose schedule, listings or price history could not be read whole is
    named in incomplete.

    Args:
        sport: "nba", "nfl", "nhl", "mlb", "wnba", "cfb" or "cbb". Omit, or "all", for all of them.
        date: YYYY-MM-DD, the day the games were played in US Eastern time. Omitted, None or ""
            is yesterday; anything else is refused.
        limit: How many upsets to show, biggest first (default 10); total_upsets counts them all.
        days: 1 (default) to 7: that many days ending on ``date``, in one ranking. More than one
            needs a ``sport``. from_date is the first day; a day that could not be read is named
            in incomplete with its date.
    """
    return _get_upsets(_req(sport=sport, date=date, limit=limit, days=days))


def get_season_odds(*, sport: str, market: str | None = None) -> dict:
    """Who is favored to be champion, win a conference, MVP, rookie of the year or Heisman: Kalshi's prices, favorite first. For Polymarket's, use polymarket search_markets.

    One read of the season's own market. ``search_entity`` and ``get_sport_markets`` search every
    listing instead and are much slower for these questions.

    Args:
        sport: "nba", "nfl", "nhl", "mlb", "wnba", "cfb", "cbb", "epl", "ucl", "laliga", "bundesliga",
            "seriea", "ligue1", "mls" or "f1".
        market: "champion" (default); for nba also "east", "west", "mvp", "rookie", "defensive_player",
            "sixth_man", "most_improved" or "coach"; for nfl "afc", "nfc", "mvp", "offensive_player",
            "defensive_player", "offensive_rookie", "defensive_rookie" or "coach"; for nhl "east", "west",
            "mvp", "rookie", "goalie", "defenseman", "top_goal_scorer", "top_points" or "coach"; "mvp" for
            wnba, "heisman" for cfb and "constructors" for f1. A word only for another sport ("Super Bowl"
            with nba) or not a string is an error that lists the sport's own.

    Returns ``kalshi``: one entry per open season (``season``, e.g. "2026-27 season"), each with
    ``names_listed``, ``names_bid`` and up to 10 ``markets``, favorite first: ``name`` (the
    runner), ``yes_price`` and ``no_price`` (what a buyer pays in cents, exact to a tenth near 0 and 100,
    null for a side nobody sells) and ``yes_ask``. A name bid on YES only (nobody sells its YES)
    is listed after every priced name, highest YES bid first; one with only YES for sale is
    ranked at its YES price, as it has no middle. A season with no bid lists its names by ask and
    says "listed, no bids now".
    A listing not read whole is an error: no favourite is given from part of it. So is a row
    that could not be read: it is named in ``warnings``, the rows read are still listed, and
    ``complete`` is False. Kalshi's pages are cached for 60 s, so a page with an unreadable row
    can give the same warning for up to 60 s; an answer with a warning is never cached.
    """
    return _get_season_odds(_req(sport=sport, market=market))


def get_player_props(
    *, sport: str, query: str | None = None, stat: str | None = None, date: str | None = None
) -> dict:
    """Player lines with prices for a night's NBA or NFL games: points, rebounds, assists, threes, touchdowns, yards.

    Use it for "any player props tonight?", "Curry's line for threes" or "will he score 30?".
    Without ``query`` each game gives its top players' line nearest an even price; with a
    player's name it gives every line of that player.

    Args:
        sport: "nba" or "nfl".
        query: Optional player or team name (e.g. "Stephen Curry", "Warriors").
        stat: Optional. nba: points, rebounds, assists, threes, points_rebounds_assists.
            nfl: touchdowns, passing_yards, passing_touchdowns, rushing_yards, receiving_yards, receptions.
        date: Optional US Eastern game date in YYYY-MM-DD. Omit for every game with open lines.

    Returns ``kalshi``: one entry per game and stat, whose ``markets`` hold ``title``
    ("Stephen Curry: 4+ threes") and ``yes_price`` in cents, what a buyer pays and about
    the market's chance in percent.
    ``dates_listed`` has the game dates with open lines; Kalshi opens them a few days ahead at most.
    """
    return _get_player_props(_req(sport=sport, query=query, stat=stat, date=date))


def compare_odds(*, sport: str, event_id: str) -> dict:
    """List ESPN odds and prediction market reference prices side by side.

    Searches Kalshi, Polymarket (plus its confirmed Polymarket US market), ProphetX,
    Novig and (NBA only) Gemini. ``side_prices``
    lists admitted full-game moneyline quotes. ``lowest_reference`` and
    ``arbitrage_check`` are null; ``ranking_status`` and ``ranking_reason`` explain why.
    Raw ``*_markets`` lists are discovery only."

    Args:
        sport: Sport key (nba, nfl, etc.).
        event_id: ESPN event ID (from get_scoreboard or get_sport_schedule).
    """
    return _compare_odds(_req(sport=sport, event_id=event_id))


def compare_market_url(*, url: str) -> dict:
    """Paste a Polymarket, Polymarket US or Kalshi game link, get compare_odds for that same game.

    The link is never fetched. Its validated slug/ticker is resolved through
    the venue API to ONE open full-game moneyline, matched to ONE ESPN game by
    teams and date, then compared via compare_odds (Kalshi, Polymarket,
    Polymarket US, ProphetX, Novig and NBA-only Gemini). ``source_market`` carries the resolved source and
    ``in_downstream_search``. Same-game moneyline only, no settlement equivalence.

    UEFA Champions League links (polymarket.com/sports/ucl/<slug>,
    /event/ucl-<slug>, Kalshi KXUCLGAME) return a three-way comparison instead:
    ``side_prices`` for home, draw and away from both venues' regulation-time
    (90' + stoppage) contracts, ``market_type="three_way_moneyline"``,
    reference prices only and no arbitrage check.

    Args:
        url: https://polymarket.com/event/<slug>[/<market-slug>], https://polymarket.com/sports/ucl/<slug>, https://polymarket.us/event/<slug> or https://kalshi.com/markets/<series>/<slug>/<event-ticker>.
    """
    return _compare_market_url(_req(url=url))


def get_sport_markets(*, sport: str, status: str | None = None, limit: int | None = None) -> dict:
    """Sports-filtered market listing on both Kalshi and Polymarket.

    Args:
        sport: Sport key (nba, nfl, etc.).
        status: Market status filter (default: "open").
        limit: Max results per platform (default: 20).
    """
    return _get_sport_markets(_req(sport=sport, status=status, limit=limit))


def get_sport_schedule(
    *,
    sport: str | None = None,
    date: str | None = None,
    view: str | None = None,
    after: str | None = None,
    timezone: str | None = None,
) -> dict:
    """A day's games in one or all sports; view="board" is the short list for "what's on tonight?" or "what to watch?".

    Args:
        sport: Sport key. Omit, or "all", for all sports.
        date: Date in YYYY-MM-DD format: ESPN's schedule for that day, which follows the US Eastern
            date. Defaults to today; on the board, until 05:00 Eastern that is the day before, whose
            late games are still being played.
        view: "board" gives one short line per game by league, with records, ranks, TV channels and
            scores of games being played or finished, as sent: a score ESPN left out reads "no score
            sent", with a warning, never 0. Soccer is on the board only with no sport or
            "all", and only from the competitions the football module covers, not every match ESPN
            lists. Across all sports, a big college day lists only the games with a ranked team or an
            event name and counts the others in ``not_listed``, by status in ``not_listed_status``
            ("closed" is finished), with their start times in ``not_listed_are``; ask for that sport
            to see them all. ``counts_cover`` says which day and games
            the counts cover, names any league not read in full, and says when the soccer games come
            from openfootball because none was read from ESPN.
            "full" (default) gives every field and the odds, without soccer.
        after: With "board", keep only games that start at or after this HH:MM in ``timezone``
            (16:00 for tonight), plus those being played and those without a start time.
        timezone: With "board", the IANA zone for ``after`` and the start times, such as
            America/Los_Angeles. Defaults to US Eastern. It does not change which ESPN day is read.
    """
    return _get_sport_schedule(_req(sport=sport, date=date, view=view, after=after, timezone=timezone))


def match_markets(*, sport: str, date: str | None = None) -> dict:
    """Pair Kalshi and Polymarket games and find their other venue listings.

    Single-game markets encode {date, away, home} deterministically in
    Kalshi event tickers and Polymarket slugs; games are joined on
    date + team codes, with fuzzy title matching as a fallback. Each
    match carries Kalshi market tickers, Polymarket token IDs and optional
    Novig, ProphetX and Gemini event references. These identify listings
    only. Use compare_odds for prices.

    Args:
        sport: League code available on both venues (mlb, nfl, nba, nhl,
            epl, worldcup, ...).
        date: Optional YYYY-MM-DD filter. Omit for all upcoming games.
    """
    return _match_markets(_req(sport=sport, date=date))


def get_market_price(
    *,
    venue: str,
    ticker: str | None = None,
    token_id: str | None = None,
    at_time: int | str | None = None,
) -> dict:
    """Current or point-in-time price for a market on either venue.

    Returns both sides as 0-1 probabilities in one shape regardless
    of venue.

    Args:
        venue: 'kalshi' or 'polymarket'.
        ticker: Kalshi market ticker (required for kalshi).
        token_id: Polymarket CLOB token ID (required for polymarket).
        at_time: Unix timestamp or ISO 8601 datetime for a historical
            price. Omit for the live price.
    """
    return _get_market_price(_req(venue=venue, ticker=ticker, token_id=token_id, at_time=at_time))


def get_price_history(
    *,
    venue: str,
    ticker: str | None = None,
    token_id: str | None = None,
    interval: str | None = None,
    start_time: int | str | None = None,
    end_time: int | str | None = None,
) -> dict:
    """Price history for a market on either venue, in one shape.

    Points are {timestamp, price} with price as the 0-1 yes probability.

    Args:
        venue: 'kalshi' or 'polymarket'.
        ticker: Kalshi market ticker (required for kalshi).
        token_id: Polymarket CLOB token ID (required for polymarket).
        interval: '1m', '1h', or '1d' (default: '1d').
        start_time: Unix timestamp or ISO 8601 (defaults by interval).
        end_time: Unix timestamp or ISO 8601 (default: now).
    """
    return _get_price_history(
        _req(
            venue=venue,
            ticker=ticker,
            token_id=token_id,
            interval=interval,
            start_time=start_time,
            end_time=end_time,
        )
    )


def get_game_preview(*, sport: str, query: str, date: str | None = None) -> dict:
    """Everything a preview of one upcoming game needs, in one call.

    Both teams' records, season averages, last games, season leaders and injuries, their
    earlier meetings this season, and its markets: the winner on Polymarket and Kalshi, the
    main spread and total. Use it alone for "preview Lakers vs Suns" or "who wins tonight?".

    Args:
        sport: Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        query: One team, or both when they are known ("Timberwolves at Warriors").
        date: YYYY-MM-DD, for a game that is not on the current slate.
    """
    return _get_game_preview(_req(sport=sport, query=query, date=date))


def explain_price_move(
    *,
    sport: str,
    query: str,
    venue: str | None = None,
    since: int | str | None = None,
    date: str | None = None,
) -> dict:
    """Why a team's chance to win moved: each swing of its price, with the plays during it.

    One call for "why did the Chiefs drop?": it finds the team's game and winner market,
    reads the price minute by minute and the play-by-play, and lines them up.

    Args:
        sport: Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        query: The team whose price moved.
        venue: 'polymarket' (default) or 'kalshi'.
        since: Unix timestamp or ISO 8601 where the move began (default: the start of
            the game, or a day ago before it).
        date: YYYY-MM-DD, for a game that is not on the current slate.
    """
    return _explain_price_move(_req(sport=sport, query=query, venue=venue, since=since, date=date))


def get_mock_tick(*, mock_file_path: str, interval_seconds: int = 5) -> dict:
    """Deterministic timeline slice from a static mock game file.

    Returns the current tick chosen by system clock —
    ``(epoch // interval_seconds) % total_ticks`` — so a poller advances
    through the timeline as real time passes, with no state files. The
    returned ``data`` carries game_id, teams, timestamp, game_clock,
    play_by_play, and polymarket_home_price_cents for the current tick.

    Args:
        mock_file_path: Path to the mock game JSON (with a ``timeline`` array).
        interval_seconds: Seconds each tick is held (default: 5).
    """
    return _get_mock_tick(_req(mock_file_path=mock_file_path, interval_seconds=interval_seconds))


def get_plays_near_timestamp(
    *,
    sport: str,
    timestamp: str,
    game_id: str | None = None,
    window_seconds: int = 120,
    mock_file_path: str | None = None,
) -> dict:
    """Plays in the window ``[timestamp - window_seconds, timestamp]``.

    Parses each play's UTC ``wallclock`` and returns those landing in the
    window ending at ``timestamp`` — used to find the play(s) behind a market
    move detected at ``timestamp``. Passing ``mock_file_path`` reads the plays
    embedded in a mock game file (no network); otherwise ``game_id`` selects a
    live fetch of the raw ESPN summary.

    Args:
        sport: Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        timestamp: ISO 8601 UTC instant, e.g. '2026-06-30T18:07:00Z'.
        game_id: ESPN event ID (required unless mock_file_path is given).
        window_seconds: Look-back window before timestamp (default: 120).
        mock_file_path: Optional mock game JSON; selects the mock branch.
    """
    return _get_plays_near_timestamp(
        _req(
            sport=sport,
            game_id=game_id,
            timestamp=timestamp,
            window_seconds=window_seconds,
            mock_file_path=mock_file_path,
        )
    )


def get_live_tick(*, sport: str, event_id: str) -> dict:
    """Live market tick for an in-progress game — Kalshi home price + ESPN frame.

    Returns the same top-level shape as ``get_mock_tick`` (game_id, teams,
    timestamp, game_clock, plus the price) sourced from real data: teams and
    game clock from the ESPN summary, and the home win-probability from Kalshi.
    The price is under the source-neutral key ``home_price_cents`` (with
    ``price_source`` and ``kalshi_ticker``); ``game_id`` is the ESPN event id.

    Args:
        sport: Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        event_id: ESPN event ID.
    """
    return _get_live_tick(_req(sport=sport, event_id=event_id))


def resolve_game_market(*, sport: str, event_id: str, status: str = "any") -> dict:
    """Resolve one ESPN game to its Kalshi game-winner market (home side).

    Returns the home market's ticker plus the teams and game frame — the
    replay runner uses this to pull candlesticks for a finished game, and the
    live tick uses the same resolution for open markets.

    Args:
        sport: Sport key (nfl, nba, mlb, nhl, wnba, cfb, cbb).
        event_id: ESPN event ID.
        status: 'open', 'settled', 'closed', or 'any' (default) — 'any'
            tries open → settled → closed until one resolves.
    """
    return _resolve_game_market(_req(sport=sport, event_id=event_id, status=status))


def normalize_price(*, price: float, source: str) -> dict:
    """Convert any source format to common {implied_prob, american, decimal}.

    Args:
        price: The price/odds value to normalize.
        source: Source platform — "polymarket", "novig", "gemini", "kalshi", "espn", or "prophetx".
    """
    return _normalize_price(_req(price=price, source=source))


def evaluate_market(
    *,
    sport: str,
    event_id: str,
    token_id: str | None = None,
    kalshi_ticker: str | None = None,
    outcome: int | None = None,
    fee_per_contract: float | None = None,
) -> dict:
    """ESPN odds + an executable market ask → devig, fee-aware edge, Kelly.

    Prices the side you name at the order book's ask plus your fee, on a
    market verified to be this game's full-game winner market. A wrong-team
    ticker, a derivative market or an empty book is refused, not swapped for
    another bet.

    Args:
        sport: Sport key (nba, nfl, etc.).
        event_id: ESPN event ID.
        token_id: Polymarket CLOB token ID for the chosen side (optional).
        kalshi_ticker: Kalshi market ticker for the chosen side (optional).
        outcome: Which outcome to evaluate (0=home, 1=away, default: 0).
        fee_per_contract: Taker fee in dollars per $1 contract. Required for
            net edge and Kelly; without it the ask is still reported but the
            net numbers are refused rather than assumed to be zero.
    """
    return _evaluate_market(
        _req(
            sport=sport,
            event_id=event_id,
            token_id=token_id,
            kalshi_ticker=kalshi_ticker,
            outcome=outcome,
            fee_per_contract=fee_per_contract,
        )
    )


def scan_ev(
    *,
    sport: str,
    date: str | None = None,
    query: str | None = None,
    fee_per_contract: float | None = None,
    min_edge: float | None = None,
) -> dict:
    """Value scan of game winners, not totals or spreads: Kalshi/Polymarket asks below ESPN's de-vigged probability.

    Only pregame games with an ESPN moneyline, and only contracts verified to be
    that game's full-game winner market (as evaluate_market checks). Lists the
    sides whose edge (fair probability minus ask, minus fee when given) is
    positive; when there are none, ``closest`` names up to three sides nearest
    to a fair price. Informational only, not betting advice.

    Args:
        sport: Sport key (nba, nfl, mlb, nhl, wnba, cfb, cbb), or "all" for
            every sport in one scan.
        date: Date in YYYY-MM-DD format. Defaults to today (the NFL: this week).
        query: Team name, to check one team's price: only its game is scanned,
            and ``closest`` holds both sides of it at their best price.
        fee_per_contract: Verified taker fee in dollars per $1 contract. Without
            it each venue's published taker fee is used (a venue whose fee
            cannot be verified is left out with a warning).
        min_edge: Smallest edge listed, as a probability after fees. Default
            0.01 (one percentage point).
    """
    return _scan_ev(_req(sport=sport, date=date, query=query, fee_per_contract=fee_per_contract, min_edge=min_edge))


def scan_arbitrage(*, sport: str, date: str | None = None, fee_per_contract: float | None = None) -> dict:
    """Slate scan: games whose cheapest home ask + cheapest away ask cost under $1.

    Uses executable asks on identity-checked full-game winner contracts (Kalshi,
    Polymarket). Every row carries settlement_check: the venues' settlement
    equivalence is not verified, so both legs can lose. Informational only.

    Args:
        sport: Sport key (nba, nfl, mlb, nhl, wnba, cfb, cbb).
        date: Date in YYYY-MM-DD format. Defaults to today.
        fee_per_contract: Verified taker fee per $1 contract, charged on each
            leg. Without it each venue's published taker fee is used.
    """
    return _scan_arbitrage(_req(sport=sport, date=date, fee_per_contract=fee_per_contract))


def smart_money(
    *,
    sport: str,
    date: str | None = None,
    ticker: str | None = None,
    min_usd: float | None = None,
) -> dict:
    """Large and block trades on Kalshi and Polymarket game-winner contracts, summed per side.

    Per side: volume in dollars, trade count, average price and last trade time.
    Trade size says nothing about who traded or why. Informational only.

    Args:
        sport: Sport key (nba, nfl, mlb, nhl, wnba, cfb, cbb).
        date: Date in YYYY-MM-DD format. Defaults to today, or the ticker's date.
        ticker: Kalshi game ticker / event ticker or Polymarket game slug to
            scan a single game.
        min_usd: Smallest trade counted, in dollars (contracts x price paid for
            the side counted; a Polymarket SELL at p pays 1 - p).
            Default 1000. Kalshi block trades always count.
    """
    return _smart_money(_req(sport=sport, date=date, ticker=ticker, min_usd=min_usd))
