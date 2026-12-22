"""An ESPN read that stalls is asked again after three seconds, instead of waiting out the full limit."""

import io
import socket
import urllib.error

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


# --- Only the wait for the reply to start is short; a reply that has started is read to the end.


class _Socket:
    """The socket under a reply: ``settimeout`` sets the limit for the reads that follow."""

    def __init__(self, page):
        self.page = page

    def settimeout(self, timeout):
        self.page.limit = timeout


class _Raw:
    def __init__(self, page):
        self._sock = _Socket(page)


class _Fp:
    def __init__(self, page):
        self.raw = _Raw(page)


@pytest.fixture
def transport(monkeypatch):
    """``urlopen`` stub: each reply's headers come at once; its body takes ``body_seconds``."""
    seen = {"timeouts": [], "sleeps": [], "body_seconds": [], "errors": []}

    class Page(io.BytesIO):
        headers = {}

        def __init__(self, data, limit):
            super().__init__(data)
            self.limit = limit
            self.fp = _Fp(self)

        def read(self, *args):
            seconds = seen["body_seconds"].pop(0) if seen["body_seconds"] else 0
            if seconds > self.limit:
                raise TimeoutError("The read operation timed out")
            return super().read(*args)

    def urlopen(request, timeout=None, context=None):
        seen["timeouts"].append(timeout)
        if seen["errors"]:
            error = seen["errors"].pop(0)
            if error is not None:
                raise error
        return Page(b'{"ok": true}', timeout)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", seen["sleeps"].append)
    for module in MODULES:
        monkeypatch.setattr(type(module._espn_rate_limiter), "acquire", lambda _self: None)
        monkeypatch.setattr(module, "_cache", {})
    return seen


def _http_error(code):
    return urllib.error.HTTPError("https://espn.test", code, "error", {}, None)


@pytest.mark.parametrize("module", MODULES)
def test_a_reply_that_has_started_is_read_to_the_end_once(transport, module):
    transport["body_seconds"] = [3.5]
    raw, err = module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter)
    assert (raw, err) == (b'{"ok": true}', None)
    assert transport["timeouts"] == [3]
    assert transport["sleeps"] == []


@pytest.mark.parametrize("module", MODULES)
def test_ten_slow_pages_are_ten_reads(transport, module):
    transport["body_seconds"] = [3.5] * 10
    for _ in range(10):
        assert module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter)[1] is None
    assert transport["timeouts"] == [3] * 10


def _summary(module):
    if module is football:
        return football._espn_summary("eng.1", "1")
    return _espn_base.espn_summary("basketball/nba", "1")


@pytest.mark.parametrize("module", MODULES)
def test_a_slow_summary_is_not_asked_twice_into_a_cached_miss(transport, module):
    transport["body_seconds"] = [3.5]
    transport["errors"] = [None, _http_error(403)]
    assert _summary(module)["ok"] is True
    assert _summary(module)["ok"] is True
    assert transport["timeouts"] == [3]


@pytest.mark.parametrize("module", MODULES)
def test_a_body_that_stalls_for_the_full_limit_gets_the_usual_pause(transport, module):
    transport["body_seconds"] = [99]
    raw, err = module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter)
    assert err is None
    assert transport["timeouts"] == [3, 30]
    assert transport["sleeps"] == [1.0]


def _instant_failures():
    return [
        ConnectionResetError(104, "Connection reset by peer"),
        urllib.error.URLError(OSError(-3, "Temporary failure in name resolution")),
        urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")),
        _http_error(503),
    ]


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("failure", _instant_failures(), ids=["reset", "dns", "refused", "http503"])
def test_an_instant_failure_keeps_the_one_second_pause(transport, module, failure):
    transport["errors"] = [failure]
    raw, err = module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter)
    assert err is None
    assert transport["timeouts"] == [3, 30]
    assert transport["sleeps"] == [1.0]


@pytest.mark.parametrize("module", MODULES)
def test_a_rate_limit_reply_keeps_the_doubled_pause(transport, module):
    transport["errors"] = [_http_error(429)]
    module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter)
    assert transport["sleeps"] == [2.0]


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize(
    "stall",
    [urllib.error.URLError(TimeoutError("timed out")), socket.timeout("timed out")],
    ids=["connect", "headers"],
)
def test_a_try_that_times_out_before_the_reply_is_asked_again_at_once(transport, module, stall):
    transport["errors"] = [stall]
    raw, err = module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter)
    assert err is None
    assert transport["timeouts"] == [3, 30]
    assert transport["sleeps"] == []


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("timeout", [30, 10, 31])
def test_an_explicit_timeout_is_kept_even_when_it_is_thirty(transport, module, timeout):
    transport["errors"] = [TimeoutError("timed out")]
    module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter, timeout=timeout)
    assert transport["timeouts"] == [timeout, timeout]
    assert transport["sleeps"] == [1.0]


@pytest.mark.parametrize("module", MODULES)
def test_one_retry_is_enough_for_the_short_first_try(transport, module):
    transport["errors"] = [TimeoutError("timed out")]
    module._http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter, max_retries=1)
    assert transport["timeouts"] == [3, 30]
    assert transport["sleeps"] == []


def test_the_web_api_gets_the_short_first_try_unless_it_names_a_limit(transport):
    transport["errors"] = [TimeoutError("timed out")]
    assert _espn_base.espn_web_request("basketball/nba", "standings") == {"ok": True}
    transport["errors"] = [TimeoutError("timed out")]
    assert _espn_base.espn_web_request("basketball/nba", "standings", {"level": 3}, timeout=10) == {"ok": True}
    assert transport["timeouts"] == [3, 30, 10, 10]


def test_a_shared_deadline_still_means_one_try_with_what_is_left(transport, monkeypatch):
    monkeypatch.setattr("time.monotonic", lambda: 100.0)
    transport["errors"] = [TimeoutError("timed out")]
    read = _espn_base.espn_with_deadline(
        107.0, _espn_base._http_fetch, "https://espn.test", rate_limiter=_espn_base._espn_rate_limiter
    )
    assert read[0] is None
    assert transport["timeouts"] == [7.0]
    assert transport["sleeps"] == []


@pytest.mark.parametrize("module", MODULES)
def test_a_reply_without_a_reachable_socket_keeps_the_short_read(transport, module, monkeypatch):
    monkeypatch.setattr(_Raw, "__init__", lambda self, page: None)
    transport["body_seconds"] = [3.5]
    module._live_http_fetch("https://espn.test", rate_limiter=module._espn_rate_limiter)
    assert transport["timeouts"] == [3, 30]
    assert transport["sleeps"] == []


# --- The same on a real socket, with the limits scaled down.


@pytest.fixture
def server():
    import http.server
    import threading

    plan = {"header_delay": 0.0, "body_delay": 0.0, "requests": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            # Not time.sleep: the test replaces it to record the client's pauses.
            pause = threading.Event().wait
            plan["requests"] += 1
            first = plan["requests"] == 1
            if first:
                pause(plan["header_delay"])
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.flush()
            if first:
                pause(plan["body_delay"])
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    plan["url"] = f"http://127.0.0.1:{httpd.server_address[1]}/"
    yield plan
    httpd.shutdown()
    httpd.server_close()


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize(
    ("header_delay", "body_delay", "requests"),
    [(0.0, 0.6, 1), (0.6, 0.0, 2)],
    ids=["slow-body-read-once", "late-headers-asked-again"],
)
def test_on_a_real_socket(server, monkeypatch, module, header_delay, body_delay, requests):
    monkeypatch.setattr(module, "_FIRST_TRY_TIMEOUT", 0.2)
    monkeypatch.setattr(module, "_DEFAULT_TIMEOUT", 5, raising=False)
    monkeypatch.setattr(type(module._espn_rate_limiter), "acquire", lambda _self: None)
    sleeps = []
    monkeypatch.setattr("time.sleep", sleeps.append)
    server.update(header_delay=header_delay, body_delay=body_delay)
    raw, err = module._live_http_fetch(server["url"], rate_limiter=module._espn_rate_limiter)
    assert (raw, err) == (b'{"ok": true}', None)
    assert server["requests"] == requests
    assert sleeps == []
