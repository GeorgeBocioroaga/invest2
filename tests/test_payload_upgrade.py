"""Canonical English payload v3 (WP-04, ADR-2): one pure adapter reads every saved analysis — v1 (no version,
Romanian report keys, sometimes Romanian verified-data keys), v2 (Romanian report and web-note keys) — and returns
the v3 structure the whole app reads. Fixtures: two real saved payloads, trimmed (tests/fixtures)."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.services.analysis import schema

FIXTURES = Path(__file__).resolve().parent / "fixtures"
RO_REPORT_KEYS = {"rezumat", "fundamentale", "catalizatori", "puncte_forte", "riscuri", "de_urmarit", "discrepante",
                  "surse"}
RO_ITEM_KEYS = {"dovada", "tema", "constatare", "titlu", "detaliu", "semnal", "prag", "cand", "efect", "sursa",
                "publicatie", "motiv", "fapt"}


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _all_keys(node) -> set[str]:
    keys: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            keys.add(key)
            keys |= _all_keys(value)
    elif isinstance(node, list):
        for value in node:
            keys |= _all_keys(value)
    return keys


def _assert_v3(payload: dict) -> None:
    assert payload["payload_version"] == schema.PAYLOAD_VERSION == 3
    report = payload["report"]
    assert set(schema.REPORT_KEYS) <= set(report)
    assert set(report["verdict"]) == set(schema.AXES)
    for axis in schema.AXES:
        assert set(report["verdict"][axis]) >= {"rating", "reason", "level", "inferred"}
    for section, fields in schema.SECTION_FIELDS.items():
        for item in report[section]:
            assert set(fields) <= set(item), (section, item)
    assert not (_all_keys(report) & (RO_REPORT_KEYS | RO_ITEM_KEYS))
    for note in (payload.get("web_research") or {}).get("notes") or []:
        assert set(note) >= {"theme", "fact", "source"} and not set(note) & {"tema", "fapt", "sursa"}


def test_v1_payload_upgrades_to_v3():
    raw = _load("payload_v1.json")
    assert "payload_version" not in raw and "rezumat" in raw["report"]
    upgraded = schema.upgrade_payload(raw)
    _assert_v3(upgraded)
    report = raw["report"]
    assert upgraded["report"]["summary"] == report["rezumat"]
    assert upgraded["report"]["verdict"]["valuation"]["reason"] == report["verdict"]["evaluare"]["motiv"]
    assert upgraded["report"]["verdict"]["confidence"]["level"] == report["verdict"]["incredere"]["level"]
    assert upgraded["report"]["risks"][0]["signal"] == report["riscuri"][0]["semnal"]
    assert upgraded["report"]["watch"][0]["threshold"] == report["de_urmarit"][0]["prag"]
    assert upgraded["report"]["sources"][0]["publication"] == report["surse"][0]["publicatie"]
    # v1 verified data was saved with the Romanian names: now English, values untouched
    verified = upgraded["verified_data"]
    assert "evaluare_si_pret" not in verified and "valuation_and_price" in verified
    assert verified["valuation_and_price"]["price_usd"] == raw["verified_data"]["evaluare_si_pret"]["pret_usd"]
    # the top-level copies of strengths / risks are dropped when the report holds them
    assert "strengths" not in upgraded and "risks" not in upgraded


def test_v2_payload_upgrades_to_v3():
    raw = _load("payload_v2.json")
    assert raw["payload_version"] == 2 and raw["web_research"]["notes"][0]["tema"]
    upgraded = schema.upgrade_payload(raw)
    _assert_v3(upgraded)
    note = raw["web_research"]["notes"][0]
    assert upgraded["web_research"]["notes"][0] == {"theme": note["tema"], "fact": note["fapt"],
                                                    "source": note["sursa"]}
    assert upgraded["report"]["sector"][0]["finding"] == raw["report"]["sector"][0]["constatare"]
    assert upgraded["verified_data"] == raw["verified_data"]  # already English in v2


@pytest.mark.parametrize("name", ["payload_v1.json", "payload_v2.json"])
def test_upgrade_is_idempotent_and_pure(name):
    raw = _load(name)
    original = copy.deepcopy(raw)
    once = schema.upgrade_payload(raw)
    assert raw == original  # the input is not modified
    assert schema.upgrade_payload(once) == once
    assert schema.upgrade_payload(copy.deepcopy(once)) is not None


def test_a_payload_without_a_report_keeps_its_old_strengths_and_risks():
    raw = {"symbol": "AVGO", "strengths": [{"title": "AI", "detail": "x", "evidence": "e"}],
           "risks": [{"title": "Clients", "detail": "y", "watch": "z"}], "report": None}
    upgraded = schema.upgrade_payload(raw)
    assert upgraded["report"] is None and upgraded["strengths"] == raw["strengths"]
    assert upgraded["risks"] == raw["risks"]


def test_odd_legacy_items_get_every_canonical_field():
    raw = {"report": {"verdict": {"evaluare": {"rating": "cheap", "motiv": "P/E 7"}}, "rezumat": "S",
                      "fundamentale": ["plain text item"], "riscuri": [{"titlu": "T"}]}}
    report = schema.upgrade_payload(raw)["report"]
    assert report["fundamentals"] == [{"text": "plain text item", "evidence": ""}]
    assert report["risks"] == [{"title": "T", "detail": "", "evidence": "", "signal": ""}]
    assert report["verdict"]["valuation"] == {"rating": "cheap", "reason": "P/E 7", "level": 0, "inferred": False}
    assert report["verdict"]["momentum"]["rating"] == "—" and report["catalysts"] == []


def test_store_load_payload_is_the_single_reader(db_session):
    from app.db.models import CompanyAnalysis
    from app.services.analysis import store

    row = CompanyAnalysis(symbol="AVGO", created_at=datetime.now(tz=timezone.utc),
                          payload_json=json.dumps(_load("payload_v1.json")))
    db_session.add(row)
    db_session.commit()
    _assert_v3(store.load_payload(row))
    assert store.load_payload(CompanyAnalysis(symbol="X", created_at=datetime.now(tz=timezone.utc),
                                              payload_json="not json")) is None


def test_new_analyses_are_saved_as_v3():
    from app.services.analysis.report_normalize import normalize_report

    report = normalize_report({"verdict": {"valuation": {"rating": "fair", "reason": "r"}}, "summary": "s",
                               "fundamentals": [{"text": "t", "evidence": "pe_forward"}]})
    assert set(schema.REPORT_KEYS) <= set(report) and report["verdict"]["valuation"]["reason"] == "r"
    assert report["fundamentals"] == [{"text": "t", "evidence": "pe_forward"}]


@pytest.mark.parametrize("name, symbol", [("payload_v1.json", "AVGO"), ("payload_v2.json", "AMAT")])
def test_legacy_payloads_render_on_the_analysis_page_and_the_dashboard(db_session, name, symbol):
    from fastapi.testclient import TestClient

    from app.db.models import CompanyAnalysis, Ticker
    from app.db.session import get_db
    from app.main import app

    from tests.test_analysis import _fake_payload

    raw = _load(name)  # the saved report, verified data and notes over a complete page payload
    stored = {**{k: v for k, v in _fake_payload().items() if k not in ("payload_version", "strengths", "risks")}, **raw}
    db_session.add(Ticker(symbol=symbol, is_valid=True, company_name=symbol))
    db_session.add(CompanyAnalysis(symbol=symbol, created_at=datetime.now(tz=timezone.utc), status="ok",
                                   payload_json=json.dumps(stored)))
    db_session.commit()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app)
        page = client.get(f"/analiza/{symbol}")
        assert page.status_code == 200
        reason = raw["report"]["verdict"]["evaluare"]["motiv"]
        assert reason.split()[0] in page.text and raw["report"]["riscuri"][0]["titlu"] in page.text
        if name == "payload_v2.json":  # the web notes of the local model's research
            assert raw["web_research"]["notes"][0]["fapt"][:30] in page.text
        detail = client.get(f"/api/dashboard/detail/{symbol}")
        assert detail.status_code == 200 and raw["report"]["rezumat"][:40] in detail.text
    finally:
        app.dependency_overrides.clear()


def test_quality_table_reads_legacy_payloads(db_session):
    from app.db.models import CompanyAnalysis
    from app.services.analysis import quality

    db_session.add(CompanyAnalysis(symbol="AVGO", created_at=datetime.now(tz=timezone.utc), status="ok",
                                   payload_json=json.dumps(_load("payload_v1.json"))))
    db_session.commit()
    row = quality.reference_table(db_session, ("AVGO",))[0]
    assert not row["missing"] and row["total"] > 0
