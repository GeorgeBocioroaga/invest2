"""Date yfinance pentru analiză: profil, EPS realizat vs. estimat, estimări forward, valori realizate.

Ce oferă gratuit yfinance (verificat):
- EPS ajustat realizat vs. consens + surpriză: ~4 trimestre (earnings_history) sau mai multe
  prin get_earnings_dates (necesită lxml)
- Estimări de consens forward: doar trimestrul curent (0q), următorul (+1q) și anual (0y, +1y),
  pentru EPS și venituri
- Valori realizate: venituri, profit brut, OCF pe ~5 trimestre
"""

from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any

import yfinance as yf

from app.services.analysis.analysts import build_analyst_view
from app.services.analysis.capex_depreciation import capex_depreciation
from app.services.analysis.financial_health import analyze_financial_health
from app.services.analysis.owner_earnings import yearly_flows
from app.services.analysis.holders import build_holders_view
from app.services.analysis.insiders import parse_yahoo_transactions
from app.services.analysis.quarters import FiscalQuarter, fiscal_quarter, fy_end_month_from_epoch, quarter_end_date

logger = logging.getLogger(__name__)


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(result) or math.isinf(result) else result


def reported_quarter(announce: date, fy_end_month: int) -> FiscalQuarter:
    """Trimestrul raportat la data anunțului = ultimul trimestru încheiat cu ≥ 5 zile înainte."""
    candidate = fiscal_quarter(announce, fy_end_month)
    for step in range(3):
        fq = candidate.shift(-step)
        if quarter_end_date(fq, fy_end_month) <= announce - timedelta(days=5):
            return fq
    return candidate.shift(-1)


def _eps_history(ticker: yf.Ticker, fy_end_month: int) -> dict[FiscalQuarter, dict[str, float | None]]:
    history: dict[FiscalQuarter, dict[str, float | None]] = {}
    try:
        dates = ticker.get_earnings_dates(limit=16)
    except Exception as exc:
        logger.info("earnings_dates_unavailable", extra={"error": str(exc)})
        dates = None
    if dates is not None and not getattr(dates, "empty", True):
        for idx, row in dates.iterrows():
            actual = _num(row.get("Reported EPS"))
            if actual is None or not hasattr(idx, "date"):
                continue
            fq = reported_quarter(idx.date(), fy_end_month)
            surprise = _num(row.get("Surprise(%)"))
            # the announcement time (with its time zone): before the open or after the close (valuation_signals)
            history[fq] = {"actual": actual, "estimate": _num(row.get("EPS Estimate")), "surprise_pct": surprise,
                           "announced": idx.isoformat()}

    try:
        eh = ticker.earnings_history
    except Exception:
        eh = None
    if eh is not None and not getattr(eh, "empty", True):
        for idx, row in eh.iterrows():
            if not hasattr(idx, "date"):
                continue
            fq = fiscal_quarter(idx.date(), fy_end_month)
            surprise = _num(row.get("surprisePercent"))
            history.setdefault(fq, {
                "actual": _num(row.get("epsActual")),
                "estimate": _num(row.get("epsEstimate")),
                "surprise_pct": surprise * 100 if surprise is not None else None,
            })
    return history


def _estimate_table(frame: Any) -> dict[str, dict[str, float | None]]:
    if frame is None or getattr(frame, "empty", True):
        return {}
    table = {}
    for period, row in frame.iterrows():
        table[str(period)] = {
            "avg": _num(row.get("avg")),
            "low": _num(row.get("low")),
            "high": _num(row.get("high")),
            "analysts": _num(row.get("numberOfAnalysts")),
            "year_ago": _num(row.get("yearAgoEps", row.get("yearAgoRevenue"))),
        }
    return table


def _statement_row(frame: Any, names: tuple[str, ...], fy_end_month: int) -> dict[FiscalQuarter, float]:
    if frame is None or getattr(frame, "empty", True):
        return {}
    for name in names:
        if name in frame.index:
            series = frame.loc[name]
            return {
                fiscal_quarter(col.date(), fy_end_month): value
                for col, raw in series.items()
                if hasattr(col, "date") and (value := _num(raw)) is not None
            }
    return {}


def _guard(name: str, fn: Any, default: Any) -> Any:
    """O secțiune care eșuează (date lipsă, format schimbat) nu trebuie să blocheze toată analiza."""
    try:
        return fn()
    except Exception as exc:
        logger.warning("analysis_section_failed", extra={"section": name, "error": str(exc)})
        return default


def _frame_to_dict(frame: Any) -> dict[str, dict[str, float | None]]:
    """DataFrame yfinance (perioade × coloane numerice) → dict simplu, fără coloana de monedă."""
    if frame is None or getattr(frame, "empty", True):
        return {}
    return {
        str(period): {str(col): _num(value) for col, value in row.items() if col != "currency"}
        for period, row in frame.iterrows()
    }


def _pct(value: Any) -> float | None:
    number = _num(value)
    return round(number * 100, 2) if number is not None else None


def ratios_from_info(info: dict[str, Any]) -> dict[str, float | None]:
    """Indicatorii de evaluare și sănătate financiară (procentele sunt deja ×100)."""
    ebitda, debt, cash = _num(info.get("ebitda")), _num(info.get("totalDebt")), _num(info.get("totalCash"))
    trailing_eps, forward_eps = _num(info.get("trailingEps")), _num(info.get("forwardEps"))
    return {
        "pret_usd": _num(info.get("regularMarketPrice") or info.get("currentPrice")),
        "capitalizare_usd": _num(info.get("marketCap")),
        "valoare_intreprindere_usd": _num(info.get("enterpriseValue")),
        "maxim_52_sapt_usd": _num(info.get("fiftyTwoWeekHigh")),
        "minim_52_sapt_usd": _num(info.get("fiftyTwoWeekLow")),
        "variatie_52_sapt_pct": _pct(info.get("52WeekChange")),
        "variatie_52_sapt_sp500_pct": _pct(info.get("SandP52WeekChange")),
        "pe_trailing": _num(info.get("trailingPE")),
        "pe_forward": _num(info.get("forwardPE")),
        "peg": _num(info.get("trailingPegRatio") or info.get("pegRatio")),
        "ev_ebitda": _num(info.get("enterpriseToEbitda")),
        "eps_trailing_usd": trailing_eps,
        "eps_forward_12l_usd": forward_eps,
        "crestere_eps_forward_vs_trailing_pct": (round((forward_eps / trailing_eps - 1) * 100, 2)
                                                 if forward_eps and trailing_eps and trailing_eps > 0 else None),
        "marja_bruta_ttm_pct": _pct(info.get("grossMargins")),
        "marja_operationala_ttm_pct": _pct(info.get("operatingMargins")),
        "marja_neta_ttm_pct": _pct(info.get("profitMargins")),
        "roe_pct": _pct(info.get("returnOnEquity")),
        "crestere_venituri_yoy_pct": _pct(info.get("revenueGrowth")),
        "crestere_profit_yoy_pct": _pct(info.get("earningsGrowth")),
        "venituri_ttm_usd": _num(info.get("totalRevenue")),
        "ebitda_ttm_usd": ebitda,
        "cashflow_operational_ttm_usd": _num(info.get("operatingCashflow")),
        "free_cashflow_ttm_usd": _num(info.get("freeCashflow")),
        "datorie_totala_usd": debt,
        "numerar_usd": cash,
        "datorie_neta_pe_ebitda": round((debt - cash) / ebitda, 2) if debt is not None and cash is not None and ebitda else None,
        "debt_to_equity_pct": _num(info.get("debtToEquity")),
        "current_ratio": _num(info.get("currentRatio")),
        "beta": _num(info.get("beta")),
        "randament_dividend_pct": _num(info.get("dividendYield")),
        "tinta_analisti_minima_usd": _num(info.get("targetLowPrice")),
        "tinta_analisti_mediana_usd": _num(info.get("targetMedianPrice")),
        "tinta_analisti_medie_usd": _num(info.get("targetMeanPrice")),
        "tinta_analisti_maxima_usd": _num(info.get("targetHighPrice")),
        "numar_analisti": _num(info.get("numberOfAnalystOpinions")),
        "recomandare_medie_1_5": _num(info.get("recommendationMean")),
    }


PEER_FIELDS = ("pe_forward", "pe_trailing", "peg", "ev_ebitda", "crestere_venituri_yoy_pct",
               "crestere_eps_forward_vs_trailing_pct", "marja_bruta_ttm_pct", "marja_operationala_ttm_pct",
               "capitalizare_usd")


PEER_WORKERS = 5


def fetch_peers(industry_key: str | None, symbol: str, limit: int = 5) -> list[dict[str, Any]]:
    """Cei mai mari competitori din aceeași industrie Yahoo, cu indicatorii lor (verificați, din yfinance)."""
    if not industry_key:
        return []
    from app.services.finance_provider import fetch_info  # cache comun cu restul aplicației

    try:
        top = yf.Industry(industry_key).top_companies
    except Exception as exc:
        logger.info("industry_peers_unavailable", extra={"industry": industry_key, "error": str(exc)})
        return []
    if top is None or getattr(top, "empty", True):
        return []
    def ratios(peer_symbol: str) -> dict[str, Any] | None:
        try:
            return ratios_from_info(fetch_info(peer_symbol))
        except Exception:
            return None

    candidates = [str(s) for s in top.index if str(s).upper() != symbol.upper()]
    peers: list[dict[str, Any]] = []
    # WP-02 (F-14): `limit` lookups at a time in parallel, in Yahoo's order, until `limit` peers have a P/E
    with ThreadPoolExecutor(max_workers=PEER_WORKERS) as pool:
        for start in range(0, len(candidates), limit):
            batch = candidates[start:start + limit]
            for peer_symbol, found in zip(batch, pool.map(ratios, batch)):
                if not found or (found.get("pe_forward") is None and found.get("pe_trailing") is None):
                    continue
                peers.append({"simbol": peer_symbol, **{k: found.get(k) for k in PEER_FIELDS}})
                if len(peers) >= limit:
                    return peers
    return peers


def peer_medians(peers: list[dict[str, Any]]) -> dict[str, float | None]:
    medians: dict[str, float | None] = {}
    for field in PEER_FIELDS:
        values = sorted(p[field] for p in peers if isinstance(p.get(field), (int, float)))
        if not values:
            medians[field] = None
            continue
        mid = len(values) // 2
        medians[field] = round(values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2, 2)
    return medians


def fetch_market_data(symbol: str) -> dict[str, Any]:
    ticker = yf.Ticker(symbol)
    try:
        info = ticker.get_info() or {}
    except Exception as exc:
        raise RuntimeError(f"yfinance returned no data for {symbol}: {exc}") from exc
    if not info.get("shortName") and not info.get("longName"):
        raise RuntimeError(f"Symbol {symbol} was not found on Yahoo Finance.")

    fy_end_month = fy_end_month_from_epoch(info.get("lastFiscalYearEnd"))
    data: dict[str, Any] = {
        "fy_end_month": fy_end_month,
        "profile": {
            "name": info.get("longName") or info.get("shortName"),
            "short_name": info.get("shortName"),
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "summary": info.get("longBusinessSummary"),
            "website": info.get("website"),
            "country": info.get("country"),
            "employees": info.get("fullTimeEmployees"),
            "market_cap": _num(info.get("marketCap")),
            "price": _num(info.get("regularMarketPrice") or info.get("currentPrice")),
            "currency": info.get("financialCurrency") or info.get("currency"),
            "forward_pe": _num(info.get("forwardPE")),
            "recommendation": info.get("recommendationKey"),
            "target_mean": _num(info.get("targetMeanPrice")),
            "analysts": info.get("numberOfAnalystOpinions"),
        },
    }
    data["eps_history"] = _eps_history(ticker, fy_end_month)
    tables: dict[str, Any] = {}

    def _safe(attr: str) -> Any:
        """A yfinance table, read once per analysis (WP-02, F-14: the statements were read up to 3 times)."""
        if attr not in tables:
            try:
                tables[attr] = getattr(ticker, attr)
            except Exception as exc:
                logger.info("yfinance_attr_failed", extra={"attr": attr, "error": str(exc)})
                tables[attr] = None
        return tables[attr]

    data["eps_estimates"] = _estimate_table(_safe("earnings_estimate"))
    data["revenue_estimates"] = _estimate_table(_safe("revenue_estimate"))
    data["eps_trend"] = _frame_to_dict(_safe("eps_trend"))
    data["eps_revisions"] = _frame_to_dict(_safe("eps_revisions"))
    data["growth_estimates"] = _frame_to_dict(_safe("growth_estimates"))
    data["ratios"] = ratios_from_info(info)
    data["industry_key"] = info.get("industryKey")
    price = data["profile"]["price"]
    data["analysts"] = _guard("analysts", lambda: build_analyst_view(
        _safe("upgrades_downgrades"), _safe("recommendations"), _safe("analyst_price_targets"),
        price, info.get("numberOfAnalystOpinions")), {})
    data["financial_health"] = _guard("financial_health", lambda: analyze_financial_health(
        _safe("balance_sheet"), _safe("income_stmt"), _safe("cashflow"), _safe("quarterly_balance_sheet"),
        fy_end_month, _num(info.get("marketCap")), info.get("sector")), {"available": False})
    # deținătorii și tranzacțiile insiderilor vin din aceeași cerere Yahoo; tranzacțiile sunt doar rezerva SEC
    data["holders"] = _guard("holders", lambda: build_holders_view(
        _safe("major_holders"), _safe("institutional_holders"), _safe("mutualfund_holders")), {})
    data["insider_rows_yahoo"] = _guard("insiders_yahoo", lambda: parse_yahoo_transactions(
        _safe("insider_transactions")), [])
    income = _safe("quarterly_income_stmt")
    cashflow = _safe("quarterly_cashflow")
    # capex vs. depreciation and the implied useful life (Burry's argument on the AI cloud providers)
    data["capex_depreciation"] = _guard("capex_depreciation", lambda: capex_depreciation(
        _safe("balance_sheet"), _safe("cashflow"), _safe("income_stmt"), cashflow, symbol), {"available": False})
    # buybacks, stock compensation and the share count per year (owner_earnings: Burry's argument on Nvidia)
    data["shareholder_flows"] = _guard("shareholder_flows", lambda: yearly_flows(
        _safe("balance_sheet"), _safe("cashflow")), [])
    data["actuals"] = {
        "revenue": _statement_row(income, ("Total Revenue", "Operating Revenue"), fy_end_month),
        "gross_profit": _statement_row(income, ("Gross Profit",), fy_end_month),
        "ocf": _statement_row(cashflow, ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities"),
                              fy_end_month),
    }
    return data


# ── Proiecții derivate din estimările anuale ─────────────────────────────────

def _geometric_split(previous: float, total: float, n: int) -> list[float] | None:
    """n valori care cresc cu o rată constantă pornind de la `previous` și însumează `total`."""
    if n <= 0 or previous <= 0 or total <= 0:
        return None
    lo, hi = 0.5, 2.0

    def _sum(rate: float) -> float:
        return sum(previous * rate ** (i + 1) for i in range(n))

    if not (_sum(lo) <= total <= _sum(hi)):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        if _sum(mid) < total:
            lo = mid
        else:
            hi = mid
    rate = (lo + hi) / 2
    return [previous * rate ** (i + 1) for i in range(n)]


def derive_future_quarters(
    known: dict[FiscalQuarter, float],
    annual: dict[int, float],
    targets: list[FiscalQuarter],
) -> dict[FiscalQuarter, float]:
    """Completează trimestrele țintă lipsă din estimarea anuală a anului lor fiscal.

    known  = valori realizate + estimări de consens trimestriale existente
    annual = {an_fiscal: estimare anuală}
    Restul anului (anual − cunoscut) se împarte pe trimestrele lipsă cu o creștere
    constantă de la ultima valoare cunoscută.
    """
    derived: dict[FiscalQuarter, float] = {}
    for fiscal_year in sorted({t.fiscal_year for t in targets if t not in known}):
        total = annual.get(fiscal_year)
        if total is None:
            continue
        quarters = [FiscalQuarter(fiscal_year, q) for q in range(1, 5)]
        values = {**known, **derived}
        missing = [q for q in quarters if q not in values]
        if not missing:
            continue
        remaining = total - sum(values[q] for q in quarters if q in values)
        previous = values.get(missing[0].shift(-1))
        if previous is None:
            continue
        split = _geometric_split(previous, remaining, len(missing))
        if split is None:
            continue
        derived.update(dict(zip(missing, split)))
    return {q: v for q, v in derived.items() if q in targets}
