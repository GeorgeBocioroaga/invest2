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
    for quarter in ("3Q27", "Q3 FY27", "T3"):  # its digits are not the threshold
        assert check("Gross margin", f"in {quarter} below 80%")["status"] == "met"
    assert check("Operating Cash Flow (TTM)", "Positive")["status"] == "not_met"
    assert check("Net Debt", "Decrease from $2.3 billion")["status"] == "unknown"  # where it started, not a threshold
    assert check("Net Debt", "below $2.3 billion")["status"] == "not_met"  # 2.3 bn now: not below 2.3 bn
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

OTHER_QUARTER_WORDINGS = (
    "FY27 Q3", "3Q FY27", "T3 FY27", "FY27Q3", "FY2027Q3", "3QFY27", "3Q27", "FQ3", "FQ3 FY27", "FY27 T3", "T3FY27",
    "third quarter FY27", "third-quarter FY27", "quarter 3 FY27", "Q-3 FY27", "al 3-lea trimestru FY27",
    "al III-lea trimestru", "third fiscal quarter", "3rd quarter FY27", "First Quarter FY28", "fourth quarter",
    "al treilea trimestru FY27", "primul trimestru", "trimestrul 3 FY27", "trimestrul III", "trim. 3", "trim 3 FY27")
ESTIMATED = {"eps_estimate_revisions": BY_QUARTER, "consensus_estimates": {"eps_usd": {
    "Q1 FY27": {"mean": 1.0}, "Q2 FY27": {"mean": 1.1}, "FY27": {"mean": 9.0}, "FY28": {"mean": 8.0}}}}
ESTIMATE_METRICS = {"eps_rev_30d_pct": (10.0, 80.0), "eps_consensus_0y": (1.1, 9.0), "eps_consensus_1y": (1.1, 8.0)}


def _estimate(metric: str, period: str) -> tuple:
    rule = {"metric_key": metric, "operator": ">", "value": 0, "period": period}
    [item] = check_watch([{"indicator": "EPS", "threshold": "x", "predicate": rule}], ESTIMATED)
    return item["status"], item["value"], item["matched_period"]


@pytest.mark.parametrize("metric", ESTIMATE_METRICS)
@pytest.mark.parametrize("period", ["Q3 FY27", "q3 fy27", "Q3FY27", "Q1 FY28", *OTHER_QUARTER_WORDINGS])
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


# ── A fiscal year however it is written (QA-3.38, QA-3.39) ───────────────────

@pytest.mark.parametrize("metric, value", [("eps_rev_30d_pct", -20.0), ("eps_consensus_0y", 8.0), ("eps_consensus_1y", 8.0)])
@pytest.mark.parametrize("period", ["FY28", "fy28", "FY 28", "FY'28", "FY2028", "fy 2028", " FY28 ", "FY28E", "FY-28", "fiscal 2028",
                                    "fiscal year 2028", "anul fiscal 2028", "2028"])
def test_a_fiscal_year_reads_its_own_row_however_written(metric, value, period):
    status, read_value, read = _estimate(metric, period)
    assert read_value == pytest.approx(value) and read == "FY28" and status == ("met" if value > 0 else "not_met")


@pytest.mark.parametrize("metric", ESTIMATE_METRICS)
@pytest.mark.parametrize("period", ["FY29", "fy29", "FY 29", "FY2029", "FY202", "fiscal 2029", "2029"])
def test_a_fiscal_year_missing_from_the_estimates_is_unknown(metric, period):
    assert _estimate(metric, period) == ("unknown", None, None)


@pytest.mark.parametrize("metric, value", [("eps_rev_30d_pct", -20.0), ("eps_consensus_0y", 8.0), ("eps_consensus_1y", 8.0)])
@pytest.mark.parametrize("period", ["anul 2028", "in FY28", "FY28 consensus", "în anul fiscal 2028", "for fiscal year 2028",
                                    "consensus 2028", "FY28 (next fiscal year)", "FY 2028E estimates", "full-year FY2028",
                                    "FY28 / fiscal 2028", "FY28 market consensus", "FY28 decline", "marja FY28, mai mică",
                                    "FY28, over the last 30 days", "FY28 (30-day change)"])
def test_a_period_with_a_year_among_other_words_reads_that_year(metric, value, period):
    assert _estimate(metric, period)[1:] == (pytest.approx(value), "FY28")


@pytest.mark.parametrize("metric", ESTIMATE_METRICS)
@pytest.mark.parametrize("period", [
    "anul 2029", "in FY29", "FY29 consensus",  # not in the table
    "growth over FY27", "year after FY27", "FY28 vs FY27", "FY2027/28", "2027-28", "FY27-FY28", "CY2028", "CY28 and FY28",
    "fiscal year ending January 2028", "before FY28", "după FY27",
    "latest, as of Nov. 15, 2026", "raport din mai 2027", "2026-11-20", "H1 FY28", "first half of FY28", "9M FY28"])  # which year is not clear
def test_a_named_year_is_never_answered_by_the_year_of_the_metric(metric, period):
    assert _estimate(metric, period) == ("unknown", None, None)


def test_the_latest_consensus_names_the_year_it_read():
    assert _estimate("eps_consensus_1y", "latest")[1] == pytest.approx(8.0)
    [item] = check_watch([{"predicate": {"metric_key": "eps_consensus_1y", "operator": ">", "value": 0,
                                         "period": "next report"}}], ESTIMATED)
    assert item["matched_period"] == "FY28"


# ── Quarterly figures: the latest quarter only when asked for it (QA-3.31) ────

QUARTER_VALUES = {"eps_actual_quarter": 1.05, "revenue_quarter": 57e9, "gross_margin_quarter": 73.4}


def _reported(metric: str, period: str | None) -> tuple:
    got = check_predicate({"metric_key": metric, "operator": ">", "value": 0, "period": period}, VERIFIED)
    return got["status"], got["value"], got["matched_period"]


@pytest.mark.parametrize("metric", QUARTER_VALUES)
def test_a_quarterly_figure_reads_the_quarter_it_names(metric):
    latest = QUARTER_VALUES[metric]
    assert _reported(metric, None) == _reported(metric, "") == _reported(metric, "latest") == ("met", latest, None)
    assert _reported(metric, "Q3 FY27") == _reported(metric, "q3fy2027") == ("met", latest, "Q3 FY27")
    status, value, read = _reported(metric, "Q2 FY27")
    assert (status, read) == ("met", "Q2 FY27") and value != latest
    assert _reported(metric, "Q4 FY27") == ("pending", None, "Q4 FY27")


@pytest.mark.parametrize("metric", QUARTER_VALUES)
@pytest.mark.parametrize("period", ["FY27", "next quarter", "next report", "Q3", "Q3 2027", *OTHER_QUARTER_WORDINGS])
def test_any_other_period_of_a_quarterly_figure_is_unknown(metric, period):
    assert _reported(metric, period) == ("unknown", None, None)


# ── "from X" is where a number started, not a threshold (QA-3.32) ─────────────

@pytest.mark.parametrize("threshold, status", [
    ("Decrease from $2.3 billion", "unknown"), ("Increase from $2.0 billion", "unknown"),
    ("a drop from the current $2.5 billion", "unknown"), ("Rise from ~$2.0 billion", "unknown"),
    ("Scădere de la 2,5 miliarde USD", "unknown"), ("Creștere față de 2,0 miliarde USD", "unknown"),
    ("Scădere faţă de 2,5 miliarde USD", "unknown"), ("Decrease from $2.5 billion to $2.4 billion", "unknown"),
    ("Decrease from $2.5 billion to below $2.4 billion", "met"), ("Drop from $2.5 billion to under $2.0 billion", "not_met"),
    ("Scădere de la 2,5 miliarde la sub 2,0 miliarde USD", "not_met"), ("Increase from $2.0 billion to over $2.2 billion", "met"),
    ("below $2.4 billion, down from $2.5 billion", "met"), ("above $2.4 billion, a rise from $2.0 billion", "not_met"),
    ("Decrease from Q3's $2.5 billion", "unknown"), ("Decrease from Q3 FY27 level of $2.5 billion", "unknown"),
    ("Decrease vs. Q2 level of $2.5 billion", "unknown"), ("Decrease from 3Q27 $2.5 billion", "unknown"),
    ("Scădere de la nivelul din T3 de 2,5 miliarde USD", "unknown"), ("Scădere față de T2 (2,5 miliarde USD)", "unknown"),
    ("Decrease from FY2026 level of $2.5 billion", "unknown"), ("Decrease compared to $2.5 billion", "unknown"),
    ("Decrease from the level reported in the last quarterly report of $2.5 billion", "unknown"),
    ("Decrease from Q3's $2.5 billion to below $2.0 billion", "not_met"),
    ("Increase from $2.0 billion to at least $2.2 billion", "met"),
    ("Increase from over $2.0 billion", "unknown"), ("Decrease from levels guided to investors of $2.5 billion", "unknown"),
    ("Scădere de la nivelul raportat la T3 de 2,5 miliarde USD", "unknown"),
    ("Decrease over the year from $2.5 billion to $2.4 billion", "unknown"),
    ("falls from $2.5 billion to $2.4 billion over the next year", "unknown"),
    ("falls from $2.5 billion by more than $300 million", "unknown"),
    ("Scădere față de 2,5 miliarde USD cu peste 100 milioane", "unknown"),
    ("below $2.4 billion for at least 2 quarters", "met"), ("below $2.0 billion over the next year", "not_met"),
    ("compared to $2.5 billion, below $2.0 billion", "not_met"),
    ("decrease below $2.4 billion", "met"), ("Decrease to $2.0 billion", "not_met")])
def test_a_starting_point_is_not_a_threshold(threshold, status):
    assert check("Net Debt", threshold)["status"] == status


@pytest.mark.parametrize("threshold", [
    "Scădere față de 78% cu peste 2 puncte", "drop vs. 78% of more than 3 points", "falls from 78% by more than 200 bps",
    "falls from 78% to over 2 points lower", "Scădere de la 78% cu cel puțin 100 puncte de bază"])
def test_the_size_of_a_fall_is_not_a_level(threshold):
    assert check("Gross margin", threshold)["status"] == "unknown"


# ── Revisions: how many, how much, or which level (QA-3.33) ──────────────────

def _revision(threshold: str, change: float = -0.1, current: float = 4.0) -> str:
    table = {"FY27": {"current": current, "days_ago_30": current / (1 + change / 100)}}
    return check_watch([{"indicator": "EPS FY27 revisions", "threshold": threshold}],
                       {"eps_estimate_revisions": table})[0]["status"]


@pytest.mark.parametrize("threshold", [
    ">5 downward revisions vs <3 upward", ">5 downward revisions", "more than 5 negative revisions",
    "peste 5 revizii în jos", "0 revizii în jos", "below 5 upward revisions", "below 15.00",
    "downward revisions of more than 5% (consensus $4.50)", "revizii în jos de peste 5% (consens 4,50 USD)"])
def test_what_is_neither_a_change_nor_a_level_is_unknown(threshold):
    for change in (-12.0, 12.0):
        assert _revision(threshold, change) == "unknown"


@pytest.mark.parametrize("threshold, met, not_met", [
    ("downward revisions of more than 10%", -12.0, -0.1), ("revizii în jos cu peste 10%", -12.0, -9.9),
    ("upward revisions of more than 10%", 12.0, 9.9), ("upward revisions above 10%", 12.0, -12.0),
    ("revizii negative de peste 10% în 30 de zile", -12.0, -9.0), ("<-5%", -6.0, -4.0),
    ("sub -2% în 30 zile", -3.0, -1.0), ("negative revisions below -10%", -12.0, -9.0), ("above +5%", 6.0, 4.0),
    ("negative revisions (below 0%)", -0.1, 0.1),
    ("negative revisions over the last 30 days", -0.1, 0.1), ("negative revisions in the next 2 quarters", -0.1, 0.1),
    ("negative revisions after Q3 FY27", -0.1, 0.1)])
def test_a_percent_is_compared_with_the_size_of_the_change(threshold, met, not_met):
    assert (_revision(threshold, met), _revision(threshold, not_met)) == ("met", "not_met")


@pytest.mark.parametrize("threshold", [
    "downward revisions of less than 10%", "downward revisions of no more than 10%", "downward revisions of at most 10%",
    "downward revisions of up to 10%", "downward revisions of 10% or less", "revizii în jos de cel mult 10%",
    "downward revisions from 5% to 10%", "revisions below 10%", "10%"])
def test_a_percent_without_a_clear_side_is_unknown(threshold):
    assert _revision(threshold, -12.0) == _revision(threshold, -1.0) == "unknown"


@pytest.mark.parametrize("threshold, met, not_met", [
    ("below $4", 3.9, 4.1), ("sub 4,00 USD", 3.9, 4.0), ("sub 4 dolari", 3.9, 4.0), ("above 4.00 USD", 4.1, 4.0), ("falls below US$4.00", 3.9, 4.1),
    ("drops from $5.00 to below $4.00", 3.9, 4.5), ("consensus over the next 90 days below $4", 3.9, 4.1)])
def test_a_level_in_dollars_is_compared_with_the_consensus(threshold, met, not_met):
    assert (_revision(threshold, current=met), _revision(threshold, current=not_met)) == ("met", "not_met")


def test_a_consensus_that_only_says_where_it_started_is_unknown():
    for threshold in ("drops from $4.50", "decrease from 4.50 USD", "drops over the month from $5.00 to $3.00"):
        assert _revision(threshold) == "unknown"


# ── A negated side says the opposite, or nothing (QA-3.48, QA-3.49) ──────────

NEGATED = ("nu mai mult de {}", "nu mai puțin de {}", "nu mai mare de {}", "nu mai mic de {}", "nu sub {}", "nu peste {}",
           "not below {}", "not above {}", "not under {}", "not over {}", "no more than {}", "no less than {}",
           "not fall below {}", "does not exceed {}", "doesn't drop below {}", "nu scade sub {}", "no longer above {}",
           "never above {}", "not <{}", "nu >{}", "without falling below {}", "nu va mai coborî sub {}",
           "niciodată sub {}", "fails to drop below {}",
           "unable to stay above {}", "{} and not above", "{}, dar nu sub")


@pytest.mark.parametrize("words", NEGATED)
def test_a_negated_threshold_is_unknown(words):
    for level in ("1%", "99%"):
        assert check("Gross margin", words.format(level))["status"] == "unknown"
    assert check("Net Debt to EBITDA", words.format("3x"))["status"] == "unknown"
    assert _revision(words.format("$3.00")) == _revision(words.format("$5.00")) == "unknown"


@pytest.mark.parametrize("threshold", [
    "no downward revisions", "no upward revisions", "no negative revisions", "no positive revisions", "fără revizii",
    "fără revizii negative", "fără revizii în jos", "nu apar revizii în jos", "without any downward revisions",
    "no further negative revisions", "non-negative revisions", "not positive", "no downward revisions of more than 5%",
    "nicio revizie în jos", "lack of downward revisions", "absența reviziilor negative", "fewer downward revisions",
    "mai puține revizii în jos"])
def test_negated_revisions_are_unknown(threshold):
    assert {_revision(threshold, change) for change in (-12.0, -0.1, 0.1, 12.0)} == {"unknown"}


@pytest.mark.parametrize("threshold, status", [
    ("below 70% (not adjusted)", "not_met"), ("above 70%, with no increase in costs", "met"),
    ("sub 80%, fără îmbunătățire în trimestrul următor", "met"), ("Notably below 80%", "met")])
def test_a_negation_about_something_else_keeps_the_threshold(threshold, status):
    assert check("Gross margin", threshold)["status"] == status


# ── The size of a change is not a level (QA-3.48, QA-3.49) ───────────────────

@pytest.mark.parametrize("threshold", [
    "from 72%, expands more than 3%", "de la 72%, urcă peste 3%", "from 72%, up >3%", "from 72%, rises over 3%",
    "from 72%, improves at least 3%", "expands more than 3%", "improves at least 3%", "up over 3%", "up >3%", "down >3%",
    "rises more than 3%", "increase of more than 3%", "increase of 3%", "increase 3%", "creștere de 3%", "up 3%",
    "crește cu 3%", "crește cu peste 3%", "crește cu cel puțin 3%", "crește cu mai mult de 3%", "rises by 3%",
    "improves by at least 3%", "drops by at most 80%", "scade cu mai puțin de 80%", "margin expands by more than 3%",
    "increase in margin of at least 3%",
    "improves by at least 2 points", "drops by at most 90 bps", "expands by at least 50 bps", "scade cu peste 2 puncte",
    "above 2 points", "increase of 2 points", "over 2 percentage points", "peste 2 puncte procentuale", "below 200 bps",
    "scădere de 90 de puncte de bază", "below 90 pp", "2-point increase", "peste 1,5 pp", "over 2 p.p. higher",
    "more than 2 full points", "expansion over 3%", "gain over 3%", "increase greater than 3%", "creștere mai mare de 3%",
    "avans de peste 3%", "grew more than 3%", "at least 3% better", "3% above last year", "cu 3% peste anul trecut",
    "over 3% higher", "more than 3% improvement", "contracts more than 3%", "compression of more than 3%",
    "deteriorates at least 3%", "se comprimă cu peste 3%", "by more than a further 2%", "by at least another 2%"])
def test_the_size_of_a_change_is_unknown(threshold):
    assert check("Gross margin", threshold)["status"] == "unknown"


@pytest.mark.parametrize("indicator, threshold", [
    ("EPS Q3 FY27", "from $1.50, up more than $0.10"), ("EPS Q3 FY27", "rises by at least $0.05"),
    ("EPS Q3 FY27", "up more than $0.10"), ("Net debt", "reduced by more than $500 million"),
    ("Net debt", "increase of more than $500 million"), ("Net debt", "over $500 million higher"),
    ("Net debt", "an increase exceeding $500 million"), ("Net debt", "creștere cu peste 500 milioane USD"),
    ("EPS Q3 FY27", "by more than USD 0.10"), ("EPS Q3 FY27", "up more than USD 0.10"),
    ("EPS Q3 FY27", "by at least US$0.10"), ("EPS Q3 FY27", "cu peste USD 0,10"),
    ("EPS FY27 revisions", "from $15, up more than $1"), ("EPS FY27 revisions", "up more than $1"),
    ("EPS FY27 revisions", "rises by at least $0.05"), ("EPS FY27 revisions", "cuts of more than $20")])
def test_the_size_of_a_change_in_dollars_is_unknown(indicator, threshold):
    assert check(indicator, threshold)["status"] == "unknown"


@pytest.mark.parametrize("threshold, status", [
    ("falls below 80%", "met"), ("scade sub 70%", "not_met"), ("urcă peste 70%", "met"), ("rises above 80%", "not_met"),
    ("Scădere sub 75%", "met"), ("drops to less than 80%", "met"), ("rises to more than 80%", "not_met"),
    ("crește la cel puțin 70%", "met"), ("a margin of more than 70%", "met"), ("scade la mai puțin de 80%", "met"),
    ("from 72% to more than 73%", "met"), ("from 72%, above 73%", "met"), ("de la 78%, sub 75%", "met"),
    ("falls <80%", "met"), ("more than 70%", "met"), ("below 70%, down 2 points", "not_met"), ("at least 70%", "met"),
    ("below 80% down from 85%", "met"), ("sub 70% în scădere de la 85%", "not_met"),
    ("improves and stays at least 70%", "met"), ("drops and remains less than 80%", "met")])
def test_a_level_next_to_a_change_is_still_a_level(threshold, status):
    assert check("Gross margin", threshold)["status"] == status


@pytest.mark.parametrize("threshold, met, not_met", [
    ("downward revisions by more than 10%", -12.0, -9.0), ("more than 10% down", -12.0, -9.0),
    ("consens în scădere cu peste 10%", -12.0, -9.0), ("down more than 10%", -12.0, -9.0), ("< −5%", -6.0, -4.0)])
def test_the_size_of_a_revision_in_percent_is_still_read(threshold, met, not_met):
    assert (_revision(threshold, met), _revision(threshold, not_met)) == ("met", "not_met")


# ── The sign of a number, and a quarter the app has no margin for (QA-3.49) ───

@pytest.mark.parametrize("indicator, threshold, status", [
    ("Operating cash flow", "below -$4 billion", "met"), ("Operating cash flow", "below \u2212$4 billion", "met"),
    ("Operating cash flow", "below -$7 billion", "not_met"), ("Operating cash flow", "below $-7 billion", "not_met"),
    ("Operating cash flow", "sub \u22127 miliarde USD", "not_met"), ("Operating cash flow", "above -$7 billion", "met"),
    ("Operating margin", "below \u22125%", "not_met"), ("Operating margin", "above \u22125%", "met"),
    ("Gross margin", "$60-$80", "unknown")])
def test_a_negative_number_keeps_its_sign(indicator, threshold, status):
    assert check(indicator, threshold)["status"] == status


def test_a_negative_consensus_in_dollars():
    assert _revision("below -$4.00", current=-3.0) == "not_met"
    assert _revision("below \u2212$2.00", current=-3.0) == "met"


@pytest.mark.parametrize("indicator, status", [
    ("Operating margin", "met"), ("Operating margin FY27", "met"), ("Operating margin Q1 FY28", "unknown"),
    ("Operating margin Q3 FY27", "unknown"), ("Operating margin FY27 Q1", "unknown"), ("Marja operațională T1", "unknown"),
    ("Operating margin, third quarter", "unknown")])
def test_an_operating_margin_of_a_quarter_is_not_the_yearly_one(indicator, status):
    got = check(indicator, "below 50%")
    assert got["status"] == status and got["value"] == (48.8 if status == "met" else None)
