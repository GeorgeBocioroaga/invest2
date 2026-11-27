"""Every literal UI string passed to _() / _m() in templates and code has a Romanian translation (principle P6;
docs/OPUS_5_5_IMPLEMENTATION_PLAN.md §0.2 rule 3: each new string needs its key in app/locales/ro/*.json)."""

from __future__ import annotations

import re
from pathlib import Path

from app.core.i18n import catalog

ROOT = Path(__file__).resolve().parents[1]
LITERAL = re.compile(r"""\b_m?\(\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')""")
# the same in both languages (a statistic's symbol, quartile labels)
SAME_IN_ROMANIAN = {"t", "Q4 − Q1"}
NOT_UI_TEXT = {"Values in <b>bold</b> are %(what)s"}  # the usage example in templating.py's docstring


def _literals():
    files = [*ROOT.joinpath("app/web").rglob("*.html"), *ROOT.joinpath("app/web").rglob("*.py"),
             *ROOT.joinpath("app/services").rglob("*.py"), *ROOT.joinpath("app/tasks").rglob("*.py")]
    for path in files:
        for match in LITERAL.finditer(path.read_text(encoding="utf-8")):
            text = match.group(1) if match.group(1) is not None else match.group(2)
            # skipped: escaped quotes inside a template literal, and the first piece of an implicit
            # "..." "..." concatenation (the scan sees only that piece)
            if text and "\\" not in text and not text.endswith(" "):
                yield text, path.relative_to(ROOT)


def test_every_literal_ui_string_has_a_romanian_translation():
    ro = catalog("ro")
    known = SAME_IN_ROMANIAN | NOT_UI_TEXT
    missing = sorted({f"{path}: {text}" for text, path in _literals() if text not in ro and text not in known})
    assert missing == []
