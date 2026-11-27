"""Construiește analiza completă a unei companii și o salvează (cache ANALYSIS_CACHE_HOURS).

Proveniența fiecărei estimări e păstrată și afișată:
- "consens"  → consensul analiștilor din yfinance (sigur)
- "derivat"  → calculat din estimarea anuală de consens (aproximare)
- "web"      → găsit de Gemini pe web, cu sursă (de verificat)
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, replace
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core import i18n
from app.core.config import Settings
from app.db.models import CompanyAnalysis
from app.services.analysis.earnings_release import fetch_earnings_release
from app.services.analysis.facts import build_facts, substitute as substitute_facts
from app.services.analysis.repair import run_repair
from app.services.analysis.insiders import build_insider_view, fetch_insider_transactions
from app.services.analysis.indicators import (  # noqa: F401 - re-exported (tests, older imports)
    FUTURE_QUARTERS,
    HISTORY_QUARTERS,
    MARGIN_MAX_GAP_PP,
    _finalize,
    _known_summary,
    _set_estimate,
    assemble_indicators,
    canonical_label,
    merge_research,
    normalize_scale,
    surprise_pct,
)
from app.services.analysis.market_data import fetch_market_data, fetch_peers
from app.services.analysis.news import _short_company_name, fetch_news
from app.services.finance_provider import fetch_price_history
from app.services.analysis.report import (
    build_verified_data,
    normalize_report,
    run_report,
    run_report_gemini_direct,
    run_report_local,
)
from app.services import lmstudio_control
from app.services.gemini_client import GeminiQuotaError
from app.services.local_llm import LocalLLMCancelled, loaded_model
from app.services.analysis import progress as stages
from app.services.analysis import research as research_mod
from app.services.analysis.owner_earnings import owner_earnings
from app.services.analysis.valuation_signals import earnings_reactions, implied_growth
from app.services.analysis.pipeline import (  # noqa: F401 - re-exported (routes, runs, tests)
    MONTHS,
    PROVIDERS,
    AnalysisBusyError,
    ReportError,
    ReportOptions,
    _clean_list,
    _page_reader,
    _research_context,
    _spawn,
    _staged,
    _stream_options,
    _wait,
    _web_summary,
    period_labels,
)
from app.services.analysis.progress import NULL as NO_PROGRESS, Cancelled, Progress
from app.services.analysis.research import run_research, run_revenue_consensus
from app.services.analysis.sec_edgar import fetch_sec_data
from app.services.analysis.sectors import DEFAULT_PLAYBOOK, Playbook, resolve_playbook
from app.services.analysis.verify import numbers_in_texts
from app.services.analysis.web_research import run_web_research
from app.services.analysis.store import (  # noqa: F401 - re-exported (routes, runs, tests)
    HISTORY_SCAN,
    REPORT_FALLBACK_DAYS,
    _aware,
    _earlier_payloads,
    _parse_time,
    _save_with_retry,
    find_cached_research,
    is_fresh,
    latest_analysis,
    previous_report,
    reusable_research,
)
from app.services.web_search import domain_of

logger = logging.getLogger(__name__)

_symbol_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


PAYLOAD_VERSION = 2


# ── Orchestrare ──────────────────────────────────────────────────────────────

def write_report(symbol: str, profile: dict[str, Any], verified: dict[str, Any], news: list[dict[str, Any]],
                 settings: Settings, options: ReportOptions | None = None, playbook: Playbook | None = None,
                 release: dict[str, Any] | None = None, progress: Progress | None = None) -> dict[str, Any]:
    """Raportul de analist: modelul încărcat în LM Studio (fără tokeni) sau Gemini.

    auto  → local dacă LM Studio are un model încărcat; dacă nu, sau dacă eșuează, Gemini
    local → doar local;  gemini → doar Gemini
    Modelul local poate căuta întâi pe internet (options.web / LOCAL_LLM_WEB); dacă cercetarea eșuează,
    raportul se scrie fără ea (cu comunicatul SEC și știrile RSS).
    With a background run (`progress`), each step has its time budget, can be cancelled, and a finished step
    (web research, report) is reused when the run is resumed.
    """
    progress = progress or NO_PROGRESS
    options = options or ReportOptions()
    mode = (options.provider or settings.REPORT_PROVIDER or "auto").strip().lower()
    use_web = settings.LOCAL_LLM_WEB if options.web is None else options.web
    lang = i18n.normalize(options.lang) or i18n.normalize(settings.DEFAULT_LANGUAGE) or i18n.DEFAULT_LANGUAGE
    saved_report = progress.saved(stages.REPORT)
    if isinstance(saved_report, dict) and saved_report.get("data"):
        progress.stage(stages.REPORT, "reused")
        return saved_report
    problems: list[str] = []
    web, web_error = None, None
    if mode in ("auto", "local"):
        model = loaded_model(settings.LOCAL_LLM_URL, settings.LOCAL_LLM_MODEL)
        if model is None and mode == "local" and settings.LOCAL_LLM_AUTOSTART:
            # "Local model" chosen but not loaded (e.g. unloaded after an hour unused): start it, as the button does
            progress.stage(stages.REPORT, "running", "starting the local model in LM Studio")
            if lmstudio_control.ensure_ready(settings, check=progress.check):
                model = loaded_model(settings.LOCAL_LLM_URL, settings.LOCAL_LLM_MODEL)
        if model:
            if use_web:
                web = progress.saved(stages.WEB)
                if isinstance(web, dict):
                    progress.stage(stages.WEB, "reused")
                else:
                    progress.stage(stages.WEB, "running")
                    try:
                        web = run_web_research(
                            symbol=symbol,
                            name=_short_company_name(profile.get("short_name") or profile.get("name")) or symbol,
                            playbook=playbook or DEFAULT_PLAYBOOK, release=release, base_url=settings.LOCAL_LLM_URL,
                            model=model, company_domain=domain_of(profile.get("website") or ""),
                            reasoning=settings.LOCAL_LLM_RESEARCH_REASONING,
                            max_calls=settings.LOCAL_LLM_WEB_MAX_CALLS, timeout=settings.LOCAL_LLM_TIMEOUT, lang=lang,
                            reader=_page_reader(settings),
                            **_stream_options(settings, progress, stages.WEB))
                        progress.save(stages.WEB, web, web.get("seconds"))
                        progress.stage(stages.WEB, "done", "truncated" if web.get("truncated") else None)
                    except (Cancelled, LocalLLMCancelled) as exc:
                        raise Cancelled("cancelled") from exc
                    except Exception as exc:
                        logger.warning("web_research_failed", extra={"symbol": symbol, "error": str(exc)})
                        web, web_error = None, str(exc)[:300]
                        progress.stage(stages.WEB, "failed", web_error)
            progress.check()
            progress.stage(stages.REPORT, "running", model)
            try:
                result = run_report_local(symbol, profile, verified, news, settings.LOCAL_LLM_URL, model,
                                          settings.LOCAL_LLM_REASONING, settings.LOCAL_LLM_TIMEOUT,
                                          playbook=playbook, release=release, web=web, lang=lang,
                                          **_stream_options(settings, progress, stages.REPORT))
                result = {**result, "web": web, "web_error": web_error}
                progress.save(stages.REPORT, result)
                progress.stage(stages.REPORT, "done", "partial" if result.get("partial") else None)
                return result
            except (Cancelled, LocalLLMCancelled) as exc:
                raise Cancelled("cancelled") from exc
            except Exception as exc:
                logger.warning("local_report_failed", extra={"symbol": symbol, "model": model, "error": str(exc)})
                problems.append(f"Local model {model}: {str(exc)[:200]}")
                progress.stage(stages.REPORT, "failed", problems[-1])
        else:
            wanted = f"the model {settings.LOCAL_LLM_MODEL}" if settings.LOCAL_LLM_MODEL else "any model"
            problems.append(f"LM Studio ({settings.LOCAL_LLM_URL}) is not running or has not loaded {wanted}.")
    if mode in ("auto", "gemini"):
        progress.check()
        if not settings.GEMINI_API_KEY:
            problems.append("GEMINI_API_KEY is not configured.")
        else:
            model = options.gemini_model or settings.GEMINI_RESEARCH_MODEL or settings.GEMINI_MODEL
            progress.stage(stages.REPORT, "running", model)
            try:
                try:
                    raw = run_report(symbol, profile, verified, settings.GEMINI_API_KEY, model,
                                     playbook=playbook, release=release, lang=lang)
                except GeminiQuotaError as exc:
                    if "counted by the app" in str(exc):
                        raise
                    logger.info("gemini_search_quota_fallback_direct",
                                extra={"symbol": symbol, "model": model, "error": str(exc)[:160]})
                    raw = run_report_gemini_direct(symbol, profile, verified, news, settings.GEMINI_API_KEY, model,
                                                   playbook=playbook, release=release, lang=lang)
                result = {**raw, "provider": "gemini", "model": model}
                if web is not None or web_error:  # the local research survives a fallback to Gemini
                    result.update(web=web, web_error=web_error)
                progress.save(stages.REPORT, result)
                progress.stage(stages.REPORT, "done", model)
                return result
            except Exception as exc:
                problems.append(str(exc)[:300])
    message = " ".join(problems) or f"Unknown report provider: {mode}"
    progress.stage(stages.REPORT, "failed", message)
    raise ReportError(message, web, web_error)


def generate_analysis(symbol: str, settings: Settings, cached_research: dict[str, Any] | None = None,
                      options: ReportOptions | None = None, progress: Progress | None = None) -> dict[str, Any]:
    """Colectează toate datele (rețea) și întoarce payload-ul analizei. Nu atinge DB-ul.

    `cached_research` = cercetarea web a unei analize anterioare (find_cached_research); se refolosește
    cât timp nu s-a raportat alt trimestru, ca să nu cheltuim cereri Gemini pe aceleași căutări.
    `progress` = the background run's context (analysis/runs.py): stage progress, cancellation, time budgets and
    the outputs of stages finished before an interruption. Without it the function runs exactly as before.
    """
    progress = progress or NO_PROGRESS
    progress.stage(stages.COLLECT, "running")
    # Formularele Form 4 (~10–20 s la ritmul SEC) se citesc în paralel cu restul colectării
    insider_job = _spawn(fetch_insider_transactions, symbol, settings.SEC_CONTACT_EMAIL)
    try:
        market = fetch_market_data(symbol)
        profile = market["profile"]
        sec = fetch_sec_data(symbol, settings.SEC_CONTACT_EMAIL, market["fy_end_month"])
        indicators = assemble_indicators(market, sec)
        news = fetch_news(symbol, profile.get("short_name") or profile.get("name"))
        peers = fetch_peers(market.get("industry_key"), symbol)
        price_history = fetch_price_history(symbol, "1y")  # pentru graficul „ținte vs. preț"
        # the reaction to the last earnings reports (valuation_signals, with SPY over 3 years) and the average
        # price of each of the last 3 fiscal years (owner_earnings: the oldest one started up to 4 years ago)
        long_history, spy_history = fetch_price_history(symbol, "5y"), fetch_price_history("SPY", "3y")
    except Exception as exc:
        progress.stage(stages.COLLECT, "failed", str(exc)[:200])
        raise
    try:
        insider_sec = _wait(insider_job, progress, timeout=120)
    except Cancelled:
        raise
    except Exception as exc:
        logger.warning("insider_fetch_failed", extra={"symbol": symbol, "error": str(exc)})
        insider_sec = {"error": f"Form 4 unavailable: {str(exc)[:150]}"}
    progress.stage(stages.COLLECT, "done")
    progress.check()
    progress.stage(stages.PREPARE, "running")
    market["insiders"] = build_insider_view(insider_sec, market.get("insider_rows_yahoo") or [])
    options = options or ReportOptions()
    # limba textelor generate: aleasă în pagină sau limba cererii; firele de lucru de mai jos nu văd variabila de
    # context a cererii, așa că limba e fixată aici în opțiuni
    options = replace(options, lang=i18n.normalize(options.lang) or i18n.get_lang())
    playbook, playbook_auto = resolve_playbook(symbol, profile, options.sector)
    # comunicatul cu rezultatele (SEC 8-K): ghidaj și segmente din sursa primară, pentru ambii furnizori
    release = fetch_earnings_release(sec.get("earnings_filing"), settings.SEC_CONTACT_EMAIL)
    # Construit ÎNAINTE de merge_research: conține doar yfinance + SEC, nimic de la Gemini
    verified = build_verified_data(symbol, market, indicators, peers)
    # calculated by the app from yfinance data: the reaction to past reports and the growth the price implies
    verified["earnings_reactions"] = earnings_reactions(market.get("eps_history") or {}, long_history, spy_history)
    # banks and insurers: their property is not the business (as for the reverse DCF)
    verified["capex_depreciation"] = ({"available": False, "reason": "financial_sector"}
                                      if (market.get("financial_health") or {}).get("financial_sector")
                                      else market.get("capex_depreciation") or {"available": False})
    # what is left for the shareholders after the shares given to employees (Burry's argument on Nvidia's buybacks)
    verified["owner_earnings"] = owner_earnings(
        market.get("shareholder_flows"), (sec.get("annual") or {}).get("sbc_tax_withholding"), long_history,
        (market.get("profile") or {}).get("market_cap"),
        financial_sector=bool((market.get("financial_health") or {}).get("financial_sector")))
    verified["implied_growth"] = implied_growth(verified.get("valuation_and_price") or {},
                                                verified.get("profitability_and_health") or {},
                                                market.get("financial_health"))

    # Cercetarea web (consens istoric, KPI de sector, profil) se refolosește cât timp nu s-a raportat alt
    # trimestru → până la 2 cereri Gemini mai puțin; la fiecare generare rămâne doar raportul
    reuse = reusable_research(cached_research, indicators["first_future"], settings.ANALYSIS_RESEARCH_CACHE_DAYS)
    research: dict[str, Any] = {}
    revenue_research: dict[str, Any] = {}
    if reuse:
        raw = reuse["raw"]
        # filtered again: research saved before the list of credible sources (23.11) may cite blocked sites
        research = {"data": research_mod.drop_blocked({"estimates": raw.get("estimates"),
                                                       "sector_kpi": raw.get("sector_kpi"),
                                                       "profile": reuse["profile_points"]}),
                    "sources": reuse["sources"], "queries": reuse["queries"]}
        if isinstance(raw.get("revenue_consensus"), list):  # None = apelul de atunci a eșuat → se reîncearcă
            revenue_research = {"data": {"revenue_consensus": raw["revenue_consensus"]}}
    progress.stage(stages.PREPARE, "done")
    progress.check()
    report: dict[str, Any] = {}
    research_error = None
    report_error = None
    main_job = revenue_job = None
    # cercetarea (Gemini cu căutare, ~1 min) și raportul (local sau Gemini) rulează în paralel; firele sunt
    # daemon, iar fiecare etapă își salvează singură rezultatul (o anulare nu pierde o cerere Gemini deja făcută)
    if settings.GEMINI_API_KEY:
        model = options.gemini_model or settings.GEMINI_RESEARCH_MODEL or settings.GEMINI_MODEL
        context = _research_context(symbol, profile, market["fy_end_month"], indicators, playbook, options.lang)
        if reuse:
            progress.stage(stages.RESEARCH, "reused")
        else:
            main_job = _spawn(_staged, progress, stages.RESEARCH, run_research, context, settings.GEMINI_API_KEY,
                              model)
        if revenue_research:
            progress.stage(stages.REVENUE, "reused")
        else:
            revenue_job = _spawn(_staged, progress, stages.REVENUE, run_revenue_consensus, context,
                                 settings.GEMINI_API_KEY, model)
    elif not reuse:
        research_error = "GEMINI_API_KEY is not configured — no web estimates and no sector KPI."
        progress.stage(stages.RESEARCH, "skipped")
    report_job = _spawn(write_report, symbol, profile, verified, news, settings, options, playbook, release, progress)
    if main_job is not None:
        try:
            research = _wait(main_job, progress)
        except Cancelled:
            raise
        except Exception as exc:
            logger.warning("analysis_research_failed", extra={"symbol": symbol, "error": str(exc)})
            research_error = str(exc)[:300]
    if revenue_job is not None:
        try:
            revenue_research = _wait(revenue_job, progress)
        except Cancelled:
            raise
        except Exception as exc:
            logger.warning("analysis_revenue_research_failed", extra={"symbol": symbol, "error": str(exc)})
    try:
        report = _wait(report_job, progress)
    except Cancelled:
        raise
    except Exception as exc:
        logger.warning("analysis_report_failed", extra={"symbol": symbol, "error": str(exc)})
        report_error = str(exc)[:400]
        if isinstance(exc, ReportError):  # cercetarea pe internet a reușit, doar raportul a eșuat
            report = {"web": exc.web, "web_error": exc.web_error}
    generated_at = datetime.now(tz=timezone.utc).isoformat()

    data = dict(research.get("data") or {})
    data["revenue_consensus"] = (revenue_research.get("data") or {}).get("revenue_consensus")
    merge_research(indicators, data)
    research_sources = (research.get("sources") or []) + [
        s for s in revenue_research.get("sources") or [] if s not in (research.get("sources") or [])
    ]
    normalized_report = normalize_report(report["data"]) if report.get("data") else None
    # ANL-18: the {F…} ids the model wrote → the values the app calculated (same list as in the prompt)
    facts = build_facts(verified)
    unknown_facts: list[str] = []
    if normalized_report:
        normalized_report = substitute_facts(normalized_report, facts, options.lang or "en", unknown_facts)
    web = report.get("web")
    # cifrele din textele surselor (comunicat, pagini, fragmente, titluri) → „din surse" la verificare
    source_texts = ([release["text"]] if release else []) + ((web or {}).get("texts") or []) + \
        [n.get("title") or "" for n in news]
    source_numbers = numbers_in_texts(source_texts)
    # ANL-20: one short call rewrites the sentences that still hold a red figure (kept only if they improve)
    normalized_report, repair_summary = run_repair(
        normalized_report, report, facts, verified, source_numbers, settings, options.lang or "en", progress,
        _stream_options(settings, progress, stages.REPAIR))

    return {
        # 2 = from the background runs on (report_partial, web_research.truncated); older payloads have no version
        "payload_version": PAYLOAD_VERSION,
        "symbol": symbol,
        "generated_at": generated_at,
        "profile": profile,
        "fy_end_month": market["fy_end_month"],
        "indicators": indicators,
        "verified_data": verified,
        "report": normalized_report,
        "report_raw": report.get("data"),  # răspunsul brut, pentru verificare
        "report_error": report_error,
        # the local model's answer was cut short by its time budget; the repaired part is shown, marked as partial
        "report_partial": bool(report.get("partial")),
        "report_sources": report.get("sources") or [],
        "report_provider": report.get("provider"),  # "local" (LM Studio) sau "gemini"
        "report_model": report.get("model"),
        "report_grounded": report.get("grounded"),
        "report_options": options.to_dict(),
        "report_lang": options.lang,  # limba textelor raportului (en / ro)
        "facts": facts,  # the figures calculated by the app, cited by the model as {F…}
        "report_unknown_facts": sorted(set(unknown_facts)),
        "sector_profile": {"key": playbook.key, "label": playbook.label, "auto": playbook_auto, "ai": playbook.ai},
        "earnings_release": {k: release[k] for k in ("filed", "url", "title", "words")} if release else None,
        "web_research": _web_summary(web, report.get("web_error")),
        "source_numbers": source_numbers,
        "report_repair": repair_summary,
        # punctele forte / riscurile vin din raport (cu dovezi)
        "risks": [{"title": r["titlu"], "detail": r["detaliu"], "watch": r["semnal"], "evidence": r["dovada"]}
                  for r in (normalized_report or {}).get("riscuri", [])],
        "strengths": [{"title": s["titlu"], "detail": s["detaliu"], "evidence": s["dovada"]}
                      for s in (normalized_report or {}).get("puncte_forte", [])],
        "profile_points": _clean_list(data.get("profile"), 6, ("text", "source")),
        "news": [{**n, "published": n["published"].isoformat() if n.get("published") else None} for n in news],
        "filings": sec.get("filings") or [],
        "sec_error": sec.get("error") if settings.SEC_CONTACT_EMAIL else "SEC_CONTACT_EMAIL is not configured.",
        "research_sources": research_sources,
        "research_queries": (research.get("queries") or []) + (revenue_research.get("queries") or []),
        # răspunsul brut (estimări + KPI), pentru verificare
        "research_raw": {"estimates": data.get("estimates"), "revenue_consensus": data.get("revenue_consensus"),
                         "sector_kpi": data.get("sector_kpi")},
        "research_error": research_error,
        # momentul cercetării web folosite; la refolosire rămâne cel inițial (vârsta se măsoară de acolo)
        "research_at": reuse["at"] if reuse else (generated_at if research else None),
        "research_reused_from": reuse["at"] if reuse else None,
        "eps_estimates": market["eps_estimates"],
        "revenue_estimates": market["revenue_estimates"],
        "estimates": {
            "labels": period_labels(indicators),
            "eps": market.get("eps_estimates") or {},
            "revenue": market.get("revenue_estimates") or {},
            "trend": market.get("eps_trend") or {},
            "revisions": market.get("eps_revisions") or {},
            "growth": market.get("growth_estimates") or {},
        },
        "analysts": market.get("analysts") or {},
        "financial_health": market.get("financial_health") or {"available": False},
        "price_history_1y": price_history,
        "insiders": market.get("insiders"),
        "holders": market.get("holders") or {},
    }


def get_or_create_analysis(db: Session, symbol: str, settings: Settings, force: bool = False,
                           options: ReportOptions | None = None) -> CompanyAnalysis:
    symbol = symbol.strip().upper()
    if not force:
        cached = latest_analysis(db, symbol)
        if cached is not None and is_fresh(cached, settings.ANALYSIS_CACHE_HOURS):
            return cached

    with _locks_guard:
        lock = _symbol_locks.setdefault(symbol, threading.Lock())
    if not lock.acquire(blocking=False):
        raise AnalysisBusyError(symbol)
    try:
        from app.services import runtime_settings as rs

        opts = options or ReportOptions()
        effective = rs.apply_gemini_override(
            settings, rs.resolve_gemini_config(db, settings, key_id=opts.gemini_key, model=opts.gemini_model))
        payload = generate_analysis(symbol, effective, cached_research=find_cached_research(db, symbol),
                                    options=options)
        row = CompanyAnalysis(
            symbol=symbol,
            created_at=datetime.now(tz=timezone.utc),
            status="partial" if payload.get("research_error") or payload.get("report_error") else "ok",
            payload_json=json.dumps(payload, default=str),
        )
        _save_with_retry(db, row)
        return row
    finally:
        lock.release()
