"""Sentiment: media VADER + clasificator de poziție (FinTwitBERT), cu revenire la VADER."""

from __future__ import annotations

import sys
from datetime import datetime, timezone

import pytest

from app.db.models import SocialComment, SocialPost, Ticker, TickerMention
from app.services import sentiment
from app.services.aggregations import rescore_sentiment
from app.services.sentiment import StanceClassifier, analyze_sentiment, sentiment_for_symbol


class FakeClassifier:
    """Întoarce un scor fix pe frază și ține minte ce fraze a primit."""

    model_id = "fake/stance"

    def __init__(self, value: float = -1.0, fail: bool = False) -> None:
        self.value, self.fail, self.calls = value, fail, []

    def score(self, sentences: list[str]) -> list[float]:
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append(list(sentences))
        return [self.value] * len(sentences)


@pytest.fixture()
def fake(monkeypatch):
    clf = FakeClassifier()
    monkeypatch.setattr(sentiment, "active_classifier", lambda: clf)
    return clf


def test_ensemble_is_mean_of_vader_and_stance(fake):
    text = "Great quarter, amazing growth. I just opened a short position on SOXX."
    vader = analyze_sentiment(text).compound
    result = sentiment_for_symbol(text, "SOXX", 1)
    assert result.compound == pytest.approx((vader + fake.value) / 2, abs=1e-4)
    assert fake.calls == [["Great quarter, amazing growth.", "I just opened a short position on SOXX."]]


def test_bearish_stance_can_flip_positive_vader(fake):
    # VADER vede doar „great"/„amazing"; poziția autorului e short → media iese negativă
    text = "Great run, amazing rally. Opened puts on SOXX"
    assert analyze_sentiment(text).compound > 0
    assert sentiment_for_symbol(text, "SOXX", 1).label == "negative"


def test_multi_ticker_uses_only_sentences_with_the_symbol(fake):
    text = "NVDA crushes it, best quarter ever.\nINTC is dying, terrible guidance."
    sentiment_for_symbol(text, "INTC", 2)
    assert fake.calls == [["INTC is dying, terrible guidance."]]


def test_falls_back_to_vader_when_model_unavailable(monkeypatch):
    monkeypatch.setattr(sentiment, "active_classifier", lambda: None)
    text = "Terrible results, awful management"
    assert sentiment_for_symbol(text, "XYZ", 1) == analyze_sentiment(text)


def test_falls_back_to_vader_when_model_errors(monkeypatch):
    monkeypatch.setattr(sentiment, "active_classifier", lambda: FakeClassifier(fail=True))
    text = "This company has great products and amazing growth"
    assert sentiment_for_symbol(text, "XYZ", 1) == analyze_sentiment(text)


def test_classifier_missing_dependencies_is_unavailable_not_fatal(monkeypatch):
    monkeypatch.setitem(sys.modules, "transformers", None)  # import → ImportError
    clf = StanceClassifier("fake/does-not-matter")
    assert clf.available() is False
    assert clf.available() is False  # nu reîncearcă la fiecare mențiune
    with pytest.raises(RuntimeError):
        clf.score(["anything"])


def test_unknown_backend_means_vader(monkeypatch):
    from app.core import config

    monkeypatch.setattr(config.get_settings(), "SENTIMENT_MODEL", "nonsense")
    assert sentiment._configured()[0] == "vader"
    assert sentiment.backend_name() == "vader"


def test_rescore_cleans_legacy_html_and_updates_mentions(fake, db_session):
    now = datetime.now(tz=timezone.utc)
    legacy_body = ('<!-- SC_OFF --><div class="md"><p>Loading up on $MU, guidance looks strong.</p></div>'
                   '<!-- SC_ON --> &#32; submitted by &#32; <a href="https://www.reddit.com/user/x"> /u/x </a>')
    db_session.add_all([
        Ticker(symbol="MU", is_valid=True, company_name="Micron", market_cap=1e11),
        SocialPost(source_id="t3_old", source="reddit", subreddit="stocks", title="MU thesis &amp; DD",
                   body=legacy_body, url="u", permalink="p", created_utc=now),
        SocialComment(source_id="t1_c", post_source_id="t3_old", body="Shorting MU here", created_utc=now),
    ])
    db_session.add_all([
        TickerMention(symbol="MU", post_source_id="t3_old", created_utc=now, source="reddit",
                      sentiment_compound=0.99, source_type="post"),
        TickerMention(symbol="MU", post_source_id="t3_old", comment_source_id="t1_c", created_utc=now,
                      source="reddit", sentiment_compound=0.0, source_type="comment"),
    ])
    db_session.commit()

    stats = rescore_sentiment(db_session)

    assert stats["mentions"] == 2 and stats["changed"] == 2 and stats["skipped_no_text"] == 0
    (sentences,) = fake.calls  # one batched model call for every mention (WP-03)
    assert sentences == ["MU thesis & DD", "Loading up on $MU, guidance looks strong.", "Shorting MU here"]
    for m in db_session.query(TickerMention):
        assert -1.0 <= m.sentiment_compound < 0.99


def _cached_fintwit() -> bool:
    try:
        import transformers  # noqa: F401
        from huggingface_hub import try_to_load_from_cache
    except Exception:
        return False
    return isinstance(try_to_load_from_cache(sentiment.DEFAULT_HF_MODEL, "config.json"), str)


@pytest.mark.skipif(not _cached_fintwit(), reason="FinTwitBERT nu e descărcat local (fără rețea în teste)")
def test_real_fintwit_reads_stance():
    clf = StanceClassifier(sentiment.DEFAULT_HF_MODEL)
    assert clf.available()
    bearish, bullish = clf.score([
        "I started to build SOXX short positions last week.",
        "Loading up on CEG before the market realizes it, this is going much higher.",
    ])
    assert bearish < -0.3 < 0.3 < bullish


def test_score_batch_matches_one_by_one_with_a_single_model_call(fake):
    """WP-03 (F-12): the run's sentences go to the model in one batched call, with the same scores as before."""
    items = [("NVDA crushes it. INTC is dying.", "NVDA", 2), ("NVDA crushes it. INTC is dying.", "INTC", 2),
             ("Bought more $MU today, great quarter", "MU", 1), ("", "AMD", 1), ("$TSLA", "TSLA", 1)]
    one_by_one = [sentiment_for_symbol(text, symbol, n) for text, symbol, n in items]
    fake.calls.clear()
    batched = sentiment.score_batch(items)
    assert batched == one_by_one
    assert len(fake.calls) == 1
    assert len(fake.calls[0]) == len(set(fake.calls[0]))  # each sentence once


def test_score_batch_falls_back_to_vader_when_the_model_fails(monkeypatch):
    monkeypatch.setattr(sentiment, "active_classifier", lambda: FakeClassifier(fail=True))
    items = [("Great quarter for $MU", "MU", 1)]
    assert sentiment.score_batch(items) == [analyze_sentiment("Great quarter for $MU")]
    assert sentiment.score_batch([]) == []
