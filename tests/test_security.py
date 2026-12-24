"""Security (WP-02, defects F-03 and F-13): page reading validates every redirect hop before following it, local
addresses are refused in every form, cross-site POSTs are refused, the pages load nothing from a CDN, and the
sidebar script escapes the data it puts in the page. No network: the DNS lookup and the HTTP transport are fakes."""

from __future__ import annotations

import re
import socket
from pathlib import Path

import httpx
import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.config import Settings
from app.main import app
from app.services import web_search
from app.services.web_search import PageError

PUBLIC_IP = "93.184.216.34"
ARTICLE = ("<html><head><title>Results</title></head><body><article>" + "".join(
    f"<p>Revenue rose {n}% to ${n + 1}.{n} billion in quarter {n}, the company said in its statement number {n}.</p>"
    for n in range(1, 13)) + "</article></body></html>")
ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "app" / "web" / "templates"
STATIC = ROOT / "app" / "web" / "static"


@pytest.fixture()
def fake_net(monkeypatch):
    """example.com / news.example resolve to a public address; IP literals resolve to themselves. Every request
    the HTTP client would send is recorded instead of sent."""
    sent: list[str] = []
    routes: dict[str, httpx.Response] = {}
    real_getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, port, *args, **kwargs):
        if host in ("example.com", "news.example", "www.example.com"):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    def handle_request(self, request):
        sent.append(str(request.url))
        response = routes.get(str(request.url))
        if response is None:
            return httpx.Response(200, html=ARTICLE)
        return httpx.Response(response.status_code, headers=response.headers, content=response.content)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return sent, routes


def test_redirect_to_localhost_is_refused_before_it_is_requested(fake_net):
    sent, routes = fake_net
    routes["https://example.com/story"] = httpx.Response(302, headers={"location": "http://127.0.0.1:8000/admin/status"})
    with pytest.raises(PageError, match="address on the local network"):
        web_search.read_page("https://example.com/story")
    assert sent == ["https://example.com/story"]  # the local address was never contacted


def test_relative_redirect_to_a_public_page_is_followed(fake_net):
    sent, routes = fake_net
    routes["https://example.com/a"] = httpx.Response(301, headers={"location": "/b"})
    routes["https://example.com/b"] = httpx.Response(302, headers={"location": "https://news.example/c"})
    page = web_search.read_page("https://example.com/a")
    assert sent == ["https://example.com/a", "https://example.com/b", "https://news.example/c"]
    assert page["url"] == "https://news.example/c" and "Revenue rose" in page["text"]


def test_redirect_loop_stops(fake_net):
    _sent, routes = fake_net
    routes["https://example.com/loop"] = httpx.Response(302, headers={"location": "https://example.com/loop"})
    with pytest.raises(PageError, match="redirect"):
        web_search.read_page("https://example.com/loop")


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost:1234/v1/models", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
    "http://[::ffff:10.0.0.5]/", "http://169.254.169.254/latest/meta-data/", "http://10.1.2.3/", "http://0.0.0.0/",
    "file:///etc/passwd", "ftp://example.com/x",
])
def test_local_and_non_http_addresses_are_refused(url):
    with pytest.raises(PageError):
        web_search._check_public_url(url)


def test_ipv4_mapped_address_is_checked_as_ipv4():
    assert web_search.blocked_address("::ffff:127.0.0.1")
    assert web_search.blocked_address("::ffff:192.168.1.1")
    assert not web_search.blocked_address(PUBLIC_IP)


# ── CSRF: cross-site POSTs ───────────────────────────────────────────────────

@pytest.fixture()
def client():
    return TestClient(app)


def test_cross_site_post_is_refused(client):
    response = client.post("/settings", data={}, headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


@pytest.mark.parametrize("origin", ["null", "http://evil.example:8000", "http://127.0.0.1.evil.example"])
def test_other_foreign_origins_are_refused(client, origin):
    # evil.example:8000 is the DNS-rebinding case: a hostile name resolving to 127.0.0.1
    assert client.post("/watchlist/toggle", data={"symbol": "MU"}, headers={"Origin": origin}).status_code == 403


def test_cross_site_fetch_metadata_is_refused(client):
    assert client.post("/api/lmstudio/stop", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_same_origin_and_non_browser_posts_pass_the_check(client, monkeypatch):
    monkeypatch.setattr("app.web.routes.admin.run_job", lambda name, raise_if_busy=False: {"status": "ok"})
    local = TestClient(app, base_url="http://127.0.0.1:8000")
    assert local.post("/admin/ranking/now?sync=1", headers={"Origin": "http://127.0.0.1:8000"}).status_code == 200
    assert client.post("/admin/ranking/now?sync=1").status_code == 200  # no Origin: curl, scripts, the CLI


def test_get_requests_are_not_checked(client):
    assert client.get("/disclaimer", headers={"Origin": "https://evil.example"}).status_code == 200


# ── Proxy headers (WP-07B, defect D-05) ──────────────────────────────────────

def _client_seen_through(trusted_hosts, peer: str) -> dict:
    """The client address and scheme an app sees when `peer` sends X-Forwarded-* headers."""
    async def echo(scope, receive, send):
        await JSONResponse({"client": scope["client"][0], "scheme": scope["scheme"]})(scope, receive, send)

    browser = TestClient(ProxyHeadersMiddleware(echo, trusted_hosts=trusted_hosts), client=(peer, 50000))
    return browser.get("/", headers={"X-Forwarded-For": "198.51.100.7", "X-Forwarded-Proto": "https"}).json()


def test_forwarded_headers_are_believed_only_from_this_pc_by_default():
    trusted = Settings(_env_file=None).trusted_proxy_hosts
    assert trusted == ["127.0.0.1", "::1"]
    assert _client_seen_through(trusted, "203.0.113.9") == {"client": "203.0.113.9", "scheme": "http"}
    for proxy in ("127.0.0.1", "::1"):
        assert _client_seen_through(trusted, proxy) == {"client": "198.51.100.7", "scheme": "https"}


@pytest.mark.parametrize("value, expected", [
    ("10.0.0.2, 172.17.0.0/16 ,", ["10.0.0.2", "172.17.0.0/16"]), ("", []), ("*", ["*"])])
def test_trusted_proxy_hosts_setting(value, expected):
    assert Settings(_env_file=None, TRUSTED_PROXY_HOSTS=value).trusted_proxy_hosts == expected


def test_every_peer_is_trusted_only_when_asked_for():
    assert _client_seen_through(["*"], "203.0.113.9")["client"] == "198.51.100.7"
    assert _client_seen_through([], "127.0.0.1")["client"] == "127.0.0.1"


def test_the_app_uses_the_trusted_proxy_setting():
    from app.main import settings as app_settings

    [proxy] = [m for m in app.user_middleware if m.cls is ProxyHeadersMiddleware]
    assert proxy.kwargs == {"trusted_hosts": app_settings.trusted_proxy_hosts}


# ── No CDN, escaped sidebar data ─────────────────────────────────────────────

def test_pages_load_no_script_style_or_font_from_a_cdn():
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    assert "unpkg.com" not in base and "fonts.googleapis.com" not in base and "fonts.gstatic.com" not in base
    for src in re.findall(r'<(?:script|link)[^>]+(?:src|href)="([^"]+)"', base):
        assert not src.startswith(("http://", "https://", "//")), src
    for name in ("htmx-1.9.12.min.js", "alpine-3.14.9.min.js", "Geist-Variable.woff2", "GeistMono-Variable.woff2"):
        assert list((STATIC / "vendor").rglob(name)), name


def test_rendered_page_uses_the_vendored_files(client):
    html = client.get("/disclaimer").text
    assert "/static/vendor/htmx-1.9.12.min.js" in html and "/static/vendor/alpine-3.14.9.min.js" in html
    assert "unpkg.com" not in html and "googleapis" not in html


def test_shell_script_escapes_server_data():
    js = (STATIC / "js" / "shell.js").read_text(encoding="utf-8")
    assert "const esc =" in js
    for raw in ("(s.job || {}).message || \"?\" }", "s.loaded[0] +", "model: s.target }"):
        assert raw not in js, raw


def test_docker_publishes_on_localhost_only():
    compose = (Path(__file__).resolve().parents[1] / "docker-compose.yml").read_text(encoding="utf-8")
    assert '"127.0.0.1:8000:8000"' in compose and '"8000:8000"' not in compose


def test_compose_runs_only_the_web_service():
    """D5: PostgreSQL is out."""
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert re.findall(r"^  (\w+):", compose.split("services:")[1], re.MULTILINE) == ["web"]
    assert "postgres" not in compose.lower() and "pgdata" not in compose


def _docker_ignores(path: str) -> bool:
    """Docker's rules, enough for this file: patterns start at the root, `**` spans folders, a matched folder takes
    its contents along, the last matching line wins, `!` brings a path back."""
    ignored = False
    for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines():
        pattern = line.strip()
        if not pattern or pattern.startswith("#"):
            continue
        keep, pattern = pattern.startswith("!"), pattern.lstrip("!").strip("/")
        regex = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*", "[^/]*")
        if re.fullmatch(f"{regex}(?:/.*)?", path):
            ignored = not keep
    return ignored


@pytest.mark.parametrize("path", [
    ".env", ".env.local", "app/.env", ".git/config", "data/app.db", "data/app.db-wal", "data/backups/app_auto.db",
    "copy.db", "x/copy.db-shm", "x/copy.sqlite3", "server.log", "app/core/__pycache__/config.cpython-313.pyc",
    ".venv/Lib/x.py", "venv/x.py", ".pytest_cache/v", ".mypy_cache/x", ".ruff_cache/x",
    "PIMS_TR_PESTICIDE_RESIDUES_MRL_LANGUAGE.json", "79000787036.pdf", "invest2_imbunatatiri.zip",
    "Screenshot 2026-06-01 222018.png", "design-demos/a/b/shot.png",
])
def test_the_docker_image_leaves_out_secrets_and_local_data(path):
    assert _docker_ignores(path)


@pytest.mark.parametrize("path", [
    ".env.example", "requirements.txt", "alembic.ini", "alembic/versions/0001_create_tables.py", "app/main.py",
    "app/db/session.py", "app/locales/ro/pages.json", "app/web/static/vendor/htmx-1.9.12.min.js",
    "eval/ticker_precision.jsonl",
])
def test_the_docker_image_keeps_what_the_app_needs(path):
    assert not _docker_ignores(path)


def test_ticker_page_escapes_the_reddit_summary_before_formatting_it():
    """The summary is model output about Reddit posts (untrusted text): escaped, then only **bold** becomes <strong>."""
    page = (TEMPLATES / "ticker.html").read_text(encoding="utf-8")
    assert "escHtml(l).replace(" in page and "${data.error}" not in page and "${e.message}" not in page


# ── PDF pages (WP-06, optional pypdf) ────────────────────────────────────────

def test_a_pdf_page_is_read_with_pypdf_when_installed(fake_net, monkeypatch):
    import sys
    import types

    _sent, routes = fake_net
    routes["https://example.com/deck.pdf"] = httpx.Response(200, headers={"content-type": "application/pdf"},
                                                            content=b"%PDF-1.7 fake")

    class Page:
        def extract_text(self):
            return "Data center revenue was $4.1 billion in the quarter, up 63% year over year. " * 5

    class Reader:
        def __init__(self, stream):
            self.pages, self.metadata = [Page(), Page()], types.SimpleNamespace(title="Q3 investor presentation")

    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=Reader))
    page = web_search.read_page("https://example.com/deck.pdf")
    assert page["title"] == "Q3 investor presentation" and "$4.1 billion" in page["text"]


def test_a_pdf_without_pypdf_is_refused_gracefully(fake_net, monkeypatch):
    import sys

    _sent, routes = fake_net
    routes["https://example.com/deck.pdf"] = httpx.Response(200, headers={"content-type": "application/pdf"},
                                                            content=b"%PDF-1.7 fake")
    monkeypatch.setitem(sys.modules, "pypdf", None)  # import fails
    with pytest.raises(PageError, match="pypdf"):
        web_search.read_page("https://example.com/deck.pdf")
