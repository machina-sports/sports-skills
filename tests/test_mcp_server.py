"""MCP server: what it serves, how it validates a call, and its limits.

The core functions need no network and no `mcp` package; the wiring test at the
end is skipped where the SDK is not installed (Python 3.9, or no `mcp` extra).
"""

import json
import time
from pathlib import Path

import pytest

from sports_skills import cli, mcp_server, news

CATALOG = Path(__file__).resolve().parent.parent / "skills" / "catalog.json"
# Registry module -> skills/catalog.json slug, where they differ.
MODULE_TO_SKILL = {
    "football": "football-data",
    "f1": "fastf1",
    "news": "sports-news",
    "images": "sports-images",
    **{
        m: f"{m}-data"
        for m in (
            "nba",
            "wnba",
            "gleague",
            "nfl",
            "nhl",
            "mlb",
            "cfb",
            "cbb",
            "tennis",
            "golf",
            "cricket",
            "mma",
            "volleyball",
            "xctf",
        )
    },
}


def test_served_modules_exist_in_the_registry():
    assert set(mcp_server.SERVED_MODULES) <= set(cli._REGISTRY)


def test_only_safe_modules_are_served():
    """Nothing that moves money, needs a secret or needs confirmation is reachable."""
    skills = json.loads(CATALOG.read_text(encoding="utf-8"))["skills"]
    for module in mcp_server.SERVED_MODULES:
        entry = skills[MODULE_TO_SKILL.get(module, module)]
        assert entry["mode"] in {"read_only", "compute"}, module
        assert not entry["money_movement"], module
        assert not entry["secrets_required"], module
        assert not entry["requires_explicit_confirmation"], module
    assert "polymarket-trading" not in mcp_server.SERVED_MODULES


def test_trading_module_is_refused():
    result = mcp_server.run_command("polymarket-trading", "place_order", {})
    assert result["status"] is False
    assert "Unknown sport" in result["message"]


def test_list_sports_and_commands():
    sports = mcp_server.list_sports()["data"]
    assert {s["sport"] for s in sports} == set(mcp_server.SERVED_MODULES)
    commands = mcp_server.list_commands("betting")["data"]
    assert {c["command"] for c in commands} == set(cli._REGISTRY["betting"])
    assert mcp_server.list_commands("nope")["status"] is False


def test_search_needs_every_word():
    hits = mcp_server.search_commands("nba scoreboard")["data"]
    assert ("nba", "get_scoreboard") in {(h["sport"], h["command"]) for h in hits}
    assert all(h["sport"] in {"nba", "wnba"} for h in hits)
    assert mcp_server.search_commands("   ")["status"] is False
    assert mcp_server.search_commands("zzzznotacommand")["data"] == []


def test_run_command_validates_before_calling():
    assert "Unknown command" in mcp_server.run_command("nba", "drop_table", {})["message"]
    assert "Unknown parameter" in mcp_server.run_command("nba", "get_scoreboard", {"bogus": 1})["message"]
    assert "Missing required" in mcp_server.run_command("betting", "convert_odds", {})["message"]
    assert mcp_server.run_command("nba", "get_scoreboard", "date=x")["status"] is False


def test_run_command_runs_and_coerces_string_numbers():
    result = mcp_server.run_command("betting", "convert_odds", {"odds": "-150", "from_format": "american"})
    assert result["status"] is True
    assert result["data"]["implied_probability"] == pytest.approx(0.6)


def test_bad_number_is_an_error_not_a_crash():
    result = mcp_server.run_command("betting", "convert_odds", {"odds": "abc", "from_format": "american"})
    assert result["status"] is False


def test_exception_in_a_command_becomes_an_error(monkeypatch):
    from sports_skills import betting

    def boom(**_):
        raise RuntimeError("provider down")

    monkeypatch.setattr(betting, "convert_odds", boom)
    result = mcp_server.run_command("betting", "convert_odds", {"odds": 2, "from_format": "decimal"})
    assert result == {"status": False, "data": None, "message": "provider down"}


def test_oversized_result_is_refused(monkeypatch):
    from sports_skills import betting

    monkeypatch.setattr(betting, "convert_odds", lambda **_: {"status": True, "data": "x" * 5000, "message": ""})
    monkeypatch.setenv("SPORTS_SKILLS_MCP_MAX_BYTES", "1000")
    result = mcp_server.run_command("betting", "convert_odds", {"odds": 2, "from_format": "decimal"})
    assert result["status"] is False and result["too_large"] is True


def test_slow_command_times_out(monkeypatch):
    from sports_skills import betting

    monkeypatch.setattr(betting, "convert_odds", lambda **_: time.sleep(2))
    monkeypatch.setenv("SPORTS_SKILLS_MCP_TIMEOUT", "0.1")
    result = mcp_server.run_command("betting", "convert_odds", {"odds": 2, "from_format": "decimal"})
    assert result["status"] is False and "took longer" in result["message"]


def test_rate_limiter_window():
    now = [0.0]
    limiter = mcp_server.RateLimiter(2, clock=lambda: now[0])
    assert limiter.allow("a") == (True, 0)
    assert limiter.allow("a") == (True, 0)
    allowed, retry = limiter.allow("a")
    assert allowed is False and 1 <= retry <= 60
    assert limiter.allow("b") == (True, 0)
    now[0] = 61.0
    assert limiter.allow("a") == (True, 0)
    assert mcp_server.RateLimiter(0).allow("a") == (True, 0)


def test_client_address_trusts_only_the_proxy_hops():
    assert mcp_server.client_address("10.0.0.1", "1.1.1.1, 2.2.2.2", 0) == "10.0.0.1"
    # One trusted proxy: the right-most entry is what it saw; the left one is caller-supplied.
    assert mcp_server.client_address("10.0.0.1", "6.6.6.6, 2.2.2.2", 1) == "2.2.2.2"
    assert mcp_server.client_address("10.0.0.1", "2.2.2.2", 2) == "10.0.0.1"
    assert mcp_server.client_address(None, None, 1) == "unknown"


def test_server_exposes_four_read_only_tools():
    pytest.importorskip("mcp.server.mcpserver")
    import asyncio

    tools = asyncio.run(mcp_server.build_server().list_tools())
    assert [t.name for t in tools] == ["list_sports", "search_commands", "list_commands", "run_command"]
    for tool in tools:
        assert tool.title
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False


def test_every_registry_module_is_served_or_deliberately_left_out():
    assert set(cli._REGISTRY) - set(mcp_server.SERVED_MODULES) == {"polymarket-trading"}


def test_file_and_url_parameters_of_served_commands_are_all_reviewed():
    """A served command that gains a path- or URL-like parameter must be classified first."""
    unreviewed = []
    for module in mcp_server.SERVED_MODULES:
        for command, spec in cli._REGISTRY[module].items():
            for param in [*spec.get("required", []), *spec.get("optional", [])]:
                if not any(word in param.lower() for word in ("url", "path", "file", "dir")):
                    continue
                if param == "direction" or param in mcp_server.LOCAL_FILE_PARAMS:
                    continue
                if (module, param) not in mcp_server.FETCHED_URL_PARAMS | mcp_server.REVIEWED_PARAMS:
                    unreviewed.append(f"{module}.{command}.{param}")
    assert unreviewed == []


def test_local_file_parameters_are_refused_and_hidden(tmp_path):
    secret = tmp_path / "game.json"
    secret.write_text('{"timeline": [{"play": "private"}]}', encoding="utf-8")
    for command in ("get_mock_tick", "get_plays_near_timestamp"):
        result = mcp_server.run_command("markets", command, {"mock_file_path": str(secret)})
        assert result["status"] is False and "not available over MCP" in result["message"]
        assert "private" not in json.dumps(result)

    listed = {t["command"]: t for t in mcp_server.list_commands("markets")["data"]}
    assert "get_mock_tick" not in listed
    assert "mock_file_path" not in listed["get_plays_near_timestamp"]["parameters"]
    assert all(hit["command"] != "get_mock_tick" for hit in mcp_server.search_commands("mock tick")["data"])


@pytest.mark.parametrize(
    "url",
    [
        "/etc/passwd",
        "file:///etc/passwd",
        "ftp://example.com/feed.xml",
        "http://127.0.0.1:8888/",
        "http://localhost/feed",
        "http://10.0.0.5/feed",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/feed",
        "<rss><channel><title>inline</title></channel></rss>",
    ],
)
def test_feed_urls_must_be_public_http(monkeypatch, url):
    called = []
    monkeypatch.setattr(news, "fetch_feed", lambda **kwargs: called.append(kwargs) or {"status": True, "data": {}})
    result = mcp_server.run_command("news", "fetch_feed", {"url": url})
    assert result["status"] is False and "'url' is refused" in result["message"]
    assert called == []


def test_a_public_feed_url_reaches_the_command(monkeypatch):
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("151.101.0.81", 443))])
    monkeypatch.setattr(news, "fetch_feed", lambda **kwargs: {"status": True, "data": kwargs, "message": ""})
    result = mcp_server.run_command("news", "fetch_feed", {"url": "https://feeds.bbci.co.uk/sport/rss.xml"})
    assert result["data"] == {"url": "https://feeds.bbci.co.uk/sport/rss.xml"}


def test_commands_run_with_feeds_limited_to_public_addresses(monkeypatch):
    from sports_skills import _feeds

    seen = []
    monkeypatch.setattr(news, "fetch_feed", lambda **kwargs: seen.append(_feeds.PUBLIC_ONLY.get()) or {"status": True})
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("151.101.0.81", 443))])
    mcp_server.run_command("news", "fetch_feed", {"url": "https://example.com/feed.xml"})
    assert seen == [True]
    assert _feeds.PUBLIC_ONLY.get() is False
