# Invest2 — Harta completă a proiectului

> Document de referință pentru oricine vrea să înțeleagă sau să îmbunătățească aplicația.
> Actualizat: 2026-06-10

---

## 1. Ce face aplicația

**Invest2** este un radar de acțiuni NYSE/NASDAQ bazat pe semnal social + analiză fundamentală forward-looking.

Flux de date:
1. **Ingestie** — scrape Reddit public JSON (fără API key) din 8 subreddits de investiții
2. **Procesare** — extrage ticker-e din textul postărilor și comentariilor, validează cu yfinance
3. **Scoring** — combină semnal Reddit (trend + sentiment) cu Future Score (date analyst forward-looking)
4. **Ranking** — ordonează acțiunile după scor total, afișează în dashboard web
5. **Backtesting** — măsoară retrospectiv dacă scorurile au prezis mișcarea prețului

**Premisa fundamentală**: "Când cumperi o acțiune pe NYSE, cumperi rezultatele VIITOARE, nu cele trecute."
Scoringul este deliberat forward-looking: analyst targets, EPS growth estimates, revenue growth.

---

## 2. Stack tehnic

| Componentă | Tehnologie |
|---|---|
| Web framework | FastAPI + Uvicorn + Starlette 1.2 |
| Baza de date | SQLite (WAL mode) via SQLAlchemy 2 + Alembic |
| Scheduler | APScheduler (BackgroundScheduler, ThreadPoolExecutor, 4 workers) |
| Date financiare | yfinance (fără API key) |
| NLP / Sentiment | VADER (nltk) |
| AI Summarizer | Google Gemini (`gemini-2.5-flash`) via `google-generativeai` SDK |
| Frontend | Jinja2 templates + Vanilla JS + Canvas charts |
| Observabilitate | Prometheus metrics (`/metrics`), structured logging |
| Runtime | Python 3.13, global install (fără venv) |

---

## 3. Structura fișierelor

```
invest2/
├── app/
│   ├── main.py                      # FastAPI app + lifespan + admin endpoints
│   ├── core/
│   │   ├── config.py                # Settings (pydantic-settings, .env)
│   │   ├── logging.py               # Structlog setup
│   │   └── metrics.py               # Prometheus counters
│   ├── db/
│   │   ├── base.py                  # SQLAlchemy DeclarativeBase
│   │   ├── models.py                # Toate modelele ORM
│   │   └── session.py               # SessionLocal, WAL mode, get_db
│   ├── services/
│   │   ├── reddit_public_json_client.py  # HTTP client Reddit public JSON
│   │   ├── reddit_ingest.py         # Ingestie toate subredditurile
│   │   ├── reddit_rss_fallback.py   # Fallback RSS când JSON e blocat
│   │   ├── ticker_extractor.py      # Regex extractor tickers din text
│   │   ├── ticker_validator.py      # Validare yfinance + LRU cache
│   │   ├── sentiment.py             # VADER analyze_sentiment()
│   │   ├── aggregations.py          # process_posts() + compute_daily_aggs()
│   │   ├── finance_provider.py      # get_ratios_and_financials() + yfinance
│   │   ├── future_scoring.py        # compute_future_score() — scor 0-100 forward
│   │   ├── reddit_scoring.py        # get_reddit_scores() — trend + sentiment
│   │   ├── ranking.py               # compute_total_score() + rank_all()
│   │   ├── backtest.py              # capture_signals() + update_outcomes() + compute_performance()
│   │   └── gemini_summarizer.py     # summarize_post_comments() via Gemini AI
│   ├── tasks/
│   │   └── scheduler.py             # APScheduler jobs cu locking
│   └── web/
│       ├── routes.py                # Toate rutele web
│       ├── static/css/styles.css    # Stiluri
│       └── templates/
│           ├── base.html            # Layout de bază (nav, footer)
│           ├── index.html           # Dashboard principal
│           ├── ticker.html          # Pagina detaliu acțiune
│           ├── performance.html     # Backtesting performance
│           ├── watchlist.html       # Lista de urmărire
│           ├── calendar.html        # Calendar earnings
│           ├── settings.html        # Configurare
│           ├── admin_status.html    # Status joburi
│           └── disclaimer.html
├── alembic/
│   └── versions/
│       ├── 0001_create_tables.py
│       ├── 0002_add_fundamentals_fields.py
│       ├── 0003_add_future_fields.py
│       ├── 0004_add_signal_outcomes.py
│       └── 0005_add_signal_quality_fields.py
├── data/
│   └── app.db                       # SQLite database
├── .env                             # API keys + configurare (nu e în git)
├── DESPRE_APLICATIE.md              # Documentație în română
└── project_map.md                   # Acest fișier
```

---

## 4. Modele de date (SQLite)

### `social_posts`
Postări Reddit ingerate. Câmpuri cheie: `source_id` (PK, ex: `t3_1tr970d`), `subreddit`, `title`, `body` (stocat dacă `STORE_SELFTEXT=true`), `score` (upvotes), `num_comments`, `created_utc`.

### `social_comments`
Comentarii Reddit. `post_source_id` → FK `social_posts`.

### `tickers`
Acțiuni validate. `symbol` (PK), `company_name`, `exchange`, `market_cap`, `current_price`, `sector`, `is_valid`.

### `ticker_mentions`
Join între postare/comentariu și ticker. `sentiment_compound` (VADER), `quality_score` (0-1 bazat pe upvotes/comentarii postare), `source_type` (post/comment).

### `ticker_daily_aggs`
Agregat zilnic per ticker: `mentions_count`, `unique_posts_count`, `unique_authors_count`, `avg_sentiment`, `wt_sentiment` (sentiment ponderat calitate), `avg_quality`, `trend_24h` (raport față de medie 7d), `trend_7d` (pantă liniară).

### `fundamentals_snapshots`
Snapshot yfinance per ticker per zi. Include: `pe` (trailingPE), `forward_pe`, `peg`, `earnings_growth`, `revenue_growth_yoy`, `recommendation_mean`, `analyst_count`, `target_mean_price`, `current_price`, `week_52_high/low`, marjele profitabilității, `sector`, `industry`.
Cache 24h: dacă snapshot-ul e din ziua curentă și câmpurile forward-looking sunt populate, nu se mai apelează yfinance.

### `score_snapshots`
Un rând per (ticker, moment ranking). Stochează `reddit_trend_score`, `reddit_sentiment_score`, `fundamental_score` (= Future Score), `penalties`, `total_score`, `explanation_json` (breakdown complet cu toți factorii).

### `signal_outcomes`
Backtesting: leagă un scor de randamentul prețului la +7/+30 zile. `entry_price`, `return_7d_pct`, `return_30d_pct`, `bench_return_7d_pct` (SPY), `excess_7d_pct`. Status: `pending` → `partial` → `complete`.

### `watchlist_items`
Acțiuni urmărite manual de user.

### `earnings_events`
Calendar earnings din yfinance pentru acțiunile din watchlist.

### `settings_kv`
Key-value store pentru configurare runtime (weights, praguri, locks job).

### `subreddit_configs`
Subreddits configurate cu `enabled` și `weight`.

---

## 5. Pipeline de date (flux complet)

```
Reddit public JSON / RSS
        │
        ▼
[reddit_ingest.py] ingest_all_subreddits()
  → salvează SocialPost + SocialComment în DB
        │
        ▼
[aggregations.py] process_posts()
  → extrage tickers din text (ticker_extractor)
  → validează fiecare ticker (ticker_validator + yfinance + LRU cache)
  → calculează VADER sentiment per mențiune
  → salvează TickerMention
        │
        ▼
[aggregations.py] compute_daily_aggs()
  → agregă TickerMention pe (symbol, zi)
  → calculează trend_24h și trend_7d (pantă)
        │
        ▼
[finance_provider.py] get_ratios_and_financials()
  → fetch yfinance info (cache 24h în fundamentals_snapshots)
  → returnează dict cu toți indicatorii
        │
        ▼
[future_scoring.py] compute_future_score()
  → 5 componente forward-looking → scor 0-100
        │
[reddit_scoring.py] get_reddit_scores()
  → log-scale trend, quality/diversity factors → scor 0-100
        │
        ▼
[ranking.py] compute_total_score()
  → combină weighted sum + penalități
  → salvează ScoreSnapshot cu explanation_json complet
        │
        ▼
[backtest.py] capture_signals() + update_outcomes()
  → leagă scorurile de randamente reale (maturare asincronă)
```

---

## 6. Algoritmul de scoring

### 6.1 Future Score (0-100) — `future_scoring.py`

Calculat din date analyst forward-looking. Dacă un câmp lipsește, componenta e sărită și weight-urile se renormalizează.

| Componentă | Weight | Sursă | Scala |
|---|---|---|---|
| Analyst upside | 35% | `target_mean_price / current_price - 1` | -20%→0, +40%→100 |
| EPS growth | 25% | `earningsGrowth` (decimal) | -30%→0, +50%→100 |
| Revenue growth | 15% | `revenueGrowth` (decimal) | -15%→0, +35%→100 |
| Analyst consensus | 15% | `recommendationMean` (1=Strong Buy, 5=Sell) | inversat liniar |
| PEG ratio | 10% | `pegRatio` | <0.5→100, 1.0→70, 2.0→40, 3+→10 |

### 6.2 Reddit Score — `reddit_scoring.py`

**Trend score** (0-100):
- Bază: `log1p(total_mentions_7d) / log1p(100) * 100`
- Multiplicator: `trend_24h` (raport față de medie săptămânală), clampat [0.5, 2.0]
- Quality factor: `0.6 + 0.4 * avg_quality` (autoritatea postărilor)
- Diversity factor: `0.5 + 0.5 * (unique_authors / total_mentions)` (anti-pump)
- Final: `trend * quality_factor * diversity_factor`

**Sentiment score** (0-100):
- VADER compound [-1, +1] → `(compound + 1) * 50`
- Folosește `wt_sentiment` (ponderat cu calitate) dacă disponibil, altfel `avg_sentiment`
- Default 50.0 (neutral) dacă nu există date

### 6.3 Scor total — `ranking.py`

```
base_score = w_trend * trend_score + w_sentiment * sentiment_score + w_future * future_score

penalități:
  low_mentions: penalty * (1 - count/threshold)  # liniar, nu binar
  microcap: penalty_fixă dacă market_cap < threshold

total_score = max(0, base_score - Σpenalități)
```

Weights default (din `.env`): trend=0.20, sentiment=0.10, future=0.70

---

## 7. Joburi automate (APScheduler)

| Job | Interval | Funcție | TTL lock |
|---|---|---|---|
| `ingest_job` | 30 min | `ingest_all_subreddits` | 5 min |
| `process_job` | 30 min | `process_posts` + `compute_daily_aggs` | 5 min |
| `fundamentals_job` | 24h | `get_ratios_and_financials` pentru toți tickerii | 15 min |
| `ranking_job` | 60 min | `rank_all` | 5 min |
| `earnings_job` | 24h | `get_earnings_calendar` pentru watchlist | 15 min |
| `backtest_job` | 24h | `run_backtest_cycle` | 30 min |

Locking: fiecare job stochează un `job_lock:{name}` în `settings_kv` cu TTL — previne rulări paralele.

---

## 8. Endpoint-uri web

### Pagini principale
| URL | Descriere |
|---|---|
| `GET /` | Dashboard: tabel acțiuni + filtre perioadă (1d/7d/14d/30d) |
| `GET /ticker/{symbol}` | Detaliu acțiune: Hero bar, KPI grid, charts, Future Score, posturi Reddit |
| `GET /performance?horizon=7\|30` | Backtesting: corelații Spearman, randamente per quartile |
| `GET /watchlist` | Lista de urmărire |
| `GET /calendar` | Calendar earnings pentru watchlist |
| `GET /settings` | Configurare subreddits, weights, min market cap |
| `GET /admin/status` | Status joburi scheduler |

### API / Admin
| URL | Descriere |
|---|---|
| `POST /admin/ingest/now` | Declanșează ingestie Reddit manual |
| `POST /admin/process/now` | Procesează postări + recompute daily aggs |
| `POST /admin/rank/now` | Recalculează scorurile |
| `POST /admin/backtest/now` | Rulează ciclu backtesting |
| `POST /api/post/{source_id}/summarize` | Gemini AI: rezumă comentariile unui post |
| `POST /watchlist/toggle` | Toggle acțiune în watchlist (HTMX partial) |
| `GET /export.csv` | Export scor board CSV |
| `GET /health` | Health check DB |
| `GET /metrics` | Prometheus metrics |

---

## 9. Gemini AI Summarizer — `gemini_summarizer.py`

Apelat din UI cu butonul "✦ Rezumeaza comentarii" pe fiecare post Reddit.

**Flux**:
1. Strip prefix `t3_` din source_id (ex: `t3_1tr970d` → `1tr970d`)
2. Încearcă 3 URL-uri pentru comentariile Reddit (old.reddit.com, www.reddit.com/comments/, www.reddit.com/r/{sub}/comments/)
3. Dacă toate eșuează (403/timeout) → fallback la body-ul postării
4. Dacă body < 50 caractere → fallback la analiza titlului
5. Trimite prompt scurt la `gemini-2.5-flash` (max 200 tokens output, temperature 0.2)
6. Răspuns: max 4 bullet points, max 15 cuvinte fiecare, în română

**Configurare**: `GEMINI_API_KEY` în `.env`. Model: `gemini-2.5-flash`.

---

## 10. Ticker extraction și validare

### Extractor (`ticker_extractor.py`)
- Regex: cuvinte cu majuscule 1-5 litere precedate de `$` sau standalone în context financiar
- Listă excluderi extinsă: US, USA, YOLO, CEO, CFO, AI, DD, ETF, IPO, ATH, USD, SEC, FED, + ~70 false positives manuale

### Validator (`ticker_validator.py`)
- `verify_ticker(db, symbol)` cu `@lru_cache(maxsize=2048)` pe `_fetch_meta()`
- Criterii validare: `quoteType` valid, preț ≥ $0.50, market cap ≥ $50M, exchange în `MAJOR_EXCHANGES`
- Salvează/actualizează `Ticker` în DB cu company_name, exchange, market_cap, current_price, sector
- `IntegrityError` prins cu `db.rollback()` (protecție concurență)

---

## 11. Backtesting — `backtest.py`

**3 funcții principale:**

`capture_signals(db)` — rulat zilnic:
- Iterează toate ScoreSnapshot-urile din istoricul complet
- Creează câte un `SignalOutcome(pending)` per (simbol, zi) — dedup cu `existing` set
- Entry price: prețul curent pentru azi, sau None pentru cohortele istorice (completat ulterior)

`update_outcomes(db)`:
- Găsește outcomes `pending`/`partial` a căror fereastră (+7/+30 zile) a trecut
- Aduce istoricul de preț via yfinance (o singură cerere per simbol, nu per outcome)
- Calculează `return_Nd_pct = (future_close - entry_price) / entry_price * 100`
- Benchmark SPY pentru aceeași fereastră → `excess_Nd_pct`
- Marchează `complete` când ambele orizonturi sunt calculate

`compute_performance(db, horizon=30)`:
- Corelație Spearman (implementat pur Python) scor → randament
- Corelații separate: total_score, trend, sentiment, fundamental
- 4 bucket-uri pe scor (Q1-Q4) → randament mediu + hit rate per bucket
- Excesul față de SPY benchmark

---

## 12. Configurare (`.env`)

```env
DATABASE_URL=sqlite:///./data/app.db
SUBREDDITS=wallstreetbets,stocks,investing,valueinvesting,ValueInvesting,DueDiligence,StockMarket,dividends
REDDIT_LIMIT=100
REDDIT_MAX_PAGES=3
STORE_SELFTEXT=true
GEMINI_API_KEY=<cheia ta Gemini>

SCORE_WEIGHT_TREND=0.20
SCORE_WEIGHT_SENTIMENT=0.10
SCORE_WEIGHT_FUNDAMENTAL=0.70

LOW_MENTIONS_THRESHOLD=5
PENALTY_LOW_MENTIONS=10.0
MICROCAP_THRESHOLD=2000000000
PENALTY_MICROCAP=10.0
```

---

## 13. UI — Pagini și funcționalități

### Dashboard (`index.html`)
- Tabel sortabil (click pe header) cu: Symbol, Companie, Scor Total, Trend, Sentiment, Future Score, Mentions, Preț, Δ1d%, Sector, Market Cap, Upside%, Analist
- Filtre: perioadă (1d/7d/14d/30d), min mențiuni, sursă
- Tabel detaliu Future Score în partea de jos (breakdown pe componente cu mini-baruri)
- Butoane: ★ Watchlist toggle, CSV export

### Ticker Detail (`ticker.html`)
- Hero bar: symbol, companie, preț, Δ%, sector, market cap
- Bară orizontală scor total (colorată 0-100)
- Grid 2 coloane: stânga KPI-uri (12 metrici), dreapta Future Score cu bare vizuale per componentă
- Chart preț 30 zile (Canvas)
- Charts Reddit: mențiuni 30d + sentiment 30d
- Posturi Reddit cu buton "✦ Rezumeaza comentarii" → Gemini AI → box expandabil

### Performance (`performance.html`)
- Corelații Spearman per componentă scor
- Randament mediu per quartile (Q1=scoruri mici → Q4=scoruri mari)
- Hit rate (% predicții pozitive corecte)
- Exces față de SPY

---

## 14. Probleme cunoscute și limitări

| Problemă | Cauză | Status |
|---|---|---|
| yfinance rate limit | Prea multe cereri rapid | Cache 24h rezolvă parțial |
| Reddit public JSON 403 | Reddit blochează crawler-ele | Fallback RSS activ |
| False positives tickers | Cuvinte comune valide în yfinance | Exclusion list + filtre stricte |
| Future Score = 0 | yfinance nu returnează date analyst pentru small caps | Apare pentru ~40% din acțiuni |
| Backtesting date insuficiente | Aplicație relativ nouă | Se acumulează progresiv |
| Teste picate | `test_scoring.py` face monkeypatch pe `compute_fundamental_score` redenumit | Datorie tehnică |

---

## 15. Cum se rulează

```powershell
cd C:\Users\George\Python\invest2
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```
URL: http://127.0.0.1:8000

**Comenzi manuale:**
```powershell
# Ingestie Reddit
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/admin/ingest/now" -TimeoutSec 120
# Procesare (poate dura 3-5 min)
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/admin/process/now" -TimeoutSec 600
# Ranking
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/admin/rank/now" -TimeoutSec 60
```

---

## 16. Prompt pentru Fable 5 — analiză și îmbunătățiri

Copiază textul de mai jos și trimite-l direct la Fable 5:

---

```
Ești un arhitect software cu experiență în fintech și aplicații de analiză date.
Îți prezint o aplicație Python de investment intelligence numită "invest2".

## Ce face aplicația

Invest2 scanează Reddit (public JSON, fără API key) din 8 subreddits de investiții
(wallstreetbets, stocks, investing, etc.), extrage ticker-e de acțiuni NYSE/NASDAQ
din postări și comentarii, calculează un scor combinat (semnal social + fundamentale
forward-looking), și prezintă un ranking al acțiunilor cu cel mai mare potențial.

Premisa: "când cumperi o acțiune cumperi rezultatele VIITOARE, nu cele trecute" —
scoring-ul e deliberat forward-looking.

## Stack

- FastAPI + SQLite (WAL mode, SQLAlchemy 2) + APScheduler
- yfinance pentru date fundamentale (fără costuri API)
- VADER pentru sentiment analysis
- Google Gemini API (gemini-2.5-flash) pentru rezumat comentarii Reddit
- Jinja2 templates + Vanilla JS + Canvas charts
- Backtesting intern: SignalOutcome model + corelație Spearman pur Python

## Algoritmul de scoring

**Future Score (0-100)** — 70% din scor total:
- Analyst upside 35%: (target_price/current_price - 1) scalat [-20%, +40%]
- EPS growth 25%: earningsGrowth scalat [-30%, +50%]
- Revenue growth 15%: revenueGrowth scalat [-15%, +35%]
- Analyst consensus 15%: recommendationMean (1=Strong Buy, 5=Sell) inversat liniar
- PEG ratio 10%: <0.5→100, 1.0→70, 2.0→40, 3+→10
- Dacă un câmp lipsește, componenta e sărită și weights se renormalizează

**Reddit Score (30%)**:
- Trend: log1p(mentions_7d) × quality_factor (autoritate post) × diversity_factor (autori unici/total)
- Sentiment: VADER compound ponderat cu calitatea postărilor
- Penalitate low_mentions (liniară) și microcap (<$2B)

## Pipeline complet

1. APScheduler la fiecare 30 min: scrape Reddit public JSON → salvează SocialPost + SocialComment
2. La fiecare 30 min: extrage tickers din text → validează cu yfinance (cache LRU) → sentiment VADER → TickerMention
3. Compute daily aggregations: trend_24h (vs medie 7d), trend_7d (pantă liniară), diversity
4. La fiecare 60 min: ranking → ScoreSnapshot cu explanation_json complet
5. La fiecare 24h: fetch fundamentals yfinance (cache 24h) + backtesting cycle

## Probleme actuale care necesită rezolvare

1. **Future Score = 0 pentru ~40% din acțiuni**: yfinance nu returnează date analyst
   pentru small caps și companii mai puțin acoperite. Scorul devine 0 pentru că
   toate componentele lipsesc și funcția returnează 0 în loc de ceva mai informativ.

2. **Sentiment prea simplu**: VADER analizează textul brut, nu contextualizat.
   "NVDA going to crash" și "NVDA going to crash competitors" dau sentimente diferite
   dar VADER nu înțelege ironia sau sarcasmul financiar (WSB-style).

3. **Pump detection rudimentar**: diversity_factor penalizează concentrarea dar nu
   detectează coordonarea (același text din conturi diferite, surge brusc în ore).

4. **Backtesting survivorship bias**: analizăm doar tickerii care au supraviețuit
   în sistem, nu și cei care au dispărut (delisted, etc.).

5. **Nu există alertă/notificare**: nicio modalitate de a fi anunțat când o acțiune
   din watchlist depășește un prag de scor sau are o schimbare bruscă.

6. **Evoluție scor în timp**: dashboard-ul arată doar scorul curent, nu trendul
   scorului pe ultimele 7-30 de zile pentru o acțiune.

## Întrebări concrete pentru tine

1. Care sunt cele mai impactante 5 îmbunătățiri pe care le-ai prioritiza, și de ce?

2. Algoritmul Future Score — weights-urile (35/25/15/15/10) sunt rezonabile sau ai
   sugera calibrare diferită? Ce date ai adăuga dacă ai putea folosi un API plătit?

3. Cum ai îmbunătăți detecția pump-and-dump coordonat dincolo de diversity_factor?
   Ce pattern-uri ai căuta în datele pe care le avem deja?

4. Pentru acțiunile unde yfinance nu returnează date analyst, ce proxy indicators
   ai folosi pentru a estima potențialul forward-looking fără API extern?

5. Arhitectural, ce ar trebui schimbat dacă vrem să scalăm de la ~300 tickers la
   ~5000? Unde sunt bottleneck-urile principale?

6. Ce features de UI/UX ar adăuga cel mai mult valoare pentru un investitor individual
   care folosește asta ca tool de research, nu de trading automat?

7. Există riscuri de look-ahead bias sau alte probleme metodologice în backtesting-ul
   actual (capture_signals → update_outcomes → compute_performance)?

8. Cum ai integra un LLM mai profund în pipeline (nu doar pentru rezumat comentarii)
   pentru a extrage semnal mai calitativ din postările Reddit?

Răspunde cu propuneri concrete și priorități clare. Separă ce e simplu de implementat
(câteva ore) de ce e complex (zile/săptămâni). Fii critic — dacă ceva din designul
actual e greșit conceptual, spune-o direct.
```
