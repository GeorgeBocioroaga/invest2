"""TKR-03: how often an extracted ticker really names that security, on the hand-labelled set in
eval/ticker_precision.jsonl (200 mentions the app accepted, sampled by kind: cashtag, plain, shout, exchange).

`python -m app.cli ticker-precision` re-runs the current extraction rules on each saved passage:
- precision = the labelled-true mentions among those still extracted (target ≥ 90%), per kind and weighted by how
  common each kind was in the data (plain capitals are ~90% of the mentions);
- kept = the labelled-true mentions still extracted: a rule change must not lose real tickers.
Only the extraction rules are measured (no network): the validation against the exchange listings comes after them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from app.core.config import BASE_DIR
from app.services.ticker_extractor import extract_tickers

PATH = BASE_DIR / "eval" / "ticker_precision.jsonl"
TARGET = 0.90
KINDS = ("plain", "cashtag", "shout", "exchange")


def load(path: Path = PATH) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    header: dict[str, Any] = {}
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if "_about" in item:
            header = item
        else:
            rows.append(item)
    return header, rows


def _ratio(a: int, b: int) -> float | None:
    return a / b if b else None


def _weighted(per_kind: dict[str, dict[str, Any]], key: str, population: dict[str, int]) -> float | None:
    parts = [(population.get(k, 0), v[key]) for k, v in per_kind.items() if v[key] is not None]
    total = sum(w for w, _ in parts)
    return sum(w * p for w, p in parts) / total if total else None


def evaluate(rows: list[dict[str, Any]], population: dict[str, int] | None = None,
             exclusions: Iterable[str] = ()) -> dict[str, Any]:
    exclusions = list(exclusions)
    per_kind: dict[str, dict[str, Any]] = {}
    rejected_false, lost_true = [], []
    for kind in KINDS:
        items = [r for r in rows if r["kind"] == kind]
        if not items:
            continue
        extracted = true_kept = 0
        for r in items:
            found = any(m.symbol == r["symbol"] for m in extract_tickers(r["text"], exclusions))
            extracted += found
            true_kept += found and r["label"]
            if r["label"] and not found:
                lost_true.append(r)
            if not r["label"] and not found:
                rejected_false.append(r)
        true_total = sum(1 for r in items if r["label"])
        per_kind[kind] = {
            "n": len(items), "true": true_total,
            "before": _ratio(true_total, len(items)),  # the app's mentions as labelled
            "now": _ratio(true_kept, extracted),  # with the current rules
            "extracted": extracted, "kept": _ratio(true_kept, true_total),
        }
    population = population or {k: v["n"] for k, v in per_kind.items()}
    return {
        "per_kind": per_kind,
        "before": _weighted(per_kind, "before", population),
        "now": _weighted(per_kind, "now", population),
        "kept": _ratio(sum(v["true"] - sum(1 for r in lost_true if r["kind"] == k) for k, v in per_kind.items()),
                       sum(v["true"] for v in per_kind.values())),
        "rejected_false": rejected_false,
        "lost_true": lost_true,
        "target": TARGET,
    }


def report(exclusions: Iterable[str] = (), path: Path = PATH) -> dict[str, Any]:
    header, rows = load(path)
    return evaluate(rows, header.get("_population"), exclusions)
