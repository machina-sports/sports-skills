import json
from pathlib import Path

import pytest
from scripts.final_result import final_result

NOW = "2026-03-01T23:05:05Z"


def game():
    return json.loads((Path(__file__).parent / "fixtures/nba-feed-game.json").read_text())


def test_minimal_final_does_not_infer_plays():
    doc = final_result(game(), NOW)
    assert doc["score"] == [101, 99]
    assert doc["machina_event"] == game()["machina_event"]
    assert set(doc) == {"machina_event", "teams", "score", "status"}


@pytest.mark.parametrize(
    "change",
    [
        {"status": "in_progress"},
        {"phase": "live"},
        {"event_id": "9003"},
        {"league": "WNBA"},
        {"home": dict(game()["home"], score=True)},
        {"away": dict(game()["away"], score=101)},
        {"home": dict(game()["home"], name="Other")},
        {"start_time": "2001-01-01T01:00:00Z"},
        {"start_time": "2028-01-01T00:00:00Z"},
    ],
)
def test_inconsistent(change):
    with pytest.raises(ValueError):
        final_result(dict(game(), **change), NOW)


@pytest.mark.parametrize("time", ["2026-03-01T23:04:05Z", "2026-03-01T23:08:00Z"])
def test_freshness(time):
    with pytest.raises(ValueError):
        final_result(game(), time)


def test_reject_mismatched_identity_and_rights():
    for change in ({"event_id": "another"}, {"rights": {"commercial_use": True, "prototype_only": True}}):
        row = game()
        row["machina_event"].update(change)
        with pytest.raises(ValueError):
            final_result(row, NOW)
