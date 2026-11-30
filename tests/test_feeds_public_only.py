"""Feeds fetched for a remote caller come only from public addresses, redirects included."""

import http.server
import threading

import pytest

from sports_skills import _feeds

FEED = b"<rss><channel><title>private</title><item><title>secret</title></item></channel></rss>"


@pytest.fixture
def servers():
    """A feed server and a second server that redirects to it, both on loopback."""
    hits = []

    def serve(handler):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    class Feed(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/rss+xml")
            self.end_headers()
            self.wfile.write(FEED)

        def log_message(self, *args):
            pass

    feed = serve(Feed)

    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{feed.server_port}/internal.xml")
            self.end_headers()

        def log_message(self, *args):
            pass

    redirect = serve(Redirect)
    yield f"http://127.0.0.1:{redirect.server_port}/feed.xml", hits
    feed.shutdown()
    redirect.shutdown()


@pytest.fixture
def public_only():
    token = _feeds.PUBLIC_ONLY.set(True)
    yield
    _feeds.PUBLIC_ONLY.reset(token)


def test_without_the_flag_a_local_feed_is_read_as_before(servers):
    url, hits = servers
    feed, err = _feeds.parse(url)
    assert err is None and feed.feed.title == "private"
    assert hits == ["/internal.xml"]


@pytest.mark.parametrize("url", ["/etc/passwd", "file:///etc/passwd", "ftp://example.com/f.xml", "http://127.0.0.1/f.xml"])
def test_a_non_public_url_is_refused_before_any_fetch(public_only, url):
    feed, err = _feeds.parse(url)
    assert feed is None and err["message"].startswith("Feed URL refused:")


def test_a_redirect_to_a_private_address_is_not_followed(public_only, servers, monkeypatch):
    url, hits = servers
    # The first server stands in for a public host: its address passes, the redirect target's does not.
    answers = iter([True, False])
    monkeypatch.setattr(_feeds, "public_url_error", lambda value: None)
    monkeypatch.setattr(_feeds, "_is_public", lambda address: next(answers))
    feed, err = _feeds.parse(url)
    assert feed is None and "not a public address" in err["message"]
    assert hits == []


def test_a_name_that_resolves_public_but_connects_private_is_refused(public_only, servers, monkeypatch):
    """The connected peer is what counts, whatever the earlier lookup said."""
    url, hits = servers
    monkeypatch.setattr(_feeds, "public_url_error", lambda value: None)
    feed, err = _feeds.parse(url)
    assert feed is None and "not a public address" in err["message"]
    assert hits == []


def test_a_public_feed_is_fetched_through_the_checked_connection(public_only, servers, monkeypatch):
    url, hits = servers
    monkeypatch.setattr(_feeds, "public_url_error", lambda value: None)
    monkeypatch.setattr(_feeds, "_is_public", lambda address: True)
    feed, err = _feeds.parse(url)
    assert err is None and feed.entries[0].title == "secret"
    assert hits == ["/internal.xml"]


def test_address_classes():
    for address in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "100.64.0.1", "::1", "fd00::1", "::ffff:10.0.0.1"):
        assert _feeds._is_public(address) is False, address
    for address in ("151.101.0.81", "2606:4700::6810:84e5", "::ffff:151.101.0.81"):
        assert _feeds._is_public(address) is True, address
