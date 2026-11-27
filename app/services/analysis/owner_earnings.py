"""Owner earnings and buybacks: the test of Michael Burry's second argument (Nov. 2025). Nvidia spent $112.5 billion
on buybacks since 2018 and its share count still rose, so (he argues) the buybacks only offset the shares given to
employees, and the profit left for the shareholders is about half the reported one. Nvidia disputed the figure ($91
billion) and the method.

Per fiscal year, from the Yahoo statements (split-adjusted share counts) and the price history; the tax a company pays
for its employees when their shares vest (net share settlement) comes from the SEC annual reports, where the company
tags it (Alphabet and Amazon do not):
- free cash flow (FCF), stock-based compensation (SBC: the expense at the value on the grant date) and its share of
  FCF;
- buybacks, the employee tax payments, the cash received for new shares (options, offerings) and the share count;
- the market cost of the shares given to employees: what the company spent on its own shares, minus the cash it
  received for new ones, minus what actually shrank the share count (the net shares retired × the year's average
  price). When the count rose, every buyback dollar went to employees' shares, and the extra shares add to the cost;
- the share of buyback money that only offset the employees' shares;
- two owner earnings: FCF − SBC (the usual adjustment) and FCF − the market cost (Burry's view: when the stock rose
  after the grant, the expense understates what the shares cost).
Estimates, not reported figures: buybacks happen at prices other than the yearly average, and shares issued in
small acquisitions or debt conversions count here as employees' shares (a year with the count up more than 10% is
left out of the cost).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

YEARS = 3  # Yahoo gives 4 year-end share counts: 3 yearly changes
OFFSET_FLAG = 50.0  # % of the buyback money that only offset employees' shares
DILUTION_FLAG = 1.0  # % a year: a share count rising faster than this
COST_FLAG = 1.5  # market cost of the employees' shares / SBC expense
SBC_FLAG = 25.0  # SBC as % of FCF
# a yearly share count up more than 10% (an acquisition paid in shares, an offering: Broadcom's VMware year, +13%) or
# down more than 40% (a reverse split Yahoo did not restate): not compensation, that year's cost is left out
ISSUE_GUARD = 0.10
SPLIT_GUARD = 0.4
MATCH_DAYS = 20  # SEC and Yahoo year ends differ by a few days for 52/53-week fiscal years (Nvidia)
MIN_DAYS = 100  # trading days with a price, for the year's average

FLOWS = {
    "fcf": ("Free Cash Flow",),
    "sbc": ("Stock Based Compensation",),
    "buybacks": ("Repurchase Of Capital Stock", "Common Stock Payments"),
    "dividends": ("Cash Dividends Paid", "Common Stock Dividend Paid"),
}
PROCEEDS = ("Proceeds From Stock Option Exercised", "Common Stock Issuance")  # separate Yahoo lines: summed
SHARES = ("Ordinary Shares Number", "Share Issued")


def _values(frame: Any, names: tuple[str, ...]) -> dict[date, float]:
    if frame is None or getattr(frame, "empty", True):
        return {}
    for name in names:
        if name in frame.index:
            values = {col.date(): float(v) for col, v in frame.loc[name].items()
                      if hasattr(col, "date") and v is not None and v == v}  # NaN → left out
            if values:
                return values
    return {}


def yearly_flows(balance: Any, cashflow: Any) -> list[dict[str, Any]]:
    """The Yahoo lines this analysis needs, per fiscal year, latest first (plain numbers: saved with the analysis)."""
    lines = {key: _values(cashflow, names) for key, names in FLOWS.items()}
    proceeds = [_values(cashflow, (name,)) for name in PROCEEDS]
    shares = _values(balance, SHARES)
    rows = []
    for end in sorted(set(shares) | set(lines["fcf"]) | set(lines["buybacks"]), reverse=True):
        row: dict[str, Any] = {"end": end.isoformat(), "shares": shares.get(end)}
        row.update({key: lines[key].get(end) for key in FLOWS})
        found = [p[end] for p in proceeds if end in p]
        row["proceeds"] = sum(found) if found else None
        if any(v is not None for k, v in row.items() if k != "end"):
            rows.append(row)
    return rows


def _average_price(dates: list[date], closes: list[float], start: date, end: date) -> float | None:
    """The average close of the fiscal year (start, end]; None when the history does not cover it."""
    if not dates or dates[0] > start + timedelta(days=10):
        return None
    inside = [p for d, p in zip(dates, closes) if start < d <= end and p]
    return sum(inside) / len(inside) if len(inside) >= MIN_DAYS else None


def _withheld(withholding: dict[str, float] | None, end: date) -> float | None:
    best: tuple[int, float] | None = None
    for key, value in (withholding or {}).items():
        try:
            gap = abs((date.fromisoformat(key) - end).days)
        except ValueError:
            continue
        if gap <= MATCH_DAYS and (best is None or gap < best[0]):
            best = (gap, abs(value))
    return best[1] if best else None


def _pct(a: float | None, b: float | None, digits: int = 1) -> float | None:
    return round(a / b * 100, digits) if a is not None and b else None


def _sum(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) if known and len(known) == len(values) else None


def owner_earnings(flows: list[dict[str, Any]] | None, withholding: dict[str, float] | None,
                   prices: dict[str, list] | None, market_cap: float | None = None,
                   financial_sector: bool = False) -> dict[str, Any]:
    flows = [f for f in flows or [] if f.get("end")]
    prices = prices or {}
    dates = [date.fromisoformat(d) for d in prices.get("dates") or []]
    closes = list(prices.get("prices") or [])
    years = []
    for i, row in enumerate(flows[:YEARS]):
        previous = flows[i + 1] if i + 1 < len(flows) else None
        if previous is None:
            break
        end, start = date.fromisoformat(row["end"]), date.fromisoformat(previous["end"])
        shares_end, shares_start = row.get("shares"), previous.get("shares")
        change = shares_end / shares_start - 1 if shares_end and shares_start else None
        suspect = change is not None and (change > ISSUE_GUARD or change < -SPLIT_GUARD)
        buybacks = abs(row["buybacks"]) if row.get("buybacks") is not None else 0.0
        withheld = _withheld(withholding, end)
        proceeds = row.get("proceeds") or 0.0
        if proceeds < 0:
            # Yahoo files Alphabet's "net payments related to stock-based award activities" (the tax it pays for its
            # employees, net of what they pay in) as negative option proceeds: the same cash as the SEC line
            withheld = withheld if withheld is not None else -proceeds
            proceeds = 0.0
        average = _average_price(dates, closes, start, end)
        fcf = None if financial_sector else row.get("fcf")  # banks: cash flow is not a business measure
        sbc = abs(row["sbc"]) if row.get("sbc") is not None else None
        cost = offset = None
        if change is not None and not suspect and average:
            retired = shares_start - shares_end  # positive: the count fell
            cost = max(0.0, buybacks + (withheld or 0.0) - proceeds - retired * average)
            if buybacks:
                offset = buybacks if retired <= 0 else min(buybacks, max(0.0, buybacks - retired * average))
        years.append({
            "fiscal_year_end": row["end"],
            "fcf_usd": fcf,
            "sbc_usd": sbc,
            "sbc_pct_fcf": _pct(sbc, fcf) if (fcf or 0) > 0 else None,
            "buybacks_usd": buybacks,
            "tax_withholding_usd": withheld,
            "new_share_cash_usd": proceeds or None,
            "dividends_usd": abs(row["dividends"]) if row.get("dividends") is not None else None,
            "shares_change_pct": round(change * 100, 2) if change is not None else None,
            "share_data_suspect": suspect,
            "average_price_usd": round(average, 2) if average else None,
            "employee_shares_cost_usd": round(cost) if cost is not None else None,
            "buyback_offset_usd": round(offset) if offset is not None else None,
            "buyback_offset_pct": _pct(offset, buybacks, 0) if offset is not None and buybacks else None,
            "owner_fcf_usd": fcf - sbc if fcf is not None and sbc is not None else None,
            "owner_fcf_market_usd": round(fcf - cost) if fcf is not None and cost is not None else None,
        })
    if not years or not any(y["buybacks_usd"] or y["sbc_usd"] for y in years):
        return {"available": False}

    known = [y for y in years if y["employee_shares_cost_usd"] is not None]
    window = known or years
    fcf = _sum([y["fcf_usd"] for y in window])
    sbc = _sum([y["sbc_usd"] for y in window])
    buybacks = sum(y["buybacks_usd"] for y in window)
    cost = _sum([y["employee_shares_cost_usd"] for y in known]) if known else None
    offset = _sum([y["buyback_offset_usd"] for y in known if y["buybacks_usd"]]) if known else None
    changes = [y["shares_change_pct"] for y in window if y["shares_change_pct"] is not None and not y["share_data_suspect"]]
    compound = None
    if changes:
        growth = 1.0
        for c in changes:
            growth *= 1 + c / 100
        compound = (growth - 1) * 100
    withheld = [y["tax_withholding_usd"] for y in window if y["tax_withholding_usd"] is not None]
    total = {
        "years": len(window),
        "from": window[-1]["fiscal_year_end"], "to": window[0]["fiscal_year_end"],
        "fcf_usd": fcf, "sbc_usd": sbc, "buybacks_usd": buybacks,
        "tax_withholding_usd": sum(withheld) if withheld else None,
        "employee_shares_cost_usd": cost,
        "buyback_offset_pct": _pct(offset, buybacks, 0) if offset is not None and buybacks else None,
        "shares_change_pct": round(compound, 2) if compound is not None else None,
        "sbc_pct_fcf": _pct(sbc, fcf) if (fcf or 0) > 0 else None,
        "cost_to_sbc": round(cost / sbc, 2) if cost is not None and sbc else None,
        "owner_fcf_usd": fcf - sbc if fcf is not None and sbc is not None else None,
        "owner_fcf_market_usd": fcf - cost if fcf is not None and cost is not None else None,
    }
    total["owner_fcf_pct_of_fcf"] = _pct(total["owner_fcf_usd"], fcf) if (fcf or 0) > 0 else None
    total["owner_fcf_market_pct_of_fcf"] = _pct(total["owner_fcf_market_usd"], fcf) if (fcf or 0) > 0 else None

    latest = years[0]
    yields = {}
    if market_cap and latest["fcf_usd"] is not None:
        yields = {"fcf_yield_pct": _pct(latest["fcf_usd"], market_cap, 2),
                  "owner_fcf_market_yield_pct": _pct(latest["owner_fcf_market_usd"], market_cap, 2)}

    flags = []
    if total["buyback_offset_pct"] is not None and total["buyback_offset_pct"] >= OFFSET_FLAG:
        flags.append("buybacks_offset_dilution")
    if compound is not None and changes and compound / len(changes) > DILUTION_FLAG:
        flags.append("share_count_rising")
    if total["cost_to_sbc"] is not None and total["cost_to_sbc"] >= COST_FLAG:
        flags.append("cost_above_expense")
    if sbc and ((total["sbc_pct_fcf"] or 0) >= SBC_FLAG or (fcf is not None and fcf <= 0)):
        flags.append("sbc_heavy")
    return {
        "available": True,
        "years": years,
        "total": total,
        "yields": yields,
        "flags": flags,
        "tax_withholding_known": bool(withheld),
        "share_data_suspect": any(y["share_data_suspect"] for y in years),
    }
