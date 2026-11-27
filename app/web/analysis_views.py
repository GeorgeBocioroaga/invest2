"""The analysis page's views: a saved analysis payload → what the template shows (estimates, analysts, financial
health, insiders, holders, charts, the report with each figure marked verified / calculated / sourced / unverified,
the local model's web research). No database and no network: everything comes from the payload."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from markupsafe import Markup

from app.core.i18n import _
from app.services.analysis import quality
from app.services.analysis.financial_health import ROWS as HEALTH_ROWS
from app.services.analysis.insiders import MARKET_KINDS, insider_signals
from app.services.analysis.report import strip_citations
from app.services.analysis.verify import annotate
from app.web.charts import (
    format_metric,
    format_surprise,
    render_bar_chart,
    render_target_chart,
    surprise_stats,
)

CHART_ORDER = ("eps", "revenue", "ocf", "gross_margin", "sector_kpi")
ESTIMATE_PERIODS = ("0q", "+1q", "0y", "+1y")
INSIDER_TABLE_ROWS = 60
LOCAL_TZ = ZoneInfo("Europe/Bucharest")


def utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def local_time(value: datetime | str | None) -> str | None:
    """Data și ora în ora României: „14.11.2026, 20:05"."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return utc(value).astimezone(LOCAL_TZ).strftime("%d.%m.%Y, %H:%M")


def time_ago(value: datetime) -> str:
    hours = (datetime.now(tz=timezone.utc) - utc(value)).total_seconds() / 3600
    if hours < 1:
        return _("%(count)s min ago", count=max(1, round(hours * 60)))
    if hours < 48:
        return _("%(count)s h ago", count=round(hours))
    return _("%(count)s days ago", count=round(hours / 24))



def _change_pct(new: float | None, old: float | None) -> float | None:
    if not isinstance(new, (int, float)) or not isinstance(old, (int, float)) or old == 0:
        return None
    return (new / old - 1) * 100


def estimates_view(payload: dict) -> dict | None:
    """Estimările de consens pe perioade, cu revizii, dispersie și creșterea vs. S&P 500."""
    est = payload.get("estimates")
    if not est:
        return None
    labels = est.get("labels") or {}
    rows = []
    for period in ESTIMATE_PERIODS:
        eps = (est.get("eps") or {}).get(period) or {}
        revenue = (est.get("revenue") or {}).get(period) or {}
        if not eps and not revenue:
            continue
        trend = (est.get("trend") or {}).get(period) or {}
        revisions = (est.get("revisions") or {}).get(period) or {}
        growth = (est.get("growth") or {}).get(period) or {}
        avg = eps.get("avg")
        low, high = eps.get("low"), eps.get("high")
        index_growth = growth.get("indexTrend")
        rows.append({
            "label": labels.get(period, period),
            "kind": _("quarter") if period.endswith("q") else _("fiscal year"),
            "eps_avg": avg, "eps_low": low, "eps_high": high, "analysts": eps.get("analysts"),
            "eps_growth_pct": _change_pct(avg, eps.get("year_ago")) if (eps.get("year_ago") or 0) > 0 else None,
            "index_growth_pct": index_growth * 100 if isinstance(index_growth, (int, float)) else None,
            # dispersia mare = analiștii nu sunt de acord = incertitudine
            "dispersion_pct": (high - low) / abs(avg) * 100 if avg and low is not None and high is not None else None,
            "rev_30d_pct": _change_pct(avg, trend.get("30daysAgo")),
            "rev_90d_pct": _change_pct(avg, trend.get("90daysAgo")),
            "up_30d": revisions.get("upLast30days"), "down_30d": revisions.get("downLast30days"),
            "revenue_avg": revenue.get("avg"), "revenue_low": revenue.get("low"), "revenue_high": revenue.get("high"),
            "revenue_growth_pct": _change_pct(revenue.get("avg"), revenue.get("year_ago")),
        })
    ltg = (est.get("growth") or {}).get("LTG") or {}
    return {
        "rows": rows,
        "ltg_stock_pct": ltg["stockTrend"] * 100 if isinstance(ltg.get("stockTrend"), (int, float)) else None,
        "ltg_index_pct": ltg["indexTrend"] * 100 if isinstance(ltg.get("indexTrend"), (int, float)) else None,
    }


def analysts_view(payload: dict) -> dict | None:
    analysts = payload.get("analysts")
    if not analysts:
        return None
    actions = analysts.get("actions") or []
    consensus = analysts.get("consensus") or {}
    low, high, price = consensus.get("low"), consensus.get("high"), consensus.get("price")
    range_marks = None
    if low and high and high > low:
        span_lo, span_hi = min(low, price or low), max(high, price or high)

        def pos(value: float | None) -> float | None:
            return None if value is None else round((value - span_lo) / (span_hi - span_lo) * 100, 1)

        range_marks = {"low": pos(low), "high": pos(high), "mean": pos(consensus.get("mean")), "price": pos(price)}
    return {
        **analysts,
        "chart": render_target_chart(payload.get("price_history_1y"), actions, consensus),
        "table": actions[:25],
        "range": range_marks,
    }


def health_view(payload: dict) -> dict | None:
    """Tabelul bilanțului pe ani fiscali, cu săgeată verde/roșie după cum s-a schimbat față de anul anterior."""
    health = payload.get("financial_health")
    if not health or not health.get("available"):
        return health
    periods = health.get("periods") or []
    rows = []
    for key, label, unit, better, group in HEALTH_ROWS:
        values = [p["ratios"].get(key) for p in periods]
        if all(v is None for v in values):
            continue
        direction, quality = None, None
        last, prev = (values[-1], values[-2]) if len(values) >= 2 else (None, None)
        if isinstance(last, (int, float)) and isinstance(prev, (int, float)) and last != prev:
            direction = "up" if last > prev else "down"
            if better:  # săgeata arată sensul valorii, culoarea arată dacă schimbarea e bună
                quality = "better" if direction == better else "worse"
        rows.append({"group": group, "label": label, "cells": [format_metric(v, unit) for v in values],
                     "direction": direction, "trend": quality})
    return {**health, "labels": [p["label"] for p in periods], "rows": rows}


def insiders_view(payload: dict) -> dict | None:
    """Tranzacțiile pe piață separat de celelalte (acordări, taxe, donații), plus observațiile."""
    insiders = payload.get("insiders")
    if not insiders:
        return None
    rows = insiders.get("transactions") or []
    market = [r for r in rows if r["kind"] in MARKET_KINDS]
    other = [r for r in rows if r["kind"] not in MARKET_KINDS]
    return {
        **insiders,
        "market_rows": market[:INSIDER_TABLE_ROWS], "market_total": len(market),
        "other_rows": other[:INSIDER_TABLE_ROWS], "other_total": len(other),
        "signals": insider_signals(insiders.get("summary") or {}),
    }


def holders_view(payload: dict) -> dict | None:
    holders = payload.get("holders")
    if not holders:
        return holders  # None = analiză generată înainte de secțiune; {} = Yahoo nu are date
    breakdown = holders.get("breakdown") or {}
    bar = None
    if breakdown.get("institutions_pct") is not None:
        insiders = min(breakdown.get("insiders_pct") or 0.0, 100.0)
        institutions = min(breakdown["institutions_pct"], 100.0 - insiders)  # Yahoo depășește uneori 100%
        bar = {"insiders": insiders, "institutions": institutions, "rest": max(100.0 - insiders - institutions, 0.0)}
    return {**holders, "bar": bar}


def charts_view(payload: dict) -> list[dict]:
    charts = (payload.get("indicators") or {}).get("charts") or {}
    result = []
    for name in CHART_ORDER:
        chart = charts.get(name)
        if not chart:
            continue
        sources = {p.get("estimate_source") for p in chart["points"] if p.get("estimate") is not None}
        result.append({
            "name": name,
            "title": chart["title"],
            "svg": render_bar_chart(chart),
            "stats": surprise_stats(chart["points"]),
            "last_surprise": format_surprise(surprise_stats(chart["points"])["last"], chart.get("unit", "")),
            "sources": sorted(s for s in sources if s),
            "web_only": chart.get("web_only", False),
            "has_data": any(p.get("actual") is not None or p.get("estimate") is not None for p in chart["points"]),
        })
    return result


def report_view(payload: dict) -> dict | None:
    """Raportul cu cifrele marcate verificat/neverificat față de DATE VERIFICATE + statistici."""
    report = payload.get("report")
    if not report:
        return None
    # verified data; the numbers of the sources read; percentages derivable from two verified values
    checker, sourced, derived = quality.checkers(payload)
    totals = {"ok": 0, "calc": 0, "src": 0, "flag": 0}
    news_totals = {"ok": 0, "calc": 0, "src": 0, "flag": 0}

    def mark(text: str, bucket: dict = totals) -> Markup:
        markup, stats = annotate(strip_citations(text or ""), checker, sourced, derived)  # also older reports
        for key in bucket:
            bucket[key] += stats[key]
        return markup

    view = {
        "verdict": {axis: {**v, "reason": mark(v.get("reason", ""))} for axis, v in report["verdict"].items()},
        "summary": mark(report.get("summary", "")),
        "fundamentals": [{**f, "text": mark(f["text"])} for f in report.get("fundamentals", [])],
        "sector": [{**x, "finding": mark(x["finding"])} for x in report.get("sector", [])],
        "strengths": [{**s, "detail": mark(s["detail"])} for s in report.get("strengths", [])],
        "risks": [{**r, "detail": mark(r["detail"])} for r in report.get("risks", [])],
        # the catalysts come from the news: their figures are counted apart (outside the data, as expected)
        "catalysts": [{**c, "text": mark(c["text"], news_totals), "effect": mark(c["effect"], news_totals)}
                      for c in report.get("catalysts", [])],
        "watch": report.get("watch", []),
        "discrepancies": report.get("discrepancies", []),
        "sources": report.get("sources", []),
    }
    view["check"] = totals
    view["check_news"] = news_totals
    return view


def web_view(web: dict | None) -> dict | None:
    """Cercetarea modelului local: notele pe teme, căutările făcute și sursele (cu linkuri)."""
    if not web:
        return None
    by_id = {s["id"]: s for s in web.get("sources") or []}
    themes: dict[str, list] = {}
    for note in web.get("notes") or []:
        themes.setdefault(note["theme"], []).append({**note, "source_id": note["source"],
                                                    "source": by_id.get(note["source"])})
    usage = web.get("usage") or {}
    return {**web, "themes": themes, "by_id": by_id,
            "searches": [e for e in web.get("log") or [] if not e.get("seed")],
            "seeds": [e for e in web.get("log") or [] if e.get("seed")],
            "tokens": (usage.get("completion_tokens") or 0)}
