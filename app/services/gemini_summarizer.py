"""Rezumat AI (Google Gemini) al discuției despre o postare Reddit.

Sursa textului, în ordine: comentariile salvate în DB (ingerate prin RSS/OAuth) →
textul postării → titlul. Nu se mai fac cereri directe la Reddit de aici.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import _, language_name, ngettext
from app.db.models import SocialComment, SocialPost
from app.services import gemini_client

logger = logging.getLogger(__name__)

MAX_COMMENTS = 25
MAX_COMMENT_CHARS = 500


def _stored_comments(db: Session, post_source_id: str) -> list[str]:
    rows = db.execute(
        select(SocialComment.body)
        .where(SocialComment.post_source_id == post_source_id)
        .order_by(SocialComment.score.desc().nulls_last(), SocialComment.created_utc.desc())
        .limit(MAX_COMMENTS)
    ).scalars().all()
    return [body[:MAX_COMMENT_CHARS] for body in rows if body and len(body) > 10]


def build_prompt(post: SocialPost, symbol: str, comments: list[str]) -> tuple[str, str]:
    """Returns (prompt, source label). The prompt is English; the answer comes in the page's language."""
    title = post.title or ""
    answer_in = f"Answer in {language_name()}."
    if comments:
        content = "\n".join(f"- {c}" for c in comments)
        return (
            f"Summarize BRIEFLY (max 4 bullet points, max 15 words each) what investors say about {symbol} in "
            f"these Reddit comments. Key facts only.\n\nPost: {title}\n\nComments:\n{content}\n\n{answer_in}",
            ngettext("%(count)s Reddit comment", "%(count)s Reddit comments", len(comments)),
        )
    body = (post.body or "").strip()
    if len(body) > 50:
        return (
            f"Summarize BRIEFLY (max 4 bullet points, max 15 words each) the thesis of this post about "
            f"{symbol}. Key points only.\n\nTitle: {title}\nContent: {body[:1500]}\n\n{answer_in}",
            _("post content"),
        )
    return (
        f"Based on the title '{title}' from r/{post.subreddit or 'investing'}, give 3 short points about "
        f"what investors are discussing regarding {symbol}. Max 12 words per bullet.\n\n{answer_in}",
        _("title only"),
    )


def _call_gemini(prompt: str, api_key: str, model: str) -> str:
    generation_config: dict[str, Any] = {"temperature": 0.2, "maxOutputTokens": 400}
    if model.startswith("gemini-2.5-flash"):
        # rezumat scurt: fără „thinking", ca bugetul de tokeni să meargă în răspuns
        generation_config["thinkingConfig"] = {"thinkingBudget": 0}
    # butonul din pagină așteaptă răspunsul: cel mult o reîncercare
    payload = gemini_client.generate(
        model, api_key,
        {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": generation_config},
        timeout=30, max_retries=1,
    )
    parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts).strip()


def summarize_post(db: Session, post: SocialPost, symbol: str, api_key: str, model: str) -> dict[str, Any]:
    comments = _stored_comments(db, post.source_id)
    prompt, source_label = build_prompt(post, symbol, comments)
    try:
        text = _call_gemini(prompt, api_key, model)
    except Exception as exc:
        logger.warning("gemini_summarize_failed", extra={"error": str(exc)})
        return {"error": str(exc)[:300], "comments_count": len(comments), "source": source_label}
    if not text:
        return {"error": _("Gemini returned no response."), "comments_count": len(comments), "source": source_label}
    return {"summary": text, "comments_count": len(comments), "source": source_label}
