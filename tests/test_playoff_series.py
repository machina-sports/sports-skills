"""A team's schedule says how many games each side won in a playoff series.

ESPN names every playoff game ("NBA Finals - Game 5") but the name was dropped, so a
4-1 Finals was counted from a list of games and came out as 4-2.
"""

import pytest

from sports_skills import _espn_base, mlb, nba, nhl, wnba

SPURS, KNICKS, CAVS = ("24", "San Antonio Spurs"), ("18", "New York Knicks"), ("5", "Cleveland Cavaliers")


def _game(number, date, note, home, away, home_score, away_score, status="STATUS_FINAL"):
    sides = [("home", home, home_score, away_score), ("away", away, away_score, home_score)]
    final = status == "STATUS_FINAL"
    return {
        "id": str(number),
        "date": date,
        "name": f"{away[1]} at {home[1]}",
        "seasonType": {"id": "3"},
        "competitions": [
            {
                "date": date,
                "notes": [{"type": "event", "headline": note}] if note else [],
                "status": {"type": {"name": status, "completed": final, "state": "post" if final else "pre"}},
                "competitors": [
                    {
                        "homeAway": side,
                        "team": {"id": team[0], "displayName": team[1]},
                        **({"score": {"displayValue": str(own), "value": own}, "winner": own > other} if final else {}),
                    }
                    for side, team, own, other in sides
                ],
            }
        ],
    }


FINALS = [
    _game(4, "2026-06-04T00:30Z", "NBA Finals - Game 1", SPURS, KNICKS, 95, 105),
    _game(5, "2026-06-06T00:30Z", "NBA Finals - Game 2", SPURS, KNICKS, 104, 105),
    _game(6, "2026-06-09T00:30Z", "NBA Finals - Game 3", KNICKS, SPURS, 111, 115),
    _game(7, "2026-06-11T00:30Z", "NBA Finals - Game 4", KNICKS, SPURS, 107, 106),
    _game(8, "2026-06-14T00:30Z", "NBA Finals - Game 5", SPURS, KNICKS, 90, 94),
]
EAST = [_game(3, "2026-05-26T00:00Z", "East Finals - Game 1", CAVS, KNICKS, 93, 130)]


def _schedule(monkeypatch, games, module=nba):
    page = {"team": {"id": "18", "displayName": "New York Knicks"}, "events": games}
    asked = []
    monkeypatch.setattr(_espn_base, "espn_request", lambda *a, **k: asked.append(a) or page)
    result = module.get_team_schedule(team_id="18", season=2026, season_type="postseason")
    assert result["status"] is True, result
    assert asked[-1][2] == {"season": 2026, "seasontype": "3"}
    return result["data"]


@pytest.mark.parametrize("module", [nba, nhl, mlb, wnba])
def test_says_how_many_games_each_side_won_in_a_series(monkeypatch, module):
    data = _schedule(monkeypatch, EAST + FINALS, module)
    assert data["playoff_series"] == [
        {"round": "East Finals", "games_won": {"New York Knicks": 1, "Cleveland Cavaliers": 0}},
        {"round": "NBA Finals", "games_won": {"New York Knicks": 4, "San Antonio Spurs": 1}},
    ]
    assert data["events"][-1]["event_note"] == "NBA Finals - Game 5"


def test_a_doubleheader_is_no_playoff_series(monkeypatch):
    """The Dodgers had a series "Doubleheader", 1-1 with the Yankees, and the Yankees' own division series went missing."""
    pages = {
        "2": [
            {**_game(10 * month + number, f"2026-0{month}-19T{number + 15}:00Z", f"Doubleheader - Game {number}", KNICKS, team, 5, 3), "seasonType": {"id": "2"}}
            for month, team, number in ((3, SPURS, 1), (4, CAVS, 1), (4, CAVS, 2))
        ],
        "3": FINALS,
    }
    pages[None] = pages["2"]

    def request(sport_path, resource="scoreboard", params=None, max_retries=3, **_):
        return {"team": {"id": "18", "displayName": "New York Knicks"}, "events": pages[(params or {}).get("seasontype")]}

    monkeypatch.setattr(_espn_base, "espn_request", request)
    result = mlb.get_team_schedule(team_id="18", season=2026)
    assert result["status"] is True, result
    assert result["data"]["playoff_series"] == [
        {"round": "NBA Finals", "games_won": {"New York Knicks": 4, "San Antonio Spurs": 1}}
    ]


def test_counts_only_the_games_already_played(monkeypatch):
    nxt = _game(6, "2026-06-09T00:30Z", "NBA Finals - Game 3", KNICKS, SPURS, 0, 0, "STATUS_SCHEDULED")
    (series,) = _schedule(monkeypatch, [*FINALS[:2], nxt])["playoff_series"]
    assert series["games_won"] == {"New York Knicks": 2, "San Antonio Spurs": 0}


def test_leaves_out_a_series_with_a_game_missing(monkeypatch):
    assert "playoff_series" not in _schedule(monkeypatch, FINALS[:2] + FINALS[3:])


def test_a_schedule_without_a_series_is_unchanged(monkeypatch):
    data = _schedule(monkeypatch, [_game(1, "2025-11-01T00:00Z", None, SPURS, KNICKS, 95, 105)])
    assert "playoff_series" not in data
    assert "event_note" not in data["events"][0]


# MLB 2023: ESPN labels the two games of one wild card series two ways.
TEX, TB, ARI, MIL, HOU = (("13", "Texas Rangers"), ("30", "Tampa Bay Rays"), ("29", "Arizona Diamondbacks"),
                          ("8", "Milwaukee Brewers"), ("18", "Houston Astros"))
AL_WILD_CARD = [
    _game(401581110, "2023-10-03T19:08Z", "AL Wild Card - Game 1", TB, TEX, 0, 4),
    _game(401581111, "2023-10-04T19:08Z", "ALWC - Game 2", TB, TEX, 1, 7),
]
NL_WILD_CARD = [
    _game(401581119, "2023-10-03T23:08Z", "NL Wild Card - Game 1", MIL, ARI, 3, 6),
    _game(401581120, "2023-10-04T23:08Z", "NLWC - Game 2", MIL, ARI, 2, 5),
]
ALCS = [
    _game(401581130 + n, f"2023-10-{15 + n}T00:00Z", f"ALCS - Game {n}", *((HOU, TEX) if n in (1, 2, 6, 7) else (TEX, HOU)),
          *{1: (0, 2), 2: (4, 5), 3: (5, 8), 4: (5, 10), 5: (4, 5), 6: (2, 9), 7: (2, 11)}[n])
    for n in range(1, 8)
]


def _mlb(monkeypatch, games, team=TEX, whole=False):
    """The public schedule, with ESPN answered at urllib.request.urlopen."""
    import io
    import json
    import urllib.request

    sent = []

    def urlopen(req, timeout=None, **kwargs):
        sent.append(req.full_url)
        reply = io.BytesIO(json.dumps({"team": {"id": team[0], "displayName": team[1]}, "events": games}).encode())
        reply.status, reply.headers = 200, {}
        reply.__enter__, reply.__exit__ = (lambda: reply), (lambda *exc: False)
        return reply

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(_espn_base.RateLimiter, "acquire", lambda self: None)
    monkeypatch.setattr(_espn_base, "_cache", {})
    result = mlb.get_team_schedule(team_id=team[0], season=2023, season_type="postseason")
    assert result["status"] is True, result
    assert len(sent) == 1 and "seasontype=3" in sent[0]
    return result["data"] if whole else result["data"].get("playoff_series")


def test_one_series_labeled_two_ways_is_counted_whole(monkeypatch):
    """ESPN: AL Wild Card - Game 1, ALWC - Game 2. The Rangers won 2-0, not 1-0."""
    series = _mlb(monkeypatch, AL_WILD_CARD + ALCS)
    assert series == [
        {"round": "AL Wild Card", "games_won": {"Texas Rangers": 2, "Tampa Bay Rays": 0}},
        {"round": "ALCS", "games_won": {"Texas Rangers": 4, "Houston Astros": 3}},
    ]
    assert [list(s["games_won"]) for s in series] == [["Texas Rangers", "Tampa Bay Rays"],
                                                      ["Texas Rangers", "Houston Astros"]]


def test_the_round_is_named_by_its_first_game(monkeypatch):
    series = _mlb(monkeypatch, NL_WILD_CARD[::-1], ARI)
    assert series == [{"round": "NL Wild Card", "games_won": {"Arizona Diamondbacks": 2, "Milwaukee Brewers": 0}}]


def test_regular_season_meetings_before_the_series_are_not_counted(monkeypatch):
    earlier = [_game(401469990, "2023-09-04T23:05Z", None, TEX, HOU, 2, 3)]  # the Astros first, in September
    earlier += [_game(401470000 + n, f"2023-09-{10 + n}T23:05Z", None, TEX, TB, 5, 3 + n) for n in range(3)]
    series = _mlb(monkeypatch, earlier + AL_WILD_CARD + ALCS)
    assert series == [
        {"round": "AL Wild Card", "games_won": {"Texas Rangers": 2, "Tampa Bay Rays": 0}},
        {"round": "ALCS", "games_won": {"Texas Rangers": 4, "Houston Astros": 3}},
    ]


@pytest.mark.parametrize("note", [None, "NBA Finals - Game 5 - Suspended"])
def test_a_series_whose_last_game_is_unnumbered_is_left_out(monkeypatch, note):
    """The Knicks won 4-1; without Game 5's number it read 3-1."""
    last = _game(8, "2026-06-14T00:30Z", note, SPURS, KNICKS, 90, 94)
    assert "playoff_series" not in _schedule(monkeypatch, FINALS[:4] + [last])


def test_a_postponed_game_played_later_counts_once(monkeypatch):
    """2022 ALDS, Yankees and Guardians: Game 2 was rained out and made up."""
    nyy, cle = ("10", "New York Yankees"), ("5", "Cleveland Guardians")
    games = [
        _game(401467550, "2022-10-11T23:37Z", "ALDS - Game 1", nyy, cle, 4, 1),
        _game(401467551, "2022-10-13T23:37Z", "ALDS - Game 2 - Inclement Weather - Makeup date Oct 14", nyy, cle,
              0, 0, "STATUS_POSTPONED"),
        _game(401498830, "2022-10-14T17:07Z", "ALDS - Game 2 - Makeup from Oct 13", nyy, cle, 2, 4),
        _game(401467552, "2022-10-15T23:07Z", "ALDS - Game 3", cle, nyy, 6, 5),
        _game(401467553, "2022-10-16T23:07Z", "ALDS - Game 4", cle, nyy, 2, 4),
        _game(401499418, "2022-10-18T21:07Z", "ALDS - GAME 5 - Makeup from Oct 17", nyy, cle, 5, 1),
    ]
    assert _mlb(monkeypatch, games, nyy) == [
        {"round": "ALDS", "games_won": {"New York Yankees": 3, "Cleveland Guardians": 2}},
    ]


def _undated(game):
    for row in (game, game["competitions"][0]):
        row.pop("date")
    return game


def test_an_undated_postponed_game_is_not_read(monkeypatch):
    """2020: ESPN's postponed rows can come without a date. The schedule must still load."""
    nyy, cle = ("10", "New York Yankees"), ("5", "Cleveland Guardians")
    games = [
        _game(401467550, "2022-10-11T23:37Z", "ALDS - Game 1", nyy, cle, 4, 1),
        _undated(_game(401467551, "2022-10-13T23:37Z", "ALDS - Game 2", nyy, cle, 0, 0, "STATUS_POSTPONED")),
        _game(401498830, "2022-10-14T17:07Z", "ALDS - Game 2 - Makeup from Oct 13", nyy, cle, 2, 4),
        _game(401467552, "2022-10-15T23:07Z", "ALDS - Game 3", cle, nyy, 6, 5),
    ]
    assert _mlb(monkeypatch, games, nyy) == [
        {"round": "ALDS", "games_won": {"Cleveland Guardians": 2, "New York Yankees": 1}},
    ]


def test_an_undated_canceled_first_game_is_not_read(monkeypatch):
    called_off = _undated(_game(401581109, "2023-10-03T19:08Z", "AL Wild Card - Game 1", TB, TEX, 0, 0,
                                "STATUS_CANCELED"))
    assert _mlb(monkeypatch, [called_off] + AL_WILD_CARD) == [
        {"round": "AL Wild Card", "games_won": {"Texas Rangers": 2, "Tampa Bay Rays": 0}},
    ]


def test_a_series_is_left_out_when_its_second_label_is_shared(monkeypatch):
    """The wild card is "AL Wild Card" then "ALWC"; another pairing's game is also "ALWC"."""
    stray = _game(9, "2023-10-05T19:08Z", "ALWC - Game 3", TEX, ("99", "Other Club"), 5, 1)
    assert _mlb(monkeypatch, AL_WILD_CARD + [stray] + ALCS) == [
        {"round": "ALCS", "games_won": {"Texas Rangers": 4, "Houston Astros": 3}},
    ]


def test_a_round_label_shared_with_a_third_team_leaves_both_out(monkeypatch):
    """A "Game 5" against another club (or the same name under another id): which series is it in?"""
    stray = _game(9, "2026-06-16T00:30Z", "NBA Finals - Game 6", ("1", "Atlanta Hawks"), KNICKS, 90, 94)
    assert _schedule(monkeypatch, EAST + FINALS + [stray])["playoff_series"] == [
        {"round": "East Finals", "games_won": {"New York Knicks": 1, "Cleveland Cavaliers": 0}},
    ]
    other = _game(8, "2026-06-14T00:30Z", "NBA Finals - Game 5", ("99", SPURS[1]), KNICKS, 90, 94)
    assert "playoff_series" not in _schedule(monkeypatch, FINALS[:4] + [other])


def _normalized(monkeypatch, games):
    """The schedule's rows as the series count reads them."""
    return _mlb(monkeypatch, games, whole=True)["events"]


def test_a_game_with_three_sides_is_left_out(monkeypatch):
    rows = _normalized(monkeypatch, AL_WILD_CARD)
    first = rows[0]["competitors"][0]
    rows[0]["competitors"].append({**first, "team": {**first["team"], "id": "99", "name": "Third Team"}})
    assert _espn_base._playoff_series(rows[:1]) == []
    rows = _normalized(monkeypatch, AL_WILD_CARD)
    rows[0]["competitors"][0]["team"] = {**rows[0]["competitors"][0]["team"], "id": TEX[0]}  # one team twice
    assert _espn_base._playoff_series(rows[:1]) == []


def test_a_series_with_a_game_without_one_winner_is_left_out(monkeypatch):
    rows = _normalized(monkeypatch, AL_WILD_CARD)
    assert _espn_base._playoff_series(rows)[0]["games_won"] == {"Texas Rangers": 2, "Tampa Bay Rays": 0}
    for winners in ((False, False), (True, True)):
        for side, winner in zip(rows[1]["competitors"], winners):
            side["winner"] = winner
        assert _espn_base._playoff_series(rows) == []


def test_a_series_under_way_counts_its_finished_games(monkeypatch):
    """2019 ALDS labels: "ALDS - GAME 1"."""
    nyy, mnn = ("10", "New York Yankees"), ("9", "Minnesota Twins")
    games = [
        _game(401169076, "2019-10-04T23:07Z", "ALDS - GAME 1", nyy, mnn, 10, 4),
        _game(401169080, "2019-10-05T21:07Z", "ALDS - GAME 2", nyy, mnn, 0, 0, "STATUS_SCHEDULED"),
    ]
    assert _mlb(monkeypatch, games, nyy) == [{"round": "ALDS", "games_won": {"New York Yankees": 1, "Minnesota Twins": 0}}]
