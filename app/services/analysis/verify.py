"""Verificarea automată a cifrelor din raport față de blocul DATE VERIFICATE.

Fiecare număr din text (ex. „18,8", „47%", „16,7 mld. USD", „$29.6B") e comparat cu toate
valorile numerice din datele trimise modelului, cu toleranță de rotunjire. Rezultat:
- ok        → cifra există în date (sau rezultă dintr-o formulă arătată cu operanzi verificați), ori e un prag
              standard pe care promptul îl dă modelului (Beneish −1,78, Altman 1,81 / 2,99 …)
- calc      → un procent care se obține din două valori verificate ale aceleiași mărimi: o creștere între perioade
              (EPS FY27 vs. FY26), o revizie (acum vs. acum 30 de zile), potențialul până la ținta analiștilor
- src       → nu e în date, dar apare în textele surselor citite (comunicatul SEC, paginile de pe web, știri)
- flag      → cifra NU apare nici în date, nici în surse (calcul nearătat sau inventată)
Numerele care nu sunt valori financiare (ani, trimestre, contoare mici) sunt ignorate.
"""

from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass
from typing import Any, Iterable

from markupsafe import Markup

from app.core.i18n import _

_UNIT_MULTIPLIERS = [
    (re.compile(r"^(trilioane|trilion|trillions?|trn|T)\b", re.IGNORECASE), 1e12),
    (re.compile(r"^(miliarde|miliard|billions?|mld\.?|bn|B)\b", re.IGNORECASE), 1e9),
    (re.compile(r"^(milioane|milion|millions?|mil\.?|mn|M)\b", re.IGNORECASE), 1e6),
]
_NUMBER_RE = re.compile(
    r"(?<![\w.,])(?P<cur>\$\s?)?(?P<num>\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
    r"(?P<unit>\s?(?:%|pp\b|p\.p\.|x\b|×|percent\b|trilioane|trilion|trillions?\b|trn\b|miliarde|miliard|"
    r"billions?\b|mld\.?|bn\b|B\b|milioane|milion|millions?\b|mil\.?|mn\b|M\b|T\b))?"
)
_FORMULA_RE = re.compile(
    r"(?P<a>\$?\d[\d.,]*)\s*%?\s*(?P<op>[/×x*÷+\-−])\s*(?P<b>\$?\d[\d.,]*)\s*%?\s*=\s*(?P<c>\$?\d[\d.,]*)"
)


# "90 de zile", "12 luni", and the abbreviations written right after the number ("maximul 52s" = 52 de săptămâni,
# "52w", "90d", "90z", "5y"; not "m", which is millions)
_DURATION_RE = re.compile(r"\s*-?\s*(?:de\s+)?(?:zile|zi|săptămâni|săpt|luni|ani|trimestre|ore|minute|days?|weeks?|"
                          r"wks?|months?|years?|quarters?|hours?|minutes?)\b|(?:s|w|wk|d|z|y)\b", re.IGNORECASE)


@dataclass
class NumberToken:
    start: int
    end: int
    raw: str
    candidates: list[tuple[float, float]]  # (valoare, pasul ultimei cifre scrise), deja înmulțite cu unitatea
    has_unit: bool


def _parse_number(text: str) -> list[tuple[float, float]]:
    """Interpretări posibile (valoare, pas) pentru formatul românesc/englezesc.

    Pasul = valoarea ultimei cifre scrise („67,9" → 0,1), folosit ca toleranță de rotunjire.
    """
    text = text.replace(" ", "")
    if "." in text and "," in text:
        decimal = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        frac = text.rsplit(decimal, 1)[1]
        return [(float(text.replace(thousands, "").replace(decimal, ".")), 10.0 ** -len(frac))]
    for sep in (",", "."):
        if sep in text:
            parts = text.split(sep)
            if len(parts) > 2:  # 16.700.000.000 → separator de mii
                return [(float("".join(parts)), 1.0)]
            whole, frac = parts
            as_decimal = (float(f"{whole}.{frac}"), 10.0 ** -len(frac))
            if len(frac) == 3:  # 1.234 / 1,234: ambiguu
                return [as_decimal, (float(whole + frac), 1.0)]
            return [as_decimal]
    return [(float(text), 1.0)]


def extract_numbers(text: str) -> list[NumberToken]:
    tokens = []
    for match in _NUMBER_RE.finditer(text or ""):
        raw_num = match.group("num")
        unit = (match.group("unit") or "").strip()
        has_currency = bool(match.group("cur"))
        try:
            values = _parse_number(raw_num)
        except ValueError:
            continue
        multiplier = 1.0
        for pattern, mult in _UNIT_MULTIPLIERS:
            if unit and pattern.match(unit):
                multiplier = mult
        has_decimal = any(step < 1 for _, step in values)
        if not unit and not has_currency and not has_decimal:
            value = values[0][0]
            if 1900 <= value <= 2100 or value < 32:  # ani, zile, contoare mici
                continue
            if _DURATION_RE.match(text, match.end()):  # „90 de zile", „12 luni": perioade, nu valori financiare
                continue
        tokens.append(NumberToken(match.start(), match.end(), match.group(0),
                                  [(v * multiplier, step * multiplier) for v, step in values],
                                  bool(unit or has_currency)))
    return tokens


def numbers_in_texts(texts: Iterable[str], limit: int = 4000) -> list[float]:
    """Toate valorile (cu unitatea aplicată) din textele surselor, rotunjite, pentru verificarea „din surse"."""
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


# Standard thresholds the report prompt itself gives the model (Beneish M, Altman Z / Z'' zones)
REFERENCE_CONSTANTS = (1.78, 2.22, 1.81, 2.99, 1.1, 2.6)
DERIVED_GROUP_MAX = 16  # values per series used for pairwise changes
_TIME_KEY_RE = re.compile(r"ago|year_ago|prior|previous", re.IGNORECASE)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and not math.isnan(value)


def derived_changes(data: Any) -> list[float]:
    """Percent changes between values of the SAME quantity in the verified data (deliberately narrow, so a made-up
    percentage rarely matches by chance):
    - the same field across sibling periods (quarterly history, FY27 vs. FY28 consensus),
    - within a dict that is a time series (current / 7daysAgo / 30daysAgo, avg / year_ago),
    - the share price against the analyst targets and the 52-week high / low."""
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


class NumberChecker:
    def __init__(self, known: Iterable[float], exact: Iterable[float] = (), fractions: bool = True) -> None:
        """`known` = values from the data (a fraction 0.755 may be written 75.5% when `fractions`);
        `exact` = values only accepted as written (reference thresholds)."""
        self.known = sorted({abs(k) for k in known})
        self.exact = sorted({abs(k) for k in exact})
        self.fractions = fractions

    def matches(self, value: float, step: float) -> bool:
        """Valoarea scrisă se potrivește dacă e rotunjirea corectă a unei valori din date.

        Toleranța = jumătate din pasul ultimei cifre scrise (+0,1% pentru rotunjiri duble):
        „67,9" acceptă doar [67,85; 67,95], „30 mld" acceptă [29,5; 30,5] mld.
        """
        value = abs(value)
        for known in self.known:
            for candidate in ((known, known * 100) if self.fractions else (known,)):  # 0,755 scrisă ca 75,5%
                if abs(candidate - value) <= 0.5 * step + 0.001 * candidate + 1e-9:
                    return True
        return any(abs(known - value) <= 0.5 * step + 1e-9 for known in self.exact)

    def token_ok(self, token: NumberToken) -> bool:
        return any(self.matches(value, step) for value, step in token.candidates)


def _formula_results(text: str, checker: NumberChecker) -> set[tuple[int, int]]:
    """Pozițiile rezultatelor din formule „a / b = c" în care a și b sunt verificate și calculul e corect."""
    ok: set[tuple[int, int]] = set()
    for match in _FORMULA_RE.finditer(text):
        try:
            a, a_step = _parse_number(match.group("a").lstrip("$").rstrip(".,"))[0]
            b, b_step = _parse_number(match.group("b").lstrip("$").rstrip(".,"))[0]
            c, c_step = _parse_number(match.group("c").lstrip("$").rstrip(".,"))[0]
        except (ValueError, IndexError):
            continue
        op = match.group("op")
        if op in "/÷":
            expected = a / b if b else None
        elif op in "×x*":
            expected = a * b
        elif op == "+":
            expected = a + b
        else:
            expected = a - b
        if expected is None:
            continue
        operands_ok = checker.matches(a, a_step) and checker.matches(b, b_step)
        if operands_ok and abs(expected - c) <= 0.5 * c_step + abs(expected) * 0.02:
            ok.add((match.start("c"), match.end("c")))
    return ok


def _is_percent(token: NumberToken) -> bool:
    return token.raw.rstrip().endswith("%") or "percent" in token.raw.lower()


# A percentage counts as "computed" only when the text speaks of a change; otherwise a margin of 67.9% could match
# a −68% change between two unrelated values of the same series by chance
_CHANGE_WORDS_RE = re.compile(
    r"grow|growth|increas|decreas|declin|rise|rose|risen|fell|fall|drop|jump|surg|plung|gain|loss|upside|downside|"
    r"potential|change|revis|higher|lower|below|above|under|discount|premium|\bup\b|\bdown\b|\bvs\.?|versus|compared|y/y|yoy|qoq|year.over.year|"
    r"cre[sș]t|sc[aă]d|fa[tț][aă] de|poten[tț]ial|reviz|avans|declin|majorare|reducere|mai mare|mai mic|"
    r"sub\b|peste\b|discount|prim[aă]",
    re.IGNORECASE)


def _speaks_of_change(text: str, token: NumberToken) -> bool:
    # only the same clause: the words after the last ";" or sentence end before the figure, and a few after it
    before = re.split(r"[;:]|\.\s", text[max(token.start - 70, 0):token.start])[-1]
    after = re.split(r"[;:]|\.\s", text[token.end:token.end + 25])[0]
    if re.search(r"[+\-−]\s?\$?$", before):  # a signed figure: "+12%", "(-18,4%)"
        return True
    return bool(_CHANGE_WORDS_RE.search(before) or _CHANGE_WORDS_RE.search(after))


def annotate(text: str, checker: NumberChecker, sourced: NumberChecker | None = None,
             derived: NumberChecker | None = None) -> tuple[Markup, dict[str, int]]:
    """Text → HTML cu fiecare cifră marcată verificată / calculată / din surse / neverificată + statistici.
    `derived` = the percent changes computable from the verified data (derived_changes); only percentages use it."""
    tokens = extract_numbers(text)
    formula_ok = _formula_results(text or "", checker)
    stats = {"ok": 0, "calc": 0, "src": 0, "flag": 0}
    parts, cursor = [], 0
    for token in tokens:
        in_formula = any(s <= token.start < e or token.start <= s < token.end for s, e in formula_ok)
        if checker.token_ok(token) or in_formula:
            state, title = "ok", _("Figure from the verified data (yfinance / SEC)")
        elif (derived is not None and _is_percent(token) and _speaks_of_change(text, token)
              and derived.token_ok(token)):
            state, title = "calc", _("Percentage computable from two verified values of the same quantity "
                                     "(a change between periods, a revision, the upside to the analyst target)")
        elif sourced is not None and sourced.token_ok(token):
            state, title = "src", _("Figure from the sources read (SEC press release, web pages, news) — "
                                    "not from the verified data")
        else:
            state, title = "flag", _("Not found in the verified data or in the sources "
                                     "(unshown calculation or made up)")
        stats[state] += 1
        parts.append(html.escape(text[cursor:token.start]))
        parts.append(f'<span class="num-{state}" title="{html.escape(title)}">{html.escape(token.raw)}</span>')
        cursor = token.end
    parts.append(html.escape((text or "")[cursor:]))
    return Markup("".join(parts)), stats
