"""Who writes the report, in what order (moved out of builder.py, WP-06).

auto → the local model if LM Studio has one loaded (or it can be started), else / on failure Gemini;
local → only local; gemini → only Gemini. Each provider is one writer in a chain: a writer returns the report or
records why it could not, and the next one is tried — no `if provider == "local"` branches in the orchestration.
- local: the model's own internet research first (optional, reused on resume), then the report through
  LocalOpenAIProvider — in 3 KV-cache-friendly passes when LOCAL_LLM_SECTIONED (report_sectioned.py).
- gemini: GeminiProvider with the key and model in effect (the profile chosen on /settings or /analiza): the report
  with Google Search, and without it (run_report_gemini_direct) when a free-tier key has no Search quota (429).
A finished report is saved as the REPORT stage, so a resumed run reuses it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from app.core import i18n
from app.core.config import Settings
from app.services import lmstudio_control
from app.services.analysis import progress as stages
from app.services.analysis.news import _short_company_name
from app.services.analysis.pipeline import ReportError, ReportOptions, _page_reader, _stream_options
from app.services.analysis.progress import NULL as NO_PROGRESS, Cancelled, Progress
from app.services.analysis.report import run_report, run_report_gemini_direct, run_report_local
from app.services.analysis.schema import upgrade_web_research
from app.services.analysis.sectors import DEFAULT_PLAYBOOK, Playbook
from app.services.analysis.web_research import run_web_research
from app.services.gemini_client import GeminiQuotaError
from app.services.llm_provider import GeminiProvider
from app.services.local_llm import LocalLLMCancelled, loaded_model
from app.services.web_search import domain_of

logger = logging.getLogger(__name__)

CHAINS = {"auto": ("local", "gemini"), "local": ("local",), "gemini": ("gemini",)}


@dataclass
class _Job:
    symbol: str
    profile: dict[str, Any]
    verified: dict[str, Any]
    news: list[dict[str, Any]]
    settings: Settings
    options: ReportOptions
    playbook: Playbook | None
    release: dict[str, Any] | None
    progress: Progress
    lang: str
    filing: dict[str, Any] | None = None  # [S2] the 10-Q / 10-K / 20-F text (WP-07)
    problems: list[str] = field(default_factory=list)
    web: dict[str, Any] | None = None
    web_error: str | None = None


def _local_model(job: _Job, mode: str) -> str | None:
    settings = job.settings
    model = loaded_model(settings.LOCAL_LLM_URL, settings.LOCAL_LLM_MODEL)
    if model is None and mode == "local" and settings.LOCAL_LLM_AUTOSTART:
        # "Local model" chosen but not loaded (e.g. unloaded after an hour unused): start it, as the button does
        job.progress.stage(stages.REPORT, "running", "starting the local model in LM Studio")
        if lmstudio_control.ensure_ready(settings, check=job.progress.check):
            model = loaded_model(settings.LOCAL_LLM_URL, settings.LOCAL_LLM_MODEL)
    return model


def _web_research(job: _Job, model: str) -> None:
    """The local model's own internet research (a saved stage is reused; a failure is recorded, not fatal)."""
    settings, progress = job.settings, job.progress
    saved = upgrade_web_research(progress.saved(stages.WEB))  # a stage saved before v3: old note keys
    if isinstance(saved, dict):
        progress.stage(stages.WEB, "reused")
        job.web = saved
        return
    progress.stage(stages.WEB, "running")
    try:
        job.web = run_web_research(
            symbol=job.symbol,
            name=_short_company_name(job.profile.get("short_name") or job.profile.get("name")) or job.symbol,
            playbook=job.playbook or DEFAULT_PLAYBOOK, release=job.release, filing=job.filing,
            base_url=settings.LOCAL_LLM_URL,
            model=model, company_domain=domain_of(job.profile.get("website") or ""),
            reasoning=settings.LOCAL_LLM_RESEARCH_REASONING, max_calls=settings.LOCAL_LLM_WEB_MAX_CALLS,
            timeout=settings.LOCAL_LLM_TIMEOUT, lang=job.lang, reader=_page_reader(settings),
            **_stream_options(settings, progress, stages.WEB))
        progress.save(stages.WEB, job.web, job.web.get("seconds"))
        progress.stage(stages.WEB, "done", "truncated" if job.web.get("truncated") else None)
    except (Cancelled, LocalLLMCancelled) as exc:
        raise Cancelled("cancelled") from exc
    except Exception as exc:
        logger.warning("web_research_failed", extra={"symbol": job.symbol, "error": str(exc)})
        job.web, job.web_error = None, str(exc)[:300]
        progress.stage(stages.WEB, "failed", job.web_error)


def _write_local(job: _Job, mode: str) -> dict[str, Any] | None:
    settings, progress = job.settings, job.progress
    model = _local_model(job, mode)
    if not model:
        wanted = f"the model {settings.LOCAL_LLM_MODEL}" if settings.LOCAL_LLM_MODEL else "any model"
        job.problems.append(f"LM Studio ({settings.LOCAL_LLM_URL}) is not running or has not loaded {wanted}.")
        return None
    use_web = settings.LOCAL_LLM_WEB if job.options.web is None else job.options.web
    if use_web:
        _web_research(job, model)
    progress.check()
    progress.stage(stages.REPORT, "running", model)
    try:
        result = run_report_local(job.symbol, job.profile, job.verified, job.news, settings.LOCAL_LLM_URL, model,
                                  settings.LOCAL_LLM_REASONING, settings.LOCAL_LLM_TIMEOUT, playbook=job.playbook,
                                  release=job.release, web=job.web, lang=job.lang, filing=job.filing,
                                  sectioned=settings.LOCAL_LLM_SECTIONED, progress=progress,
                                  **_stream_options(settings, progress, stages.REPORT))
    except (Cancelled, LocalLLMCancelled) as exc:
        raise Cancelled("cancelled") from exc
    except Exception as exc:
        logger.warning("local_report_failed", extra={"symbol": job.symbol, "model": model, "error": str(exc)})
        job.problems.append(f"Local model {model}: {str(exc)[:200]}")
        progress.stage(stages.REPORT, "failed", job.problems[-1])
        return None
    result = {**result, "web": job.web, "web_error": job.web_error}
    progress.save(stages.REPORT, result)
    progress.stage(stages.REPORT, "done", "partial" if result.get("partial") else None)
    return result


def _write_gemini(job: _Job, mode: str) -> dict[str, Any] | None:
    settings, progress = job.settings, job.progress
    provider = GeminiProvider.from_settings(settings, job.options.gemini_model)
    if not provider.is_available():
        job.problems.append("GEMINI_API_KEY is not configured.")
        return None
    progress.stage(stages.REPORT, "running", provider.model_id)
    try:
        try:
            raw = run_report(job.symbol, job.profile, job.verified, provider.api_key, provider.model_id,
                             playbook=job.playbook, release=job.release, lang=job.lang, filing=job.filing)
        except GeminiQuotaError as exc:
            if "counted by the app" in str(exc):
                raise
            # a free-tier key without Google Search quota: the same report from the data, without search
            logger.info("gemini_search_quota_fallback_direct",
                        extra={"symbol": job.symbol, "model": provider.model_id, "error": str(exc)[:160]})
            raw = run_report_gemini_direct(job.symbol, job.profile, job.verified, job.news, provider.api_key,
                                           provider.model_id, playbook=job.playbook, release=job.release,
                                           lang=job.lang, filing=job.filing)
    except Exception as exc:
        job.problems.append(str(exc)[:300])
        return None
    result = {**raw, "provider": "gemini", "model": provider.model_id}
    if job.web is not None or job.web_error:  # the local research survives a fallback to Gemini
        result.update(web=job.web, web_error=job.web_error)
    progress.save(stages.REPORT, result)
    progress.stage(stages.REPORT, "done", provider.model_id)
    return result


WRITERS: dict[str, Callable[[_Job, str], dict[str, Any] | None]] = {"local": _write_local, "gemini": _write_gemini}


def write_report(symbol: str, profile: dict[str, Any], verified: dict[str, Any], news: list[dict[str, Any]],
                 settings: Settings, options: ReportOptions | None = None, playbook: Playbook | None = None,
                 release: dict[str, Any] | None = None, progress: Progress | None = None,
                 filing: dict[str, Any] | None = None) -> dict[str, Any]:
    """The analyst report from the first provider of the chain that can write it; ReportError (with the web research
    that survived) when none could. With a background run (`progress`) each step has its time budget, can be
    cancelled, and a finished step (web research, report, sectioned passes) is reused when the run is resumed."""
    progress = progress or NO_PROGRESS
    options = options or ReportOptions()
    mode = (options.provider or settings.REPORT_PROVIDER or "auto").strip().lower()
    lang = i18n.normalize(options.lang) or i18n.normalize(settings.DEFAULT_LANGUAGE) or i18n.DEFAULT_LANGUAGE
    saved_report = progress.saved(stages.REPORT)
    if isinstance(saved_report, dict) and saved_report.get("data"):
        progress.stage(stages.REPORT, "reused")
        return saved_report
    job = _Job(symbol, profile, verified, news, settings, options, playbook, release, progress, lang, filing)
    for name in CHAINS.get(mode, ()):
        progress.check()
        result = WRITERS[name](job, mode)
        if result is not None:
            return result
    message = " ".join(job.problems) or f"Unknown report provider: {mode}"
    progress.stage(stages.REPORT, "failed", message)
    raise ReportError(message, job.web, job.web_error)
