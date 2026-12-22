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
#: A player's name as the report prints it: "Last, First".
_NAME = re.compile(r"[^,]+, [^,]+")
#: A cell may sit this far off its row's center: half of the report's 7-point line spacing.
_OFF_CENTER = 3.5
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


def _nearest(rows, y):
    """The index of the row nearest ``y`` within reach, None when no row is, -1 when two are as near."""
    near = sorted((abs(at - y), i) for i, (at, _) in enumerate(rows) if abs(at - y) <= _REACH)
    if len(near) > 1 and near[1][0] - near[0][0] < 0.05:
        return -1
    return near[0][1] if near else None


def _centered(at, lines):
    return not lines or abs(sum(y for y, _ in lines) / len(lines) - at) <= _OFF_CENTER + 1e-6


def _crosses(unfiled, y, at):
    """Whether a team that has not filed sits between a line and the row it would join."""
    return any(min(y, at) < fence < max(y, at) for fence in unfiled)


def _name(at, lines):
    """The one "Last, First" name in a row's lines, or "Last," over "First"; None for anything else."""
    texts = [text for _, text in lines]
    if not _centered(at, lines) or len(texts) not in (1, 2) or len(texts) == 2 and not texts[0].endswith(","):
        return None  # two whole names, or a wrap we do not know
    name = " ".join(texts)
    return name if _NAME.fullmatch(name) else None


def _parse(pdf):
    """One entry for each team, in the order of the report, or None when it is not the table we know.

    A row is anchored on its status, and its other cells are centered on it: a name that wraps onto two
    lines has its status between them. A line whose row the layout does not settle makes the whole
    report unreadable, never a row without a status or a reason given to a guessed player.
    """
    starts, teams, player, seen = None, [], None, {}
    for page in _pages(pdf):
        rows, names, reasons, top, unfiled, last = [], [], [], None, [], None
        for y, words in page:
            in_reason = starts and words[0][0] >= starts[-1][0]
            text = " ".join(word for _, word in words)
            if not in_reason and (text.startswith("Injury Report:") or _FOOTER.fullmatch(text)):
                continue  # the title and the page number, left of the reason column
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
            if "team" not in row and {"date", "time", "matchup"} & row.keys():
                return None  # a game without the team it is for
            seen |= {column: row[column] for column in ("date", "matchup") if column in row}
            if "team" in row or "status" in row:
                top = y if top is None else top  # the page's first row of any kind
            if "team" in row and "status" not in row:
                last = None  # the page's last row so far is a team, not a player
            if "team" in row:
                try:
                    month, day, year = seen.get("date", "").split("/")
                    date = datetime.date(int(year), int(month), int(day))
                except ValueError:
                    return None
                if "matchup" not in seen:
                    return None
                teams.append(
                    {
                        "team": row["team"],
                        "game": seen["matchup"],
                        "game_date": f"{date:%Y-%m-%d}",
                        "submitted": row.get("reason") != _NOT_FILED,
                        "players": [],
                    }
                )
                if not teams[-1]["submitted"]:
                    unfiled.append(y)
            if "status" in row:
                if not teams or not teams[-1]["submitted"] or " " in row["status"]:
                    return None  # a player before any team or under one that has not filed, or two statuses
                last = {"name": "", "status": row["status"], "reason": []}
                teams[-1]["players"].append(last)
                rows.append((y, last))
            if "player" in row:
                names.append((y, row["player"]))
            if "reason" in row and row["reason"] != _NOT_FILED:
                reasons.append((y, row["reason"]))
        named = [[] for _ in rows]
        for y, text in names:
            near = _nearest(rows, y)
            if near is None or near < 0 or _crosses(unfiled, y, rows[near][0]):
                return None
            named[near].append((y, text))
        for (at, entry), lines in zip(rows, named):
            entry["name"] = _name(at, lines)
            if not entry["name"]:
                return None
        own = [[] for _ in rows]
        carried = []
        for y, text in reasons:
            near = _nearest(rows, y)
            if near is not None and near >= 0 and not _crosses(unfiled, y, rows[near][0]):
                own[near].append((y, text))
            elif near is None and y < (top if top is not None else -1):
                carried.append(text)  # above the page's first row: the rest of a reason the page cut
            else:
                return None
        if any(not _centered(at, lines) for (at, _), lines in zip(rows[1:], own[1:])):
            return None
        if rows:
            # Lines just above the page's first row are either its own or the rest of the previous
            # page's last reason. Only one way of splitting them may leave the first row centered.
            at, lines = rows[0][0], own[0]
            above = sum(y < at for y, _ in lines)
            splits = [
                cut
                for cut in range(above + 1)
                if (not cut or player and lines[cut - 1][0] < top) and _centered(at, lines[cut:])
            ]
            if len(splits) != 1:
                return None
            carried += [text for _, text in lines[: splits[0]]]
            own[0] = lines[splits[0] :]
        if carried and not player:
            return None
        if player:
            player["reason"] += carried
        for (_, entry), lines in zip(rows, own):
            entry["reason"] += [text for _, text in lines]
        player = last  # only the page's last row, when it is a player, may go on over the page break
    for team in teams:
        for entry in team["players"]:
            last, _, first = entry["name"].partition(", ")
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
