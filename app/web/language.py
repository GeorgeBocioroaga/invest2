"""Language selection for each request: the `lang` cookie, set by GET /lang/<code>?next=<path>."""

from __future__ import annotations

from http.cookies import SimpleCookie

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse

from app.core import i18n

router = APIRouter()
ONE_YEAR = 365 * 24 * 3600


def _safe_next(path: str | None) -> str:
    """Only paths on this site (no „//evil.com" or „https://…"): the switch must not become an open redirect."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path


@router.get("/lang/{code}")
def switch_language(code: str, next: str | None = Query(None)):  # noqa: A002 — „next" is the query name
    response = RedirectResponse(_safe_next(next), status_code=303)
    lang = i18n.normalize(code)
    if lang:
        response.set_cookie(i18n.COOKIE_NAME, lang, max_age=ONE_YEAR, samesite="lax")
    return response


class LanguageMiddleware:
    """Pure ASGI middleware: sets the request language (cookie → default) in a context variable and in
    request.state.lang, so templates, routes and the services they call all see the same language."""

    def __init__(self, app, default: str = i18n.DEFAULT_LANGUAGE) -> None:
        self.app = app
        self.default = i18n.normalize(default) or i18n.DEFAULT_LANGUAGE

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        lang = self.default
        for name, value in scope.get("headers") or []:
            if name == b"cookie":
                cookie = SimpleCookie()
                try:
                    cookie.load(value.decode("latin-1"))
                except Exception:  # cookie malformat: rămâne limba implicită
                    continue
                if i18n.COOKIE_NAME in cookie:
                    lang = i18n.normalize(cookie[i18n.COOKIE_NAME].value) or lang
        scope.setdefault("state", {})["lang"] = lang
        token = i18n.set_lang(lang)
        try:
            await self.app(scope, receive, send)
        finally:
            i18n.reset_lang(token)
