from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def _score_range(value: float | None, low_good: float, high_bad: float) -> float | None:
    if value is None:
        return None
    if value <= low_good:
        return 1.0
    if value >= high_bad:
        return 0.0
    return 1.0 - ((value - low_good) / (high_bad - low_good))


def _score_high_better(value: float | None, low_bad: float, high_good: float) -> float | None:
    if value is None:
        return None
    if value <= low_bad:
        return 0.0
    if value >= high_good:
        return 1.0
    return (value - low_bad) / (high_good - low_bad)


@dataclass(frozen=True)
class FundamentalScore:
    score: float
    explanation: dict[str, Any]


def compute_fundamental_score(metrics: dict[str, Any]) -> FundamentalScore:
    parts: list[float] = []
    explanation: dict[str, Any] = {"inputs": metrics, "components": {}}

    pe_score = _score_range(metrics.get("pe"), low_good=10, high_bad=40)
    if pe_score is not None:
        parts.append(pe_score)
        explanation["components"]["pe"] = pe_score

    ps_score = _score_range(metrics.get("ps"), low_good=2, high_bad=10)
    if ps_score is not None:
        parts.append(ps_score)
        explanation["components"]["ps"] = ps_score

    ev_score = _score_range(metrics.get("ev_ebitda"), low_good=8, high_bad=30)
    if ev_score is not None:
        parts.append(ev_score)
        explanation["components"]["ev_ebitda"] = ev_score

    gm_score = _score_high_better(metrics.get("gross_margin"), low_bad=0.2, high_good=0.6)
    if gm_score is not None:
        parts.append(gm_score)
        explanation["components"]["gross_margin"] = gm_score

    op_score = _score_high_better(metrics.get("operating_margin"), low_bad=0.05, high_good=0.3)
    if op_score is not None:
        parts.append(op_score)
        explanation["components"]["operating_margin"] = op_score

    net_score = _score_high_better(metrics.get("net_margin"), low_bad=0.05, high_good=0.25)
    if net_score is not None:
        parts.append(net_score)
        explanation["components"]["net_margin"] = net_score

    growth_score = _score_high_better(metrics.get("revenue_growth_yoy"), low_bad=-0.1, high_good=0.3)
    if growth_score is not None:
        parts.append(growth_score)
        explanation["components"]["revenue_growth_yoy"] = growth_score

    debt_score = _score_range(metrics.get("debt_to_equity"), low_good=0.2, high_bad=2.0)
    if debt_score is not None:
        parts.append(debt_score)
        explanation["components"]["debt_to_equity"] = debt_score

    roe_score = _score_high_better(metrics.get("roe"), low_bad=0.05, high_good=0.25)
    if roe_score is not None:
        parts.append(roe_score)
        explanation["components"]["roe"] = roe_score

    roa_score = _score_high_better(metrics.get("roa"), low_bad=0.02, high_good=0.12)
    if roa_score is not None:
        parts.append(roa_score)
        explanation["components"]["roa"] = roa_score

    peg_score = _score_range(metrics.get("peg"), low_good=0.8, high_bad=3.0)
    if peg_score is not None:
        parts.append(peg_score)
        explanation["components"]["peg"] = peg_score

    if parts:
        base_score = sum(parts) / len(parts)
    else:
        base_score = 0.5
        explanation["components"]["default"] = base_score

    score = round(base_score * 100, 2)
    explanation["final"] = score

    return FundamentalScore(score=score, explanation=explanation)
