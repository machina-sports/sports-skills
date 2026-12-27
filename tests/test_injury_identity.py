"""Injury records carry ESPN's athlete id when ESPN sends one, and say so when not.

No name hashing or fuzzy joins: a record without ``athlete.id`` is
``unresolved``. Fixtures are synthetic and minimal; no network.
"""

import pytest

from sports_skills._espn_base import normalize_injuries
from sports_skills.nfl import _connector as nfl

_FIELDS = {"name", "position", "status", "type", "detail", "side", "return_date"}


def _payload():
    return {
        "injuries": [
            {
                "id": "12",
                "displayName": "Kansas City Chiefs",
                "injuries": [
                    {
                        "athlete": {"id": 3139477, "displayName": "Player A", "position": {"abbreviation": "QB"}},
                        "status": "Questionable",
                        "date": "2026-10-10T18:05Z",
                        "type": {"description": "Ankle"},
                        "details": {"detail": "Sprain", "side": "Left", "returnDate": "2026-10-12"},
                    },
                    {
                        "athlete": {"displayName": "Player B", "position": {"abbreviation": "WR"}},
                        "status": "Out",
                        "type": {"name": "Knee"},
                        "details": {},
                    },
                ],
            },
            {
                "id": "1",
                "displayName": "Atlanta Falcons",
                "injuries": [
                    {"athlete": {"id": "", "displayName": "Player C"}, "status": "Out"},
                ],
            },
        ]
    }


def _records(result):
    return [inj for team in result["teams"] for inj in team["injuries"]]


def test_provider_id_is_preserved_as_string():
    record = normalize_injuries(_payload())["teams"][0]["injuries"][0]
    assert record["athlete_id"] == "3139477"
    assert record["identity_status"] == "provider-native"
    assert record["id_namespace"] == "espn"


def test_missing_or_empty_id_is_unresolved_not_hashed():
    records = _records(normalize_injuries(_payload()))
    for record in records[1:]:
        assert record["athlete_id"] is None
        assert record["identity_status"] == "unresolved"
        assert record["id_namespace"] is None


def test_existing_fields_are_unchanged():
    result = normalize_injuries(_payload())
    assert result["count"] == 2  # still the team count
    team = result["teams"][0]
    assert team["team"] == "Kansas City Chiefs"
    assert team["team_id"] == "12"
    assert team["count"] == 2
    first = team["injuries"][0]
    assert {k: first[k] for k in _FIELDS} == {
        "name": "Player A",
        "position": "QB",
        "status": "Questionable",
        "type": "Ankle",
        "detail": "Sprain",
        "side": "Left",
        "return_date": "2026-10-12",
    }
    assert team["injuries"][1]["type"] == "Knee"


def test_identity_summary_accounts_for_every_record():
    result = normalize_injuries(_payload())
    assert result["identity_summary"] == {"records": 3, "provider_native": 1, "unresolved": 2}
    assert any("healthy" in caveat.lower() for caveat in result["caveats"])


def test_null_and_malformed_optional_fields_do_not_crash():
    payload = {
        "injuries": [
            {
                "id": "12",
                "displayName": "Kansas City Chiefs",
                "injuries": [
                    {"athlete": None, "details": None, "type": None, "status": "Out"},
                    {"athlete": {"id": 42, "position": None}, "status": "Out"},
                    {"athlete": "Player D", "details": [], "type": "Ankle", "status": "Out"},
                ],
            }
        ]
    }
    result = normalize_injuries(payload)
    records = _records(result)
    assert len(records) == 3
    for record in records:
        assert set(record) >= _FIELDS
    assert records[1]["athlete_id"] == "42"
    assert [r["identity_status"] for r in records] == ["unresolved", "provider-native", "unresolved"]
    assert result["identity_summary"] == {"records": 3, "provider_native": 1, "unresolved": 2}


@pytest.mark.parametrize("collection", [None, "invalid", 42, {}])
def test_malformed_injury_collections_do_not_crash(collection):
    outer = normalize_injuries({"injuries": collection})
    assert outer["teams"] == []
    nested = normalize_injuries({"injuries": [{"injuries": collection}]})
    assert nested["teams"][0]["injuries"] == []
    assert nested["identity_summary"]["records"] == 0


@pytest.mark.parametrize("athlete_id", [True, False, {}, [], 3.5, " ", " 42 "])
def test_malformed_ids_are_unresolved(athlete_id):
    payload = _payload()
    payload["injuries"][0]["injuries"][0]["athlete"]["id"] = athlete_id
    record = _records(normalize_injuries(payload))[0]
    assert record["athlete_id"] is None
    assert record["identity_status"] == "unresolved"


def test_null_team_and_injury_entries_are_not_fabricated_records():
    result = normalize_injuries({"injuries": [None, {"injuries": [None]}]})
    assert result["count"] == 1
    assert result["teams"][0]["injuries"] == []
    assert result["identity_summary"] == {"records": 0, "provider_native": 0, "unresolved": 0}


def test_nfl_get_injuries_carries_identity(monkeypatch):
    monkeypatch.setattr(nfl, "espn_request", lambda *a, **k: _payload())
    result = nfl.get_injuries()
    assert result["teams"][0]["injuries"][0]["athlete_id"] == "3139477"
    assert result["identity_summary"]["unresolved"] == 2


def test_espn_feed_shape_reads_id_from_links_and_injury_from_details():
    """ESPN's injuries feed: no athlete.id, the status repeated in type, the injury in details.type."""
    record = {
        "status": "Out",
        "athlete": {
            "displayName": "Asa Newell",
            "position": {"abbreviation": "F"},
            "links": [
                {"href": "https://www.espn.com/nba/player/_/id/4873201/asa-newell"},
                {"href": "https://www.espn.com/nba/player/stats/_/id/4873201/asa-newell"},
            ],
        },
        "type": {"name": "INJURY_STATUS_OUT", "description": "out"},
        "details": {"type": "Toe", "side": "Left", "returnDate": "2026-11-13"},
    }
    result = normalize_injuries({"injuries": [{"id": "1", "displayName": "Atlanta Hawks", "injuries": [record]}]})
    injury = result["teams"][0]["injuries"][0]
    assert injury["athlete_id"] == "4873201"
    assert injury["identity_status"] == "provider-native"
    assert injury["type"] == "Toe"
    assert injury["status"] == "Out"
    assert result["identity_summary"] == {"records": 1, "provider_native": 1, "unresolved": 0}


def test_links_without_a_player_id_are_unresolved():
    athlete = {"displayName": "Player E", "links": [{"href": "https://www.espn.com/nba/team/_/name/atl"}, None]}
    payload = {"injuries": [{"injuries": [{"athlete": athlete, "status": "Out"}]}]}
    assert _records(normalize_injuries(payload))[0]["athlete_id"] is None


def _link_record(athlete):
    payload = {"injuries": [{"injuries": [{"athlete": athlete, "status": "Out"}]}]}
    return _records(normalize_injuries(payload))[0]


def test_team_link_id_is_not_taken_as_the_athlete_id():
    athlete = {"displayName": "Player F", "links": [{"href": "https://www.espn.com/nhl/team/_/id/25/dallas-stars"}]}
    record = _link_record(athlete)
    assert record["athlete_id"] is None
    assert record["identity_status"] == "unresolved"


def test_id_at_the_end_of_a_player_link_is_read():
    athlete = {"displayName": "Player G", "links": [{"href": "https://www.espn.com/nhl/player/_/id/4024854"}]}
    record = _link_record(athlete)
    assert record["athlete_id"] == "4024854"
    assert record["identity_status"] == "provider-native"


@pytest.mark.parametrize("athlete_id", ["", None])
def test_empty_athlete_id_falls_back_to_links(athlete_id):
    athlete = {
        "id": athlete_id,
        "displayName": "Player H",
        "links": [{"href": "https://www.espn.com/mlb/player/_/id/33192/player-h"}],
    }
    assert _link_record(athlete)["athlete_id"] == "33192"


def test_each_injury_says_when_it_was_last_reported():
    records = _records(normalize_injuries(_payload()))
    assert records[0]["reported_at"] == "2026-10-10T18:05Z"
    assert [r["reported_at"] for r in records[1:]] == ["", ""]
