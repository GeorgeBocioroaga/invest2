"""SEN-03: the sentiment methods on the hand-labelled mentions in eval/sentiment_labels.jsonl (95 post mentions,
labelled on 15.11.2026: bullish / neutral / bearish towards the ticker, or "not about this stock").

`python -m app.cli sentiment-eval` scores the 63 mentions about the stock with VADER (+ the WSB lexicon) and with the
method the app uses (SENTIMENT_MODEL: the average of VADER and FinTwitBERT when torch is installed), and reports:
- the Spearman rank correlation between the score and the label (bearish -1, neutral 0, bullish 1);
- how many bullish / bearish mentions get a score on the right side of ±0.05, and how many neutral ones stay inside.
The realistic ceiling is low: on Reddit even models trained for it agree with people only moderately.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from app.core.config import BASE_DIR
from app.services import sentiment

PATH = BASE_DIR / "eval" / "sentiment_labels.jsonl"
VALUE = {"S": -1, "N": 0, "B": 1}
NEUTRAL_BAND = 0.05


def load(path: Path = PATH) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            if "_about" not in item:
                rows.append(item)
    return rows


def _ranks(values: list[float]) -> list[float]:
    """Average ranks (ties share the mean rank), as Spearman needs."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(x: list[float], y: list[float]) -> float | None:
    if len(x) < 3:
        return None
    rx, ry = _ranks(x), _ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx) ** 0.5
    vy = sum((b - my) ** 2 for b in ry) ** 0.5
    return cov / (vx * vy) if vx and vy else None


def score_with(rows: list[dict[str, Any]], scorer: Callable[[dict[str, Any]], float]) -> dict[str, Any]:
    about = [r for r in rows if r["label"] in VALUE]
    scores = [scorer(r) for r in about]
    labels = [VALUE[r["label"]] for r in about]

    def share(label: str, ok: Callable[[float], bool]) -> tuple[int, int]:
        picked = [s for s, r in zip(scores, about) if r["label"] == label]
        return sum(1 for s in picked if ok(s)), len(picked)

    return {
        "n": len(about),
        "spearman": spearman(scores, labels),
        "bullish": share("B", lambda s: s >= NEUTRAL_BAND),
        "bearish": share("S", lambda s: s <= -NEUTRAL_BAND),
        "neutral": share("N", lambda s: -NEUTRAL_BAND < s < NEUTRAL_BAND),
    }


def evaluate(path: Path = PATH) -> dict[str, Any]:
    rows = load(path)
    vader = score_with(rows, lambda r: sentiment.analyze_sentiment(
        sentiment._relevant(r["text"], r["symbol"], r["n_sym"])[0]).compound)
    app = score_with(rows, lambda r: sentiment.sentiment_for_symbol(r["text"], r["symbol"], r["n_sym"]).compound)
    return {"total": len(rows), "vader": vader, "app": app, "app_method": sentiment.backend_name()}
