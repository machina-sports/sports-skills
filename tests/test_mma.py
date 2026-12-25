"""Tests for the MMA (UFC) module: ESPN first, Wikipedia as the fallback.

No network: both modules' `_http_fetch` are replaced by one router that serves
small payloads in each source's shape and records the URLs asked for.
"""

import json
import threading

import pytest

from sports_skills.mma import _connector, _espn, _wikipedia


def _competitor(aid, name, winner, sig, total, td, ctrl, kd=0, subs=0):
    return {"id": aid, "athlete": {"id": aid, "displayName": name}, "winner": winner, "order": 1 if winner else 2,
            "displayRecord": "10-1-0",
            "stats": [{"name": "knockDowns", "value": float(kd), "displayValue": str(kd)},
                      {"name": "totalStrikes", "displayValue": total},
                      {"name": "sigStrikes", "displayValue": sig},
                      {"name": "headStrikes", "displayValue": "10/20"},
                      {"name": "bodyStrikes", "displayValue": "5/6"},
                      {"name": "legStrikes", "displayValue": "1/1"},
                      {"name": "timeInControl", "displayValue": ctrl},
                      {"name": "takedowns", "displayValue": td},
                      {"name": "submissions", "value": float(subs), "displayValue": str(subs)}]}


def _bout(bid, weight, period, clock, method, a, b):
    return {"id": bid, "type": {"text": weight},
            "status": {"clock": clock, "displayClock": "x", "period": period,
                       "type": {"completed": True}, "result": {"displayName": method, "displayDescription": "d"}},
            "competitors": [a, b]}


EVENTS = {
    # Pacific Dec 31, 2024 (UTC Jan 1): outside a 2025 window.
    "100": ("UFC 300: Early", "2025-01-01T03:00Z", [
        _bout("1", "Lightweight", 3, "300.0", "Decision - Unanimous",
              _competitor("11", "Ann Alpha", True, "50/100", "60/110", "2/4", "5:00"),
              _competitor("22", "Bea Beta", False, "40/90", "45/95", "0/1", "1:00"))]),
    "200": ("UFC 301: Alpha vs. Gamma", "2025-03-09T02:00Z", [
        _bout("2", "Lightweight", 1, "150.0", "KO/TKO",
              _competitor("11", "Ann Alpha", True, "30/40", "31/41", "1/1", "1:00", kd=1),
              _competitor("33", "Cy Gamma", False, "5/20", "6/21", "0/2", "0:00")),
        _bout("3", "Flyweight", 3, "300.0", "Decision - Split",
              _competitor("44", "Di Delta", True, "70/150", "80/160", "0/0", "0:30"),
              _competitor("22", "Bea Beta", False, "65/140", "70/150", "3/6", "4:00"))]),
    "300": ("Dana White's Contender Series: Week 1", "2025-08-06T00:00Z", [
        _bout("4", "Lightweight", 3, "300.0", "Decision - Unanimous",
              _competitor("55", "Ed Tryout", True, "300/400", "300/400", "0/0", "0:00"),
              _competitor("66", "Fi Tryout", False, "10/20", "10/20", "0/0", "0:00"))]),
}


def _fightcenter(eid):
    name, start, bouts = EVENTS[eid]
    return {"event": {"id": eid, "name": name, "date": start},
            "cards": {"main": {"displayName": "Main Card", "competitions": bouts}}}


def _calendar():
    return {"leagues": [{"calendar": [
        {"label": name, "startDate": start,
         "event": {"$ref": f"http://sports.core.api.espn.pvt/v2/sports/mma/leagues/ufc/events/{eid}?lang=en"}}
        for eid, (name, start, _) in EVENTS.items()]}]}


WIKITEXT = """{{MMAevent}}
{{MMAevent card|Main card (Paramount+)}}
{{MMAevent bout
|Light Heavyweight
|[[Magomed Ankalaev]]
|def.
|[[Bogdan Guskov]]
|TKO (punches)
|5
|2:41
|
}}
{{MMAevent bout
|Lightweight
|[[Mike Davis (fighter)|Mike Davis]]<ref>{{cite web|url=x}}</ref>
|vs.
|Some One
|No Contest (accidental eye poke)
|1
|0:45
|
}}"""

LIST_WIKITEXT = """==Past events==
{|
|-
|799
|[[UFC 334|UFC 334: Gane vs. Hokit]]
|{{dts|2026|Nov|14}}
|-
|700
|[[UFC 310]]
|{{dts|2024|Dec|7}}
|}"""




def _ranking(rows, released="December 15, 2026"):
    """One list as the page writes it; a row is (rank, name, record)."""
    head = f"Rankings released on {released}, after [[UFC 335]].<ref name=\"r\"/>\n{{| class=\"wikitable\"\n! rowspan=2| Rank\n! Fighter\n|-\n! Event\n! Ref.\n"
    return head + "".join(f"|-\n! {rank}\n| {{{{flagicon|FRA}}}}\n| [[{name} (fighter)|{name}]]\n| align=center| {record}\n| align=center| {{{{steady}}}}\n"
                          for rank, name, record in rows) + "|}\n"


CHAMPION = 'style="background:gold"|{{Tooltip|C|Champion}}'
HEAVY = [(CHAMPION, "Ann Alpha", "15–2<br>(1 NC)"), ("1", "Bea Beta", "{{nowrap|14–4–1}}<br>(1 NC)"),
         ("2 (T)", "Cy Gamma", "9–1"), ("2 (T)", "Di Delta", "8–1"), ("4", "Ed Eta", "7–1")]
RANKINGS_WIKITEXT = (
    "Intro.\n==Legend==\n{|\n|}\n"
    "==Men's Meta rankings==\n=== Heavyweight ===\n" + _ranking([HEAVY[0], ("1", "Cy Gamma", "9–1")], "December 12, 2026")
    + "== Men's media rankings ==\n=== Men's pound-for-pound ===\n" + _ranking([("1", "Ann Alpha", "15–2")])
    + "=== Heavyweight ===\n" + _ranking(HEAVY)
    + "=== Light heavyweight ===\n" + _ranking([(CHAMPION, "Flo Zeta", "5–0"), ("1", "Gil Iota", "6–1"), ("3", "Hal Kappa", "4–1")])
    + "== Women's media rankings ==\n=== Women's Strawweight ===\n" + _ranking([(CHAMPION, "Ida Mu", "5–0"), ("1", "Jo Nu", "6–1")])
    + "== See also ==\n=== Notes ===\n")


@pytest.fixture
def served(monkeypatch, tmp_path):
    calls = []
    state = {"espn_down": False, "final": (), "down_year": None, "2026": False}

    def espn(url, headers=None, rate_limiter=None, **kwargs):
        calls.append(url)
        if state["espn_down"] or (state["down_year"] and f"dates={state['down_year']}" in url):
            return None, {"message": "HTTP 503"}
        if "/scoreboard?dates=2025" in url or (state["2026"] and "/scoreboard?dates=2026" in url):
            body = _calendar()
            # The same reply lists each card's status; "final" is the cards marked over.
            body["events"] = [{"id": eid, "status": {"type": {"name": "STATUS_FINAL", "state": "post", "completed": True}}}
                              for eid in state["final"]]
            body["events"] += [{"id": eid, "status": {"type": {"name": kind, "state": "pre", "completed": False}}}
                               for eid, kind in state.get("called_off", {}).items()]
        elif "/scoreboard?dates=" in url:
            body = {"leagues": [{"calendar": []}]}
        elif "/fightcenter/" in url:
            body = _fightcenter(url.rsplit("/", 1)[1])
        elif "/apis/search/v2" in url:
            body = {"results": [{"contents": [{"uid": "s:3301~a:22", "displayName": "Bea Beta"},
                                              {"uid": "s:40~a:9", "displayName": "Bea Beta"}]}]}
        elif "/athletes/22/eventlog" in url:
            body = {"events": {"items": [
                {"competition": {"$ref": "http://x/v2/sports/mma/leagues/ufc/events/100/competitions/1"}},
                {"competition": {"$ref": "http://x/v2/sports/mma/leagues/ufc/events/200/competitions/3"}}]}}
        elif "/competitors/22/statistics" in url:
            body = {"splits": {"categories": [{"stats": [
                {"name": "sigGroundHeadStrikesLanded", "value": 7.0}, {"name": "sigGroundBodyStrikesLanded", "value": 2.0},
                {"name": "sigGroundLegStrikesLanded", "value": 0.0}, {"name": "sigDistanceHeadStrikesLanded", "value": 30.0}]}]}}
        else:
            return None, {"message": f"unexpected {url}"}
        return json.dumps(body).encode(), None

    def wiki(url, headers=None, rate_limiter=None, **kwargs):
        calls.append(url)
        assert headers["User-Agent"].startswith("sports-skills/")
        text = LIST_WIKITEXT if "List+of+UFC+events" in url else state.get("rankings", RANKINGS_WIKITEXT) if "UFC+rankings" in url else WIKITEXT
        return json.dumps({"parse": {"title": "UFC Fight Night: Ankalaev vs. Guskov", "wikitext": text}}).encode(), None

    monkeypatch.setattr(_espn, "_http_fetch", espn)
    monkeypatch.setattr(_wikipedia, "_http_fetch", wiki)
    for module in (_espn, _wikipedia):
        monkeypatch.setattr(module, "_cache_get", lambda key: None)
        monkeypatch.setattr(module, "_cache_set", lambda key, value, ttl=300: None)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    return calls, state


def _leaders(**params):
    return _connector.get_stat_leaders({"params": {"start_date": "2025-01-01", "end_date": "2025-12-31", **params}})


class TestEvents:
    def test_pacific_dates_and_contender_series_flag(self, served):
        out = _connector.get_events({"params": {"year": 2025}})
        assert out["source"] == "espn"
        assert [(e["event_id"], e["date"], e["ufc_card"]) for e in out["events"]] == [
            ("100", "2024-12-31", True), ("200", "2025-03-08", True), ("300", "2025-08-05", False)]

    @pytest.mark.parametrize("today, year, expected", [
        ("2025-01-02", 2025, "200"),
        ("2025-03-08", 2025, "200"),  # tonight's card is still the next one
        ("2024-12-31", 2024, "100"),  # after the year's last card, next year's first
        ("2025-03-09", 2025, None),  # only a Contender Series night is left
    ])
    def test_the_running_year_names_the_next_card(self, served, monkeypatch, today, year, expected):
        """In December, "When is the next UFC event?" got "none listed": the calendar ends with the year."""
        monkeypatch.setattr(_connector, "_today", lambda: today)
        found, warning = _connector._next_event(year, _espn.events(year))
        assert (found and found["event_id"]) == expected
        assert (warning is None) == (expected is not None)

    def test_a_card_espn_lists_as_final_is_not_next(self, served, monkeypatch):
        """Late on fight night (Pacific), the card that just ended was still called the next one."""
        monkeypatch.setattr(_connector, "_today", lambda: "2025-03-08")
        served[1]["final"] = ("200",)
        found, warning = _connector._next_event(2025, _espn.events(2025))
        assert found is None and warning == "ESPN lists no UFC card from 2025-03-08 through 2026."
        assert all("/scoreboard?dates=" in url for url in served[0])  # status from the calendar's own reply

    @pytest.mark.parametrize("name", ["STATUS_CANCELED", "STATUS_POSTPONED"])
    def test_a_card_called_off_is_not_next(self, served, monkeypatch, name):
        """A cancelled or postponed card is still listed ahead, with state "pre"."""
        monkeypatch.setattr(_connector, "_today", lambda: "2025-01-02")
        served[1]["called_off"] = {"200": name}
        found, warning = _connector._next_event(2025, _espn.events(2025))
        assert found is None and warning == "ESPN lists no UFC card from 2025-01-02 through 2026."

    def test_next_years_calendar_failing_is_said(self, served, monkeypatch):
        """next_event used to vanish silently when next year's calendar could not be read."""
        monkeypatch.setattr(_connector, "_today", lambda: "2025-03-09")
        served[1]["down_year"] = 2026
        out = _connector.get_events({"params": {"year": 2025}})
        assert out["next_event"] is None
        assert out["warnings"] == ["The next UFC card is unknown: ESPN's 2026 calendar could not be read (ESPN request failed: HTTP 503)."]

    def test_the_default_year_is_the_pacific_one(self, monkeypatch):
        """At 5 pm Pacific on Dec 31 it is already next year in UTC; the year must follow the dates."""
        monkeypatch.setattr(_connector, "_today", lambda: "2025-12-31")
        assert _connector._year(None) == 2025

    def test_the_next_card_is_only_given_for_the_running_year(self, served, monkeypatch):
        monkeypatch.setattr(_connector, "_today", lambda: "2025-01-02")
        assert _connector.get_events({"params": {"year": 2025}})["next_event"]["event_id"] == "200"
        monkeypatch.setattr(_connector, "_today", lambda: "2026-01-02")
        served[1]["2026"] = True  # 2026 lists cards: a 2026 card is not 2025's next
        out = _connector.get_events({"params": {"year": 2025}})
        assert "next_event" not in out and "warnings" not in out

    def test_wikipedia_when_espn_is_down(self, served):
        served[1]["espn_down"] = True
        out = _connector.get_events({"params": {"year": 2026}})
        assert out["source"] == "wikipedia" and "HTTP 503" in out["fallback_reason"]
        assert out["events"] == [{"event_id": None, "event": "UFC 334: Gane vs. Hokit", "wiki_title": "UFC 334",
                                  "date": "2026-11-14"}]
        assert "CC BY-SA" in out["license"]


class TestFightCard:
    def test_bouts_results_and_stats(self, served):
        out = _connector.get_fight_card({"params": {"event_id": "200"}})
        assert (out["source"], out["stats_available"], out["date"], out["count"]) == ("espn", True, "2025-03-08", 2)
        ko = out["bouts"][0]
        assert (ko["winner"], ko["method"], ko["round"], ko["cage_seconds"]) == ("Ann Alpha", "KO/TKO", 1, 150.0)
        ann = ko["fighters"][0]
        assert (ann["sig_strikes_landed"], ann["sig_strikes_attempted"], ann["knockdowns"], ann["control_seconds"],
                ann["takedowns_landed"], ann["sig_head_landed"]) == (30, 40, 1, 60, 1, 10)

    def test_by_date_and_by_name(self, served):
        assert _connector.get_fight_card({"params": {"date": "2025-03-08"}})["event_id"] == "200"
        assert _connector.get_fight_card({"params": {"event": "UFC 301"}})["event_id"] == "200"

    def test_wikipedia_results_when_espn_is_down(self, served):
        served[1]["espn_down"] = True
        out = _connector.get_fight_card({"params": {"event": "UFC Fight Night: Ankalaev vs. Guskov"}})
        assert (out["source"], out["stats_available"]) == ("wikipedia", False)
        first, second = out["bouts"]
        assert first == {"card": "Main card (Paramount+)", "weight_class": "Light Heavyweight",
                         "winner": "Magomed Ankalaev", "fighters": ["Magomed Ankalaev", "Bogdan Guskov"],
                         "result": "win", "method": "TKO (punches)", "round": 5, "time": "2:41"}
        assert second["winner"] is None and second["fighters"][0] == "Mike Davis" and second["result"] == "vs."

    def test_an_event_id_alone_cannot_fall_back(self, served):
        served[1]["espn_down"] = True
        out = _connector.get_fight_card({"params": {"event_id": "200"}})
        assert out["error"] is True and "HTTP 503" in out["message"]

    def test_finished_cards_are_kept_on_disk(self, served):
        calls, state = served
        _connector.get_fight_card({"params": {"event_id": "200"}})
        state["espn_down"] = True
        out = _connector.get_fight_card({"params": {"event_id": "200"}})
        assert out["source"] == "espn" and out["count"] == 2


class TestLeaders:
    def test_pooled_totals_and_rates(self, served):
        out = _leaders(sort_by="sig_landed")
        rows = {r["fighter"]: r for r in out["rows"]}
        assert out["events"] == 1 and out["bouts"] == 2  # Dec 31 card and Contender Series left out
        bea = rows["Bea Beta"]
        assert (bea["bouts"], bea["sig_landed"], bea["sig_absorbed"], bea["controlled_seconds"]) == (1, 65, 70, 30)
        ann = rows["Ann Alpha"]
        assert (ann["finishes"], ann["sig_diff"], ann["sig_diff_per_min"], ann["control_share"]) == (1, 25, 10.0, 40.0)
        assert ann["takedown_defense"] == 100.0
        assert "Ed Tryout" not in rows

    def test_min_bouts_and_sort(self, served):
        assert _leaders(min_bouts=2)["rows"] == []
        top = _leaders(sort_by="sig_accuracy", limit=1)["rows"][0]
        assert (top["fighter"], top["sig_accuracy"]) == ("Ann Alpha", 75.0)

    def test_single_bout_rows(self, served):
        top = _leaders(group_by="bout", limit=1)["rows"][0]
        assert (top["fighter"], top["opponent"], top["sig_landed"], top["result"]) == ("Di Delta", "Bea Beta", 70, "win")

    def test_weight_class_finish_rates(self, served):
        rows = {r["weight_class"]: r for r in _leaders(group_by="weight_class")["rows"]}
        assert (rows["Lightweight"]["finishes"], rows["Lightweight"]["finish_rate"]) == (1, 100.0)
        assert (rows["Flyweight"]["decisions"], rows["Flyweight"]["finish_rate"]) == (1, 0.0)

    @pytest.mark.parametrize(("params", "message"), [
        ({"group_by": "team"}, "Invalid group_by"),
        ({"start_date": "2025-06-01", "end_date": "2025-01-01"}, "after end_date"),
        ({"start_date": "2020-01-01", "end_date": "2025-12-31"}, "at most three years"),
        ({"end_date": "Aug 1"}, "Invalid end_date"),
        ({"min_bouts": "many"}, "min_bouts must be a number"),
    ])
    def test_refused_before_any_request(self, served, params, message):
        out = _connector.get_stat_leaders({"params": {"start_date": "2025-01-01", "end_date": "2025-12-31", **params}})
        assert out["error"] is True and message in out["message"]
        assert served[0] == []


class TestFighterBouts:
    def test_window_opponent_output_and_positions(self, served):
        out = _connector.get_fighter_bouts({"params": {"fighter": "Bea Beta", "start_date": "2025-01-01"}})
        assert out["fighter_id"] == "22" and out["count"] == 1  # the Dec 31, 2024 bout is outside
        bout = out["bouts"][0]
        assert (bout["opponent"], bout["result"], bout["sig_strikes_absorbed"], bout["controlled_seconds"]) == (
            "Di Delta", "loss", 70, 30)
        assert (bout["sig_ground_landed"], bout["sig_distance_landed"], bout["sig_clinch_landed"]) == (9, 30, None)
        assert out["totals"]["cage_time"] == "15:00"

    def test_bouts_are_read_several_at_a_time_and_stay_in_order(self, served, monkeypatch):
        # A career is two requests a bout: one after the other they took 38 seconds.
        both, card = threading.Barrier(2, timeout=5), _espn.fight_card
        monkeypatch.setattr(_espn, "fight_card", lambda event_id: (both.wait(), card(event_id))[1])
        out = _connector.get_fighter_bouts({"params": {"fighter": "Bea Beta"}})
        assert [(b["event_id"], b["opponent"]) for b in out["bouts"]] == [("200", "Di Delta"), ("100", "Ann Alpha")]
        assert all("sig_ground_landed" in b for b in out["bouts"])

    def test_missing_positions_leave_the_bout(self, served, monkeypatch):
        def down(*_):
            raise _espn.EspnError("down")

        monkeypatch.setattr(_espn, "position_splits", down)
        out = _connector.get_fighter_bouts({"params": {"fighter": "Bea Beta"}})
        assert out["count"] == 2 and {b["position_splits"] for b in out["bouts"]} == {"unavailable"}

    def test_needs_a_fighter(self, served):
        out = _connector.get_fighter_bouts({"params": {}})
        assert out["error"] is True and served[0] == []


class TestRankings:
    def _get(self, **params):
        return _connector.get_rankings({"params": params})

    def test_one_division_with_ties_and_records(self, served):
        out = self._get(weight_class="heavyweight")
        assert out["divisions"] == [{"weight_class": "Heavyweight", "released": "2026-12-15", "fighters": [
            {"rank": "C", "name": "Ann Alpha", "record": "15-2 (1 NC)"}, {"rank": "1", "name": "Bea Beta", "record": "14-4-1 (1 NC)"},
            {"rank": "2", "name": "Cy Gamma", "record": "9-1"}, {"rank": "2", "name": "Di Delta", "record": "8-1"},
            {"rank": "4", "name": "Ed Eta", "record": "7-1"}]}]
        assert (out["system"], out["source"]) == ("media", "wikipedia") and "warnings" not in out

    def test_a_list_with_a_missing_rank_is_left_out_and_named(self, served):
        out = self._get()
        assert [d["weight_class"] for d in out["divisions"]] == ["Men's Pound-for-pound", "Heavyweight", "Women's Strawweight"]
        assert out["warnings"] == ["Could not be read right now: Light Heavyweight."]
        assert self._get(weight_class="light heavyweight")["error"] is True

    @pytest.mark.parametrize("asked, name", [
        ("strawweight", "Women's Strawweight"), ("womens strawweight", "Women's Strawweight"), ("women", "Women's Strawweight"),
        ("P4P", "Men's Pound-for-pound"), ("men's heavyweight division", "Heavyweight")])
    def test_the_words_people_use(self, served, asked, name):
        assert [d["weight_class"] for d in self._get(weight_class=asked)["divisions"]] == [name]

    def test_the_other_system(self, served):
        out = self._get(system="meta")
        assert [(d["weight_class"], d["released"], d["fighters"][1]["name"]) for d in out["divisions"]] == [("Heavyweight", "2026-12-12", "Cy Gamma")]

    def test_when_the_media_panel_ends_the_model_is_given_and_said(self, served):
        served[1]["rankings"] = RANKINGS_WIKITEXT.split("== Men's media")[0]
        out = self._get(weight_class="heavyweight")
        assert out["system"] == "meta" and "media rankings are no longer listed" in out["warnings"][0]

    def test_refusals(self, served):
        assert "Lists: Men's Pound-for-pound, Heavyweight" in self._get(weight_class="cruiserweight")["message"]
        assert "media" in self._get(system="fans")["message"]
        served[1]["rankings"] = "Moved."
        assert "could not be read" in self._get()["message"]
