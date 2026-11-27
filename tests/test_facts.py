"""ANL-18: the figures calculated by the app get ids; the model writes {F…}; the app inserts the exact value."""

import json

from app.core.config import Settings
from app.services.analysis import builder, quality
from app.services.analysis import report_writer
from app.services.analysis.facts import build_facts, facts_block, fact_values, format_value, substitute
from app.services.analysis.report import build_report_prompt

VERIFIED = {
    "valuation_and_price": {"price_usd": 100.0, "market_cap_usd": 500e9, "high_52w_usd": 125.0, "low_52w_usd": 80.0},
    "profitability_and_health": {"revenue_ttm_usd": 50e9, "free_cashflow_ttm_usd": 10e9, "cash_usd": 30e9,
                                 "total_debt_usd": 12e9},
    "analyst_targets": {"target_mean_usd": 120.0, "target_low_usd": 90.0},
    "quarterly_history": [
        {"quarter": "Q2 FY25", "eps_actual_usd": 1.0, "revenue_usd": 10e9, "eps_surprise_pct": 2.0,
         "gross_margin_gaap_pct": 60.0},
        {"quarter": "Q1 FY26", "eps_actual_usd": 1.2, "revenue_usd": 12e9, "eps_surprise_pct": 4.0},
        {"quarter": "Q2 FY26", "eps_actual_usd": 1.5, "revenue_usd": 13e9, "eps_surprise_pct": -1.0,
         "gross_margin_gaap_pct": 62.5},
    ],
    "consensus_estimates": {"eps_usd": {"FY27": {"mean": 6.0, "year_ago": 5.0}}},
    "eps_estimate_revisions": {"FY27": {"current": 6.0, "days_ago_30": 5.0, "days_ago_90": None}},
    "valuation_benchmarks": {"vs_peer_median": {"pe_forward": {"company": 20.0, "median": 25.0,
                                                                "difference_pct": -20.0}}},
    "insiders": {"last_12_months": {"buy_value_usd": 0, "sell_value_usd": 2.5e6}},
}


def by_label(facts, start):
    return next(f for f in facts if f["label"].startswith(start))


def test_build_facts_computes_the_derived_figures():
    facts = build_facts(VERIFIED)
    assert [f["id"] for f in facts] == [f"F{i}" for i in range(1, len(facts) + 1)]
    assert by_label(facts, "Upside from the price to the mean")["value"] == 20.0
    assert by_label(facts, "Upside from the price to the lowest")["value"] == -10.0
    assert by_label(facts, "Price vs. the 52-week high")["value"] == -20.0
    assert by_label(facts, "Price vs. the 52-week low")["value"] == 25.0
    yoy = by_label(facts, "Revenue growth Q2 FY26 vs. Q2 FY25")
    assert yoy["value"] == 30.0  # the same fiscal quarter a year earlier, not simply 4 rows back
    assert by_label(facts, "EPS growth Q2 FY26")["value"] == 50.0
    assert by_label(facts, "Gross margin change")["value"] == 2.5 and by_label(facts, "Gross margin change")["unit"] == "pp"
    assert round(by_label(facts, "Revenue growth Q2 FY26 vs. Q1 FY26")["value"], 1) == 8.3
    assert by_label(facts, "Average EPS surprise")["value"] == round(5 / 3, 1)
    assert by_label(facts, "Consensus EPS growth FY27")["value"] == 20.0
    assert by_label(facts, "EPS estimate revision FY27, last 30 days")["value"] == 20.0
    assert not any("last 90 days" in f["label"] for f in facts)  # missing value: no fact
    assert by_label(facts, "Free cash flow margin")["value"] == 20.0
    assert by_label(facts, "Free cash flow yield")["value"] == 2.0
    assert by_label(facts, "Net cash")["value"] == 18e9
    assert by_label(facts, "Forward P/E vs. the peer median")["value"] == -20.0
    assert by_label(facts, "Insider open-market sales minus buys")["value"] == 2.5e6
    assert build_facts(VERIFIED) == facts  # deterministic: the prompt and the substitution agree
    assert build_facts(None) == [] and build_facts({}) == []


def test_format_value_by_language_and_kind():
    facts = build_facts(VERIFIED)
    assert format_value(by_label(facts, "Upside from the price to the mean")) == "+20.0%"
    assert format_value(by_label(facts, "Upside from the price to the lowest"), "ro") == "-10,0%"
    assert format_value(by_label(facts, "Free cash flow margin")) == "20.0%"  # a share: no plus sign
    assert format_value(by_label(facts, "Gross margin change"), "ro") == "+2,5 pp"
    assert format_value(by_label(facts, "Net cash")) == "$18.0 billion"
    assert format_value(by_label(facts, "Net cash"), "ro") == "18,0 mld. USD"
    assert format_value(by_label(facts, "Insider open-market"), "ro") == "2 mil. USD"


def test_substitute_replaces_ids_in_every_text_and_marks_unknown_ones():
    facts = build_facts(VERIFIED)
    report = {"rezumat": "Upside {F1}; low target {{F2}}; 52-week high [F3]; bad {F99}.",
              "riscuri": [{"detaliu": "Revision {f13}"}], "count": 3}
    unknown = []
    result = substitute(report, facts, "en", unknown)
    assert result["rezumat"] == "Upside +20.0%; low target -10.0%; 52-week high -20.0%; bad [?]."
    assert result["count"] == 3 and unknown == ["F99"]
    assert "{f13}" in result["riscuri"][0]["detaliu"]  # lower-case f is not an id (only F…)


def test_prompt_lists_the_facts_and_asks_for_ids():
    prompt = build_report_prompt("XYZ", {"name": "XYZ Corp"}, VERIFIED, "(sources)")
    assert "### 1c. FIGURES CALCULATED BY THE APP" in prompt
    assert "F1 = +20.0% · Upside from the price to the mean analyst target ($100.00 → $120.00)" in prompt
    assert "{F1}" in prompt and "{{F1}}" not in prompt
    assert facts_block([]) == "(none)"


def test_generated_report_gets_the_values_and_they_verify_green(monkeypatch):
    from tests.test_report import REPORT_JSON, _patch_network

    seen = _patch_network(monkeypatch)
    report = json.loads(json.dumps(REPORT_JSON))
    report["rezumat"] = "Upside of {F1} to the mean target; unknown {F77}."

    def fake_report(symbol, profile, verified, key, model, playbook=None, release=None, lang="en", filing=None):
        seen.update(verified=verified)
        return {"data": report, "sources": []}

    monkeypatch.setattr(report_writer, "run_report", fake_report)
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k"))
    facts = payload["facts"]
    assert facts and facts == build_facts(seen["verified"])
    first = format_value(facts[0], payload["report_lang"] or "en")
    assert payload["report"]["summary"] == f"Upside of {first} to the mean target; unknown [?]."
    assert payload["report_unknown_facts"] == ["F77"]
    assert payload["report_raw"]["rezumat"].startswith("Upside of {F1}")  # the raw answer keeps the ids
    checker, _, _ = quality.checkers(payload)
    assert checker.values and set(fact_values(facts)) <= set(fact_values(payload["facts"]))
    from app.services.analysis.verify import annotate

    _, stats = annotate(f"Upside of {first}", checker)
    assert stats["flag"] == 0 and stats["ok"] == 1


# ── Fact Registry v2 (WP-05): the calculations of the newer modules get ids too; no cut at 45 ──

RICH = {
    **VERIFIED,
    "valuation_and_price": {**VERIFIED["valuation_and_price"], "enterprise_value_usd": 520e9, "pe_trailing": 25.0},
    "profitability_and_health": {**VERIFIED["profitability_and_health"], "revenue_growth_yoy_pct": 30.0},
    "financial_health": {
        "piotroski_f_score": 8, "piotroski_criteria_evaluated": 9, "altman_z_original": 4.12,
        "altman_z2_non_manufacturing": 7.3, "beneish_m_score": -2.6,
        "ratios_last_year": {"roic_pct": 28.4, "accruals_pct": -3.1, "sbc_pct_revenue": 9.5},
        "annual": [{"fiscal_year": "FY22", "revenue_usd": 20e9, "operating_income_usd": 4e9, "free_cashflow_usd": 3e9},
                   {"fiscal_year": "FY23", "revenue_usd": 25e9, "operating_income_usd": 6e9, "free_cashflow_usd": 5e9},
                   {"fiscal_year": "FY24", "revenue_usd": 30e9, "operating_income_usd": 8e9, "free_cashflow_usd": 6e9},
                   {"fiscal_year": "FY25", "revenue_usd": 40e9, "operating_income_usd": 12e9, "free_cashflow_usd": 9e9}],
    },
    "earnings_reactions": {"summary": {"reports": 8, "beats": 7, "mean_excess_1d_after_beat_pct": 1.81,
                                       "mean_abs_excess_1d_pct": 10.09}},
    "implied_growth": {"available": True, "discount_rate_pct": 10.43, "bases": [
        {"basis": "ttm", "implied_fcf_growth_pct": 21.0}, {"basis": "FY25", "implied_fcf_growth_pct": 18.4}]},
    "capex_depreciation": {"available": True, "ttm": {"capex_to_depreciation": 2.31},
                           "years": [{"fiscal_year_end": "2025-10-31", "capex_pct_revenue": 21.5,
                                      "implied_useful_life_years": 6.8}],
                           "scenario": {"realistic": {"extra_depreciation_usd": 4.2e9, "pct_of_pretax_income": 7.4,
                                                      "eps_impact_usd": 0.95}}},
    "owner_earnings": {"available": True, "total": {"buyback_offset_pct": 81.0, "cost_to_sbc": 3.09,
                                                    "owner_fcf_market_pct_of_fcf": 32.5},
                       "yields": {"owner_fcf_market_yield_pct": 0.25}},
}


def test_fact_registry_v2_covers_the_new_calculations():
    facts = build_facts(RICH)
    labels = {f["label"]: f for f in facts}
    find = lambda start: next(f for label, f in labels.items() if label.startswith(start))  # noqa: E731
    assert find("Revenue CAGR FY22")["value"] == 25.99 or round(find("Revenue CAGR FY22")["value"], 1) == 26.0
    assert round(find("Free cash flow CAGR")["value"], 1) == 44.2 and find("Operating income CAGR")
    assert find("EV / free cash flow (TTM)")["value"] == 52.0 and find("EV / free cash flow")["unit"] == "x"
    assert find("Rule of 40")["value"] == 50.0 and find("Earnings yield")["value"] == 4.0
    assert find("Piotroski F-score")["value"] == 8 and find("Beneish M-score")["value"] == -2.6
    assert find("Earnings beat rate")["value"] == 87.5
    assert find("Implied 10-year FCF growth priced in (TTM")["value"] == 21.0
    assert find("Capex / depreciation (TTM)")["value"] == 2.31
    assert find("Burry scenario")["unit"] == "usd" and find("Burry scenario: EPS impact")["unit"] == "usd_share"
    assert find("Buyback offset")["value"] == 81.0 and find("Owner FCF market yield")["value"] == 0.25
    categories = {f["category"] for f in facts}
    assert {"valuation", "growth", "estimates", "balance", "signals", "peers"} <= categories
    assert all({"id", "label", "value", "unit", "category", "signed", "basis"} <= set(f) for f in facts)


def test_no_cut_at_45_facts():
    many = {**RICH, "eps_estimate_revisions": {f"FY{y}": {"current": 6.0 + y, "days_ago_30": 5.0, "days_ago_90": 4.0}
                                               for y in range(20, 40)}}
    facts = build_facts(many)
    assert len(facts) > 45
    assert any(f["label"].startswith("Insider") for f in facts)  # the last group is still there
    assert [f["id"] for f in facts] == [f"F{i}" for i in range(1, len(facts) + 1)]


def test_facts_block_is_grouped_by_category():
    block = facts_block(build_facts(RICH))
    for heading in ("Valuation & targets", "Growth & CAGRs", "Estimates & revisions", "Balance sheet & quality",
                    "Valuation signals & Burry checks", "Peers & insiders"):
        assert f"[{heading}]" in block
    assert block.index("[Valuation & targets]") < block.index("[Peers & insiders]")


def test_new_units_format_and_verify():
    from app.services.analysis.verify import VerifyContext, verify_text

    facts = build_facts(RICH)
    eps = next(f for f in facts if f["unit"] == "usd_share")
    life = next(f for f in facts if f["unit"] == "years")
    assert format_value(eps) == "$0.95" and format_value(eps, "ro") == "0,95 USD"
    assert format_value(life) == "6.8 years" and format_value(life, "ro") == "6,8 ani"
    context = VerifyContext.from_payload({"verified_data": {}, "facts": facts})
    text = f"EPS impact of {format_value(eps)}, a useful life of {format_value(life)} and EV/FCF of 52.0x."
    assert [t.state for t in verify_text(text, context).tokens] == ["ok", "ok", "ok"]
