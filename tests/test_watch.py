"""ANL-16: the previous report's "what to watch" thresholds, checked against the new verified data (no AI)."""

from app.services.analysis.watch import check_watch, format_value

VERIFIED = {
    "profitability_and_health": {"gross_margin_ttm_pct": 74.9, "operating_margin_ttm_pct": 48.8, "net_debt_to_ebitda": 0.68,
                                 "current_ratio": 0.75, "cash_usd": 10e9, "total_debt_usd": 12.3e9,
                                 "operating_cashflow_ttm_usd": -6.33e9},
    "quarterly_history": [{"quarter": "Q2 FY27", "eps_actual_usd": 0.81, "revenue_usd": 44e9, "gross_margin_gaap_pct": 60.5},
                          {"quarter": "Q3 FY27", "eps_actual_usd": 1.05, "revenue_usd": 57e9, "gross_margin_gaap_pct": 73.4}],
    "eps_estimate_revisions": {"FY28": {"current": 16.6, "days_ago_30": 15.95}, "FY27": {"current": 9.0, "days_ago_30": 9.3}},
    "insiders": {"last_90_days": {"discretionary_sell_value_usd": 947e6}},
}


def check(indicator, threshold):
    return check_watch([{"indicator": indicator, "threshold": threshold, "when": "next report"}], VERIFIED)[0]


def test_thresholds_on_verified_values_in_english_and_romanian():
    assert check("Gross margin (GAAP)", "below 70%")["status"] == "not_met"
    assert check("Marja brută consolidată", "Peste 73% (ghidaj Q4 FY26)")["status"] == "met"
    assert check("Marja operațională", "≥ 50% (vs. 48,81% TTM)")["status"] == "not_met"  # the first number is the threshold
    assert check("Net Debt to EBITDA", "above 1.0")["status"] == "not_met"
    assert check("Datoria Netă pe EBITDA", "Menținerea sub 1.0x")["status"] == "met"
    assert check("Current ratio", "sub 0,80")["status"] == "met"
    assert check("Operating Cash Flow (TTM)", "Positive")["status"] == "not_met"
    assert check("Net Debt", "Decrease from $2.3 billion")["status"] == "not_met"  # 2.3 bn now: not below 2.3 bn
    sells = check("Discretionary insider sell value", "above $500 million per quarter")
    assert sells["status"] == "met" and format_value(sells["value"], sells["unit"]) == "$947 M"


def test_quarters_reported_or_pending():
    assert check("EPS Q3 FY27", "≥ 1,00 USD (consens)")["status"] == "met"
    assert check("Q3 FY27 Gross Margin (GAAP)", "below 71.0%")["status"] == "not_met"  # 73.4% that quarter
    assert check("Q4 FY27 Gross Margin (GAAP)", "below 71.0%")["status"] == "pending"
    assert check("Venituri Q4 FY27", "sub 60 miliarde USD")["status"] == "pending"


def test_revisions():
    assert check("EPS Estimate Revisions (FY28)", "negative revisions")["status"] == "not_met"  # +4.1%
    assert check("Revizii EPS pentru FY27", "revizii nete în jos")["status"] == "met"  # 9.3 → 9.0
    assert check("Revizii EPS pentru FY28", "Continuarea reviziilor în sus")["status"] == "met"
    level = check("Revizii ale estimărilor EPS pentru FY28", "Scădere a estimării medii a EPS pentru FY28 sub 15.00 USD")
    assert level["status"] == "not_met" and level["value"] == 16.6  # the consensus itself, not its change
    assert check("Revizii EPS 30 zile", "0 revizii în jos")["status"] == "unknown"  # which year?


def test_what_the_data_does_not_hold_stays_unknown():
    for indicator, threshold in (("Data Center Revenue Growth (QoQ)", "below 15%"),
                                 ("Non-GAAP Operating Margin", "below 66%"),
                                 ("Q4 FY27 revenue guidance vs. consensus", "below $125.0 billion"),
                                 ("Anunțul noului CEO permanent", "N/A"),
                                 ("Venituri Q3 FY27", "108.0 miliarde USD (punctul median al ghidajului)")):
        assert check(indicator, threshold)["status"] == "unknown", indicator
    assert check_watch([], VERIFIED) == [] and check("Gross margin", "below 70%")["status"] == "not_met"
    assert check_watch([{"indicator": "Gross margin", "threshold": "below 70%"}], None)[0]["status"] == "unknown"


# ── Structured predicates (WP-06, ADR-5) ─────────────────────────────────────
import pytest  # noqa: E402

from app.services.analysis.watch import METRIC_KEYS, check_predicate  # noqa: E402

FULL = {
    **VERIFIED,
    "valuation_and_price": {"price_usd": 182.4, "pe_forward": 24.5, "ev_ebitda": 31.2},
    "profitability_and_health": {**VERIFIED["profitability_and_health"], "revenue_growth_yoy_pct": 22.0,
                                 "free_cashflow_ttm_usd": 20e9, "revenue_ttm_usd": 80e9},
    "consensus_estimates": {"eps_usd": {"Q4 FY27": {"mean": 1.2}, "FY27": {"mean": 4.1}, "FY28": {"mean": 5.3}}},
    "capex_depreciation": {"ttm": {"capex_to_depreciation": 2.31}},
    "owner_earnings": {"total": {"buyback_offset_pct": 81.0}},
    "financial_health": {"piotroski_f_score": 8},
}
EXPECTED = {  # metric_key → (the verified value, period)
    "price_usd": (182.4, "latest"), "pe_forward": (24.5, "latest"), "ev_ebitda": (31.2, "latest"),
    "gross_margin_ttm_pct": (74.9, "latest"), "operating_margin_ttm_pct": (48.8, "latest"),
    "fcf_margin_pct": (25.0, "latest"), "revenue_growth_yoy_pct": (22.0, "latest"),
    "net_debt_to_ebitda": (0.68, "latest"), "current_ratio": (0.75, "latest"),
    "eps_rev_30d_pct": ((9.0 / 9.3 - 1) * 100, "FY27"), "eps_consensus_0y": (4.1, "latest"),
    "eps_consensus_1y": (5.3, "latest"), "eps_actual_quarter": (1.05, "Q3 FY27"),
    "revenue_quarter": (57e9, "Q3 FY27"), "gross_margin_quarter": (73.4, "Q3 FY27"),
    "capex_to_depreciation_ttm": (2.31, "latest"), "buyback_offset_pct": (81.0, "latest"),
    "insider_discretionary_sell_90d_usd": (947e6, "latest"), "piotroski_f": (8.0, "latest"),
}


def test_every_metric_key_is_covered():
    assert set(EXPECTED) == set(METRIC_KEYS) - {"custom_qualitative"} and len(EXPECTED) == 19


@pytest.mark.parametrize("key", sorted(EXPECTED))
@pytest.mark.parametrize("operator, delta, met", [("<", 1, True), ("<", -1, False), ("<=", 0, True),
                                                   (">", -1, True), (">", 1, False), (">=", 0, True)])
def test_each_metric_and_operator_is_checked_deterministically(key, operator, delta, met):
    value, period = EXPECTED[key]
    threshold = value + delta * max(abs(value) * 0.01, 0.01)
    result = check_predicate({"metric_key": key, "operator": operator, "value": threshold, "period": period}, FULL)
    assert result["status"] == ("met" if met else "not_met") and result["checked_by"] == "predicate"
    assert result["value"] == pytest.approx(value)


def test_a_quarter_not_reported_yet_is_pending():
    result = check_predicate({"metric_key": "gross_margin_quarter", "operator": "<", "value": 70, "period": "Q4 FY27"},
                             FULL)
    assert result["status"] == "pending"


def test_predicate_wins_over_the_text_and_text_is_the_fallback():
    item = {"indicator": "something the text parser cannot read", "threshold": "whatever", "when": "Q4",
            "predicate": {"metric_key": "pe_forward", "operator": ">", "value": 30, "unit": "x", "period": "latest"}}
    assert check_watch([item], FULL)[0]["status"] == "not_met"
    # custom_qualitative, an unknown key or a v2 item without a predicate: the text is read as before
    for predicate in ({"metric_key": "custom_qualitative", "operator": ">", "value": 0}, {"metric_key": "x"}, None):
        legacy = {"indicator": "Gross margin (GAAP)", "threshold": "below 70%", "predicate": predicate}
        assert check_watch([legacy], FULL)[0]["status"] == "not_met"
        assert "checked_by" not in check_watch([legacy], FULL)[0]


# ── The number each check read (WP-09.1) ─────────────────────────────────────

def test_each_check_names_the_number_it_read():
    verified = {"quarterly_history": [{"quarter": "Q3 FY26", "gross_margin_gaap_pct": 60.0}],
                "eps_estimate_revisions": {"FY27": {"current": 6.0, "days_ago_30": 5.0}}}

    def text(indicator: str, threshold: str) -> dict:
        return check_watch([{"indicator": indicator, "threshold": threshold}], verified)[0]

    assert text("Gross margin", "below 65%")["matched_metric"] == "gross_margin_quarter"  # no TTM figure
    got = text("EPS FY27 revisions", "positive revisions")
    assert (got["matched_metric"], got["matched_period"]) == ("eps_rev_30d_pct", "FY27")
    got = check_predicate({"metric_key": "eps_rev_30d_pct", "operator": ">", "value": 0, "period": "latest"}, verified)
    assert (got["matched_metric"], got["matched_period"]) == ("eps_rev_30d_pct", "FY27")


@pytest.mark.parametrize("before, now, change", [(-2.0, -1.0, 50.0), (-1.0, -2.0, -100.0)])
def test_the_change_of_a_negative_eps(before, now, change):
    verified = {"eps_estimate_revisions": {"FY27": {"current": now, "days_ago_30": before}}}
    rule = {"metric_key": "eps_rev_30d_pct", "operator": "<", "value": 1000, "period": "FY27"}
    assert check_predicate(rule, verified)["value"] == pytest.approx(change)
    text = check_watch([{"indicator": "EPS revisions FY27", "threshold": "negative revisions"}], verified)[0]
    assert text["value"] == pytest.approx(change) and text["status"] == ("met" if change < 0 else "not_met")


# ── A fiscal year is not one of its quarters (QA-3.17) ───────────────────────

BY_QUARTER = {"Q1 FY27": {"current": 1.0, "days_ago_30": 1.2}, "Q2 FY27": {"current": 1.1, "days_ago_30": 1.0},
              "FY27": {"current": 9.0, "days_ago_30": 5.0}, "FY28": {"current": 8.0, "days_ago_30": 10.0}}


@pytest.mark.parametrize("indicator, status, value, period", [
    ("EPS FY27 revisions", "not_met", 80.0, "FY27"), ("Revizii EPS pentru FY28", "met", -20.0, "FY28"),
    ("EPS Q1 FY27 revisions", "met", -16.7, "Q1 FY27"), ("EPS Q2 FY27 revisions", "not_met", 10.0, "Q2 FY27"),
    ("EPS Q3 FY27 revisions", "unknown", None, None), ("EPS FY29 revisions", "unknown", None, None),
    ("EPS Q1 FY28 revisions", "unknown", None, None), ("EPS Q1 FY2027 revisions", "met", -16.7, "Q1 FY27")])
def test_revisions_read_the_year_or_the_quarter_they_name(indicator, status, value, period):
    [item] = check_watch([{"indicator": indicator, "threshold": "negative revisions"}],
                         {"eps_estimate_revisions": BY_QUARTER})
    assert (item["status"], item.get("value"), item.get("matched_period")) == (status, value, period)


def test_a_quarter_never_answers_for_a_year_that_is_missing():
    rows = {key: row for key, row in BY_QUARTER.items() if key != "FY27"}
    [item] = check_watch([{"indicator": "EPS FY27 revisions", "threshold": "negative revisions"}],
                         {"eps_estimate_revisions": rows})
    assert item["status"] == "unknown"


@pytest.mark.parametrize("named", ["FY27 Q1", "Q1-FY27", "Q1 of FY27", "1Q FY27", "T1 FY27", "trimestrul 1 FY27"])
def test_a_quarter_written_another_way_does_not_read_the_year(named):
    [item] = check_watch([{"indicator": f"EPS {named} revisions", "threshold": "negative revisions"}],
                         {"eps_estimate_revisions": BY_QUARTER})
    assert item["status"] == "unknown"


# ── A structured predicate on a quarter of the estimate table (QA-3.26) ──────

ESTIMATED = {"eps_estimate_revisions": BY_QUARTER, "consensus_estimates": {"eps_usd": {
    "Q1 FY27": {"mean": 1.0}, "Q2 FY27": {"mean": 1.1}, "FY27": {"mean": 9.0}, "FY28": {"mean": 8.0}}}}
ESTIMATE_METRICS = {"eps_rev_30d_pct": (10.0, 80.0), "eps_consensus_0y": (1.1, 9.0), "eps_consensus_1y": (1.1, 8.0)}


def _estimate(metric: str, period: str) -> tuple:
    rule = {"metric_key": metric, "operator": ">", "value": 0, "period": period}
    [item] = check_watch([{"indicator": "EPS", "threshold": "x", "predicate": rule}], ESTIMATED)
    return item["status"], item["value"], item["matched_period"]


@pytest.mark.parametrize("metric", ESTIMATE_METRICS)
@pytest.mark.parametrize("period", ["Q3 FY27", "q3 fy27", "Q3FY27", "Q1 FY28", "FY27 Q3", "3Q FY27", "T3 FY27"])
def test_a_quarter_missing_from_the_estimates_never_reads_the_year(metric, period):
    assert _estimate(metric, period) == ("unknown", None, None)


@pytest.mark.parametrize("metric", ESTIMATE_METRICS)
@pytest.mark.parametrize("period", ["Q2 FY27", "q2 fy27", "Q2FY27", "Q2 FY2027"])
def test_a_quarter_of_the_estimates_reads_its_own_row(metric, period):
    status, value, read = _estimate(metric, period)
    assert (status, read) == ("met", "Q2 FY27") and value == pytest.approx(ESTIMATE_METRICS[metric][0])


@pytest.mark.parametrize("metric", ESTIMATE_METRICS)
@pytest.mark.parametrize("period", ["latest", "next report"])
def test_a_period_that_names_no_quarter_still_reads_the_fiscal_year(metric, period):
    status, value, _read = _estimate(metric, period)
    assert status == "met" and value == pytest.approx(ESTIMATE_METRICS[metric][1])
