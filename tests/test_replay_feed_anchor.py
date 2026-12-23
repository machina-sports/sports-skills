"""A feed URL with an anchor is recorded and replayed as the page it names: no server sees the anchor."""

import io
import json
import urllib.request

import pytest

from sports_skills import news

FEED = "https://www.espn.com/espn/rss/nba/news"
# ESPN's NBA feed as read on Dec 23, 2026, cut to one item.
RSS = (
    b'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
    b"<title><![CDATA[www.espn.com - NBA]]></title><link>https://www.espn.com</link>"
    b"<item><title><![CDATA[NBA owners unanimously approve Las Vegas expansion team]]></title>"
    b"<link><![CDATA[https://www.espn.com/nba/story/_/id/50862104/nba-owners-unanimously-approve-las-vegas-expansion-team]]></link>"
    b"<pubDate>Tue, 22 Dec 2026 22:52:38 EST</pubDate></item></channel></rss>"
)


@pytest.mark.parametrize("anchor", ["NBA", "top-" + "0123456789abcdef" * 4], ids=["word", "longer-than-a-body-hash"])
def test_an_anchored_feed_replays_from_the_pages_one_entry(monkeypatch, tmp_path, anchor):
    """Recorded with "#NBA" on the URL, the feed was a replay miss, and fill read the same page again."""
    sent = []

    def urlopen(request, *args, **kwargs):
        sent.append(request.full_url)
        return io.BytesIO(RSS)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("SPORTS_SKILLS_REPLAY_DIR", str(tmp_path))
    monkeypatch.setenv("SPORTS_SKILLS_REPLAY", "record")
    recorded = news.fetch_items(url=f"{FEED}#{anchor}")
    title = "NBA owners unanimously approve Las Vegas expansion team"
    assert recorded["status"] is True and [item["title"] for item in recorded["data"]["items"]] == [title]
    assert sent == [f"{FEED}#{anchor}"]

    for mode in ("replay", "fill"):
        monkeypatch.setenv("SPORTS_SKILLS_REPLAY", mode)
        for url in (f"{FEED}#{anchor}", FEED):
            assert news.fetch_items(url=url)["data"]["items"] == recorded["data"]["items"], (mode, url)
    assert sent == [f"{FEED}#{anchor}"]  # nothing sent on replay or fill
    (entry,) = [json.loads(path.read_text()) for path in tmp_path.rglob("*.json")]
    assert entry["url"] == FEED
