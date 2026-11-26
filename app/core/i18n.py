"""Interface and report language. English is the primary language; Romanian is a translation.

- Every user-facing string in code and templates is written in English and passed through `_()`.
- Romanian translations live in `app/locales/ro/*.json` ({"English text": "Romanian text"}); the files are merged,
  so each area of the app can keep its own file. A missing translation falls back to English.
- The language of a request comes from the `lang` cookie (set by /lang/<code>), else DEFAULT_LANGUAGE.
- Text stored before the switch to English (e.g. labels saved in old analyses) is Romanian; in English mode it is
  translated back through the reverse catalog when an exact entry exists.

Placeholders use %(name)s: `_("Generated %(age)s ago", age="5 min")`. Formatting happens only when parameters are
given, so a literal "%" needs no escaping in a string without parameters.
"""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar, Token
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

LANGUAGES = {"en": "English", "ro": "Română"}
DEFAULT_LANGUAGE = "en"
COOKIE_NAME = "lang"
LOCALES_DIR = Path(__file__).resolve().parents[1] / "locales"

_current: ContextVar[str] = ContextVar("lang", default=DEFAULT_LANGUAGE)


def normalize(code: Any) -> str | None:
    value = str(code or "").strip().lower()[:2]
    return value if value in LANGUAGES else None


@lru_cache(maxsize=None)
def catalog(lang: str) -> dict[str, str]:
    """All translations for a language, merged from every JSON file in app/locales/<lang>/."""
    merged: dict[str, str] = {}
    folder = LOCALES_DIR / lang
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            logger.error("locale_file_invalid", extra={"file": str(path), "error": str(exc)})
            continue
        merged.update({str(k): str(v) for k, v in data.items() if v})
    return merged


@lru_cache(maxsize=None)
def _reverse(lang: str) -> dict[str, str]:
    return {translated: english for english, translated in catalog(lang).items()}


def reload() -> None:
    catalog.cache_clear()
    _reverse.cache_clear()


def get_lang() -> str:
    return _current.get()


def set_lang(code: Any) -> Token:
    return _current.set(normalize(code) or DEFAULT_LANGUAGE)


def reset_lang(token: Token) -> None:
    _current.reset(token)


def translate(message: Any, lang: str | None = None) -> str:
    text = "" if message is None else str(message)
    lang = normalize(lang) or get_lang()
    if lang == "en":
        # text saved in Romanian by older versions of the app → English when an exact entry exists
        return _reverse("ro").get(text, text)
    return catalog(lang).get(text, text)


def gettext(message: Any, lang: str | None = None, **params: Any) -> str:
    text = translate(message, lang)
    if params:
        try:
            return text % params
        except (KeyError, TypeError, ValueError):
            # "message" is a reserved LogRecord field: using it as an extra key made this warning itself raise
            logger.warning("translation_format_failed", extra={"msgid": str(message)[:80]})
            try:
                return str(message) % params
            except (KeyError, TypeError, ValueError):
                return str(message)  # a stray "%" in the English text too: show it unformatted, never a 500
    return text


def ngettext(singular: str, plural: str, count: int, lang: str | None = None, **params: Any) -> str:
    return gettext(singular if count == 1 else plural, lang, count=count, **params)


_ = gettext


def language_name(code: str | None = None) -> str:
    """English name of the language, used in prompts: „Write all text in Romanian"."""
    return {"en": "English", "ro": "Romanian"}[normalize(code) or get_lang()]
