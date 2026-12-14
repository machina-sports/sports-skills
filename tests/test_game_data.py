"""The public lookup list follows the same competition paths as the data connectors."""

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "skills/game-data"


def test_sources_match_covered_competitions():
    catalog = json.loads((ROOT / "skills/catalog.json").read_text())["skills"]["game-data"]
    assert catalog["external_network"] and catalog["requires_explicit_confirmation"]
    assert catalog["mode"] == "read_only" and not catalog["money_movement"]

    def definition(sport, name):
        path = ROOT / f"src/sports_skills/{sport}/_connector.py"
        return next(
            ast.literal_eval(node.value)
            for node in ast.parse(path.read_text()).body
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == name
        )

    names = ["nba", "wnba", "nfl", "nhl", "mlb", "cbb", "cfb", "gleague"]
    expected = {name.upper(): definition(name, "SPORT_PATH") for name in names}
    expected.update(
        {
            league["name"]: "soccer/" + league["espn"]
            for league in definition("football", "LEAGUES").values()
            if league.get("espn")
        }
    )
    assert json.loads((GUIDE / "scripts/competitions.json").read_text()) == expected


def read_file(fmt, payload, question=""):
    import runpy

    reader = runpy.run_path(str(GUIDE / "scripts/read_data.py"))["read_game_data"]
    return reader(fmt, payload, question)


def test_uploaded_game_rows_are_bounded_and_ranked_with_positions():
    lines = ["player,goals"] + ["Unknown,0"] * 150 + ["Striker,2"]
    result = read_file("csv", "\n".join(lines).encode(), "Striker")
    assert result["excerpt"] and result["source"] == "Uploaded CSV"
    assert len(result["rows"]) == 80
    assert result["rows"][0] == (1, "player | goals")
    assert result["rows"][-1] == (152, "Striker | 2")
    assert read_file("json", b'{"stats":[{"goals":2}]}')["rows"] == [(1, 'stats {"goals": 2}')]
    assert read_file("tsv", b"Score\t=1+1")["rows"] == [(1, "Score | =1+1")]


def test_unreadable_input_is_rejected():
    import pytest

    for fmt, data in [("txt", b"\0"), ("csv", b" "), ("png", b"test"), ("txt", b"x" * 2_000_001)]:
        with pytest.raises(ValueError):
            read_file(fmt, data)


def test_visible_sheets_only_and_no_formula_evaluation():
    from io import BytesIO

    import pytest

    workbook = pytest.importorskip("openpyxl").Workbook()
    workbook.active.append(["Goals", 2, "=1+2"])
    workbook.create_sheet("internal").sheet_state = "hidden"
    data = BytesIO()
    workbook.save(data)
    assert read_file("xlsx", data.getvalue())["rows"] == [(1, "Sheet"), (2, "Goals | 2")]


def test_encrypted_pdf_is_rejected():
    from io import BytesIO

    import pytest

    writer = pytest.importorskip("pypdf").PdfWriter()
    writer.add_blank_page(width=120, height=120)
    writer.encrypt("example")
    data = BytesIO()
    writer.write(data)
    with pytest.raises(ValueError, match="Unsupported PDF"):
        read_file("pdf", data.getvalue())
