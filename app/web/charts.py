"""Grafice SVG (generate pe server) pentru pagina de analiză: realizat vs. estimat pe trimestre.

The visible text is English and goes through `_()` while the page is rendered (request language).
"""

from __future__ import annotations

import math
import re
from html import escape
from typing import Any

from markupsafe import Markup

from app.core.i18n import _, ngettext

WIDTH, HEIGHT = 640, 300
LEFT, RIGHT, TOP, BOTTOM = 58, 10, 14, 54

COLOR_ACTUAL = "#38bdf8"
COLOR_ESTIMATE = {"consens": "#94a3b8", "web": "#a78bfa", "derivat": "#64748b"}
COLOR_BEAT, COLOR_MISS, COLOR_EST = "#16a34a", "#dc2626", "#64748b"
COLOR_GRID, COLOR_AXIS_TEXT = "#334155", "#94a3b8"

# estimate_source codes (stored in analyses) → English display name (Romanian in app/locales/ro)
SOURCE_LABEL = {"consens": "consensus", "web": "web", "derivat": "derived"}
_ANALYSTS_NOTE = re.compile(r"^(\d+) (?:analysts?|analiști)$")  # „12 analysts" (nou) / „12 analiști" (analize vechi)


def source_name(source: str | None) -> str:
    """Numele afișat al sursei unei estimări (consensus / derived / web), în limba cererii."""
    return _(SOURCE_LABEL.get(source or "", source or ""))


def source_note(note: str | None) -> str:
    """Nota sursei: „12 analysts" → în limba cererii; alte note (ex. sursa web) prin catalog, dacă există."""
    if not note:
        return ""
    match = _ANALYSTS_NOTE.match(note.strip())
    if match:
        count = int(match.group(1))
        return ngettext("%(count)s analyst", "%(count)s analysts", count)
    return _(note)


# the money units ("usd", "usd_share") in the currency of the statements: a foreign issuer's euros or Taiwan
# dollars are labelled as such, never shown as dollars (WP-07)
CURRENCY_SYMBOLS = {"USD": "$", "EUR": "€", "TWD": "NT$", "GBP": "£", "JPY": "¥", "CNY": "CN¥", "HKD": "HK$",
                    "KRW": "₩", "CHF": "CHF ", "CAD": "C$", "ILS": "₪", "INR": "₹"}


def money_prefix(currency: str | None) -> str:
    code = str(currency or "USD").upper()
    return CURRENCY_SYMBOLS.get(code, f"{code} ")


def format_value(value: float | None, unit: str, currency: str | None = None) -> str:
    if not isinstance(value, (int, float)) or isinstance(value, bool):  # None / Jinja Undefined
        return "—"
    if unit == "pct":
        return f"{value:.1f}%"
    if unit == "usd_share":
        return f"{money_prefix(currency)}{value:,.2f}"
    sign = "-" if value < 0 else ""
    magnitude = abs(value)
    prefix = money_prefix(currency) if unit == "usd" else ""
    for threshold, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if magnitude >= threshold:
            return f"{sign}{prefix}{magnitude / threshold:.1f}{suffix}"
    return f"{sign}{prefix}{magnitude:,.2f}"


def format_surprise(value: float | None, unit: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:+.1f}pp" if unit == "pct" else f"{value:+.1f}%"


def _nice_ticks(lo: float, hi: float, count: int = 4) -> list[float]:
    span = hi - lo
    if not math.isfinite(span) or span <= 0:
        return [lo]
    raw = span / count
    magnitude = 10 ** math.floor(math.log10(raw))
    step = min((m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw), default=raw)
    start = math.floor(lo / step) * step
    ticks, value = [], start
    while value <= hi + step * 0.001:
        ticks.append(round(value, 10))
        value += step
    return ticks


def surprise_stats(points: list[dict[str, Any]]) -> dict[str, Any]:
    history = [p for p in points if not p["future"] and p.get("surprise_pct") is not None]
    beats = sum(1 for p in history if p["surprise_pct"] >= 0)
    last = history[-1]["surprise_pct"] if history else None
    return {"beats": beats, "total": len(history), "last": last}


def render_bar_chart(chart: dict[str, Any]) -> Markup:
    points: list[dict[str, Any]] = chart["points"]
    unit, currency = chart.get("unit", "number"), chart.get("currency")
    values = [v for p in points for v in (p.get("actual"), p.get("estimate")) if v is not None]
    if not values:
        return Markup(f'<div class="chart-empty">{escape(_("No data for this indicator."))}</div>')

    lo, hi = min(0.0, min(values)), max(0.0, max(values))
    ticks = _nice_ticks(lo, hi * 1.08 if hi > 0 else hi)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])
    plot_w, plot_h = WIDTH - LEFT - RIGHT, HEIGHT - TOP - BOTTOM

    def y(value: float) -> float:
        return TOP + (hi - value) / (hi - lo) * plot_h if hi != lo else TOP + plot_h

    parts = [f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" class="bar-chart" role="img" '
             f'aria-label="{escape(_(chart.get("title", "")))}" xmlns="http://www.w3.org/2000/svg">']
    for tick in ticks:
        ty = y(tick)
        dash = ' stroke-dasharray="3 3"' if tick != 0 else ""  # linia de zero e continuă
        parts.append(f'<line x1="{LEFT}" y1="{ty:.1f}" x2="{WIDTH - RIGHT}" y2="{ty:.1f}" stroke="{COLOR_GRID}" '
                     f'stroke-width="1"{dash}/>')
        parts.append(f'<text x="{LEFT - 6}" y="{ty + 4:.1f}" text-anchor="end" font-size="10.5" '
                     f'fill="{COLOR_AXIS_TEXT}">{escape(format_value(tick, unit, currency))}</text>')

    group_w = plot_w / len(points)
    bar_w = min(22.0, group_w * 0.34)
    zero_y = y(0.0)
    first_future = next((i for i, p in enumerate(points) if p["future"]), None)
    if first_future is not None:
        fx = LEFT + group_w * first_future
        parts.append(f'<rect x="{fx:.1f}" y="{TOP}" width="{WIDTH - RIGHT - fx:.1f}" height="{plot_h}" '
                     f'fill="#64748b" opacity="0.08"/>')

    for i, p in enumerate(points):
        center = LEFT + group_w * (i + 0.5)
        tooltip = [p["q"]]
        bars: list[tuple[float, float, str, str]] = []  # x, value, fill, extra attrs
        source = p.get("estimate_source") or "consens"
        est_fill = COLOR_ESTIMATE.get(source, COLOR_ESTIMATE["consens"])
        est_attrs = ' stroke="#cbd5e1" stroke-dasharray="3 2" stroke-width="1" fill-opacity="0.55"' \
            if source == "derivat" else (' fill-opacity="0.85"' if source == "web" else "")
        if p["future"]:
            if p.get("estimate") is not None:
                bars.append((center - bar_w / 2, p["estimate"], est_fill, est_attrs))
        else:
            if p.get("actual") is not None:
                bars.append((center - bar_w - 1, p["actual"], COLOR_ACTUAL, ""))
            if p.get("estimate") is not None:
                bars.append((center + 1, p["estimate"], est_fill, est_attrs))
        if p.get("actual") is not None:
            tooltip.append(_("Actual %(value)s", value=format_value(p["actual"], unit, currency)))
        if p.get("estimate") is not None:
            origin = source_name(source)
            if p.get("source_note"):
                origin = f"{origin}, {source_note(p['source_note'])}"
            tooltip.append(_("Estimate %(value)s (%(source)s)", value=format_value(p["estimate"], unit, currency),
                             source=origin))
        if p.get("surprise_pct") is not None:
            tooltip.append(_("Surprise %(value)s", value=format_surprise(p["surprise_pct"], unit)))

        parts.append(f'<g><title>{escape(" · ".join(tooltip))}</title>')
        parts.append(f'<rect x="{center - group_w / 2:.1f}" y="{TOP}" width="{group_w:.1f}" height="{plot_h}" fill="transparent"/>')
        for bx, value, fill, attrs in bars:
            top, bottom = sorted((y(value), zero_y))
            parts.append(f'<rect x="{bx:.1f}" y="{top:.1f}" width="{bar_w:.1f}" height="{max(bottom - top, 1):.1f}" '
                         f'rx="2" fill="{fill}"{attrs}/>')
        parts.append("</g>")

        label_y = TOP + plot_h + 16
        parts.append(f'<text x="{center:.1f}" y="{label_y}" text-anchor="middle" font-size="10.5" '
                     f'fill="#cbd5e1">{escape(p["q"])}</text>')
        if p["future"]:
            text, color = _("Est."), COLOR_EST
        elif p.get("surprise_pct") is not None:
            text = format_surprise(p["surprise_pct"], unit)
            color = COLOR_BEAT if p["surprise_pct"] >= 0 else COLOR_MISS
        else:
            text, color = "—", COLOR_EST
        parts.append(f'<text x="{center:.1f}" y="{label_y + 15}" text-anchor="middle" font-size="10.5" '
                     f'font-weight="600" fill="{color}">{escape(text)}</text>')

    parts.append("</svg>")
    return Markup("".join(parts))


# ── Ținte de preț ale analiștilor vs. prețul acțiunii ───────────────────────

TARGET_COLORS = {"raises": "#16a34a", "lowers": "#dc2626", "maintains": "#94a3b8", "announces": "#a78bfa"}
# un singur șir de tradus (cuvintele scurte separate ar intra în conflict în catalogul comun)
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec"


def month_names() -> list[str]:
    names = _(MONTHS).split()
    return names if len(names) == 12 else MONTHS.split()


def render_target_chart(history: dict[str, list] | None, actions: list[dict[str, Any]],
                        consensus: dict[str, Any] | None) -> Markup:
    """Prețul pe 12 luni (linie) + fiecare țintă de analist (punct colorat după direcție), cu dată și firmă."""
    from datetime import date as _date

    history = history or {}
    # yfinance sometimes leaves a day without a price (NaN): skipped, or the axis cannot be drawn
    prices = [(_date.fromisoformat(d), p) for d, p in zip(history.get("dates") or [], history.get("prices") or [])
              if isinstance(p, (int, float)) and math.isfinite(p)]
    targets = [(_date.fromisoformat(a["day"]), a) for a in actions if a.get("target")]
    if not prices and not targets:
        return Markup(f'<div class="chart-empty">{escape(_("No price or target data."))}</div>')

    start = prices[0][0] if prices else min(d for d, _ in targets)
    end = prices[-1][0] if prices else max(d for d, _ in targets)
    targets = [(d, a) for d, a in targets if start <= d <= end]
    values = [p for _, p in prices] + [a["target"] for _, a in targets]
    consensus = consensus or {}
    for key in ("mean", "low", "high"):
        if consensus.get(key):
            values.append(consensus[key])
    lo, hi = min(values) * 0.92, max(values) * 1.05
    ticks = _nice_ticks(lo, hi)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])

    width, height, left, right, top, bottom = 900, 300, 62, 112, 12, 32
    plot_w, plot_h = width - left - right, height - top - bottom
    span = max((end - start).days, 1)

    def x(day) -> float:
        return left + (day - start).days / span * plot_w

    def y(value: float) -> float:
        return top + (hi - value) / (hi - lo) * plot_h

    parts = [f'<svg viewBox="0 0 {width} {height}" class="bar-chart target-chart" role="img" '
             f'aria-label="{escape(_("Analyst price targets vs. share price"))}" '
             f'xmlns="http://www.w3.org/2000/svg">']
    for tick in ticks:
        parts.append(f'<line x1="{left}" y1="{y(tick):.1f}" x2="{width - right}" y2="{y(tick):.1f}" '
                     f'stroke="{COLOR_GRID}" stroke-dasharray="3 3"/>')
        parts.append(f'<text x="{left - 6}" y="{y(tick) + 4:.1f}" text-anchor="end" font-size="10.5" '
                     f'fill="{COLOR_AXIS_TEXT}">{escape(format_value(tick, "usd_share"))}</text>')
    # etichete de lună pe axa X
    months = month_names()
    month = _date(start.year, start.month, 1)
    while month <= end:
        if month >= start:
            parts.append(f'<text x="{x(month):.1f}" y="{height - 10}" text-anchor="middle" font-size="10.5" '
                         f'fill="{COLOR_AXIS_TEXT}">{escape(months[month.month - 1])}{" " + str(month.year)[2:] if month.month == 1 else ""}</text>')
        month = _date(month.year + (month.month // 12), month.month % 12 + 1, 1)

    if consensus.get("mean"):
        cy = y(consensus["mean"])
        parts.append(f'<line x1="{left}" y1="{cy:.1f}" x2="{width - right}" y2="{cy:.1f}" stroke="#e8b85c" '
                     f'stroke-width="1.5" stroke-dasharray="6 4"/>')
        parts.append(f'<text x="{width - right + 4}" y="{cy + 4:.1f}" font-size="10.5" fill="#e8b85c">'
                     f'{escape(_("consensus %(value)s", value=format_value(consensus["mean"], "usd_share")))}</text>')
    if prices:
        points = " ".join(f"{x(d):.1f},{y(p):.1f}" for d, p in prices)
        parts.append(f'<polyline points="{points}" fill="none" stroke="{COLOR_ACTUAL}" stroke-width="2"/>')
        last_day, last_price = prices[-1]
        parts.append(f'<text x="{width - right + 4}" y="{y(last_price) + 4:.1f}" font-size="10.5" fill="{COLOR_ACTUAL}">'
                     f'{escape(_("price %(value)s", value=format_value(last_price, "usd_share")))}</text>')

    for day, action in sorted(targets, key=lambda t: t[0]):
        color = TARGET_COLORS.get(action.get("pt_action"), "#94a3b8")
        rating_change = action.get("action") in ("up", "down")
        tooltip = [action["day"], action.get("firm") or "—"]
        if rating_change or action.get("action") == "init":
            grades = " → ".join(g for g in (action.get("from_grade"), action.get("to_grade")) if g)
            tooltip.append(f'{_(action.get("action_label") or "")} {grades}'.strip())
        target_text = format_value(action["target"], "usd_share")
        if action.get("prior_target"):
            target_text = f'{format_value(action["prior_target"], "usd_share")} → {target_text}'
        tooltip.append(_("target %(value)s", value=target_text))
        stroke = ' stroke="#f8fafc" stroke-width="1.5"' if rating_change else ""
        parts.append(f'<circle cx="{x(day):.1f}" cy="{y(action["target"]):.1f}" r="{5 if rating_change else 4}" '
                     f'fill="{color}" fill-opacity="0.9"{stroke}><title>{escape(" · ".join(tooltip))}</title></circle>')
    parts.append("</svg>")
    return Markup("".join(parts))


def format_metric(value: Any, unit: str) -> str:
    """Formatare pentru tabelele de indicatori: usd / pct / x (multiplu) / days."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "—"
    if unit == "usd":
        return format_value(value, "usd")
    if unit == "pct":
        return f"{value:.1f}%"
    if unit == "x":
        return f"{value:.2f}x"
    if unit == "days":
        return _("%(n)s days", n=f"{value:.0f}")
    return f"{value:,.2f}"
