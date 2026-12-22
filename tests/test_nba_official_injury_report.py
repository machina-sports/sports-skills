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


def test_an_unread_report_is_named(ask):
    out = ask("Stephen Curry", GSW, files={})
    assert out["official_report"] is None and "official injury report" in out["unavailable"]
    assert "Could not read: official injury report." in out["summary"]
