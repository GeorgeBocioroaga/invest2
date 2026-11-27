"""The canonical analysis payload, version 3 (WP-04, ADR-2): English keys everywhere, one reader for the old ones.

v3 report: verdict.{valuation, momentum, confidence}.{rating, reason, level, inferred}, summary,
fundamentals[{text, evidence}], sector[{theme, finding, evidence}], catalysts[{date, text, effect, source}],
strengths[{title, detail, evidence}], risks[{title, detail, evidence, signal}], watch[{indicator, threshold, when,
predicate?}], discrepancies[str], sources[{n, title, publication, date}]; web_research.notes[{theme, fact, source}];
verified_data with English keys (built that way since v3).

Saved analyses before v3 used Romanian internal keys (rezumat, puncte_forte, dovada, tema / fapt / sursa…) and the
oldest ones (v1, before 18.11) also Romanian verified-data keys. upgrade_payload() turns any of them into v3: pure
(the input is not modified), idempotent, no database. It is called in one place, store.load_payload(), so routes,
views, the quality table and the diff only ever see v3.
"""

from __future__ import annotations

import copy
from typing import Any

PAYLOAD_VERSION = 3
AXES = ("valuation", "momentum", "confidence")
# canonical rating words per axis; their order is the level (0, 1, 2)
RATINGS = {"valuation": ("cheap", "fair", "expensive"), "momentum": ("positive", "neutral", "negative"),
           "confidence": ("high", "medium", "low")}
SECTION_FIELDS: dict[str, tuple[str, ...]] = {
    "fundamentals": ("text", "evidence"),
    "sector": ("theme", "finding", "evidence"),
    "catalysts": ("date", "text", "effect", "source"),
    "strengths": ("title", "detail", "evidence"),
    "risks": ("title", "detail", "evidence", "signal"),
    "watch": ("indicator", "threshold", "when"),
    "sources": ("n", "title", "publication", "date"),
}
REPORT_KEYS = ("verdict", "summary", *SECTION_FIELDS, "discrepancies")

_LEGACY_SECTIONS = {"rezumat": "summary", "fundamentale": "fundamentals", "catalizatori": "catalysts",
                    "puncte_forte": "strengths", "riscuri": "risks", "de_urmarit": "watch",
                    "discrepante": "discrepancies", "surse": "sources"}
_LEGACY_FIELDS = {"dovada": "evidence", "tema": "theme", "constatare": "finding", "data": "date", "efect": "effect",
                  "sursa": "source", "titlu": "title", "detaliu": "detail", "semnal": "signal", "prag": "threshold",
                  "cand": "when", "publicatie": "publication"}
_LEGACY_AXES = {"evaluare": "valuation", "momentum": "momentum", "incredere": "confidence"}
_LEGACY_NOTE = {"tema": "theme", "fapt": "fact", "sursa": "source"}

# The verified-data block of v1 analyses was saved with the app's Romanian names (english_keys() renamed it only for
# the prompt until 18.11); kept here only to read those analyses.
LEGACY_VERIFIED_KEYS = {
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


def english_verified_keys(node: Any) -> Any:
    """A v1 verified-data block with the Romanian names → English (values untouched; English keys stay as they are,
    so it is idempotent)."""
    if isinstance(node, dict):
        return {LEGACY_VERIFIED_KEYS.get(k, k) if isinstance(k, str) else k: english_verified_keys(v)
                for k, v in node.items()}
    if isinstance(node, list):
        return [english_verified_keys(v) for v in node]
    return node


def _item(value: Any, fields: tuple[str, ...]) -> dict[str, Any] | None:
    if isinstance(value, str):
        return {f: (value if i == 0 else "") for i, f in enumerate(fields)} if value.strip() else None
    if not isinstance(value, dict):
        return None
    item = {_LEGACY_FIELDS.get(k, k): v for k, v in value.items()}
    for field in fields:
        item.setdefault(field, "")
    return item


def _verdict(node: Any) -> dict[str, dict[str, Any]]:
    node = node if isinstance(node, dict) else {}
    result = {}
    for old, axis in _LEGACY_AXES.items():
        entry = node.get(axis) if isinstance(node.get(axis), dict) else node.get(old)
        entry = dict(entry) if isinstance(entry, dict) else {}
        if "motiv" in entry and "reason" not in entry:
            entry["reason"] = entry.pop("motiv")
        entry.pop("motiv", None)
        rating = entry.get("rating") or "—"
        level = entry.get("level")
        if level is None and rating in RATINGS[axis]:
            level = RATINGS[axis].index(rating)
        result[axis] = {**entry, "rating": rating, "reason": entry.get("reason") or "", "level": level,
                        "inferred": bool(entry.get("inferred"))}
    return result


def upgrade_report(report: Any) -> dict[str, Any] | None:
    """A saved report of any version → the v3 report (every section present, every item with its fields)."""
    if not isinstance(report, dict):
        return None
    renamed = {_LEGACY_SECTIONS.get(k, k): v for k, v in report.items()}
    result: dict[str, Any] = {k: v for k, v in renamed.items() if k not in REPORT_KEYS}  # extra keys kept
    result["verdict"] = _verdict(renamed.get("verdict"))
    result["summary"] = renamed.get("summary") if isinstance(renamed.get("summary"), str) else ""
    for section, fields in SECTION_FIELDS.items():
        items = renamed.get(section) if isinstance(renamed.get(section), list) else []
        result[section] = [row for row in (_item(value, fields) for value in items) if row is not None]
    discrepancies = renamed.get("discrepancies") if isinstance(renamed.get("discrepancies"), list) else []
    result["discrepancies"] = [d for d in discrepancies if isinstance(d, str)]
    return result


def upgrade_web_research(web: Any) -> Any:
    """The local model's research: the notes' Romanian keys (tema / fapt / sursa) → theme / fact / source."""
    if not isinstance(web, dict) or not isinstance(web.get("notes"), list):
        return web
    notes = [{_LEGACY_NOTE.get(k, k): v for k, v in note.items()} if isinstance(note, dict) else note
             for note in web["notes"]]
    return {**web, "notes": notes}


def upgrade_payload(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """Any saved analysis payload → v3. Pure and idempotent: a v3 payload comes back equal, the input is not
    modified."""
    if not isinstance(raw, dict):
        return None
    if (raw.get("payload_version") or 1) >= PAYLOAD_VERSION:
        return raw
    payload = copy.deepcopy(raw)
    if payload.get("report") is not None:
        payload["report"] = upgrade_report(payload["report"])
    if payload.get("verified_data"):
        payload["verified_data"] = english_verified_keys(payload["verified_data"])
    if payload.get("web_research"):
        payload["web_research"] = upgrade_web_research(payload["web_research"])
    if payload.get("report"):  # the report holds them; the top-level copies stay only for analyses without one
        payload.pop("strengths", None)
        payload.pop("risks", None)
    payload["payload_version"] = PAYLOAD_VERSION
    payload["upgraded_from"] = raw.get("payload_version") or 1
    return payload
