"""Q-01: the quality measure of saved reports (green / calculated / blue / red) and the reference-set table."""

import json
from datetime import datetime, timedelta, timezone

from app.db.models import AnalysisRun, CompanyAnalysis
from app.services.analysis import quality
from app.services.analysis.verify import numbers_in_texts

PAYLOAD = {
    "verified_data": {"valuation": {"pe_trailing": 18.75, "market_cap_usd": 1_500_000_000_000}},
    "source_numbers": numbers_in_texts(["The company guided to revenue of $34.8 billion."]),
    "report_provider": "gemini",
    "report_model": "gemini-2.5-flash",
    "report": {
        "verdict": {"valuation": {"rating": "fair", "reason": "P/E of 18.8 is reasonable."},
                    "momentum": {"rating": "positive", "reason": "Guidance raised to 34.8 billion; margin 77.7%."}},
        "summary": "Market cap of 1.5 trillion.",
        "fundamentals": [{"text": "P/E 18.8, made-up figure 123.4"}],
        "sector": [], "strengths": [], "risks": [],
        "catalysts": [{"text": "Order worth 10 billion", "effect": "up to 5%"}],
    },
}


def test_measure_counts_each_state_and_red_in_the_verdict():
    result = quality.measure(PAYLOAD)
    # green: 18.8 (twice) and 1.5 trillion; blue: 34.8; red: 77.7 (verdict) and 123.4
    assert result["counts"] == {"ok": 3, "calc": 0, "src": 1, "flag": 2}
    assert result["verdict_red"] == 1 and result["total"] == 6
    assert round(result["red_share"], 3) == 0.333
    assert result["news_counts"]["flag"] == 2  # the catalysts are counted apart
    assert not quality.passes(result)
    assert quality.measure({"report": None}) is None


def test_reference_table_uses_the_latest_report_and_the_run_duration(db_session):
    now = datetime.now(tz=timezone.utc)
    clean = json.loads(json.dumps(PAYLOAD))
    clean["report"]["verdict"]["momentum"]["reason"] = "Guidance raised to 34.8 billion."
    clean["report"]["fundamentals"] = [{"text": "P/E 18.8"}]
    older = CompanyAnalysis(symbol="AVGO", created_at=now - timedelta(days=2), payload_json=json.dumps(PAYLOAD))
    newer = CompanyAnalysis(symbol="AVGO", created_at=now - timedelta(days=1), payload_json=json.dumps(clean))
    no_report = CompanyAnalysis(symbol="AVGO", created_at=now, payload_json=json.dumps({"report": None}))
    db_session.add_all([older, newer, no_report])
    db_session.flush()
    db_session.add(AnalysisRun(symbol="AVGO", status="done", created_at=now, started_at=now - timedelta(minutes=3),
                               finished_at=now, analysis_id=newer.id))
    db_session.commit()

    table = quality.reference_table(db_session, ("AVGO", "JPM"))
    avgo, jpm = table
    assert jpm == {"symbol": "JPM", "missing": True}
    assert avgo["counts"] == {"ok": 3, "calc": 0, "src": 1, "flag": 0} and avgo["passes"] is True
    assert avgo["seconds"] == 180 and avgo["provider"] == "gemini"
    total = quality.summary(table)
    assert total["measured"] == 1 and total["of"] == 2 and total["passing"] == 1 and total["red_share"] == 0


def test_quality_command_prints_the_table(db_session, monkeypatch, capsys):
    from app import cli

    monkeypatch.setattr(cli, "SessionLocal", lambda: db_session)
    db_session.add(CompanyAnalysis(symbol="NVDA", created_at=datetime.now(tz=timezone.utc),
                                   payload_json=json.dumps(PAYLOAD)))
    db_session.commit()
    cli.print_quality(["nvda", "jpm"])
    out = capsys.readouterr().out
    assert "NVDA" in out and "FAIL" in out and "no saved report" in out and "1 of 2 measured, 0 pass" in out


def test_durations_and_their_abbreviations_are_not_figures():
    from app.services.analysis.verify import extract_numbers

    found = lambda text: [t.raw for t in extract_numbers(text)]  # noqa: E731
    assert found("18 tăieri în 90 de zile, cotă -59,1% sub maximul 52s") == ["-59,1%"]  # the sign is read
    assert found("below the 52w high after 90d; 120 weeks") == []
    assert found("revenue of 250 and 52 million") == ["250", "52 million"]  # numbers and amounts stay figures


# ── Dealbreaker quality gate (WP-05) ─────────────────────────────────────────

def _clean_payload(**extra):
    payload = json.loads(json.dumps(PAYLOAD))
    payload["report"]["verdict"]["momentum"]["reason"] = "Guidance raised to 34.8 billion."
    payload["report"]["fundamentals"] = [{"text": "P/E 18.8"}]
    payload["report"]["catalysts"] = []
    payload.update(extra)
    return payload


def test_a_clean_report_passes_every_dealbreaker():
    row = quality.measure(_clean_payload())
    assert quality.gate_failures(row) == [] and quality.passes(row)
    assert row["sign_errors"] == 0 and row["unknown_facts"] == 0 and row["missing_sector_themes"] == []


def test_each_dealbreaker_fails_the_gate_on_its_own():
    signed = _clean_payload(verified_data={"valuation": {"pe_trailing": 18.75, "market_cap_usd": 1.5e12},
                                           "profitability_and_health": {"revenue_growth_yoy_pct": -15.2}})
    signed["report"]["fundamentals"].append({"text": "Revenue grew +15.2%."})
    for payload, reason in ((signed, "sign_errors"),
                            (_clean_payload(report_unknown_facts=["F77"]), "unknown_facts"),
                            (_clean_payload(sector_profile={"key": "ai_chips"}), "missing_sector_themes")):
        row = quality.measure(payload)
        failures = quality.gate_failures(row)
        # a wrong sign is also a red figure, so in a short report it lifts the red share too
        assert (reason in failures) if reason == "sign_errors" else failures == [reason], reason
        assert not quality.passes(row)


def test_sector_themes_covered_by_the_report_pass():
    from app.services.analysis.sectors import get_playbook

    themes = get_playbook("ai_chips").themes
    payload = _clean_payload(sector_profile={"key": "ai_chips"})
    payload["report"]["sector"] = [{"theme": t, "finding": "covered", "evidence": "[S1]"} for t in themes]
    assert quality.measure(payload)["missing_sector_themes"] == []


def test_quality_strict_exits_with_1_when_a_reference_ticker_fails(db_session, monkeypatch):
    import pytest

    from app import cli

    monkeypatch.setattr(cli, "SessionLocal", lambda: db_session)
    db_session.add(CompanyAnalysis(symbol="NVDA", created_at=datetime.now(tz=timezone.utc),
                                   payload_json=json.dumps(PAYLOAD)))
    db_session.commit()
    assert cli.print_quality(["nvda"], strict=False) == 0
    with pytest.raises(SystemExit) as exit_info:
        cli.print_quality(["nvda"], strict=True)
    assert exit_info.value.code == 1
    db_session.query(CompanyAnalysis).delete()
    db_session.add(CompanyAnalysis(symbol="NVDA", created_at=datetime.now(tz=timezone.utc),
                                   payload_json=json.dumps(_clean_payload())))
    db_session.commit()
    assert cli.print_quality(["nvda"], strict=True) == 0


def test_admin_status_names_the_failed_dealbreakers(db_session):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    db_session.add(CompanyAnalysis(symbol="NVDA", created_at=datetime.now(tz=timezone.utc),
                                   payload_json=json.dumps(_clean_payload(report_unknown_facts=["F77"]))))
    db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        page = TestClient(app).get("/admin/status").text
    finally:
        app.dependency_overrides.clear()
    assert "unknown {F…} id" in page and "wrong sign" in page
