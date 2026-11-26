"""Capex vs. depreciation, the implied useful life and the 3-year scenario (capex_depreciation.py)."""

import pandas as pd

from app.services.analysis.capex_depreciation import capex_depreciation

YEARS = pd.to_datetime(["2026-06-30", "2025-06-30", "2024-06-30", "2023-06-30"])
QUARTERS = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31"])


def _frame(rows, columns=YEARS):
    return pd.DataFrame({k: v for k, v in rows.items()}, index=columns).T


def _statements(dep=(40, 30, 21, 14), capex=(-120, -65, -45, -28), gross=(460, 320, 230, 180)):
    balance = _frame({"Gross PPE": list(gross), "Land And Improvements": [10] * 4,
                      "Buildings And Improvements": [180, 140, 95, 70], "Construction In Progress": [20, 10, 5, 5],
                      "Accumulated Depreciation": [-120, -95, -76, -68], "Machinery Furniture Equipment": [220, 140, 100, 80]})
    cashflow = _frame({"Capital Expenditure": list(capex), "Depreciation And Amortization": list(dep),
                       "Operating Cash Flow": [140, 130, 120, 90]})
    income = _frame({"Total Revenue": [330, 280, 245, 210], "Pretax Income": [160, 130, 110, 90],
                     "Diluted Average Shares": [7.5, 7.5, 7.5, 7.5]})
    quarterly = _frame({"Capital Expenditure": [-40, -36, -31, -30], "Depreciation And Amortization": [12, 11, 10, 9]},
                       QUARTERS)
    return balance, cashflow, income, quarterly


def test_ratios_life_and_flags():
    result = capex_depreciation(*_statements(), symbol="MSFT")
    latest = result["years"][0]
    assert latest["capex_pct_revenue"] == 36.4 and latest["capex_to_depreciation"] == 3.0
    # depreciable base: 460-10-20 = 430 and 320-10-10 = 300, average 365 / 40
    assert latest["implied_useful_life_years"] == 9.1
    assert result["ttm"]["capex_to_depreciation"] == 3.26  # (40+36+31+30) / (12+11+10+9)
    assert "depreciation_wave" in result["flags"] and "young_assets" in result["flags"]


def test_scenarios_use_the_disclosed_life():
    result = capex_depreciation(*_statements(), symbol="AMZN")  # Amazon discloses 5 years
    sc = result["scenario"]
    assert sc["company_life_years"] == 5.0 and sc["company_life_known"]
    step = 1 / 3 - 1 / 5
    # realistic: half of the last 3 years' capex (120 + 65 + 45) are servers
    assert sc["realistic"]["servers_bought_usd"] == 115
    assert abs(sc["realistic"]["extra_depreciation_usd"] - round(115 * step)) <= 1
    # upper bound: the whole equipment line (gross minus land, buildings, construction)
    upper = sc["upper_bound"]
    assert upper["equipment_gross_usd"] == 460 - 10 - 180 - 20
    assert upper["pct_of_pretax_income"] == round(250 * step / 160 * 100, 1)
    assert result["policy_changes"] == ["part of the servers: 6 → 5 years (2025), the only shortening"]
    unknown = capex_depreciation(*_statements(), symbol="XYZ")
    assert unknown["scenario"]["company_life_years"] == 6.0 and not unknown["scenario"]["company_life_known"]
    assert unknown["policy_changes"] == []


def test_lengthening_life_is_flagged_only_with_rising_capex():
    # depreciation grows slower than the base: the implied life lengthens
    result = capex_depreciation(*_statements(dep=(30, 30, 30, 30)), symbol="MSFT")
    assert "life_lengthening" in result["flags"]


def test_no_property_data():
    assert capex_depreciation(pd.DataFrame(), pd.DataFrame(), pd.DataFrame()) == {"available": False}
    assert capex_depreciation(None, None, None) == {"available": False}


def test_years_without_construction_in_progress_are_not_compared():
    balance, cashflow, income, quarterly = _statements(dep=(30, 30, 30, 30))
    balance.loc["Construction In Progress"] = [None, None, 5, 5]  # Yahoo dropped the line for the recent years
    result = capex_depreciation(balance, cashflow, income, quarterly, "MSFT")
    assert result["construction_gaps"] and not result["years"][0]["construction_known"]
    assert "life_lengthening" not in result["flags"]  # 2026 (no line) vs 2024 (with it): not comparable


def test_a_stray_percent_in_a_translation_never_breaks_the_page():
    from app.core.i18n import gettext

    # "% d" in Romanian is a format code; the English fallback has one too ("% f"): text shown unformatted, no error
    assert gettext("rents down 60–75% from the peak, %(n)s years", n=6).startswith("rents down")
    assert gettext("%(n)s years", n=6) == "6 years"
