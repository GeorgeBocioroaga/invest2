"""The reaction to earnings reports and the growth implied by the price (valuation_signals.py)."""

from datetime import date, timedelta

from app.services.analysis.quarters import FiscalQuarter
from app.services.analysis.valuation_signals import (
    _present_value, earnings_reactions, implied_growth, last_fiscal_fcf, solve_growth,
)


def _series(start: date, closes: list[float]) -> dict:
    days, d = [], start
    while len(days) < len(closes):
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)
    return {"dates": days, "prices": closes}


def test_reaction_uses_the_next_day_after_the_close_and_the_same_day_before_the_open():
    # 20 trading days from Mon 2026-02-02; the stock jumps on day 6 (Tue 02-10), SPY is flat
    stock = _series(date(2026, 2, 2), [100.0] * 6 + [110.0] * 14)
    spy = _series(date(2026, 2, 2), [500.0] * 20)
    history = {
        FiscalQuarter(2026, 1): {"surprise_pct": 5.0, "announced": "2026-02-09T16:05:00-05:00"},  # after Monday's close
        FiscalQuarter(2025, 4): {"surprise_pct": -2.0, "announced": "2026-02-10T07:00:00-05:00"},  # before Tuesday's open
    }
    result = earnings_reactions(history, stock, spy)
    before, after = result["reports"]  # newest first
    assert before["timing"] == "before_open" and before["excess_1d_pct"] == 10.0  # Tuesday vs Monday
    assert after["timing"] == "after_close" and after["excess_1d_pct"] == 10.0  # Tuesday vs Monday too
    assert result["summary"]["beats"] == 1 and result["summary"]["beats_followed_by_rise"] == 1
    assert result["summary"]["mean_excess_1d_after_miss_pct"] == 10.0


def test_reactions_skip_reports_without_a_time_or_without_prices():
    history = {FiscalQuarter(2026, 1): {"surprise_pct": 1.0}}
    assert earnings_reactions(history, _series(date(2026, 1, 5), [1.0] * 30), None) == {"reports": [], "summary": None}
    assert earnings_reactions({}, None, None)["reports"] == []


def test_reverse_dcf_recovers_the_growth_it_was_built_with():
    value = _present_value(100, 0.12, 0.09, 0.03, 10)
    assert abs(solve_growth(100, value, 0.09) - 0.12) < 1e-6
    assert solve_growth(-5, value, 0.09) is None


def test_implied_growth_on_two_cash_flow_bases():
    health = {"periods": [{"label": "FY24", "ratios": {"revenue": 100e9, "fcf_margin_pct": 20}},
                          {"label": "FY25", "ratios": {"revenue": 120e9, "fcf_margin_pct": 25}}]}
    assert last_fiscal_fcf(health) == (30e9, "FY25")
    result = implied_growth({"market_cap_usd": 900e9, "beta": 1.1},
                            {"free_cashflow_ttm_usd": -2e9, "total_debt_usd": 20e9, "cash_usd": 70e9}, health)
    ttm, fy = result["bases"]
    assert result["available"] and result["enterprise_value_usd"] == 850e9 and result["discount_rate_pct"] == 9.8
    assert ttm["reason"] == "negative_fcf" and fy["basis"] == "FY25"
    assert fy["at_rate_minus_1_pct"] < fy["implied_fcf_growth_pct"] < fy["at_rate_plus_1_pct"]
    assert implied_growth({"market_cap_usd": 1e9}, {}, {"financial_sector": True})["reason"] == "financial_sector"
