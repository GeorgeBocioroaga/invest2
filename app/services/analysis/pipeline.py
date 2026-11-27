"""The building blocks of a generation (used by builder.py): the choices made on the page (ReportOptions), the errors,
the daemon threads the stages run in (with a cancellation check every second and the checkpoint of each stage), and
the context of the Gemini research prompt."""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future, TimeoutError as FutureTimeout
from dataclasses import dataclass
from typing import Any, Callable

from app.core import i18n
from app.core.config import Settings
from app.services import web_search
from app.services.analysis.indicators import _known_summary
from app.services.analysis.progress import Cancelled, Progress
from app.services.analysis.quarters import FiscalQuarter
from app.services.analysis.sectors import Playbook
from app.services.analysis.verified_data import _period_labels
from app.services.page_cache import PageCache

MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


class AnalysisBusyError(RuntimeError):
    pass


class ReportError(RuntimeError):
    """Raportul nu s-a putut scrie; păstrează cercetarea web deja făcută (minute de model), ca s-o afișăm."""

    def __init__(self, message: str, web: dict[str, Any] | None = None, web_error: str | None = None) -> None:
        super().__init__(message)
        self.web, self.web_error = web, web_error


PROVIDERS = ("auto", "local", "gemini")


@dataclass(frozen=True)
class ReportOptions:
    """Alegerile din pagină pentru o generare; None = valoarea din setări (/settings sau .env)."""
    provider: str | None = None  # auto / local / gemini
    web: bool | None = None  # modelul local caută pe internet înainte de raport
    sector: str | None = None  # cheia profilului de sector; None / „auto" = detectare automată
    lang: str | None = None  # limba textelor raportului (en / ro); None = limba cererii (cookie), altfel engleza
    gemini_model: str | None = None  # model Gemini ales pentru această rulare; None = modelul din /settings / .env
    gemini_key: str | None = None  # profilul de cheie API (id, niciodată cheia brută); None = profilul activ

    @classmethod
    def parse(cls, provider: str | None = None, web: str | bool | None = None,
              sector: str | None = None, lang: str | None = None,
              gemini_model: str | None = None, gemini_key: str | None = None) -> "ReportOptions":
        from app.services.runtime_settings import validate_model_id

        chosen = (provider or "").strip().lower()
        flag = web if isinstance(web, bool) or web is None else str(web).strip().lower() in ("1", "true", "da", "on")
        try:
            clean_model = validate_model_id(gemini_model) or None
        except ValueError:
            clean_model = None
        clean_key = (gemini_key or "").strip().lower() or None
        return cls(provider=chosen if chosen in PROVIDERS else None, web=flag,
                   sector=(sector or "").strip().lower() or None, lang=i18n.normalize(lang),
                   gemini_model=clean_model, gemini_key=clean_key)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"provider": self.provider, "web": self.web, "sector": self.sector, "lang": self.lang}
        if self.gemini_model:
            data["gemini_model"] = self.gemini_model
        if self.gemini_key:
            data["gemini_key"] = self.gemini_key
        return data


# ── Utilitare ────────────────────────────────────────────────────────────────

def _spawn(fn, *args, **kwargs) -> Future:
    """Runs fn in a daemon thread. Unlike a ThreadPoolExecutor, a daemon thread never delays the app's exit
    (Ctrl+C, --reload) while a Gemini call or a cancelled step is still finishing."""
    future: Future = Future()

    def runner() -> None:
        if not future.set_running_or_notify_cancel():
            return
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as exc:  # noqa: BLE001 - handed to the waiting thread
            future.set_exception(exc)

    threading.Thread(target=runner, name=f"analysis-{getattr(fn, '__name__', 'job')}", daemon=True).start()
    return future


def _wait(future: Future, progress: Progress, timeout: float | None = None) -> Any:
    """future.result(), checking for cancellation every second."""
    waited = 0.0
    while True:
        try:
            return future.result(timeout=1.0)
        except FutureTimeout:
            progress.check()
            waited += 1.0
            if timeout is not None and waited >= timeout:
                raise


def _staged(progress: Progress, name: str, fn, *args, **kwargs) -> Any:
    """Runs one stage: reuses its output from an earlier attempt (resume), otherwise runs and saves it."""
    saved = progress.saved(name)
    if saved is not None:
        progress.stage(name, "reused")
        return saved
    progress.stage(name, "running")
    started = time.monotonic()
    try:
        result = fn(*args, **kwargs)
    except Cancelled:
        raise
    except Exception:
        progress.stage(name, "failed")
        raise
    progress.save(name, result, round(time.monotonic() - started, 1))
    progress.stage(name, "done")
    return result


def _clean_list(items: Any, limit: int, keys: tuple[str, ...]) -> list[dict[str, str]]:
    result = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and any(item.get(k) for k in keys):
            result.append({k: str(item.get(k) or "").strip() for k in keys})
        if len(result) >= limit:
            break
    return result


def _research_context(symbol: str, profile: dict[str, Any], fy_end_month: int,
                      indicators: dict[str, Any], playbook: Playbook | None = None,
                      lang: str = i18n.DEFAULT_LANGUAGE) -> dict[str, Any]:
    revenue_points = indicators["charts"]["revenue"]["points"]
    return {
        "name": profile.get("name"), "symbol": symbol,
        "sector_label": playbook.label if playbook else "General",
        "sector_kpis": ", ".join(playbook.kpis) if playbook else "revenue, margins",
        "language": i18n.language_name(lang),
        "sector": profile.get("sector") or "-", "industry": profile.get("industry") or "-",
        "fy_end_month": MONTHS[fy_end_month],
        "quarters": "\n".join(f"- {p['q']} → {p['end']}{' (future)' if p['future'] else ''}"
                              for p in indicators["charts"]["eps"]["points"]),
        "known": _known_summary(indicators),
        "revenue_actuals": "\n".join(f"- {p['q']} = {p['actual'] / 1e9:.2f} bn USD"
                                     for p in revenue_points if p["actual"] is not None) or "- (unknown)",
    }


def _page_reader(settings: Settings) -> Callable[..., dict[str, Any]]:
    """read_page through the disk cache (PAGE_CACHE_DAYS > 0), so a resumed run or a regeneration reuses pages."""
    if not settings.PAGE_CACHE_DAYS or settings.PAGE_CACHE_DAYS <= 0:
        return web_search.read_page
    return PageCache(settings.PAGE_CACHE_DIR, settings.PAGE_CACHE_DAYS).reader()


def _stream_options(settings: Settings, progress: Progress, stage: str) -> dict[str, Any]:
    """How a local-model step is run: streamed (progress, cancel), within the stage's time budget."""
    return {"stream": settings.LOCAL_LLM_STREAM, "deadline": progress.deadline(stage),
            "should_stop": progress.cancelled if progress.cancel_event is not None else None,
            "on_tokens": lambda count, speed, tail: progress.tokens(stage, count, speed, tail),
            "read_timeout": float(settings.LOCAL_LLM_READ_TIMEOUT)}


def _web_summary(web: dict[str, Any] | None, error: str | None) -> dict[str, Any] | None:
    """Ce a căutat modelul local și ce a găsit (fără textele paginilor), pentru pagină."""
    if web is None and error is None:
        return None
    web = web or {}
    return {"notes": web.get("notes") or [], "gaps": web.get("gaps") or [], "sources": web.get("sources") or [],
            "log": web.get("log") or [], "calls": web.get("calls"), "seconds": web.get("seconds"),
            "usage": web.get("usage") or {}, "truncated": bool(web.get("truncated")), "error": error}


def period_labels(indicators: dict[str, Any]) -> dict[str, str]:
    """Etichetele perioadelor de estimare yfinance: 0q/+1q/0y/+1y → „Q4 FY26" / „FY27" etc."""
    first = next((p["key"] for p in indicators["charts"]["eps"]["points"] if p["future"]), None)
    return _period_labels(FiscalQuarter.from_key(first)) if first else {}
