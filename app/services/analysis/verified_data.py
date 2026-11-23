"""The VERIFIED DATA block of the report prompt: yfinance + SEC only, nothing from Gemini.

Valuation and price, profitability and financial health, analyst targets, 8 quarters of history, consensus estimates
and revisions, peers and their median (the comparison is computed here, not by the model), balance-sheet scores,
insiders (SEC Form 4) and holders (13F). english_keys() renames the internal keys for the prompt.
"""

from __future__ import annotations

from typing import Any

from app.services.analysis.market_data import PEER_FIELDS, peer_medians
from app.services.analysis.quarters import FiscalQuarter

def _period_labels(first_future: FiscalQuarter) -> dict[str, str]:
    return {
        "0q": first_future.label,
        "+1q": first_future.shift(1).label,
        "0y": f"FY{first_future.fiscal_year % 100:02d}",
        "+1y": f"FY{(first_future.fiscal_year + 1) % 100:02d}",
    }


def _round(value: Any, digits: int = 4) -> Any:
    return round(value, digits) if isinstance(value, float) else value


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
            "trimestru": q,
            "eps_realizat_usd": p["actual"],
            "eps_consens_usd": eps_consensus,
            "surpriza_eps_pct": _round(p["surprise_pct"], 2) if eps_consensus is not None else None,
            "venituri_usd": by_q["revenue"][q]["actual"],
            "cashflow_operational_usd": by_q["ocf"][q]["actual"],
            "marja_bruta_gaap_pct": _round(by_q["gross_margin"][q]["actual"], 2),
        })

    def _estimates(table: dict[str, dict]) -> dict[str, Any]:
        return {
            labels[period]: {"medie": _round(row.get("avg")), "minim": _round(row.get("low")),
                             "maxim": _round(row.get("high")), "analisti": row.get("analysts"),
                             "an_anterior": _round(row.get("year_ago"))}
            for period, row in table.items() if period in labels
        }

    revisions = {}
    for period, row in (market.get("eps_trend") or {}).items():
        if period not in labels:
            continue
        rev = (market.get("eps_revisions") or {}).get(period) or {}
        revisions[labels[period]] = {
            "acum": _round(row.get("current")),
            "acum_7_zile": _round(row.get("7daysAgo")),
            "acum_30_zile": _round(row.get("30daysAgo")),
            "acum_90_zile": _round(row.get("90daysAgo")),
            "revizii_in_sus_30_zile": rev.get("upLast30days"),
            "revizii_in_jos_30_zile": rev.get("downLast30days"),
        }

    valuation_keys = ("pret_usd", "capitalizare_usd", "valoare_intreprindere_usd", "maxim_52_sapt_usd",
                      "minim_52_sapt_usd", "variatie_52_sapt_pct", "variatie_52_sapt_sp500_pct", "pe_trailing",
                      "pe_forward", "peg", "ev_ebitda", "eps_trailing_usd", "eps_forward_12l_usd",
                      "crestere_eps_forward_vs_trailing_pct", "beta", "randament_dividend_pct")
    health_keys = ("marja_bruta_ttm_pct", "marja_operationala_ttm_pct", "marja_neta_ttm_pct", "roe_pct",
                   "crestere_venituri_yoy_pct", "crestere_profit_yoy_pct", "venituri_ttm_usd", "ebitda_ttm_usd",
                   "cashflow_operational_ttm_usd", "free_cashflow_ttm_usd", "datorie_totala_usd", "numerar_usd",
                   "datorie_neta_pe_ebitda", "debt_to_equity_pct", "current_ratio")
    target_keys = ("tinta_analisti_minima_usd", "tinta_analisti_mediana_usd", "tinta_analisti_medie_usd",
                   "tinta_analisti_maxima_usd", "numar_analisti", "recomandare_medie_1_5")

    return english_keys({
        "companie": {"simbol": symbol, "nume": profile.get("name"), "sector": profile.get("sector"),
                     "industrie": profile.get("industry"), "moneda": profile.get("currency")},
        "evaluare_si_pret": {k: _round(ratios.get(k)) for k in valuation_keys},
        "profitabilitate_si_sanatate": {k: _round(ratios.get(k)) for k in health_keys},
        "tinte_analisti": {k: _round(ratios.get(k)) for k in target_keys},
        "istoric_trimestrial": history,
        "estimari_consens": {"eps_usd": _estimates(market.get("eps_estimates") or {}),
                             "venituri_usd": _estimates(market.get("revenue_estimates") or {})},
        "revizii_estimari_eps": revisions,
        "repere_evaluare": {
            "pe_forward_mediu_5_ani_companie": None,
            "competitori": peers,
            "mediana_competitori": peer_medians(peers) if peers else None,
            "comparatie_cu_mediana": peer_comparison(ratios, peer_medians(peers)) if peers else None,
        },
        "sanatate_financiara": health_summary(market.get("financial_health") or {}),
        "tinte_pret_analisti": targets_summary(market.get("analysts") or {}),
        "insideri": insiders_summary(market.get("insiders") or {}),
        "detinatori": holders_summary(market.get("holders") or {}),
        "tendinta_recomandari": [
            {"perioada": r["label"], "strong_buy": r["strongBuy"], "buy": r["buy"], "hold": r["hold"],
             "sell": r["sell"], "strong_sell": r["strongSell"]}
            for r in (market.get("analysts") or {}).get("recommendation_trend", [])
        ],
        "crestere_estimata_vs_sp500": {
            labels.get(period, period): {"companie_pct": _round(_pct100(row.get("stockTrend")), 2),
                                         "sp500_pct": _round(_pct100(row.get("indexTrend")), 2)}
            for period, row in (market.get("growth_estimates") or {}).items()
        },
    })


# Keys of the verified-data block: built with the app's internal (Romanian) names, sent with English names
VERIFIED_KEYS = {
    "companie": "company", "simbol": "symbol", "nume": "name", "industrie": "industry", "moneda": "currency",
    "evaluare_si_pret": "valuation_and_price", "pret_usd": "price_usd", "capitalizare_usd": "market_cap_usd",
    "valoare_intreprindere_usd": "enterprise_value_usd", "maxim_52_sapt_usd": "high_52w_usd",
    "minim_52_sapt_usd": "low_52w_usd", "variatie_52_sapt_pct": "change_52w_pct",
    "variatie_52_sapt_sp500_pct": "sp500_change_52w_pct", "eps_forward_12l_usd": "eps_forward_12m_usd",
    "crestere_eps_forward_vs_trailing_pct": "eps_growth_forward_vs_trailing_pct",
    "randament_dividend_pct": "dividend_yield_pct",
    "profitabilitate_si_sanatate": "profitability_and_health", "marja_bruta_ttm_pct": "gross_margin_ttm_pct",
    "marja_operationala_ttm_pct": "operating_margin_ttm_pct", "marja_neta_ttm_pct": "net_margin_ttm_pct",
    "crestere_venituri_yoy_pct": "revenue_growth_yoy_pct", "crestere_profit_yoy_pct": "earnings_growth_yoy_pct",
    "venituri_ttm_usd": "revenue_ttm_usd", "cashflow_operational_ttm_usd": "operating_cashflow_ttm_usd",
    "datorie_totala_usd": "total_debt_usd", "numerar_usd": "cash_usd", "datorie_neta_pe_ebitda": "net_debt_to_ebitda",
    "tinte_analisti": "analyst_targets", "tinta_analisti_minima_usd": "target_low_usd",
    "tinta_analisti_mediana_usd": "target_median_usd", "tinta_analisti_medie_usd": "target_mean_usd",
    "tinta_analisti_maxima_usd": "target_high_usd", "numar_analisti": "analyst_count",
    "recomandare_medie_1_5": "mean_recommendation_1_5",
    "istoric_trimestrial": "quarterly_history", "trimestru": "quarter", "eps_realizat_usd": "eps_actual_usd",
    "eps_consens_usd": "eps_consensus_usd", "surpriza_eps_pct": "eps_surprise_pct", "venituri_usd": "revenue_usd",
    "cashflow_operational_usd": "operating_cashflow_usd", "marja_bruta_gaap_pct": "gross_margin_gaap_pct",
    "estimari_consens": "consensus_estimates", "medie": "mean", "minim": "low", "maxim": "high", "analisti": "analysts",
    "an_anterior": "year_ago",
    "revizii_estimari_eps": "eps_estimate_revisions", "acum": "current", "acum_7_zile": "days_ago_7",
    "acum_30_zile": "days_ago_30", "acum_90_zile": "days_ago_90", "revizii_in_sus_30_zile": "up_revisions_30d",
    "revizii_in_jos_30_zile": "down_revisions_30d",
    "repere_evaluare": "valuation_benchmarks", "pe_forward_mediu_5_ani_companie": "pe_forward_5y_avg",
    "competitori": "peers", "mediana_competitori": "peer_median", "comparatie_cu_mediana": "vs_peer_median",
    "sanatate_financiara": "financial_health", "an_fiscal": "fiscal_year", "sfarsit_an_fiscal": "fiscal_year_end",
    "indicatori_ultimul_an": "ratios_last_year", "indicatori_an_anterior": "ratios_prior_year",
    "piotroski_criterii_evaluate": "piotroski_criteria_evaluated",
    "piotroski_criterii_neindeplinite": "piotroski_criteria_failed", "altman_z_zona": "altman_z_zone",
    "altman_z2_non_productie": "altman_z2_non_manufacturing", "altman_z2_zona": "altman_z2_zone",
    "beneish_semnal_manipulare": "beneish_manipulation_flag", "bilant_ultimul_trimestru": "balance_sheet_last_quarter",
    "tinte_pret_analisti": "analyst_price_targets", "consens": "consensus", "minima_usd": "low_usd",
    "medie_usd": "mean_usd", "mediana_usd": "median_usd", "maxima_usd": "high_usd",
    "ultimele_90_zile": "last_90_days", "tinte_majorate": "target_raises", "tinte_reduse": "target_cuts",
    "upgrade": "upgrades", "downgrade": "downgrades", "initieri": "initiations",
    "media_ultimei_tinte_per_firma_90_zile_usd": "mean_latest_target_per_firm_90d_usd",
    "media_ultimei_tinte_per_firma_12_luni_usd": "mean_latest_target_per_firm_12m_usd",
    "ultimele_actiuni": "latest_actions", "data": "date", "firma": "firm", "actiune": "action",
    "rating_anterior": "prior_rating", "rating_nou": "new_rating", "tinta_anterioara_usd": "prior_target_usd",
    "tinta_noua_usd": "new_target_usd", "modificare_tinta_pct": "target_change_pct",
    "insideri": "insiders", "sursa": "source", "ultimele_12_luni": "last_12_months",
    "cumparari_pe_piata": "open_market_buys", "insideri_cumparatori": "buyers", "valoare_cumparari_usd": "buy_value_usd",
    "vanzari_pe_piata": "open_market_sells", "insideri_vanzatori": "sellers", "valoare_vanzari_usd": "sell_value_usd",
    "vanzari_prin_plan_10b5_1_pct_din_valoare": "sells_under_10b5_1_plan_pct_of_value",
    "valoare_vanzari_fara_plan_usd": "discretionary_sell_value_usd", "cumparare_in_grup": "cluster_buy",
    "de_la": "from", "pana_la": "to", "valoare_usd": "value_usd", "ultima_cumparare_pe_piata": "last_open_market_buy",
    "ultimele_tranzactii_pe_piata": "latest_open_market_trades", "functie": "role", "tip": "type",
    "actiuni": "shares", "pret_mediu_usd": "avg_price_usd", "pct_din_detinere": "pct_of_holding",
    "detinatori": "holders", "insideri_pct": "insiders_pct", "institutii_pct": "institutions_pct",
    "institutii_pct_din_float": "institutions_pct_of_float", "numar_institutii": "institution_count",
    "top10_institutii_pct_detinut": "top10_institutions_pct_held", "top10_si_au_marit_pozitia": "top10_increased",
    "top10_si_au_redus_pozitia": "top10_decreased", "top10_schimbare_neta_actiuni_pct": "top10_net_share_change_pct",
    "trimestre_raportate": "report_dates", "cei_mai_mari_detinatori": "largest_holders", "pct_detinut": "pct_held",
    "schimbare_pct": "change_pct", "data_raport": "report_date",
    "tendinta_recomandari": "recommendation_trend", "perioada": "period",
    "crestere_estimata_vs_sp500": "estimated_growth_vs_sp500", "companie_pct": "company_pct",
    "mediana": "median", "diferenta_pct": "difference_pct", "pozitie": "position", "interpretare": "meaning",
}


def english_keys(node: Any) -> Any:
    """Renames the verified-data keys to English (values untouched); unknown keys stay as they are."""
    if isinstance(node, dict):
        return {VERIFIED_KEYS.get(k, k) if isinstance(k, str) else k: english_keys(v) for k, v in node.items()}
    if isinstance(node, list):
        return [english_keys(v) for v in node]
    return node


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
        "an_fiscal": periods[-1]["label"],
        "sfarsit_an_fiscal": periods[-1]["end"],
        "indicatori_ultimul_an": {k: periods[-1]["ratios"].get(k) for k in HEALTH_KEYS},
        "indicatori_an_anterior": {k: periods[-2]["ratios"].get(k) for k in HEALTH_KEYS} if len(periods) > 1 else None,
        "piotroski_f_score": p.get("score"),
        "piotroski_criterii_evaluate": p.get("evaluated"),
        "piotroski_criterii_neindeplinite": [c["name"] for c in p.get("criteria", []) if c.get("ok") is False],
        "altman_z_original": a.get("z"),
        "altman_z_zona": a.get("zone"),
        "altman_z2_non_productie": a.get("z2"),
        "altman_z2_zona": a.get("zone2"),
        "beneish_m_score": b.get("m"),
        "beneish_semnal_manipulare": b.get("flag"),
        "bilant_ultimul_trimestru": (health.get("quarters") or [None])[-1],
    }


def targets_summary(analysts: dict[str, Any]) -> dict[str, Any] | None:
    """Consensul și ultimele acțiuni ale analiștilor (cu data și firma), pentru Secțiunea 1."""
    if not analysts:
        return None
    consensus = analysts.get("consensus") or {}
    summary = analysts.get("summary") or {}
    counts = summary.get("counts") or {}
    return {
        "consens": {"minima_usd": consensus.get("low"), "medie_usd": consensus.get("mean"),
                    "mediana_usd": consensus.get("median"), "maxima_usd": consensus.get("high"),
                    "numar_analisti": consensus.get("analysts")},
        "ultimele_90_zile": {"tinte_majorate": counts.get("raises"), "tinte_reduse": counts.get("lowers"),
                             "upgrade": counts.get("upgrades"), "downgrade": counts.get("downgrades"),
                             "initieri": counts.get("initiations")},
        "media_ultimei_tinte_per_firma_90_zile_usd": (summary.get("latest_per_firm_90d") or {}).get("mean"),
        "media_ultimei_tinte_per_firma_12_luni_usd": (summary.get("latest_per_firm_12m") or {}).get("mean"),
        "ultimele_actiuni": [
            {"data": a["day"], "firma": a["firm"], "actiune": a["action_label"], "rating_anterior": a["from_grade"],
             "rating_nou": a["to_grade"], "tinta_anterioara_usd": a["prior_target"], "tinta_noua_usd": a["target"],
             "modificare_tinta_pct": a["target_change_pct"]}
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
            "cumparari_pe_piata": w["buys"], "insideri_cumparatori": w["buyers"], "valoare_cumparari_usd": w["buy_value"],
            "vanzari_pe_piata": w["sells"], "insideri_vanzatori": w["sellers"], "valoare_vanzari_usd": w["sell_value"],
            "vanzari_prin_plan_10b5_1_pct_din_valoare": w["planned_sell_pct"],
            "valoare_vanzari_fara_plan_usd": w["discretionary_sell_value"],
        }

    def transaction(r: dict[str, Any]) -> dict[str, Any]:
        return {"data": r["date"], "insider": r["insider"], "functie": r["role"], "tip": r["kind_label"],
                "actiuni": r["shares"], "pret_mediu_usd": _round(r["price"], 2), "valoare_usd": r["value"],
                "plan_10b5_1": r["planned"], "pct_din_detinere": r["pct_of_holding"]}

    cluster = summary.get("cluster")
    market = [r for r in insiders.get("transactions") or [] if r["kind"] in ("buy", "sell")]
    return {
        "sursa": insiders.get("source"),
        "ultimele_90_zile": window(summary["recent"]),
        "ultimele_12_luni": window(summary["year"]),
        "cumparare_in_grup": {"de_la": cluster["start"], "pana_la": cluster["end"], "insideri": len(cluster["insiders"]),
                              "valoare_usd": cluster["value"]} if cluster else None,
        "ultima_cumparare_pe_piata": transaction(summary["last_buy"]) if summary.get("last_buy") else None,
        "ultimele_tranzactii_pe_piata": [transaction(r) for r in market[:8]],
    }


def holders_summary(holders: dict[str, Any]) -> dict[str, Any] | None:
    """Structura acționariatului și direcția marilor deținători (13F), pentru Secțiunea 1."""
    if not holders:
        return None
    breakdown = holders.get("breakdown") or {}
    top = holders.get("institutions_summary") or {}
    return {
        "insideri_pct": breakdown.get("insiders_pct"),
        "institutii_pct": breakdown.get("institutions_pct"),
        "institutii_pct_din_float": breakdown.get("institutions_float_pct"),
        "numar_institutii": breakdown.get("institutions_count"),
        "top10_institutii_pct_detinut": top.get("top_pct"),
        "top10_si_au_marit_pozitia": top.get("increased"),
        "top10_si_au_redus_pozitia": top.get("decreased"),
        "top10_schimbare_neta_actiuni_pct": top.get("net_change_pct"),
        "trimestre_raportate": top.get("report_dates"),
        "cei_mai_mari_detinatori": [
            {"nume": r["holder"], "pct_detinut": r["pct_held"], "schimbare_pct": r["pct_change"],
             "data_raport": r["date_reported"]}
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
        if field == "capitalizare_usd" or not isinstance(value, (int, float)) or not isinstance(median, (int, float)):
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
        rows[field] = {"companie": _round(value, 2), "mediana": _round(median, 2),
                       "diferenta_pct": round((value / median - 1) * 100, 1) if median > 0 else None,
                       "pozitie": position, "interpretare": meaning}
    return rows or None
