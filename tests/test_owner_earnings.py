"""Owner earnings and buybacks: what the shares given to employees cost (owner_earnings.py, Burry's argument)."""

import pandas as pd

from app.services.analysis.owner_earnings import owner_earnings, yearly_flows
from app.services.analysis.sec_edgar import extract_annual

YEARS = pd.to_datetime(["2026-06-30", "2025-06-30", "2024-06-30", "2023-06-30"])


def _frame(rows):
    return pd.DataFrame(rows, index=YEARS).T


def _prices(price=100.0):
    days = pd.bdate_range("2022-01-03", "2026-07-15")
    return {"dates": [d.strftime("%Y-%m-%d") for d in days], "prices": [price] * len(days)}


def _flows(shares=(99, 100, 100, 101), buybacks=(-300, -200, -100, -50), proceeds=(20, None, None, None),
           fcf=(1000, 900, 800, 700), sbc=(150, 140, 130, 120)):
    balance = _frame({"Ordinary Shares Number": list(shares)})
    cashflow = _frame({"Free Cash Flow": list(fcf), "Stock Based Compensation": list(sbc),
                       "Repurchase Of Capital Stock": list(buybacks), "Proceeds From Stock Option Exercised": list(proceeds),
                       "Cash Dividends Paid": [-10, -10, -10, -10]})
    return yearly_flows(balance, cashflow)


def test_yearly_flows_latest_first():
    flows = _flows()
    assert [f["end"] for f in flows] == ["2026-06-30", "2025-06-30", "2024-06-30", "2023-06-30"]
    assert flows[0]["shares"] == 99 and flows[0]["buybacks"] == -300 and flows[0]["proceeds"] == 20
    assert flows[1]["proceeds"] is None


def test_cost_of_employees_shares_and_buybacks_that_only_offset_them():
    # SEC year end two days before Yahoo's (52/53-week years): still matched
    result = owner_earnings(_flows(), {"2026-06-28": 50.0}, _prices(), market_cap=10_000)
    latest, middle, oldest = result["years"]
    # 2026: 300 bought back + 50 tax − 20 received − 1 share retired × $100
    assert latest["employee_shares_cost_usd"] == 230 and latest["tax_withholding_usd"] == 50
    assert latest["buyback_offset_pct"] == 67 and latest["owner_fcf_market_usd"] == 770
    # 2025: the count did not move: every buyback dollar only offset employees' shares
    assert middle["buyback_offset_pct"] == 100 and middle["employee_shares_cost_usd"] == 200
    # 2024: the buybacks shrank the count by exactly what they cost
    assert oldest["employee_shares_cost_usd"] == 0 and oldest["buyback_offset_pct"] == 0
    total = result["total"]
    assert total["buybacks_usd"] == 600 and total["employee_shares_cost_usd"] == 430
    assert total["buyback_offset_pct"] == 67 and total["owner_fcf_market_usd"] == 2270
    assert total["shares_change_pct"] == -1.98
    assert result["yields"] == {"fcf_yield_pct": 10.0, "owner_fcf_market_yield_pct": 7.7}
    assert result["flags"] == ["buybacks_offset_dilution"] and result["tax_withholding_known"]


def test_a_rising_share_count_adds_to_the_cost():
    flows = _flows(shares=(106, 104, 102, 100), buybacks=(-10, -10, -10, -10), fcf=(100, 100, 100, 100),
                   sbc=(50, 50, 50, 50))
    result = owner_earnings(flows, None, _prices())
    assert result["years"][0]["employee_shares_cost_usd"] == 190  # 10 bought back − 20 received + 2 new shares × $100
    assert result["years"][0]["buyback_offset_pct"] == 100
    assert set(result["flags"]) == {"buybacks_offset_dilution", "share_count_rising", "cost_above_expense", "sbc_heavy"}
    assert not result["tax_withholding_known"]


def test_an_acquisition_year_is_left_out():
    result = owner_earnings(_flows(shares=(120, 100, 100, 101)), None, _prices())
    assert result["years"][0]["share_data_suspect"] and result["years"][0]["employee_shares_cost_usd"] is None
    assert result["total"]["years"] == 2 and result["share_data_suspect"]


def test_negative_option_proceeds_are_the_tax_paid_for_employees():
    # Alphabet on Yahoo: "net payments related to stock-based award activities" as negative option proceeds
    result = owner_earnings(_flows(proceeds=(-40, None, None, None)), None, _prices())
    latest = result["years"][0]
    assert latest["tax_withholding_usd"] == 40 and latest["new_share_cash_usd"] is None
    assert latest["employee_shares_cost_usd"] == 300 + 40 - 100


def test_banks_have_no_free_cash_flow_here_and_no_data_is_unavailable():
    result = owner_earnings(_flows(), None, _prices(), financial_sector=True)
    assert result["years"][0]["fcf_usd"] is None and result["total"]["owner_fcf_market_usd"] is None
    assert result["years"][0]["buyback_offset_pct"] == 67
    assert owner_earnings([], None, None) == {"available": False}
    assert yearly_flows(None, pd.DataFrame()) == []


def test_without_the_price_history_there_is_no_market_cost():
    result = owner_earnings(_flows(), None, {"dates": [], "prices": []})
    assert result["total"]["employee_shares_cost_usd"] is None and result["years"][0]["owner_fcf_usd"] == 850


def test_sec_annual_values_keep_the_latest_filing_of_whole_years():
    row = {"start": "2024-07-01", "end": "2025-06-30", "form": "10-K"}
    facts = {"facts": {"us-gaap": {"PaymentsRelatedToTaxWithholdingForShareBasedCompensation": {"units": {"USD": [
        {**row, "val": 5.0e9, "filed": "2025-07-30"},
        {**row, "val": 5.4e9, "filed": "2026-07-29"},  # restated in the next annual report
        {"start": "2025-04-01", "end": "2025-06-30", "val": 1.0e9, "filed": "2025-07-30", "form": "10-K"},  # a quarter
    ]}}}}}
    assert extract_annual(facts) == {"sbc_tax_withholding": {"2025-06-30": 5.4e9}}
