"""Who leads a team in points this season: the season's leaders, not the sum of its last few games."""

import threading

import pytest

from sports_skills import _espn_base, nba
from sports_skills.nba import _connector


def _player(name, games, points, rebounds=0, assists=0):
    def pair(stat, total):
        return [{"name": stat, "value": float(total), "displayValue": str(total)},
                {"name": f"avg{stat.capitalize()}", "value": total / games, "displayValue": f"{total / games:.1f}"}]

    return {"athlete": {"displayName": name}, "statistics": [
        {"name": "general", "stats": [{"name": "gamesPlayed", "value": float(games)}, *pair("rebounds", rebounds)]},
        {"name": "offensive", "stats": [*pair("points", points), *pair("assists", assists)]},
    ]}


LAKERS = [_player("Luka Doncic", 24, 876, 160, 187), _player("Austin Reaves", 23, 585, 93, 120),
          _player("Walker Kessler", 28, 356, 320, 58), _player("Collin Sexton", 28, 282, 52, 63)]
PISTONS = [_player("Cade Cunningham", 15, 363), _player("Daniss Jenkins", 29, 449)]


@pytest.fixture
def page(monkeypatch):
    """ESPN's page of every player's season with a team. ``page.reads`` has what was asked of it."""
    reads = []

    def show(players=(), year=2027, kind=2, error=None):
        def request(sport_path, resource, params=None, **kwargs):
            reads.append((resource, params))
            if error:
                raise error
            return {"requestedSeason": {"year": year, "type": kind}, "results": [{"name": "game", "leaders": list(players)}]}

        monkeypatch.setattr(_espn_base, "espn_request", request)

    show.reads = reads
    return show


@pytest.fixture
def last_games(monkeypatch):
    """The team's last games, in which somebody else scored the most."""
    game = {"id": "1", "status": "closed", "start_ts": 1, "game_date": "2026-12-20", "competitors": [
        {"team": {"id": "13", "abbreviation": "LAL"}, "score": "30"}, {"team": {"id": "9", "abbreviation": "OPP"}, "score": "20"}]}
    box = {"header": {"id": "1", "competitions": [{"status": {"type": {"completed": True}}, "competitors": game["competitors"]}]},
           "boxscore": {"players": [
               {"team": {"id": team}, "statistics": [{"labels": ["MIN", "PTS"], "athletes": [
                   {"athlete": {"id": team, "displayName": who}, "stats": ["30", points]}]}]}
               for team, who, points in (("13", "Austin Reaves", "30"), ("9", "Somebody", "20"))]}}
    monkeypatch.setattr(_connector, "get_team_schedule", lambda request: {"team": {"id": "13"}, "season": 2027, "events": [game]})
    monkeypatch.setattr(_connector, "espn_summary", lambda *a, **k: box)


@pytest.fixture
def team_stats(monkeypatch):
    monkeypatch.setattr(_connector, "espn_team_id", lambda path, team: ("13", None))
    monkeypatch.setattr(_connector, "espn_core_request", lambda *a, **k: {"splits": {"categories": []}})
    monkeypatch.setattr(_connector, "name_subject", lambda result, *a: result)


def test_the_last_games_say_so_and_have_the_seasons_leaders_beside_them(page, last_games):
    """"Austin Reaves leads the Lakers with 268 points in 10 games this season": Doncic has 36.5 a game."""
    page(LAKERS)
    data = nba.get_team_scoring(team_id="13", limit=1)["data"]
    assert data["note"] == ("Only the team's last game: wins, losses, games and players are not the season's. "
                            "Who leads the team over the season is in season_leaders.")
    leaders = data["season_leaders"]
    assert leaders["season"] == "2026-27 regular season"
    assert leaders["points"] == [
        {"player": "Luka Doncic", "per_game": 36.5, "total": 876, "games": 24},
        {"player": "Austin Reaves", "per_game": 25.4, "total": 585, "games": 23},
        {"player": "Walker Kessler", "per_game": 12.7, "total": 356, "games": 28},
    ]
    assert [row["player"] for row in leaders["assists"]] == ["Luka Doncic", "Austin Reaves", "Collin Sexton"]
    assert leaders["note"] == ("By average per game, the usual measure: say that it is per game. "
                               "Only games for this team count, and a player may have left it since.")
    assert page.reads == [("teams/13/athletes/statistics", {"season": 2027, "seasontype": 2})]
    assert data["players"] == [{"player_id": "13", "name": "Austin Reaves", "points": 30, "games_played": 1,
                                "points_per_game": 30.0, "by_event": {"1": 30}}]


def test_the_leader_in_total_is_named_when_it_is_another_player(page, team_stats):
    page(PISTONS)
    leaders = nba.get_team_stats(team_id="Pistons", season_year=2027)["data"]["season_leaders"]
    assert leaders["points"][0] == {"player": "Cade Cunningham", "per_game": 24.2, "total": 363, "games": 15}
    assert leaders["note"].endswith(" In points Cade Cunningham leads per game, in 15 games, but the most in total: "
                                   "Daniss Jenkins, 449 in 29. Then name both, with their games.")


def test_everyone_level_on_the_total_is_named_beside_a_leader_with_one_game(page, team_stats):
    """Aaron Gordon led the Clippers in rebounds with 7.0 a game, in his only game; two others had 137."""
    page([_player("Brook Lopez", 28, 280, 137), _player("Aaron Gordon", 1, 10, 7), _player("Rui Hachimura", 22, 220, 137)])
    note = nba.get_team_stats(team_id="Clippers", season_year=2027)["data"]["season_leaders"]["note"]
    assert note.endswith(" In rebounds Aaron Gordon leads per game, in 1 game, but the most in total: "
                         "Rui Hachimura, 137 in 22; Brook Lopez, 137 in 28. Then name both, with their games.")


@pytest.mark.parametrize("broken", [
    {"error": TimeoutError("budget exhausted")},
    {"players": []},
    {"players": [{"athlete": {}}]},
    {"players": LAKERS, "year": 2026},  # another season than the one asked for
    {"players": LAKERS, "kind": 3},
])
def test_leaders_that_cannot_be_read_never_leave_the_short_sum_as_the_seasons(page, last_games, team_stats, broken):
    page(**broken)
    data = nba.get_team_scoring(team_id="13", limit=1)["data"]
    assert "season_leaders" not in data
    assert data["note"].endswith("not the season's. The season's leaders could not be read: don't give these totals as the season's.")
    assert "season_leaders" not in nba.get_team_stats(team_id="Lakers", season_year=2027)["data"]


def test_the_postseason_has_its_own_leaders(page, last_games):
    page(LAKERS, kind=3)
    data = nba.get_team_scoring(team_id="13", limit=1, season_type="postseason")["data"]
    assert data["season_leaders"]["season"] == "2026-27 postseason"
    assert page.reads == [("teams/13/athletes/statistics", {"season": 2027, "seasontype": 3})]


@pytest.mark.parametrize("part", ["preseason", "playin"])
def test_a_part_of_the_season_espn_has_no_leaders_for_asks_nothing(page, last_games, part):
    page(LAKERS)
    data = nba.get_team_scoring(team_id="13", limit=1, season_type=part)["data"]
    assert "season_leaders" not in data and data["note"].endswith("don't give these totals as the season's.")
    assert page.reads == []


def test_a_leaders_page_that_hangs_does_not_cost_the_last_games(last_games, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(_espn_base, "espn_request", lambda *a, **k: release.wait(5))
    monkeypatch.setattr(_connector, "_SCORING_SECONDS", 0.6)
    monkeypatch.setattr(_connector, "_LEADERS_SECONDS", 0.2)
    try:
        result = nba.get_team_scoring(team_id="13", limit=1)
    finally:
        release.set()
    assert result["status"], result["message"]
    assert result["data"]["players"][0]["points"] == 30 and "season_leaders" not in result["data"]
