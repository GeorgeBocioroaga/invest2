import httpx
import pytest

from app.core.config import Settings
from app.services.reddit_public_json_client import RedditPublicJsonClient, RedditUnavailableError, parse_posts


def test_reddit_public_json_fetch_listing(monkeypatch):
    settings = Settings(_env_file=None)
    settings.REDDIT_MAX_RETRIES = 0
    settings.REDDIT_MIN_DELAY_SECONDS = 0
    settings.REDDIT_MAX_REQUESTS_PER_MIN = 1000

    payload = {
        "data": {
            "children": [
                {
                    "data": {
                        "id": "abc",
                        "title": "Test $TSLA",
                        "selftext": "body",
                        "created_utc": 1700000000,
                        "score": 10,
                        "num_comments": 5,
                        "url": "https://example.com",
                        "permalink": "/r/test/comments/abc",
                        "subreddit": "test",
                    }
                }
            ]
        }
    }

    def fake_get(self, url, params=None, timeout=None):
        request = httpx.Request("GET", "https://www.reddit.com" + url)
        return httpx.Response(200, json=payload, request=request)

    monkeypatch.setattr(httpx.Client, "get", fake_get)

    client = RedditPublicJsonClient(settings)
    listing = client.fetch_listing("test", sort="hot")
    posts = parse_posts(listing, settings.REDDIT_BASE_URL, store_selftext=True)
    client.close()

    assert len(posts) == 1
    assert posts[0]["source_id"] == "abc"
    assert posts[0]["subreddit"] == "test"


def test_reddit_public_json_unavailable(monkeypatch):
    settings = Settings(_env_file=None)
    settings.REDDIT_MAX_RETRIES = 0
    settings.REDDIT_MIN_DELAY_SECONDS = 0
    settings.REDDIT_MAX_REQUESTS_PER_MIN = 1000

    def fake_get(self, url, params=None, timeout=None):
        request = httpx.Request("GET", "https://www.reddit.com" + url)
        return httpx.Response(403, json={}, request=request)

    monkeypatch.setattr(httpx.Client, "get", fake_get)

    client = RedditPublicJsonClient(settings)
    with pytest.raises(RedditUnavailableError):
        client.fetch_listing("test", sort="hot")
    client.close()
