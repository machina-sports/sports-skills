"""An ESPN read that stalls is asked again after three seconds, instead of waiting out the full limit."""

import io

import pytest

from sports_skills import _espn_base
from sports_skills.football import _connector as football

MODULES = [_espn_base, football]


@pytest.fixture
def calls(monkeypatch):
    seen = {"timeouts": [], "sleeps": [], "stalls": 1}

    class Page(io.BytesIO):
        headers = {}

    def urlopen(request, timeout=None, context=None):
        seen["timeouts"].append(timeout)
        if len(seen["timeouts"]) <= seen["stalls"]:
            raise TimeoutError("timed out")
        return Page(b"ok")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", seen["sleeps"].append)
    for module in MODULES:
        # On the class: undoing a patch on the shared object would leave the method on it.
        monkeypatch.setattr(type(module._espn_rate_limiter), "acquire", lambda _self: None)
    return seen


@pytest.mark.parametrize("module", MODULES)
def test_a_stalled_espn_read_is_asked_again_at_once(calls, module):
    raw, err = module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter)
    assert (raw, err) == (b"ok", None)
    assert calls["timeouts"] == [3, 30]
    assert calls["sleeps"] == []


@pytest.mark.parametrize("module", MODULES)
def test_a_second_stall_gets_the_full_limit_and_the_usual_pause(calls, module):
    calls["stalls"] = 2
    module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter)
    assert calls["timeouts"] == [3, 30, 30]
    assert calls["sleeps"] == [2.0]


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("more", [{"timeout": 60}, {"max_retries": 0}, {"rate_limiter": None}])
def test_slow_pages_single_tries_and_other_sources_keep_their_limit(calls, module, more):
    calls["stalls"] = 0
    module._live_http_fetch("https://espn.test", **{"rate_limiter": module._espn_rate_limiter, **more})
    assert calls["timeouts"] == [more.get("timeout", 30)]
