"""The NBA's official injury report, a PDF published every 15 minutes.

On December 22, 2026, ESPN listed no injury for Stephen Curry while the league's
report had him Questionable for that night's game.
"""

import datetime
import zlib

import pytest

from sports_skills import _espn_player, nba
from sports_skills.nba import _connector, _injury_report

NOW = datetime.datetime(2026, 12, 22, 11, 38, tzinfo=datetime.timezone.utc)  # 6:38 AM Eastern
SLOT = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-22_06_30AM.pdf"
EARLIER = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-22_06_15AM.pdf"

TITLE = (62.0, [(288, "Injury"), (355, "Report:"), (437, "12/22/26"), (539, "06:30"), (602, "AM")])
HEADER = (115.2, [(23, "Game"), (53, "Date"), (120, "Game"), (149, "Time"), (200, "Matchup"), (264, "Team"),
                  (425, "Player"), (457, "Name"), (586, "Current"), (624, "Status"), (666, "Reason")])  # fmt: skip


def _footer(page):
    return (545.4, [(398, "Page"), (420, str(page)), (428, "of"), (438, "2")])


NOT_FILED = [(667, "NOT"), (687, "YET"), (704, "SUBMITTED")]
#: Real rows and positions: a reason above and below its player, one cut by the end of the page, a "de" name.
PAGE_1 = [
    TITLE,
    HEADER,
    (280.3, [(24, "12/22/2026"), (121, "10:30"), (146, r"\(ET\)"), (201, "DAL@GSW"), (265, "Dallas"),
             (292, "Mavericks"), (426, "Biberovic,"), (468, "Tarik"), (587, "Doubtful"), (667, "Injury/Illness"),
             (722, "-"), (727, "Right"), (750, "Heel")]),
    (302.3, [(426, "de"), (438, "Larrea,"), (469, "Sergio"), (587, "Probable"), (667, "Injury/Illness"), (722, "-"),
             (727, "Right"), (750, "Knee")]),
    (346.4, [(667, "Injury/Illness"), (722, "-"), (727, "Left"), (745, "Knee"), (768, "Injury")]),
    (353.4, [(426, "Irving,"), (454, "Kyrie"), (587, "Out")]),
    (360.4, [(667, "Management")]),
    (507.7, [(265, "Golden"), (297, "State"), (320, "Warriors"), (426, "Butler"), (453, "III,"), (465, "Jimmy"),
             (587, "Out"), (667, "Injury/Illness"), (722, "-"), (727, "Right"), (750, "ACL"), (768, "Repair"),
             (796, "/")]),
    _footer(1),
]  # fmt: skip
PAGE_2 = [
    TITLE,
    (88.9, [(667, "Surgery")]),
    (111.0, [(667, "Injury/Illness"), (722, "-"), (727, "Right"), (750, "Elbow"), (778, "Injury")]),
    (118.0, [(426, "Curry,"), (453, "Stephen"), (587, "Questionable")]),
    (125.0, [(667, "Management")]),
    (336.4, [(24, "12/23/2026"), (121, "07:00"), (146, r"\(ET\)"), (201, "CLE@WAS"), (265, "Cleveland"),
             (307, "Cavaliers"), *NOT_FILED]),
    (359.5, [(265, "Washington"), (316, "Wizards"), *NOT_FILED]),
    _footer(2),
]  # fmt: skip


def _pdf(*pages):
    """The shape the league's file has: one compressed text stream for each page, among other streams."""
    out = b"%PDF-1.4\n1 0 obj\nstream\n<?xpacket?>\nendstream\n"
    for lines in pages:
        text = "q\n"
        for y, words in lines:
            text += "BT\n/F1 -10 Tf\n"
            at_x, at_y = 0, 0
            for x, word in words:
                text += f"{x - at_x} {y - at_y:.4f} Td ({word}) Tj\n"
                at_x, at_y = x, y
            text += "ET\n"
        out += b"2 0 obj\nstream\n" + zlib.compress(text.encode("cp1252")) + b"\nendstream\n"
    return out


@pytest.fixture
def league(monkeypatch):
    """Serve the given files instead of the league's site; every requested address is kept."""
    asked = []

    def run(files):
        def fetch(url, **kwargs):
            asked.append(url)
            return (files[url], None) if url in files else (None, {"error": True, "status_code": 403, "message": "403"})

        monkeypatch.setattr(_injury_report, "_now", lambda: NOW)
        monkeypatch.setattr(_injury_report, "_cache_get", lambda key: None)
        monkeypatch.setattr(_injury_report, "_cache_set", lambda *a, **k: None)
        monkeypatch.setattr(_injury_report, "_http_fetch", fetch)
        return asked

    return run


def test_reads_every_player_with_the_whole_reason(league):
    league({SLOT: _pdf(PAGE_1, PAGE_2)})
    report, error = _injury_report.official_injury_report()
    assert error is None
    assert report["published"] == "2026-12-22T11:30Z"
    assert report["teams"][:2] == [
        {
            "team": "Dallas Mavericks",
            "game": "DAL@GSW",
            "game_date": "2026-12-22",
            "submitted": True,
            "players": [
                {"name": "Tarik Biberovic", "status": "Doubtful", "reason": "Right Heel"},
                {"name": "Sergio de Larrea", "status": "Probable", "reason": "Right Knee"},
                {"name": "Kyrie Irving", "status": "Out", "reason": "Left Knee Injury Management"},
            ],
        },
        {
            "team": "Golden State Warriors",
            "game": "DAL@GSW",
            "game_date": "2026-12-22",
            "submitted": True,
            "players": [
                {"name": "Jimmy Butler III", "status": "Out", "reason": "Right ACL Repair / Surgery"},
                {"name": "Stephen Curry", "status": "Questionable", "reason": "Right Elbow Injury Management"},
            ],
        },
    ]


def test_a_team_that_has_not_filed_is_not_a_healthy_team(league):
    league({SLOT: _pdf(PAGE_1, PAGE_2)})
    report, _ = _injury_report.official_injury_report()
    assert [(t["team"], t["game_date"], t["submitted"], t["players"]) for t in report["teams"][2:]] == [
        ("Cleveland Cavaliers", "2026-12-23", False, []),
        ("Washington Wizards", "2026-12-23", False, []),
    ]


def test_reads_the_report_before_when_the_newest_is_not_out_yet(league):
    asked = league({EARLIER: _pdf(PAGE_1, PAGE_2)})
    report, error = _injury_report.official_injury_report()
    assert error is None and report["published"] == "2026-12-22T11:15Z"
    assert asked == [SLOT, EARLIER]


def test_a_file_without_the_known_columns_is_an_error_not_an_empty_report(league):
    league({SLOT: _pdf([TITLE, _footer(1)]), EARLIER: b"<html>moved</html>"})
    report, error = _injury_report.official_injury_report()
    assert report is None and "injury report" in error["message"]


def test_the_injury_list_carries_the_official_report(league, monkeypatch):
    league({SLOT: _pdf(PAGE_1, PAGE_2)})
    monkeypatch.setattr(_connector, "espn_request", lambda *a, **k: {"injuries": []})
    data = nba.get_injuries()["data"]
    assert data["official_report"]["teams"][1]["players"][1]["name"] == "Stephen Curry"
    monkeypatch.setattr(_injury_report, "_http_fetch", lambda *a, **k: (None, {"error": True, "message": "down"}))
    data = nba.get_injuries()["data"]
    assert data["official_report"] is None and data["teams"] == []
    assert data["warnings"] == ["Could not read the NBA's official injury report: down"]


GAME = [(24, "12/22/2026"), (121, "07:30"), (146, r"\(ET\)"), (201, "OKC@MEM")]
OKC = [(265, "Oklahoma"), (307, "City"), (330, "Thunder")]
#: A name the column wraps, with its status centered between the two lines; a reason line that starts "Injury".
WRAPPED = [
    (276.8, [*GAME, *OKC, (426, "Gilgeous-Alexander,")]),
    (280.3, [(587, "Out"), (667, "Injury/Illness"), (722, "-"), (727, "Right"), (750, "Ankle")]),
    (283.8, [(426, "Shai")]),
    (504.2, [(667, "Injury/Illness"), (722, "-"), (727, "Right"), (750, "Hip")]),
    (507.7, [(426, "Holmgren,"), (468, "Chet"), (587, "Out")]),
    (511.2, [(667, "Injury"), (700, "Management")]),
]  # fmt: skip


def test_a_wrapped_name_keeps_its_status_and_a_reason_line_may_start_with_injury():
    teams = _injury_report._parse(_pdf([TITLE, HEADER, *WRAPPED, _footer(1)]))
    assert teams[0]["players"] == [
        {"name": "Shai Gilgeous-Alexander", "status": "Out", "reason": "Right Ankle"},
        {"name": "Chet Holmgren", "status": "Out", "reason": "Right Hip Injury Management"},
    ]


def test_the_rest_of_a_cut_reason_stays_with_the_player_before_the_page_break():
    page_2 = [
        TITLE,
        (88.9, [(667, "Fracture")]),
        (100.0, [(265, "Memphis"), (305, "Grizzlies"), (426, "Morant,"), (458, "Ja"), (587, "Questionable"),
                 (667, "Illness")]),
        _footer(2),
    ]  # fmt: skip
    teams = _injury_report._parse(_pdf([TITLE, HEADER, *WRAPPED, _footer(1)], page_2))
    assert teams[0]["players"][1] == {
        "name": "Chet Holmgren",
        "status": "Out",
        "reason": "Right Hip Injury Management Fracture",
    }
    assert teams[1]["players"] == [{"name": "Ja Morant", "status": "Questionable", "reason": "Illness"}]


def test_a_reason_far_below_every_row_is_not_given_to_the_page_before():
    page_2 = [TITLE, (100.0, [(426, "Morant,"), (458, "Ja"), (587, "Questionable")]), (140.0, [(667, "Illness")])]
    assert _injury_report._parse(_pdf([TITLE, HEADER, *WRAPPED, _footer(1)], page_2)) is None


@pytest.mark.parametrize(
    "lines",
    [
        [(280.3, [*OKC, (426, "Holmgren,"), (468, "Chet"), (587, "Out")])],  # a team before any game date
        [(276.8, [(24, "12/22/"), (201, "OKC@MEM"), *OKC]), (283.8, [(24, "2026")])],  # a wrapped date
        [(280.3, [(426, "Holmgren,"), (468, "Chet"), (587, "Out")])],  # a player before any team
        # the rest of a reason with no player before it
        [(260.0, [(667, "Surgery")]), (280.3, [*GAME, *OKC, (426, "Holmgren,"), (468, "Chet"), (587, "Out")])],
        [(280.3, [*GAME, *OKC, (426, "Holmgren,"), (468, "Chet")])],  # a player without a status
        # a name far from any status
        [(280.3, [*GAME, *OKC, (426, "Holmgren,"), (468, "Chet"), (587, "Out")]), (320.0, [(426, "Williams,")])],
        [(280.3, [*GAME, *OKC, (587, "Out")])],  # a status without a player
    ],
)
def test_a_row_that_cannot_be_placed_makes_the_report_unreadable(league, lines):
    pdf = _pdf([TITLE, HEADER, *lines, _footer(1)])
    league({SLOT: pdf, EARLIER: pdf})
    report, error = _injury_report.official_injury_report()
    assert report is None and error["message"] == UNREAD


UNREAD = "The NBA's injury report published 2026-12-22T11:30Z is not in the known format"


def _row(y, name="", status="", reason="", start=()):
    """A report line: any game and team cells, then the player, status and reason cells."""
    reason = [(667 + 14 * i, word) for i, word in enumerate(reason.split())]
    return y, [*start, *([(426, name)] if name else []), *([(587, status)] if status else []), *reason]


ALPHA = _row(200, "Alpha, Ann", "Out", "Hip", [*GAME, *OKC])
CAVS = [(201, "CLE@WAS"), (265, "Cleveland"), (318, "Cavaliers")]
WIZ = [(265, "Washington"), (318, "Wizards")]
UNFILED = (230, [*CAVS, *NOT_FILED])
MORANT = _row(110.0, "Morant, Ja", "Questionable", "Illness", [(265, "Memphis"), (305, "Grizzlies")])
BETA = _row(220, "Beta, Bob", "Questionable")


def _wrapped(second, first="Hip"):
    """Ann Alpha as the real layout wraps her: the team on her first line, her status between two lines."""
    return [
        _row(196.5, "Alpha,", reason=first, start=[*GAME, *OKC]),
        _row(200, status="Out"),
        _row(203.5, "Ann", reason=second),
    ]


def _players(*pages):
    teams = _injury_report._parse(_pdf([TITLE, HEADER, *pages[0]], *([TITLE, *page] for page in pages[1:])))
    return teams and [player for team in teams for player in team["players"]]


@pytest.mark.parametrize(
    "pages, players",
    [
        # reasons that wrap above and below their row's status, next to each other
        (
            [[*_wrapped("Ankle", "Right"), _row(216, reason="Left"), BETA, _row(224, reason="Hip")]],
            [("Ann Alpha", "Right Ankle"), ("Bob Beta", "Left Hip")],
        ),
        # a page that opens with the end of the previous reason, then a row whose reason wraps around it
        (
            [[ALPHA], [_row(80, reason="Fracture"), _row(96, reason="Right"), _row(100, "Beta, Bob", "Out"),
                       _row(104, reason="Ankle")]],
            [("Ann Alpha", "Hip Fracture"), ("Bob Beta", "Right Ankle")],
        ),
        # ... closer to it than the real 29 points, but above the team's line where that row starts
        ([[ALPHA], [_row(96, reason="Fracture"), MORANT]], [("Ann Alpha", "Hip Fracture"), ("Ja Morant", "Illness")]),
        # reason lines that read like the report's title, page number and column header
        ([_wrapped("Game time decision")], [("Ann Alpha", "Hip Game time decision")]),
        ([_wrapped("Injury Report: pending")], [("Ann Alpha", "Hip Injury Report: pending")]),
        ([_wrapped("Page 2 of 5")], [("Ann Alpha", "Hip Page 2 of 5")]),
        ([[ALPHA, _row(216, reason="Left"), BETA, _row(224, reason="Page 2 of 5")]],
         [("Ann Alpha", "Hip"), ("Bob Beta", "Left Page 2 of 5")]),
        ([[ALPHA, _row(216, reason="Injury Report: pending"), BETA, _row(224, reason="Hip")]],
         [("Ann Alpha", "Hip"), ("Bob Beta", "Injury Report: pending Hip")]),
        ([_wrapped("Game Time Decision")], [("Ann Alpha", "Hip Game Time Decision")]),
        ([_wrapped("Time Decision", "Game")], [("Ann Alpha", "Game Time Decision")]),
        # a page that opens with the end of the previous reason above a team that has not filed
        ([[ALPHA], [_row(90, reason="Fracture"), (110, [*CAVS, *NOT_FILED])]], [("Ann Alpha", "Hip Fracture")]),
        # a line under that team is no rest of a reason, even where it could be on a page without it
        ([[ALPHA], [(88, [*CAVS, *NOT_FILED]), _row(96.5, "Beta,", reason="Right", start=WIZ), _row(100, status="Out"),
                    _row(103.5, "Bob", reason="Ankle")]],
         [("Ann Alpha", "Hip"), ("Bob Beta", "Right Ankle")]),
        # "NOT YET SUBMITTED" a fraction off its team's line still marks that team
        ([[ALPHA, (230, CAVS), (230.1, NOT_FILED)]], [("Ann Alpha", "Hip")]),
    ],
)  # fmt: skip
def test_reason_lines_stay_with_the_row_they_are_centered_on(pages, players):
    assert [(player["name"], player["reason"]) for player in _players(*pages)] == players


@pytest.mark.parametrize(
    "pages",
    [
        [[ALPHA, _row(210, "Gamma, Gus"), BETA]],  # a whole name with no status, between two rows
        [[ALPHA, _row(208, "Gamma, Gus"), BETA]],  # ... nearer to one of them
        [[ALPHA, _row(210, reason="Ankle"), BETA, _row(230, reason="Sprain")]],  # a reason line between two rows
        # ... where the row above would still look centered with it
        [[_row(196, reason="Right"), ALPHA, _row(204, reason="Hip"), _row(210, reason="Ankle"), BETA]],
        [[ALPHA, _row(212, reason="Ankle"), BETA]],  # a reason line off the center of the row it is nearest
        # two whole names around one status
        [[_row(196, "Alpha, Ann", start=[*GAME, *OKC]), _row(200, status="Out"), _row(204, "Gamma, Gus")]],
        [[_row(200, status="Out", start=[*GAME, *OKC]), _row(206, "Gamma, Gus")]],  # a name off its row's center
        # a page that opens with a line that may end the previous reason or start the next one
        [[ALPHA], [_row(93, reason="Right"), _row(100, "Beta, Bob", "Out", "Ankle")]],
        [[ALPHA, _row(245, "Beta, Bob", "Out", "Foot", [(201, "BOS@CLE")])]],  # a new game without its team
        [[_row(200, "Alpha, Ann", "Out", "Hip", [(24, "99/99/2026"), *GAME[1:], *OKC])]],  # a date that is not one
        [[ALPHA, _row(200, "Beta, Bob", "Questionable")]],  # two players on one line
        [[ALPHA, _row(200, status="Questionable")]],  # two statuses on one line
        [[_row(200, "Alpha,", "Out", "Hip", [*GAME, *OKC])]],  # a name without its first name
        [[_row(200, "Alpha Ann", "Out", "Hip", [*GAME, *OKC])]],  # a name not in "Last, First"
        [[_row(196, "Alpha,", start=[*GAME, *OKC]), _row(200, status="Out"), _row(204, "Ann, Bea")]],
        # a wrap we do not know
        [[_row(196, "Alpha", start=[*GAME, *OKC]), _row(200, status="Out"), _row(204, "Ann, Bea")]],
        [[ALPHA, UNFILED, _row(270, "Beta, Bob", "Out", "Hip")]],  # a player under a team that has not filed
        # the rest of a reason after a team that has not filed: on the next page, or one page later
        [[ALPHA, UNFILED], [_row(90, reason="Fracture"), _row(120, "Beta, Bob", "Out", "Ankle", WIZ)]],
        [[ALPHA], [UNFILED], [_row(90, reason="Fracture"), _row(120, "Beta, Bob", "Out", "Ankle", WIZ)]],
        # ... in the real layout: a team that has not filed ends the page, the next page opens with a stray line
        [[*WRAPPED, (530.0, [(24, "12/23/2026"), *UNFILED[1]])], [_row(88.9, reason="Ghost"), MORANT]],
        # a reason line that would join its row across a team that has not filed
        [[_row(196, reason="Right"), ALPHA, (206, UNFILED[1]), _row(212, reason="Sprain")]],
        [[_row(196, "Alpha,", start=[*GAME, *OKC]), _row(200, status="Out"), (202, UNFILED[1]), _row(204, "Ann")]],
        # a reason line below a page's only row, a team that has not filed
        [[ALPHA], [(110, [*CAVS, *NOT_FILED]), _row(160, reason="Stray")]],
        # "NOT YET SUBMITTED" anywhere but as the whole reason cell of a team's row
        [[ALPHA, (207, [*CAVS, *NOT_FILED, (760, "Wrist")])]],
        [[ALPHA, (230, [*CAVS, *NOT_FILED[:-1]]), (237, NOT_FILED[-1:])]],
        [[ALPHA, (230, CAVS), (231, NOT_FILED), _row(260, "Beta, Bob", "Out", "Knee")]],  # a point off its team
        [[ALPHA, (230, [*CAVS, *NOT_FILED]), (230.1, NOT_FILED)]],
        [[ALPHA, _row(230, "Beta, Bob", "Out", "NOT YET SUBMITTED", CAVS)]],
        [[ALPHA, _row(230, reason="NOT YET SUBMITTED")]],
        # an empty status, or a name with an empty first name
        [[(200, [*GAME, *OKC, (426, "Alpha, Ann"), (587, ""), (667, "Hip")])]],
        [[_row(200, "Alpha,  ", "Out", "Hip", [*GAME, *OKC])]],
        # a name or reason that would join a row across a team's row, or on another team's line
        [[_row(200, status="Out", start=[*GAME, *OKC]), (203, [*CAVS, (426, "Alpha, Ann"), *NOT_FILED])]],
        [
            [
                _row(196.5, "Alpha,", start=[*GAME, *OKC]),
                _row(200, status="Out"),
                _row(203.5, "Ann", start=CAVS),
                _row(225, "Beta, Bob", "Questionable", "Hip"),
            ]
        ],
        [[ALPHA, _row(206, reason="Wrist", start=CAVS), _row(229, "Beta, Bob", "Out", "Knee")]],
        [[ALPHA, _row(216, reason="Wrist"), _row(220, "Beta, Bob", "Out", start=CAVS)]],  # above that team's line
        # a team whose first player does not start on its line
        [[ALPHA, (220, CAVS), _row(226, "Beta, Bob", "Out", "Knee")]],
        # a third team in one game
        [[ALPHA, _row(220, "Morant, Ja", "Out", "Knee", MORANT[1][:2]), _row(240, "Beta, Bob", "Out", "Knee", WIZ)]],
        # a date or time without the matchup on its row
        [[ALPHA, _row(230, "Beta, Bob", "Out", "Hip", [(24, "12/23/2026"), *WIZ])]],
        [[ALPHA], [_row(120, "Beta, Bob", "Out", "Ankle", [(24, "12/23/2026"), *WIZ])]],
        [[ALPHA, _row(230, "Beta, Bob", "Out", "Hip", [(121, "08:00"), (146, "(ET)"), *WIZ])]],
        # a header or title with another word, and a line printed twice
        [[ALPHA, (207, [*HEADER[1], (697, "Ghost")])]],
        [[ALPHA], [(62, [*TITLE[1], (667, "Ghost")]), MORANT]],
        [[ALPHA, _row(200, "Jr.")]],
        # a reason line as near the row below as the centered row above
        [
            [
                ALPHA,
                _row(220, reason="Left"),
                _row(230, "Beta, Bob", "Out", "Knee"),
                _row(240, reason="Wrist"),
                _row(250, "Gamma, Cy", "Out", "Hip"),
            ]
        ],
        # a title with another word left of the reason column
        [[ALPHA], [(70, [*TITLE[1], (650, "pending")]), (110, [*CAVS, *NOT_FILED])]],
        # "NOT YET SUBMITTED" inside a player's reason, or a point off a team without players
        [_wrapped("NOT YET SUBMITTED today")],
        [[ALPHA, (230, CAVS), (231, NOT_FILED)]],
        # a team at the end of a page whose first player is on the next one
        [[ALPHA, (230, CAVS)], [_row(100, "Beta, Bob", "Out", "Knee")]],
        # more than one row's height of lines above a page's first row
        [[ALPHA], [_row(80, reason="Fracture"), _row(115, reason="More"), (200, [*CAVS, *NOT_FILED])]],
    ],
)
def test_a_line_the_layout_does_not_place_makes_the_report_unreadable(pages):
    assert _players(*pages) is None


GSW = {"id": "9", "name": "Golden State Warriors", "abbreviation": "GS"}
CLE = {"id": "5", "name": "Cleveland Cavaliers", "abbreviation": "CLE"}


@pytest.fixture
def ask(league, monkeypatch):
    def run(name, team, start="2026-12-23T03:30Z", injury=None, files=None, played=True):
        league({SLOT: _pdf(PAGE_1, PAGE_2)} if files is None else files)
        other = {"id": "6", "name": "Dallas Mavericks", "abbreviation": "DAL"}

        def game(eid, when, status):
            sides = [(team, "home", "116"), (other, "away", "101")]
            return {
                "id": eid,
                "start_time": when,
                "status": status,
                "status_detail": "",
                "competitors": [{"team": t, "home_away": side, "score": score} for t, side, score in sides],
            }

        found = {"player_id": "1", "name": name, "active": True, "team": team}
        line = {"game_id": "401" if played else "399", "game_date": "2026-12-21T01:00Z", "stats": {"points": "20"}}
        monkeypatch.setattr(_espn_player, "_now", lambda: NOW)
        monkeypatch.setattr(_espn_player, "_search", lambda path, wanted: ([found], None))
        monkeypatch.setattr(_espn_player, "player_game_log", lambda *a: {"games": [line]})
        monkeypatch.setattr(_espn_player, "_injury", lambda *a: (injury, None))
        monkeypatch.setattr(_espn_player, "_season_stats", lambda *a: (None, None))
        schedule = {
            "last_game": game("401", "2026-12-21T01:00Z", "closed"),
            "next_game": game("402", start, "not_started"),
        }
        monkeypatch.setattr(nba, "_get_team_schedule", lambda *a: schedule)
        return nba.get_player_status(player_name=name, timezone="America/Los_Angeles")["data"]

    return run


def test_the_official_listing_for_the_next_game_is_said_and_wins_over_no_listing(ask):
    out = ask("Stephen Curry", GSW)
    assert out["official_report"] == {
        "status": "Questionable",
        "reason": "Right Elbow Injury Management",
        "published": "Tue, Dec 22, 3:30 AM PST",
    }
    assert (
        "The NBA's official injury report for that game (published Tue, Dec 22, 3:30 AM PST) lists Stephen Curry as"
        " Questionable: Right Elbow Injury Management." in out["summary"]
    )
    assert "no injury" not in out["summary"] and "on track" not in out["summary"]


def test_a_filed_report_omission_does_not_confirm_availability(ask):
    rest = {"status": "Out", "type": "Rest", "detail": "", "return_date": "2026-12-23", "updated": "2026-12-21"}
    for injury in (None, rest):
        out = ask("Moses Brown", GSW, injury=injury, played=False)
        assert out["official_report"]["status"] == "Not listed"
        assert "does not list Moses Brown" in out["summary"] and "on track" not in out["summary"]
        assert ("Injury listing: Out (Rest)" in out["summary"]) is bool(injury)


def test_an_injury_on_espn_that_the_report_leaves_out_is_still_said(ask):
    knee = {"status": "Out", "type": "Knee", "detail": "", "return_date": "2027-01-15", "updated": "2026-12-20"}
    out = ask("Moses Brown", GSW, injury=knee, played=False)
    assert "does not list Moses Brown" in out["summary"] and "on track" not in out["summary"]
    assert "Injury listing: Out (Knee)" in out["summary"]


def test_a_team_that_has_not_filed_says_so(ask):
    out = ask("Donovan Mitchell", CLE, start="2026-12-24T00:00Z")
    assert out["official_report"]["status"] == "Not filed yet"
    assert "The Cleveland Cavaliers have not filed the NBA's official injury report for that game yet" in out["summary"]
    assert "ESPN lists no injury" in out["summary"] and "on track" not in out["summary"]


def test_a_game_the_report_does_not_cover_leaves_the_answer_as_it_was(ask):
    out = ask("Stephen Curry", GSW, start="2026-12-26T01:00Z")
    assert out["official_report"] is None and "official" not in out["summary"]


@pytest.mark.parametrize("files", [{}, {SLOT: _pdf([TITLE, HEADER, ALPHA, _row(210, "Gamma, Gus"), BETA])}])
def test_an_unread_report_is_named_and_never_reads_as_on_track(ask, files):
    out = ask("Stephen Curry", GSW, files=files)
    assert out["official_report"] is None and "official injury report" in out["unavailable"]
    assert "Could not read: official injury report." in out["summary"] and "on track" not in out["summary"]


#: Where each column starts in the real layout, from the header: a stray word goes just inside one.
_STARTS = {"date": 18, "time": 115, "matchup": 195, "team": 259, "player": 420, "status": 581, "reason": 661}


def _column(x):
    return next(name for name, start in reversed(_STARTS.items()) if x >= start)


def _changed_layouts(name, pages):
    """Each page set with one line moved, deleted, doubled, or given a stray word in an empty column."""
    for p, page in enumerate(pages):
        for i, (y, words) in enumerate(page):
            at = f"{name} page {p + 1} line {i}"
            rest = [*page[:i], *page[i + 1 :]]
            changed = {f"{at} deleted": rest, f"{at} doubled": [*page, (y, words)]}
            changed |= {f"{at} moved {dy}": [*rest, (y + dy, words)] for dy in (-6, -3, -1, -0.1, 0.1, 1, 3, 6)}
            for column in _STARTS.keys() - {_column(x) for x, _ in words} - {"reason"}:
                changed[f"{at} stray {column}"] = [*rest, (y, sorted([*words, (_STARTS[column] + 10, "Ghost")]))]
            for label, lines in changed.items():
                yield label, [*pages[:p], sorted(lines), *pages[p + 1 :]]


def _fuzzed():
    for name, pages in (("real", [PAGE_1, PAGE_2]), ("wrapped", [[TITLE, HEADER, *WRAPPED, _footer(1)]])):
        for label, changed in _changed_layouts(name, pages):
            yield label, pages, changed


#: Lines that are a whole valid row on their own: without them, the rest is still a report we know.
_WHOLE_ROW = {
    "real page 1 line 3 deleted",  # Sergio de Larrea
    "real page 1 line 7 deleted",  # the Golden State Warriors and Jimmy Butler III
    "real page 2 line 6 deleted",  # the Washington Wizards
    # the end of a reason cut by the page break: without it, the reason above reads as complete
    "real page 2 line 1 deleted",
}


def test_a_changed_real_layout_reads_the_same_or_not_at_all():
    differ = []
    for label, pages, changed in _fuzzed():
        before, after = _injury_report._parse(_pdf(*pages)), _injury_report._parse(_pdf(*changed))
        if after is not None and after != before and label not in _WHOLE_ROW:
            differ.append(label)
    assert differ == []


def test_a_page_without_text_ends_a_reason_cut_by_the_page_before():
    assert _injury_report._parse(_pdf([TITLE, HEADER, ALPHA], [], [TITLE, _row(89, reason="Ghost"), MORANT])) is None
    assert _injury_report._parse(_pdf([TITLE, HEADER, ALPHA], [TITLE, _row(89, reason="Rest"), MORANT]))[0][
        "players"
    ] == [{"name": "Ann Alpha", "status": "Out", "reason": "Hip Rest"}]


def test_not_yet_submitted_a_fraction_off_its_team_reads_the_same():
    cleveland = PAGE_2[5]
    shifted = [*PAGE_2[:5], (cleveland[0], cleveland[1][:-3]), (cleveland[0] + 0.1, NOT_FILED), *PAGE_2[6:]]
    assert _injury_report._parse(_pdf(PAGE_1, shifted)) == _injury_report._parse(_pdf(PAGE_1, PAGE_2))


GOLDEN_STATE = [*GAME[:3], (201, "DAL@GSW"), (265, "Golden"), (297, "State"), (320, "Warriors")]
GOOD = _pdf([TITLE, HEADER, _row(200, "Curry, Stephen", "Out", "Wrist", GOLDEN_STATE)])
BAD = _pdf([TITLE, HEADER, ALPHA, UNFILED, _row(270, "Beta, Bob", "Out", "Knee")])


def test_an_unreadable_newest_report_is_said_when_the_one_before_is_read(league):
    league({SLOT: BAD, EARLIER: GOOD})
    report, error = _injury_report.official_injury_report()
    assert report["published"] == "2026-12-22T11:15Z"
    assert error["message"] == UNREAD + "; read the one published 2026-12-22T11:15Z instead"
    league({SLOT: BAD})
    assert _injury_report.official_injury_report() == (None, {"error": True, "message": UNREAD})


@pytest.mark.parametrize("earlier", [GOOD, _pdf([TITLE, HEADER, ALPHA])])
def test_an_answer_from_the_report_before_says_the_newest_was_unread(ask, earlier):
    out = ask("Stephen Curry", GSW, files={SLOT: BAD, EARLIER: earlier})
    assert "official injury report" in out["unavailable"]
    assert "Could not read: official injury report." in out["summary"]
    if earlier is GOOD:
        assert out["official_report"]["published"] == "Tue, Dec 22, 3:15 AM PST"
