"""One way to match a person's name as people write it with the name a source lists."""

from __future__ import annotations

import re
import unicodedata

_SUFFIXES = {"jr": "jr", "junior": "jr", "sr": "sr", "ii": "ii", "iii": "iii", "iv": "iv"}


def _words(name):
    plain = "".join(c for c in unicodedata.normalize("NFKD", str(name)) if not unicodedata.combining(c)).casefold()
    words = re.sub(r"[^\w\s-]", "", plain).replace("-", " ").split()
    suffix = _SUFFIXES.get(words[-1], "") if len(words) > 1 else ""
    return words[:-1] if suffix else words, suffix


def surname(name):
    """The last word of a name without its generation, for a second search: "Vlad Guerrero Jr." -> "guerrero"."""
    words, _ = _words(name)
    return words[-1] if words else ""


def same_person(asked, listed):
    """Whether two spellings can be one person: "JaMarr Chase" and "Ja'Marr Chase", "Vlad" and "Vladimir Guerrero Jr."."""
    (a, a_suffix), (b, b_suffix) = _words(asked), _words(listed)
    if not a or not b or (a_suffix and b_suffix and a_suffix != b_suffix):
        return False
    if "".join(a) == "".join(b):
        return True
    short, long = sorted((a[0], b[0]), key=len)
    return len(a) > 1 and a[1:] == b[1:] and len(short) > 1 and long.startswith(short)


def people(asked, rows, name="name", active="is_active"):
    """The rows that can be the person asked for, those still playing first when there are any."""
    fits = [row for row in rows if same_person(asked, row.get(name) or "")]
    fits = [row for row in fits if _words(row[name])[1] == _words(asked)[1]] or fits
    return [row for row in fits if row.get(active)] or fits
