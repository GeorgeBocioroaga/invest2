# Evaluare Arhitecturală & Plan Master de Execuție (`Invest2`)

> **Arhitect:** Gemini 4 Carbon (High)  
> **Ultima actualizare:** 2026-12-24  
> **Baseline Git SHA (`main`):** *(vezi commit-ul de deschidere Ciclu 2 de deasupra lui `0271942`)*  
> **Ciclu Activ Curent:** **CICLUL 2 (`WP-08` — Multi-Factor Quant Scoring Engine v2 & Refactor `runtime_settings`)**  
> **Stare Ciclu Activ:** `READY_FOR_DEV`

---

## 1. Evaluarea Arhitecturală & Istoricul Ciclurilor Închise

### 1.1 Fundația existentă (Sprinturile 1–2 / `WP-01`..`WP-07` + Ciclul 1 / `WP-07B`)

Toate pachetele de mai jos sunt implementate, auditate adversarial de QA și integrate pe `main` (`769 passed in 49.5s, 0 warnings`, `99.9%` precizie tickere, `0` încălcări FK în `data/app.db`):

- **Persistență, Lock-uri & Migrații (`WP-01`, `WP-07B`):** SQLite `WAL` + `foreign_keys=ON` + `busy_timeout=30000`, lock-uri cross-proces `BEGIN IMMEDIATE` cu detecție PID mort pe Windows (`job_locks.py`), retenție scoruri orare (`retention.py`), și comanda sigură `python -m app.cli db-upgrade` (backup dedicat `app_before_upgrade_*.db` + `alembic upgrade head` testat de la `0006` → `0012`).
- **Securitate, Docker & Performanță Web (`WP-02`, `WP-07B`):** `.dockerignore` complet (context `3.83 MB`, 0 secrete/DB/fișiere străine), `docker-compose.yml` fără Postgres (`D5` închisă), `ProxyHeadersMiddleware` restrâns la `TRUSTED_PROXY_HOSTS` (`127.0.0.1,::1`), `GET /settings` 100% read-only (0 scrieri/commit-uri SQLite), SSRF verificat la fiecare redirect, `SameOriginMiddleware` anti-CSRF, frontend vendored local (zero CDN), `SecDiskCache` sigur pe Windows NTFS (lock separat `fetch` vs `file`, retry `PermissionError`, cleanup garantat `.tmp-*`).
- **Pipeline AI & Concurență (`WP-04`..`WP-07`, `WP-07B`):** `RunQueue` complet thread-safe sub `_guard` + `resume_run` atomic în `begin_immediate(db)` (`409` la conflict), `local_llm.answer_open_tool_calls()` conform protocolului OpenAI/Qwen/llama.cpp la expirarea bugetului mid-turn, payload canonic englez `v3` (`schema.py`), verificator v2 cu semn și tipuri (`verify.py`), raport local în 3 pase cu prefix KV-cache (`report_sectioned.py`), emitenți străini `6-K` / `ifrs-full` + text `[S2]` din `10-Q/10-K/20-F` (`sec_filings_text.py`), fallback `trailingPegRatio` în `finance_provider.py`.

---

### 1.2 Decizii de Arbitraj Arhitect la Închiderea Ciclului 1 (`0271942`)

| ID QA | Constatare QA (`Gemini 4 Neon High`) | Decizia Arhitectului |
|---|---|---|
| **`QA-1.1`** | `app/services/runtime_settings.py` are **466 linii** (pre-existent peste plafonul Q-10 de 400); `web_research.py` are **399 linii**. | **Rezolvat în Ciclul 2 (`Task 2.1`) pentru `runtime_settings.py`**: extragem secțiunea Gemini în `app/services/gemini_settings.py` (cu re-export în `runtime_settings.py`), astfel încât după adăugarea ponderilor Quant v2 ambele fișiere să fie `< 320` linii. Regula pentru `web_research.py` (399 linii): orice ciclu viitor care îl atinge va extrage întâi prompturile/schemele. |
| **`QA-1.2`** | Modificările Ciclului 1 erau necomise pe `sprint2-ai-integrity`, iar `main` era la `e14acf4`. | **Rezolvat de Arhitect:** comis pe `cycle-1-hardening` (`0271942`) și integrat prin fast-forward pe `main` (fără `OPUS_5_5_IMPLEMENTATION_PLAN.md`, `.env` sau `data/`). |
| **`QA-1.3` & `QA-1.4`** | Note minore `P3`: `Makefile` (`8000:8000`, `alembic` fără backup), `.env.example` (`TRUSTED_PROXY_HOSTS`), `RunQueue._binds` cleanup, `design-demos/` în `.dockerignore`. | **Planificate explicit în Ciclul 5 (`WP-14 — Doctor, Quality Gate & Igienă Repo`)**, pentru a păstra Ciclul 2 focalizat 100% pe motorul cantitativ `WP-08`. |

---

## 2. Roadmap-ul Master pe Cicluri (Arhitect → DEV → QA → Arhitect)

| Ciclu | Pachete incluse | Obiectiv principal | Stare |
|---|---|---|---|
| **Ciclul 1** | **`WP-07B` (Hardening Post-v6)** | `.dockerignore` + `D5`, thread-safety & `begin_immediate` în `runs.py`, protocol tool-calls în `web_research.py`, Windows-safe `SecDiskCache`, `GET /settings` read-only + `TRUSTED_PROXY_HOSTS`, fallback `trailingPegRatio`, 0 warnings, `cli db-upgrade`. | ✅ **ÎNCHIS (`0271942`)** |
| **Ciclul 2** | **`WP-08` (Quant Engine v2 + Split `runtime_settings`)** | Spargerea `runtime_settings.py` (< 400 linii), repararea `future_scoring.py` (Forward EPS Growth + dispersie/acoperire), modulele noi `revision_scoring.py`, `quality_scoring.py`, `insider_scoring.py`, Volatility-Adjusted & Sector-Relative Momentum, migrarea `0013_multifactor_v2.py`, integrare în `ranking.py`, `backtest.py`, `evaluation.py`, `/`, `/settings`, `/performance` și `/export.csv`. | 🟢 **`READY_FOR_DEV` (ACTIV)** |
| **Ciclul 3** | **`WP-09` (Thesis Desk & Alerts)** | Migrarea `0014_thesis_and_alerts.py` (`investment_theses`, `thesis_journal_entries`, `market_alerts`), motorul determinist `alerts.py` (SEC 8-K/6-K/10-Q/10-K, Form 4, predicate `watch`, earnings, preț țintă, revizii), pagina `/alerts` + badge în sidebar + `/watchlist` reproiectat ca Portfolio & Thesis Desk cu P&L de la data notei. | ⏳ `PLANNED` |
| **Ciclul 4** | **`WP-10` + `WP-11` (Compare & Lab)** | Pagina `/compare` (matrice 2–6 simboluri pe 7 blocuri + preseturi AI Value-Chain + sinteză comparativă AI verificată) și `valuation_lab.js` (simulator interactiv client-side Reverse/Forward DCF & Burry Capex/SBC Stress-Test cu paritate matematică față de Python). | ⏳ `PLANNED` |
| **Ciclul 5** | **`WP-12` + `WP-13` + `WP-14` (Search, Export & Ops)** | Migrarea `0015_fts5_search_index.py` + căutare globală `FTS5` sanitizată + Command Palette `Ctrl+K`, export dosar Markdown (`/analiza/{symbol}/export.md`) + selector versiuni istorice & diff arbitrar + `@media print`, comanda `python -m app.cli doctor` + `pyproject.toml` (`ruff`/`pytest`) + `scripts/verify.ps1` + notele `P3` (`QA-1.3`, `QA-1.4`) + sincronizare finală documentație. | ⏳ `PLANNED` |

---

## 3. Specificație Detaliată pentru CICLUL 2 (ACTIV) — `WP-08: Multi-Factor Quant Scoring Engine v2`

### 3.1 Scop & Principii Cantitative
Clasamentul actual se bazează doar pe `Future Score` (unde componenta `earningsGrowth` de 25% din `yfinance` `info` este de fapt *trailing quarterly YoY*, nu forward!) și `Momentum`. În Ciclul 2 transformăm subsistemul A într-un motor cantitativ multi-factor ortogonal cu **cost \$0/lună** și **zero apeluri de rețea suplimentare la rularea orară `ranking`**, adăugând factorii cu cea mai solidă susținere empirică din literatura cantitativă:
1. **Forward Consensus Score (`future_scoring.py` reparat)** — creștere EPS *forward* de consens + dispersia estimărilor + acoperirea analiștilor;
2. **EPS Estimate Revisions (`revision_scoring.py`)** — impulsul reviziilor consensului EPS la 30z/90z și breadth-ul `up vs down`;
3. **Quality & Balance-Sheet Integrity (`quality_scoring.py`)** — FCF Yield, profitabilitate/ROIC-proxy (Operating Margin + ROE), siguranța bilanțului (Net Debt/EBITDA) și conversia profitului în cash (cu regim dedicat pentru bănci/asigurători);
4. **Risk-Adjusted & Sector-Relative Momentum (`momentum.py` + `price_factors.py`)** — adăugarea `mom_12_1_vol` (verificat pe 10 ani de `daily_prices`) și a percentilei intra-sector;
5. **Insider Conviction (`insider_scoring.py`)** — semnal SEC Form 4 din cache-ul pe disc (`cluster buy`, cumpărări CEO/CFO vs vânzări discreționare masive fără plan `10b5-1`), cu pondere implicită prudentă `0.0` până la acumularea perioadelor independente pe `/performance` (conform `P1`, `SCR-06`, `SCR-09`).

---

### 3.2 Sarcini Exacte de Implementare pentru DEV

#### Task 2.1 — Refactor `runtime_settings.py` (`< 320` linii, rezolvă `QA-1.1`) & Configurare Ponderi Multi-Factor v2
1. Extrage toată secțiunea de profiluri chei/modele Gemini din `app/services/runtime_settings.py` în **`app/services/gemini_settings.py`** (`< 220` linii) și **re-exportă** toate simbolurile publice în `runtime_settings.py` (`KEY_GEMINI_*`, `ENV_KEY_ID`, `GEMINI_MODEL_CHOICES`, `GeminiConfig`, `mask_api_key`, `validate_model_id`, `list_gemini_keys`, `add_gemini_key`, `delete_gemini_key`, `save_gemini_settings`, `gemini_model_choices`, `resolve_gemini_config`, `apply_gemini_override`), astfel încât niciun import existent (inclusiv `tests/test_gemini_settings.py`) să nu se rupă.
2. Adaugă noile chei și ponderi implicite în **`app/core/config.py`** și **`app/services/runtime_settings.py`**:
   - În `Settings` (`config.py`):
     - `SCORE_WEIGHT_FUNDAMENTAL: float = 0.30`
     - `SCORE_WEIGHT_REVISIONS: float = 0.25`
     - `SCORE_WEIGHT_QUALITY: float = 0.20`
     - `SCORE_WEIGHT_MOMENTUM: float = 0.25`
     - `SCORE_WEIGHT_INSIDER: float = 0.0`
     - `SCORE_WEIGHT_TREND: float = 0.0`
     - `SCORE_WEIGHT_SENTIMENT: float = 0.0`
     - `INSIDER_REFRESH_TOP: int = 30` *(câte simboluri de top din clasament, pe lângă watchlist, își împrospătează Form 4 în jobul zilnic `fundamentals`)*
   - În `runtime_settings.py`:
     - Chei noi `settings_kv`: `KEY_WEIGHT_REVISIONS = "score.weight.revisions"`, `KEY_WEIGHT_QUALITY = "score.weight.quality"`, `KEY_WEIGHT_INSIDER = "score.weight.insider"`.
     - Extinde `ScoringConfig` cu `weight_revisions: float = 0.0`, `weight_quality: float = 0.0`, `weight_insider: float = 0.0`; proprietatea `ScoringConfig.weights` întoarce dicționarul complet cu cele 7 chei: `{"trend", "sentiment", "future", "revisions", "quality", "momentum", "insider"}`.
     - Extinde `save_scoring_weights(db, trend, sentiment, future, momentum=0.0, revisions=0.0, quality=0.0, insider=0.0)` păstrând compatibilitatea pozițională cu cele 4 argumente existente și validând că nicio pondere nu este negativă.

#### Task 2.2 — Îmbogățirea Snapshot-ului `FundamentalsSnapshot` & Repararea `future_scoring.py`
1. Pentru a păstra **`app/services/finance_provider.py` sub 400 de linii** (acum are 378), creează un modul helper curat **`app/services/fundamentals_extra.py`** (`< 180` linii) în stratul de clienți:
   - Extinde datele salvate în `FundamentalsSnapshot.notes_json` la colectarea din `yfinance` (`get_ratios_and_financials` când face fetch):
     - În `extra` (din `info`, fără niciun request suplimentar!): `trailing_eps` (`trailingEps`), `market_cap` (`marketCap`), `total_debt` (`totalDebt`), `total_cash` (`totalCash`), `ebitda` (`ebitda`), `operating_cashflow` (`operatingCashflow`), `total_revenue` (`totalRevenue`), `current_ratio` (`currentRatio`), `shares_outstanding` (`sharesOutstanding`).
     - Într-un helper protejat `fetch_revision_tables(symbol_or_ticker) -> dict` (cu `try/except` pe fiecare atribut, astfel încât lipsa datelor sau un mock simplu `fetch_info` în teste să nu eșueze niciodată!): extrage compact din `yf.Ticker(symbol)` doar perioadele `0q`, `+1q`, `0y`, `+1y` pentru `earnings_estimate` (`avg`, `low`, `high`, `yearAgoEps`, `numberOfAnalysts`), `eps_trend` (`current`, `7daysAgo`, `30daysAgo`, `60daysAgo`, `90daysAgo`) și `eps_revisions` (`upLast7days`, `upLast30days`, `downLast7days`, `downLast30days`).
     - **Important pentru izolare în teste:** dacă `fetch_info` este monkeypatched în teste (sau printr-un flag/funcție ușor de înlocuit în `conftest.py`), asigură-te că `get_ratios_and_financials` **nu** deschide conexiuni reale spre Yahoo în `pytest`! (Adaugă stub-ul necesar în `tests/conftest.py` dacă `conftest.py` blochează `fetch_info`, ca niciun test existent sau nou să nu atingă rețeaua!).
     - `snapshot_to_dict()` expune `data["estimates"]` și `data["revisions"]` din `notes_json` (dicționare goale `{}` pe snapshot-urile vechi).
2. În **`app/services/future_scoring.py`** (`< 200` linii):
   - **Forward EPS Growth (pondere nominală `W_EPS_GROWTH = 0.25`):**
     - Prioritatea 1 (`basis = "consensus_1y"`): din `metrics.get("estimates")` → dacă `0y.avg` și `+1y.avg` există și `0y.avg > 0.05`, creșterea este `(+1y.avg / 0y.avg - 1)`.
     - Prioritatea 2 (`basis = "forward_vs_trailing"`): dacă `forward_eps` și `trailing_eps` (din `metrics` sau `metrics["extra"]`) există și `trailing_eps > 0.05`, creșterea este `(forward_eps / trailing_eps - 1)`.
     - Prioritatea 3 (`basis = "trailing_yoy"`): fallback la `metrics.get("earnings_growth")` — **păstrează compatibilitatea 100% cu `FULL_METRICS` din `tests/test_scoring.py`!**
   - **Dispersia estimărilor & Numărul de analiști:**
     - Dacă pentru `+1y` (sau `0y`) există `high`, `low`, `avg` cu `abs(avg) > 0.10`, calculează `dispersion = (high - low) / abs(avg)`. Când `dispersion > 0.50`, aplică o penalizare lină de dispersie pe scorul Future de până la `10.0` puncte (`min(10.0, (dispersion - 0.50) * 10.0)`), înregistrată în `explanation["dispersion"]`.
     - Când `analyst_count` este prezent și `< 3` (`1` sau `2` analiști; **nu** când `analyst_count is None`!), înmulțește `weight_coverage` cu `0.60` (1 analist) sau `0.80` (2 analiști) și notează `explanation["thin_analyst_coverage"] = True`. (Când `analyst_count is None` sau `>= 3`, multiplicatorul rămâne `1.0`.)

#### Task 2.3 — Cei Trei Factori Noi: `revision_scoring.py`, `quality_scoring.py`, `insider_scoring.py`
Toate cele 3 module folosesc un dataclass comun sau compatibil (`score: float`, `explanation: dict[str, Any]`, `components_used: int`, `weight_coverage: float`), sunt pure/deterministe și au sub 200 de linii fiecare:

1. **`app/services/revision_scoring.py`** (`compute_revision_score(metrics: dict[str, Any])`):
   - Citește `metrics.get("revisions") or {}` (`trend` și `revisions` pe `0y` / `+1y`):
     - **Componenta 1 (`W_REV_30D = 0.45`):** schimbarea % a consensului EPS față de `30daysAgo` (`(current / days_ago_30 - 1) * 100` când `abs(days_ago_30) > 0.05`; media dintre `0y` și `+1y` când ambele există, altfel cea disponibilă). Scalare liniară `[-10%, +10%] → [0, 100]` (`0% → 50`).
     - **Componenta 2 (`W_REV_90D = 0.25`):** schimbarea % a consensului EPS față de `90daysAgo` (`[-15%, +15%] → [0, 100]`, `0% → 50`).
     - **Componenta 3 (`W_BREADTH = 0.30`):** din `upLast30days` și `downLast30days` (însumate pe `0y` + `+1y` sau `0y`): când `n = up + down > 0`, `raw = (up - down) / n` (în `[-1, +1]`), micșorat spre `0` pentru eșantioane mici `shrunk = raw * n / (n + 2)`, mapat la `50 + 50 * shrunk` (`[0, 100]`).
   - Dacă nu există nicio componentă: `score = 0.0, components_used = 0, weight_coverage = 0.0`. Altfel renormalizează ponderile disponibile și întoarce `weight_coverage` în `[0, 1]`.

2. **`app/services/quality_scoring.py`** (`compute_quality_score(metrics: dict[str, Any], market_cap: float | None = None)`):
   - Extrage valorile din `metrics` și `metrics.get("extra") or {}` (`market_cap = market_cap or extra.get("market_cap")`).
   - **Regim Sector Financiar** (`sector` în `{"Financial Services", "Financials"}`):
     - FCF și Net Debt/EBITDA nu sunt aplicabile băncilor/asigurătorilor → evaluează doar:
       - `ROE` (`0.55`, scalat `[0%, 22%] → [0, 100]`)
       - `Net Margin` (`0.45`, scalat `[5%, 35%] → [0, 100]`)
     - `weight_coverage` se raportează față de suma `1.0` a regimului financiar (`explanation["financial_sector"] = True`).
   - **Regim Standard (Non-Financiar):**
     - **FCF Yield (`0.30`):** `(fcf / market_cap) * 100` când `fcf is not None` și `market_cap > 0`, scalat `[-2%, +8%] → [0, 100]`.
     - **Profitabilitate & Eficiență (`0.30`):** media dintre `operating_margin` (`[-5%, +30%] → [0, 100]`) și `roe` (`[0%, +30%] → [0, 100]`, sărit dacă lipsește sau capitalul propriu e distorsionat/negativ cu `debt_to_equity < 0`).
     - **Siguranța Bilanțului (`0.20`):** dacă `total_debt`, `total_cash` și `ebitda` (`> 0`) există, `net_debt_ebitda = (total_debt - total_cash) / ebitda` (inversat: `<= -0.5x → 100`, `4.0x → 0`); fallback pe `current_ratio` (`[0.7, 2.5] → [0, 100]`) sau `debt_to_equity` (`[250, 0] → [0, 100]`, atenție: yfinance dă `debtToEquity` în procente, ex. `85.0` = `0.85x`).
     - **Conversia în Cash / Calitatea Profitului (`0.20`):** dacă `fcf` și `operating_cashflow` (`> 0`) există, sau `operating_cashflow` și `total_revenue` (`> 0`) există: evaluează marja OCF minus marja netă / conversia `fcf / operating_cashflow` (`[0.0, 0.85] → [20, 100]`, sau `< 0` când `fcf < 0` → `[0, 20]`).

3. **`app/services/insider_scoring.py`** (`compute_insider_score(symbol: str, contact_email: str = "", *, cached_only: bool = True, insider_view: dict[str, Any] | None = None)`):
   - **Regulă critică de performanță:**
     - Cu `cached_only=True` (folosit la `ranking`!), **nu** face niciun apel HTTP către SEC EDGAR: citește exclusiv din `sec_cache.default_cache()` (`company_tickers`, `submissions` fără `max_age` strict sau cu `max_age=None` ca să folosească indexul deja pe disc, și `form4/<accession>.json` existente pe disc) și construiește sumarul prin funcțiile existente din `form4.py` / `insiders.py`. Dacă simbolul nu are date SEC în cache pe disc, întoarce scorul neutru `50.0` cu `weight_coverage = 0.0` (`explanation["status"] = "no_cached_filings"`).
     - Cu `cached_only=False` (sau printr-o funcție `warm_insider_cache(symbols, contact_email)` apelată din jobul zilnic `_fundamentals` din `app/tasks/jobs.py` când `settings.SEC_CONTACT_EMAIL` este setat): împrospătează Form 4 doar pentru **watchlist-ul activ + primele `settings.INSIDER_REFRESH_TOP` (30) simboluri** (cu `try/except` per simbol, fără a bloca jobul dacă SEC nu răspunde).
   - **Formula de scor (`0..100`, baza neutră = `50.0`):**
     - Pleacă de la `50.0` când compania este acoperită de SEC (`weight_coverage = 1.0` când are `submissions` evaluate, chiar dacă are 0 tranzacții open-market — lipsa tranzacțiilor înseamnă neutru `50.0`!).
     - **Cluster Buy** (`>= 3` cumpărători open-market distincți în 30 de zile): `+35..+45` (până la `95.0`).
     - **Cumpărare Open-Market Conducere Executivă** (CEO / CFO / COO / President în ultimele 90 de zile): `+20..+30` în funcție de valoarea cumpărării (`>= $100k` → `+20`, `>= $1M` → `+30`), cumulabil cu cluster buy până la plafonul `100.0`.
     - Alte cumpărări nete open-market în 90 de zile (`buy_value > sell_value`): `+10..+15`.
     - **Vânzări Discreționare Masive** (în ultimele 90 de zile, `open_market_buys == 0` și vânzări **fără plan `10b5-1`** > `$5M` sau o vânzare individuală fără plan `> 20%` din deținere): `-15..-25` (scor `25.0..35.0`).
     - Vânzările sub plan `10b5-1`, reținerile pentru taxe (`F`), acordările (`A`) și exercitările (`M`) **nu** penalizează scorul.

#### Task 2.4 — Volatility-Adjusted & Sector-Relative Momentum (`price_factors.py` + `momentum.py`)
1. În **`app/services/price_factors.py`**:
   - Adaugă `"mom_12_1_vol"` în `FACTORS` și `"mom_12_1_vol": 1` în `EXPECTED`.
   - În `factors_at(closes, i)`: când atât `out["mom_12_1"]` cât și `out["vol_3m"]` sunt disponibile, calculează `out["mom_12_1_vol"] = out["mom_12_1"] / max(out["vol_3m"], 0.15)` (plafonul inferior `0.15` previne explozia raportului pe acțiuni cu volatilitate artificial mică), altfel `None`.
2. În **`app/services/momentum.py`**:
   - Include `"mom_12_1_vol"` în calculul percentilelor din `compute(db, symbols, today=...)`: pentru acțiunile cu `>= 1` an de prețuri, scorul `momentum` devine media percentilelor disponibile dintre `("mom_12_1", "mom_12_1_vol", "high_52w")` (fallback pe `"mom_6_1"` între 6 și 12 luni, ca înainte).
   - Calculează și **`sector_pct`**: citește `Ticker.sector` din DB pentru `symbols`; pentru fiecare sector care are **`>= 3` simboluri cu scor de momentum calculat** în rularea curentă, calculează percentila intra-sector `0..100` a scorului brut de momentum și o salvează în `row["sector_pct"]` (altfel `None`).

#### Task 2.5 — Migrarea `0013_multifactor_v2.py`, Integrare `ranking.py`, `backtest.py` și `evaluation.py`
1. **Modele ORM (`app/db/models.py`) & Migrarea Alembic `alembic/versions/0013_multifactor_v2.py`:**
   - Adaugă coloanele nulabile `revision_score: Mapped[float | None]`, `quality_score: Mapped[float | None]`, `insider_score: Mapped[float | None]` atât pe **`ScoreSnapshot`**, cât și pe **`SignalOutcome`**.
   - Scrie migrarea idempotentă `0013_multifactor_v2.py` (`revision = "0013_multifactor_v2"`, `down_revision = "0012_integrity_indexes_watermark"`): verifică prin `sa.inspect(bind)` dacă fiecare coloană există deja înainte de `op.add_column(...)` (compatibilitate totală cu `init_db()` și `cli db-upgrade`!) și implementează `downgrade()` cu `op.batch_alter_table`.
2. **`app/services/ranking.py`:**
   - **Ponderi adaptive `_effective_weights(weights, coverage, has_momentum=True)` — Atenție la retrocompatibilitatea testelor existente (`tests/test_scoring.py:102`, `tests/test_momentum.py:72`)!**
     - Dacă `coverage` este un `int | float` (semnătura veche cu 2 argumente din testele unitare existente) și `weights` nu conține noile chei (`revisions`, `quality`, `insider`), păstrează exact cheile `{"trend", "sentiment", "future", "momentum"}` ca înainte!
     - Dacă `coverage` este un `Mapping[str, float]` (ex. `{"future": future.weight_coverage, "revisions": rev.weight_coverage, "quality": qual.weight_coverage}` — modul folosit de `compute_total_score()`):
       - Fiecare pilon fundamental dependent de date (`future`, `revisions`, `quality`) își înmulțește ponderea nominală cu propria acoperire `0..1`;
       - `momentum` și `insider` își păstrează ponderea nominală (iar când scorul lor individual este `None` / fără istoric / fără SEC cache, în formula `base_score` intră valoarea neutră **`50.0`**, la fel ca `MOMENTUM_NEUTRAL`, ca să nu umfle artificial IPO-urile sau emitenții fără Form 4!);
       - Renormalizează la suma `1.0` (sau totul `0.0` dacă suma e `<= 0`).
   - **Penalizarea `low_data`:** se aplică pe acoperirea medie ponderată a pilonilor fundamentali cu pondere configurată `> 0` dintre `("future", "revisions", "quality")` (dacă toți 3 au pondere `0`, acoperirea pentru penalizare rămâne `future.weight_coverage`).
   - **Atenție la `tests/test_momentum.py:124-126` (`test_a_stock_without_price_history_gets_the_neutral_middle`):** acel test construiește `Settings(_env_file=None)` cu `fundamentals = {}` și mock pe `compute_future_score` (`weight_coverage=1.0`). Cu noile ponderi implicite (`future=0.30, revisions=0.25, quality=0.20, momentum=0.25`), când `revisions` și `quality` au `coverage=0.0` pe `fundamentals={}`, ponderile efective devin `future = 0.30 / 0.55` și `momentum = 0.25 / 0.55` (nu `0.5 / 0.5`). Actualizează acel test în mod explicit (fie pasând un `ScoringConfig` cu `future=0.5, momentum=0.5`, fie verificând formula generală din `eff_weights["future"] * 100 + eff_weights["momentum"] * 50`) astfel încât intenția testului („ponderea momentumului rămâne pe `50.0` neutru, nu urcă scorul la `100`”) să fie verificată curat!
   - Salvează în `ScoreSnapshot` noile coloane `revision_score`, `quality_score`, `insider_score` și detaliile lor în `explanation_json` (`revisions_explanation`, `quality_explanation`, `insider_explanation`, `momentum.mom_12_1_vol`, `momentum.sector_pct`).
3. **`app/services/backtest.py` & `app/services/evaluation.py`:**
   - În `backtest.capture_signals()`: selectează și copiază `ScoreSnapshot.revision_score`, `quality_score`, `insider_score` în `SignalOutcome`.
   - În `backtest.COMPONENTS` (folosit și de `evaluation.py`): adaugă `("revisions", "revision_score")`, `("quality", "quality_score")`, `("insider", "insider_score")`. Toate statisticile din `evaluate_by_date()`, `ic_decay()`, `compute_performance()` și matricea `factor_correlations` vor calcula automat noile componente (pentru zilele vechi unde coloanele sunt `NULL`, `evaluate_by_date` sare grațios componentele cu `< min_per_date` perechi, fără a strica evaluarea `total` / `fundamental` / `momentum`!).

#### Task 2.6 — Interfață UI (`/`, `/settings`, `/performance`, `/export.csv`), Traduceri RO & Documentație
1. **`app/web/routes/settings.py` & `app/web/templates/settings.html`:**
   - Expune în `weights_json` toate cele 7 ponderi (`fundamental`, `revisions`, `quality`, `momentum`, `insider`, `sentiment`, `trend`) și acceptă salvarea lor în `POST /settings` (cu fallback `0.0` dacă utilizatorul trimite un JSON cu un subset de chei, atâta timp cât suma este `> 0` și niciuna nu e `< 0` — astfel testele existente pe `POST /settings` care trimit doar 3–4 chei în `weights_json` continuă să treacă!).
2. **`app/web/queries.py`, `app/web/routes/dashboard.py`, `app/web/templates/index.html` & `app/web/templates/partials/dashboard/detail.html`:**
   - În `_board_row()` (`queries.py`): include `revision_score`, `quality_score`, `insider_score`.
   - În `CSV_COLUMNS` (`routes/dashboard.py`): adaugă `"revision_score"`, `"quality_score"`, `"insider_score"`.
   - În antetul clasamentului (`index.html:8`): repară afișarea ponderilor (care acum arăta doar `fundamental, sentiment, trend`, omițând `momentum`!) astfel încât să afișeze curat toate componentele cu pondere `> 0` (sau rezumatul complet v2).
   - În panoul lateral al companiei selectate (`partials/dashboard/detail.html`): afișează scorurile și barele pentru `Fundamental`, `Revisions`, `Quality`, `Momentum` (inclusiv `sector_pct` când există) și `Insiders` (plus `Sentiment` / `Trend`).
3. **`app/web/templates/performance.html`:**
   - Actualizează tabelele de evaluare (`ev.components`, `ev.factor_correlations`, `decay`, `perf.correlations`) să itereze dinamic sau pe lista completă de 8 chei `['total', 'fundamental', 'revisions', 'quality', 'momentum', 'insider', 'sentiment', 'trend']`, și adaugă eticheta pentru `"mom_12_1_vol"` în `fnames` la secțiunea `Price factors`.
4. **Traduceri RO & Documentație:**
   - Adaugă toate string-urile noi `_("...")` în `app/locales/ro/*.json` (`test_i18n_coverage.py` trebuie să treacă 100%).
   - Actualizează `docs/ARHITECTURA.md` și `docs/CERINTE.md` cu noul motor Multi-Factor Quant v2 și migrarea `0013`.

---

### 3.3 Criterii de Acceptare (`AC`) pentru Ciclul 2 (Verificate de QA)

- **`AC-2.1` (Modularitate Q-10 & Split `runtime_settings`):** `app/services/gemini_settings.py` există, re-exporturile din `runtime_settings.py` păstrează compatibilitatea 100%, iar **absolut toate** fișierele `.py` din `app/` (inclusiv `runtime_settings.py`, `finance_provider.py`, `web_research.py` și modulele noi) au **`< 400` de linii** (`0` excepții rămase în tot `app/`!).
- **`AC-2.2` (`future_scoring` v2):** `compute_future_score` preferă creșterea EPS forward (`0y → +1y` sau `forward_eps / trailing_eps`), cade grațios pe `earnings_growth` când lipsesc datele forward (toate testele existente din `test_scoring.py` trec), penalizează dispersia extremă (`> 50%`) și reduce `weight_coverage` la `< 3` analiști expliciți.
- **`AC-2.3` (Factori Noi — `revisions`, `quality`, `insider`):** Teste unitare dedicate acoperă:
  - `revision_scoring.py`: revizii 30z/90z pozitive/negative, breadth shrunk spre neutru la puține revizii, date parțiale/lipsă;
  - `quality_scoring.py`: regim standard (FCF yield, marjă/ROE, net debt/EBITDA, cash conversion) vs. regim sector financiar (`Financial Services` fără penalizare pe lipsă FCF/datorie);
  - `insider_scoring.py`: `cached_only=True` face **0 apeluri HTTP** (citește doar `SecDiskCache` / `insider_view`), boost pe Cluster Buy (`>= 3` în 30z) și Executive Open-Market Buy, penalizare pe vânzări discreționare fără `10b5-1`, și scor neutru `50.0` pe vânzări `10b5-1` sau fără tranzacții.
- **`AC-2.4` (Momentum Risk-Adjusted & Intra-Sector):** `price_factors.py` include și testează `mom_12_1_vol`; `momentum.compute()` include `mom_12_1_vol` și calculează `sector_pct` pentru sectoarele cu `>= 3` candidați.
- **`AC-2.5` (Migrarea `0013`, `ranking`, `backtest` & `evaluation`):**
  - Migrarea `0013_multifactor_v2.py` (upgrade + downgrade + compatibilitate `cli db-upgrade` de la `0006` → `0013`) trece în `tests/test_migrations.py`;
  - `ranking.py` calculează ponderile adaptive pe acoperirea fiecărui pilon fundamental, folosește `50.0` neutru la `momentum`/`insider` lipsă, salvează noile coloane pe `ScoreSnapshot`, iar `backtest.capture_signals()` + `evaluation.evaluate_by_date()` evaluează toate cele 8 serii fără a strica datele istorice cu `NULL`.
- **`AC-2.6` (UI, `/settings`, `/performance`, CSV & i18n RO):** Toate paginile (`/`, `/api/dashboard/detail/{symbol}`, `/settings`, `/performance`, `/export.csv`) randează corect noii factori (0 apeluri de rețea și 0 scrieri DB pe `GET`), `POST /settings` acceptă atât JSON-ul complet cu 7 ponderi cât și payload-uri legacy cu 3–4 chei, iar `test_i18n_coverage.py` trece 100%.
- **`AC-2.7` (Invarianți Globali & Git):** `python -m pytest -q` trece 100% cu **0 warnings** și **0 apeluri de rețea**, `ticker-precision` și `quality` fără regresii, `data/app.db*` complet neatinsă (SHA-256 identic), lucru pe branch-ul `cycle-2-quant-v2` pornit din `main`, și raport complet în `docs/workflow/DEV_REPORT.md`.
