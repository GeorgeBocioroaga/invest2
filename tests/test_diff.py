"""What changed since the previous report (ANL-16): computed from two payloads, shown on the analysis page."""

import json
from datetime import datetime, timedelta, timezone

from app.db.models import CompanyAnalysis
from app.services.analysis.diff import compare


def _payload(rating="fair", price=100.0, catalysts=("Contract with OpenAI for 10 GW of accelerators",),
             risks=("Customer concentration",), release="2026-09-02", trades=(), generated="2026-11-01T10:00:00+00:00",
             eps=5.0):
    return {
        "generated_at": generated,
        "profile": {"price": price, "market_cap": price * 1e9, "forward_pe": 25.0, "target_mean": 150.0,
                    "analysts": 40, "recommendation": "buy"},
        "estimates": {"labels": {"0y": "FY26"}, "eps": {"0y": {"avg": eps}}},
        "earnings_release": {"filed": release, "title": "Results", "url": "https://sec.gov/x"},
        "insiders": {"transactions": list(trades)},
        "report": {
            "verdict": {"evaluare": {"rating": rating}, "momentum": {"rating": "positive"},
                        "incredere": {"rating": "high"}},
            "catalizatori": [{"text": c} for c in catalysts],
            "riscuri": [{"titlu": r} for r in risks],
            "de_urmarit": [{"indicator": "AI revenue growth", "prag": "below 50%", "cand": "Q4"}],
        },
    }


def test_compare_lists_what_changed():
    old = _payload()
    new = _payload(rating="expensive", price=120.0, eps=5.5, release="2026-12-05",
                   catalysts=("OpenAI contract for 10 GW of accelerators confirmed",  # reworded: same item
                              "New $5 billion buyback program"),
                   risks=("Customer concentration", "Export restrictions to China"),
                   trades=[{"kind": "sell", "filed": "2026-11-20", "date": "2026-11-18"},
                           {"kind": "buy", "filed": "2026-10-01", "date": "2026-09-30"},  # before the old report
                           {"kind": "gift", "filed": "2026-11-21", "date": "2026-11-21"}],  # not a market trade
                   generated="2026-12-06T10:00:00+00:00")
    diff = compare(new, old)
    assert diff["verdict_changed"] and diff["verdict"][0] == {"axis": "evaluare", "old": "fair", "new": "expensive",
                                                              "changed": True}
    labels = {m["label"]: m for m in diff["metrics"]}
    assert labels["Share price"]["change_pct"] == 20.0 and labels["EPS consensus %(period)s"]["period"] == "FY26"
    assert "Forward P/E" not in labels  # unchanged
    assert diff["new_catalysts"] == ["New $5 billion buyback program"]
    assert diff["new_risks"] == ["Export restrictions to China"] and diff["dropped_risks"] == []
    assert diff["new_release"]["filed"] == "2026-12-05"
    assert diff["insider_sells"] == 1 and diff["insider_buys"] == 0
    assert diff["previous_watch"][0]["indicator"] == "AI revenue growth" and diff["empty"] is False


def test_compare_same_report_is_empty_and_missing_report_is_none():
    assert compare(_payload(), _payload())["empty"] is True
    assert compare({**_payload(), "report": None}, _payload()) is None


def test_page_shows_changes(db_session, monkeypatch):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app
    from tests.test_analysis import _fake_payload
    from tests.test_report import REPORT_JSON
    from app.services.analysis.report import normalize_report

    now = datetime.now(tz=timezone.utc)
    base = {**_fake_payload(), "report": normalize_report(REPORT_JSON)}
    older = json.loads(json.dumps(base))
    older["report"]["verdict"]["evaluare"]["rating"] = "cheap"
    older["generated_at"] = (now - timedelta(days=10)).isoformat()
    db_session.add(CompanyAnalysis(symbol="AVGO", created_at=now - timedelta(days=10), status="ok",
                                   payload_json=json.dumps(older)))
    db_session.add(CompanyAnalysis(symbol="AVGO", created_at=now, status="ok", payload_json=json.dumps(base)))
    db_session.commit()

    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    try:
        page = TestClient(app).get("/analiza/AVGO").text
    finally:
        app.dependency_overrides.clear()
    assert "What changed since the previous report" in page


def test_analysis_page_shows_the_reddit_signal(db_session):
    from fastapi.testclient import TestClient

    from app.db.models import ScoreSnapshot, Ticker
    from app.db.session import get_db
    from app.main import app
    from tests.test_analysis import _fake_payload

    now = datetime.now(tz=timezone.utc)
    db_session.add(Ticker(symbol="AVGO", is_valid=True))
    db_session.add(ScoreSnapshot(symbol="AVGO", as_of_ts=now, total_score=61.4, reddit_trend_score=40.0,
                                 reddit_sentiment_score=58.0, fundamental_score=70.0, explanation_json=json.dumps(
                                     {"total_mentions_7d": 12, "sentiment_raw": 0.21,
                                      "hype_risk": {"flag": True, "reasons": ["attention_spike", "small_cap"],
                                                    "spike_ratio": 4.0, "run_up_pct": None}})))
    db_session.add(CompanyAnalysis(symbol="AVGO", created_at=now, status="ok", payload_json=json.dumps(_fake_payload())))
    db_session.commit()

    def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    try:
        page = TestClient(app).get("/analiza/AVGO").text
    finally:
        app.dependency_overrides.clear()
    assert "Reddit: 12 mentions in 7 days" in page and "sentiment +0.21" in page and "ranking score 61" in page
    assert "hype risk" in page
