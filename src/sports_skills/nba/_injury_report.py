"""The NBA's official injury report: a PDF table the league publishes every 15 minutes.

ESPN's listing misses some of it: a player the league has as Questionable can carry no injury there.
"""

from __future__ import annotations

import datetime
import math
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
#: A wrapped cell is centered on its row: its lines sit at most this far above or below the status.
_REACH = 15
#: A player's name as the report prints it: "Last, First".
_NAME = re.compile(r"[^,\s](?:[^,]*[^,\s])?, [^,\s](?:[^,]*[^,\s])?")
#: A name printed "Last, Suffix, First", with a suffix real reports print ("Udeh, Jr., Ernest").
_SUFFIXED = re.compile(r"([^,\s](?:[^,]*[^,\s])?), (Jr\.|II|III), ([^,\s](?:[^,]*[^,\s])?)")
#: How far the middle of a row's lines may sit from its status. In real reports every wrapped cell is
#: centered on its status, two lines at most 0.05 off and three lines 0.067.
_OFF_CENTER = 0.07
#: The distance between the lines of one cell in real reports, rounded to the 0.1 pt the lines are on.
_PITCH = (14.0, 14.1)
#: Lines are kept to 0.1 pt, so the words of one printed line may land 0.1 apart.
_ROUNDING = 0.1
#: How far apart two pieces of one word may be drawn. The report draws a word with a letter such as "ó" in
#: pieces ("L", "ó", "pez,"), and a hyphenated word in two ("Karl-", "Anthony"). In real reports the pieces
#: of a word end and start 0 to 0.07 pt apart, and two words are at least a space, 2.26 pt, apart.
_ABUT = 1.0
#: The statuses the report uses.
_STATUSES = {"Out", "Questionable", "Doubtful", "Probable", "Available"}
#: The teams as the report names them, with the code its matchups use.
_TEAMS = {
    "Atlanta Hawks": "ATL", "Boston Celtics": "BOS", "Brooklyn Nets": "BKN", "Charlotte Hornets": "CHA",
    "Chicago Bulls": "CHI", "Cleveland Cavaliers": "CLE", "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN",
    "Detroit Pistons": "DET", "Golden State Warriors": "GSW", "Houston Rockets": "HOU", "Indiana Pacers": "IND",
    "LA Clippers": "LAC", "Los Angeles Lakers": "LAL", "Memphis Grizzlies": "MEM", "Miami Heat": "MIA",
    "Milwaukee Bucks": "MIL", "Minnesota Timberwolves": "MIN", "New Orleans Pelicans": "NOP", "New York Knicks": "NYK",
    "Oklahoma City Thunder": "OKC", "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI", "Phoenix Suns": "PHX",
    "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC", "San Antonio Spurs": "SAS", "Toronto Raptors": "TOR",
    "Utah Jazz": "UTA", "Washington Wizards": "WAS",
}  # fmt: skip
#: The only lines that are not cells: the title, the header and the page number, left of the reason column.
_TITLE = re.compile(r"Injury Report: \d\d/\d\d/\d\d \d\d:\d\d [AP]M")
_HEADER = "Game Date Game Time Matchup Team Player Name Current Status Reason"
_FOOTER = re.compile(r"Page (\d+) of (\d+)")
#: What the game cells hold: 12/22/2026, 10:30 (ET) and DAL@GSW.
_CELLS = {
    "date": re.compile(r"\d\d/\d\d/\d{4}"),
    "time": re.compile(r"(0[1-9]|1[0-2]):[0-5]\d \(ET\)"),
    "matchup": re.compile(r"[A-Z]+@[A-Z]+"),
}
_TEXT = re.compile(rb"(?<!\S)(?:BT|q|Q)(?!\S)|(-?[\d.]+) (-?[\d.]+) Td|/(\w+) (-?[\d.]+) Tf|\(((?:\\.|[^\\)])*)\) Tj")
_STRING = re.compile(rb"\((?:\\.|[^\\)])*\)")


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _object(pdf, number):
    """The dictionary of object ``number``, and its stream unpacked (b"" when it has none)."""
    found = re.search(rb"(?<!\d)%s 0 obj\s*<<(.*?)>>\s*(stream\r?\n|endobj)" % number, pdf, re.S)
    if not found:
        return b"", b""
    if found.group(2) == b"endobj":
        return found.group(1), b""
    try:
        return found.group(1), zlib.decompressobj().decompress(pdf[found.end() :])
    except zlib.error:
        return found.group(1), b""


def _font(pdf, number):
    """A font as (bytes a letter, {code: (letter, width)}), or None when it cannot be measured."""
    font, _ = _object(pdf, number)
    if b"/Subtype/Type0" not in font:  # one byte a letter, in the Windows code page
        widths = re.search(rb"/FirstChar (\d+).*?/Widths\s*\[([\d\s]*)\]", font, re.S)
        if not widths:
            return None
        first = int(widths.group(1))
        letters = enumerate(widths.group(2).split(), first)
        return 1, {code: (bytes([code]).decode("cp1252", "replace"), int(width)) for code, width in letters}
    # two bytes a letter: the widths are the descendant font's, the letters are its character map's
    descendant, cmap = re.search(rb"/DescendantFonts\s*\[\s*(\d+)", font), re.search(rb"/ToUnicode (\d+)", font)
    if b"/Identity-H" not in font or not descendant or not cmap:
        return None
    widths = re.search(
        rb"/W\s*\[((?:\s*\d+\s*\[[\d\s]*\]|\s*\d+\s+\d+\s+\d+)*)\s*\]", _object(pdf, descendant.group(1))[0]
    )
    sizes = {}
    for run in re.finditer(rb"(\d+)\s*\[([\d\s]*)\]|(\d+)\s+(\d+)\s+(\d+)", widths.group(1) if widths else b""):
        if run.group(1):
            sizes |= {code: int(width) for code, width in enumerate(run.group(2).split(), int(run.group(1)))}
        else:
            sizes |= dict.fromkeys(range(int(run.group(3)), int(run.group(4)) + 1), int(run.group(5)))
    letters = {}
    ranges = re.findall(rb"<([\da-fA-F]{4})>\s*<([\da-fA-F]{4})>\s*<([\da-fA-F]{4})>", _object(pdf, cmap.group(1))[1])
    for low, high, letter in ranges:
        for code in range(int(low, 16), int(high, 16) + 1):
            letters[code] = chr(int(letter, 16) + code - int(low, 16))
    return 2, {code: (letter, sizes[code]) for code, letter in letters.items() if code in sizes}


def _fonts(pdf):
    """Each font the pages name, as ``_font`` reads it; a name used for two fonts is left out."""
    names = {}
    for resources in re.findall(rb"/Font\s*<<([^>]*)>>", pdf):
        for name, number in re.findall(rb"/(\w+)\s+(\d+)\s+0\s+R", resources):
            names.setdefault(name, set()).add(number)
    return {name: _font(pdf, numbers.pop()) for name, numbers in names.items() if len(numbers) == 1}


def _pages(pdf):
    """The printed lines of each page, top to bottom: (y, [(x, word), ...]); a page without text is [].

    A page whose text cannot be placed or measured is None, and is the last. Pieces of a word drawn one
    after the other read as one word.
    """
    fonts = _fonts(pdf)
    for stream in re.finditer(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        try:
            content = zlib.decompressobj().decompress(stream.group(1))
        except zlib.error:  # an image or the metadata
            continue
        if not _STRING.sub(b"", content).isascii() or content.lstrip().startswith(b"<") or b"begincmap" in content:
            continue  # a font, an image, metadata or a character map: no page
        if set(re.findall(rb"(-?[\d.]+) Tz", content)) - {b"-100", b"100"}:
            yield None  # letters stretched: their widths are not the font's
            return
        x = y = 0.0
        lines, font, saved = {}, None, []
        for token in _TEXT.finditer(content):
            if token.group(0) in (b"BT", b"q", b"Q"):
                if token.group(0) == b"BT":
                    x = y = 0.0
                elif token.group(0) == b"q":
                    saved.append(font)
                elif not saved:
                    yield None
                    return
                else:
                    font = saved.pop()
            elif token.group(1) or token.group(3):
                try:
                    if token.group(3):
                        font = fonts.get(token.group(3)), abs(float(token.group(4)))
                    else:
                        x, y = x + float(token.group(1)), y + float(token.group(2))
                except ValueError:  # a position or size that is no number
                    yield None
                    return
            else:
                text = re.sub(rb"\\(.)", rb"\1", token.group(5))
                if font is None or font[0] is None or len(text) % font[0][0]:
                    yield None  # no font, or one that cannot be measured
                    return
                (size, letters), points = font[0], font[1]
                codes = [int.from_bytes(text[i : i + size], "big") for i in range(0, len(text), size)]
                if not all(code in letters for code in codes):
                    yield None  # a letter the font has no width or meaning for
                    return
                end = x + sum(letters[code][1] for code in codes) * points / 1000
                lines.setdefault(round(y, 1), []).append((x, "".join(letters[code][0] for code in codes), end))
        page = []
        for at, pieces in sorted(lines.items()):
            words = []
            for x, text, end in sorted(pieces):
                if words and -_ROUNDING <= x - words[-1][2] < _ABUT:  # not words drawn over each other
                    words[-1] = (words[-1][0], words[-1][1] + text, end)  # the next piece of the same word
                else:
                    words.append((x, text, end))
            page.append((at, [(x, text) for x, text, _ in words]))
        yield page


def _nearest(rows, y):
    """The index of the row nearest ``y`` within reach, None when no row is, -1 when two are as near."""
    near = sorted((abs(row[0] - y), i) for i, row in enumerate(rows) if abs(row[0] - y) <= _REACH)
    if len(near) > 1 and near[1][0] - near[0][0] < 0.05:
        return -1
    return near[0][1] if near else None


def _centered(at, lines):
    return not lines or abs(sum(y for y, _ in lines) / len(lines) - at) <= _OFF_CENTER


def _consecutive(ys):
    """Whether lines follow one another at the real line pitch, with no line missing between them."""
    ys = sorted(ys)
    return all(round(below - above, 1) in _PITCH for above, below in zip(ys, ys[1:]))


def _crosses(teams, y, at):
    """Whether a team's row sits between a line and the row it would join."""
    return any(min(y, at) < fence < max(y, at) for fence in teams)


def _name(at, lines):
    """The one "Last, First" name in a row's lines, or "Last," over "First"; None for anything else."""
    texts = [text for _, text in lines]
    if not _centered(at, lines) or len(texts) not in (1, 2) or len(texts) == 2 and not texts[0].endswith(","):
        return None  # two whole names, or a wrap we do not know
    name = _SUFFIXED.sub(r"\1 \2, \3", " ".join(texts))
    return name if _NAME.fullmatch(name) else None


def _cells(words, starts):
    """A line's words by column, or None when a cell is not what its column holds."""
    cells = {}
    for x, word in words:
        column = next((name for start, name in reversed(starts) if x >= start), "date")
        cells.setdefault(column, []).append(word)
    row = {column: " ".join(found) for column, found in cells.items()}
    if any(column in row and not pattern.fullmatch(row[column]) for column, pattern in _CELLS.items()):
        return None
    if "status" in row and row["status"] not in _STATUSES:
        return None  # an empty status, two, or one the report does not use
    if {"date", "time"} & row.keys() and "matchup" not in row or "matchup" in row and "team" not in row:
        return None  # a game without its matchup, or without the team it is for
    return row


def _parse(pdf):
    """One entry for each team, in the order of the report, or None when it is not the table we know.

    Every cell of every line has one place, or the report is unreadable. The only lines that are no
    cells are the exact title, header and page number. A row is anchored on its status, and its other
    cells are centered on it, the lines of each cell one line pitch apart: a name or reason on two lines
    has its status line between them, and on three lines the middle one beside it. A name or reason never
    joins a row across a team's row, a team's line is its first player's status line, and lines more than
    a row's reach above a page's first row of any kind may only end the previous page's last reason. The
    pages are numbered 1 to M.
    """
    starts, teams, player, seen, game, numbers = None, [], None, {}, [], []
    for page in _pages(pdf):
        if page is None:
            return None
        rows, here, names, reasons, unfiled, top, last = [], [], [], [], [], None, None
        for y, words in page:
            text = " ".join(word for _, word in words)
            if len({round(x, 1) for x, _ in words}) != len(words):
                return None  # two words in one place: a line printed twice
            left = not starts or words[-1][0] < starts[-1][0]
            if left and _TITLE.fullmatch(text):
                continue
            if left and starts and _FOOTER.fullmatch(text):
                numbers.append(tuple(int(number) for number in _FOOTER.fullmatch(text).groups()))
                continue
            if text == _HEADER:
                titles = [(x, word) for x, word in words if word in _COLUMNS.values()]
                columns = [(x - 5, column) for (x, _), column in zip(titles, _COLUMNS)]
                if starts and columns != starts:
                    return None  # the header is where the first page has it
                starts = columns
                continue
            row = _cells(words, starts) if starts else None
            if row is None:
                return None
            seen |= {column: row[column] for column in ("date", "matchup") if column in row}
            team = None
            if "team" in row:
                try:
                    month, day, year = seen["date"].split("/")
                    date = datetime.date(int(year), int(month), int(day))
                except (KeyError, ValueError):
                    return None
                if "matchup" not in seen:
                    return None
                game = [] if "matchup" in row else game
                if _TEAMS.get(row["team"]) not in seen["matchup"].split("@"):
                    return None  # a team is one side of its game's matchup
                if any(mine["team"] == row["team"] for mine in game):
                    return None  # and is in its game once: a game has two teams at most
                team = {"team": row["team"], "game": seen["matchup"], "game_date": f"{date:%Y-%m-%d}"}
                team |= {"submitted": True, "players": [], "y": y, "first": None}
                teams.append(team)
                here.append(team)
                game.append(team)
                last = None
                if row.get("reason") == _NOT_FILED:
                    team["submitted"] = False
            elif row.keys() == {"reason"} and row["reason"] == _NOT_FILED:
                unfiled.append(y)  # paired with its team's row below
                continue
            if top is None and ("team" in row or "status" in row):
                top = y  # the page's first row of any kind
            if "status" in row:
                if not teams or not teams[-1]["submitted"]:
                    return None  # a player before any team or under one that has not filed
                last = {"name": "", "status": row["status"], "reason": []}
                teams[-1]["players"].append(last)
                rows.append((y, last, teams[-1]))
            if "player" in row:
                names.append((y, row["player"], team))
            if "reason" in row and row["reason"] != _NOT_FILED:
                reasons.append((y, row["reason"], team))
        fences = [team["y"] for team in here]
        anchors = [(at, None) for at, _, _ in rows] + [(team["y"], team) for team in here]
        for y in unfiled:
            near = _nearest(anchors, y)
            team = anchors[near][1] if near is not None and near >= 0 else None
            if not team or round(abs(team["y"] - y), 1) > _ROUNDING or not team["submitted"] or team["players"]:
                return None
            team["submitted"] = False

        def place(y, team):
            """The index of the row a name or reason line joins, None for none, -1 when it may not join one."""
            near = _nearest(rows, y)
            if near is None or near < 0:
                return near
            at, _, owner = rows[near]
            if _crosses(fences, y, at) or team is not None and owner is not team:
                return -1
            return near

        named = [[] for _ in rows]
        for y, text, team in names:
            near = place(y, team)
            if near is None or near < 0:
                return None
            named[near].append((y, text))
        for (at, entry, _), lines in zip(rows, named):
            entry["name"] = _name(at, lines)
            if not entry["name"]:
                return None
        for (at, entry, team), lines in zip(rows, named):
            if team["first"] is None:
                team["first"] = entry
                if not any(team is mine for mine in here) or team["y"] != at:
                    return None  # a team's line is its first player's status line
        own = [[] for _ in rows]
        carried = []
        for y, text, team in reasons:
            near = place(y, team)
            if near is not None and near >= 0:
                own[near].append((y, text))
            elif near is None and team is None and y < (top - _REACH if top is not None else math.inf):
                carried.append((y, text))  # above the page's first row: the rest of a reason the page cut
            else:
                return None
        if any(not _centered(at, lines) for (at, _, _), lines in zip(rows, own)):
            return None
        if not all(_consecutive(y for y, _ in lines) for lines in named + own):
            return None  # the lines of a cell follow one another at the line pitch
        if not _consecutive(y for y, _ in carried):
            return None  # the rest of one reason is one block of lines
        carried = [text for _, text in carried]
        if carried and not player:
            return None
        if player:
            player["reason"] += carried
        for (_, entry, _), lines in zip(rows, own):
            entry["reason"] += [text for _, text in lines]
        player = last  # only the page's last row, when it is a player, may go on over the page break
    if not numbers or numbers != [(page, numbers[0][1]) for page in range(1, numbers[0][1] + 1)]:
        return None  # a page missing or out of order: "Page N of M" runs 1 to M
    for team in teams:
        del team["y"], team["first"]
        for entry in team["players"]:
            last, _, first = entry["name"].partition(", ")
            entry["name"] = f"{first} {last}"
            entry["reason"] = " ".join(entry["reason"]).removeprefix("Injury/Illness - ")
            if _NOT_FILED in entry["reason"]:
                return None  # "NOT YET SUBMITTED" is only ever a team's whole reason cell
    return teams or None


def official_injury_report():
    """(the newest report or None, error). A new one is out seconds after each quarter hour.

    When the newest report is out but not in the known format, the one before is read and the error
    says so, with both publish times; a report that is not out yet is no error.
    """
    now = _now().astimezone(_EASTERN)
    newest = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    error = unread = None
    for back in (0, 15):
        published = newest - datetime.timedelta(minutes=back)
        stamp = f"{published.astimezone(datetime.timezone.utc):%Y-%m-%dT%H:%MZ}"
        url = _URL.format(published)
        report = _cache_get(url)
        if report is None:
            pdf, error = _http_fetch(url, headers={"User-Agent": _USER_AGENT}, timeout=10, max_retries=0)
            if error:
                continue
            teams = _parse(pdf)
            if teams is None:
                unread = unread or stamp
                continue
            report = {"published": stamp, "teams": teams}
            _cache_set(url, report, ttl=_TTL)
        if unread:
            message = f"The NBA's injury report published {unread} is not in the known format; read the one published"
            return report, {"error": True, "message": f"{message} {stamp} instead"}
        return report, None
    if unread:
        error = {"error": True, "message": f"The NBA's injury report published {unread} is not in the known format"}
    return None, error
