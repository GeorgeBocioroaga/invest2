"""The disk cache of the pages read by the local model (ANL-21): hits, expiry, cached refusals, size limit."""

import pytest

from app.services.page_cache import ERROR_HOURS, PageCache
from app.services.web_search import PageError


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def _page(url: str, text: str = "x" * 1000, chars: int = 1000) -> dict:
    return {"url": url, "title": "T", "date": "2026-11-20", "text": text, "chars": chars}


def test_second_read_comes_from_the_cache(tmp_path):
    calls = []

    def read(url, max_chars=5000, **kwargs):
        calls.append(url)
        return _page(url)

    clock = Clock()
    reader = PageCache(tmp_path, ttl_days=7, clock=clock).reader(read)
    first = reader("https://a.com/x", 30000)
    second = reader("https://a.com/x", 30000)
    assert calls == ["https://a.com/x"]
    assert first["text"] == second["text"] and second["cached"] is True and "cached" not in first
    assert reader("https://a.com/x", 100)["text"] == "x" * 100  # a shorter read is cut from the cached text

    clock.now += 7 * 86400 + 1  # expired
    reader("https://a.com/x", 30000)
    assert calls == ["https://a.com/x", "https://a.com/x"]


def test_text_cut_shorter_than_now_asked_is_downloaded_again(tmp_path):
    calls = []

    def read(url, max_chars=5000, **kwargs):
        calls.append(max_chars)
        return _page(url, text="y" * min(max_chars, 8000), chars=8000)

    reader = PageCache(tmp_path).reader(read)
    reader("https://a.com/long", 5000)
    reader("https://a.com/long", 30000)  # only 5,000 of 8,000 characters were kept
    reader("https://a.com/long", 30000)
    assert calls == [5000, 30000]


def test_refusals_are_cached_for_a_day_but_network_failures_are_not(tmp_path):
    calls = []

    def read(url, max_chars=5000, **kwargs):
        calls.append(url)
        if "blocked" in url:
            raise PageError("the site answered 403 (it may block automated requests)")
        raise PageError("the page could not be downloaded: timeout", transient=True)

    clock = Clock()
    reader = PageCache(tmp_path, clock=clock).reader(read)
    for _ in range(2):
        with pytest.raises(PageError, match="403"):
            reader("https://blocked.com/a", 5000)
        with pytest.raises(PageError, match="timeout"):
            reader("https://slow.com/a", 5000)
    assert calls == ["https://blocked.com/a", "https://slow.com/a", "https://slow.com/a"]
    clock.now += ERROR_HOURS * 3600 + 1
    with pytest.raises(PageError):
        reader("https://blocked.com/a", 5000)
    assert calls[-1] == "https://blocked.com/a"


def test_damaged_file_is_a_miss_and_the_oldest_files_are_trimmed(tmp_path):
    cache = PageCache(tmp_path, max_files=3)
    cache._path("https://a.com/bad").parent.mkdir(parents=True, exist_ok=True)
    cache._path("https://a.com/bad").write_text("{not json", encoding="utf-8")
    assert cache.get("https://a.com/bad", 5000) is None
    for i in range(5):
        cache.put(f"https://a.com/{i}", page=_page(f"https://a.com/{i}"))
    assert len(list(tmp_path.glob("*.json"))) == 3
