"""Player game logs for WNBA, CFB, CBB and NBA from ESPN's athlete gamelog (issue 241).

Fixtures are ESPN's responses (links and logos stripped) for Jonquel Jones'
2025 WNBA season, C.J. Stroud's 2022 Ohio State season, Cooper Flagg's
2024-25 Duke season, Dyson Daniels' (play-in) and Anthony Edwards' (playoffs)
2024-25 NBA seasons, Patrick Mahomes' 2024 NFL season, and three soccer logs:
Cavan Sullivan's 2025 MLS season (playoffs), Sam Coffey's 2026-27 WSL season and
Jaedyn Shaw's 2026 NWSL season (with and without an explicit season), and a
Corinthians forward's 2026 logs: Serie A without a season, Libertadores with one
(trimmed to the fields read).
"""

import json
from pathlib import Path

import pytest

from sports_skills import _espn_base, cbb, cfb, football, mlb, nba, nfl, nhl, wnba
from sports_skills.cli import _REGISTRY

FIXTURES = Path(__file__).parent / "fixtures" / "espn_gamelog"


@pytest.fixture(autouse=True)
def log_only(monkeypatch):
    """These tests count the game log's own requests; the player's name is a separate one."""
    monkeypatch.setattr(_espn_base, "_resolve_athlete_ref", lambda url: {"name": "", "id": ""})


@pytest.fixture
def espn(monkeypatch):
    """Serve one fixture (or an error) and record the URLs requested."""
    calls = []
    state = {"payload": None, "error": None}

    def fetch(url, **kwargs):
        calls.append(url)
        if state["error"]:
            return None, state["error"]
        return state["payload"], None

    def serve(name=None, payload=None, error=None):
        if name:
            payload = (FIXTURES / f"{name}.json").read_bytes()
        state["payload"] = json.dumps(payload).encode() if isinstance(payload, dict) else payload
        state["error"] = error

    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    monkeypatch.setattr(_espn_base, "_cache", {})
    serve.calls = calls
    return serve


def test_wnba_regular_season_rows_oldest_first(espn):
    espn("wnba_2999101_2025")
    result = wnba.get_player_game_log(player_id="2999101", season=2025)

    assert espn.calls == [
        "https://site.web.api.espn.com/apis/common/v3/sports/basketball/wnba/athletes/2999101/gamelog?season=2025"
    ]
    data = result["data"]
    assert (data["player_id"], data["season"], data["season_type"], data["count"]) == ("2999101", 2025, "regular", 31)
    dates = [g["game_date"] for g in data["games"]]
    assert dates == sorted(dates)
    first = data["games"][0]
    assert {k: v for k, v in first.items() if k != "stats"} == {
        "game_id": "401736116",
        "game_date": "2025-05-17T17:00:00.000+00:00",
        "competition": "Women's National Basketball Association",
        "team_abbreviation": "NY",
        "opponent": "LV",
        "opponent_id": "17",
        "opponent_name": "Las Vegas Aces",
        "home_away": "home",
        "result": "W",
        "team_score": "92",
        "opponent_score": "78",
        "season_type": "regular",
        "note": "",
    }
    assert (first["stats"]["minutes"], first["stats"]["points"], first["stats"]["totalRebounds"]) == ("30", "17", "10")
    assert "warnings" not in data


def test_cfb_postseason_row_is_from_the_players_side(espn):
    espn("cfb_4432577_2022")
    data = cfb.get_player_game_log(player_id="4432577", season=2022, season_type="all")["data"]

    assert data["count"] == 13
    bowl = data["games"][-1]
    # Ohio State were the away side; ESPN's `score` is winner-first ("42-41").
    assert (bowl["opponent"], bowl["home_away"], bowl["result"]) == ("UGA", "away", "L")
    assert (bowl["team_score"], bowl["opponent_score"]) == ("41", "42")
    assert bowl["season_type"] == "postseason"
    assert bowl["note"] == "CFP Semifinal at the Chick-fil-A Peach Bowl"
    # Passing and rushing both have a YDS column; stat names keep them apart.
    assert (bowl["stats"]["passingYards"], bowl["stats"]["rushingYards"]) == ("348", "34")


def test_cfb_season_type_filters(espn):
    espn("cfb_4432577_2022")
    regular = cfb.get_player_game_log(player_id="4432577", season=2022)["data"]
    post = cfb.get_player_game_log(player_id="4432577", season=2022, season_type="postseason")["data"]
    assert (regular["count"], post["count"]) == (12, 1)
    assert {g["season_type"] for g in regular["games"]} == {"regular"}


def test_numeric_espn_season_type_codes(espn):
    espn("cfb_4432577_2022")
    by_code = cfb.get_player_game_log(player_id="4432577", season=2022, season_type=3)["data"]
    assert (by_code["season_type"], by_code["count"]) == ("postseason", 1)
    bad = cfb.get_player_game_log(player_id="4432577", season=2022, season_type=7)
    assert "Omit it for the regular season" in bad["message"]


def test_cbb_season_names_and_home_side(espn):
    espn("cbb_5041939_2025")
    data = cbb.get_player_game_log(player_id="5041939", season=2025, season_type="all")["data"]

    # "2024-25 Season" is the regular season, "2024-25 Postseason" the tournament.
    assert [g["season_type"] for g in data["games"]].count("regular") == 32
    assert [g["season_type"] for g in data["games"]].count("postseason") == 5
    final_four = data["games"][-1]
    assert (final_four["opponent"], final_four["home_away"], final_four["result"]) == ("HOU", "home", "L")
    assert (final_four["team_score"], final_four["opponent_score"]) == ("67", "70")


def test_shaping_sorts_limits_and_keeps_identity(espn):
    espn("cbb_5041939_2025")
    data = cbb.get_player_game_log(
        player_id="5041939", season=2025, season_type="postseason", sort_by="points", limit=2, fields="points"
    )["data"]

    assert (data["total_rows"], data["returned_rows"], data["count"]) == (5, 2, 2)
    assert [g["stats"] for g in data["games"]] == [{"points": "30"}, {"points": "27"}]
    assert set(data["games"][0]) == {"game_id", "game_date", "competition", "team_abbreviation", "opponent", "stats"}


def test_default_season_reads_espns_season(espn):
    espn("wnba_2999101_2025")
    data = wnba.get_player_game_log(player_id="2999101")["data"]
    assert espn.calls == [
        "https://site.web.api.espn.com/apis/common/v3/sports/basketball/wnba/athletes/2999101/gamelog"
    ]
    assert data["season"] == "2025"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"player_id": ""}, "player_id is required"),
        ({"player_id": "abc"}, "player_id is required"),
        ({"player_id": "2999101", "season": "next"}, "Invalid season 'next'"),
        ({"player_id": "2999101", "season": "2025-27"}, "Invalid season '2025-27'"),
        ({"player_id": "2999101", "season_type": "playoffs"}, "Invalid season_type 'playoffs'"),
    ],
)
def test_invalid_arguments_are_text_errors_without_a_request(espn, kwargs, message):
    result = wnba.get_player_game_log(**kwargs)
    assert result["status"] is False and message in result["message"]
    assert espn.calls == []


def test_unknown_player_and_unknown_field_are_text_errors(espn):
    espn(error={"error": True, "status_code": 404, "message": "HTTP 404"})
    result = wnba.get_player_game_log(player_id="999999999")
    assert result["status"] is False
    assert result["message"] == "ESPN has no player 999999999 here. Get ESPN athlete ids from get_team_roster."

    espn("cfb_4432577_2022")
    result = cfb.get_player_game_log(player_id="4432577", season=2022, fields="bogus")
    assert result["status"] is False and "Unknown fields 'bogus'" in result["message"]


def test_season_with_no_games_warns(espn):
    espn(payload={"filters": [{"name": "league", "value": "wnba"}]})
    data = wnba.get_player_game_log(player_id="2999101", season=1990)["data"]
    assert (data["games"], data["count"]) == ([], 0)
    assert data["warnings"] == ["no regular games for player 2999101 in this season"]


@pytest.mark.parametrize("module", [mlb, nhl])
def test_roster_id_uses_the_same_game_log_reader(espn, module):
    espn(payload={"filters": []})
    result = module.get_player_game_log(player_id="12345", season_type="all")
    assert result["status"] and result["data"]["games"] == []
    assert espn.calls == [
        f"https://site.web.api.espn.com/apis/common/v3/sports/{module._connector.SPORT_PATH}/athletes/12345/gamelog"
    ]
    assert not module.get_player_game_log(player_id="not an id")["status"]
    assert len(espn.calls) == 1


@pytest.mark.parametrize("league", ["wnba", "cfb", "cbb", "nba", "nfl", "mlb", "nhl"])
def test_cli_registers_the_command(league):
    assert _REGISTRY[league]["get_player_game_log"] == {
        "required": ["player_id"],
        "optional": ["season", "season_type", "sort_by", "descending", "limit", "fields"],
    }


def test_nba_reads_espn_by_espn_id_not_stats_nba_com(espn):
    espn("nba_4594268_2025")
    data = nba.get_player_game_log(player_id="4594268", season=2025, season_type="postseason")["data"]

    assert espn.calls == [
        "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/4594268/gamelog?season=2025"
    ]
    assert (data["season"], data["count"]) == (2025, 15)
    assert {g["season_type"] for g in data["games"]} == {"postseason"}
    dates = [g["game_date"] for g in data["games"]]
    assert dates == sorted(dates)
    assert set(data["games"][0]["stats"]) >= {"minutes", "points", "totalRebounds", "assists"}


def test_nba_play_in_is_its_own_season_type(espn):
    espn("nba_4869342_2025")
    regular = nba.get_player_game_log(player_id="4869342", season=2025)["data"]
    play_in = nba.get_player_game_log(player_id="4869342", season=2025, season_type="playin")["data"]
    every = nba.get_player_game_log(player_id="4869342", season=2025, season_type="all")["data"]

    # ESPN names the group "2024-25 Play In Regular Season"; it must not count as regular season.
    assert (regular["count"], play_in["count"]) == (76, 2)
    assert {g["season_type"] for g in regular["games"]} == {"regular"}
    assert {g["season_type"] for g in play_in["games"]} == {"playin"}
    assert sorted({g["season_type"] for g in every["games"]}) == ["playin", "preseason", "regular"]
    assert every["count"] == 76 + 2 + 4


def test_nba_newest_first_shaping(espn):
    espn("nba_4869342_2025")
    data = nba.get_player_game_log(
        player_id="4869342", season=2025, season_type="all", sort_by="game_date", descending=True, limit=3
    )["data"]
    assert (data["total_rows"], data["returned_rows"]) == (82, 3)
    assert [g["season_type"] for g in data["games"]] == ["playin", "playin", "regular"]


def test_nba_latest_game_has_full_stats_without_a_projection(espn):
    espn("nba_4869342_2025")
    args = dict(player_id="4869342", season=2025, season_type="all", sort_by="game_date", descending=True, limit=1)
    full = nba.get_player_game_log(**args)["data"]["games"]
    assert len(full) == 1
    assert {"points", "totalRebounds", "assists"} <= set(full[0]["stats"])
    selected = nba.get_player_game_log(**args, fields="points,totalRebounds,assists")
    assert selected["data"]["games"][0]["stats"]["totalRebounds"] == full[0]["stats"]["totalRebounds"]


def test_stat_columns_distinguish_same_box_label_in_different_categories(espn):
    espn("nfl_3139477_2024")
    data = nfl.get_player_game_log(player_id="3139477", season=2024)["data"]
    columns = data["stat_columns"]
    assert columns["passingYards"]["category"] == "passing"
    assert columns["rushingYards"]["category"] == "rushing"
    assert columns["passingYards"]["label"] == columns["rushingYards"]["label"] == "YDS"
    assert _espn_base._game_log_columns({"names": ["stat"], "labels": [], "displayNames": []}) == {}


def test_nfl_super_bowl_row_and_position_stats(espn):
    espn("nfl_3139477_2024")
    data = nfl.get_player_game_log(player_id="3139477", season=2024, season_type="all")["data"]

    assert espn.calls == [
        "https://site.web.api.espn.com/apis/common/v3/sports/football/nfl/athletes/3139477/gamelog?season=2024"
    ]
    assert [g["season_type"] for g in data["games"]].count("regular") == 16
    assert [g["season_type"] for g in data["games"]].count("postseason") == 3
    super_bowl = data["games"][-1]
    assert (super_bowl["note"], super_bowl["result"]) == ("Super Bowl LIX", "L")
    assert {"passingYards", "passingTouchdowns", "rushingYards"} <= set(super_bowl["stats"])


def test_soccer_needs_a_league_and_reads_only_that_league(espn):
    result = football.get_player_game_log(player_id="384397", league_slug="")
    assert result["status"] is False and "league_slug is required" in result["message"]
    assert espn.calls == []

    espn("soccer_usa.1_384397_2025")
    data = football.get_player_game_log(player_id="384397", league_slug="usa.1", season=2025, season_type="all")["data"]
    # A soccer season is split across ESPN's two logs, so both are read.
    base = "https://site.web.api.espn.com/apis/common/v3/sports/soccer/usa.1/athletes/384397/gamelog"
    assert espn.calls == [base, base + "?season=2025"]
    # "Eastern Conference Playoffs - Round One" and "- Semifinals" are the postseason.
    types = [g["season_type"] for g in data["games"]]
    assert (types.count("regular"), types.count("postseason")) == (31, 3)
    assert {g["result"] for g in data["games"]} <= {"W", "D", "L"}
    assert {"totalGoals", "goalAssists", "totalShots"} <= set(data["games"][0]["stats"])
    assert all(g["game_date"] for g in data["games"])


def test_soccer_league_named_season_is_regular(espn):
    espn("soccer_eng.w.1_335326_2026")
    data = football.get_player_game_log(player_id="335326", league_slug="eng.w.1", season=2026)["data"]
    # ESPN names the WSL group "2026-27 English Women's Super League".
    assert data["count"] == 8
    assert {g["season_type"] for g in data["games"]} == {"regular"}


def test_soccer_without_a_season_asks_for_espns_season_explicitly(monkeypatch):
    payloads = {
        "gamelog": (FIXTURES / "soccer_usa.nwsl_346600_current.json").read_bytes(),
        "gamelog?season=2026": (FIXTURES / "soccer_usa.nwsl_346600_2026.json").read_bytes(),
    }
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        return payloads[url.rsplit("/", 1)[1]], None

    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    monkeypatch.setattr(_espn_base, "_cache", {})
    data = football.get_player_game_log(player_id="346600", league_slug="usa.nwsl", season_type="all")["data"]

    base = "https://site.web.api.espn.com/apis/common/v3/sports/soccer/usa.nwsl/athletes/346600/gamelog"
    assert calls == [base, base + "?season=2026"]
    types = [g["season_type"] for g in data["games"]]
    assert (data["season"], types.count("regular"), types.count("postseason")) == (2026, 26, 2)


def test_a_cup_inside_a_league_log_is_other(espn):
    espn("soccer_usa.nwsl_346600_current")
    every = football.get_player_game_log(player_id="346600", league_slug="usa.nwsl", season=2026, season_type="all")[
        "data"
    ]
    regular = football.get_player_game_log(player_id="346600", league_slug="usa.nwsl", season=2026)["data"]
    assert [g["season_type"] for g in every["games"]] == ["other"]
    assert regular["count"] == 0


def test_soccer_cli_requires_the_league():
    assert _REGISTRY["football"]["get_player_game_log"] == {
        "required": ["player_id", "league_slug"],
        "optional": ["season", "season_type", "sort_by", "descending", "limit", "fields"],
    }


def _serve_logs(monkeypatch, payloads):
    """Serve ESPN gamelog fixtures by URL tail (``gamelog`` / ``gamelog?season=2026``)."""
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        return (FIXTURES / payloads[url.rsplit("/", 1)[1]]).read_bytes(), None

    monkeypatch.setattr(_espn_base, "_http_fetch", fetch)
    monkeypatch.setattr(_espn_base, "_cache", {})
    return calls


BRA = {
    "gamelog": "soccer_bra.1_347456_current.json",
    "gamelog?season=2026": "soccer_bra.1_347456_2026.json",
}


def test_soccer_merges_both_logs_and_keeps_only_the_league(monkeypatch):
    # Without a season ESPN answers Serie A; season=2026 answers only Libertadores.
    calls = _serve_logs(monkeypatch, BRA)
    data = football.get_player_game_log(player_id="347456", league_slug="serie-a-brazil")["data"]

    base = "https://site.web.api.espn.com/apis/common/v3/sports/soccer/bra.1/athletes/347456/gamelog"
    assert calls == [base, base + "?season=2026"]
    assert data["season"] == 2026
    assert {g["competition"] for g in data["games"]} == {"Brazilian Serie A"}
    assert [g["game_id"] for g in data["games"]] == ["401841018", "401841115", "401841316", "401841345"]
    assert sum(int(g["stats"]["totalGoals"]) for g in data["games"]) == 4
    assert all(g["season_type"] == "regular" for g in data["games"])


def test_soccer_marks_an_all_zero_stat_line(monkeypatch):
    _serve_logs(monkeypatch, BRA)
    data = football.get_player_game_log(player_id="347456", league_slug="bra.1", season=2026)["data"]
    unused = [g["game_id"] for g in data["games"] if g["empty_stat_line"]]
    assert unused == ["401841115"]
    assert "1 match(es) have every stat at 0" in data["warnings"][0]


def test_soccer_other_league_reads_its_own_matches(monkeypatch):
    # The same two logs, asked for the Libertadores, keep only its matches.
    _serve_logs(monkeypatch, BRA)
    cup = football.get_player_game_log(
        player_id="347456", league_slug="conmebol.libertadores", season=2026, season_type="all"
    )["data"]
    assert {g["competition"] for g in cup["games"]} == {"CONMEBOL Libertadores"}
    assert cup["count"] == 2


def test_soccer_season_less_log_of_another_season_is_not_merged(monkeypatch):
    # Asked for 2025: the season-less log (2026) must not add its matches.
    payloads = {"gamelog": "soccer_bra.1_347456_current.json", "gamelog?season=2025": "soccer_bra.1_347456_2026.json"}
    _serve_logs(monkeypatch, payloads)
    data = football.get_player_game_log(player_id="347456", league_slug="bra.1", season=2025, season_type="all")["data"]
    assert data["count"] == 0 and data["season"] == 2025


@pytest.mark.parametrize(
    ("module", "season", "asked"),
    [
        (nba, "2024-25", "2025"),
        (nba, "2024/2025", "2025"),
        (nba, "2099-00", "2100"),
        (cbb, "2024-25", "2025"),
        (nfl, "2024-25", "2024"),
        (cfb, "2022-23", "2022"),
        (nba, " 2025 ", "2025"),
    ],
)
def test_a_season_span_becomes_the_year_espn_files_it_under(espn, module, season, asked):
    espn(payload={"filters": []})
    module.get_player_game_log(player_id="4594268", season=season)
    assert espn.calls[-1].endswith(f"/athletes/4594268/gamelog?season={asked}")


def test_nba_unknown_player_points_nba_com_ids_to_the_stats_log(espn):
    espn(error={"error": True, "status_code": 404, "message": "HTTP 404"})
    result = nba.get_player_game_log(player_id="1630567")
    assert result["status"] is False
    assert "NBA.com ids" in result["message"] and "get_nbastats_game_log" in result["message"]
