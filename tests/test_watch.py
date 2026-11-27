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
