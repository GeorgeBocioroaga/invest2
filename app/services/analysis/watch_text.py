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
_SCALED = r"mld\.?|miliarde?|billion|bn\b|milioane|million|mil\.?|mn\b"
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
# after a "from", the side right before the number; "over 3" can be the size of the change, "to over 3" is a level
_SIDE_BEFORE_RE = re.compile(rf"(?:\b(to|la)\s+)?(?:({_UNDER})|({_OVER}))[^\w.,;-]*$")
_LOOSE_SIDE = r"(?:more than|less than|at least|at most|mai mult de|mai putin de|cel putin|cel mult)"
_LOOSE_SIDE_RE = re.compile(rf"{_LOOSE_SIDE}|over|peste")

# The size of a change, not a level: "by more than 2", "increase of 3%", "expands at least 3%", "up >3%", "2 points"
_GROWS = (r"(?:up|higher|expan\w+|improv\w+|ris(?:e|es|ing)|rose|increas\w+|grow\w*|grew|gain\w*|climb\w*|jump\w*|widen\w*"
          r"|urc\w*|crest\w*|cresc\w*|imbunatat\w*|extind\w*|majora\w*|avans\w*)")
_SHRINKS = (r"(?:down|lower|fall\w*|fell|drop\w*|declin\w*|decreas\w*|reduc\w*|contract\w*|shrink\w*|narrow\w*|slip\w*"
            r"|compres\w*|comprim\w*|deterior\w*|worsen\w*|cut|cuts|scad\w*|scaz\w*|cobor\w*|diminu\w*)")
_CHANGE = rf"\b(?:{_GROWS}|{_SHRINKS})\b"
_NEW_CLAUSE = r"(?:to|la|at|and|si|is|it|stay\w*|remain\w*|ramane|hold\w*|keep\w*)"  # "improves and stays at least 65%"
_SIZE_SIDE = rf"(?:{_LOOSE_SIDE}|greater than|larger than|exceeding|mai mar[ei] de|mai mic[ai]? de)"
_CHANGE_NOUN = (r"(?:up|down|expansion|increase|gain|improvement|growth|rise|decrease|decline|drop|reduction|contraction"
                r"|compression)")
_ABOUT = (r"(?:(?:about|around|roughly|approximately|circa|aproximativ|an?|another|additional|further|extra|full)\s+)*"
          r"(?:usd?\b\s*)?")
_SIZE_BEFORE_RE = re.compile(
    rf"(?:\b(?:by|cu)\s+(?:(?:{_UNDER}|{_OVER})\s*)?|{_CHANGE}\s+(?:(?:of|de)\s+(?:(?:{_UNDER}|{_OVER})\s*)?)?"
    rf"|{_CHANGE}(?:\s+(?!{_NEW_CLAUSE}\b)[a-z]+){{0,4}}\s+{_SIZE_SIDE}\s+|\b{_CHANGE_NOUN}\s+over\s+"
    rf"|\b{_GROWS}\s*[<>≤≥]|\b{_SHRINKS}\s*[>≥]){_ABOUT}[^\w.,;<>≤≥-]*$")
_SIZE_AFTER_RE = re.compile(
    r"\s*(?:up|down|higher|lower|better|worse|above|below|peste|sub|increase|decrease|rise|drop|fall|decline"
    r"|improvement|expansion|contraction|growth|crestere|scadere|in plus|in minus)\b"
    r"(?!\s+(?:from|to|de la|la|vs|versus|fata)\b)")
_POINTS_RE = re.compile(r"[\s-]*(?:de\s+)?(?:(?:full|percentage|percent)\s+)?(?:points?|puncte?|pts?|p\.?p|bps?|basis)\b")

# "not below 70%", "nu mai mult de 3x", "no downward revisions": the opposite, or nothing at all
_NEGATED_RE = re.compile(
    rf"(?:\b(?:no|not|nu|never|nici\w*|neither|nor|without|fara|cannot|zero|fail(?:s|ed)? to|unable to|unless|fewer|mai putine"
    rf"|(?:lack|absence|reversal) of|lipsa|absenta|incetarea)\b|\b\w+n['’]t\b)(?:\s+[a-z'-]+){{0,4}}?[\s(]*"
    rf"(?:{_UNDER}|{_OVER}|{_CHANGE}"
    r"|\b(?:downward|upward|negativ\w*|positiv\w*|pozitiv\w*|in jos|in sus|revizi\w*|revisions?)\b)"
    r"|\bnon[\s-]?(?:negativ|positiv|pozitiv)")
_SIGN_RE = re.compile(r"(?<![\w%.)])(?:-|\bminus\s+)((?:us)?\$)\s*(?=\d)|\bminus\s+(?=\d)")  # "-$4 billion"
# the time a change is measured over: "in the last 30 days", "for 2 consecutive quarters", "over the year"
_WINDOW_RE = re.compile(r"(?:\b(?:over|in|within|during|for|pe|peste)\s+)?(?:\b(?:at least|cel putin)\s+)?(?:\bthe\s+)?"
                        r"(?:\b(?:last|past|next|ultimele|urmatoarele)\s+)?\d+[\s-]*(?:de\s+)?(?:consecutive\s+)?"
                        r"(?:zile|days?|d|saptamani|weeks?|luni|months?|trimestre|quarters?)\b"
                        r"|\bover\s+(?:(?:the|a|last|past|next|coming|one|two|three|four|few|several)\s+)*"
                        r"(?:weeks?|months?|quarters?|years?)\b")

_PLAIN = str.maketrans("țșăâî\u2212", "tsaai-")

Condition = Callable[[float], bool]
Reading = tuple[int, int, float, str]  # where the number starts and ends, its value and its unit
UNCLEAR = "unclear"


def norm(text: str) -> str:
    """Lower case, without Romanian diacritics, with the typographic minus sign written as a hyphen."""
    return (text or "").lower().translate(_PLAIN)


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


def _is_negated(text: str, start: int, end: int) -> bool:
    """Whether a "not" turns the side of this number around. What follows a number that already has its side ("below
    70%, with no increase in costs") is about something else."""
    has_side = _UNDER_RE.search(text, 0, start) or _OVER_RE.search(text, 0, start)
    return bool(_NEGATED_RE.search(text, 0, end if has_side else len(text)))


def _side_after_base(text: str, position: int, start: int) -> str:
    """The side of a number that follows a starting point, said right before it: "from 72% to below 70%"."""
    side = _SIDE_BEFORE_RE.search(text, position, start)
    if side is None:
        return UNCLEAR
    if side.group(1) is None and _LOOSE_SIDE_RE.fullmatch(side.group(2) or side.group(3)):
        return UNCLEAR  # "from 72%, more than 3%": a new level or the size of the change
    return "below" if side.group(2) else "above"


def _level(text: str, readings: Iterator[Reading], *, sizes: bool = False) -> tuple[float, str, str] | None:
    """(the first number that is not a starting point, its unit, its side). The side is "" for the words of the whole
    text to say; after a starting point only the word right before the number counts. UNCLEAR when the side is negated
    or when the number is the size of a change: `sizes` is True where a change in percent is what is asked for."""
    after_base, position = False, 0
    for start, end, value, unit in readings:
        if _is_base(text, position, start):
            after_base, position = True, end
            continue
        is_size = not sizes and (_SIZE_BEFORE_RE.search(text, position, start) or _SIZE_AFTER_RE.match(text, end))
        if is_size or _POINTS_RE.match(text, end) or _is_negated(text, start, end):
            return value, unit, UNCLEAR
        return value, unit, _side_after_base(text, position, start) if after_base else ""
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


def _rule(threshold: str) -> str:
    """The text to read a number from: without the time a change is measured over, and with "-$4" as "$-4"."""
    return _WINDOW_RE.sub(" ", _SIGN_RE.sub(lambda sign: f"{sign.group(1) or ''}-", norm(threshold).strip()))


def value_condition(threshold: str, unit: str) -> Condition | None:
    """The condition a threshold puts on a value of this unit, as written ("below 70%", "≥ 3.84 USD")."""
    rule = _rule(threshold)
    if rule in ("positive", "pozitiv", "pozitiva", "> 0", ">0"):
        return lambda v: v > 0
    if rule in ("negative", "negativ", "negativa"):
        return lambda v: v < 0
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
    rule = _rule(threshold)
    if re.search(_CURRENCY, rule):
        found = _threshold(rule, _amounts(rule))
        if found is None or "%" in rule:  # with a percent too, the side can belong to either
            return None
        level, _unit, below = found
        return "level", ((lambda v: v < level) if below else (lambda v: v > level))
    return _change_condition(rule)


def _change_condition(rule: str) -> tuple[str, Condition] | None:
    if _NEGATED_RE.search(rule):
        return None
    down = any(word in rule for word in ("negativ", "in jos", "down", "scadere"))
    up = any(word in rule for word in ("in sus", "upward", "positive", "continuarea"))
    size, unit, side = _level(rule, _numbers(rule), sizes=True) or (0.0, "%", "")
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
