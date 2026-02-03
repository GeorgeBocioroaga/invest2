# Invest2 (MVP)

Aplicatie FastAPI pentru agregare din Reddit (endpoint-uri JSON publice), detectie tickere si sentiment VADER, cu UI Jinja2 + HTMX + Alpine.js. **Nu este sfat financiar.**

## Scop
- Targetul este rularea in cloud, in containere.
- Local folosesti doar pentru verificare build si dezvoltare.

## Cerinte
- Python 3.11+
- SQLite implicit; usor de mutat la Postgres via `DATABASE_URL`
- Pentru Postgres, instaleaza si `psycopg[binary]`

## Setup local (doar pentru verificare)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Comenzi rapide (Makefile):
- `make test`
- `make docker-build`
- `make docker-run`
- `make db-upgrade`

- UI: http://localhost:8000/
- Health: http://localhost:8000/health
- Metrics: http://localhost:8000/metrics

## Docker (build + run local)
```powershell
docker build -t invest2 .
docker run --env-file .env -p 8000:8000 invest2
```

## Cloud-first deployment
1) Build image: `docker build -t invest2 .`
2) Push in registry (ECR/GCR/ACR/etc.)
3) Run container cu env vars (ex: `DATABASE_URL`, `SCHEDULER_ENABLED`, `REDDIT_MODE`)

Recomandare: ruleaza **o singura replica** cu `SCHEDULER_ENABLED=true`. In scale-out, celelalte replici trebuie sa aiba `SCHEDULER_ENABLED=false` pentru a evita dublarea joburilor.

## Limitari
- Reddit: doar endpoint-uri JSON publice; fallback RSS optional; fara OAuth, fara scraping HTML.
- Rate limits: se aplica backoff si retry; subreddits pot fi indisponibile (403/429).
- Comment-urile nu sunt garantate in MVP (necesita /comments/{id}.json).
- Datele pot lipsi (N/A) si sunt best-effort.
- Nu se stocheaza date personale inutile (selftext poate fi dezactivat cu `STORE_SELFTEXT=false`).

## Next steps
- Cache pentru API (Redis)
- Queue worker pentru ingest/process/ranking
- Alerta/notify pentru schimbari de trend

## Disclaimer
- **Nu este sfat financiar.**
- Respecta ToS si rate limits pentru sursele publice.
