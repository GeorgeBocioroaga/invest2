"""SEN-03: the labelled sentiment set and the evaluation (VADER only in tests: see conftest)."""

from app.services import sentiment_eval


def test_spearman_with_ties():
    assert abs(sentiment_eval.spearman([1, 2, 3, 4], [1, 2, 3, 4]) - 1.0) < 1e-9
    assert abs(sentiment_eval.spearman([4, 3, 2, 1], [1, 2, 3, 4]) + 1.0) < 1e-9
    assert sentiment_eval._ranks([0.5, 0.1, 0.5]) == [2.5, 1.0, 2.5]
    assert sentiment_eval.spearman([1, 1, 1], [1, 2, 3]) is None


def test_labelled_set_and_vader_baseline():
    rows = sentiment_eval.load()
    assert len(rows) == 95 and sum(1 for r in rows if r["label"] in sentiment_eval.VALUE) == 63
    result = sentiment_eval.evaluate()
    vader = result["vader"]
    assert vader["n"] == 63 and abs(vader["spearman"] - 0.357) < 0.02  # 15.11: 0.36
    assert vader["bearish"] == (4, 7) and vader["bullish"][1] == 26
    assert result["app"] == vader  # without torch in tests the app's method is VADER
