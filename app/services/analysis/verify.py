"""The automatic check of every figure of a report against the VERIFIED DATA block (verifier v2, WP-05).

Each figure (verify_numbers.extract_numbers) gets one state:
- ok          in the verified data (or the result of a shown formula with verified operands, or a standard threshold
              the prompt gives: Beneish −1.78, Altman 1.81 / 2.99 …), with the same sign;
- calc        a percentage computable from two verified values of the same quantity (a change between periods, a
              revision, the upside to the analyst targets), with the same sign;
- sign_error  the magnitude is in the data but with the opposite sign ("+15%" where the data says −15%): red, and a
              dealbreaker for the quality gate;
- src         not in the data, but in the texts of the sources read (SEC release, web pages, news);
- flag        nowhere (an unshown calculation or made up).
v1 compared a flat bag of absolute values and multiplied every value by 100: a −15% decline verified "+15%", and an
Altman Z of 1.85 verified "185%". v2 keeps the sign and types the values from their key: percentages (…pct…),
fractions (…_share, multiplied by 100 only these), amounts (…usd…), multiples; a percentage cannot match an amount or
a multiple ×100. A figure found only in the peer data is still green but noted (reason "peer_only") unless the text
speaks of the peers or the median.
"""

from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from markupsafe import Markup

from app.core.i18n import _
from app.services.analysis.verify_numbers import (  # noqa: F401 - re-exported (older imports)
    DERIVED_GROUP_MAX,
    NumberToken,
    _parse_number,
    collect_numbers,
    derived_changes,
    extract_numbers,
    numbers_in_texts,
)

# Standard thresholds the report prompt itself gives the model (Beneish M, Altman Z / Z'' zones): sign-agnostic
REFERENCE_CONSTANTS = (1.78, 2.22, 1.81, 2.99, 1.1, 2.6)
_FORMULA_RE = re.compile(
    r"(?P<a>\$?\d[\d.,]*)\s*%?\s*(?P<op>[/×x*÷+\-−])\s*(?P<b>\$?\d[\d.,]*)\s*%?\s*=\s*(?P<c>\$?\d[\d.,]*)"
)
_PEER_WORDS = re.compile(r"\bpeers?\b|median|competitor|rival|industry|sector average|mediana|competitori",
                         re.IGNORECASE)
# token kind → the kinds of verified values it may match
_COMPATIBLE = {"%": ("pct", "plain"), "pp": ("pct", "plain"), "usd": ("usd", "plain"), "x": ("ratio", "plain"),
               "": ("ratio", "plain", "pct", "usd")}
_RATIO_KEY = re.compile(r"^(?:pe_|peg|ev_|beta|altman|beneish|piotroski|mean_recommendation)|_to_|_ratio$|coverage|"
                        r"debt_to_equity|turnover", re.IGNORECASE)


@dataclass(frozen=True)
class Known:
    value: float  # signed
    kind: str  # pct, frac, usd, ratio, plain
    scope: str = "company"  # company / peer
    signed: bool = True  # False: a threshold, accepted with either sign


def value_kind(key: str) -> str:
    k = (key or "").lower()
    if k.endswith("_share") or k.endswith("_fraction"):
        return "frac"
    if "pct" in k or k.endswith("_percent"):
        return "pct"
    if "usd" in k:
        return "usd"
    if _RATIO_KEY.search(k):
        return "ratio"
    return "plain"


def typed_values(data: Any) -> list[Known]:
    """Every number of the verified data with its kind (from its key) and scope (peer data or the company)."""
    found: list[Known] = []

    def walk(node: Any, key: str, scope: str) -> None:
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, (int, float)):
            if not math.isnan(node):
                found.append(Known(float(node), value_kind(key), scope))
        elif isinstance(node, dict):
            for k, v in node.items():
                inner = "peer" if scope == "peer" or k in ("peers", "peer_median", "median") else scope
                walk(v, str(k), inner)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v, key, scope)

    walk(data, "", "company")
    return found


class NumberChecker:
    def __init__(self, known: Iterable[float | Known] = (), exact: Iterable[float] = (), fractions: bool = False
                 ) -> None:
        """`known`: plain numbers (untyped, compared as written) or Known values; `exact`: thresholds accepted with
        either sign; `fractions`: treat the plain numbers as 0–1 fractions too (×100), off by default since v2."""
        self.values: list[Known] = []
        for item in known:
            if isinstance(item, Known):
                self.values.append(item)
            elif isinstance(item, (int, float)) and not isinstance(item, bool) and not math.isnan(item):
                self.values.append(Known(float(item), "frac" if fractions else "plain"))
        self.values += [Known(abs(float(e)), "plain", signed=False) for e in exact]
        self.peer_symbols: tuple[str, ...] = ()

    @classmethod
    def from_data(cls, data: Any, extra: Iterable[Known | float] = (), exact: Iterable[float] = ()) -> "NumberChecker":
        checker = cls(typed_values(data) + list(extra), exact=exact)
        peers = ((data or {}).get("valuation_benchmarks") or {}).get("peers") if isinstance(data, dict) else None
        checker.peer_symbols = tuple(str(p.get("symbol")) for p in peers or [] if isinstance(p, dict) and p.get("symbol"))
        return checker

    def match(self, token: NumberToken) -> tuple[str | None, Known | None]:
        """("ok", value) — the magnitude and the sign match; ("sign", value) — only with the opposite sign;
        (None, None). Among the matches with the right sign, a company value is preferred to a peer value."""
        allowed = _COMPATIBLE.get(token.kind, _COMPATIBLE[""])
        best: Known | None = None
        opposite: Known | None = None
        for magnitude, step in token.candidates:
            for known in self.values:
                scaled = abs(known.value) * 100 if known.kind == "frac" and token.kind in ("%", "pp") else (
                    abs(known.value) if known.kind in allowed or known.kind == "frac" and token.kind == "" else None)
                if scaled is None or abs(scaled - abs(magnitude)) > 0.5 * step + 0.001 * scaled + 1e-9:
                    continue
                if token.sign is None or not known.signed or known.value == 0 or \
                        (known.value > 0) == (token.sign > 0):
                    if best is None or (best.scope == "peer" and known.scope == "company"):
                        best = known
                else:
                    opposite = opposite or known
        if best is not None:
            return "ok", best
        return ("sign", opposite) if opposite is not None else (None, None)

    def matches(self, value: float, step: float) -> bool:
        """The magnitude alone (formula operands)."""
        token = NumberToken(0, 0, "", [(value, step)], False)
        return self.match(token)[0] is not None

    def token_ok(self, token: NumberToken) -> bool:
        return self.match(token)[0] == "ok"


@dataclass
class VerifiedToken:
    start: int
    end: int
    raw: str
    state: str  # ok, calc, src, flag, sign_error
    reason: str  # verified, formula, threshold, peer_only, derived, source, sign_mismatch, not_found
    signed_value: float | None
    unit: str
    expected: float | None = None  # sign_error: the verified value


@dataclass
class VerificationResult:
    tokens: list[VerifiedToken] = field(default_factory=list)

    @property
    def stats(self) -> dict[str, int]:
        counts = {"ok": 0, "calc": 0, "src": 0, "flag": 0, "sign": 0}
        for token in self.tokens:
            if token.state == "sign_error":
                counts["flag"] += 1  # red like any unverified figure…
                counts["sign"] += 1  # …and counted apart: a dealbreaker
            else:
                counts[token.state] += 1
        return counts

    @property
    def flags(self) -> list[VerifiedToken]:
        return [t for t in self.tokens if t.state in ("flag", "sign_error")]

    @property
    def sign_errors(self) -> list[VerifiedToken]:
        return [t for t in self.tokens if t.state == "sign_error"]


@dataclass
class VerifyContext:
    checker: NumberChecker
    sourced: NumberChecker | None = None
    derived: NumberChecker | None = None

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "VerifyContext":
        from app.services.analysis.facts import fact_known  # here: facts imports verify for its own checks

        verified = payload.get("verified_data") or {}
        checker = NumberChecker.from_data(verified, fact_known(payload.get("facts")), exact=REFERENCE_CONSTANTS)
        sourced = NumberChecker(payload["source_numbers"]) if payload.get("source_numbers") else None
        derived = NumberChecker([Known(v, "pct") for v in derived_changes(verified)])
        return cls(checker, sourced, derived)

    def as_tuple(self) -> tuple[NumberChecker, NumberChecker | None, NumberChecker | None]:
        return self.checker, self.sourced, self.derived


def _formula_results(text: str, checker: NumberChecker) -> set[tuple[int, int]]:
    """The positions of the results of "a / b = c" formulas whose operands are verified and arithmetic right."""
    ok: set[tuple[int, int]] = set()
    for match in _FORMULA_RE.finditer(text):
        try:
            a, a_step = _parse_number(match.group("a").lstrip("$").rstrip(".,"))[0]
            b, b_step = _parse_number(match.group("b").lstrip("$").rstrip(".,"))[0]
            c, c_step = _parse_number(match.group("c").lstrip("$").rstrip(".,"))[0]
        except (ValueError, IndexError):
            continue
        op = match.group("op")
        expected = (a / b if b else None) if op in "/÷" else a * b if op in "×x*" else a + b if op == "+" else a - b
        if expected is None:
            continue
        if checker.matches(a, a_step) and checker.matches(b, b_step) and \
                abs(expected - c) <= 0.5 * c_step + abs(expected) * 0.02:
            ok.add((match.start("c"), match.end("c")))
    return ok


# A percentage counts as "computed" only when the text speaks of a change; otherwise a margin of 67.9% could match
# a −68% change between two unrelated values of the same series by chance
_CHANGE_WORDS_RE = re.compile(
    r"grow|growth|increas|decreas|declin|rise|rose|risen|fell|fall|drop|jump|surg|plung|gain|loss|upside|downside|"
    r"potential|change|revis|higher|lower|below|above|under|discount|premium|\bup\b|\bdown\b|\bcut|\bvs\.?|versus|"
    r"compared|y/y|yoy|qoq|year.over.year|cre[sș]t|sc[aă]d|fa[tț][aă] de|poten[tț]ial|reviz|avans|declin|majorare|"
    r"reducere|mai mare|mai mic|sub\b|peste\b|discount|prim[aă]",
    re.IGNORECASE)


def _speaks_of_change(text: str, token: NumberToken) -> bool:
    before = re.split(r"[;:]|\.\s", text[max(token.start - 70, 0):token.start])[-1]
    after = re.split(r"[;:]|\.\s", text[token.end:token.end + 25])[0]
    if token.sign is not None and re.search(r"[+\-−]\s?\$?$", before + token.raw[:1]):
        return True
    return bool(_CHANGE_WORDS_RE.search(before) or _CHANGE_WORDS_RE.search(after))


def _signed(token: NumberToken) -> float | None:
    if not token.candidates:
        return None
    return token.candidates[0][0] * (token.sign or 1)


def verify_text(text: str, context: VerifyContext | tuple) -> VerificationResult:
    """Every figure of the text with its state and reason (the structured result the repair and the quality gate
    read; annotate() turns it into the marked-up HTML of the page)."""
    if isinstance(context, tuple):
        context = VerifyContext(*context)
    text = text or ""
    checker, sourced, derived = context.as_tuple()
    peer_context = bool(_PEER_WORDS.search(text)) or any(sym in text for sym in checker.peer_symbols)
    formula_ok = _formula_results(text, checker)
    result = VerificationResult()
    for token in extract_numbers(text):
        state, reason, expected = "flag", "not_found", None
        verdict, known = checker.match(token)
        derived_verdict, derived_known = (derived.match(token) if derived is not None and token.kind == "%"
                                          and _speaks_of_change(text, token) else (None, None))
        if verdict == "ok":
            state = "ok"
            reason = "threshold" if not known.signed else \
                "peer_only" if known.scope == "peer" and not peer_context else "verified"
        elif any(s <= token.start < e or token.start <= s < token.end for s, e in formula_ok):
            state, reason = "ok", "formula"
        elif derived_verdict == "ok":
            state, reason = "calc", "derived"
        elif verdict == "sign" or derived_verdict == "sign":
            state, reason = "sign_error", "sign_mismatch"
            expected = (known if verdict == "sign" else derived_known).value
        elif sourced is not None and sourced.match(NumberToken(token.start, token.end, token.raw, token.candidates,
                                                               token.has_unit, token.kind))[0]:
            state, reason = "src", "source"
        result.tokens.append(VerifiedToken(token.start, token.end, token.raw, state, reason, _signed(token),
                                           token.kind, expected))
    return result


_TITLES = {
    "ok": "Figure from the verified data (yfinance / SEC)",
    "calc": "Percentage computable from two verified values of the same quantity "
            "(a change between periods, a revision, the upside to the analyst target)",
    "src": "Figure from the sources read (SEC press release, web pages, news) — not from the verified data",
    "flag": "Not found in the verified data or in the sources (unshown calculation or made up)",
}


def _title(token: VerifiedToken) -> str:
    if token.state == "sign_error":
        return _("Sign mismatch: the report says %(written)s, the verified data says %(value)s",
                 written=token.raw.strip(), value=f"{token.expected:g}")
    if token.reason == "peer_only":
        return _("Found only in the peer data, not in the company's own figures")
    return _(_TITLES[token.state])


def annotate(text: str, checker: NumberChecker, sourced: NumberChecker | None = None,
             derived: NumberChecker | None = None) -> tuple[Markup, dict[str, int]]:
    """Text → HTML with every figure marked (verified / calculated / from sources / unverified / wrong sign) and the
    counts. A thin wrapper over verify_text()."""
    text = text or ""
    result = verify_text(text, VerifyContext(checker, sourced, derived))
    parts, cursor = [], 0
    for token in result.tokens:
        css = "num-flag num-sign" if token.state == "sign_error" else f"num-{token.state}"
        parts.append(html.escape(text[cursor:token.start]))
        parts.append(f'<span class="{css}" title="{html.escape(_title(token))}">{html.escape(token.raw)}</span>')
        cursor = token.end
    parts.append(html.escape(text[cursor:]))
    return Markup("".join(parts)), result.stats
