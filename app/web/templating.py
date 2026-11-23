from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from markupsafe import Markup, escape

from app.core import i18n

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
# Versiune pentru cache-busting: browserul reîncarcă CSS-ul când fișierul se schimbă
templates.env.globals["static_version"] = int(max(
    path.stat().st_mtime for path in (STATIC_DIR / "css" / "styles.css", STATIC_DIR / "css" / "console.css",
                                      STATIC_DIR / "js" / "shell.js") if path.exists()))


def _request_lang(context: Any) -> str:
    request = context.get("request") if context else None
    lang = getattr(getattr(request, "state", None), "lang", None) if request is not None else None
    return i18n.normalize(lang) or i18n.get_lang()


@pass_context
def _translate(context: Any, message: Any, **params: Any) -> str:
    """{{ _("Generated %(age)s ago", age=x) }} — plain text, escaped by Jinja like any other value."""
    return i18n.gettext(message, _request_lang(context), **params)


@pass_context
def _translate_markup(context: Any, message: Any, **params: Any) -> Markup:
    """{{ _m("Values in <b>bold</b> are %(what)s", what=x) }} — for trusted strings that contain HTML;
    the parameters are escaped."""
    text = i18n.translate(message, _request_lang(context))
    return Markup(text % {k: escape(v) for k, v in params.items()}) if params else Markup(text)


@pass_context
def _current_lang(context: Any) -> str:
    return _request_lang(context)


templates.env.globals.update(_=_translate, _m=_translate_markup, current_lang=_current_lang,
                             languages=i18n.LANGUAGES)
