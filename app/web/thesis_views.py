"""What the thesis desk, the thesis page, the alert center and the card on /analiza show: labels in the language of the
request and the read-only context of each page. Database only."""

from __future__ import annotations

from itertools import groupby
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import _
from app.db.models import InvestmentThesis, MarketAlert, ThesisJournalEntry, WatchlistItem
from app.services import alerts
from app.services.analysis import watch
from app.services.thesis import MAX_TEXT, TEXT_FIELDS, desk_rows, journal_entries
from app.services.thesis_rules import METRIC_LABELS, QUARTER_METRICS, RULE_METRICS, YEAR_METRICS, load_rules, rule_id
from app.web.analysis_views import local_time

ALERTS_ON_THESIS_PAGE = 10


def status_labels() -> dict[str, str]:
    return {"watching": _("Watching"), "researching": _("Researching"), "high_conviction": _("High conviction"),
            "holding": _("Holding"), "passed": _("Passed"), "exited": _("Exited")}


def entry_type_labels() -> dict[str, str]:
    return {"note": _("Note"), "buy_idea": _("Buy idea"), "trim_idea": _("Trim idea"), "review": _("Review"),
            "post_mortem": _("Post-mortem")}


def category_labels() -> dict[str, str]:
    return {"sec_filing": _("SEC filing"), "insider": _("Insiders"), "watch_rule": _("Threshold"),
            "earnings": _("Earnings"), "revision": _("EPS revisions"), "valuation": _("Target price"),
            "hype": _("Hype risk")}


def severity_labels() -> dict[str, str]:
    return {"high": _("High"), "medium": _("Medium"), "info": _("Info")}


def alert_view(alert: MarketAlert) -> dict[str, Any]:
    url = alert.url if (alert.url or "").startswith("https://") else None
    return {"id": alert.id, "symbol": alert.symbol, "category": alert.category, "severity": alert.severity,
            "category_label": category_labels().get(alert.category, alert.category),
            "severity_label": severity_labels().get(alert.severity, alert.severity),
            "title": alerts.alert_title(alert), "url": url, "unread": alert.read_at is None,
            "when": local_time(alert.created_at)}


def alerts_by_day(rows: list[MarketAlert]) -> list[tuple[str, list[dict[str, Any]]]]:
    """[(day, alerts)], newest day first, as the rows come."""
    views = [alert_view(row) for row in rows]
    return [(day, list(group)) for day, group in groupby(views, key=lambda view: (view["when"] or "")[:10])]


def thesis_bar(db: Session, symbol: str) -> dict[str, Any] | None:
    """The card at the top of /analiza/{symbol}; None when the company is not watched and has neither a thesis nor notes
    in the journal."""
    thesis, item = db.get(InvestmentThesis, symbol), db.get(WatchlistItem, symbol)
    watched = bool(item and item.active)
    if thesis is None and not watched and db.scalar(
            select(ThesisJournalEntry.id).where(ThesisJournalEntry.symbol == symbol).limit(1)) is None:
        return None
    return {"thesis": thesis, "watched": watched, "status_label": status_labels().get(thesis.status, thesis.status) if thesis else None}


def _rule_status(ctx: Any, rule: dict[str, Any], state: dict[str, Any]) -> str:
    """The state of a rule; "stale" when its number is too old to say whether the rule is met today."""
    status = state["status"]
    if status in ("met", "not_met") and not ctx.is_current(
            state.get("matched_metric") or rule["metric_key"], state.get("matched_period") or rule.get("period")):
        return "stale"
    return status


def _rules_view(ctx: Any) -> list[dict[str, Any]]:
    """The saved rules with their state on today's numbers."""
    rules = load_rules(ctx.thesis)
    checked = watch.check_watch([{"indicator": rule["indicator"], "predicate": rule} for rule in rules], ctx.verified)
    labels = {"met": _("met now"), "not_met": _("not met"), "pending": _("not reported yet"), "stale": _("stale data")}
    missing = _("no data") if ctx.analysed_on else _("no data yet: this one may need a company analysis")
    return [{"id": rule_id(rule), "indicator": _(rule["indicator"]), "period": rule.get("period"),
             "threshold": f"{rule['operator']} {watch.format_value(rule['value'], watch.metric_unit(rule['metric_key']))}",
             "status": (status := _rule_status(ctx, rule, state)), "status_label": labels.get(status, missing),
             "value": watch.format_value(state["value"], state["unit"]) if state["value"] is not None else None}
            for rule, state in zip(rules, checked)]


def _thesis_form(thesis: InvestmentThesis | None) -> dict[str, Any]:
    fields = ("status", "conviction", "target_entry_price", "target_exit_price", *TEXT_FIELDS)
    saved = {name: getattr(thesis, name) if thesis else None for name in fields}
    return {name: "" if value is None else f"{value:g}" if isinstance(value, float) and value == float(f"{value:g}")
            else value for name, value in saved.items()}


def thesis_page(db: Session, symbol: str, submitted: dict[str, Any] | None = None,
                error: str | None = None) -> dict[str, Any]:
    """The context of /watchlist/{symbol}. `submitted`: what the user typed in a refused form, kept on the page."""
    submitted = submitted or {}
    ctx = alerts.load_contexts(db, [symbol], alerts.today())[0]
    recent, _total = alerts.list_alerts(db, symbol=symbol, limit=ALERTS_ON_THESIS_PAGE)
    return {
        "symbol": symbol, "row": desk_rows(db, symbols=[symbol])[0], "thesis": ctx.thesis,
        "form": {**_thesis_form(ctx.thesis), **submitted.get("thesis", {})},
        "rule_form": submitted.get("rule", {}), "journal_form": submitted.get("journal", {}),
        "rules": _rules_view(ctx), "journal": [{**entry, "when": local_time(entry["created_at"])}
                                               for entry in journal_entries(db, symbol)],
        "alerts": [alert_view(alert) for alert in recent],
        "metrics": [(key, _(METRIC_LABELS[key])) for key in RULE_METRICS], "operators": tuple(watch.OPERATORS),
        "period_metrics": [*QUARTER_METRICS, *YEAR_METRICS],
        "statuses": status_labels(), "entry_types": entry_type_labels(), "max_text": MAX_TEXT, "error": error,
    }
