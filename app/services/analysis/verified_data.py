"""The VERIFIED DATA block of the report prompt: yfinance + SEC only, nothing from Gemini.

Valuation and price, profitability and financial health, analyst targets, 8 quarters of history, consensus estimates
and revisions, peers and their median (the comparison is computed here, not by the model), balance-sheet scores,
insiders (SEC Form 4) and holders (13F). Built with the canonical English keys (v3, WP-04): what is saved is what the
prompt shows. The Romanian names of v1 analyses are read by schema.english_verified_keys().
"""

from __future__ import annotations

from typing import Any

from app.services.analysis.market_data import PEER_FIELDS, peer_medians
from app.services.analysis.quarters import FiscalQuarter
from app.services.analysis.schema import LEGACY_VERIFIED_KEYS as VERIFIED_KEYS  # noqa: F401 - older imports
from app.services.analysis.schema import english_verified_keys as english_keys  # noqa: F401 - older imports


def _period_labels(first_future: FiscalQuarter) -> dict[str, str]:
    return {
        "0q": first_future.label,
        "+1q": first_future.shift(1).label,
        "0y": f"FY{first_future.fiscal_year % 100:02d}",
        "+1y": f"FY{(first_future.fiscal_year + 1) % 100:02d}",
    }


def _round(value: Any, digits: int = 4) -> Any:
    return round(value, digits) if isinstance(value, float) else value


VALUATION_KEYS = ("price_usd", "market_cap_usd", "enterprise_value_usd", "high_52w_usd", "low_52w_usd",
                  "change_52w_pct", "sp500_change_52w_pct", "pe_trailing", "pe_forward", "peg", "ev_ebitda",
                  "eps_trailing_usd", "eps_forward_12m_usd", "eps_growth_forward_vs_trailing_pct", "beta",
                  "dividend_yield_pct")
PROFITABILITY_KEYS = ("gross_margin_ttm_pct", "operating_margin_ttm_pct", "net_margin_ttm_pct", "roe_pct",
                      "revenue_growth_yoy_pct", "earnings_growth_yoy_pct", "revenue_ttm_usd", "ebitda_ttm_usd",
                      "operating_cashflow_ttm_usd", "free_cashflow_ttm_usd", "total_debt_usd", "cash_usd",
                      "net_debt_to_ebitda", "debt_to_equity_pct", "current_ratio")
TARGET_KEYS = ("target_low_usd", "target_median_usd", "target_mean_usd", "target_high_usd", "analyst_count",
               "mean_recommendation_1_5")


def build_verified_data(symbol: str, market: dict[str, Any], indicators: dict[str, Any],
                        peers: list[dict[str, Any]]) -> dict[str, Any]:
    """Section 1 of the prompt: only yfinance and SEC data (nothing from Gemini), with English keys."""
    profile = market["profile"]
    ratios = market.get("ratios") or {}
    charts = indicators["charts"]
    first_future = FiscalQuarter.from_key(next(p["key"] for p in charts["eps"]["points"] if p["future"]))
    labels = _period_labels(first_future)

    history = []
    by_q = {name: {p["q"]: p for p in charts[name]["points"]} for name in ("eps", "revenue", "ocf", "gross_margin")}
    for p in charts["eps"]["points"]:
        if p["future"]:
            continue
        q = p["q"]
        eps_consensus = p["estimate"] if p.get("estimate_source") == "consens" else None
        history.append({
            "quarter": q,
            "eps_actual_usd": p["actual"],
            "eps_consensus_usd": eps_consensus,
            "eps_surprise_pct": _round(p["surprise_pct"], 2) if eps_consensus is not None else None,
            "revenue_usd": by_q["revenue"][q]["actual"],
            "operating_cashflow_usd": by_q["ocf"][q]["actual"],
            "gross_margin_gaap_pct": _round(by_q["gross_margin"][q]["actual"], 2),
        })

    def _estimates(table: dict[str, dict]) -> dict[str, Any]:
        return {
            labels[period]: {"mean": _round(row.get("avg")), "low": _round(row.get("low")),
                             "high": _round(row.get("high")), "analysts": row.get("analysts"),
                             "year_ago": _round(row.get("year_ago"))}
            for period, row in table.items() if period in labels
        }

    revisions = {}
    for period, row in (market.get("eps_trend") or {}).items():
        if period not in labels:
            continue
        rev = (market.get("eps_revisions") or {}).get(period) or {}
        revisions[labels[period]] = {
            "current": _round(row.get("current")),
            "days_ago_7": _round(row.get("7daysAgo")),
            "days_ago_30": _round(row.get("30daysAgo")),
            "days_ago_90": _round(row.get("90daysAgo")),
            "up_revisions_30d": rev.get("upLast30days"),
            "down_revisions_30d": rev.get("downLast30days"),
        }

    medians = peer_medians(peers) if peers else None
    return {
        "company": {"symbol": symbol, "name": profile.get("name"), "sector": profile.get("sector"),
                    "industry": profile.get("industry"), "currency": profile.get("currency")},
        "valuation_and_price": {k: _round(ratios.get(k)) for k in VALUATION_KEYS},
        "profitability_and_health": {k: _round(ratios.get(k)) for k in PROFITABILITY_KEYS},
        "analyst_targets": {k: _round(ratios.get(k)) for k in TARGET_KEYS},
        "quarterly_history": history,
        "consensus_estimates": {"eps_usd": _estimates(market.get("eps_estimates") or {}),
                                "revenue_usd": _estimates(market.get("revenue_estimates") or {})},
        "eps_estimate_revisions": revisions,
        "valuation_benchmarks": {
            "pe_forward_5y_avg": None,
            "peers": peers,
            "peer_median": medians,
            "vs_peer_median": peer_comparison(ratios, medians) if peers else None,
        },
        "financial_health": health_summary(market.get("financial_health") or {}),
        "analyst_price_targets": targets_summary(market.get("analysts") or {}),
        "insiders": insiders_summary(market.get("insiders") or {}),
        "holders": holders_summary(market.get("holders") or {}),
        "recommendation_trend": [
            {"period": r["label"], "strong_buy": r["strongBuy"], "buy": r["buy"], "hold": r["hold"],
             "sell": r["sell"], "strong_sell": r["strongSell"]}
            for r in (market.get("analysts") or {}).get("recommendation_trend", [])
        ],
        "estimated_growth_vs_sp500": {
            labels.get(period, period): {"company_pct": _round(_pct100(row.get("stockTrend")), 2),
                                         "sp500_pct": _round(_pct100(row.get("indexTrend")), 2)}
            for period, row in (market.get("growth_estimates") or {}).items()
        },
    }


def _pct100(value: Any) -> float | None:
    return value * 100 if isinstance(value, (int, float)) else None


HEALTH_KEYS = ("current_ratio", "quick_ratio", "debt_to_equity", "net_debt_to_ebitda", "interest_coverage",
               "equity_ratio_pct", "goodwill_pct_assets", "roe_pct", "roic_pct", "gross_margin_pct",
               "operating_margin_pct", "fcf_margin_pct", "fcf_conversion_pct", "accruals_pct", "ccc",
               "sbc_pct_revenue", "shares_change_pct", "revenue_growth_pct")


def health_summary(health: dict[str, Any]) -> dict[str, Any] | None:
    """Bilanțul pe ultimele două exerciții + scorurile, pentru Secțiunea 1 a raportului."""
    if not health.get("available") or not health.get("periods"):
        return None
    periods = health["periods"]
    scores = health.get("scores") or {}
    p, a, b = scores.get("piotroski") or {}, scores.get("altman") or {}, scores.get("beneish") or {}
    return {
        "fiscal_year": periods[-1]["label"],
        "fiscal_year_end": periods[-1]["end"],
        "ratios_last_year": {k: periods[-1]["ratios"].get(k) for k in HEALTH_KEYS},
        "ratios_prior_year": {k: periods[-2]["ratios"].get(k) for k in HEALTH_KEYS} if len(periods) > 1 else None,
        "piotroski_f_score": p.get("score"),
        "piotroski_criteria_evaluated": p.get("evaluated"),
        "piotroski_criteria_failed": [c["name"] for c in p.get("criteria", []) if c.get("ok") is False],
        "altman_z_original": a.get("z"),
        "altman_z_zone": a.get("zone"),
        "altman_z2_non_manufacturing": a.get("z2"),
        "altman_z2_zone": a.get("zone2"),
        "beneish_m_score": b.get("m"),
        "beneish_manipulation_flag": b.get("flag"),
        "balance_sheet_last_quarter": (health.get("quarters") or [None])[-1],
        # up to 4 fiscal years, oldest first: the 3-year CAGRs of the facts (WP-05)
        "annual": [_annual(period) for period in periods[-4:]],
    }


def _annual(period: dict[str, Any]) -> dict[str, Any]:
    ratios = period.get("ratios") or {}
    revenue = ratios.get("revenue")

    def share(pct_key: str) -> float | None:
        pct = ratios.get(pct_key)
        return round(revenue * pct / 100) if isinstance(revenue, (int, float)) and isinstance(pct, (int, float)) else None

    return {"fiscal_year": period.get("label"), "revenue_usd": revenue,
            "operating_income_usd": share("operating_margin_pct"), "free_cashflow_usd": share("fcf_margin_pct")}


def targets_summary(analysts: dict[str, Any]) -> dict[str, Any] | None:
    """Consensul și ultimele acțiuni ale analiștilor (cu data și firma), pentru Secțiunea 1."""
    if not analysts:
        return None
    consensus = analysts.get("consensus") or {}
    summary = analysts.get("summary") or {}
    counts = summary.get("counts") or {}
    return {
        "consensus": {"low_usd": consensus.get("low"), "mean_usd": consensus.get("mean"),
                      "median_usd": consensus.get("median"), "high_usd": consensus.get("high"),
                      "analyst_count": consensus.get("analysts")},
        "last_90_days": {"target_raises": counts.get("raises"), "target_cuts": counts.get("lowers"),
                         "upgrades": counts.get("upgrades"), "downgrades": counts.get("downgrades"),
                         "initiations": counts.get("initiations")},
        "mean_latest_target_per_firm_90d_usd": (summary.get("latest_per_firm_90d") or {}).get("mean"),
        "mean_latest_target_per_firm_12m_usd": (summary.get("latest_per_firm_12m") or {}).get("mean"),
        "latest_actions": [
            {"date": a["day"], "firm": a["firm"], "action": a["action_label"], "prior_rating": a["from_grade"],
             "new_rating": a["to_grade"], "prior_target_usd": a["prior_target"], "new_target_usd": a["target"],
             "target_change_pct": a["target_change_pct"]}
            for a in (analysts.get("actions") or [])[:12]
        ],
    }


def insiders_summary(insiders: dict[str, Any]) -> dict[str, Any] | None:
    """Tranzacțiile insiderilor pe 90 de zile și 12 luni + ultimele tranzacții pe piață, pentru Secțiunea 1."""
    summary = insiders.get("summary")
    if not summary:
        return None

    def window(w: dict[str, Any]) -> dict[str, Any]:
        return {
            "open_market_buys": w["buys"], "buyers": w["buyers"], "buy_value_usd": w["buy_value"],
            "open_market_sells": w["sells"], "sellers": w["sellers"], "sell_value_usd": w["sell_value"],
            "sells_under_10b5_1_plan_pct_of_value": w["planned_sell_pct"],
            "discretionary_sell_value_usd": w["discretionary_sell_value"],
        }

    def transaction(r: dict[str, Any]) -> dict[str, Any]:
        return {"date": r["date"], "insider": r["insider"], "role": r["role"], "type": r["kind_label"],
                "shares": r["shares"], "avg_price_usd": _round(r["price"], 2), "value_usd": r["value"],
                "plan_10b5_1": r["planned"], "pct_of_holding": r["pct_of_holding"]}

    cluster = summary.get("cluster")
    market = [r for r in insiders.get("transactions") or [] if r["kind"] in ("buy", "sell")]
    return {
        "source": insiders.get("source"),
        "last_90_days": window(summary["recent"]),
        "last_12_months": window(summary["year"]),
        "cluster_buy": {"from": cluster["start"], "to": cluster["end"], "insiders": len(cluster["insiders"]),
                        "value_usd": cluster["value"]} if cluster else None,
        "last_open_market_buy": transaction(summary["last_buy"]) if summary.get("last_buy") else None,
        "latest_open_market_trades": [transaction(r) for r in market[:8]],
    }


def holders_summary(holders: dict[str, Any]) -> dict[str, Any] | None:
    """Structura acționariatului și direcția marilor deținători (13F), pentru Secțiunea 1."""
    if not holders:
        return None
    breakdown = holders.get("breakdown") or {}
    top = holders.get("institutions_summary") or {}
    return {
        "insiders_pct": breakdown.get("insiders_pct"),
        "institutions_pct": breakdown.get("institutions_pct"),
        "institutions_pct_of_float": breakdown.get("institutions_float_pct"),
        "institution_count": breakdown.get("institutions_count"),
        "top10_institutions_pct_held": top.get("top_pct"),
        "top10_increased": top.get("increased"),
        "top10_decreased": top.get("decreased"),
        "top10_net_share_change_pct": top.get("net_change_pct"),
        "report_dates": top.get("report_dates"),
        "largest_holders": [
            {"name": r["holder"], "pct_held": r["pct_held"], "change_pct": r["pct_change"],
             "report_date": r["date_reported"]}
            for r in (holders.get("institutions") or [])[:5]
        ],
    }


# Multiplii de evaluare: peste mediană = mai scump. La creștere și marje: peste mediană = mai bine.
_MULTIPLES = ("pe_forward", "pe_trailing", "peg", "ev_ebitda")


def peer_comparison(ratios: dict[str, Any], medians: dict[str, Any] | None) -> dict[str, Any] | None:
    """The company vs. the peer median, computed here, not by the model (a model once wrote "P/E 17.8 below 10.3")."""
    rows: dict[str, Any] = {}
    for field in PEER_FIELDS:
        value, median = ratios.get(field), (medians or {}).get(field)
        if field == "market_cap_usd" or not isinstance(value, (int, float)) or not isinstance(median, (int, float)):
            continue
        if field in _MULTIPLES and (value <= 0 or median <= 0):  # multiplu negativ = pierderi, comparația n-are sens
            continue
        if value == median:
            position, meaning = "equal to median", "in line with peers"
        elif field in _MULTIPLES:
            position = "above median" if value > median else "below median"
            meaning = "more expensive than peers" if value > median else "cheaper than peers"
        else:
            position = "above median" if value > median else "below median"
            meaning = "better than peers" if value > median else "weaker than peers"
        rows[field] = {"company": _round(value, 2), "median": _round(median, 2),
                       "difference_pct": round((value / median - 1) * 100, 1) if median > 0 else None,
                       "position": position, "meaning": meaning}
    return rows or None
