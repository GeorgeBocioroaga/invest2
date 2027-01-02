"""The detectors of the alert engine (WP-09): pure functions from what is already known about a company to the events
worth an alert. No AI, no database, no network. Each event has a key made only of its own facts, so the same event
found again gives the same key (uq_market_alerts_event_key) and no second alert."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from app.services.alert_types import AlertDraft, SymbolContext
from app.services.analysis import watch
from app.services.analysis.insiders import BIG_SALE_PCT, CLUSTER_BUYERS, CLUSTER_DAYS, RECENT_DAYS, build_insider_view
from app.services.factor_score import number
from app.services.finance_provider import snapshot_to_dict
from app.services.insider_scoring import EXECUTIVE_BUY_USD, MASSIVE_SALES_USD, cluster_size
from app.services.revision_scoring import compute_revision_score
from app.services.sec_client import ARCHIVE_URL
from app.services.thesis_rules import load_rules
from app.services.verified_overlay import tables_day

FILING_DAYS = 14
EARNINGS_AHEAD_DAYS = 5
EARNINGS_REPORTED_DAYS = 7
REVISION_PCT = 5.0
PERIODIC_FORMS = {"10-Q": "10-Q filed on %(date)s: quarterly report", "10-K": "10-K filed on %(date)s: annual report",
                  "20-F": "20-F filed on %(date)s: annual report of a foreign company",
                  "40-F": "40-F filed on %(date)s: annual report of a Canadian company",
                  "6-K": "6-K filed on %(date)s: report of a foreign company"}
IMPORTANT_ITEMS = {"2.02": "8-K filed on %(date)s: quarterly results (item 2.02)",
                   "1.01": "8-K filed on %(date)s: major agreement (item 1.01)",
                   "5.02": "8-K filed on %(date)s: change in management or the board (item 5.02)"}


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


# ── SEC filings ──────────────────────────────────────────────────────────────

def _filing(form: str, items: str) -> tuple[str, str, dict[str, Any]] | None:
    """(severity, text, params) of a filing worth an alert."""
    if form in PERIODIC_FORMS:
        return "high", PERIODIC_FORMS[form], {}
    if form != "8-K":
        return None
    listed = [item.strip() for item in items.split(",") if item.strip()]
    for item, text in IMPORTANT_ITEMS.items():
        if item in listed:
            return "high", text, {}
    if not listed:
        return "info", "8-K filed on %(date)s", {}
    return "info", "8-K filed on %(date)s: items %(items)s", {"items": ", ".join(listed)}


def sec_filings(symbol: str, cik: int, submissions: dict[str, Any], today: date) -> list[AlertDraft]:
    recent = (submissions.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    rows = zip(forms, recent.get("filingDate") or [], recent.get("accessionNumber") or [],
               recent.get("items") or [""] * len(forms))
    drafts = []
    for form, filed, accession, items in rows:
        day = _day(filed)
        if day is None or day < today - timedelta(days=FILING_DAYS) or not accession:
            continue
        found = _filing(str(form), str(items or ""))
        if found is None:
            continue
        severity, text, params = found
        url = ARCHIVE_URL.format(cik=cik, accession=accession.replace("-", ""), document=f"{accession}-index.htm")
        drafts.append(AlertDraft(symbol, f"sec:{symbol}:{accession}", "sec_filing", severity, text,
                                 {**params, "date": day.isoformat()}, url))
    return drafts


# ── Insiders (Form 4) ────────────────────────────────────────────────────────

def _usd(value: float) -> str:
    return watch.format_value(value, "usd") if abs(value) >= 1e6 else f"${value:,.0f}"


def _purchases(symbol: str, summary: dict[str, Any], rows: list[dict[str, Any]], since: str) -> list[AlertDraft]:
    drafts = []
    cluster = summary.get("cluster")
    if cluster and str(cluster.get("end") or "") >= since:
        buyers, value = cluster_size(cluster, rows)
        if buyers >= CLUSTER_BUYERS:
            drafts.append(AlertDraft(
                symbol, f"insider:cluster:{symbol}:{cluster['end']}", "insider", "high",
                "Cluster buy: %(count)s insiders bought %(value)s on the open market within 30 days (last on %(date)s)",
                {"count": buyers, "value": _usd(value), "date": cluster["end"]}))
    executive = [r for r in rows if r["kind"] == "buy" and r.get("executive") and r["date"] >= since]
    value = sum(number(r.get("value")) or 0.0 for r in executive)
    if value >= EXECUTIVE_BUY_USD:
        last = max(executive, key=lambda r: r["date"])
        drafts.append(AlertDraft(
            symbol, f"insider:exec:{symbol}:{last['date']}", "insider", "high",
            "Executive purchase: %(value)s on the open market in 30 days (last: %(insider)s, %(date)s)",
            {"value": _usd(value), "insider": str(last.get("insider") or "—")[:80], "date": last["date"]},
            last.get("url")))
    return drafts


def _seen_on(row: dict[str, Any]) -> str:
    """The day a trade became known: when it was filed, else the day of the trade."""
    return str(row.get("filed") or row["date"])


def _sold_since(rows: list[dict[str, Any]], covered: str | None) -> bool:
    """Whether enough was filed after the newest sale an alert already counted: a total that changed only because an old
    sale left the window is not news, a sale filed late is."""
    return covered is None or sum(
        number(r.get("value")) or 0.0 for r in rows if _seen_on(r) > covered) >= EXECUTIVE_BUY_USD


def _sales(symbol: str, summary: dict[str, Any], rows: list[dict[str, Any]], today: date,
           covered_sales_until: str | None = None) -> list[AlertDraft]:
    """Sales known to be outside a 10b5-1 plan, when nobody bought in the last 90 days: one alert for the total, named
    by its newest filing and repeated only after enough new sales, and one for each insider who sold much of their
    holding. The 90 days are counted on the day of the trade."""
    recent = summary.get("recent") or {}
    quarter, month = (today - timedelta(days=days) for days in (RECENT_DAYS, CLUSTER_DAYS))
    unplanned = [r for r in rows if r["kind"] == "sell" and r.get("planned") is False and r["date"] >= quarter.isoformat()]
    if recent.get("buys") or not unplanned:
        return []
    drafts, total = [], number(recent.get("discretionary_sell_value")) or 0.0
    if total > MASSIVE_SALES_USD and _sold_since(unplanned, covered_sales_until):
        latest_seen = max(_seen_on(r) for r in unplanned)
        drafts.append(AlertDraft(symbol, f"insider:sales:{symbol}:{latest_seen}", "insider", "medium",
                                 "Insider sales without a 10b5-1 plan: %(value)s in 90 days, no purchases",
                                 {"value": _usd(total), "latest_date": latest_seen}))
    big = [r for r in unplanned
           if r["date"] >= month.isoformat() and (number(r.get("pct_of_holding")) or 0.0) > BIG_SALE_PCT]
    for sale in sorted(big, key=lambda r: r["pct_of_holding"], reverse=True):  # one alert per person and day
        who = str(sale.get("insider") or "—")[:80]
        drafts.append(AlertDraft(symbol, f"insider:sale:{symbol}:{sale['date']}:{who}", "insider", "medium",
                                 "%(insider)s sold %(pct)s%% of their holding without a 10b5-1 plan on %(date)s",
                                 {"insider": who, "date": sale["date"], "pct": f"{sale['pct_of_holding']:.0f}"},
                                 sale.get("url")))
    return drafts


def _is_own(symbol: str, row: dict[str, Any]) -> bool:
    """Whether a trade is in the shares of `symbol`: checked by CIK, else by the ticker on the form, when it has one."""
    named = str(row.get("issuer_symbol") or "")
    return bool(row.get("cik_verified")) or not named or named.replace(".", "-") == symbol.replace(".", "-")


def _own_trades(symbol: str, view: dict[str, Any], today: date) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(summary, rows) of the view without the trades in another company's shares; the summary is made again when
    there are any."""
    rows = view.get("transactions") or []
    own = [row for row in rows if _is_own(symbol, row)]
    if len(own) == len(rows):
        return view.get("summary") or {}, rows
    now = datetime.combine(today, time(), timezone.utc)
    return build_insider_view({"transactions": own}, [], now)["summary"], own


def insider_events(symbol: str, view: dict[str, Any] | None, today: date, *,
                   covered_sales_until: str | None = None) -> list[AlertDraft]:
    """From insider_scoring.cached_insider_view(). `covered_sales_until`: the newest filing of the total
    already announced (`latest_date`)."""
    if view is None:
        return []
    summary, rows = _own_trades(symbol, view, today)
    since = (today - timedelta(days=CLUSTER_DAYS)).isoformat()
    return _purchases(symbol, summary, rows, since) + _sales(symbol, summary, rows, today, covered_sales_until)


# ── Thresholds: the report's "what to watch" and the user's rules ────────────

def _predicate(item: dict[str, Any]) -> dict[str, Any]:
    return item["predicate"] if isinstance(item.get("predicate"), dict) else {}


def _threshold(item: dict[str, Any]) -> str:
    predicate = _predicate(item)
    if item.get("checked_by") == "predicate":
        return f"{predicate['operator']} {watch.format_value(float(predicate['value']), item.get('unit'))}"
    return str(item.get("threshold") or "")[:80]


def _met(ctx: SymbolContext, items: list[dict[str, Any]], origin: str, anchor: str, text: str) -> list[AlertDraft]:
    drafts = []
    for item in watch.check_watch(items, ctx.verified):
        predicate = _predicate(item)
        read = item.get("matched_metric") or predicate.get("metric_key")
        period = item.get("matched_period") or predicate.get("period")
        if item.get("status") != "met" or not ctx.is_current(read, period):
            continue
        named = watch.named_period(str(predicate.get("period") or ""))
        drafts.append(AlertDraft(
            ctx.symbol, f"watch:{origin}:{ctx.symbol}:{watch.rule_signature(item)}:{named or anchor}", "watch_rule",
            "high", text, {"indicator": str(item.get("indicator") or "")[:120], "threshold": _threshold(item),
                           "value": watch.format_value(item.get("value"), item.get("unit"))}))
    return drafts


def watch_rules(ctx: SymbolContext) -> list[AlertDraft]:
    """A threshold of the report is announced once per report, one that names a quarter or a fiscal year once for that
    period; a rule of the user without a period is repeated once a month while it stays true."""
    drafts = []
    items = [item for item in (ctx.report or {}).get("watch") or [] if isinstance(item, dict)]
    if ctx.report_id is not None:
        drafts += _met(ctx, items, "report", f"a{ctx.report_id}",
                       "Report threshold reached: %(indicator)s %(threshold)s (now %(value)s)")
    own = [{"indicator": rule["indicator"], "predicate": rule} for rule in load_rules(ctx.open_thesis)]
    return drafts + _met(ctx, own, "thesis", f"{ctx.today:%Y-%m}",
                         "Your rule is met: %(indicator)s %(threshold)s (now %(value)s)")


# ── Earnings, valuation, revisions, hype ─────────────────────────────────────

def earnings_events(ctx: SymbolContext) -> list[AlertDraft]:
    drafts = []
    for event in ctx.earnings:
        day, days = event.earnings_date, (event.earnings_date - ctx.today).days
        if event.eps_reported is not None and 0 <= -days <= EARNINGS_REPORTED_DAYS:
            params: dict[str, Any] = {"date": day.isoformat(), "eps": f"{event.eps_reported:.2f}"}
            text = "Earnings reported on %(date)s: EPS %(eps)s"
            if event.eps_estimate:
                surprise = (event.eps_reported - event.eps_estimate) / abs(event.eps_estimate) * 100
                params |= {"estimate": f"{event.eps_estimate:.2f}", "surprise": f"{surprise:+.1f}"}
                text = "Earnings reported on %(date)s: EPS %(eps)s against %(estimate)s expected (%(surprise)s%%)"
            drafts.append(AlertDraft(ctx.symbol, f"earnings:reported:{ctx.symbol}:{day}", "earnings", "high", text, params))
        elif event.eps_reported is None and 0 <= days <= EARNINGS_AHEAD_DAYS:
            drafts.append(AlertDraft(ctx.symbol, f"earnings:upcoming:{ctx.symbol}:{day}", "earnings", "info",
                                     "Earnings expected on %(date)s", {"date": day.isoformat()}))
    return drafts


def valuation_events(ctx: SymbolContext) -> list[AlertDraft]:
    """The price reached a target of the thesis; repeated once a month while it stays there."""
    thesis, price = ctx.open_thesis, ctx.price
    if thesis is None or price is None or not ctx.is_recent(price.as_of):
        return []
    drafts = []
    for side, target, reached, text in (
            ("entry", thesis.target_entry_price, lambda level: price.value <= level,
             "Price %(price)s is at or below your entry target of %(target)s"),
            ("exit", thesis.target_exit_price, lambda level: price.value >= level,
             "Price %(price)s is at or above your exit target of %(target)s")):
        if target is not None and reached(target):
            drafts.append(AlertDraft(
                ctx.symbol, f"val:{side}:{ctx.symbol}:{target:.2f}:{ctx.today:%Y_%m}", "valuation", "high", text,
                {"price": f"${price.value:,.2f}", "target": f"${target:,.2f}"}))
    return drafts


def revision_events(ctx: SymbolContext) -> list[AlertDraft]:
    """The mean 30-day change of the EPS consensus for this fiscal year and the next one, as in the score. Its day is the
    one the tables were read, not that of a newer snapshot that only repeats them."""
    if ctx.snapshot is None:
        return []
    metrics = snapshot_to_dict(ctx.snapshot)
    read_on = tables_day(metrics, ctx.snapshot)
    if not ctx.is_recent(read_on):
        return []
    found = compute_revision_score(metrics).explanation.get("change_30d")
    if not found or abs(found["value_pct"]) < REVISION_PCT:
        return []
    change = found["value_pct"]
    up = change > 0
    return [AlertDraft(
        ctx.symbol, f"rev30d:{ctx.symbol}:{'up' if up else 'down'}:{read_on:%Y-%m}", "revision", "medium",
        "Analysts raised the EPS consensus by %(change)s%% in 30 days" if up
        else "Analysts cut the EPS consensus by %(change)s%% in 30 days", {"change": f"{abs(change):.1f}"})]


def hype_events(ctx: SymbolContext) -> list[AlertDraft]:
    if ctx.score is None or not ctx.is_recent(ctx.score.as_of_ts.date()):
        return []
    try:
        risk = (json.loads(ctx.score.explanation_json or "{}") or {}).get("hype_risk") or {}
    except (ValueError, AttributeError):
        return []
    if risk.get("flag") is not True:
        return []
    return [AlertDraft(ctx.symbol, f"hype:{ctx.symbol}:{ctx.score.as_of_ts.date()}", "hype", "medium",
                       "Hype risk: %(mentions)s mentions on Reddit in 24 hours, far above the usual",
                       {"mentions": risk.get("mentions_24h") or "?"})]


FROM_CONTEXT: dict[str, Callable[[SymbolContext], list[AlertDraft]]] = {
    "watch_rule": watch_rules, "earnings": earnings_events, "valuation": valuation_events, "revision": revision_events,
    "hype": hype_events}
