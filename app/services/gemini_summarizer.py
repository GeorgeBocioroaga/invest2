from __future__ import annotations

import logging
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_COMMENT_URLS = [
    "https://old.reddit.com/r/{subreddit}/comments/{post_id}.json",
    "https://www.reddit.com/comments/{post_id}.json",
    "https://www.reddit.com/r/{subreddit}/comments/{post_id}.json",
]
_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"


def _clean_post_id(source_id: str) -> str:
    """Strip Reddit type prefix: t3_abc123 → abc123."""
    if "_" in source_id:
        return source_id.split("_", 1)[1]
    return source_id


def _fetch_comments(subreddit: str, post_id: str, limit: int = 30) -> list[str]:
    clean_id = _clean_post_id(post_id)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
    }
    data = None
    for url_tpl in _COMMENT_URLS:
        url = url_tpl.format(subreddit=subreddit, post_id=clean_id)
        try:
            resp = httpx.get(
                url,
                params={"limit": limit, "depth": 2, "raw_json": 1},
                headers=headers,
                timeout=20,
                follow_redirects=True,
            )
            if resp.status_code == 200:
                data = resp.json()
                break
            logger.debug("reddit_comments_attempt_failed", extra={"url": url, "status": resp.status_code})
        except Exception as exc:
            logger.debug("reddit_comments_attempt_error", extra={"url": url, "error": str(exc)})
            continue

    if data is None:
        logger.warning("reddit_comments_fetch_failed", extra={"post_id": post_id})
        return []

    comments: list[str] = []

    def _extract(listing: Any) -> None:
        if not isinstance(listing, dict):
            return
        data_block = listing.get("data") or {}
        for child in data_block.get("children") or []:
            payload = child.get("data") or {}
            body = payload.get("body", "")
            if body and body not in ("[deleted]", "[removed]") and len(body) > 10:
                comments.append(body[:500])
            if payload.get("replies"):
                _extract(payload["replies"])

    if isinstance(data, list) and len(data) >= 2:
        _extract(data[1])

    return comments[:limit]


def summarize_post_comments(
    subreddit: str,
    post_id: str,
    post_title: str,
    symbol: str,
    api_key: str,
    post_body: str = "",
) -> dict[str, Any]:
    comments = _fetch_comments(subreddit, post_id)
    source_label = ""

    if comments:
        content = "\n".join(f"- {c}" for c in comments[:20])
        source_label = f"{len(comments)} comentarii Reddit"
        prompt = (
            f"Rezuma SCURT (max 4 bullet points, max 15 cuvinte fiecare) ce spun investitorii "
            f"despre {symbol} in aceste comentarii Reddit. Doar faptele cheie.\n\n"
            f"Post: {post_title}\n\nComentarii:\n{content}\n\n"
            f"Raspunde in romana, 3-4 bullets scurte."
        )
    elif post_body and len(post_body.strip()) > 50:
        content = post_body[:1500]
        source_label = "continut postare"
        prompt = (
            f"Rezuma SCURT (max 4 bullet points, max 15 cuvinte fiecare) teza acestei postari "
            f"despre {symbol}. Doar punctele cheie.\n\n"
            f"Titlu: {post_title}\nContinut: {content}\n\n"
            f"Raspunde in romana, 3-4 bullets scurte."
        )
    else:
        source_label = "analiza titlu"
        prompt = (
            f"Pe baza titlului '{post_title}' din r/{subreddit}, da 3 puncte scurte "
            f"despre ce discuta investitorii legat de {symbol}. Max 12 cuvinte per bullet.\n\n"
            f"Raspunde in romana."
        )

    try:
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("gemini-2.5-flash")
        response = model.generate_content(
            prompt,
            generation_config=genai.types.GenerationConfig(
                temperature=0.2,
                max_output_tokens=200,
            ),
        )
        text = response.text.strip() if response.text else ""
        if not text:
            return {"error": "Gemini nu a returnat un raspuns.", "comments_count": len(comments), "source": source_label}
        return {"summary": text, "comments_count": len(comments), "source": source_label}
    except Exception as exc:
        logger.warning("gemini_summarize_failed", extra={"error": str(exc)})
        return {"error": f"Eroare Gemini: {str(exc)[:200]}", "comments_count": len(comments)}
