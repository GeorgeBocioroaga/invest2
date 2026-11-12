from __future__ import annotations

from dataclasses import dataclass
from typing import Any

"""
Forward-looking score 0-100.
Filozofie: cumperi rezultatele VIITOARE, nu trecutul.

Componente:
  1. Analyst upside   35% — cât cred analiștii că va crește prețul
  2. EPS growth       25% — rata de creștere EPS așteptată
  3. Revenue growth   15% — creștere venituri YoY
  4. Analyst consensus 15% — recomandare medie (1=Strong Buy, 5=Sell)
  5. PEG ratio        10% — creștere la preț rezonabil

Dacă un câmp lipsește, componenta e sărită și weights-urile se renormalizează.

NOU (2026-06): `weight_coverage` — suma ponderilor componentelor disponibile (0..1).
Exemplu: doar PEG disponibil → coverage = 0.10. Toate 5 → coverage = 1.0.
Ranking-ul folosește coverage pentru a scala încrederea în Future Score în loc
să trateze identic un scor calculat din 5 componente și unul calculat din 1.
"""

# Ponderile nominale ale componentelor (suma = 1.0)
W_UPSIDE = 0.35
W_EPS_GROWTH = 0.25
W_REV_GROWTH = 0.15
W_CONSENSUS = 0.15
W_PEG = 0.10
FULL_WEIGHT = W_UPSIDE + W_EPS_GROWTH + W_REV_GROWTH + W_CONSENSUS + W_PEG  # 1.0


@dataclass(frozen=True)
class FutureScore:
    score: float
    explanation: dict[str, Any]
    components_used: int
    weight_coverage: float = 1.0  # 0..1 — câtă pondere nominală e acoperită de date reale


def _scale(value: float, low: float, high: float) -> float:
    if value <= low:
        return 0.0
    if value >= high:
        return 100.0
    return (value - low) / (high - low) * 100.0


def _rec_label(mean: float) -> str:
    if mean <= 1.5: return "Strong Buy"
    if mean <= 2.5: return "Buy"
    if mean <= 3.5: return "Hold"
    if mean <= 4.5: return "Underperform"
    return "Sell"


def compute_future_score(metrics: dict[str, Any]) -> FutureScore:
    parts: list[tuple[float, float]] = []  # (score, weight)
    expl: dict[str, Any] = {}

    # 1. Analyst upside: target_mean_price / current_price - 1
    current_price = metrics.get("current_price")
    target_mean = metrics.get("target_mean_price")
    if current_price and target_mean and float(current_price) > 0:
        upside_pct = (float(target_mean) / float(current_price) - 1.0) * 100.0
        upside_score = _scale(upside_pct, -20.0, 40.0)
        parts.append((upside_score, W_UPSIDE))
        expl["analyst_upside"] = {"upside_pct": round(upside_pct, 1), "score": round(upside_score, 1), "weight": "35%"}

    # 2. EPS growth
    eg = metrics.get("earnings_growth")
    if eg is not None:
        eg_pct = float(eg) * 100.0
        eg_score = _scale(eg_pct, -30.0, 50.0)
        parts.append((eg_score, W_EPS_GROWTH))
        expl["earnings_growth"] = {"value_pct": round(eg_pct, 1), "score": round(eg_score, 1), "weight": "25%"}

    # 3. Revenue growth
    rg = metrics.get("revenue_growth_yoy")
    if rg is not None:
        rg_pct = float(rg) * 100.0
        rg_score = _scale(rg_pct, -15.0, 35.0)
        parts.append((rg_score, W_REV_GROWTH))
        expl["revenue_growth"] = {"value_pct": round(rg_pct, 1), "score": round(rg_score, 1), "weight": "15%"}

    # 4. Analyst consensus
    rec = metrics.get("recommendation_mean")
    if rec is not None:
        rec_score = max(0.0, min(100.0, (5.0 - float(rec)) / 4.0 * 100.0))
        parts.append((rec_score, W_CONSENSUS))
        expl["analyst_consensus"] = {
            "recommendation_mean": round(float(rec), 2),
            "label": _rec_label(float(rec)),
            "score": round(rec_score, 1),
            "weight": "15%",
            "analyst_count": metrics.get("analyst_count"),
        }

    # 5. PEG ratio
    peg = metrics.get("peg")
    if peg is not None and float(peg) > 0:
        peg_f = float(peg)
        if peg_f < 0.5:    peg_score = 100.0
        elif peg_f < 1.0:  peg_score = 70.0 + (1.0 - peg_f) / 0.5 * 30.0
        elif peg_f < 2.0:  peg_score = 70.0 - (peg_f - 1.0) * 30.0
        elif peg_f < 3.0:  peg_score = 40.0 - (peg_f - 2.0) * 30.0
        else:               peg_score = 10.0
        parts.append((peg_score, W_PEG))
        expl["peg"] = {"value": round(peg_f, 2), "score": round(peg_score, 1), "weight": "10%"}

    if not parts:
        expl["data_coverage_pct"] = 0.0
        return FutureScore(score=0.0, explanation=expl, components_used=0, weight_coverage=0.0)

    total_weight = sum(w for _, w in parts)
    coverage = max(0.0, min(1.0, total_weight / FULL_WEIGHT))
    score = sum(s * w for s, w in parts) / total_weight
    expl["data_coverage_pct"] = round(coverage * 100.0, 1)
    expl["note"] = "Score reflects FUTURE potential: analyst price targets, earnings/revenue growth, analyst consensus."

    return FutureScore(score=round(score, 2), explanation=expl,
                       components_used=len(parts), weight_coverage=round(coverage, 3))
