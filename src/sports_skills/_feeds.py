"""``feedparser.parse`` for remote RSS/Atom feeds, honouring ``SPORTS_SKILLS_REPLAY``.

feedparser fetches URLs itself, so it never passes through ``_http_fetch``.
In ``off`` mode — and for non-HTTP sources such as a local file — ``parse`` is
exactly ``feedparser.parse(url)``. In ``record``/``replay`` the feed bytes are
fetched through ``_replay.fetch`` and parsed from memory, so a replay never
touches the network and returns what the recording saw.

A caller that fetches on behalf of a remote client (the MCP server) sets
``PUBLIC_ONLY``. A feed is then read only over http(s), and every connection
made for it, the first and each redirect, must reach a public address.
"""

from __future__ import annotations

import contextvars
import http.client
import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request

import feedparser

from sports_skills import _replay

PUBLIC_ONLY = contextvars.ContextVar("sports_skills_feeds_public_only", default=False)


def _is_public(address):
    ip = ipaddress.ip_address(str(address).split("%")[0])
    return (getattr(ip, "ipv4_mapped", None) or ip).is_global


def public_url_error(url):
    """Why a remote caller may not have this URL fetched, or None when it may."""
    parts = urllib.parse.urlsplit(str(url))
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "it must be an http(s) URL"
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return "its host does not resolve"
    if not all(_is_public(entry[4][0]) for entry in found):
        return "its host is not a public address"
    return None


def _public_connection(address, *args, **kwargs):
    """Connect, then refuse a peer that is not public before any byte is sent.

    Checking the connected peer, not a name looked up beforehand, also covers a
    host whose DNS answer changes between the check and the connection.
    """
    sock = socket.create_connection(address, *args, **kwargs)
    if not _is_public(sock.getpeername()[0]):
        sock.close()
        raise OSError(f"{address[0]} is not a public address")
    return sock


class _PublicHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _public_connection


class _PublicHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _public_connection


class _PublicHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_PublicHTTPConnection, req)


class _PublicHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PublicHTTPSConnection, req, context=self._context)


def _public_opener():
    """http(s) only, no proxy, no file: or ftp:, every hop through the peer check."""
    opener = urllib.request.OpenerDirector()
    for handler in (
        _PublicHTTPHandler(),
        _PublicHTTPSHandler(),
        urllib.request.HTTPRedirectHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener


def parse(url):
    """Return ``(feed, None)`` or ``(None, error_dict)``.

    Errors occur in record/replay mode (``replay_miss``/``replay_error`` from
    ``_replay``, or a live fetch failure while recording) and under
    ``PUBLIC_ONLY`` (a refused URL or a failed fetch). HTTP errors carry
    ``status_code``. Otherwise feedparser reports failures on the feed itself
    (``status``/``bozo``), as before.
    """
    replaying = _replay.mode() != _replay.OFF
    if PUBLIC_ONLY.get():
        reason = public_url_error(url)
        if reason:
            return None, {"error": True, "message": f"Feed URL refused: {reason}."}
    elif not replaying or not str(url).lower().startswith(("http://", "https://")):
        return feedparser.parse(url), None
    raw, err = _replay.fetch(url, lambda: _live_fetch(url)) if replaying else _live_fetch(url)
    if err is not None:
        return None, err
    return feedparser.parse(raw), None


def _live_fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": feedparser.USER_AGENT})
    open_url = _public_opener().open if PUBLIC_ONLY.get() else urllib.request.urlopen
    try:
        with open_url(req, timeout=30) as resp:
            return resp.read(), None
    except urllib.error.HTTPError as e:
        return None, {"error": True, "status_code": e.code, "message": f"HTTP {e.code}"}
    except Exception as e:
        return None, {"error": True, "message": str(e)}
