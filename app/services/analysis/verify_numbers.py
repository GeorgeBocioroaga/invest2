"""The figures of a text, as the verifier reads them (WP-05): value(s) with the unit applied, the rounding step, the
kind of figure, and the sign — written (a + / − not glued to a digit or a letter: "+15%", "(-14.2%)") or worded for a
percentage ("fell 15%", "a 15% decline"). Measured on the saved reports, these are NOT signs: parentheses alone
("forward P/E (15.73)", "22 sales ($179.7M)": asides, not accounting negatives), comparison words ("7.27% remains
below the sector": below / above / discount / premium compare with something else), and a level after from / to
("down from 17.5%"); a range keeps both ends unsigned ("55%-60%").

Not figures: years, periods ("90 days", "12 months"), quarters and fiscal years (Q3, FY26), filing and form ids
(10-K, 8-K, 20-F, 13F, Form 4, 10b5-1), citations ([1], [W3], [S1]) and numbers glued to letters (3nm, 5G).
A small integer (< 32) is a figure only next to a financial label (P/E of 28, Piotroski 8, 25 analysts, EV/EBITDA 19).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Iterable

_UNIT_MULTIPLIERS = [
    (re.compile(r"^(trilioane|trilion|trillions?|trn|T)\b", re.IGNORECASE), 1e12),
    (re.compile(r"^(miliarde|miliard|billions?|mld\.?|bn|B)\b", re.IGNORECASE), 1e9),
    (re.compile(r"^(milioane|milion|millions?|mil\.?|mn|M)\b", re.IGNORECASE), 1e6),
]
_NUMBER_RE = re.compile(
    r"(?<![\w.,])(?P<cur>\$\s?)?(?P<num>\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
    r"(?P<unit>\s?(?:%|pp\b|p\.p\.|x\b|×|percent\b|trilioane|trilion|trillions?\b|trn\b|miliarde|miliard|"
    r"billions?\b|mld\.?|bn\b|B\b|milioane|milion|millions?\b|mil\.?|mn\b|M\b|T\b))?"
    r"(?P<usd>\s?(?:USD|dollars?)\b)?"
)
# "90 de zile", "12 luni", and abbreviations right after the number ("52s", "52w", "90d", "5y"; not "m" = millions)
_DURATION_RE = re.compile(r"\s*-?\s*(?:de\s+)?(?:zile|zi|săptămâni|săpt|luni|ani|trimestre|ore|minute|days?|weeks?|"
                          r"wks?|months?|years?|quarters?|hours?|minutes?)\b|(?:s|w|wk|d|z|y)\b", re.IGNORECASE)
_FORM_ID_RE = re.compile(r"-[A-Z]\b|[A-Za-z]")  # 10-K, 8-K, 20-F; 13F, 10b5, 3nm
_LABEL_BEFORE_RE = re.compile(
    r"(?:p/e|pe ratio|ev/ebitda|ev/sales|ev/fcf|p/s|p/b|peg|piotroski(?:\s+f(?:-score)?)?|f-score|altman(?:\s+z)?|"
    r"z-score|beneish(?:\s+m)?|m-score|multiple|analysts?)\s*(?:of|is|at|was|=|:|around|near)?\s*$", re.IGNORECASE)
_LABEL_AFTER_RE = re.compile(r"^\s*(?:analysts?|ratings?|times\b|x\b)", re.IGNORECASE)

# a direction stated in words, in the same clause: only for percentages (a change is written as one)
_NEGATIVE_WORDS = re.compile(
    r"\b(?:declin\w*|fell|fall\w*|drop\w*|decreas\w*|lower\w*|down|cut\w*|reduc\w*|shr[iau]nk\w*|contract\w*|"
    r"plung\w*|slump\w*|tumbl\w*|sank|sink\w*|loss\w*|negative|downside|minus|"
    r"sc[aă]d\w*|reducer\w*|pierder\w*)\b", re.IGNORECASE)
_POSITIVE_WORDS = re.compile(
    r"\b(?:grew|grow\w*|rose|ris\w*|increas\w*|gain\w*|jump\w*|surg\w*|climb\w*|up|higher|upside|"
    r"beat\w*|expan\w*|cre[sș]\w*|avans\w*|majorar\w*|plus)\b", re.IGNORECASE)
_LEVEL_BEFORE = re.compile(r"\b(?:from|to|de la|la|până la|pana la)\s*$", re.IGNORECASE)
_CLAUSE_END = re.compile(r"[;:,(]|\.\s")
_SIGN_RE = re.compile(r"(?:^|[^\w%).,\-−+])([+\-−])\s?$")


@dataclass
class NumberToken:
    start: int
    end: int
    raw: str
    candidates: list[tuple[float, float]]  # (magnitude, step of the last written digit), the unit already applied
    has_unit: bool
    kind: str = ""  # "%", "pp", "usd", "x" or "" (plain)
    sign: int | None = None  # +1 / -1 when written or worded; None = unsigned


def _parse_number(text: str) -> list[tuple[float, float]]:
    """Possible readings (value, step) for the Romanian / English formats; the step = the last written digit."""
    text = text.replace(" ", "")
    if "." in text and "," in text:
        decimal = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        frac = text.rsplit(decimal, 1)[1]
        return [(float(text.replace(thousands, "").replace(decimal, ".")), 10.0 ** -len(frac))]
    for sep in (",", "."):
        if sep in text:
            parts = text.split(sep)
            if len(parts) > 2:  # 16.700.000.000 → thousands separator
                return [(float("".join(parts)), 1.0)]
            whole, frac = parts
            as_decimal = (float(f"{whole}.{frac}"), 10.0 ** -len(frac))
            if len(frac) == 3:  # 1.234 / 1,234: ambiguous
                return [as_decimal, (float(whole + frac), 1.0)]
            return [as_decimal]
    return [(float(text), 1.0)]


def _kind(unit: str, currency: bool) -> str:
    unit = unit.lower()
    if unit in ("%", "percent"):
        return "%"
    if unit in ("pp", "p.p."):
        return "pp"
    if unit in ("x", "×"):
        return "x"
    if currency or unit:  # $, USD, or a scale word (billion, mld.) — amounts
        return "usd"
    return ""


def _clause_before(text: str, start: int, width: int = 45) -> str:
    return _CLAUSE_END.split(text[max(start - width, 0):start])[-1]


def _clause_after(text: str, end: int, width: int = 22) -> str:
    return _CLAUSE_END.split(text[end:end + width])[0]


def worded_sign(text: str, start: int, end: int) -> int | None:
    """+1 / -1 when the words right around a percentage state one direction only ("fell 15%", "15% decline")."""
    before = _clause_before(text, start)
    if _LEVEL_BEFORE.search(before):
        return None  # "down from 17.5%": a level, not the change
    around = f"{before} {_clause_after(text, end)}"
    negative, positive = bool(_NEGATIVE_WORDS.search(around)), bool(_POSITIVE_WORDS.search(around))
    if negative == positive:
        return None
    return -1 if negative else 1


def _in_brackets(text: str, start: int, end: int) -> bool:
    return text[:start].rstrip().endswith("[") and text[end:].lstrip().startswith("]")


def written_sign(text: str, start: int) -> tuple[int | None, int]:
    """(+1 / -1, the start including the sign) for a + / − right before the figure that is not glued to a digit, a
    letter or a % (so 55%-60%, 10b5-1, 4-6 years and 2026-11-05 carry no sign)."""
    match = _SIGN_RE.search(text[max(start - 3, 0):start])
    if not match:
        return None, start
    sign_start = start - (len(text[max(start - 3, 0):start]) - match.start(1))
    return (1 if match.group(1) == "+" else -1), sign_start


def extract_numbers(text: str) -> list[NumberToken]:
    tokens = []
    text = text or ""
    for match in _NUMBER_RE.finditer(text):
        raw_num = match.group("num")
        unit = (match.group("unit") or "").strip()
        currency = bool(match.group("cur") or match.group("usd"))
        start, end = match.start(), match.end()
        if _in_brackets(text, start, end) or _FORM_ID_RE.match(text, end):
            continue  # [12] citations; 10-K / 13F / 3nm
        try:
            values = _parse_number(raw_num)
        except ValueError:
            continue
        multiplier = 1.0
        for pattern, mult in _UNIT_MULTIPLIERS:
            if unit and pattern.match(unit):
                multiplier = mult
        has_decimal = any(step < 1 for _, step in values)
        if not unit and not currency and not has_decimal:
            value = values[0][0]
            if 1900 <= value <= 2100 or _DURATION_RE.match(text, end):
                continue  # years and periods ("90 days", "12 months")
            if value < 32 and not (_LABEL_BEFORE_RE.search(text[max(start - 30, 0):start])
                                   or _LABEL_AFTER_RE.match(text[end:end + 12])):
                continue  # a small count, not next to a financial label
        kind = _kind(unit, currency)
        sign, start = written_sign(text, start)
        if sign is None and kind in ("%", "pp"):
            sign = worded_sign(text, start, end)
        tokens.append(NumberToken(start, end, text[start:end],
                                  [(v * multiplier, step * multiplier) for v, step in values],
                                  bool(unit or currency), kind, sign))
    return tokens


def numbers_in_texts(texts: Iterable[str], limit: int = 4000) -> list[float]:
    """Every value (unit applied) in the source texts, rounded, for the "from the sources" check."""
    values: set[float] = set()
    for text in texts:
        for token in extract_numbers(text or ""):
            for value, _step in token.candidates:
                if value:
                    values.add(float(f"{abs(value):.6g}"))
    return sorted(values)[:limit]


def collect_numbers(data: Any) -> list[float]:
    found: list[float] = []

    def _walk(node: Any) -> None:
        if isinstance(node, bool):
            return
        if isinstance(node, (int, float)):
            if not math.isnan(node):
                found.append(float(node))
        elif isinstance(node, dict):
            for value in node.values():
                _walk(value)
        elif isinstance(node, (list, tuple)):
            for value in node:
                _walk(value)

    _walk(data)
    return found


DERIVED_GROUP_MAX = 16  # values per series used for pairwise changes
_TIME_KEY_RE = re.compile(r"ago|year_ago|prior|previous", re.IGNORECASE)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and not math.isnan(value)


def derived_changes(data: Any) -> list[float]:
    """Signed percent changes between values of the SAME quantity in the verified data (deliberately narrow):
    the same field across sibling periods, within a time-series dict (current / days_ago_30, mean / year_ago), and
    the share price against the analyst targets and the 52-week high / low."""
    groups: list[list[float]] = []

    def same_key_groups(items: list[dict[str, Any]]) -> None:
        keys: set[str] = set()
        for item in items:
            keys.update(k for k, v in item.items() if _is_number(v))
        for key in keys:
            values = [item[key] for item in items if _is_number(item.get(key))]
            if len(values) >= 2:
                groups.append(values)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            numbers = {k: v for k, v in node.items() if _is_number(v)}
            if len(numbers) >= 2 and any(_TIME_KEY_RE.search(str(k)) for k in numbers):
                groups.append(list(numbers.values()))
            children = [v for v in node.values() if isinstance(v, dict)]
            if len(children) >= 2:
                same_key_groups(children)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            items = [v for v in node if isinstance(v, dict)]
            if len(items) >= 2:
                same_key_groups(items)
            for value in node:
                walk(value)

    walk(data)
    if isinstance(data, dict):
        price = (data.get("valuation_and_price") or {}).get("price_usd")
        if _is_number(price) and price:
            anchors = [v for v in (data.get("analyst_targets") or {}).values() if _is_number(v)]
            anchors += [(data.get("valuation_and_price") or {}).get(k) for k in ("high_52w_usd", "low_52w_usd")]
            for anchor in anchors:
                if _is_number(anchor) and anchor:
                    groups.append([price, anchor])
    changes: set[float] = set()
    for group in groups:
        group = group[:DERIVED_GROUP_MAX]
        for a in group:
            for b in group:
                if a is not b and b and a != b:
                    changes.add(round((a / b - 1) * 100, 6))
    return sorted(changes)
