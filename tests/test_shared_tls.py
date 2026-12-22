"""Requests share one set of loaded certificates.

Python 3.11 and older load them again for every request: 20 ms of processor time each on a small server,
6 of the 10 seconds a value scan of a college night cost.
"""

import io
import json
from unittest.mock import patch

import pytest

from sports_skills import _espn_base
from sports_skills.kalshi import _connector as kalshi
from sports_skills.polymarket import _connector as polymarket


class _Response(io.BytesIO):
    headers = {}


@pytest.mark.parametrize(
    "fetch",
    [
        lambda: _espn_base._live_http_fetch("https://example.test/a"),
        lambda: kalshi._live_http_fetch("https://example.test/b"),
        lambda: polymarket._live_http_fetch("https://example.test/c", polymarket._clob_rate_limiter),
    ],
    ids=["espn", "kalshi", "polymarket"],
)
def test_one_context_serves_every_request(fetch):
    contexts = []

    def urlopen(req, timeout=None, context=None):
        contexts.append(context)
        return _Response(json.dumps({}).encode())

    with patch("urllib.request.urlopen", side_effect=urlopen):
        fetch()
        fetch()
    assert contexts[0] is not None and contexts[0] is contexts[1]
    assert contexts[0].check_hostname and contexts[0].verify_mode.name == "CERT_REQUIRED"
