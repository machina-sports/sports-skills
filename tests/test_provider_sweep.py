import pytest
from scripts import provider_sweep as sweep
from scripts.repair_cases import competitions, live_matrix

STAMP = "2026-12-15T18:00:00Z"
START = "2026-12-15T17:00:00Z"


@pytest.mark.parametrize("source", list(live_matrix()))
def test_all_competitions_validate_external_source(source, monkeypatch):
    monkeypatch.setattr(sweep, "now", lambda: source["as_of"])
    for key in ("target", "scoreboard"):
        source[key]["provider_namespace"] = "sports-skills/test-feed"
    assert sweep.supplied_case(source)["source"] == source
    source["scoreboard"]["provider_namespace"] = "sports-skills/wrong"
    with pytest.raises(ValueError):
        sweep.supplied_case(source)


def gamma():
    item = dict(module="tennis", league="atp", series="1", code="atp")
    game = dict(
        live=True,
        ended=False,
        sport=dict(sport="atp", ordering="home", series=1),
        startTime=START,
        updatedAt=STAMP,
        period="S2",
        gameId=4,
        score="6-3, 0-1",
        teams=[dict(id=i + 1, name=role, ordering=role, league="atp") for i, role in enumerate(sweep.SIDES)],
    )
    return item, game


def test_score_order_and_holds():
    item, game = gamma()
    source = sweep.gamma_game(item, game, STAMP)["source"]
    assert [r["score"] for r in source["scoreboard"]["events"][0]["competitors"]] == ["6 0", "3 1"]
    for change in [
        dict(score=None),
        dict(score="6-"),
        dict(updatedAt=START),
        dict(ended=True),
        dict(teams=game["teams"][::-1]),
    ]:
        with pytest.raises(ValueError):
            sweep.gamma_game(item, {**game, **change}, STAMP)


def test_all_registry_rows_survive_outage_and_conflicting_duplicates(monkeypatch):
    item, g = gamma()
    monkeypatch.setattr(sweep, "now", lambda: STAMP)
    monkeypatch.setattr(sweep, "catalog", lambda provider: [item] if provider == "polymarket" else [])
    monkeypatch.setattr(sweep, "gamma_rows", lambda: [g, g, {**g, "score": "6-3, 1-1"}])
    monkeypatch.setattr(sweep, "milestones", lambda: [])
    monkeypatch.setattr(sweep, "supplemental", lambda *_: None)
    monkeypatch.setattr(sweep, "race", lambda: None)
    monkeypatch.setattr(sweep, "ncaa_board", lambda code: [])

    def outage(code):
        raise OSError("offline")

    monkeypatch.setattr(sweep, "pro_board", outage)
    report = sweep.sweep()
    assert len(report["coverage"]) == len(list(competitions()))
    assert not report["cases"]
    assert any("Conflicting" in row["reason"] for row in report["issues"])
    assert any("offline" in row["reason"] for row in report["issues"])


def test_ncaa_score_zero_and_timezone():
    game = dict(
        start_date="12-15-2026",
        start_time="12:00PM ET",
        game_id="one",
        status="live",
        period="1st",
        home_team="A",
        away_team="B",
        home_score="0",
        away_score="2",
        home_seo="a",
        away_seo="b",
    )
    result = sweep.ncaa_game("cbb", game, STAMP)["source"]["scoreboard"]["events"][0]
    assert result["start_time"] == "2026-12-15T12:00:00-05:00"
    assert result["competitors"][0]["score"] == "0"
    with pytest.raises(ValueError):
        sweep.ncaa_game("cbb", dict(game, home_score=None), STAMP)


def test_openf1_requires_complete_order_and_current_session():
    session = dict(date_start=START, date_end="2026-12-15T19:00:00Z", session_key=2, session_name="Race")
    drivers = [dict(session_key=2, driver_number=i, full_name=f"Driver {i}") for i in (1, 2)]
    positions = [dict(session_key=2, driver_number=i, position=3 - i, date=STAMP) for i in (1, 2)]
    assert sweep.race_case(session, drivers, positions, STAMP)["source"]["target"]["league"] == "f1"
    for bad in [positions[:1], positions + [dict(positions[0], position=1)]]:
        with pytest.raises(ValueError):
            sweep.race_case(session, drivers, bad, STAMP)


def test_cricket_requires_matching_innings():
    m = dict(id="m", start_date=START, details=dict(league="ODI (W)", home_team_id="h", away_team_id="a"))
    board = {
        "home": "Home",
        "away": "Away",
        "Current Batting Team": "Home",
        "Current Innings Runs": "20",
        "Current Innings": "1",
    }
    details = dict(
        batting="home",
        status="live",
        side_orientation="milestone",
        current_inning=1,
        home_overs=4,
        home_score=20,
        home_wickets=2,
        away_score=0,
        away_wickets=0,
        cricket_result=dict(scoreboard=board, status_text="Match in Progress"),
    )
    reply = dict(live_data=dict(type="cricket_match", milestone_id="m", details=details))
    case = sweep.cricket_game(m, reply, STAMP)
    assert case["source"]["scoreboard"]["events"][0]["competitors"][0]["score"] == "20/2"
    board["Current Innings Runs"] = "22"
    with pytest.raises(ValueError):
        sweep.cricket_game(m, reply, STAMP)


def test_soccer_binds_sides_and_uses_match_score():
    m = dict(
        id="m",
        type="soccer_tournament_multi_leg",
        start_date=START,
        details=dict(main_game_event_ticker="KXEPLGAME-ID", home_team_id="h", away_team_id="a"),
    )
    details = dict(
        status="live",
        match_status="Playing",
        home_same_game_score=1,
        away_same_game_score=0,
        home_aggregate_score=3,
        status_text="2nd - 62'",
        last_frame_ts=STAMP,
    )
    reply = dict(live_data=dict(type=m["type"], milestone_id="m", details=details))
    event = dict(
        event_ticker="KXEPLGAME-ID",
        series_ticker="KXEPLGAME",
        markets=[dict(custom_strike=dict(soccer_team=i), yes_sub_title=i.upper()) for i in ("a", "h")],
    )
    item = dict(code="KXEPLGAME", league="premier-league")
    case = sweep.soccer_game(m, reply, STAMP, item, event)
    assert case["source"]["scoreboard"]["events"][0]["competitors"][0] == sweep.team("home", "h", "H", 1)
    details["show_penalties"] = True
    with pytest.raises(ValueError):
        sweep.soccer_game(m, reply, STAMP, item, event)


@pytest.mark.parametrize("code", ["nba", "gleague", "mlb", "nhl"])
def test_pro_scoreboards_hold_missing_scores(code):
    g = dict(
        gameStatus=2,
        gameId="123",
        gameTimeUTC=START,
        gameStatusText="Q2",
        gameState="LIVE",
        id=123,
        periodDescriptor=dict(number=2),
        clock=dict(timeRemaining="5:30"),
        startTimeUTC=START,
        gamePk=123,
        status=dict(detailedState="In Progress"),
        linescore=dict(inningState="Top", currentInningOrdinal="3rd"),
        gameDate=START,
        teams={},
    )
    for i, s in enumerate(sweep.SIDES, 1):
        g[s + "Team"] = dict(id=i, teamId=i, abbrev=s, teamCity="City", teamName=s, score=0)
        g["teams"][s] = dict(team=dict(id=i, name=s), score=0)
    assert sweep.pro_game(code, g, STAMP)["source"]["target"]["event_id"] == "123"
    del g["homeTeam"]["score"], g["teams"]["home"]["score"]
    with pytest.raises(KeyError):
        sweep.pro_game(code, g, STAMP)


@pytest.mark.parametrize("league", ["00", "20"])
def test_official_stats_route_is_scoped(monkeypatch, league):
    from sports_skills.nba import _stats

    day = "2026-12-15"
    board = dict(gameDate=day, leagueId=league, games=[dict(gameId=league + "12345678")])

    def request(endpoint, params, **kwargs):
        assert endpoint == "scoreboardv3"
        assert params == {"LeagueID": league, "GameDate": day}
        return {"scoreboard": board}

    monkeypatch.setattr(_stats, "_request", request)
    assert sweep.daily_scoreboard(league, day) == board
    board["leagueId"] = "other"
    with pytest.raises(ValueError):
        sweep.daily_scoreboard(league, day)
    board.update(leagueId=league, gameDate="2026-12-14")
    with pytest.raises(ValueError):
        sweep.daily_scoreboard(league, day)


@pytest.mark.parametrize("code,league", [("nba", "00"), ("gleague", "20")])
def test_sweep_uses_official_stats_without_cdn(monkeypatch, code, league):
    def read(identifier, day):
        assert identifier == league
        return {"games": [{"gameStatus": 1}, {"gameStatus": 2}]}

    monkeypatch.setattr(sweep, "daily_scoreboard", read)
    assert sweep.pro_board(code) == [{"gameStatus": 2}]


@pytest.mark.parametrize("code", ["eur", "pga", "lpga"])
def test_golf_holds_completed_events(monkeypatch, code):
    from scripts import extra_boards as boards

    board = dict(
        tournament=dict(urn="urn:bbc:sportsdata:golf:tournament:" + boards.TOURS[code]),
        status="PostEvent",
        type="strokeplay",
        participants=[
            dict(id=str(i), name=dict(fullName=f"Player {i}"), totalScore=dict(value=v))
            for i, v in enumerate(["E", "-3"])
        ],
        id="one",
        startDateTime=START,
        currentRound=2,
    )
    monkeypatch.setattr(boards, "bbc", lambda *_: dict(leaderboard=board))
    assert not boards.golf(code)
    board["status"] = "InPlay"
    result = sweep.capture("bbc", "golf", code, *boards.golf(code)[0], STAMP)
    assert result["source"]["target"]["league"] == code


def test_county_two_innings(monkeypatch):
    from scripts import extra_boards as boards

    event = dict(
        status="InPlay",
        tournament=dict(name="County Championship Division One"),
        id="one",
        startDateTime=START,
        participants={
            s + "Team": dict(alignment=s, name=s, id=s, innings=[dict(runs=125, wickets=10), dict(runs=0, wickets=0)])
            for s in sweep.SIDES
        },
    )
    monkeypatch.setattr(boards, "bbc", lambda *_: dict(eventGroups=[dict(secondaryGroups=[dict(events=[event])])]))
    source = sweep.capture("bbc", "cricket", "cch", *next(boards.county()), STAMP)["source"]
    assert source["scoreboard"]["events"][0]["competitors"][0]["score"] == "125/10 & 0/0"


@pytest.mark.parametrize("code", list(sweep.extra_boards.LEAGUES))
def test_nevobo_only_explicit_live_games(monkeypatch, code):
    from scripts import extra_boards as boards

    day = boards.datetime.now(boards.ZoneInfo("Europe/Amsterdam")).date().isoformat()
    monkeypatch.setattr(boards, "_poule_path", lambda _: code)
    game = dict(
        poule="/competitie/poules/" + code,
        tijdstip=day + "T01:00:00+01:00",
        status=dict(waarde="gepland"),
        setstanden=[dict(set=1, puntenA=8, puntenB=0)],
        teams=[f"/competitie/pouleindelingen/{code}/{s}" for s in ("a", "b")],
        uuid="match",
    )

    def read(path, params=None):
        if params:
            return {"hydra:member": [game], "hydra:totalItems": 1}
        return {"@id": path, "poule": game["poule"], "team": path, "omschrijving": path[-1]}

    monkeypatch.setattr(boards._nevobo, "_hydra_request", read)
    assert not list(boards.nevobo(code))
    game["status"]["waarde"] = "bezig"
    assert next(boards.nevobo(code))[3][1]["score"] == "0"
    game["status"]["waarde"] = "gespeeld"
    assert not list(boards.nevobo(code))


def test_tiebreak_preserves_games_and_points():
    item, game = gamma()
    case = sweep.gamma_game(item, dict(game, score="3-6, 7-6(7-5), 1-0"), STAMP)
    event = case["source"]["scoreboard"]["events"][0]
    assert [r["score"] for r in event["competitors"]] == ["3 7 1", "6 6 0"]
    assert case["recovery"]["raw_score"] == "3-6, 7-6(7-5), 1-0"
    for score in ["7-6(5-7)", "7-6(7-6)", "6-3(7-3)", "6-7(7-9)!", "6-7(5-6)", "7-6(10-1)"]:
        with pytest.raises(ValueError):
            sweep.gamma_game(item, dict(game, score=score), STAMP)


def test_refresh_only_newer_matching_live_event(monkeypatch):
    item, game = gamma()
    game["id"] = "123"
    old = dict(game, updatedAt=START)
    monkeypatch.setattr(sweep, "now", lambda: STAMP)

    def run(detail):
        def request(path, ttl):
            assert path == "/events/123"
            return detail

        monkeypatch.setattr(sweep, "_gamma_request", request)
        return sweep.refresh_listing(item, old)

    assert run(game)["source"]["observed_at"] == STAMP
    for change in [
        dict(id="124"),
        dict(gameId=6),
        dict(teams=game["teams"][::-1]),
        dict(ended=True),
        dict(updatedAt=START),
        dict(updatedAt="2026-12-15T18:01:00Z"),
        dict(startTime=STAMP),
    ]:
        with pytest.raises(ValueError):
            run({**game, **change})


def test_sweep_caps_stale_refresh_and_never_refreshes_future(monkeypatch):
    item, game = gamma()
    inputs = [dict(game, id=str(i), gameId=i, updatedAt=START) for i in range(1, 7)]
    inputs.insert(0, dict(game, id="0", updatedAt="2026-12-15T19:00:00Z"))
    extra = dict(item, module="esports", league="cs2", code="cs2")
    unregistered = dict(
        game,
        id="99",
        updatedAt=START,
        sport=dict(game["sport"], sport="cs2"),
        teams=[dict(t, league="cs2") for t in game["teams"]],
        score="1-1|1-1|Bo3",
    )
    calls = []

    def request(path, ttl):
        calls.append(path)
        return dict(inputs[int(path.split("/")[-1])], updatedAt=STAMP)

    monkeypatch.setattr(sweep, "_gamma_request", request)
    monkeypatch.setattr(sweep, "now", lambda: STAMP)
    monkeypatch.setattr(sweep, "catalog", lambda provider: [item, extra] if provider == "polymarket" else [])
    monkeypatch.setattr(sweep, "gamma_rows", lambda: [unregistered, *inputs])
    monkeypatch.setattr(sweep, "milestones", lambda: [])
    monkeypatch.setattr(sweep, "supplemental", lambda *_: None)
    monkeypatch.setattr(sweep, "race", lambda: None)
    monkeypatch.setattr(sweep, "ncaa_board", lambda code: [])
    monkeypatch.setattr(sweep, "pro_board", lambda code: [])
    report = sweep.sweep()
    assert calls == [f"/events/{i}" for i in range(1, 5)]
    assert len(report["cases"]) == 4
    assert all(c["recovery"]["replaced_timestamp"] == START for c in report["cases"])
    assert len([i for i in report["issues"] if i.get("provider") == "polymarket"]) == 4


def test_live_tiebreak_only_on_current_unfinished_set():
    item, game = gamma()
    for points in ("0-0", "6-5", "6-7", "11-11", "10-9"):
        score = f"6-3, 6-6({points})"
        case = sweep.gamma_game(item, dict(game, score=score), STAMP)
        event = case["source"]["scoreboard"]["events"][0]
        assert [r["score"] for r in event["competitors"]] == ["6 6", "3 6"]
        assert case["recovery"]["raw_score"] == score

    for score in ("6-6(5-5), 0-1", "6-6(7-4)", "6-6(8-10)", "6-6(7-7), 6-6(0-0)"):
        with pytest.raises(ValueError):
            sweep.gamma_game(item, dict(game, score=score), STAMP)


def ilt_capture():
    """Recorded live ILT listing whose Gamma payload carries no gameId (see fixture provenance)."""
    import json
    from pathlib import Path

    path = Path(__file__).parent / "fixtures" / "polymarket" / "gamma_ilt_live_no_game_id.json"
    event = json.loads(path.read_text())["event"]
    item = dict(venue="polymarket", module="cricket", league="cricilt20", code="cricilt20", series="11219")
    return item, event, event["updatedAt"]


def ilt_sweep(monkeypatch, rows):
    item, _, received = ilt_capture()
    monkeypatch.setattr(sweep, "now", lambda: received)
    monkeypatch.setattr(sweep, "catalog", lambda provider: [item] if provider == "polymarket" else [])
    monkeypatch.setattr(sweep, "gamma_rows", lambda: rows)
    monkeypatch.setattr(sweep, "milestones", lambda: [])
    monkeypatch.setattr(sweep, "supplemental", lambda *_: None)
    monkeypatch.setattr(sweep, "race", lambda: None)
    monkeypatch.setattr(sweep, "ncaa_board", lambda code: [])
    monkeypatch.setattr(sweep, "pro_board", lambda code: [])
    report = sweep.sweep()
    return [c["source"]["target"]["event_id"] for c in report["cases"]], report["issues"]


@pytest.mark.parametrize("game_id", ["absent", None, ""])
def test_missing_game_id_is_typed_rejection(game_id):
    item, event, received = ilt_capture()
    if game_id != "absent":
        event = dict(event, gameId=game_id)
    assert "gameId" not in ilt_capture()[1]
    with pytest.raises(sweep.MissingGameIdentity, match="No provider game ID"):
        sweep.gamma_game(item, event, received)


def test_missing_game_id_sweep_reports_and_is_stable(monkeypatch):
    _, event, _ = ilt_capture()
    runs = [ilt_sweep(monkeypatch, [event]) for _ in range(2)]
    assert runs[0] == runs[1]
    cases, issues = runs[0]
    assert cases == []
    assert issues == [dict(provider="polymarket", league="ilt", reason="No provider game ID for listing 1561884")]


def test_present_game_id_still_binds(monkeypatch):
    """Negative control: the same capture with an explicit game ID is accepted unchanged."""
    _, event, _ = ilt_capture()
    runs = [ilt_sweep(monkeypatch, [dict(event, gameId=777)]) for _ in range(2)]
    assert runs[0] == runs[1] == (["game:cricilt20:777"], [])


def nba_sweep(monkeypatch, games):
    """Run the full sweep with only the NBA scoreboard returning data."""
    import copy
    import json
    from pathlib import Path

    from sports_skills.nba import _stats

    path = Path(__file__).parent / "fixtures" / "nba_stats" / "scoreboardv3_missing_game_id.json"
    recorded = json.loads(path.read_text())

    def request(endpoint, params, **kwargs):
        reply = copy.deepcopy(recorded)
        reply["scoreboard"].update(gameDate=params["GameDate"], leagueId=params["LeagueID"])
        reply["scoreboard"]["games"] = games(reply["scoreboard"]["games"])
        return reply

    monkeypatch.setattr(_stats, "_request", request)
    monkeypatch.setattr(sweep, "now", lambda: STAMP)
    monkeypatch.setattr(sweep, "catalog", lambda provider: [])
    monkeypatch.setattr(sweep, "gamma_rows", lambda: [])
    monkeypatch.setattr(sweep, "milestones", lambda: [])
    monkeypatch.setattr(sweep, "supplemental", lambda *_: None)
    monkeypatch.setattr(sweep, "race", lambda: None)
    monkeypatch.setattr(sweep, "ncaa_board", lambda code: [])
    real = sweep.pro_board
    monkeypatch.setattr(sweep, "pro_board", lambda code: real(code) if code == "nba" else [])
    report = sweep.sweep()
    cases = sorted(c["source"]["target"]["event_id"] for c in report["cases"])
    return cases, [i for i in report["issues"] if i.get("feed") == "nba" or i.get("provider") == "nba-stats"]


def test_nba_game_without_id_is_rejected_alone_and_stable(monkeypatch):
    runs = [nba_sweep(monkeypatch, lambda games: games) for _ in range(2)]
    assert runs[0] == runs[1]
    assert runs[0] == (
        ["0022600401"],
        [dict(provider="nba-stats", league="nba", reason="No provider game ID for nba game")],
    )


def test_nba_mismatched_game_id_still_drops_board(monkeypatch):
    """Negative control: a game ID from another league still invalidates the whole board."""
    cases, issues = nba_sweep(monkeypatch, lambda games: [dict(games[0], gameId="2022600401"), games[1]])
    assert cases == []
    assert issues == [dict(feed="nba", reason="Mismatched basketball game ID")]


def test_refresh_reports_missing_detail_game_id(monkeypatch):
    item, game = gamma()
    game["id"] = "123"
    for value in ("absent", None, ""):
        detail = {k: v for k, v in game.items() if k != "gameId"}
        if value != "absent":
            detail["gameId"] = value
        monkeypatch.setattr(sweep, "_gamma_request", lambda path, ttl, detail=detail: detail)
        with pytest.raises(sweep.MissingGameIdentity, match="No provider game ID for listing 123"):
            sweep.refresh_listing(item, dict(game, updatedAt=START))
