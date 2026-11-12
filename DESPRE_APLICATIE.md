# Invest2 — Documentație completă

> Aplicație personală de investment intelligence — Reddit signal + fundamentale forward-looking
> Ultima actualizare: 2026-06-10

---

## Ce face aplicația

Invest2 scanează subreddits de investiții de pe Reddit, extrage acțiunile discutate,
le analizează cu date analyst forward-looking (prețuri țintă, EPS growth, consensus),
și produce un ranking orientat spre viitor.

**Premisa**: "Când cumperi o acțiune pe NYSE, cumperi rezultatele ei VIITOARE, nu trecutul."
Scoring-ul reflectă această filozofie — fundamentele backward-looking (PE trailing, ROE)
nu intră în scor; contează upside-ul estimat de analiști și creșterea așteptată.

---

## Stack tehnic

- **Backend**: FastAPI + Uvicorn + Starlette 1.2
- **Baza de date**: SQLite (WAL mode), SQLAlchemy 2, Alembic (5 migrări)
- **Scheduler**: APScheduler — 6 joburi automate cu locking anti-dublare
- **Date financiare**: yfinance (gratuit, fără API key)
- **NLP**: VADER sentiment analysis
- **AI**: Google Gemini `gemini-2.5-flash` pentru rezumat comentarii Reddit
- **Frontend**: Jinja2 templates + Vanilla JS + Canvas charts
- **Observabilitate**: `/health`, `/metrics` (Prometheus), logging structurat JSON
- **Runtime**: Python 3.13, Windows local, port 8000

---

## Algoritmul de scoring

### Future Score (0–100) — 70% din scor total

| Componentă | Pondere | Sursă | Interpretare |
|---|---|---|---|
| Upside analist | 35% | target_price / current_price − 1 | −20%→0, +40%→100 |
| Creștere EPS | 25% | earningsGrowth (decimal) | −30%→0, +50%→100 |
| Creștere venituri | 15% | revenueGrowth (decimal) | −15%→0, +35%→100 |
| Consens analiști | 15% | recommendationMean (1=Strong Buy, 5=Sell) | inversat liniar |
| PEG Ratio | 10% | pegRatio | <0.5→100, 1.0→70, 2.0→40, 3+→10 |

Dacă un câmp lipsește din yfinance, componenta e sărită și weights-urile celorlalte
se renormalizează automat. Dacă lipsesc toate → Future Score = 0.

### Reddit Score (30% din total)

**Trend score** (0–100):
- Bază logaritmică: `log1p(mentions_7d) / log1p(100) × 100`
- Ajustat cu `trend_24h` (cât de mult a crescut față de media săptămânii) × [0.5, 2.0]
- `quality_factor = 0.6 + 0.4 × avg_quality` (autoritatea postărilor — upvotes + comentarii)
- `diversity_factor = 0.5 + 0.5 × (unique_authors / total_mentions)` (anti-pump)

**Sentiment score** (0–100):
- VADER compound [−1, +1] → `(compound + 1) × 50`
- Ponderat cu calitatea postărilor (`wt_sentiment`)
- Default 50.0 (neutral) dacă nu există date

**Penalități**:
- `low_mentions`: `penalty × (1 − count/threshold)` — liniar, nu binar
- `microcap`: penalizare fixă dacă market cap < $2B

---

## Pipeline de date (flux complet)

```
1. [La 30 min] Reddit public JSON / RSS fallback
   → SocialPost + SocialComment salvate în DB

2. [La 30 min] process_posts()
   → Extrage tickers din text (regex + exclusion list)
   → Validează cu yfinance: preț ≥ $0.50, market cap ≥ $50M, exchange major
   → VADER sentiment per mențiune
   → TickerMention salvat în DB

3. [La 30 min] compute_daily_aggs()
   → Agregă pe (symbol, zi): trend_24h, trend_7d (pantă), diversity, sentiment ponderat

4. [La 24h] get_ratios_and_financials()
   → yfinance fetch: 25+ câmpuri (cache 24h în fundamentals_snapshots)

5. [La 60 min] rank_all()
   → compute_future_score() + get_reddit_scores()
   → ScoreSnapshot cu explanation_json complet

6. [La 24h] run_backtest_cycle()
   → capture_signals(): 1 SignalOutcome per (simbol, zi)
   → update_outcomes(): completează randamentele la +7/+30 zile când fereastra se maturizează
```

---

## Structura proiectului

```
invest2/
├── app/
│   ├── main.py                        # FastAPI app + lifespan + endpoints admin
│   ├── core/
│   │   ├── config.py                  # Settings din .env (pydantic-settings)
│   │   ├── logging.py                 # Logging structurat
│   │   └── metrics.py                 # Prometheus counters
│   ├── db/
│   │   ├── models.py                  # Toate modelele ORM (11 tabele)
│   │   ├── session.py                 # Engine, WAL mode, SessionLocal, get_db
│   │   └── base.py                    # DeclarativeBase
│   ├── services/
│   │   ├── reddit_public_json_client.py   # HTTP scraper Reddit public JSON
│   │   ├── reddit_rss_fallback.py         # Fallback RSS când JSON e blocat
│   │   ├── reddit_ingest.py               # Orchestrare ingestie subreddits
│   │   ├── reddit_scoring.py              # trend_score + sentiment_score
│   │   ├── ticker_extractor.py            # Regex + exclusion list
│   │   ├── ticker_validator.py            # Validare yfinance + LRU cache
│   │   ├── sentiment.py                   # VADER analyze_sentiment()
│   │   ├── aggregations.py                # process_posts() + compute_daily_aggs()
│   │   ├── finance_provider.py            # yfinance — toate fundamentalele
│   │   ├── future_scoring.py              # compute_future_score() — 5 componente
│   │   ├── ranking.py                     # compute_total_score() + rank_all()
│   │   ├── backtest.py                    # capture/update/compute_performance
│   │   └── gemini_summarizer.py           # Rezumat comentarii Reddit via Gemini AI
│   ├── tasks/
│   │   └── scheduler.py                   # APScheduler — 6 joburi cu locking
│   └── web/
│       ├── routes.py                      # Toate rutele web (15 endpoint-uri)
│       ├── static/css/styles.css
│       └── templates/
│           ├── base.html                  # Layout + navigare
│           ├── index.html                 # Dashboard + tabel sortabil
│           ├── ticker.html                # Detaliu acțiune (redesignat complet)
│           ├── performance.html           # Backtesting analytics
│           ├── watchlist.html
│           ├── calendar.html              # Calendar earnings
│           ├── settings.html
│           ├── admin_status.html
│           └── disclaimer.html
├── alembic/versions/
│   ├── 0001_create_tables.py
│   ├── 0002_add_fundamentals_fields.py
│   ├── 0003_add_future_fields.py
│   ├── 0004_add_signal_outcomes.py        # Backtesting
│   └── 0005_add_signal_quality_fields.py
├── data/app.db                            # SQLite database
├── .env                                   # Configurare locală (nu se commitează)
├── DESPRE_APLICATIE.md                    # Acest fișier
└── project_map.md                         # Hartă tehnică completă + prompt Fable 5
```

---

## Baza de date (tabele principale)

| Tabel | Conținut |
|---|---|
| `social_posts` | Postări Reddit ingerate |
| `social_comments` | Comentarii Reddit |
| `tickers` | Acțiuni validate (symbol, company_name, sector, market_cap, current_price) |
| `ticker_mentions` | Join post↔ticker cu sentiment și quality score |
| `ticker_daily_aggs` | Agregat zilnic: mentions, trend, sentiment, diversity |
| `fundamentals_snapshots` | 25+ câmpuri yfinance per ticker per zi (cache 24h) |
| `score_snapshots` | Scoring complet cu explanation_json la fiecare ranking |
| `signal_outcomes` | Backtesting: scor → randament la +7/+30 zile vs SPY |
| `watchlist_items` | Acțiuni urmărite manual |
| `earnings_events` | Calendar earnings din yfinance |
| `settings_kv` | Configurare runtime + locks joburi |

---

## Joburi automate

| Job | Interval | Ce face |
|---|---|---|
| ingest | 30 min | Scrape Reddit → SocialPost + SocialComment |
| process | 30 min | Extrage tickers, sentiment, daily aggs |
| fundamentals | 24h | Refresh yfinance pentru toți tickerii |
| ranking | 60 min | Calculează Future Score + scor total |
| earnings | 24h | Calendar earnings pentru watchlist |
| backtest | 24h | Capturează semnale + actualizează randamente |

Fiecare job are un lock cu TTL în `settings_kv` pentru a preveni rulările paralele.

---

## Funcționalități UI

### Dashboard (`/`)
- Tabel sortabil (click pe orice header): Symbol, Companie, Scor Total, Trend, Sentiment, Future, Mentions, Preț, Δ1d%, Sector, Market Cap, Upside%, Analist
- Filtre: perioadă 1d/7d/14d/30d, mențiuni minime, sursă Reddit
- Tabel Future Score la baza paginii: breakdown pe componente cu mini-baruri colorate
- Export CSV

### Detaliu Acțiune (`/ticker/{SYMBOL}`)
- **Hero bar**: symbol, companie, preț curent, Δ%, sector, market cap, 52W range
- **Bară scor total**: 0–100 colorată (roșu→verde)
- **Grid 2 coloane**:
  - Stânga: 12 KPI-uri fundamentale (PE, Forward PE, PEG, marje, ROE, etc.)
  - Dreapta: Future Score cu bare vizuale per componentă
- **Charts**: preț 30 zile + mențiuni 30 zile + sentiment 30 zile
- **Posturi Reddit**: cu buton "✦ Rezumeaza comentarii" → Gemini AI → box expandabil

### Performance Backtesting (`/performance`)
- Corelație Spearman scor → randament (global + per componentă)
- Randament mediu per quartile de scor (Q1–Q4)
- Hit rate și exces față de SPY benchmark

### Calendar Earnings (`/calendar`)
- Calendar lunar pentru acțiunile din watchlist
- EPS estimate vs reported, revenue estimate vs reported

---

## Gemini AI — Rezumat comentarii

Butonul "✦ Rezumeaza comentarii" pe fiecare postare Reddit:

1. Preia comentariile via Reddit public JSON (3 URL-uri, browser User-Agent)
2. Fallback: selftext-ul postării dacă comentariile sunt blocate (403)
3. Fallback final: analiza titlului
4. Trimite la `gemini-2.5-flash` — max 200 tokens, temperature 0.2
5. Răspuns în română: max 4 bullet points, max 15 cuvinte fiecare
6. Se afișează sub postare cu bolduri și formatare

**Configurare**: `GEMINI_API_KEY=<cheia_ta>` în `.env`
Cheie gratuită de la: https://aistudio.google.com/apikey

---

## Cum pornești aplicația

```powershell
cd C:\Users\George\Python\invest2
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Deschide: **http://127.0.0.1:8000**

### Comenzi manuale

```powershell
# Ingestie Reddit
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/admin/ingest/now" -TimeoutSec 120

# Procesare (extrage tickers + sentiment) — durează 3–5 minute
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/admin/process/now" -TimeoutSec 600

# Ranking (calculează Future Score pentru toate tickerele)
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/admin/rank/now" -TimeoutSec 120
```

Schedulerul rulează automat la pornire.

---

## Configurare `.env`

```env
# Baza de date
DATABASE_URL=sqlite:///./data/app.db

# Reddit
SUBREDDITS=wallstreetbets,stocks,investing,valueinvesting,ValueInvesting,DueDiligence,StockMarket,dividends
STORE_SELFTEXT=true
REDDIT_LIMIT=100
REDDIT_MAX_PAGES=3

# AI
GEMINI_API_KEY=<cheia_ta_de_la_aistudio.google.com>

# Scoring weights (sumă = 1.0)
SCORE_WEIGHT_TREND=0.20
SCORE_WEIGHT_SENTIMENT=0.10
SCORE_WEIGHT_FUNDAMENTAL=0.70

# Filtre calitate
LOW_MENTIONS_THRESHOLD=5
PENALTY_LOW_MENTIONS=10.0
MICROCAP_THRESHOLD=2000000000
PENALTY_MICROCAP=10.0
```

---

## Limitări cunoscute

| Problemă | Cauză | Workaround |
|---|---|---|
| Future Score = 0 pentru ~40% din acțiuni | yfinance nu returnează date analyst pentru small caps | Se vede clar în tabel — filtrare după upside% |
| Reddit public JSON blocat (403) | Reddit blochează crawler-ele periodic | Fallback RSS activ automat |
| Gemini quota (200 req/zi gratuit) | Plan gratuit Google AI Studio | Cheie nouă sau plan plătit |
| yfinance rate limit | Prea multe cereri rapid | Cache 24h în DB |
| False positives tickers | Unele cuvinte comune sunt și tickers valide | Exclusion list + filtre stricte |
| Sentiment simplist | VADER nu înțelege ironia/sarcasmul WSB-style | Limitare acceptată în MVP |

---

## Disclaimer

**Această aplicație nu oferă sfaturi financiare.**
Datele sunt preluate din surse publice (Reddit, yfinance) și pot fi incomplete sau incorecte.
Orice decizie de investiție este exclusiv responsabilitatea utilizatorului.
Scorurile sunt indicatori experimentali, nu recomandări de cumpărare sau vânzare.
