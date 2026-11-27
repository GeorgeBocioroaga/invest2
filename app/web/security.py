"""Cross-site request guard (WP-02, defect F-13): the app has no login, so any web page open in the same browser
could POST to 127.0.0.1:8000 (change the settings, start jobs, load the local model). Browsers say where a request
comes from; a request that changes something (POST / PUT / PATCH / DELETE) is refused with 403 when:

- its `Origin` is not this app: the host must be a local name (127.0.0.1, localhost, ::1 or LOCAL_HOSTS) and the
  same host:port the request was sent to. This also refuses DNS rebinding (a hostile name that resolves to
  127.0.0.1: the browser sends that name as Origin) and `Origin: null` (sandboxed frames, file pages);
- or `Sec-Fetch-Site: cross-site` (sent by current browsers even where Origin is missing).

Requests with neither header (curl, scripts, the CLI, the tests) pass: they do not come from a web page.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.i18n import _

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
LOCAL_NAMES = ("127.0.0.1", "localhost", "::1")


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers") or []:
        if key == name:
            return value.decode("latin-1")
    return None


def _host_and_port(netloc: str) -> tuple[str, str]:
    parts = urlsplit(f"//{netloc}")
    return (parts.hostname or "").lower(), str(parts.port or "")


def origin_allowed(origin: str, host_header: str | None, local_names: tuple[str, ...] = LOCAL_NAMES) -> bool:
    if not origin or origin == "null":
        return False
    parsed = urlsplit(origin)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    if parsed.hostname.lower() not in local_names:
        return False
    if host_header:
        origin_port = str(parsed.port or (443 if parsed.scheme == "https" else 80))
        host, port = _host_and_port(host_header)
        return host == parsed.hostname.lower() and (port or origin_port) == origin_port
    return True


class SameOriginMiddleware:
    def __init__(self, app: ASGIApp, local_names: tuple[str, ...] = LOCAL_NAMES) -> None:
        self.app = app
        self.local_names = tuple(n.strip().lower() for n in local_names if n.strip())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("method", "GET").upper() in UNSAFE_METHODS:
            origin = _header(scope, b"origin")
            fetch_site = (_header(scope, b"sec-fetch-site") or "").lower()
            refused = fetch_site == "cross-site" or (
                origin is not None and not origin_allowed(origin, _header(scope, b"host"), self.local_names))
            if refused:
                response = PlainTextResponse(_("Refused: the request did not come from this app's own pages."),
                                             status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
