# Project Map (Invest2)

This file lists the main source/config files in the repo and summarizes what each one does.
Generated to make it easy to paste selective files into ChatGPT for deeper review.

Notes
- `__pycache__` folders are omitted (generated artifacts).
- If you want **the shortest useful subset** to paste into ChatGPT, see the section "Recommended files to share" at the end.

## Root
- `README.md` — Main project documentation, run steps, Docker usage, limitations, and disclaimers.
- `requirements.txt` — Python dependencies (FastAPI, SQLAlchemy, APScheduler, yfinance, etc.).
- `Makefile` — Convenience commands: tests, docker build/run, alembic upgrade.
- `Dockerfile` — Container build for Cloud Run; installs deps and runs uvicorn on `$PORT`.
- `docker-compose.yml` — Optional local compose (web + optional Postgres).
- `alembic.ini` — Alembic configuration.
- `.env.example` — Environment variable template (defaults include `valueinvesting`).

## app/
- `app/__init__.py` — Package marker.
- `app/main.py` — FastAPI app, lifespan init, /health, /metrics, admin endpoints (`/admin/ingest/now`, `/admin/process/now`, `/admin/rank/now`), ProxyHeaders middleware.
- `app/cli.py` — CLI entrypoints for ingest, process, fundamentals, rank, show-config.
- `app/scheduler.py` — Legacy scheduler (older jobs). Not used by main app (replaced by `app/tasks/scheduler.py`).

### app/core/
- `app/core/__init__.py` — Package marker.
- `app/core/config.py` — Pydantic settings (env vars). Defaults include `valueinvesting` in `SUBREDDITS`.
- `app/core/logging.py` — JSON-ish logging with python-json-logger.
- `app/core/metrics.py` — Prometheus metrics counters/gauges.

### app/db/
- `app/db/__init__.py` — Package marker.
- `app/db/base.py` — SQLAlchemy DeclarativeBase.
- `app/db/session.py` — Engine/session setup, SQLite dir creation, `init_db()`, `db_health()`.
- `app/db/models.py` — SQLAlchemy models for all entities (SubredditConfig, SocialPost, Ticker, ScoreSnapshot, etc.).

### app/tasks/
- `app/tasks/__init__.py` — Package marker.
- `app/tasks/scheduler.py` — APScheduler jobs + DB locking via SettingsKV; ingest/process/fundamentals/ranking/earnings.

### app/services/
- `app/services/__init__.py` — Package marker.
- `app/services/reddit_public_json_client.py` — Public JSON Reddit client (httpx, backoff, 403/429 handling).
- `app/services/reddit_rss_fallback.py` — RSS fallback via feedparser; ensures `created_utc` set even if missing.
- `app/services/reddit_ingest.py` — Ingest pipeline; uses SubredditConfig, sorts, fallback to RSS; records errors in SettingsKV.
- `app/services/ticker_extractor.py` — Regex-based ticker extraction with large exclusions.
- `app/services/sentiment.py` — VADER sentiment wrapper.
- `app/services/ticker_validator.py` — yfinance validation + DB cache; uses `merge` to avoid duplicate inserts.
- `app/services/aggregations.py` — Extract tickers from posts, add TickerMention, compute daily aggs + trends. Uses cache to avoid duplicate validations.
- `app/services/finance_provider.py` — yfinance wrapper for fundamentals, earnings calendar, analyst targets; caches snapshots in DB.
- `app/services/fundamental_scoring.py` — Rule-based fundamental score (0..100) + explanation.
- `app/services/reddit_scoring.py` — Trend/sentiment scoring from TickerDailyAgg.
- `app/services/ranking.py` — Combines scores with weights/penalties and writes ScoreSnapshot.

Legacy/unused helpers (kept for reference):
- `app/services/reddit_client.py` — Older Reddit client.
- `app/services/nlp.py` — Older regex+VADER helper.
- `app/services/finance.py` — Older finance refresh job.

### app/web/
- `app/web/__init__.py` — Package marker.
- `app/web/routes.py` — All HTML routes, CSV export, admin status, settings save. Adds on-demand fundamentals when opening a ticker.
- `app/web/static/css/styles.css` — CSS for the UI.

### app/web/templates/
- `app/web/templates/base.html` — Base layout, navbar, footer.
- `app/web/templates/index.html` — Dashboard (filters, scores, recent posts).
- `app/web/templates/ticker.html` — Ticker detail (scores, fundamentals, forecast, charts, posts).
- `app/web/templates/watchlist.html` — Watchlist UI (add/remove/update notes).
- `app/web/templates/calendar.html` — Earnings calendar from watchlist.
- `app/web/templates/settings.html` — JSON settings editor (subreddits, weights, etc.).
- `app/web/templates/admin_status.html` — Scheduler + ingest status, error counts.
- `app/web/templates/disclaimer.html` — Legal disclaimer page.
- `app/web/templates/partials/watchlist_button.html` — HTMX watchlist toggle.
- `app/web/templates/partials/overview.html` — Optional overview partial (not used by default).

## alembic/
- `alembic/env.py` — Alembic environment + metadata import.
- `alembic/script.py.mako` — Alembic template.
- `alembic/versions/0001_create_tables.py` — Initial migration (all tables + indexes).

## tests/
- `tests/__init__.py` — Package marker.
- `tests/test_smoke.py` — Imports app to ensure basic startup.
- `tests/test_reddit_public_json.py` — Mocks httpx Reddit client.
- `tests/test_ticker_extractor.py` — Regex extraction tests.
- `tests/test_ticker_validator.py` — yfinance validation (mocked).
- `tests/test_scoring.py` — Scoring/penalty tests.
- `tests/test_integration_sqlite.py` — In-memory SQLite integration for process/agg.

## Recommended files to share (minimal but complete understanding)
If you want to paste files into ChatGPT for a full review, start with:
- `app/main.py`
- `app/core/config.py`
- `app/db/models.py`
- `app/db/session.py`
- `app/tasks/scheduler.py`
- `app/services/reddit_public_json_client.py`
- `app/services/reddit_rss_fallback.py`
- `app/services/reddit_ingest.py`
- `app/services/ticker_extractor.py`
- `app/services/ticker_validator.py`
- `app/services/sentiment.py`
- `app/services/aggregations.py`
- `app/services/finance_provider.py`
- `app/services/fundamental_scoring.py`
- `app/services/reddit_scoring.py`
- `app/services/ranking.py`
- `app/web/routes.py`
- `app/web/templates/index.html`
- `app/web/templates/ticker.html`
- `app/web/templates/watchlist.html`
- `app/web/templates/settings.html`
- `app/web/templates/admin_status.html`
- `app/web/static/css/styles.css`
- `alembic/versions/0001_create_tables.py`
- `README.md`
