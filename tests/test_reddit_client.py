import httpx
import pytest

from app.core.config import Settings
from app.services.reddit_client import RedditPublicJsonClient, RedditUnavailableError, parse_posts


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
    assert posts[0]["source_id"] == "t3_abc"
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


def test_parse_comments_flattens_tree():
    from app.services.reddit_client import parse_comments

    tree = [
        {"data": {"children": []}},
        {"data": {"children": [
            {"kind": "t1", "data": {"name": "t1_a", "author": "u1", "body": "Long $NVDA", "created_utc": 1700000000,
                                    "score": 12, "replies": {"data": {"children": [
                                        {"kind": "t1", "data": {"name": "t1_b", "author": "u2", "body": "same",
                                                                "created_utc": 1700000100, "score": 3, "replies": ""}},
                                        {"kind": "more", "data": {"children": ["x"]}},
                                    ]}}}},
            {"kind": "t1", "data": {"name": "t1_c", "author": "u3", "body": "[deleted]", "created_utc": 1700000200}},
        ]}},
    ]
    comments = parse_comments(tree, "t3_post")
    assert [c["source_id"] for c in comments] == ["t1_a", "t1_b"]
    assert all(c["post_source_id"] == "t3_post" for c in comments)
    assert comments[0]["score"] == 12


def test_oauth_client_fetches_token_and_uses_bearer(monkeypatch):
    from app.services.reddit_client import RedditOAuthClient

    settings = Settings(_env_file=None, REDDIT_CLIENT_ID="id", REDDIT_CLIENT_SECRET="secret",
                        REDDIT_MIN_DELAY_SECONDS=0, REDDIT_MAX_REQUESTS_PER_MIN=1000, REDDIT_MAX_RETRIES=0)
    assert settings.effective_reddit_mode == "oauth"
    token_calls, seen_auth = [], []

    def fake_post(url, auth=None, data=None, headers=None, timeout=None):
        token_calls.append((url, auth, data))
        return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600},
                              request=httpx.Request("POST", url))

    def fake_get(self, url, params=None, timeout=None):
        seen_auth.append(self.headers.get("Authorization"))
        return httpx.Response(200, json={"data": {"children": []}},
                              request=httpx.Request("GET", "https://oauth.reddit.com" + url))

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(httpx.Client, "get", fake_get)
    with RedditOAuthClient(settings) as client:
        client.fetch_listing("stocks", sort="new")
        client.fetch_listing("stocks", sort="hot")
    assert len(token_calls) == 1  # token refolosit până expiră
    assert token_calls[0][1] == ("id", "secret")
    assert seen_auth == ["bearer tok", "bearer tok"]


def test_mode_auto_without_credentials_is_arctic_shift():
    assert Settings(_env_file=None).effective_reddit_mode == "arctic"
    assert Settings(_env_file=None, REDDIT_MODE="oauth").effective_reddit_mode == "arctic"
    assert Settings(_env_file=None, REDDIT_MODE="rss_fallback").effective_reddit_mode == "rss"
    assert Settings(_env_file=None, REDDIT_MODE="public_json").effective_reddit_mode == "public_json"
