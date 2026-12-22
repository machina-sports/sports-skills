"""The NBA's official injury report: a PDF table the league publishes every 15 minutes.

ESPN's listing misses some of it: a player the league has as Questionable can carry no injury there.
"""

from __future__ import annotations

import datetime
import re
import zlib
from zoneinfo import ZoneInfo

from sports_skills._espn_base import _USER_AGENT, _cache_get, _cache_set, _http_fetch

_URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{:%Y-%m-%d_%I_%M%p}.pdf"
_EASTERN = ZoneInfo("America/New_York")
_TTL = 900
#: Where each column's title begins; the title of the date and time columns is two words, "Game Date".
_COLUMNS = {"date": "Game", "time": "Game", "matchup": "Matchup", "team": "Team", "player": "Player"}
_COLUMNS |= {"status": "Current", "reason": "Reason"}
_NOT_FILED = "NOT YET SUBMITTED"
#: A wrapped reason is centered on its player: its lines sit at most this far above or below the name.
_REACH = 15
_FOOTER = re.compile(r"Page \d+ of \d+")
_TEXT = re.compile(rb"BT|(-?[\d.]+) (-?[\d.]+) Td|\(((?:\\.|[^\\)])*)\) Tj")


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _pages(pdf):
    """The printed lines of each page, top to bottom: (y, [(x, word), ...])."""
    for stream in re.finditer(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        try:
            content = zlib.decompressobj().decompress(stream.group(1))
        except zlib.error:  # an image or the metadata
            continue
        x = y = 0.0
        lines = {}
        for token in _TEXT.finditer(content):
            if token.group(0) == b"BT":
                x = y = 0.0
            elif token.group(1):
                x, y = x + float(token.group(1)), y + float(token.group(2))
            else:
                word = re.sub(rb"\\(.)", rb"\1", token.group(3)).decode("cp1252", "replace")
                lines.setdefault(round(y, 1), []).append((x, word))
        if lines:
            yield [(at, sorted(words)) for at, words in sorted(lines.items())]


def _parse(pdf):
    """One entry for each team, in the order of the report, or None when it is not the table we know.

    A row is anchored on its status: a name that wraps onto two lines has its status centered between them.
    A row that cannot be placed with confidence makes the whole report unreadable, never a row without a status.
    """
    starts, teams, player, seen = None, [], None, {}
    for page in _pages(pdf):
        rows, names, reasons = [], [], []
        for y, words in page:
            if [word for _, word in words[:2]] == ["Injury", "Report:"] or _FOOTER.fullmatch(
                " ".join(word for _, word in words)
            ):
                continue
            if words[0][1] == "Game":
                titles = [(x, word) for x, word in words if word in _COLUMNS.values()]
                if [word for _, word in titles] == list(_COLUMNS.values()):
                    starts = [(x - 5, column) for (x, _), column in zip(titles, _COLUMNS)]
                continue
            if not starts:
                return None
            cells = {}
            for x, word in words:
                column = next((name for start, name in reversed(starts) if x >= start), "date")
                cells.setdefault(column, []).append(word)
            row = {column: " ".join(found) for column, found in cells.items()}
            seen |= {column: row[column] for column in ("date", "matchup") if column in row}
            if "team" in row:
                date = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", seen.get("date", ""))
                if not date or "matchup" not in seen:
                    return None
                month, day, year = date.groups()
                teams.append(
                    {
                        "team": row["team"],
                        "game": seen["matchup"],
                        "game_date": f"{year}-{month}-{day}",
                        "submitted": row.get("reason") != _NOT_FILED,
                        "players": [],
                    }
                )
            if "status" in row:
                if not teams:
                    return None
                entry = {"name": [], "status": row["status"], "reason": []}
                teams[-1]["players"].append(entry)
                rows.append((y, entry))
            if "player" in row:
                names.append((y, row["player"]))
            if "reason" in row and row["reason"] != _NOT_FILED:
                reasons.append((y, row["reason"]))
        for y, text in names:
            near = min(rows, key=lambda r: abs(r[0] - y), default=None)
            if not near or abs(near[0] - y) > _REACH:
                return None
            near[1]["name"].append(text)
        placed = {id(entry): [] for _, entry in rows}
        carried = []
        for y, text in reasons:
            near = min(rows, key=lambda r: abs(r[0] - y), default=None)
            if near and abs(near[0] - y) <= _REACH:
                placed[id(near[1])].append((y, text))
            elif rows and y > rows[0][0]:
                return None  # only the top of a page continues the page before
            else:
                carried.append(text)
        if rows:
            # A reason is centered on its row: a line above the page's first row with none to match it
            # below is the rest of a reason that the end of the previous page cut.
            top, first = rows[0]
            own = placed[id(first)]
            while sum(y < top for y, _ in own) > sum(y > top for y, _ in own):
                carried.append(own.pop(0)[1])
        if carried and not player:
            return None
        if player:
            player["reason"] += carried
        for _, entry in rows:
            entry["reason"] += [text for _, text in placed[id(entry)]]
        if rows:
            player = rows[-1][1]
    for team in teams:
        for entry in team["players"]:
            if not entry["name"]:
                return None
            last, _, first = " ".join(entry["name"]).partition(", ")
            entry["name"] = f"{first} {last}".strip()
            entry["reason"] = " ".join(entry["reason"]).removeprefix("Injury/Illness - ")
    return teams or None


def official_injury_report():
    """(the newest report or None, error). A new one is out seconds after each quarter hour."""
    now = _now().astimezone(_EASTERN)
    newest = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    error = None
    for back in (0, 15):
        published = newest - datetime.timedelta(minutes=back)
        url = _URL.format(published)
        report = _cache_get(url)
        if report is None:
            pdf, error = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, timeout=10, max_retries=0)
            if error:
                continue
            teams = _parse(pdf)
            if teams is None:
                error = {"error": True, "message": "The NBA's injury report is not in the known format"}
                continue
            stamp = published.astimezone(datetime.timezone.utc)
            report = {"published": f"{stamp:%Y-%m-%dT%H:%MZ}", "teams": teams}
            _cache_set(url, report, ttl=_TTL)
        return report, None
    return None, error
