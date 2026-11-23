"""Analiza bilanțului: perioade, indicatori, Piotroski, Altman, Beneish — cu cifre calculate de mână."""

import pandas as pd
import pytest

from app.services.analysis.financial_health import (
    altman,
    analyze_financial_health,
    beneish,
    compute_ratios,
    frames_to_periods,
    piotroski,
)

DATES = [pd.Timestamp("2025-12-31"), pd.Timestamp("2024-12-31"), pd.Timestamp("2023-12-31")]


def _frame(rows: dict[str, list]) -> pd.DataFrame:
    return pd.DataFrame(rows, index=DATES).T  # yfinance: liniile pe rânduri, datele pe coloane


BALANCE = _frame({
    "Total Assets": [1200.0, 1000.0, 900.0],
    "Current Assets": [500.0, 400.0, 380.0],
    "Cash Cash Equivalents And Short Term Investments": [200.0, 150.0, 140.0],
    "Accounts Receivable": [120.0, 100.0, 95.0],
    "Inventory": [80.0, 70.0, 60.0],
    "Net PPE": [300.0, 280.0, 260.0],
    "Goodwill And Other Intangible Assets": [100.0, 100.0, 100.0],
    "Total Liabilities Net Minority Interest": [600.0, 550.0, 520.0],
    "Current Liabilities": [250.0, 230.0, 220.0],
    "Accounts Payable": [90.0, 80.0, 75.0],
    "Total Debt": [300.0, 320.0, 330.0],
    "Long Term Debt": [250.0, 280.0, 290.0],
    "Stockholders Equity": [600.0, 450.0, 380.0],
    "Retained Earnings": [400.0, 300.0, 240.0],
    "Ordinary Shares Number": [100.0, 102.0, 103.0],
    "Invested Capital": [900.0, 770.0, 710.0],
})
INCOME = _frame({
    "Total Revenue": [1100.0, 1000.0, 950.0],
    "Cost Of Revenue": [600.0, 580.0, 560.0],
    "Gross Profit": [500.0, 420.0, 390.0],
    "Selling General And Administration": [150.0, 140.0, 135.0],
    "EBIT": [220.0, 160.0, 140.0],
    "EBITDA": [280.0, 215.0, 190.0],
    "Interest Expense": [20.0, 22.0, 23.0],
    "Net Income": [150.0, 100.0, 90.0],
    "Net Income Continuous Operations": [150.0, 100.0, 90.0],
    "Tax Rate For Calcs": [0.2, 0.2, 0.2],
})
CASHFLOW = _frame({
    "Operating Cash Flow": [210.0, 140.0, 120.0],
    "Capital Expenditure": [-60.0, -50.0, -45.0],
    "Free Cash Flow": [150.0, 90.0, 75.0],
    "Stock Based Compensation": [22.0, 20.0, 18.0],
    "Repurchase Of Capital Stock": [-40.0, -30.0, -10.0],
    "Cash Dividends Paid": [-25.0, -20.0, -18.0],
    "Depreciation": [60.0, 55.0, 50.0],
})


def _periods():
    return frames_to_periods([BALANCE, INCOME, CASHFLOW], fy_end_month=12)


def test_frames_to_periods_sorted_and_merged():
    periods = _periods()
    assert [p["label"] for p in periods] == ["FY23", "FY24", "FY25"]
    latest = periods[-1]
    assert latest["total_assets"] == 1200 and latest["revenue"] == 1100 and latest["ocf"] == 210


def test_compute_ratios_against_hand_calculation():
    p = _periods()
    r = compute_ratios(p[-1], p[-2])
    assert r["current_ratio"] == pytest.approx(2.0)                    # 500 / 250
    assert r["quick_ratio"] == pytest.approx(1.68)                     # (500 − 80) / 250
    assert r["debt_to_equity"] == pytest.approx(0.5)                   # 300 / 600
    assert r["net_debt"] == pytest.approx(100.0)                       # 300 − 200
    assert r["net_debt_to_ebitda"] == pytest.approx(0.36, abs=0.01)    # 100 / 280
    assert r["interest_coverage"] == pytest.approx(11.0)               # 220 / 20
    assert r["roe_pct"] == pytest.approx(28.57, abs=0.01)              # 150 / avg(600, 450)
    assert r["roic_pct"] == pytest.approx(21.08, abs=0.01)             # 220·0,8 / avg(900, 770) = 176 / 835
    assert r["accruals_pct"] == pytest.approx(-5.45, abs=0.01)         # (150 − 210) / avg(1200, 1000)
    assert r["dso"] == pytest.approx(39.82, abs=0.01)                  # 120 / 1100 · 365
    assert r["ccc"] == pytest.approx(39.82 + 48.67 - 54.75, abs=0.05)  # DSO + DIO − DPO
    assert r["shares_change_pct"] == pytest.approx(-1.96, abs=0.01)    # 100 / 102 − 1
    assert r["fcf_conversion_pct"] == pytest.approx(100.0)             # 150 / 150
    assert r["buybacks"] == 40.0 and r["dividends"] == 25.0


def test_piotroski_all_nine_criteria():
    p = _periods()
    result = piotroski(p[-1], p[-2], p[-3])
    by_name = {c["name"]: c["ok"] for c in result["criteria"]}
    assert result["evaluated"] == 9
    assert by_name["Positive ROA"] is True
    assert by_name["Rising ROA"] is True                  # 150/1000 = 15% vs 100/900 = 11,1%
    assert by_name["Cash flow above net income (low accruals)"] is True
    assert by_name["Falling long-term leverage"] is True
    assert by_name["Rising current ratio"] is True  # 2,0 vs 1,74
    assert by_name["No new share issuance"] is True     # 100 < 102
    assert by_name["Rising gross margin"] is True          # 45,5% vs 42%
    assert by_name["Rising asset turnover"] is False   # 1100/1000 = 1,10 < 1000/900 = 1,11
    assert result["score"] == 8 and result["verdict"] == "strong"


def test_piotroski_marks_missing_data_as_not_evaluated():
    p = _periods()
    current = {k: v for k, v in p[-1].items() if k != "gross_profit"}
    result = piotroski(current, p[-2], p[-3])
    assert result["evaluated"] == 8 and result["verdict"] == "partial (incomplete data)"


def test_altman_original_and_non_manufacturing():
    t = _periods()[-1]
    result = altman(t, market_cap=3000.0, sector="Technology")
    x1, x2, x3, x5 = 250 / 1200, 400 / 1200, 220 / 1200, 1100 / 1200
    expected_z = 1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * (3000 / 600) + 1.0 * x5
    expected_z2 = 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * (600 / 600)
    assert result["z"] == pytest.approx(expected_z, abs=0.01)
    assert result["z2"] == pytest.approx(expected_z2, abs=0.01)
    assert result["primary"] == "z2" and result["zone2"] == "safe"
    assert altman(t, 3000.0, "Industrials")["primary"] == "z"
    assert altman(t, 3000.0, "Financial Services")["applicable"] is False


def test_beneish_matches_formula():
    p = _periods()
    t, t1 = p[-1], p[-2]
    result = beneish(t, t1, "Technology")
    dsri = (120 / 1100) / (100 / 1000)
    gmi = (420 / 1000) / (500 / 1100)
    aqi = (1 - (500 + 300) / 1200) / (1 - (400 + 280) / 1000)
    sgi = 1100 / 1000
    depi = (55 / (280 + 55)) / (60 / (300 + 60))
    sgai = (150 / 1100) / (140 / 1000)
    lvgi = ((250 + 250) / 1200) / ((230 + 280) / 1000)
    tata = (150 - 210) / 1200
    expected = (-4.84 + 0.92 * dsri + 0.528 * gmi + 0.404 * aqi + 0.892 * sgi + 0.115 * depi
                - 0.172 * sgai + 4.679 * tata - 0.327 * lvgi)
    assert result["m"] == pytest.approx(expected, abs=0.01)
    assert result["flag"] is (expected > -1.78)
    assert result["indices"]["SGI"] == pytest.approx(1.1)


def test_beneish_reports_missing_inputs():
    p = _periods()
    t = {k: v for k, v in p[-1].items() if k != "sga"}
    result = beneish(t, p[-2], "Technology")
    assert result["m"] is None and result["missing"] == ["sga"]


def test_analyze_financial_health_end_to_end():
    quarterly = pd.DataFrame({
        "Cash Cash Equivalents And Short Term Investments": [210.0, 205.0],
        "Total Debt": [290.0, 300.0], "Stockholders Equity": [620.0, 600.0],
        "Current Assets": [520.0, 500.0], "Current Liabilities": [255.0, 250.0], "Total Assets": [1220.0, 1200.0],
    }, index=[pd.Timestamp("2026-03-31"), pd.Timestamp("2025-12-31")]).T
    result = analyze_financial_health(BALANCE, INCOME, CASHFLOW, quarterly, 12, 3000.0, "Technology")
    assert result["available"] and result["latest_label"] == "FY25"
    assert [q["label"] for q in result["quarters"]] == ["Q4 FY25", "Q1 FY26"]
    assert result["quarters"][-1]["net_debt"] == pytest.approx(80.0)
    assert result["scores"]["piotroski"]["score"] == 8
    assert analyze_financial_health(None, None, None, None, 12, None, None) == {"available": False}
