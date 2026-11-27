"""Raportul de analist: date verificate, verificarea cifrelor, orchestrare, pagină."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.models import CompanyAnalysis
from app.db.session import get_db
from app.main import app
from app.services.analysis import builder
from app.services.analysis import report_writer
from app.services.analysis.market_data import peer_medians, ratios_from_info
from app.services.analysis.report import build_verified_data, normalize_report
from app.services.analysis.verify import NumberChecker, annotate, collect_numbers, extract_numbers
from tests.test_analysis import _market


# ── Extragerea și verificarea cifrelor ──────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("P/E de 18,8", [18.8]),
    ("venituri de 29,6 mld. USD", [29.6e9]),
    ("$29.59B", [29.59e9]),
    ("16.700.000.000 USD", [16.7e9]),
    ("marja 75,5%", [75.5]),
    ("1.234,5 mil", [1234.5e6]),
])
def test_extract_numbers_formats(text, expected):
    tokens = extract_numbers(text)
    assert len(tokens) == 1
    assert tokens[0].candidates[0][0] == pytest.approx(expected[0])


def test_extract_numbers_ignores_years_quarters_and_counts():
    assert extract_numbers("În 2026, Q3 FY26, 3 clienți și 5 ani [1]") == []
    assert extract_numbers("vânzări în ultimele 90 de zile și 90 zile, 36 luni") == []
    assert len(extract_numbers("90 de clienți")) == 1  # doar perioadele sunt ignorate


def test_annotate_marks_unverified_and_formula():
    checker = NumberChecker([18.754, 36.0, 69.13, 29591000000.0])
    _, stats = annotate("P/E 18,8, marja 69,1%, venituri 29,6 mld.", checker)
    assert stats == {"ok": 3, "calc": 0, "src": 0, "flag": 0, "sign": 0}
    html, stats = annotate("marja operațională 67,9%", checker)
    assert stats == {"ok": 0, "calc": 0, "src": 0, "flag": 1, "sign": 0} and 'class="num-flag"' in str(html)
    _, stats = annotate("PEG = 18,8 / 36 = 0,52", checker)
    assert stats == {"ok": 3, "calc": 0, "src": 0, "flag": 0, "sign": 0}
    _, stats = annotate("PEG = 18,8 / 36 = 0,9", checker)  # calcul greșit → rezultatul nu e acceptat
    assert stats == {"ok": 2, "calc": 0, "src": 0, "flag": 1, "sign": 0}


def test_annotate_escapes_html():
    html, _ = annotate("<script>alert(1)</script> 18,8", NumberChecker([18.8]))
    assert "<script>" not in str(html)


# ── Date verificate ──────────────────────────────────────────────────────────

def test_ratios_from_info():
    ratios = ratios_from_info({"totalDebt": 60e9, "totalCash": 24e9, "ebitda": 52e9, "grossMargins": 0.755,
                               "trailingEps": 7.83, "forwardEps": 19.47, "52WeekChange": 0.0154})
    assert ratios["net_debt_to_ebitda"] == pytest.approx(0.69, abs=0.01)
    assert ratios["gross_margin_ttm_pct"] == 75.5
    assert ratios["eps_growth_forward_vs_trailing_pct"] == pytest.approx(148.66, abs=0.01)
    assert ratios["change_52w_pct"] == 1.54


def test_peer_medians():
    peers = [{"pe_forward": 20.0}, {"pe_forward": 30.0}, {"pe_forward": None}, {"pe_forward": 40.0}]
    assert peer_medians(peers)["pe_forward"] == 30.0


def test_verified_data_contains_only_structured_sources():
    market = {**_market(),
              "ratios": ratios_from_info({"forwardPE": 18.75, "trailingPE": 46.6}),
              "eps_trend": {"0q": {"current": 3.84, "30daysAgo": 3.83, "90daysAgo": 3.86}},
              "eps_revisions": {"0q": {"upLast30days": 2.0, "downLast30days": 0.0}}}
    indicators = builder.assemble_indicators(market, {})
    peers = [{"symbol": "NVDA", "pe_forward": 30.0}, {"symbol": "AMD", "pe_forward": 25.0}]
    verified = build_verified_data("AVGO", market, indicators, peers)

    assert verified["valuation_and_price"]["pe_forward"] == 18.75
    assert verified["consensus_estimates"]["eps_usd"]["Q4 FY26"]["mean"] == 3.84
    assert verified["consensus_estimates"]["eps_usd"]["FY27"]["mean"] == 19.47
    assert verified["eps_estimate_revisions"]["Q4 FY26"]["up_revisions_30d"] == 2.0
    assert verified["valuation_benchmarks"]["peer_median"]["pe_forward"] == 27.5
    last = verified["quarterly_history"][-1]
    assert last["quarter"] == "Q3 FY26" and last["eps_consensus_usd"] == 3.24 and last["revenue_usd"] == 29.6e9
    # proiecțiile derivate și valorile web nu intră în datele verificate
    assert "derivat" not in json.dumps(verified)


def test_normalize_report_tolerates_shape_variations():
    raw = {
        "rezumat": "Acțiunea pare ieftină față de competitori, cu momentum mixt.",
        "verdict": {
            "evaluare": {"motiv": "Multiplii forward sunt sub mediana competitorilor."},   # fără rating
            "momentum": {"calificativ": "Negativ", "motiv": "Demisia CEO"},               # altă cheie
            "încredere": "ridicata — date complete",                                      # text simplu, fără diacritice
        },
        "catalizatori_recenti": ["Demisia CEO-ului pe 10 nov.", "Raportare Q3 peste așteptări"],
    }
    report = normalize_report(raw)
    assert report["verdict"]["valuation"] == {"rating": "cheap", "reason": "Multiplii forward sunt sub mediana competitorilor.",
                                              "level": 0, "inferred": True}
    assert report["verdict"]["momentum"]["rating"] == "negative" and not report["verdict"]["momentum"]["inferred"]
    assert report["verdict"]["confidence"]["rating"] == "high"
    assert [c["text"] for c in report["catalysts"]] == ["Demisia CEO-ului pe 10 nov.", "Raportare Q3 peste așteptări"]


NVDA_VARIANT = {  # structura reală primită de la Gemini pe 14 nov. (cheie-titlu, majuscule, „_descriere")
    "Analiză Financiară NVIDIA Corporation (NVDA) — 14 Noiembrie 2026": {
        "Verdict": {"Evaluare": "ieftină", "Evaluare_descriere": "P/E forward 10,27 sub mediana de 17,83.",
                    "Momentum": "negativ", "Momentum_descriere": "Demisia CEO-ului.",
                    "Incredere": "medie", "Incredere_descriere": "Tranziție la conducere."},
        "Rezumat": "NVIDIA pare ieftină, dar momentumul e negativ.",
        "Fundamentale": [{"descriere": "P/E forward 10,27", "dovada": "pe_forward"}],
        "Puncte forte": [{"Titlu": "Marje", "Descriere": "Marjă brută 75%", "Dovada": "marja_bruta_ttm_pct"}],
        "Riscuri": [{"titlu": "CEO", "descriere": "Tranziție", "dovada": "[2]", "semnal_timpuriu": "plecări din conducere"}],
        "De urmărit": [{"indicator": "Marja brută", "prag": "< 70%", "termen": "Q4 FY27"}],
    }
}


def test_normalize_handles_wrapped_capitalized_variant():
    from app.services.analysis.report import report_is_usable

    report = normalize_report(NVDA_VARIANT)
    assert {k: v["rating"] for k, v in report["verdict"].items()} == \
        {"valuation": "cheap", "momentum": "negative", "confidence": "medium"}
    assert report["verdict"]["valuation"]["reason"] == "P/E forward 10,27 sub mediana de 17,83."
    assert report["fundamentals"][0]["text"] == "P/E forward 10,27"
    assert report["strengths"][0] == {"title": "Marje", "detail": "Marjă brută 75%", "evidence": "marja_bruta_ttm_pct"}
    assert report["risks"][0]["signal"] == "plecări din conducere"
    assert report["watch"][0]["when"] == "Q4 FY27"
    assert report_is_usable(report)


def test_unusable_report_is_conformed_with_schema(monkeypatch):
    from app.services import gemini_client
    from app.services.analysis import report as report_module

    weird = {"Analiză": {"Text liber": "NVIDIA e ieftină, momentum negativ, încredere medie..."}}
    conformed = {
        "verdict": {"evaluare": {"rating": "ieftină", "motiv": "m"}, "momentum": {"rating": "negativ", "motiv": "m"},
                    "incredere": {"rating": "medie", "motiv": "m"}},
        "rezumat": "r", "fundamentale": [{"text": "f", "dovada": "pe_forward"}], "catalizatori": [],
        "puncte_forte": [{"titlu": "t", "detaliu": "d", "dovada": "x"}], "riscuri": [], "de_urmarit": [],
        "discrepante": [], "surse": [],
    }
    monkeypatch.setattr(report_module, "grounded_call", lambda *a, **k: {"data": weird, "sources": []})
    calls = []

    def fake_generate(model, key, body, timeout=0, max_retries=2):
        calls.append(body)
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(conformed)}]}}]}

    monkeypatch.setattr(gemini_client, "generate", fake_generate)
    result = report_module.run_report("NVDA", {"name": "NVIDIA"}, {}, "k", "gemini-2.5-flash")
    assert result["conformed"] is True and result["data"] == conformed
    config = calls[0]["generationConfig"]
    assert config["responseMimeType"] == "application/json" and "responseSchema" in config
    assert "tools" not in calls[0]  # restructurarea nu caută pe web


def test_usable_report_is_not_conformed(monkeypatch):
    from app.services import gemini_client
    from app.services.analysis import report as report_module

    monkeypatch.setattr(report_module, "grounded_call", lambda *a, **k: {"data": NVDA_VARIANT, "sources": []})
    monkeypatch.setattr(gemini_client, "generate", lambda *a, **k: pytest.fail("nu trebuie restructurat"))
    assert "conformed" not in report_module.run_report("NVDA", {}, {}, "k", "gemini-2.5-flash")


def test_copied_schema_placeholders_are_dropped():
    raw = {"verdict": {"evaluare": {"rating": "<unul dintre: ieftină / corectă / scumpă>", "motiv": "<o propoziție cu cifre>"}},
           "discrepante": ["<discrepanță; listă goală dacă nu există>"]}
    report = normalize_report(raw)
    assert report["verdict"]["valuation"]["reason"] == ""
    assert report["verdict"]["valuation"]["level"] is None  # the copied list is ambiguous → no rating
    assert report["discrepancies"] == []


def test_match_rating_rejects_ambiguous_text():
    from app.services.analysis.report import match_rating
    assert match_rating("valuation", "nici ieftină, nici scumpă") is None
    assert match_rating("momentum", "momentum NEGATIV") == 2


def test_normalize_report_validates_and_limits():
    raw = {
        "verdict": {"evaluare": {"rating": "Scumpă", "motiv": "P/E 46,6"}, "momentum": {"rating": "foarte bun"}},
        "puncte_forte": [{"titlu": f"F{i}", "detaliu": "d", "dovada": "x"} for i in range(5)],
        "riscuri": "nu e listă",
        "discrepante": ["a", 3, ""],
    }
    report = normalize_report(raw)
    assert report["verdict"]["valuation"] == {"rating": "expensive", "reason": "P/E 46,6", "level": 2, "inferred": False}
    assert report["verdict"]["momentum"]["level"] is None
    assert report["verdict"]["confidence"]["rating"] == "—"
    assert len(report["strengths"]) == 3 and report["risks"] == []
    assert report["discrepancies"] == ["a"]


# ── Orchestrare cu rețeaua simulată ─────────────────────────────────────────

REPORT_JSON = {
    "verdict": {"evaluare": {"rating": "corectă", "motiv": "P/E forward 18,8 sub mediana competitorilor 27,5"},
                "momentum": {"rating": "pozitiv", "motiv": "8/8 surprize"},
                "incredere": {"rating": "ridicată", "motiv": "date complete"}},
    "rezumat": "Evaluare rezonabilă; marja operațională 67,9% susține.",
    "fundamentale": [{"text": "P/E forward 18,8", "dovada": "pe_forward"}],
    "catalizatori": [{"data": "2026-11-05", "text": "Contract de 10 mld", "efect": "pozitiv", "sursa": "1"}],
    "puncte_forte": [{"titlu": "Surprize constante", "detaliu": "EPS 3,32 vs 3,24", "dovada": "istoric_trimestrial"}],
    "riscuri": [{"titlu": "Concentrare", "detaliu": "Top clienți", "dovada": "[1]", "semnal": "ponderea top 5"}],
    "de_urmarit": [{"indicator": "Marja brută GAAP", "prag": "< 67%", "cand": "Q4 FY26"}],
    "discrepante": [],
    "surse": [{"n": 1, "titlu": "Earnings", "publicatie": "Reuters", "data": "2026-11-05"}],
}


def _patch_network(monkeypatch):
    from tests.test_analysts import NOW, TARGETS, TREND, UPGRADES
    from tests.test_financial_health import BALANCE, CASHFLOW, INCOME
    from tests.test_ownership import INSTITUTIONS, MAJOR, sample_sec_result

    from app.services.analysis.analysts import build_analyst_view
    from app.services.analysis.financial_health import analyze_financial_health
    from app.services.analysis.holders import build_holders_view

    market = {**_market(), "ratios": ratios_from_info({"forwardPE": 18.75}),
              "eps_trend": {"0q": {"current": 3.84, "30daysAgo": 3.80, "90daysAgo": 3.70}},
              "eps_revisions": {"0q": {"upLast30days": 3.0, "downLast30days": 1.0}},
              "growth_estimates": {"0q": {"stockTrend": 0.968, "indexTrend": 0.29}, "LTG": {"indexTrend": 0.12}},
              "industry_key": "semiconductors",
              "analysts": build_analyst_view(UPGRADES, TREND, TARGETS, 347.0, 47, now=NOW),
              "financial_health": analyze_financial_health(BALANCE, INCOME, CASHFLOW, None, 12, 3000.0, "Technology"),
              "holders": build_holders_view(MAJOR, INSTITUTIONS, None), "insider_rows_yahoo": []}
    market["profile"] = {**market["profile"], "summary": "Broadcom designs semiconductors.",
                         "website": "https://www.broadcom.com"}
    monkeypatch.setattr(builder, "fetch_market_data", lambda s: market)
    monkeypatch.setattr(builder, "fetch_insider_transactions", lambda *a, **k: sample_sec_result())
    monkeypatch.setattr(builder, "fetch_price_history", lambda *a, **k: {
        "dates": ["2025-11-14", "2026-11-13"], "prices": [380.0, 347.0]})
    monkeypatch.setattr(builder, "fetch_sec_data", lambda *a: {})
    monkeypatch.setattr(builder, "fetch_news", lambda *a, **k: [])
    monkeypatch.setattr(builder, "fetch_peers", lambda *a, **k: [{"symbol": "NVDA", "pe_forward": 27.5}])
    monkeypatch.setattr(builder, "run_research", lambda *a: {"data": {"estimates": [
        {"quarter": "Q3 FY26", "revenue": 29.4e9, "source": "cnbc.com"}]}, "sources": []})
    monkeypatch.setattr(builder, "run_revenue_consensus", lambda *a: {"data": {}, "sources": []})
    seen = {}

    def fake_report(symbol, profile, verified, key, model, playbook=None, release=None, lang="en", filing=None):
        seen.update(verified=verified, playbook=playbook)
        return {"data": REPORT_JSON, "sources": [{"title": "reuters.com", "uri": "https://x"}]}

    monkeypatch.setattr(report_writer, "run_report", fake_report)
    return seen


def test_generate_analysis_composes_report(monkeypatch):
    seen = _patch_network(monkeypatch)
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k"))
    assert payload["report"]["verdict"]["valuation"]["rating"] == "fair"
    assert payload["payload_version"] == 3 and "strengths" not in payload and "risks" not in payload
    assert payload["report"]["strengths"][0]["title"] == "Surprize constante"
    assert payload["report"]["risks"][0]["signal"] == "ponderea top 5"
    # estimarea web de venituri (29.4e9) a intrat în grafic, dar NU în datele verificate trimise raportului
    assert "29400000000" not in json.dumps(seen["verified"])
    assert payload["verified_data"]["valuation_benchmarks"]["peers"][0]["symbol"] == "NVDA"
    # insiderii (Form 4) și deținătorii (13F) ajung în datele verificate ale raportului
    insiders = payload["verified_data"]["insiders"]
    assert insiders["source"] == "SEC Form 4" and insiders["last_90_days"]["open_market_sells"] == 1
    assert insiders["last_90_days"]["discretionary_sell_value_usd"] == 10_033_225
    assert insiders["last_open_market_buy"]["insider"] == "You Harry L."
    holders = payload["verified_data"]["holders"]
    assert holders["institutions_pct"] == 79.46 and holders["largest_holders"][0]["name"] == "Blackrock Inc."


def test_report_page_shows_verdict_and_flags(db_session, monkeypatch):
    _patch_network(monkeypatch)
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k"))
    db_session.add(CompanyAnalysis(symbol="AVGO", created_at=datetime.now(tz=timezone.utc), status="ok",
                                   payload_json=json.dumps(payload, default=str)))
    db_session.commit()

    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    try:
        page = TestClient(app, cookies={"lang": "ro"}).get("/analiza/AVGO").text
        english = TestClient(app).get("/analiza/AVGO").text
    finally:
        app.dependency_overrides.clear()
    # engleza e implicită: aceleași calificative și secțiuni, traduse
    assert 'lang="en"' in english and "Confidence in the data" in english and "fair" in english
    assert "Interpretation of the fundamentals" in english
    assert "corectă" not in english and "Încredere în date" not in english
    assert "Încredere în date" in page and "corectă" in page
    assert "Interpretarea indicatorilor fundamentali" in page and "De urmărit în următoarele trimestre" in page
    assert '<span class="num-ok" title="Cifră din datele verificate (yfinance / SEC)">18,8</span>' in page
    assert '<span class="num-flag" title="Nu apare nici în datele verificate, nici în surse (calcul nearătat sau inventată)">67,9%</span>' in page
    assert "Surprize constante" in page and "Semnal de urmărit: ponderea top 5" in page
    # secțiunile noi: estimări, price target-uri cu dată și firmă, analiza bilanțului
    assert "Estimări viitoare (consensul analiștilor)" in page and "+1.1%" in page  # revizia pe 30 de zile 3,80 → 3,84
    assert "Rothschild &amp; Co" in page and "2026-11-13" in page and "13:05 UTC" in page
    assert "Ținte vs. preț — ultimele 12 luni" in page and "Tendința recomandărilor" in page
    assert "Piotroski F-Score" in page and "Altman Z" in page and "Beneish M-Score" in page
    assert "Indicatori pe ani fiscali" in page and "Lichiditate curentă" in page
    # insideri și deținători
    assert "Tranzacțiile insiderilor" in page and "Brazeal Mark David" in page and "$10.0M" in page
    assert "Ultima cumpărare pe piață:" in page or "Cumpărări pe piață în ultimele 90 de zile" in page
    assert "Deținători instituționali și fonduri" in page and "Blackrock Inc." in page and "+3.18%" in page
    # profilul rămâne vizibil după secțiunea de bilanț (variabila `p` era suprascrisă de scorul Piotroski)
    assert "Descriere Yahoo Finance" in page and "site companie" in page


def test_verified_data_includes_balance_sheet_and_targets(monkeypatch):
    _patch_network(monkeypatch)
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k"))
    verified = payload["verified_data"]
    health = verified["financial_health"]
    assert health["fiscal_year"] == "FY25" and health["piotroski_f_score"] == 8
    assert health["piotroski_criteria_failed"] == ["Rising asset turnover"]
    assert health["ratios_last_year"]["current_ratio"] == 2.0
    targets = verified["analyst_price_targets"]
    assert targets["latest_actions"][0] == {
        "date": "2026-11-13", "firm": "Rothschild & Co", "action": "Downgrade", "prior_rating": "Buy",
        "new_rating": "Neutral", "prior_target_usd": 595.0, "new_target_usd": 398.0, "target_change_pct": -33.11}
    assert verified["recommendation_trend"][0]["buy"] == 40
    assert verified["estimated_growth_vs_sp500"]["Q4 FY26"] == {"company_pct": 96.8, "sp500_pct": 29.0}
    assert payload["price_history_1y"]["prices"] == [380.0, 347.0]


def test_save_retries_when_database_locked(db_session, monkeypatch):
    from sqlalchemy.exc import OperationalError

    real_commit = db_session.commit
    calls = {"n": 0}

    def flaky_commit():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("INSERT", {}, Exception("database is locked"))
        real_commit()

    monkeypatch.setattr(db_session, "commit", flaky_commit)
    import time

    monkeypatch.setattr(time, "sleep", lambda s: None)
    row = CompanyAnalysis(symbol="AVGO", created_at=datetime.now(tz=timezone.utc), status="ok", payload_json="{}")
    builder._save_with_retry(db_session, row)
    assert calls["n"] == 2 and row.id is not None


def test_checker_from_payload_numbers():
    numbers = collect_numbers({"a": 1.5, "b": [2, {"c": 3.25}], "d": None, "e": True})
    assert sorted(numbers) == [1.5, 2.0, 3.25]


# ── Mai puține cereri Gemini: raportul anterior și cercetarea refolosită ─────

BLOCKED = "The daily Gemini limit (requests), limit 20 has been reached."


def _page(db_session, path, lang="ro"):
    """Pagina randată în limba dată (implicit româna: verifică și catalogul de traduceri)."""
    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    try:
        return TestClient(app, cookies={"lang": lang}).get(path).text
    finally:
        app.dependency_overrides.clear()


def _store(db_session, payload, created_at, status="ok"):
    db_session.add(CompanyAnalysis(symbol=payload["symbol"], created_at=created_at, status=status,
                                   payload_json=json.dumps(payload, default=str)))
    db_session.commit()


def _blocked(payload, **changes):
    """Aceeași analiză, dar cu raportul blocat de limita zilnică Gemini."""
    return {**payload, "report": None, "report_raw": None, "report_sources": [], "report_error": BLOCKED,
            "strengths": [], "risks": [], **changes}


def test_page_falls_back_to_previous_report(db_session, monkeypatch):
    _patch_network(monkeypatch)
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k"))
    now = datetime.now(tz=timezone.utc)
    _store(db_session, payload, now - timedelta(days=2))
    # analiza nouă n-are raport, iar datele ei verificate nu mai conțin P/E-ul forward de 18,75
    _store(db_session, _blocked(payload, verified_data={}), now, status="partial")

    page = _page(db_session, "/analiza/AVGO")
    assert "Raportul nou nu a putut fi generat: " + BLOCKED in page and "Mai jos e raportul anterior" in page
    assert "Raport anterior, generat pe" in page and "acum 2 zile" in page
    # cifrele raportului vechi se verifică față de datele LUI, nu față de cele noi
    assert '<span class="num-ok" title="Cifră din datele verificate (yfinance / SEC)">18,8</span>' in page
    assert "Surprize constante" in page and "Semnal de urmărit: ponderea top 5" in page
    assert "catalizatorii de mai jos sunt din raportul" in page
    assert "reuters.com" in page  # sursele web ale raportului vechi


def test_no_fallback_when_previous_report_is_too_old(db_session, monkeypatch):
    _patch_network(monkeypatch)
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k"))
    now = datetime.now(tz=timezone.utc)
    _store(db_session, payload, now - timedelta(days=builder.REPORT_FALLBACK_DAYS + 1))
    _store(db_session, _blocked(payload), now, status="partial")

    page = _page(db_session, "/analiza/AVGO")
    assert "Raport indisponibil: " + BLOCKED in page and "Raport anterior" not in page


def test_research_reused_until_new_quarter(db_session, monkeypatch):
    _patch_network(monkeypatch)
    calls = []

    def fake_research(*a):
        calls.append("research")
        return {"data": {"estimates": [{"quarter": "Q3 FY26", "revenue": 29.4e9, "source": "cnbc.com"}],
                         "profile": [{"text": "Segmente: semiconductori și software", "source": "broadcom.com"}]},
                "sources": [{"title": "cnbc.com", "uri": "https://cnbc.com/x"}]}

    def fake_revenue(*a):
        calls.append("revenue")
        return {"data": {"revenue_consensus": [{"quarter": "Q2 FY26", "estimate": 15.0e9, "source": "reuters.com"}]},
                "sources": []}

    monkeypatch.setattr(builder, "run_research", fake_research)
    monkeypatch.setattr(builder, "run_revenue_consensus", fake_revenue)
    settings = Settings(_env_file=None, GEMINI_API_KEY="k")
    first = json.loads(builder.get_or_create_analysis(db_session, "AVGO", settings, force=True).payload_json)
    second = json.loads(builder.get_or_create_analysis(db_session, "AVGO", settings, force=True).payload_json)

    assert sorted(calls) == ["research", "revenue"]  # a doua generare n-a mai căutat pe web
    assert first["research_reused_from"] is None
    assert second["research_reused_from"] == second["research_at"] == first["research_at"]
    revenue = {p["q"]: p for p in second["indicators"]["charts"]["revenue"]["points"]}
    assert revenue["Q3 FY26"]["estimate"] == 29.4e9 and revenue["Q3 FY26"]["estimate_source"] == "web"
    assert second["research_raw"]["revenue_consensus"][0]["estimate"] == 15.0e9
    assert second["profile_points"][0]["text"].startswith("Segmente")
    assert second["research_sources"][0]["uri"] == "https://cnbc.com/x"
    assert second["report"]["verdict"]["valuation"]["rating"] == "fair"  # raportul se face la fiecare generare

    page = _page(db_session, "/analiza/AVGO")
    assert "sunt refolosite din cercetarea din" in page and "(cercetare din" in page

    # cu refolosirea dezactivată (0 zile) se caută din nou
    builder.get_or_create_analysis(
        db_session, "AVGO", Settings(_env_file=None, GEMINI_API_KEY="k", ANALYSIS_RESEARCH_CACHE_DAYS=0), force=True)
    assert sorted(calls) == ["research", "research", "revenue", "revenue"]


def test_reusable_research_rules():
    now = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)
    cached = {"at": "2026-11-01T10:00:00+00:00", "first_future": "Q4 FY26", "raw": {}}
    assert builder.reusable_research(cached, "Q4 FY26", 30, now=now) is cached
    assert builder.reusable_research(cached, "Q1 FY27", 30, now=now) is None  # între timp s-a raportat Q4 FY26
    assert builder.reusable_research(cached, "Q4 FY26", 10, now=now) is None  # mai veche de 10 zile
    assert builder.reusable_research(cached, "Q4 FY26", 0, now=now) is None  # refolosire dezactivată
    assert builder.reusable_research({**cached, "at": None}, "Q4 FY26", 30, now=now) is None
    assert builder.reusable_research(None, "Q4 FY26", 30, now=now) is None


def test_find_cached_research_skips_failed_runs(db_session):
    def row(day, payload, status="ok"):
        created = datetime(2026, 11, day, 10, tzinfo=timezone.utc)
        return CompanyAnalysis(symbol="AVGO", created_at=created, status=status,
                               payload_json=json.dumps({"generated_at": created.isoformat(),
                                                        "indicators": {"first_future": "Q4 FY26"}, **payload}))

    db_session.add_all([
        row(10, {"research_error": None, "profile_points": [{"text": "x", "source": "y"}],
                 "research_raw": {"estimates": [], "revenue_consensus": [], "sector_kpi": None}}),
        row(12, {"research_error": "Limita zilnică Gemini", "research_raw": {"estimates": None}}, status="partial"),
    ])
    db_session.commit()
    cached = builder.find_cached_research(db_session, "AVGO")
    assert cached["at"] == "2026-11-10T10:00:00+00:00" and cached["first_future"] == "Q4 FY26"
    assert cached["profile_points"] == [{"text": "x", "source": "y"}]


def test_peer_comparison_is_computed_not_left_to_the_model(monkeypatch):
    from app.services.analysis.report import peer_comparison

    rows = peer_comparison({"pe_forward": 17.83, "peg": 0.36, "gross_margin_ttm_pct": 64.0, "ev_ebitda": -3.0},
                           {"pe_forward": 10.27, "peg": 0.48, "gross_margin_ttm_pct": 74.7, "ev_ebitda": 17.2})
    assert rows["pe_forward"] == {"company": 17.83, "median": 10.27, "difference_pct": 73.6,
                                  "position": "above median", "meaning": "more expensive than peers"}
    assert rows["peg"]["meaning"] == "cheaper than peers"
    assert rows["gross_margin_ttm_pct"]["meaning"] == "weaker than peers"
    assert "ev_ebitda" not in rows  # multiplu negativ (pierderi): fără comparație
    assert peer_comparison({"pe_forward": 10.0}, None) is None

    _patch_network(monkeypatch)  # P/E forward 18,75 vs. NVDA 27,5
    payload = builder.generate_analysis("AVGO", Settings(_env_file=None, GEMINI_API_KEY="k"))
    comparison = payload["verified_data"]["valuation_benchmarks"]["vs_peer_median"]
    assert comparison["pe_forward"]["position"] == "below median" and comparison["pe_forward"]["difference_pct"] == -31.8


def test_gemini_citation_markers_are_removed():
    from app.services.analysis.report import strip_citations

    report = normalize_report({"summary": "AI revenue grew 221%. [cite: S1, 7, 12]",
                               "strengths": [{"title": "T", "detail": "Up to $230 billion by FY28. [cite: 12]"}]})
    assert report["summary"] == "AI revenue grew 221%." and report["strengths"][0]["detail"] == "Up to $230 billion by FY28."
    assert strip_citations("text [Cite: S1]") == "text"


def test_percentages_computable_from_verified_values():
    from app.services.analysis.verify import REFERENCE_CONSTANTS, derived_changes

    verified = {"valuation_and_price": {"price_usd": 100.0, "high_52w_usd": 125.0, "low_52w_usd": 60.0},
                "analyst_targets": {"target_mean_usd": 149.4},
                "consensus_estimates": {"eps_usd": {"FY26": {"avg": 31.80}, "FY27": {"avg": 25.96}}},
                "eps_estimate_revisions": {"FY27": {"current": 25.96, "30daysAgo": 24.0}},
                "financial_health": {"beneish_m_score": -1.27}}
    derived = NumberChecker(derived_changes(verified), fractions=False)
    checker = NumberChecker(collect_numbers(verified), exact=REFERENCE_CONSTANTS)
    text = ("Upside of 49.4% to the mean target; EPS FY27 25.96 vs FY26 31.80 (-18.4%); estimates revised up 8.2% "
            "in 30 days; 20% below the 52-week high; Beneish M of -1.27 is above -1.78; operating margin 18.4%.")
    markup, stats = annotate(text, checker, derived=derived)
    assert stats == {"ok": 4, "calc": 4, "src": 0, "flag": 1, "sign": 0}  # the "margin 18.4%" does not speak of a change
    assert '<span class="num-flag"' in str(markup).split("operating margin")[1]
