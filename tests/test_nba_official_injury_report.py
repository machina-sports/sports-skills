"""The NBA's official injury report, a PDF published every 15 minutes.

On December 22, 2026, ESPN listed no injury for Stephen Curry while the league's
report had him Questionable for that night's game.
"""

import datetime
import re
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


NOT_FILED = [(667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]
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


#: The widths of the font the report prints its table in, as every real report carries them.
CALIBRI = (
    "0 506 506 506 506 506 506 506 506 506 506 506 506 0 506 506 506 506 506 506 506 506 506 506 506 506 506 506 506 506 506 506 "
    "226 325 400 498 506 714 682 220 303 303 498 498 249 306 252 386 506 506 506 506 506 506 506 506 506 506 267 267 498 498 498 463 "
    "894 578 543 533 615 488 459 630 623 251 318 519 420 854 645 662 516 672 542 459 487 641 567 889 519 487 468 306 386 306 498 498 "
    "291 479 525 422 525 497 305 470 525 229 239 454 229 798 525 527 525 525 348 391 334 525 451 714 433 452 395 314 460 314 498 506 "
    "506 506 249 305 418 690 498 498 395 1038 459 338 866 506 468 506 506 249 249 418 418 498 498 905 450 705 391 338 849 506 395 487 "
    "226 325 498 506 498 506 498 498 392 834 402 512 498 306 506 394 338 498 335 334 291 549 585 252 307 246 422 512 636 671 675 463 "
    "578 578 578 578 578 578 763 533 488 488 488 488 251 251 251 251 624 645 662 662 662 662 662 498 663 641 641 641 641 487 516 527 "
    "479 479 479 479 479 479 772 422 497 497 497 497 229 229 229 229 525 525 527 527 527 527 527 498 529 525 525 525 525 452 525 452"
)


def _pdf(*pages, numbered=True):
    """The shape the league's file has: one compressed text stream for each page, among other streams.

    A page with text and no page number gets the one the league prints, unless ``numbered`` is false.
    """
    out = b"%PDF-1.4\n1 0 obj\nstream\n<?xpacket?>\nendstream\n"
    out += b"3 0 obj\n<<\n/Font\n<<\n/F1 4 0 R\n>>\n>>\nendobj\n"
    out += (
        b"4 0 obj\n<<\n/Type/Font\n/BaseFont/AAAAAA+Calibri\n/FirstChar 0\n/LastChar 255\n/Widths[%s]\n>>\nendobj\n"
        % CALIBRI.encode()
    )
    for number, lines in enumerate(pages, 1):
        if (
            numbered
            and lines
            and not any(words and words[0] == (398.5, "Page") or words[:1] == [(398, "Page")] for _, words in lines)
        ):
            lines = [*lines, (545.4, [(398.5, "Page"), (420.4, str(number)), (427.8, "of"), (438.3, str(len(pages)))])]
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


def test_a_file_without_the_known_columns_is_an_error_not_an_empty_pdf(league):
    league({SLOT: _pdf([TITLE, _footer(1)]), EARLIER: b"<html>moved</html>"})
    report, error = _injury_report.official_injury_report()
    assert report is None and "injury report" in error["message"]


def test_the_injury_list_carries_the_official_pdf(league, monkeypatch):
    league({SLOT: _pdf(PAGE_1, PAGE_2)})
    monkeypatch.setattr(_connector, "espn_request", lambda *a, **k: {"injuries": []})
    data = nba.get_injuries()["data"]
    assert data["official_report"]["teams"][1]["players"][1]["name"] == "Stephen Curry"
    monkeypatch.setattr(_injury_report, "_http_fetch", lambda *a, **k: (None, {"error": True, "message": "down"}))
    data = nba.get_injuries()["data"]
    assert data["official_report"] is None and data["teams"] == []
    assert data["warnings"] == ["Could not read the NBA's official injury report: down"]


GAME = [(24, "12/22/2026"), (121, "07:30"), (146, r"\(ET\)"), (201, "OKC@MEM")]
OKC = [(265.2, "Oklahoma"), (309.1, "City"), (326.8, "Thunder")]
#: Teams as the report prints them.
_OTHER = {
    "MEM": [(265, "Memphis"), (305, "Grizzlies")],
    "OKC": OKC,
    "GSW": [(265, "Golden"), (297, "State"), (320, "Warriors")],
    "DAL": [(265, "Dallas"), (292, "Mavericks")],
    "CLE": [(265, "Cleveland"), (318, "Cavaliers")],
    "WAS": [(265, "Washington"), (318, "Wizards")],
}


#: A name the column wraps, with its status centered between the two lines; a reason line that starts "Injury".
WRAPPED = [
    (273.3, [(426, "Gilgeous-Alexander,")]),
    (280.3, [*GAME, *OKC, (587, "Out"), (667, "Injury/Illness"), (722, "-"), (727, "Right"), (750, "Ankle")]),
    (287.3, [(426, "Shai")]),
    (500.7, [(667, "Injury/Illness"), (722, "-"), (727, "Right"), (750, "Hip")]),
    (507.7, [(426, "Holmgren,"), (470.9, "Chet"), (587, "Out")]),
    (514.7, [(667, "Injury"), (700, "Management")]),
]  # fmt: skip


#: The real report published 22 December 2026 at 9:45 AM Eastern, all five pages: every word where it is printed.
#: A two-line reason sits a line above and below its row; a team is on its first player's status line.
REAL = [
    [
        (62.0, [(288.1, "Injury"), (354.6, "Report:"), (437.3, "12/22/26"), (538.8, "09:45"), (601.5, "AM")]),
        (115.2, [(23.1, "Game"), (53.0, "Date"), (119.6, "Game"), (149.4, "Time"), (200.0, "Matchup"),
             (264.2, "Team"), (425.0, "Player"), (456.9, "Name"), (585.7, "Current"), (624.1, "Status"),
             (666.1, "Reason")]),
        (136.3, [(24.1, "12/22/2026"), (120.6, "07:00"), (145.8, r"\(ET\)"), (201.0, "TOR@WAS"), (265.2, "Toronto"),
             (300.3, "Raptors"), (426.0, "Barnes,"), (458.6, "Scottie"), (586.7, "Out"), (667.1, "Injury/Illness"),
             (721.8, "-"), (727.1, "Right"), (750.4, "Knee"), (773.1, "Strain")]),
        (158.3, [(426.0, "Bradley,"), (461.5, "Jaden"), (586.7, "Out"), (667.1, "G"), (675.6, "League"), (706.8, "-"),
             (712.1, "On"), (726.3, "Assignment")]),
        (180.3, [(426.0, "Jackson-"), (460.2, "Davis,"), (486.6, "Trayce"), (586.7, "Out"), (667.1, "Injury/Illness"),
             (721.8, "-"), (727.1, "Left"), (745.0, "Ankle"), (770.1, "Sprain")]),
        (202.4, [(426.0, "Leonard,"), (464.0, "Kawhi"), (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Left"), (745.0, "Knee"), (767.6, "Surgery")]),
        (224.4, [(426.0, "Poeltl,"), (454.1, "Jakob"), (586.7, "Questionable"), (667.1, "Injury/Illness"),
             (721.8, "-"), (727.1, "Right"), (750.4, "Oblique"), (784.6, "Strain")]),
        (247.4, [(265.2, "Washington"), (316.5, "Wizards"), (426.0, "Champagnie,"), (481.4, "Justin"), (586.7, "Out"),
             (667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"), (750.4, "Foot"), (771.2, "Surgery")]),
        (269.5, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"), (750.4, "Knee"), (773.1, "Contusion")]),
        (276.5, [(426.0, "Johnson,"), (464.1, "Tre"), (586.7, "Questionable")]),
        (283.5, [(667.1, "/"), (673.2, "Bone"), (696.4, "Bruise")]),
        (305.6, [(426.0, "Riley,"), (450.3, "Will"), (586.7, "Questionable"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Right"), (750.4, "Toe"), (767.8, "Soreness")]),
        (327.6, [(426.0, "Vukcevic,"), (466.4, "Tristan"), (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Left"), (745.0, "Hip"), (761.0, "Impingement")]),
        (349.6, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "ACL"), (762.5, "Repair"),
             (791.0, "/")]),
        (356.7, [(426.0, "Watkins,"), (463.8, "Jamir"), (586.7, "Out")]),
        (363.7, [(667.1, "Surgery")]),
        (386.7, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"), (750.4, "Knee")]),
        (393.7, [(120.6, "08:00"), (145.8, r"\(ET\)"), (201.0, "DET@OKC"), (265.2, "Detroit"), (296.4, "Pistons"),
             (426.0, "Cunningham,"), (482.1, "Cade"), (586.7, "Out")]),
        (400.8, [(667.1, "Tendinopathy")]),
        (422.8, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"), (750.4, "Hamstring"), (794.7, "Injury")]),
        (429.8, [(426.0, "Duren,"), (455.9, "Jalen"), (586.7, "Out")]),
        (436.8, [(667.1, "Management")]),
        (458.9, [(426.0, "Jones,"), (453.3, "Isaac"), (586.7, "Out"), (667.1, "G"), (675.6, "League"), (706.8, "-"),
             (712.1, "Two-"), (732.5, "Way")]),
        (480.9, [(426.0, "Onyenso,"), (466.5, "Ugonna"), (586.7, "Out"), (667.1, "G"), (675.6, "League"),
             (706.8, "-"), (712.1, "Two-"), (732.5, "Way")]),
        (502.9, [(426.0, "Prince,"), (456.1, "Taurean"), (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Right"), (750.4, "Knee")]),
        (545.4, [(398.5, "Page"), (420.4, "1"), (427.8, "of"), (438.3, "5")]),
    ],
    [
        (62.0, [(288.1, "Injury"), (354.6, "Report:"), (437.3, "12/22/26"), (538.8, "09:45"), (601.5, "AM")]),
        (87.9, [(667.1, "Arthroscopy")]),
        (111.0, [(265.2, "Oklahoma"), (309.1, "City"), (326.8, "Thunder"), (426.0, "Caruso,"), (458.8, "Alex"),
             (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Ankle"),
             (770.1, "Sprain")]),
        (133.0, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"), (750.4, "Knee/"), (776.9, "Injury")]),
        (140.0, [(426.0, "Holmgren,"), (470.9, "Chet"), (586.7, "Out")]),
        (147.0, [(667.1, "Recovery")]),
        (169.1, [(426.0, "Mitchell,"), (464.0, "Ajay"), (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Left"), (745.0, "Torn"), (766.1, "ACL/"), (787.5, "MCL")]),
        (191.1, [(426.0, "Sorber,"), (457.8, "Thomas"), (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Right"), (750.4, "Knee"), (773.1, "Surgery")]),
        (213.2, [(426.0, "Wallace,"), (463.0, "Cason"), (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Left"), (745.0, "Shoulder"), (783.6, "Surgery")]),
        (235.2, [(426.0, "Williams,"), (465.5, "Jalen"), (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Left"), (745.0, "Ankle"), (770.1, "Surgery")]),
        (257.2, [(426.0, "Williams,"), (465.5, "Jaylin"), (586.7, "Questionable"), (667.1, "Injury/Illness"),
             (721.8, "-"), (727.1, "Low"), (746.0, "Back"), (767.3, "Spasms")]),
        (280.3, [(120.6, "10:30"), (145.8, r"\(ET\)"), (201.0, "DAL@GSW"), (265.2, "Dallas"), (291.7, "Mavericks"),
             (426.0, "Biberovic,"), (468.5, "Tarik"), (586.7, "Doubtful"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Right"), (750.4, "Heel"), (771.1, "Bursitis")]),
        (302.3, [(426.0, "de"), (438.5, "Larrea,"), (469.0, "Sergio"), (586.7, "Probable"), (667.1, "Injury/Illness"),
             (721.8, "-"), (727.1, "Right"), (750.4, "Knee"), (773.1, "Sprain")]),
        (324.3, [(426.0, "Howard,"), (462.9, "Jett"), (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Right"), (750.4, "Knee"), (773.1, "Sprain")]),
        (346.4, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Knee"), (767.6, "Injury")]),
        (353.4, [(426.0, "Irving,"), (453.5, "Kyrie"), (586.7, "Out")]),
        (360.4, [(667.1, "Management")]),
        (382.5, [(426.0, "Lawal,"), (454.0, "Tobi"), (586.7, "Questionable"), (667.1, "G"), (675.6, "League"),
             (706.8, "-"), (712.1, "Two-"), (732.5, "Way")]),
        (404.5, [(426.0, "Lively"), (451.0, "II,"), (460.8, "Dereck"), (586.7, "Out"), (667.1, "Injury/Illness"),
             (721.8, "-"), (727.1, "Right"), (750.4, "Foot"), (771.2, "Surgery")]),
        (426.5, [(426.0, "Marshall,"), (466.1, "Naji"), (586.7, "Questionable"), (667.1, "Injury/Illness"),
             (721.8, "-"), (727.1, "Right"), (750.4, "Shoulder"), (789.1, "Stinger")]),
        (448.6, [(426.0, "Martin,"), (458.5, "Caleb"), (586.7, "Available"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Right"), (750.4, "Thumb"), (781.3, "Splint")]),
        (470.6, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Fourth"), (774.4, "Finger")]),
        (477.6, [(426.0, "Washington,"), (479.7, "P.J."), (586.7, "Out")]),
        (484.6, [(667.1, "Sprain")]),
        (507.7, [(265.2, "Golden"), (296.9, "State"), (320.2, "Warriors"), (426.0, "Butler"), (453.0, "III,"),
             (465.4, "Jimmy"), (586.7, "Out"), (667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"),
             (750.4, "ACL"), (768.0, "Repair"), (796.5, "/")]),
        (545.4, [(398.5, "Page"), (420.4, "2"), (427.8, "of"), (438.3, "5")]),
    ],
    [
        (62.0, [(288.1, "Injury"), (354.6, "Report:"), (437.3, "12/22/26"), (538.8, "09:45"), (601.5, "AM")]),
        (88.9, [(667.1, "Surgery")]),
        (111.0, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"), (750.4, "Elbow"), (777.5, "Injury")]),
        (118.0, [(426.0, "Curry,"), (452.8, "Stephen"), (586.7, "Questionable")]),
        (125.0, [(667.1, "Management")]),
        (147.0, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Abdominal"), (791.4, "Injury")]),
        (154.1, [(426.0, "Green,"), (455.7, "Draymond"), (586.7, "Questionable")]),
        (161.1, [(667.1, "Management")]),
        (183.1, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Bilateral"), (763.1, "Low"), (782.0, "Back")]),
        (190.1, [(426.0, "Horford,"), (462.8, "Al"), (586.7, "Questionable")]),
        (197.1, [(667.1, "Injury"), (692.8, "Management")]),
        (219.2, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Knee"), (767.6, "Injury")]),
        (226.2, [(426.0, "Melton,"), (460.4, "De'Anthony"), (586.7, "Questionable")]),
        (233.2, [(667.1, "Management")]),
        (255.3, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Patellar"), (778.4, "Tendon")]),
        (262.3, [(426.0, "Moody,"), (459.6, "Moses"), (586.7, "Out")]),
        (269.3, [(667.1, "Repair"), (695.6, "/"), (701.7, "Surgery")]),
        (291.3, [(426.0, "Payton"), (456.6, "II,"), (466.4, "Gary"), (586.7, "Questionable"),
             (667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Ankle"), (770.1, "Sprain")]),
        (313.4, [(426.0, "Porzingis,"), (467.1, "Kristaps"), (586.7, "Out"), (667.1, "Not"), (684.4, "With"),
             (706.5, "Team")]),
        (336.4, [(24.1, "12/23/2026"), (120.6, "07:00"), (145.8, r"\(ET\)"), (201.0, "CHA@ORL"), (265.2, "Charlotte"),
             (305.6, "Hornets"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (359.5, [(265.2, "Orlando"), (300.5, "Magic"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (382.5, [(201.0, "CLE@WAS"), (265.2, "Cleveland"), (307.2, "Cavaliers"), (667.1, "NOT"), (687.3, "YET"),
             (704.2, "SUBMITTED")]),
        (405.5, [(265.2, "Washington"), (316.5, "Wizards"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (428.6, [(201.0, "DET@ATL"), (265.2, "Detroit"), (296.4, "Pistons"), (667.1, "NOT"), (687.3, "YET"),
             (704.2, "SUBMITTED")]),
        (451.6, [(265.2, "Atlanta"), (297.1, "Hawks"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (474.6, [(120.6, "07:30"), (145.8, r"\(ET\)"), (201.0, "CHI@MIA"), (265.2, "Chicago"), (299.4, "Bulls"),
             (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (497.7, [(265.2, "Miami"), (293.4, "Heat"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (545.4, [(398.5, "Page"), (420.4, "3"), (427.8, "of"), (438.3, "5")]),
    ],
    [
        (62.0, [(288.1, "Injury"), (354.6, "Report:"), (437.3, "12/22/26"), (538.8, "09:45"), (601.5, "AM")]),
        (90.9, [(201.0, "HOU@PHI"), (265.2, "Houston"), (302.1, "Rockets"), (667.1, "NOT"), (687.3, "YET"),
             (704.2, "SUBMITTED")]),
        (114.0, [(265.2, "Philadelphia"), (317.4, "76ers"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (137.0, [(201.0, "POR@BOS"), (265.2, "Portland"), (302.4, "Trail"), (322.4, "Blazers"), (667.1, "NOT"),
             (687.3, "YET"), (704.2, "SUBMITTED")]),
        (160.0, [(265.2, "Boston"), (296.0, "Celtics"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (183.1, [(201.0, "SAS@BKN"), (265.2, "San"), (282.1, "Antonio"), (316.9, "Spurs"), (667.1, "NOT"),
             (687.3, "YET"), (704.2, "SUBMITTED")]),
        (206.1, [(265.2, "Brooklyn"), (303.6, "Nets"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (229.2, [(201.0, "UTA@NYK"), (265.2, "Utah"), (287.3, "Jazz"), (667.1, "NOT"), (687.3, "YET"),
             (704.2, "SUBMITTED")]),
        (252.2, [(265.2, "New"), (286.1, "York"), (306.5, "Knicks"), (667.1, "NOT"), (687.3, "YET"),
             (704.2, "SUBMITTED")]),
        (275.2, [(120.6, "08:00"), (145.8, r"\(ET\)"), (201.0, "MIN@MIL"), (265.2, "Minnesota"),
             (311.2, "Timberwolves"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (298.3, [(265.2, "Milwaukee"), (312.3, "Bucks"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (321.3, [(201.0, "OKC@NOP"), (265.2, "Oklahoma"), (309.1, "City"), (326.8, "Thunder"), (667.1, "NOT"),
             (687.3, "YET"), (704.2, "SUBMITTED")]),
        (344.3, [(265.2, "New"), (286.1, "Orleans"), (319.7, "Pelicans"), (667.1, "NOT"), (687.3, "YET"),
             (704.2, "SUBMITTED")]),
        (367.4, [(201.0, "TOR@MEM"), (265.2, "Toronto"), (300.3, "Raptors"), (667.1, "NOT"), (687.3, "YET"),
             (704.2, "SUBMITTED")]),
        (390.4, [(265.2, "Memphis"), (305.7, "Grizzlies"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (413.5, [(120.6, "09:00"), (145.8, r"\(ET\)"), (201.0, "IND@PHX"), (265.2, "Indiana"), (297.7, "Pacers"),
             (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (436.5, [(265.2, "Phoenix"), (300.1, "Suns"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (459.5, [(120.6, "10:00"), (145.8, r"\(ET\)"), (201.0, "DAL@SAC"), (265.2, "Dallas"), (291.7, "Mavericks"),
             (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (482.6, [(265.2, "Sacramento"), (316.2, "Kings"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (505.6, [(201.0, "DEN@LAL"), (265.2, "Denver"), (296.9, "Nuggets"), (667.1, "NOT"), (687.3, "YET"),
             (704.2, "SUBMITTED")]),
        (545.4, [(398.5, "Page"), (420.4, "4"), (427.8, "of"), (438.3, "5")]),
    ],
    [
        (62.0, [(288.1, "Injury"), (354.6, "Report:"), (437.3, "12/22/26"), (538.8, "09:45"), (601.5, "AM")]),
        (90.9, [(265.2, "Los"), (280.9, "Angeles"), (315.1, "Lakers"), (667.1, "NOT"), (687.3, "YET"),
             (704.2, "SUBMITTED")]),
        (114.0, [(120.6, "10:30"), (145.8, r"\(ET\)"), (201.0, "GSW@LAC"), (265.2, "Golden"), (296.9, "State"),
             (320.2, "Warriors"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (137.0, [(265.2, "LA"), (277.5, "Clippers"), (667.1, "NOT"), (687.3, "YET"), (704.2, "SUBMITTED")]),
        (545.4, [(398.5, "Page"), (420.4, "5"), (427.8, "of"), (438.3, "5")]),
    ],
]  # fmt: skip

#: What the real report says: every team, in its order, and every player.
REAL_TEAMS = [
    (
        "Toronto Raptors",
        "TOR@WAS",
        True,
        [
            ("Scottie Barnes", "Out", "Right Knee Strain"),
            ("Jaden Bradley", "Out", "G League - On Assignment"),
            ("Trayce Jackson-Davis", "Out", "Left Ankle Sprain"),
            ("Kawhi Leonard", "Out", "Left Knee Surgery"),
            ("Jakob Poeltl", "Questionable", "Right Oblique Strain"),
        ],
    ),
    (
        "Washington Wizards",
        "TOR@WAS",
        True,
        [
            ("Justin Champagnie", "Out", "Right Foot Surgery"),
            ("Tre Johnson", "Questionable", "Right Knee Contusion / Bone Bruise"),
            ("Will Riley", "Questionable", "Right Toe Soreness"),
            ("Tristan Vukcevic", "Out", "Left Hip Impingement"),
            ("Jamir Watkins", "Out", "Left ACL Repair / Surgery"),
        ],
    ),
    (
        "Detroit Pistons",
        "DET@OKC",
        True,
        [
            ("Cade Cunningham", "Out", "Right Knee Tendinopathy"),
            ("Jalen Duren", "Out", "Right Hamstring Injury Management"),
            ("Isaac Jones", "Out", "G League - Two-Way"),
            ("Ugonna Onyenso", "Out", "G League - Two-Way"),
            ("Taurean Prince", "Out", "Right Knee Arthroscopy"),
        ],
    ),
    (
        "Oklahoma City Thunder",
        "DET@OKC",
        True,
        [
            ("Alex Caruso", "Out", "Left Ankle Sprain"),
            ("Chet Holmgren", "Out", "Right Knee/ Injury Recovery"),
            ("Ajay Mitchell", "Out", "Left Torn ACL/ MCL"),
            ("Thomas Sorber", "Out", "Right Knee Surgery"),
            ("Cason Wallace", "Out", "Left Shoulder Surgery"),
            ("Jalen Williams", "Out", "Left Ankle Surgery"),
            ("Jaylin Williams", "Questionable", "Low Back Spasms"),
        ],
    ),
    (
        "Dallas Mavericks",
        "DAL@GSW",
        True,
        [
            ("Tarik Biberovic", "Doubtful", "Right Heel Bursitis"),
            ("Sergio de Larrea", "Probable", "Right Knee Sprain"),
            ("Jett Howard", "Out", "Right Knee Sprain"),
            ("Kyrie Irving", "Out", "Left Knee Injury Management"),
            ("Tobi Lawal", "Questionable", "G League - Two-Way"),
            ("Dereck Lively II", "Out", "Right Foot Surgery"),
            ("Naji Marshall", "Questionable", "Right Shoulder Stinger"),
            ("Caleb Martin", "Available", "Right Thumb Splint"),
            ("P.J. Washington", "Out", "Left Fourth Finger Sprain"),
        ],
    ),
    (
        "Golden State Warriors",
        "DAL@GSW",
        True,
        [
            ("Jimmy Butler III", "Out", "Right ACL Repair / Surgery"),
            ("Stephen Curry", "Questionable", "Right Elbow Injury Management"),
            ("Draymond Green", "Questionable", "Left Abdominal Injury Management"),
            ("Al Horford", "Questionable", "Bilateral Low Back Injury Management"),
            ("De'Anthony Melton", "Questionable", "Left Knee Injury Management"),
            ("Moses Moody", "Out", "Left Patellar Tendon Repair / Surgery"),
            ("Gary Payton II", "Questionable", "Left Ankle Sprain"),
            ("Kristaps Porzingis", "Out", "Not With Team"),
        ],
    ),
    ("Charlotte Hornets", "CHA@ORL", False, []),
    ("Orlando Magic", "CHA@ORL", False, []),
    ("Cleveland Cavaliers", "CLE@WAS", False, []),
    ("Washington Wizards", "CLE@WAS", False, []),
    ("Detroit Pistons", "DET@ATL", False, []),
    ("Atlanta Hawks", "DET@ATL", False, []),
    ("Chicago Bulls", "CHI@MIA", False, []),
    ("Miami Heat", "CHI@MIA", False, []),
    ("Houston Rockets", "HOU@PHI", False, []),
    ("Philadelphia 76ers", "HOU@PHI", False, []),
    ("Portland Trail Blazers", "POR@BOS", False, []),
    ("Boston Celtics", "POR@BOS", False, []),
    ("San Antonio Spurs", "SAS@BKN", False, []),
    ("Brooklyn Nets", "SAS@BKN", False, []),
    ("Utah Jazz", "UTA@NYK", False, []),
    ("New York Knicks", "UTA@NYK", False, []),
    ("Minnesota Timberwolves", "MIN@MIL", False, []),
    ("Milwaukee Bucks", "MIN@MIL", False, []),
    ("Oklahoma City Thunder", "OKC@NOP", False, []),
    ("New Orleans Pelicans", "OKC@NOP", False, []),
    ("Toronto Raptors", "TOR@MEM", False, []),
    ("Memphis Grizzlies", "TOR@MEM", False, []),
    ("Indiana Pacers", "IND@PHX", False, []),
    ("Phoenix Suns", "IND@PHX", False, []),
    ("Dallas Mavericks", "DAL@SAC", False, []),
    ("Sacramento Kings", "DAL@SAC", False, []),
    ("Denver Nuggets", "DEN@LAL", False, []),
    ("Los Angeles Lakers", "DEN@LAL", False, []),
    ("Golden State Warriors", "GSW@LAC", False, []),
    ("LA Clippers", "GSW@LAC", False, []),
]


def _read(teams):
    return teams and [
        (
            team["team"],
            team["game"],
            team["submitted"],
            [(p["name"], p["status"], p["reason"]) for p in team["players"]],
        )
        for team in teams
    ]


def test_the_real_report_of_22_december_reads_whole():
    teams = _injury_report._parse(_pdf(*REAL))
    assert (len(teams), sum(len(team["players"]) for team in teams)) == (36, 39)
    assert _read(teams) == REAL_TEAMS
    assert {team["game_date"] for team in teams[:6]} == {"2026-12-22"}
    assert {team["game_date"] for team in teams[6:]} == {"2026-12-23"}


def test_a_wrapped_name_keeps_its_status_and_a_reason_line_may_start_with_injury():
    teams = _injury_report._parse(_pdf([TITLE, HEADER, *WRAPPED]))
    assert teams[0]["players"] == [
        {"name": "Shai Gilgeous-Alexander", "status": "Out", "reason": "Right Ankle"},
        {"name": "Chet Holmgren", "status": "Out", "reason": "Right Hip Injury Management"},
    ]


def test_the_rest_of_a_cut_reason_stays_with_the_player_before_the_page_break():
    page_2 = [
        TITLE,
        (87.9, [(667, "Fracture")]),
        (111.0, [(265, "Memphis"), (305, "Grizzlies"), (426, "Morant,"), (458, "Ja"), (587, "Questionable"),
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
    pdf = _pdf([TITLE, HEADER, *lines])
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
    """Ann Alpha wrapped as the real layout wraps a cell: a line above and below her team and status."""
    return [
        _row(193, "Alpha,", reason=first),
        _row(200, status="Out", start=[*GAME, *OKC]),
        _row(207, "Ann", reason=second),
    ]


def _players(*pages):
    teams = _injury_report._parse(_pdf([TITLE, HEADER, *pages[0]], *([TITLE, *page] for page in pages[1:])))
    return teams and [player for team in teams for player in team["players"]]


@pytest.mark.parametrize(
    "pages, players",
    [
        # reasons that wrap above and below their row's status, next to each other
        (
            [[*_wrapped("Ankle", "Right"), _row(213, reason="Left"), BETA, _row(227, reason="Hip")]],
            [("Ann Alpha", "Right Ankle"), ("Bob Beta", "Left Hip")],
        ),
        # a page that opens with the end of the previous reason, then a row whose reason wraps around it
        (
            [[ALPHA], [_row(80, reason="Fracture"), _row(93, reason="Right"), _row(100, "Beta, Bob", "Out"),
                       _row(107, reason="Ankle")]],
            [("Ann Alpha", "Hip Fracture"), ("Bob Beta", "Right Ankle")],
        ),
        # reason lines that read like the report's title, page number and column header
        ([_wrapped("Game time decision")], [("Ann Alpha", "Hip Game time decision")]),
        ([_wrapped("Injury Report: pending")], [("Ann Alpha", "Hip Injury Report: pending")]),
        ([_wrapped("Page 2 of 5")], [("Ann Alpha", "Hip Page 2 of 5")]),
        ([[ALPHA, _row(213, reason="Left"), BETA, _row(227, reason="Page 2 of 5")]],
         [("Ann Alpha", "Hip"), ("Bob Beta", "Left Page 2 of 5")]),
        ([[ALPHA, _row(213, reason="Injury Report: pending"), BETA, _row(227, reason="Hip")]],
         [("Ann Alpha", "Hip"), ("Bob Beta", "Injury Report: pending Hip")]),
        ([_wrapped("Game Time Decision")], [("Ann Alpha", "Hip Game Time Decision")]),
        ([_wrapped("Time Decision", "Game")], [("Ann Alpha", "Game Time Decision")]),
        # a page that opens with the end of the previous reason above a team that has not filed
        ([[(178, [*GAME, *OKC, *NOT_FILED]), _row(200, "Morant, Ja", "Out", "Hip", _OTHER["MEM"])],
          [_row(90, reason="Fracture"), (110, [*CAVS, *NOT_FILED])]], [("Ja Morant", "Hip Fracture")]),
        # a line under that team is no rest of a reason, even where it could be on a page without it
        ([[(178, [*GAME, *OKC, *NOT_FILED]), _row(200, "Morant, Ja", "Out", "Hip", _OTHER["MEM"])],
          [(88, [*CAVS, *NOT_FILED]), _row(103, "Beta,", reason="Right"), _row(110, status="Out", start=WIZ),
           _row(117, "Bob", reason="Ankle")]],
         [("Ja Morant", "Hip"), ("Bob Beta", "Right Ankle")]),
        # "NOT YET SUBMITTED" a fraction off its team's line still marks that team
        ([[ALPHA, (222, [*_OTHER["MEM"], *NOT_FILED]), (245, CAVS), (245.1, NOT_FILED)]], [("Ann Alpha", "Hip")]),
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
        [[ALPHA, _row(230, "Beta, Bob", "Out", "Hip", [(24, "12/23/2026"), *_OTHER["MEM"]])]],
        [[ALPHA], [_row(120, "Beta, Bob", "Out", "Ankle", [(24, "12/23/2026"), *_OTHER["MEM"]])]],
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
        # a line near a page's first row but not one line pitch from it
        [[ALPHA], [_row(96, reason="Fracture"), MORANT]],
        # a wrapped reason not one line pitch from its row
        [[ALPHA, _row(203.5, reason="Left")]],
        [[_row(196.5, reason="Left"), ALPHA]],
        # a status or team outside the known list, a team not in its game, a team twice, a game with one team
        [[_row(200, "Alpha, Ann", "Ghost", "Hip", [*GAME, *OKC])]],
        [[_row(200, "Alpha, Ann", "Out", "Hip", [*GAME, (265, "Ghost")])]],
        [[_row(200, "Alpha, Ann", "Out", "Hip", [*GAME, *_OTHER["GSW"]])]],
        [[ALPHA, _row(222, "Beta, Bob", "Out", "Knee", OKC)]],
        [
            [
                ALPHA,
                _row(222, "Beta, Bob", "Out", "Knee", _OTHER["MEM"]),
                _row(244, "Cy, Gus", "Out", "Knee", _OTHER["MEM"]),
            ]
        ],
        # a game cell not in the report's form
        [[_row(200, "Alpha, Ann", "Out", "Hip", [*GAME[:1], (121, "7:30"), *GAME[2:], *OKC])]],
        [[_row(200, "Alpha, Ann", "Out", "Hip", [(24, "12/22/26"), *GAME[1:], *OKC])]],
        # lines centered on a row but not one line pitch apart, and the rest of a cut reason in two blocks
        [[_row(192, reason="Left"), _row(200, "Alpha, Ann", "Out", start=[*GAME, *OKC]), _row(208, reason="Knee")]],
        [[_row(196.5, reason="Left"), _row(200, "Alpha, Ann", "Out", start=[*GAME, *OKC]), _row(203.5, reason="Knee")]],
        [[ALPHA], [_row(80, reason="Fracture"), _row(90, reason="More"), MORANT]],
        # a wrapped name across a team's row, and a reason line of one team joining another team's row
        [
            [
                _row(193, "Alpha,"),
                _row(200, status="Out", reason="Hip", start=[*GAME, *OKC]),
                (203.5, [*_OTHER["MEM"], *NOT_FILED]),
                _row(207, "Ann"),
            ]
        ],
        [
            [
                _row(193, reason="Left"),
                _row(200, "Alpha, Ann", "Out", start=[*GAME, *OKC]),
                _row(207, reason="Knee", start=_OTHER["MEM"]),
            ]
        ],
        # a wrapped name without the comma on its first line, or not centered on its status
        [[_row(193, "Smith"), _row(200, status="Out", reason="Hip", start=[*GAME, *OKC]), _row(207, "Jones, Ann")]],
        [[_row(193, "Alpha,"), _row(200, "Ann", "Out", "Hip", [*GAME, *OKC])]],
        # a reason line as near the row below as the row above
        [
            [
                _row(193, reason="Left"),
                _row(200, "Alpha, Ann", "Out", start=[*GAME, *OKC]),
                _row(207, reason="Knee"),
                _row(214, "Beta, Bob", "Out", "Hip"),
            ]
        ],
    ],
)
def test_a_line_the_layout_does_not_place_makes_the_report_unreadable(pages):
    assert _players(*pages) is None


def test_a_game_may_list_only_one_of_its_teams():
    # a team with nothing to report is not listed: real reports have games with one team
    teams = _injury_report._parse(_pdf([TITLE, HEADER, ALPHA, UNFILED]))
    assert [(team["team"], team["game"], team["submitted"]) for team in teams] == [
        ("Oklahoma City Thunder", "OKC@MEM", True),
        ("Cleveland Cavaliers", "CLE@WAS", False),
    ]


GSW = {"id": "9", "name": "Golden State Warriors", "abbreviation": "GS"}
CLE = {"id": "5", "name": "Cleveland Cavaliers", "abbreviation": "CLE"}


@pytest.fixture
def ask(league, monkeypatch):
    def run(name, team, start="2026-12-23T03:30Z", injury=None, files=None, played=True, status="not_started"):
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
        monkeypatch.setattr(_espn_player, "espn_summary", lambda *a: None)
        schedule = {
            "last_game": game("401", "2026-12-21T01:00Z", "closed"),
            "next_game": game("402", start, status),
        }
        monkeypatch.setattr(nba, "_get_team_schedule", lambda *a: schedule)
        return nba.get_player_status(player_name=name, timezone="America/Los_Angeles")["data"]

    return run


def _report_rows(*names):
    rows = [
        (120 + i * 30, [(426, name), (587, "Questionable" if i else "Out"), (667, "Ankle")])
        for i, name in enumerate(names)
    ]
    rows[0][1][:0] = [(24, "12/22/2026"), (201, "DAL@GSW"), (265, GSW["name"])]
    return {SLOT: _pdf([TITLE, HEADER, *rows])}


@pytest.mark.parametrize(
    "espn, report",
    [
        ("PJ Washington", "Washington, P.J."),
        ("AJ Green", "Green, A. J."),
        ("P.J. Washington", "Washington, PJ"),
        ("Jimmy Butler", "Butler III, Jimmy"),
        ("Michael Porter, Jr.", "Porter Jr., Michael"),
        ("Royce O’Neale", "ONeale, Royce"),
        ("Jean Luc Smith", "Smith, Jean-Luc"),
    ],
)
def test_report_matches_a_unique_player_across_name_variants(ask, espn, report):
    out = ask(espn, GSW, files=_report_rows(report))
    assert out["official_report"]["status"] == "Out"
    assert out["official_report"]["reason"] == "Ankle"


@pytest.mark.parametrize(
    "espn, rows",
    [
        ("Gary Payton", ["Payton II, Gary", "Payton, Gary"]),
        ("Gary Payton II", ["Payton, Gary"]),
        ("Gary Payton II", ["Payton III, Gary"]),
    ],
)
def test_report_does_not_guess_between_generations(ask, espn, rows):
    out = ask(espn, GSW, files=_report_rows(*rows))
    assert out["official_report"]["status"] == "Ambiguous name"
    assert "could not match" in out["summary"] and "does not list" not in out["summary"]


def test_explicit_generation_selects_the_one_matching_row(ask):
    files = _report_rows("Payton, Gary", "Payton II, Gary")
    out = ask("Gary Payton II", GSW, files=files)
    assert out["official_report"]["status"] == "Questionable"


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


def test_the_official_listing_still_counts_once_the_game_has_started(ask):
    out = ask("Stephen Curry", GSW, status="live")
    assert out["official_report"]["status"] == "Questionable"
    assert "Playing now" in out["summary"] and "lists Stephen Curry as Questionable" in out["summary"]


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
    layouts = (
        ("real", [PAGE_1, PAGE_2]),
        ("wrapped", [[TITLE, HEADER, *WRAPPED]]),
        ("22 December", REAL),
    )
    for name, pages in layouts:
        for label, changed in _changed_layouts(name, pages):
            yield label, pages, changed


def _handed_on(teams, before, reason):
    """``teams`` with the end of a deleted row's reason given to the row ``before`` it, as many words as it may be."""
    words = reason.split()
    for cut in range(1, len(words)):
        end = " ".join(words[cut:])
        yield [
            {
                **team,
                "players": [{**p, "reason": f"{p['reason']} {end}"} if p is before else p for p in team["players"]],
            }
            for team in teams
        ]


def _losses(teams):
    """What a report can lose when one line is deleted and the rest still reads as a known report."""
    rows = [player for team in teams for player in team["players"]]
    for t, team in enumerate(teams):
        for p, player in enumerate(team["players"]):
            # a whole row: the rest is that report without the player; when the row went on from the page
            # before, the end of its reason reads as the end of the row above
            left = [*teams[:t], {**team, "players": team["players"][:p] + team["players"][p + 1 :]}, *teams[t + 1 :]]
            yield left
            above = rows.index(player)
            if above:
                yield from _handed_on(left, rows[above - 1], player["reason"])
            words = player["reason"].split()
            for cut in range(1, len(words)):
                # the end of a reason cut by the page break: the reason above reads as complete
                shorter = {**player, "reason": " ".join(words[:cut])}
                players = [*team["players"][:p], shorter, *team["players"][p + 1 :]]
                yield [*teams[:t], {**team, "players": players}, *teams[t + 1 :]]
        if not team["players"]:
            # a whole team row without players: a game may list one team
            yield [*teams[:t], *teams[t + 1 :]]
        elif t and teams[t - 1]["game"] == team["game"]:
            # a team's first row: the team's other rows read as rows of the team above it in its game
            first = team["players"][0]
            merged = {**teams[t - 1], "players": teams[t - 1]["players"] + team["players"][1:]}
            left = [*teams[: t - 1], merged, *teams[t + 1 :]]
            yield left
            if rows.index(first):
                yield from _handed_on(left, rows[rows.index(first) - 1], first["reason"])


def test_a_changed_real_layout_reads_the_same_or_not_at_all():
    differ = []
    for label, pages, changed in _fuzzed():
        before, after = _injury_report._parse(_pdf(*pages)), _injury_report._parse(_pdf(*changed))
        if after is None or after == before:
            continue
        if not (label.endswith(" deleted") and after in list(_losses(before))):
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


#: The real report of 3 June 2026 at 6:30 PM Eastern, a Finals game, as printed: one game, and only one of its teams.
FINALS = [
    (62.0, [(289.1, 'Injury'), (355.6, 'Report:'), (438.3, '06/03/26'), (539.8, '06:30'), (602.5, 'PM')]),
    (115.2, [(23.1, 'Game'), (53.0, 'Date'), (119.6, 'Game'), (149.4, 'Time'), (200.0, 'Matchup'), (264.2, 'Team'),
             (425.0, 'Player'), (456.9, 'Name'), (585.7, 'Current'), (624.1, 'Status'), (666.1, 'Reason')]),
    (136.3, [(667.1, 'Injury/Illness'), (721.8, '-'), (727.1, 'Right'), (750.4, 'Hand;'), (776.9, 'Fractured')]),
    (143.3, [(24.1, '06/03/2026'), (120.6, '08:30'), (145.8, r"\(ET\)"), (201.0, 'NYK@SAS'), (265.2, 'New'),
             (286.1, 'York'), (306.5, 'Knicks'), (426.0, 'Robinson,'), (468.7, 'Mitchell'), (586.7, 'Questionable')]),
    (150.3, [(667.1, 'Right'), (690.4, '5th'), (706.3, 'Metacarpal')]),
    (545.4, [(398.5, 'Page'), (420.4, '1'), (427.8, 'of'), (438.3, '1')]),
]  # fmt: skip
#: Page 2 of the real report of 14 November 2026 at 5:30 PM Eastern: Cleveland's rows as printed, among them
#: "Udeh, Jr., Ernest". The report prints the date, time and matchup of their game on page 1; here they are on
#: the team's line, where a game's first line has them, and the page's rows of the game before are left out.
CLEVELAND = [
    (135.0, [(667.1, 'Injury/Illness'), (721.8, '-'), (727.1, 'Right'), (750.4, 'Knee'), (773.1, 'Injury')]),
    (142.0, [(24.1, '11/14/2026'), (120.6, '07:30'), (145.8, r"\(ET\)"), (201.0, 'DAL@CLE'), (265.2, 'Cleveland'), (307.2, 'Cavaliers'), (426.0, 'Allen,'), (451.3, 'Jarrett'),
             (586.7, 'Questionable')]),
    (149.0, [(667.1, 'Management')]),
    (171.1, [(667.1, 'Injury/Illness'), (721.8, '-'), (727.1, 'Left'), (745.0, 'Lower'), (772.3, 'Leg/Calf')]),
    (178.1, [(426.0, 'Harden,'), (460.7, 'James'), (586.7, 'Questionable')]),
    (185.1, [(667.1, 'Tightness')]),
    (207.2, [(667.1, 'Injury/Illness'), (721.8, '-'), (727.1, 'Right'), (750.4, 'Elbow'), (777.5, 'Injury')]),
    (214.2, [(426.0, 'Merrill,'), (458.1, 'Sam'), (586.7, 'Out')]),
    (221.2, [(667.1, 'Management')]),
    (243.2, [(667.1, 'Injury/Illness'), (721.8, '-'), (727.1, 'Left'), (745.0, 'Knee')]),
    (250.2, [(426.0, 'Mitchell,'), (464.0, 'Donovan'), (586.7, 'Questionable')]),
    (257.3, [(667.1, 'Contusion/Injury'), (737.8, 'Management')]),
    (279.3, [(426.0, 'Mobley,'), (461.6, 'Evan'), (586.7, 'Out'), (667.1, 'Injury/Illness'), (721.8, '-'),
             (727.1, 'Left'), (745.0, 'Great'), (770.1, 'Toe'), (787.5, 'Sprain')]),
    (301.3, [(667.1, 'Injury/Illness'), (721.8, '-'), (727.1, 'Low'), (746.0, 'Back'), (767.3, 'Stress')]),
    (308.4, [(426.0, 'Tomlin,'), (458.7, "Nae'Qwan"), (586.7, 'Out')]),
    (315.4, [(667.1, 'Reaction')]),
    (337.4, [(426.0, 'Udeh,'), (452.6, 'Jr.,'), (466.6, 'Ernest'), (586.7, 'Out'), (667.1, 'G'), (675.6, 'League'),
             (706.8, '-'), (712.1, 'Two-'), (732.5, 'Way')]),
    (359.5, [(667.1, 'Injury/Illness'), (721.8, '-'), (727.1, 'Right'), (750.4, 'Hamstring'), (794.7, 'Injury')]),
    (366.5, [(426.0, 'Watson,'), (462.2, 'Peyton'), (586.7, 'Questionable')]),
    (373.5, [(667.1, 'Management')]),
]  # fmt: skip
#: Page 4 of the real report of 1 February 2026 at 9:30 AM Eastern, LA Clippers at Phoenix as printed, with the date
#: the report prints on page 1; the page's other games are left out. Jalen Green's reason is on three lines, the middle one 0.1 below his status.
PHOENIX = [
    (90.9, [(24.1, '02/01/2026'), (120.6, '08:00'), (145.8, r"\(ET\)"), (201.0, 'LAC@PHX'), (265.2, 'LA'), (277.5, 'Clippers'),
            (426.0, 'Beal,'), (448.2, 'Bradley'), (586.7, 'Out'), (667.1, 'Injury/Illness'), (721.8, '-'),
            (727.1, 'Left'), (745.0, 'Hip;'), (763.7, 'Fracture')]),
    (113.0, [(426.0, 'Jones'), (450.8, 'Jr.,'), (464.8, 'Derrick'), (586.7, 'Out'), (667.1, 'Injury/Illness'),
             (721.8, '-'), (727.1, 'Right'), (750.4, 'Knee;'), (775.7, 'Sprain')]),
    (135.0, [(426.0, 'Paul,'), (448.2, 'Chris'), (586.7, 'Out'), (667.1, 'Not'), (684.4, 'With'), (706.5, 'Team')]),
    (157.0, [(426.0, 'Washington'), (477.2, 'Jr.,'), (491.2, 'TyTy'), (586.7, 'Out'), (667.1, 'G'),
             (675.6, 'League'), (706.8, '-'), (712.1, 'Two-'), (732.5, 'Way')]),
    (180.1, [(265.2, 'Phoenix'), (300.1, 'Suns'), (426.0, 'Booker,'), (459.7, 'Devin'), (586.7, 'Out'),
             (667.1, 'Injury/Illness'), (721.8, '-'), (727.1, 'Right'), (750.4, 'Ankle;'), (778.2, 'Sprain')]),
    (202.1, [(667.1, 'Injury/Illness'), (721.8, '-'), (727.1, 'Right'), (750.4, 'Hamstring;')]),
    (216.1, [(667.1, 'Injury'), (692.8, 'Management;'), (752.3, 'Left'), (770.2, 'Hip')]),
    (216.2, [(426.0, 'Green,'), (455.7, 'Jalen'), (586.7, 'Questionable')]),
    (230.2, [(667.1, 'Contusion')]),
]  # fmt: skip
REAL_HEADER = REAL[0][1]


def _second_page(title, lines):
    """A report of the lines of a real page after the first: a first page with only its title and header."""
    footer = [(398.5, "Page"), (420.4, "1"), (427.8, "of"), (438.3, "2")]
    return _pdf(
        [title, REAL_HEADER, (545.4, footer)], [title, *lines, (545.4, [*footer[:1], (420.4, "2"), *footer[2:]])]
    )


def test_a_real_game_that_lists_one_team_reads():
    assert _read(_injury_report._parse(_pdf(FINALS))) == [
        (
            "New York Knicks",
            "NYK@SAS",
            True,
            [("Mitchell Robinson", "Questionable", "Right Hand; Fractured Right 5th Metacarpal")],
        ),
    ]


def test_a_real_name_with_its_suffix_between_commas_reads_first_last_suffix():
    title = (62.0, [(289.1, "Injury"), (355.6, "Report:"), (438.3, "11/14/26"), (539.8, "05:30"), (602.5, "PM")])
    assert _read(_injury_report._parse(_second_page(title, CLEVELAND))) == [
        (
            "Cleveland Cavaliers",
            "DAL@CLE",
            True,
            [
                ("Jarrett Allen", "Questionable", "Right Knee Injury Management"),
                ("James Harden", "Questionable", "Left Lower Leg/Calf Tightness"),
                ("Sam Merrill", "Out", "Right Elbow Injury Management"),
                ("Donovan Mitchell", "Questionable", "Left Knee Contusion/Injury Management"),
                ("Evan Mobley", "Out", "Left Great Toe Sprain"),
                ("Nae'Qwan Tomlin", "Out", "Low Back Stress Reaction"),
                ("Ernest Udeh Jr.", "Out", "G League - Two-Way"),
                ("Peyton Watson", "Questionable", "Right Hamstring Injury Management"),
            ],
        )
    ]


def test_a_real_reason_on_three_lines_reads_whole():
    title = (62.0, [(288.1, "Injury"), (354.6, "Report:"), (437.3, "02/01/26"), (538.8, "09:30"), (601.5, "AM")])
    assert _read(_injury_report._parse(_second_page(title, PHOENIX))) == [
        (
            "LA Clippers",
            "LAC@PHX",
            True,
            [
                ("Bradley Beal", "Out", "Left Hip; Fracture"),
                ("Derrick Jones Jr.", "Out", "Right Knee; Sprain"),
                ("Chris Paul", "Out", "Not With Team"),
                ("TyTy Washington Jr.", "Out", "G League - Two-Way"),
            ],
        ),
        (
            "Phoenix Suns",
            "LAC@PHX",
            True,
            [
                ("Devin Booker", "Out", "Right Ankle; Sprain"),
                ("Jalen Green", "Questionable", "Right Hamstring; Injury Management; Left Hip Contusion"),
            ],
        ),
    ]


#: The end of page 3 and the top of page 4 of the real report of 25 October 2026 at 5:30 PM: Memphis's
#: rows go on over the page break, and page 4 draws "López," in pieces, "L", "ó" and "pez,". The report
#: prints the game's date on an earlier page; here it is on Memphis's line.
MEMPHIS = [
    (457.6, [(24.1, "10/25/2026"), (120.6, "09:00"), (145.8, r"\(ET\)"), (201.0, "MEM@SAC"), (265.2, "Memphis"),
             (305.7, "Grizzlies"), (426.0, "Coward,"), (462.0, "Cedric"), (586.7, "Questionable"),
             (667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Wrist"), (769.2, "Sprain")]),
    (479.6, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Ankle"), (770.1, "Injury")]),
    (486.7, [(426.0, "Edey,"), (450.4, "Zach"), (586.7, "Out")]),
    (493.7, [(667.1, "Management")]),
]  # fmt: skip
SACRAMENTO = [
    (89.9, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"), (750.4, "Knee"), (773.1, "Contusion")]),
    (96.9, [(426.0, "L"), (430.2, "ó"), (435.5, "pez,"), (454.4, "Karim"), (586.7, "Questionable")]),
    (104.0, [(667.1, "/"), (673.2, "Bone"), (696.4, "Bruise")]),
    (127.0, [(265.2, "Sacramento"), (316.2, "Kings"), (426.0, "Cardwell,"), (466.3, "Dylan"), (586.7, "Out"),
             (667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Left"), (745.0, "Calf"), (762.7, "Strain")]),
    (149.0, [(426.0, "Murray,"), (460.8, "Keegan"), (586.7, "Doubtful"), (667.1, "Injury/Illness"), (721.8, "-"),
             (727.1, "Left"), (745.0, "Ankle"), (770.1, "capsulitis")]),
    (171.1, [(426.0, "Pedulla,"), (460.8, "Sean"), (586.7, "Out"), (667.1, "G"), (675.6, "League"), (706.8, "-"),
             (712.1, "Two-"), (732.5, "Way")]),
    (193.1, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"), (750.4, "Patella")]),
    (200.1, [(426.0, "Raynaud,"), (466.0, "Maxime"), (586.7, "Out")]),
    (207.1, [(667.1, "Subluxation")]),
    (229.2, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Right"), (750.4, "Achilles"), (783.7, "Tendon")]),
    (236.2, [(426.0, "Simmons,"), (468.0, "Ben"), (586.7, "Out")]),
    (243.2, [(667.1, "Repair"), (695.6, "/"), (701.7, "Surgery")]),
]  # fmt: skip


def _october_25(*pages):
    """A report of the given real lines of 25 October as pages after a first one with only its header."""
    title = (62.0, [(289.1, "Injury"), (355.6, "Report:"), (438.3, "10/25/26"), (539.8, "05:30"), (602.5, "PM")])
    return _pdf([title, REAL_HEADER], *([title, *page] for page in pages))


def test_a_real_name_with_an_accent_drawn_in_pieces_reads_whole():
    assert _read(_injury_report._parse(_october_25(MEMPHIS, SACRAMENTO))) == [
        (
            "Memphis Grizzlies",
            "MEM@SAC",
            True,
            [
                ("Cedric Coward", "Questionable", "Left Wrist Sprain"),
                ("Zach Edey", "Out", "Left Ankle Injury Management"),
                ("Karim López", "Questionable", "Right Knee Contusion / Bone Bruise"),
            ],
        ),
        (
            "Sacramento Kings",
            "MEM@SAC",
            True,
            [
                ("Dylan Cardwell", "Out", "Left Calf Strain"),
                ("Keegan Murray", "Doubtful", "Left Ankle capsulitis"),
                ("Sean Pedulla", "Out", "G League - Two-Way"),
                ("Maxime Raynaud", "Out", "Right Patella Subluxation"),
                ("Ben Simmons", "Out", "Right Achilles Tendon Repair / Surgery"),
            ],
        ),
    ]


# Page 4 of 6 of 25 October at 5:30 PM as the league wrote it, trimmed to its footer and the row of
# Karim López, whose "ó" is a byte of its own between "L" and "pez,".
REAL_LOPEZ_PAGE = (
    b"q\n1 0 0 -1 0 595.35 cm -100 Tz\n"
    b"BT\n0.267 g\n/F1 -10 Tf\n398.5336 545.4334 Td (Page) Tj\n21.8994 0 Td (4) Tj\n7.3291 0 Td (of) Tj\n"
    b"10.5859 0 Td (6) Tj\nET\n"
    b"q\n420.975 75.4 160.7305 36.0762 re\nW* n\nBT\n0 g\n425.975 96.9405 Td (L) Tj\n4.2041 0 Td (\xf3) Tj\n"
    b"5.2734 0 Td (pez,) Tj\n18.9355 0 Td (Karim) Tj\nET\nQ\n"
    b"q\n581.7055 75.4 80.3653 36.0762 re\nW* n\nBT\n0 g\n586.7055 96.9405 Td (Questionable) Tj\nET\nQ\n"
    b"q\n662.0708 75.4 160.7305 36.0762 re\nW* n\nBT\n0 g\n667.0708 89.9215 Td (Injury/Illness) Tj\n"
    b"54.7168 0 Td (-) Tj\n5.3223 0 Td (Right) Tj\n23.2959 0 Td (Knee) Tj\n22.6611 0 Td (Contusion) Tj\n"
    b"-105.9961 14.0381 Td (/) Tj\n6.123 0 Td (Bone) Tj\n23.2031 0 Td (Bruise) Tj\nET\nQ\n"
    b"Q\n"
)
# The start of the two image streams the real report has after its first page.
REAL_IMAGES = (b"\x00" * 29 + b"\xff" * 19 + b"\xf5" + b"\x00" * 5 + b"\xff" * 6, b"\xff" * 60)


def _real_lopez_report():
    """25 October with its real page 4: Memphis's rows from page 3 go on over the page."""
    title = (62.0, [(289.1, "Injury"), (355.6, "Report:"), (438.3, "10/25/26"), (539.8, "05:30"), (602.5, "PM")])
    pdf = _pdf([title, REAL_HEADER], [title], [title, *MEMPHIS], [title, (300.0, [(420.4, "PLACE")])], [title], [title])
    pdf = _edit(pdf, b"Td (PLACE) Tj", b"Td (Q) Tj")
    streams = re.findall(rb"stream\n(.*?)\nendstream", pdf, re.S)
    pages = [stream for stream in streams if stream.startswith(b"x")]
    fourth = next(page for page in pages if b"(Q) Tj" in zlib.decompress(page))
    pdf = pdf.replace(fourth, zlib.compress(REAL_LOPEZ_PAGE))
    return _with_images(pdf)


def _with_images(pdf):
    """The report with the real image streams after its first page, where the league puts them."""
    first = next(stream for stream in re.findall(rb"stream\n(.*?)\nendstream", pdf, re.S) if stream.startswith(b"x"))
    images = b"".join(b"9 0 obj\nstream\n" + zlib.compress(image) + b"\nendstream\n" for image in REAL_IMAGES)
    return pdf.replace(first + b"\nendstream\n", first + b"\nendstream\n" + images, 1)


def test_image_streams_between_pages_are_not_pages():
    assert _read(_injury_report._parse(_with_images(_pdf(*REAL)))) == _read(_injury_report._parse(_pdf(*REAL)))


def test_the_real_bytes_of_a_name_with_an_accent_read_whole():
    teams = _injury_report._parse(_real_lopez_report())
    assert _read(teams) == [
        (
            "Memphis Grizzlies",
            "MEM@SAC",
            True,
            [
                ("Cedric Coward", "Questionable", "Left Wrist Sprain"),
                ("Zach Edey", "Out", "Left Ankle Injury Management"),
                ("Karim López", "Questionable", "Right Knee Contusion / Bone Bruise"),
            ],
        )
    ]


def test_only_pieces_drawn_one_after_the_other_make_one_word():
    def name(*pieces):
        line = (96.9, [*pieces, (454.4, "Karim"), (586.7, "Questionable")])
        teams = _injury_report._parse(_october_25(MEMPHIS, [*SACRAMENTO[:1], line, *SACRAMENTO[2:]]))
        return teams and teams[0]["players"][2]["name"]

    assert name((426.0, "L"), (430.2, "ó"), (435.5, "pez,")) == "Karim López"
    assert name((426.0, "L"), (431.1, "ó"), (436.4, "pez,")) == "Karim López"  # 0.9 pt apart
    assert name((426.0, "L"), (431.3, "ó"), (436.6, "pez,")) == "Karim L ópez"  # 1.1 pt apart: two words
    assert name((426.0, "L"), (430.0, "ó"), (435.3, "pez,")) == "Karim L ópez"  # "L" and "ó" drawn over each other


def test_text_that_cannot_be_measured_makes_the_report_unreadable():
    pdf = _october_25(MEMPHIS, SACRAMENTO)
    assert _injury_report._parse(pdf) is not None
    assert _injury_report._parse(pdf.replace(b"/F1 4 0 R", b"/F2 4 0 R")) is None  # a font the pages do not name
    ascii_only = " ".join(CALIBRI.split()[:128]).encode()
    assert _injury_report._parse(pdf.replace(CALIBRI.encode(), ascii_only)) is None  # no width for "ó"
    assert _injury_report._parse(_edit(pdf, b"q\n", b"q\n90 Tz\n")) is None  # letters stretched to 90%
    assert _injury_report._parse(pdf + b"9 0 obj\n<<\n/Font\n<<\n/F1 6 0 R\n>>\n>>\nendobj\n") is None  # F1 twice
    assert _injury_report._parse(_edit(pdf, b"q\n", b"Q\nq\n")) is None  # a restore with nothing saved


def test_widths_are_counted_from_the_fonts_first_letter():
    pdf = _october_25(MEMPHIS, SACRAMENTO)
    widths = CALIBRI.split()
    later = pdf.replace(b"/FirstChar 0", b"/FirstChar 32").replace(
        b"/Widths[%s]" % CALIBRI.encode(), b"/Widths[%s]" % " ".join(widths[32:]).encode()
    )
    assert later != pdf
    assert _read(_injury_report._parse(later)) == _read(_injury_report._parse(pdf))


def test_the_font_is_the_one_in_effect_after_the_title_restores_its_own():
    # as real pages: the table's font set once, the title's in a saved state of its own
    pdf = _edit(_october_25(MEMPHIS, SACRAMENTO), b"BT\n/F1 -10 Tf\n", b"BT\n")
    assert _injury_report._parse(pdf) is None
    title = b"q\n/F1 -10 Tf\nq\n/F9 -22 Tf\nQ\n"
    assert _read(_injury_report._parse(_edit(pdf, b"q\n", title))) == _read(
        _injury_report._parse(_october_25(MEMPHIS, SACRAMENTO))
    )


def _edit(pdf, old, new):
    """The report with ``old`` replaced in the text of its pages."""

    def page(stream):
        try:
            text = zlib.decompress(stream.group(1))
        except zlib.error:
            return stream.group(0)
        return b"stream\n" + zlib.compress(text.replace(old, new)) + b"\nendstream"

    return re.sub(rb"stream\n(.*?)\nendstream", page, pdf, flags=re.S)


#: Memphis's last rows in the real report of 1 April 2026 at 7:15 PM. The dash after "Fracture" is drawn
#: with a second font, two bytes a letter, whose own character map says the code 0376 is "—".
MASHACK = [
    (388.5, [(24.1, "04/01/2026"), (120.6, "08:00"), (145.8, r"\(ET\)"), (201.0, "NYK@MEM"), (265.2, "Memphis"),
             (305.7, "Grizzlies"), (426.0, "Jerome,"), (460.6, "Ty"), (586.7, "Out"), (667.1, "Injury/Illness"),
             (721.8, "-"), (727.1, "Left"), (745.0, "Ankle;"), (772.7, "Sprain")]),
    (410.6, [(667.1, "Injury/Illness"), (721.8, "-"), (727.1, "Nasal;"), (754.3, "Fracture"), (790.7, "DASH")]),
    (417.6, [(426.0, "Mashack,"), (466.8, "Jahmai"), (586.7, "Available")]),
    (424.6, [(667.1, "Face"), (687.9, "Mask")]),
]  # fmt: skip


def _two_byte_font(widths=b"886[905]", letters=b"<0376><0376><2014>"):
    """The report of MASHACK with its dash drawn as the real report draws it."""
    title = (62.0, [(289.1, "Injury"), (355.6, "Report:"), (438.3, "04/01/26"), (539.8, "07:15"), (602.5, "PM")])
    pdf = _edit(_second_page(title, MASHACK), b"(DASH) Tj", b"/F2 -10 Tf\n(\x03v) Tj\n/F1 -10 Tf")
    cmap = zlib.compress(b"begincmap\n1 beginbfrange\n" + letters + b"\nendbfrange\nendcmap")
    return pdf + (
        b"5 0 obj\n<<\n/Font\n<<\n/F2 6 0 R\n>>\n>>\nendobj\n"
        b"6 0 obj\n<<\n/Type/Font\n/Subtype/Type0\n/Encoding/Identity-H\n/ToUnicode 8 0 R\n"
        b"/BaseFont/AAAAAA+Calibri\n/DescendantFonts[7 0 R]\n>>\nendobj\n"
        b"7 0 obj\n<<\n/Type/Font\n/Subtype/CIDFontType2\n/W [" + widths + b"]\n>>\nendobj\n"
        b"8 0 obj\n<<\n/Filter/FlateDecode\n/Length %d\n>>\nstream\n" % len(cmap) + cmap + b"\nendstream\nendobj\n"
    )


def test_a_real_letter_drawn_with_a_two_byte_font_reads_as_its_character_map_says():
    assert _read(_injury_report._parse(_two_byte_font())) == [
        (
            "Memphis Grizzlies",
            "NYK@MEM",
            True,
            [
                ("Ty Jerome", "Out", "Left Ankle; Sprain"),
                ("Jahmai Mashack", "Available", "Nasal; Fracture — Face Mask"),
            ],
        )
    ]
    assert _injury_report._parse(_two_byte_font(widths=b"885[905]")) is None  # no width for the code
    assert _injury_report._parse(_two_byte_font(widths=b"886 886 905")) is not None
    assert _injury_report._parse(_two_byte_font(letters=b"<0375><0375><2014>")) is None  # no letter for it
    assert _injury_report._parse(_two_byte_font().replace(b"/Identity-H", b"/Identity-V")) is None
    odd = _two_byte_font(widths=b"3[300] 886[905]", letters=b"<0003><0003><0041>\n<0376><0376><2014>")
    assert _injury_report._parse(odd) is not None
    assert _injury_report._parse(_edit(odd, b"(\x03v) Tj", b"(\x03v\x03) Tj")) is None  # half a letter
    assert _injury_report._parse(_two_byte_font(letters=b"<0370><0377><2010>"))[0]["players"][1]["reason"] == (
        "Nasal; Fracture \u2016 Face Mask"
    )


def test_a_name_drawn_in_pieces_is_found_by_the_player_status_lookup(ask):
    tor = {"id": "28", "name": "Toronto Raptors", "abbreviation": "TOR"}
    out = ask("Trayce Jackson-Davis", tor, start="2026-12-23T00:00Z", files={SLOT: _pdf(*REAL)})
    assert (out["official_report"]["status"], out["official_report"]["reason"]) == ("Out", "Left Ankle Sprain")
    assert "does not list" not in out["summary"]
    mem = {"id": "29", "name": "Memphis Grizzlies", "abbreviation": "MEM"}
    out = ask("Karim Lopez", mem, start="2026-10-26T01:00Z", files={SLOT: _october_25(MEMPHIS, SACRAMENTO)})
    assert (out["official_report"]["status"], out["official_report"]["reason"]) == (
        "Questionable",
        "Right Knee Contusion / Bone Bruise",
    )


@pytest.mark.parametrize(
    "name",
    [
        "Udeh, Sr., Ernest",  # a suffix real reports do not print
        "Udeh, Jr., Ernest, Bob",
        "Alpha, Ann Beta, Bob",
        "Udeh, Jr.,",
    ],
)
def test_a_name_that_is_not_one_real_name_is_unreadable(name):
    assert _injury_report._parse(_pdf([TITLE, HEADER, _row(200, name, "Out", "Hip", [*GAME, *OKC])])) is None


def _ann(name_ys, reason_ys, at=200.0):
    """Ann Alpha on the status line ``at``, her name and reason on the lines given."""
    lines = {at: [*GAME, *OKC, (587, "Out")]}
    for y, word in zip(
        name_ys, {1: ["Alpha, Ann"], 2: ["Alpha,", "Ann"]}.get(len(name_ys), ["Alpha,", "Ann", "Marie"])
    ):
        lines.setdefault(y, []).append((426, word))
    for y, word in zip(reason_ys, ["Left", "Hip", "Knee", "Ankle", "Foot"]):
        lines.setdefault(y, []).append((667, word))
    return _players(sorted(lines.items()))


@pytest.mark.parametrize("at", [140.0, 200.0, 250.0, 487.7])
def test_the_lines_of_a_cell_are_the_real_pitch_apart_and_centered_on_its_status(at):
    for below in (14.0, 14.1):
        top = round(at - below / 2, 1)
        assert _ann([at], [top, round(top + below, 1)], at)[0]["reason"] == "Left Hip"
    for gap in (6.9, 7.2, 13.9, 14.2):  # a gap no real cell has
        top = round(at - gap / 2, 1)
        assert _ann([at], [top, round(top + gap, 1)], at) is None
    assert _ann([at], [round(at - 6.9, 1), round(at + 7.2, 1)], at) is None  # 0.15 off its status
    assert _ann([at], [round(at - 6.9, 1), round(at + 7.1, 1)], at) is None  # 0.1 off
    three = [round(at - 14.1, 1), round(at - 0.1, 1), round(at + 14.0, 1)]
    assert _ann([at], three, at)[0]["reason"] == "Left Hip Knee"  # as Jalen Green's
    assert _ann([at], [round(at - 7, 1), at, round(at + 7, 1)], at) is None  # three lines at half the pitch


def test_each_cell_keeps_its_own_lines():
    assert _ann([200], [193, 207])[0]["name"] == "Ann Alpha"
    assert _ann([193, 207], [200])[0]["name"] == "Ann Alpha"
    assert _ann([193, 207], [186, 214]) is None  # a reason with a gap the name fills
    assert _ann([196.5, 203.5], [200]) is None  # a name at half the pitch
    assert _ann([193, 207], [200]) is not None and _ann([186, 200, 214], [200]) is None  # a name on three lines
    assert _ann([200], [186, 193, 200, 207, 214]) is None  # five lines at half the pitch
    assert _ann([200], [179, 193, 207, 221]) is None  # four lines: no real reason has them
    assert _ann([200], [172, 186, 200, 214, 228]) is None


def test_not_yet_submitted_is_never_gathered_into_a_players_reason():
    page = [(193, [(667, "NOT"), (687, "YET")]), _row(200, "Alpha, Ann", "Out", start=[*GAME, *OKC]),
            (207, [(667, "SUBMITTED")])]  # fmt: skip
    assert _players(page) is None
    assert _players([ALPHA], [(90, [(667, "NOT"), (687, "YET"), (704, "SUBMITTED")]), MORANT]) is None


def test_a_line_just_above_a_pages_first_row_is_no_rest_of_a_reason():
    for y in (196, 188):  # 4 and 12 points above an unfiled team: within a row's reach
        assert _players([ALPHA], [_row(y, reason="Stray"), (200, [*_OTHER["MEM"], *NOT_FILED])]) is None
    assert (
        _players([ALPHA], [_row(184.9, reason="Stray"), (200, [*_OTHER["MEM"], *NOT_FILED])])[0]["reason"]
        == "Hip Stray"
    )
    assert _players([ALPHA], [_row(196, reason="Stray"), _row(200, "Morant, Ja", "Out", "Hip", _OTHER["MEM"])]) is None
    # a reason's two lines carried to the top of the next page, the real pitch apart, above the page's first row
    carried = [
        _row(88.0, reason="Left"),
        _row(102.1, reason="Knee"),
        _row(130.0, "Morant, Ja", "Out", "Hip", _OTHER["MEM"]),
    ]
    assert [(p["name"], p["reason"]) for p in _players([ALPHA], carried)] == [
        ("Ann Alpha", "Hip Left Knee"),
        ("Ja Morant", "Hip"),
    ]
    for gap in (7.05, 13.9):
        carried[1] = _row(round(88.0 + gap, 1), reason="Knee")
        assert _players([ALPHA], carried) is None


def test_a_reason_is_not_carried_over_a_page_without_text():
    def footer(number):
        return (545.4, [(398.5, "Page"), (420.4, str(number)), (427.8, "of"), (438.3, "2")])

    first = [TITLE, HEADER, ALPHA, footer(1)]
    second = [TITLE, _row(88.0, reason="Left"), _row(130.0, "Morant, Ja", "Out", "Hip", _OTHER["MEM"]), footer(2)]
    teams = _injury_report._parse(_pdf(first, second))
    assert [p["reason"] for team in teams for p in team["players"]] == ["Hip Left", "Hip"]
    assert _injury_report._parse(_pdf(first, [], second)) is None  # what the page between held is unknown


def test_a_report_with_a_page_missing_or_out_of_order_is_unreadable():
    assert _read(_injury_report._parse(_pdf(*REAL))) == REAL_TEAMS
    assert _injury_report._parse(_pdf(*REAL[:2], *REAL[3:])) is None  # page 3 of 5 missing
    assert _injury_report._parse(_pdf(*REAL[:4])) is None  # the last page missing
    assert _injury_report._parse(_pdf(REAL[0], REAL[2], REAL[1], *REAL[3:])) is None
    assert _injury_report._parse(_pdf(*REAL, REAL[4])) is None  # a page twice
    assert _injury_report._parse(_pdf(*REAL, numbered=False)) is not None  # REAL has its own numbers
    assert _injury_report._parse(_pdf([line for line in FINALS if line[1][0][1] != "Page"], numbered=False)) is None
    swapped = [[*REAL[0][:-1], REAL[1][-1]], [*REAL[1][:-1], REAL[0][-1]], *REAL[2:]]  # numbered 2, 1, 3, 4, 5
    assert _injury_report._parse(_pdf(*swapped)) is None
    of_six = [*REAL[:2], [*REAL[2][:-1], (545.4, [*REAL[2][-1][1][:3], (438.3, "6")])], *REAL[3:]]
    assert _injury_report._parse(_pdf(*of_six)) is None
    for numbers in (("1", "2"), ("2", "1"), ("0", "1")):
        footer = [(398.5, "Page"), (420.4, numbers[0]), (427.8, "of"), (438.3, numbers[1])]
        assert _injury_report._parse(_pdf([*FINALS[:-1], (545.4, footer)])) is None


def test_a_page_whose_text_cannot_be_placed_makes_the_report_unreadable_and_raises_nothing():
    broken = b"2 0 obj\nstream\n" + zlib.compress(b"BT 4..2 5 Td (A) Tj ET") + b"\nendstream\n"
    assert _injury_report._parse(_pdf(PAGE_1, PAGE_2) + broken) is None
    assert _injury_report._parse(_pdf(PAGE_1) + broken + _pdf(PAGE_2)) is None
    no_text = b"2 0 obj\nstream\n" + zlib.compress(b"BT 4..2 5 Td ET") + b"\nendstream\n"
    assert _injury_report._parse(_pdf(PAGE_1, PAGE_2)) is not None
    assert _injury_report._parse(_pdf(PAGE_1, PAGE_2) + no_text) is None


def test_a_team_twice_or_a_third_team_in_one_game_is_unreadable():
    alpha = _row(200, "Alpha, Ann", "Out", "Hip", [*GAME, *OKC])
    mem = _row(222, "Beta, Bob", "Out", "Knee", _OTHER["MEM"])
    okc = _row(244, "Gamma, Gus", "Out", "Hip", OKC)
    assert len(_players([alpha, mem])) == 2
    assert _players([alpha, mem, okc]) is None  # [A, B, A]
    assert _players([alpha, mem, _row(244, "Gamma, Gus", "Out", "Hip", _OTHER["MEM"])]) is None  # [A, B, B]
    assert _players([alpha, mem, _row(244, "Gamma, Gus", "Out", "Hip", _OTHER["GSW"])]) is None  # a third team


def test_a_teams_line_is_exactly_its_first_players_status_line():
    for off in (0.1, 1.0):
        page = [(200, [*GAME, *OKC]), _row(round(200 + off, 1), "Alpha, Ann", "Out", "Hip")]
        assert _players(page) is None


def test_not_yet_submitted_more_than_a_rounding_off_its_team_is_unreadable():
    assert _players([ALPHA, (245, CAVS), (245.1, NOT_FILED)]) is not None
    assert _players([ALPHA, (245, CAVS), (245.2, NOT_FILED)]) is None


def test_the_header_is_only_where_the_first_page_has_it():
    moved = (300, [(667 + 14 * i, word) for i, word in enumerate(_injury_report._HEADER.split())])
    assert _players([ALPHA, moved]) is None
    assert _players([ALPHA], [HEADER, _row(200, "Morant, Ja", "Out", "Hip", _OTHER["MEM"])]) is not None


@pytest.mark.parametrize(
    "time, readable", [("12:30", True), ("01:00", True), ("99:99", False), ("13:00", False), ("07:60", False)]
)
def test_a_game_time_is_a_clock_time(time, readable):
    game = [(24, "12/22/2026"), (121, time), (146, r"\(ET\)"), (201, "OKC@MEM")]
    assert (_players([_row(200, "Alpha, Ann", "Out", "Hip", [*game, *OKC])]) is not None) is readable
