from datetime import datetime, timedelta, timezone

from app.db.models import Ticker
from app.services.ticker_validator import evaluate_info, revalidate_tickers, verify_ticker

AAPL_INFO = {
    "quoteType": "EQUITY",
    "exchange": "NMS",
    "regularMarketPrice": 190.0,
    "marketCap": 3_000_000_000_000,
    "shortName": "Apple Inc.",
    "sector": "Technology",
}


def _fake_fetch(mapping):
    calls = []

    def fetch(symbol, ttl_seconds=0):
        calls.append(symbol)
        value = mapping.get(symbol, {})
        if isinstance(value, Exception):
            raise value
        return value

    return fetch, calls


def test_evaluate_rules():
    assert evaluate_info(AAPL_INFO)[0] is True
    assert evaluate_info({})[0] is None
    assert evaluate_info({**AAPL_INFO, "exchange": "PNK"})[0] is False  # OTC
    assert evaluate_info({**AAPL_INFO, "quoteType": "INDEX"})[0] is False
    assert evaluate_info({**AAPL_INFO, "regularMarketPrice": 0.2})[0] is False
    assert evaluate_info({**AAPL_INFO, "marketCap": 10_000_000})[0] is False
    etf = {"quoteType": "ETF", "exchange": "PCX", "regularMarketPrice": 250.0, "shortName": "Vanguard Total"}
    assert evaluate_info(etf)[0] is True


def test_validator_valid_and_cached(monkeypatch, db_session):
    fetch, calls = _fake_fetch({"AAPL": AAPL_INFO})
    monkeypatch.setattr("app.services.ticker_validator.fetch_info", fetch)

    valid, meta = verify_ticker(db_session, "aapl")
    assert valid is True
    assert meta["exchange"] == "NMS"
    ticker = db_session.get(Ticker, "AAPL")
    assert ticker.company_name == "Apple Inc."

    # A doua verificare în 24h nu mai face apel de rețea
    valid, meta = verify_ticker(db_session, "AAPL")
    assert valid is True and meta.get("cached")
    assert calls == ["AAPL"]


def test_validator_invalid_is_persisted(monkeypatch, db_session):
    fetch, _ = _fake_fetch({"FAKE": {"quoteType": "NONE"}})
    monkeypatch.setattr("app.services.ticker_validator.fetch_info", fetch)
    valid, _ = verify_ticker(db_session, "FAKE")
    assert valid is False
    assert db_session.get(Ticker, "FAKE").is_valid is False


def test_network_error_does_not_mark_invalid(monkeypatch, db_session):
    fetch, calls = _fake_fetch({"NVDA": RuntimeError("timeout")})
    monkeypatch.setattr("app.services.ticker_validator.fetch_info", fetch)
    valid, _ = verify_ticker(db_session, "NVDA")
    assert valid is False
    assert db_session.get(Ticker, "NVDA") is None  # nimic persistat
    # eșecul e ținut minte câteva ore, fără re-interogare în aceeași rulare
    verify_ticker(db_session, "NVDA")
    assert calls == ["NVDA"]


def test_revalidate_invalidates_suspicious(monkeypatch, db_session):
    old = datetime.now(tz=timezone.utc) - timedelta(days=60)
    db_session.add_all([
        Ticker(symbol="IRA", is_valid=True, company_name=None, last_seen=old),
        Ticker(symbol="AAPL", is_valid=True, company_name="Apple Inc.", last_seen=old),
    ])
    db_session.commit()
    fetch, calls = _fake_fetch({"IRA": {}})
    monkeypatch.setattr("app.services.ticker_validator.fetch_info", fetch)

    stats = revalidate_tickers(db_session, only_suspicious=True)
    assert stats == {"checked": 1, "invalidated": 1}
    assert db_session.get(Ticker, "IRA").is_valid is False
    assert db_session.get(Ticker, "AAPL").is_valid is True
    assert calls == ["IRA"]
