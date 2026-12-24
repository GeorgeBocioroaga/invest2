from __future__ import annotations

from typing import Any

from app.services.factor_score import FactorScore, number, same_currency
from app.services.factor_score import scale as _scale

"""
Forward-looking score 0-100.
Filozofie: cumperi rezultatele VIITOARE, nu trecutul.

Componente:
  1. Analyst upside   35% — cât cred analiștii că va crește prețul
  2. EPS growth       25% — creșterea EPS viitoare: consensul pe anul următor față de anul curent; altfel EPS
                            forward / trailing; altfel ultimul trimestru raportat față de cel de acum un an
  3. Revenue growth   15% — creștere venituri YoY
  4. Analyst consensus 15% — recomandare medie (1=Strong Buy, 5=Sell)
  5. PEG ratio        10% — creștere la preț rezonabil

Dacă un câmp lipsește, componenta e sărită și weights-urile se renormalizează.

NOU (2026-06): `weight_coverage` — suma ponderilor componentelor disponibile (0..1).
Exemplu: doar PEG disponibil → coverage = 0.10. Toate 5 → coverage = 1.0.
Ranking-ul folosește coverage pentru a scala încrederea în Future Score în loc
să trateze identic un scor calculat din 5 componente și unul calculat din 1.

NOU (WP-08): estimările foarte împrăștiate (max − min > 50% din medie) scad scorul cu până la 10 puncte; sub 3
analiști, coverage scade (×0,60 cu unul, ×0,80 cu doi).
"""

# Ponderile nominale ale componentelor (suma = 1.0)
W_UPSIDE = 0.35
W_EPS_GROWTH = 0.25
W_REV_GROWTH = 0.15
W_CONSENSUS = 0.15
W_PEG = 0.10
FULL_WEIGHT = W_UPSIDE + W_EPS_GROWTH + W_REV_GROWTH + W_CONSENSUS + W_PEG  # 1.0

MIN_EPS = 0.05  # below this a growth rate from the EPS means nothing
MIN_EPS_FOR_DISPERSION = 0.10
DISPERSION_FREE = 0.50  # (high − low) / |mean| that costs nothing
DISPERSION_SLOPE = 10.0  # points per 100% beyond it
MAX_DISPERSION_PENALTY = 10.0
THIN_COVERAGE = {1: 0.60, 2: 0.80}  # opinions → what the coverage is multiplied by; 3 or more: 1.0

FutureScore = FactorScore


def _rec_label(mean: float) -> str:
    if mean <= 1.5: return "Strong Buy"
    if mean <= 2.5: return "Buy"
    if mean <= 3.5: return "Hold"
    if mean <= 4.5: return "Underperform"
    return "Sell"


def _eps_growth(metrics: dict[str, Any]) -> tuple[float, str] | None:
    """(growth as a fraction, what it compares). Yahoo's `earningsGrowth` is the last reported quarter against the
    same one a year ago, not a forecast: used only without forward figures."""
    estimates = metrics.get("estimates") or {}
    this_year = number((estimates.get("0y") or {}).get("avg"))
    next_year = number((estimates.get("+1y") or {}).get("avg"))
    if this_year is not None and next_year is not None and this_year > MIN_EPS:
        return next_year / this_year - 1.0, "consensus_1y"
    extra = metrics.get("extra") or {}
    forward = number(metrics.get("forward_eps"))
    trailing = number(metrics.get("trailing_eps"))
    trailing = trailing if trailing is not None else number(extra.get("trailing_eps"))
    # a foreign issuer's two EPS can come in different currencies
    if forward is not None and trailing is not None and trailing > MIN_EPS and same_currency(extra):
        return forward / trailing - 1.0, "forward_vs_trailing"
    reported = number(metrics.get("earnings_growth"))
    return (reported, "trailing_yoy") if reported is not None else None


def _dispersion(metrics: dict[str, Any]) -> dict[str, Any] | None:
    """How far apart the analysts' EPS estimates are, and the points it costs; None without the data."""
    estimates = metrics.get("estimates") or {}
    for period in ("+1y", "0y"):
        row = estimates.get(period) or {}
        high, low, mean = (number(row.get(key)) for key in ("high", "low", "avg"))
        if high is None or low is None or mean is None or abs(mean) <= MIN_EPS_FOR_DISPERSION:
            continue
        value = (high - low) / abs(mean)
        penalty = min(MAX_DISPERSION_PENALTY, max(0.0, (value - DISPERSION_FREE) * DISPERSION_SLOPE))
        return {"period": period, "value": round(value, 3), "penalty": round(penalty, 2)}
    return None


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
    growth = _eps_growth(metrics)
    if growth is not None:
        eg_pct = growth[0] * 100.0
        eg_score = _scale(eg_pct, -30.0, 50.0)
        parts.append((eg_score, W_EPS_GROWTH))
        expl["earnings_growth"] = {"value_pct": round(eg_pct, 1), "basis": growth[1], "score": round(eg_score, 1),
                                   "weight": "25%"}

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
    dispersion = _dispersion(metrics)
    if dispersion is not None:
        expl["dispersion"] = dispersion
        score = max(0.0, score - dispersion["penalty"])
    analysts = number(metrics.get("analyst_count"))
    if analysts is not None and analysts < 3:
        coverage *= THIN_COVERAGE[max(1, int(analysts))]
        expl["thin_analyst_coverage"] = True
    expl["data_coverage_pct"] = round(coverage * 100.0, 1)
    expl["note"] = "Score reflects FUTURE potential: analyst price targets, earnings/revenue growth, analyst consensus."

    return FutureScore(score=round(score, 2), explanation=expl,
                       components_used=len(parts), weight_coverage=round(coverage, 3))
