"""The alert center (WP-09): the filters of /alerts, reading and dismissing, and the unread count of the sidebar."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.models import MarketAlert
from app.db.session import get_db
from app.db.thesis_models import ALERT_CATEGORIES, ALERT_SEVERITIES
from app.main import app
from app.services import alerts
from app.services.alert_types import AlertDraft

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)


@pytest.fixture()
def client(db_session):
    db = db_session

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    drafts = [AlertDraft("MU", "k1", "sec_filing", "high", "10-Q filed on %(date)s: quarterly report",
                         {"date": "2026-12-27"}, "https://www.sec.gov/x"),
              AlertDraft("MU", "k2", "hype", "medium", "Earnings expected on %(date)s", {"date": "2026-12-30"},
                         "javascript:alert(1)"),
              AlertDraft("AMD", "k3", "earnings", "info", "Earnings expected on %(date)s", {"date": "2026-12-29"})]
    alerts.store_alerts(db, drafts, NOW)
    db.commit()
    yield TestClient(app, follow_redirects=False)
    app.dependency_overrides.clear()


def _shown(client, query: str = "") -> int:
    return client.get("/alerts" + query).text.count('class="alert-row')


def test_filters_of_the_alert_center(client):
    assert _shown(client) == 3 and _shown(client, "?severity=high") == 1 and _shown(client, "?category=earnings") == 1
    assert _shown(client, "?symbol=mu") == 2 and _shown(client, "?symbol=mu&severity=info") == 0
    assert _shown(client, "?severity=x&category=y&symbol=!!&unread=z") == 3  # unknown filters are ignored
    page = client.get("/alerts").text
    assert "https://www.sec.gov/x" in page and "javascript:" not in page
    client.cookies.set("lang", "ro")
    assert "10-Q depus pe 2026-12-27: raport trimestrial" in client.get("/alerts").text


def test_reading_and_dismissing(client, db_session):
    ids = {row.event_key: row.id for row in db_session.execute(select(MarketAlert)).scalars()}
    assert client.get("/api/status/summary").json()["unread_alerts"] == 3
    row = client.post(f"/alerts/{ids['k1']}/read", headers={"HX-Request": "true"})
    assert row.status_code == 200 and 'class="alert-row "' in row.text
    assert json.loads(row.headers["HX-Trigger"]) == {"alerts-changed": {"unread": 2}}
    assert _shown(client, "?unread=1") == 2 and _shown(client) == 3
    gone = client.post(f"/alerts/{ids['k2']}/dismiss", headers={"HX-Request": "true"})
    assert gone.text == "" and _shown(client) == 2
    assert client.post(f"/alerts/{ids['k3']}/read").headers["location"] == "/alerts"  # without JavaScript
    assert client.post("/alerts/999/read").status_code == client.post("/alerts/999/dismiss").status_code == 404
    assert client.get("/api/status/summary").json()["unread_alerts"] == 0


def test_mark_all_as_read(client, db_session):
    assert client.post("/alerts/read-all").status_code == 303
    assert alerts.unread_count(db_session) == 0 and _shown(client) == 3


def test_labels_cover_every_category_and_severity():
    from app.web.thesis_views import category_labels, severity_labels

    assert set(category_labels()) == set(ALERT_CATEGORIES) and set(severity_labels()) == set(ALERT_SEVERITIES)


def test_an_alert_with_damaged_details_shows_its_stored_title(db_session):
    for damaged in (None, "{", "[]", '{"params": {}}', '{"text": "x", "params": 3}'):
        assert alerts.alert_title(MarketAlert(title="Stored", detail_json=damaged)) == "Stored"


def test_an_id_too_large_for_the_database_is_refused(client):
    for action in ("read", "dismiss"):
        assert client.post(f"/alerts/{10 ** 30}/{action}").status_code == 422
        assert client.post(f"/alerts/0/{action}").status_code == 422


def test_the_summary_line_follows_the_rows(client):
    page = client.get("/alerts").text
    assert 'id="alert-counts" data-total="3"' in page and "3 of 3 alerts shown, 3 unread in all." in page
    assert 'addEventListener("alerts-changed"' in page
