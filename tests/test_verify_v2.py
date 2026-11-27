"""Verifier v2 (WP-05, defects F-01 / F-02): sign-aware, typed buckets instead of a flat bag with a global ×100,
small integers next to a financial label are checked, citation and filing ids are never figures, a figure found only
in the peer data is noted, and the structured result (verify_text) feeds the repair without parsing HTML."""

from __future__ import annotations

import pytest

from app.services.analysis import verify
from app.services.analysis.verify import NumberChecker, annotate, verify_text

VERIFIED = {
    "valuation_and_price": {"price_usd": 182.4, "pe_forward": 24.5, "pe_trailing": 41.2, "market_cap_usd": 850e9},
    "profitability_and_health": {"revenue_growth_yoy_pct": -15.2, "gross_margin_ttm_pct": 67.9,
                                 "free_cashflow_ttm_usd": -1.2e9, "current_ratio": 2.79},
    "financial_health": {"altman_z_original": 1.85, "piotroski_f_score": 8, "beneish_m_score": -2.31},
    "analyst_targets": {"analyst_count": 25},
    "capex_depreciation": {"scenario": {"server_share": 0.5}},
    "valuation_benchmarks": {"peers": [{"symbol": "AMD", "pe_forward": 33.1}],
                             "peer_median": {"pe_forward": 33.1}},
}


@pytest.fixture()
def context():
    return verify.VerifyContext.from_payload({"verified_data": VERIFIED})


def _states(text, context):
    return [(t.raw.strip(), t.state) for t in verify_text(text, context).tokens]


# (a) sign: +15.2% is not the -15.2% of the data
def test_opposite_sign_is_a_sign_error_not_green(context):
    result = verify_text("Revenue growth was +15.2% year over year.", context)
    assert [(t.raw, t.state) for t in result.tokens] == [("+15.2%", "sign_error")]
    assert result.sign_errors and result.stats["sign"] == 1 and result.stats["flag"] == 1  # red, and a dealbreaker
    assert result.sign_errors[0].expected == -15.2


def test_a_positive_word_against_a_negative_value_is_a_sign_error(context):
    assert _states("Revenue grew 15.2% last year.", context) == [("15.2%", "sign_error")]


# (b) the same sign, written or worded, is verified
@pytest.mark.parametrize("text", ["Revenue growth of -15.2% year over year.", "Revenue declined 15.2% last year.",
                                  "Revenue fell 15.2%.", "a 15.2% decline in revenue", "revenue (-15.2%)"])
def test_the_same_sign_verifies(context, text):
    assert _states(text, context) == [(_states(text, context)[0][0], "ok")]


def test_parentheses_alone_do_not_flip_the_sign(context):
    """Measured on saved reports: "forward P/E (15.73)" and "22 sales ($179.7M)" are asides, not negatives."""
    assert _states("Free cash flow of ($1.2 billion) in the last twelve months.", context)[0][1] == "ok"
    assert _states("Free cash flow of +$1.2 billion.", context)[0][1] == "sign_error"
    assert _states("Its forward P/E (24.5) is below peers.", context) == [("24.5", "ok")]
    assert _states("revenue (-15.2%)", context) == [("-15.2%", "ok")]


@pytest.mark.parametrize("text, expected", [
    ("EPS growth (67.9%) remains below the sector average.", "ok"),   # "below" compares, it is not a sign
    ("Gross margin was 12.0%, down from 67.9% a year ago.", "ok"),    # a level after "from"
    ("Revenue fell to 67.9% of the prior level.", "ok"),             # a level after "to"
])
def test_comparisons_and_levels_carry_no_sign(context, text, expected):
    assert [state for raw, state in _states(text, context) if raw.endswith("67.9%")] == [expected]


def test_both_ends_of_a_range_are_checked(context):
    assert [raw for raw, _state in _states("a 55%-60% market share", context)] == ["55%", "60%"]


def test_an_unsigned_magnitude_without_direction_words_stays_verified(context):
    assert _states("Free cash flow burn of $1.2 billion.", context)[0][1] == "ok"


# (c) no global ×100: Altman Z 1.85 does not verify 185%
def test_a_ratio_does_not_verify_a_percentage_a_hundred_times_larger(context):
    assert _states("Altman Z of 1.85 is in the grey zone.", context) == [("1.85", "ok")]
    assert _states("The stock trades at 185% of its book value.", context) == [("185%", "flag")]


def test_a_real_fraction_still_reads_as_a_percentage(context):
    assert _states("Servers are 50% of the capex in the scenario.", context) == [("50%", "ok")]


def test_a_percentage_does_not_verify_a_dollar_amount(context):
    assert _states("The share price of $67.9 looks cheap.", context) == [("$67.9", "flag")]


# (d) small integers next to a financial label are checked
def test_small_integers_next_to_a_financial_label_are_checked(context):
    assert _states("The P/E of 28 is above the sector.", context) == [("28", "flag")]
    assert _states("Piotroski 8 of 9 and 25 analysts cover it.", context) == [("8", "ok"), ("25", "ok")]
    assert _states("EV/EBITDA 19 against peers.", context) == [("19", "flag")]


# (e) ids, filings, periods and citations are not figures
@pytest.mark.parametrize("text", ["Form 4 filings show sales.", "Sales under 10b5-1 plans.", "In Q3 FY26 revenue rose.",
                                  "Guidance [W3] and the 10-K, 8-K and 20-F.", "News [12] and [45] say so.",
                                  "13F filings and a 3nm node.", "Over 90 days and 12 months, 52 weeks."])
def test_ids_filings_periods_and_citations_are_not_figures(context, text):
    assert verify_text(text, context).tokens == []


def test_a_figure_found_only_in_the_peer_data_is_noted(context):
    tokens = verify_text("Its forward P/E of 33.1 is high.", context).tokens
    assert tokens[0].state == "ok" and tokens[0].reason == "peer_only"
    with_peer = verify_text("AMD trades at a forward P/E of 33.1 (peer median).", context).tokens
    assert with_peer[0].state == "ok" and with_peer[0].reason == "verified"


def test_annotate_is_a_wrapper_with_the_same_marking(context):
    checker, sourced, derived = context.as_tuple()
    markup, stats = annotate("Revenue growth was +15.2%; margin 67.9%.", checker, sourced, derived)
    assert stats == {"ok": 1, "calc": 0, "src": 0, "flag": 1, "sign": 1}
    assert 'class="num-flag num-sign"' in str(markup) and 'class="num-ok"' in str(markup)
    assert "Sign mismatch" in str(markup)


def test_untyped_checkers_keep_working():
    checker = NumberChecker([18.754, 69.13, 29591000000.0])
    _, stats = annotate("P/E 18,8, marja 69,1%, venituri 29,6 mld.", checker)
    assert stats["ok"] == 3 and stats["flag"] == 0
    _, stats = annotate("a margin of 75.5%", NumberChecker([0.755]))
    assert stats["flag"] == 1  # an untyped 0.755 is no longer multiplied by 100


def test_derived_changes_keep_their_sign():
    data = {"eps_estimate_revisions": {"FY27": {"current": 5.0, "days_ago_30": 4.0}}}
    context = verify.VerifyContext.from_payload({"verified_data": data})
    assert _states("EPS estimates were revised up 25% in 30 days.", context) == [("25%", "calc")]
    assert _states("EPS estimates were cut 25% in 30 days.", context) == [("25%", "sign_error")]
