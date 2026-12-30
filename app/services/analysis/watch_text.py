"""The words of a "what to watch" item (ANL-16), read without AI for watch.py: the quarter it names, the number of its
threshold and the side it describes, in English or Romanian. Each reading gives None when the text is not clear enough:
a wrong answer becomes a false alert.

The patterns, except QUARTER_RE, are for norm() text: lower case, without Romanian diacritics."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator

QUARTER_RE = re.compile(r"\bQ([1-4])\s*FY\s*'?(\d{2,4})\b", re.IGNORECASE)
_NTH = r"(?:first|second|third|fourth|1st|2nd|3rd|4th)"
_AL_NTH = r"(?:primul|al\s+(?:doilea|treilea|patrulea|(?:[2-4]|ii|iii|iv)-lea))"
# a quarter written any way: "FY27 Q3", "FY27Q3", "3QFY27", "FQ3", "T3", "third quarter", "trim. 3"
_ANY_QUARTER_RE = re.compile(
    r"(?<![a-z])f?q[\s-]*[1-4](?!\d)|(?<![\d.,])[1-4]q(?=fy|[^a-z]|$)|(?<![a-z])t[1-4](?!\d)"
    rf"|\b{_NTH}[\s-]+(?:fiscal\s+)?quarter\b|\bquarter\s+[1-4]\b|\b{_AL_NTH}\s+trimestru\b"
    rf"|\btrim(?:estrul?)?\.?\s*(?:[1-4]|i{{1,3}}|iv|intai|{_AL_NTH})\b")

_NUMBER = r"-?\d+(?:[.,]\d+)?"
_SCALED = r"mld\.?|miliarde?|billion|bn\b|mil\.?|milioane|million|mn\b"
_NUMBER_RE = re.compile(rf"({_NUMBER})\s*(%|x\b|×|{_SCALED})?")
_LABEL_BEFORE_RE = re.compile(r"(?:fy\s*'?|(?<![a-z])[qt]\s*)$")  # the 27 of FY27, the 3 of Q3
_LABEL_AFTER_RE = re.compile(r"q(?=fy|[^a-z]|$)")  # the 3 of 3Q
_CURRENCY = r"(?:usd\b|\$|dolari\b|dollars?\b)"
# an amount per share: not a percent, not billions
_MONEY_RE = re.compile(rf"(?:\$|\busd)\s*({_NUMBER})(?![.,]?\d)(?!\s*(?:%|{_SCALED}))|({_NUMBER})\s*(?:de\s+)?{_CURRENCY}")

_UNDER = r"\b(?:below|under|less than|at most|sub|cel mult|mai mic[ai]? de|mai putin de)\b|<|≤"
_OVER = r"\b(?:above|over|more than|at least|exceeds?|peste|cel putin|mai mar[ei] de|mai mult de)\b|>|≥"
_UNDER_RE, _OVER_RE = re.compile(_UNDER), re.compile(_OVER)
# words that describe a change, and also a side when nothing says where it started
_FALL_RE = re.compile(r"\b(?:scadere|decrease|drop|falls?)\b")
_RISE_RE = re.compile(r"\b(?:crestere|increase|rise)\b")
_UP_TO_RE = re.compile(r"\b(?:up to|or less|no more than|not more than|smaller than|pana la|nu mai mult de)\b")
# "from $2.3 billion", "de la 2,3 miliarde USD", "vs. 48%": where the number was
_BASE_RE = re.compile(r"\b(?:from|de la|fa[tţ]a de|vs|versus|compared (?:to|with)|comparativ cu)\b")
_ONLY_SIDE_RE = re.compile(rf"\s*(?:{_UNDER}|{_OVER})\W*")  # "from over 70%": still where it was
_TARGET_RE = re.compile(rf"{_UNDER}|{_OVER}|\b(?:to|la)\W*$")
# after a "from", the side right before the number; "by more than 2" is the size of the change, not a level
_SIDE_BEFORE_RE = re.compile(rf"(\b(?:by|cu|of)\s+)?(?:({_UNDER})|({_OVER}))[^\w.,;-]*$")
_POINTS_RE = re.compile(r"\s*(?:de\s+)?(?:points?|puncte?|pts?|pp|bps?|basis)\b")
# the time a change is measured over: "in the last 30 days", "for 2 consecutive quarters", "over the year"
_WINDOW_RE = re.compile(r"(?:\b(?:over|in|within|during|for|pe|peste)\s+)?(?:\b(?:at least|cel putin)\s+)?(?:\bthe\s+)?"
                        r"(?:\b(?:last|past|next|ultimele|urmatoarele)\s+)?\d+[\s-]*(?:de\s+)?(?:consecutive\s+)?"
                        r"(?:zile|days?|d|saptamani|weeks?|luni|months?|trimestre|quarters?)\b"
                        r"|\bover\s+(?:(?:the|a|last|past|next|coming|one|two|three|four|few|several)\s+)*"
                        r"(?:weeks?|months?|quarters?|years?)\b")

Condition = Callable[[float], bool]
Reading = tuple[int, int, float, str]  # where the number starts and ends, its value and its unit
UNCLEAR = "unclear"


def norm(text: str) -> str:
    return (text or "").lower().replace("ț", "t").replace("ș", "s").replace("ă", "a").replace("â", "a").replace("î", "i")


def names_quarter(text: str) -> bool:
    return bool(QUARTER_RE.search(text) or _ANY_QUARTER_RE.search(norm(text)))


def _numbers(text: str) -> Iterator[Reading]:
    """The numbers of a threshold; the unit is "%", "x", "usd" (scaled) or ""."""
    for match in _NUMBER_RE.finditer(text):
        raw, unit = match.group(1), match.group(2) or ""
        if (re.fullmatch(r"20\d\d", raw) or _LABEL_BEFORE_RE.search(text[:match.start()])
                or _LABEL_AFTER_RE.match(text, match.end(1))):
            continue  # a year, a fiscal year or a quarter, not a threshold
        value = float(raw.replace(",", "."))
        if unit in ("mld.", "mld", "miliard", "miliarde", "billion", "bn"):
            value, unit = value * 1e9, "usd"
        elif unit in ("mil.", "mil", "milioane", "million", "mn"):
            value, unit = value * 1e6, "usd"
        yield match.start(), match.end(), value, "x" if unit == "×" else unit


def _amounts(text: str) -> Iterator[Reading]:
    """The amounts per share: numbers written with a dollar sign or its name."""
    for match in _MONEY_RE.finditer(text):
        yield match.start(), match.end(), float((match.group(1) or match.group(2)).replace(",", ".")), ""


def _is_base(text: str, position: int, start: int) -> bool:
    """Whether the number at `start` is a starting point: a "from" before it, and no target in between."""
    base = _BASE_RE.search(text, position, start)
    if base is None:
        return False
    between = text[base.end():start]
    return bool(_ONLY_SIDE_RE.fullmatch(between)) or not _TARGET_RE.search(between)


def _level(text: str, readings: Iterator[Reading]) -> tuple[float, str, str] | None:
    """(the first number that is not a starting point, its unit, its side). The side is "" for the words of the whole
    text to say; after a starting point only the word right before the number counts, else it is UNCLEAR."""
    after_base, position = False, 0
    for start, end, value, unit in readings:
        if _is_base(text, position, start):
            after_base, position = True, end
            continue
        if not after_base:
            return value, unit, ""
        side = _SIDE_BEFORE_RE.search(text, position, start)
        if side is None or side.group(1) or _POINTS_RE.match(text, end):
            return value, unit, UNCLEAR
        return value, unit, "below" if side.group(2) else "above"
    return None


def _threshold(text: str, readings: Iterator[Reading]) -> tuple[float, str, bool] | None:
    """(the level, its unit, True for "below it"); None when the text gives no level or no single side."""
    found = _level(text, readings)
    if found is None or found[2] == UNCLEAR:
        return None
    value, unit, side = found
    if side:
        return value, unit, side == "below"
    below = bool(_UNDER_RE.search(text) or _FALL_RE.search(text))
    above = bool(_OVER_RE.search(text) or _RISE_RE.search(text))
    # neither or both: "34.91 bn (median)" says no direction
    return None if below == above else (value, unit, below)


def value_condition(threshold: str, unit: str) -> Condition | None:
    """The condition a threshold puts on a value of this unit, as written ("below 70%", "≥ 3.84 USD")."""
    rule = norm(threshold).strip()
    if rule in ("positive", "pozitiv", "pozitiva", "> 0", ">0"):
        return lambda v: v > 0
    if rule in ("negative", "negativ", "negativa"):
        return lambda v: v < 0
    rule = _WINDOW_RE.sub(" ", rule)
    found = _threshold(rule, _numbers(rule))
    if found is None:
        return None
    level, level_unit, below = found
    if level_unit != unit and not (level_unit == "" and unit in ("x", "usd_share", "%")):
        return None
    return (lambda v: v < level) if below else (lambda v: v > level)


def revision_condition(threshold: str) -> tuple[str, Condition] | None:
    """What a threshold asks of the EPS revisions: ("level", …) of the consensus in dollars ("below 15.00 USD"), or
    ("change", …) of its change in percent ("negative revisions", "more than 10% down", "< -5%"). None for anything
    else, such as a number of revisions (">5 downward"), which the verified data does not hold."""
    rule = _WINDOW_RE.sub(" ", norm(threshold))
    if re.search(_CURRENCY, rule):
        found = _threshold(rule, _amounts(rule))
        if found is None or "%" in rule:  # with a percent too, the side can belong to either
            return None
        level, _unit, below = found
        return "level", ((lambda v: v < level) if below else (lambda v: v > level))
    return _change_condition(rule)


def _change_condition(rule: str) -> tuple[str, Condition] | None:
    down = any(word in rule for word in ("negativ", "in jos", "down", "scadere"))
    up = any(word in rule for word in ("in sus", "upward", "positive", "continuarea"))
    size, unit, side = _level(rule, _numbers(rule)) or (0.0, "%", "")
    if unit != "%" or side == UNCLEAR:
        return None
    under, over = bool(_UNDER_RE.search(rule)), bool(_OVER_RE.search(rule))
    if down != up:
        if size > 0 and (under or _UP_TO_RE.search(rule)):  # "down by less than 10%": two limits, not one
            return None
        return "change", ((lambda v: v < -abs(size)) if down else (lambda v: v > abs(size)))
    if up or under == over or not re.search(r"[+-]\s*\d", rule):  # no side, or no sign that says which one
        return None
    return "change", ((lambda v: v < size) if under else (lambda v: v > size))
