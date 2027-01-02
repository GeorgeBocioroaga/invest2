# Evaluare Arhitecturală & Plan Master de Execuție (`Invest2`)

> **Arhitect:** Gemini 4 Carbon (High)  
> **Ultima actualizare:** 2027-01-02  
> **Baseline Git SHA (`main`):** `8ff13e7` | **Branch Activ:** `cycle-3-thesis-alerts` (`HEAD` auditat în 3.5: `1603574`, cod `d1df97c`)  
> **Ciclu Activ Curent:** **SUB-CICLUL 3.6 (`WP-09.6` — Curățare Date Earnings Mutate `QA-3.62`, Regresii `watch_text.py` `QA-3.58`/`3.59` & Guard Depuneri Form 4 Necitite `QA-3.63`)**  
> **Stare Ciclu Activ:** `READY_FOR_DEV` | **Gate QA 3.6 Obligatoriu înainte de Merge:** `Gemini 4 Neon (High)` *(sesiune nouă independentă; sau renunțarea explicită a utilizatorului)*

---

## 1. Istoricul Ciclurilor Închise & Starea Fundației

Toate pachetele de mai jos sunt implementate și integrate pe `main` (și sincronizate cu `origin/main` pe GitHub):

- **Sprinturile 1–2 (`WP-01`..`WP-07`) + Ciclul 1 (`WP-07B`, `0271942`):** SQLite `WAL` + `foreign_keys=ON` + `busy_timeout=30000`, lock-uri atomice `BEGIN IMMEDIATE`, `cli db-upgrade` cu backup dedicat, `.dockerignore` (`3.83 MB` context, `D5` închisă), `TRUSTED_PROXY_HOSTS`, `GET /settings` 100% read-only, `SecDiskCache` sigur pe Windows NTFS, `RunQueue` thread-safe sub `_guard`, `answer_open_tool_calls()`, payload canonic englez `v3`, verificator v2 cu semn/tipuri, raport local în 3 pase KV-cache, emitenți străini `6-K` / `ifrs-full` + `[S2]`.
- **Ciclul 2 (`WP-08: Multi-Factor Quant Engine v2`, `592a898` / `d189cac` / `9957e3f`, închis prin review direct Arhitect la cererea utilizatorului — `891 passed in 48.2s, 0 warnings`):**
  - `gemini_settings.py` extras din `runtime_settings.py` (`0` fișiere `>= 400` linii în tot `app/`);
  - `future_scoring.py` v2 (`0y → +1y` / `forward_eps`, dispersie `> 50%`, acoperire `< 3` analiști);
  - `revision_scoring.py` (`(current - old) / |old|` la 30z/90z + breadth shrunk), `quality_scoring.py` (FCF yield cu verificare de monedă, profitabilitate cu guard pe capital negativ, bilanț, conversie cash + regim dedicat bănci/asigurători), `insider_scoring.py` (`0` cereri HTTP la `ranking` cu `cached_only=True`, `warm_insider_cache` în jobul zilnic `fundamentals`);
  - `mom_12_1_vol` validat pe 474 săptămâni (`IC +0.050, t 2.9`) + `sector_pct` în `momentum.py`;
  - Migrarea `0013_multifactor_v2.py` + integrare în `ranking.py`, `backtest.py`, `evaluation.py`, UI și CSV.
  - *Note preluate din Ciclul 2 (`DEV_REPORT` §6.2–§6.3) în Task 3.1:* protecție la amestecarea ponderilor pre-v2 din `settings_kv` cu noile default-uri + buton de reset la ponderile recomandate v2 și actualizarea `.env.example`.

---

## 2. Roadmap-ul Master pe Cicluri (Arhitect → DEV → QA → Arhitect)

| Ciclu | Pachete incluse | Obiectiv principal | Stare |
|---|---|---|---|
| **Ciclul 1** | **`WP-07B` (Hardening Post-v6)** | `.dockerignore` + `D5`, thread-safety `runs.py`, protocol tool-calls `web_research.py`, Windows-safe `SecDiskCache`, `GET /settings` read-only + `TRUSTED_PROXY_HOSTS`, fallback `trailingPegRatio`, 0 warnings, `cli db-upgrade`. | ✅ **ÎNCHIS (`0271942`)** |
| **Ciclul 2** | **`WP-08` (Quant Engine v2)** | Split `runtime_settings.py`, `future_scoring` v2, `revision_scoring`, `quality_scoring`, `insider_scoring`, `mom_12_1_vol` + `sector_pct`, migrarea `0013`, UI & evaluare `/performance`. | ✅ **ÎNCHIS (`9957e3f`)** |
| **Ciclul 3** | **`WP-09` (Thesis Desk, Decision Journal & Auto Alerts)** | Polish ponderi `settings_kv` & `.env.example`, migrarea `0014_thesis_and_alerts.py` (`investment_theses`, `thesis_journal_entries`, `market_alerts`), motorul determinist `alerts.py` (SEC 8-K/6-K/10-Q/10-K, Form 4, predicate `watch`, earnings, preț țintă, revizii, hype), pagina `/alerts` + badge în sidebar (`G L`) + `/watchlist` reproiectat ca Portfolio & Thesis Desk cu P&L și Excess vs SPY de la data notei. | 🟡 **SUB-CICLUL 3.6 ACTIV (`READY_FOR_DEV` pe `cycle-3-thesis-alerts`)** |
| **Ciclul 4** | **`WP-10` + `WP-11` (Compare & Lab)** | Pagina `/compare` (matrice 2–6 simboluri pe 7 blocuri + preseturi AI Value-Chain + sinteză comparativă AI verificată) și `valuation_lab.js` (simulator interactiv client-side Reverse/Forward DCF & Burry Capex/SBC Stress-Test cu paritate matematică față de Python). | ⏳ `PLANNED` |
| **Ciclul 5** | **`WP-12` + `WP-13` + `WP-14` (Search, Export & Ops)** | Migrarea `0015_fts5_search_index.py` + căutare globală `FTS5` sanitizată + Command Palette `Ctrl+K`, export dosar Markdown (`/analiza/{symbol}/export.md`) + selector versiuni istorice & diff arbitrar + `@media print`, comanda `python -m app.cli doctor` + `pyproject.toml` (`ruff`/`pytest`) + `scripts/verify.ps1` + notele `P3` (`Makefile`, `_binds`, `design-demos/`) + sincronizare finală documentație. | ⏳ `PLANNED` |

---

## 3. Specificație Detaliată pentru CICLUL 3 (ACTIV) — `WP-09: Investment Thesis Desk & Automated Alerts`

### 3.1 Scop & Arhitectură
În prezent, `/watchlist` este o listă simplă `(symbol, notes)`, iar pragurile „de urmărit” (`watch.py`) și noile depuneri SEC se verifică doar când utilizatorul regenerează manual o analiză. Ciclul 3 închide bucla **Descoperire → Analiză → Teză → Monitorizare Proactivă**, cu **0 apeluri LLM** (cost **\$0/lună**):
1. **Portfolio & Thesis Desk (`/watchlist` + `/watchlist/{symbol}`):** teze structurate (status, convingere `1–5`, bull/bear case, criterii de invalidare, prețuri țintă de intrare/ieșire, reguli custom `watch`) și **Jurnal de Decizii** care măsoară automat randamentul acțiunii **și randamentul excedentar vs. SPY** de la prețul din ziua fiecărei note;
2. **Automated Event & Alert Center (`alerts.py` + `/alerts` + badge în sidebar):** job periodic determinist (`60 min` + CLI `python -m app.cli alerts`) care detectează filing-uri SEC noi (`8-K`, `6-K`, `10-Q`, `10-K`, `20-F`), semnale Form 4 (`cluster buy`, cumpărări CEO/CFO, vânzări discreționare), praguri `watch` atinse (atât din ultimul raport AI, cât și din regulile custom ale tezei!), apropierea/raportarea earnings, atingerea prețurilor țintă, revizii EPS abrupte (`±5%`) și alerte `hype risk`, cu deduplicare strictă prin `event_key` unic.

> **Atenție la plafonul de 400 linii (`Q-10`):** `app/db/models.py` are deja `345` de linii! Cele 3 modele ORM noi se definesc într-un modul dedicat **`app/db/thesis_models.py`** (folosind același `app.db.base.Base`) și sunt **re-exportate** printr-o singură linie în `app/db/models.py`, astfel încât `init_db()` și Alembic să le înregistreze automat, iar toate modulele `.py` din `app/` să rămână sub `400` de linii!

---

### 3.2 Sarcini Exacte de Implementare pentru DEV

#### Task 3.1 — Housekeeping din Ciclul 2 (`settings_kv` Legacy Weights & `.env.example`)
1. În **`app/services/runtime_settings.py`** (`load_scoring_config`):
   - Dacă în `settings_kv` există deja cheia `KEY_WEIGHT_FUTURE` (utilizatorul și-a salvat manual un profil de ponderi înainte de Ciclul 2), dar **nu** există încă `KEY_WEIGHT_REVISIONS`, valorile implicite pentru cheile v2 lipsă din `settings_kv` (`revisions`, `quality`, `insider`) trebuie să fie **`0.0`** (nu `0.25 / 0.20`), ca să nu altereze silențios mixul salvat de utilizator (`0.5 / 0.5` → `1.45`). Când `KEY_WEIGHT_FUTURE` nu este în `settings_kv` (sau după o salvare v2 care scrie toate cele 7 chei), se folosesc normal valorile implicite din `Settings` (`0.30 / 0.25 / 0.20 / 0.25`).
   - Adaugă pe `/settings` (`routes/settings.py` + `templates/settings.html`) un buton rapid **„Use recommended v2 weights”** (sau acțiune POST `/settings/weights/reset` / populare JSON) care setează/salvează mixul standard v2 (`fundamental: 0.30, revisions: 0.25, quality: 0.20, momentum: 0.25, insider: 0.0, sentiment: 0.0, trend: 0.0`).
2. Actualizează **`.env.example`** cu variabilele noi din Ciclurile 1–3: `TRUSTED_PROXY_HOSTS`, `SCORE_WEIGHT_FUNDAMENTAL=0.30`, `SCORE_WEIGHT_REVISIONS=0.25`, `SCORE_WEIGHT_QUALITY=0.20`, `SCORE_WEIGHT_MOMENTUM=0.25`, `SCORE_WEIGHT_INSIDER=0.0`, `INSIDER_REFRESH_TOP=30`, `ALERTS_INTERVAL_MIN=60`.

#### Task 3.2 — Modele ORM (`app/db/thesis_models.py`) & Migrarea Alembic `0014_thesis_and_alerts.py`
1. Creează **`app/db/thesis_models.py`** (`< 130` linii) și re-exportă cele 3 clase în **`app/db/models.py`**:
   - **`InvestmentThesis` (`__tablename__ = "investment_theses"`):**
     - `symbol`: `String(10)`, PK, `ForeignKey("tickers.symbol")`
     - `status`: `String(24)`, default `"watching"` (valori valide: `watching`, `researching`, `high_conviction`, `holding`, `passed`, `exited`)
     - `conviction`: `Integer | None` (`1..5`, nullable)
     - `thesis_summary`: `Text | None`
     - `bull_case`: `Text | None`
     - `bear_case`: `Text | None`
     - `invalidation_criteria`: `Text | None`
     - `target_entry_price`: `Float | None`
     - `target_exit_price`: `Float | None`
     - `custom_rules_json`: `Text | None` *(listă JSON de predicate structurate compatibile cu `watch.METRIC_KEYS` & `watch.OPERATORS`)*
     - `updated_at`: `DateTime(timezone=True)`
   - **`ThesisJournalEntry` (`__tablename__ = "thesis_journal_entries"`):**
     - `id`: `Integer`, PK
     - `symbol`: `String(10)`, `ForeignKey("tickers.symbol")`, indexat
     - `created_at`: `DateTime(timezone=True)`
     - `entry_type`: `String(24)`, default `"note"` (`note`, `buy_idea`, `trim_idea`, `review`, `post_mortem`)
     - `body`: `Text`
     - `price_at_entry`: `Float | None`
     - `spy_price_at_entry`: `Float | None` *(închiderea SPY la momentul notei, din `daily_prices`, pentru calculul randamentului excedentar vs SPY)*
     - `analysis_id`: `Integer | None`, `ForeignKey("company_analyses.id")`, nullable
     - Index `ix_thesis_journal_symbol_created` pe `(symbol, created_at)`
   - **`MarketAlert` (`__tablename__ = "market_alerts"`):**
     - `id`: `Integer`, PK
     - `symbol`: `String(10)`, indexat *(fără FK strict obligatoriu sau cu asigurare `Ticker` înainte de insert, ca să nu eșueze niciodată la simboluri analizate ad-hoc care nu sunt încă în `tickers`!)*
     - `created_at`: `DateTime(timezone=True)`
     - `event_key`: `String(180)`, `UniqueConstraint("event_key", name="uq_market_alerts_event_key")`
     - `category`: `String(24)` (`sec_filing`, `insider`, `watch_rule`, `earnings`, `revision`, `valuation`, `hype`)
     - `severity`: `String(16)` (`high`, `medium`, `info`)
     - `title`: `String(240)`
     - `detail_json`: `Text | None`
     - `url`: `Text | None`
     - `read_at`: `DateTime(timezone=True) | None`
     - `dismissed_at`: `DateTime(timezone=True) | None`
     - Index `ix_market_alerts_state_created` pe `(dismissed_at, read_at, created_at)`
2. Scrie migrarea idempotentă **`alembic/versions/0014_thesis_and_alerts.py`** (`revision = "0014_thesis_and_alerts"`, `down_revision = "0013_multifactor_v2"`):
   - La `upgrade()`, verifică prin `sa.inspect(bind)` existența fiecărui tabel și index (compatibil cu `init_db()` și `cli db-upgrade` de la `0006` → `0014`);
   - La `downgrade()`, șterge curat cele 3 tabele în ordinea dependențelor (`market_alerts`, `thesis_journal_entries`, `investment_theses`).

#### Task 3.3 — Serviciul de Teze & Jurnal de Decizii (`app/services/thesis.py`, `< 260` linii)
1. **Asigurare `Ticker` & Validare:**
   - La crearea/salvarea unei teze sau intrări în jurnal pentru un `symbol` valid (`SYMBOL_RE`), asigură existența rândului `Ticker(symbol=symbol, is_valid=False)` dacă simbolul nu există încă în `tickers` (respectând `PRAGMA foreign_keys=ON`).
   - Validează `status` (din setul închis de 6 stări), `conviction` (`None` sau `1..5`), `target_entry_price` / `target_exit_price` (`None` sau `> 0`, finite) și `custom_rules` (fiecare regulă validă are `metric_key` din `watch.METRIC_KEYS` fără `custom_qualitative`, `operator` din `watch.OPERATORS`, `value` float finit, `period` opțional și `indicator` etichetă lizibilă).
2. **Jurnal cu P&L față de Prețul de la Decizie și față de SPY:**
   - `add_journal_entry(db, symbol, entry_type, body, price_at_entry=None)` completează automat (doar din DB, fără rețea!) `price_at_entry` (ultimul preț cunoscut din `FundamentalsSnapshot.current_price` / `DailyPrice.close` / `Ticker.current_price`), `spy_price_at_entry` (ultima închidere `SPY` din `daily_prices`) și `analysis_id` (ultima `CompanyAnalysis.id` a simbolului, dacă există).
   - La citire, calculează pentru fiecare notă cu `price_at_entry` și un preț curent disponibil: `return_pct = (current_price / price_at_entry - 1) * 100`, iar când există și `spy_price_at_entry` + preț curent `SPY`, `excess_pct = return_pct - spy_return_pct`.
3. **Interogare Read-Only pentru Portfolio & Thesis Desk (`desk_rows(db)`):**
   - Returnează (strict din SQLite, 0 apeluri de rețea, fără N+1 necontrolat) lista unificată a simbolurilor din `watchlist_items` active **reunite cu** `investment_theses` (cu filtru opțional de stare), îmbogățită cu: `in_watchlist`, `notes`, `thesis` (`status`, `conviction`, `target_entry_price`, `target_exit_price`, `thesis_summary`), prețul curent, distanța `%` față de `target_entry_price` / `target_exit_price`, ultimul scor `total_score` + componente v2, ultimul verdict AI pe 3 axe + data/vechimea analizei, următoarea dată de `EarningsEvent` (`>= today`) și numărul de alerte necitite/nedismissed din `market_alerts`.

#### Task 3.4 — Motorul Determinist de Alerte (`app/services/alerts.py` + `app/services/alert_detectors.py`, fiecare `< 250` linii)
1. **Universul monitorizat (`tracked_symbols(db)`):** reuniunea dintre `watchlist_items` active, simbolurile din `investment_theses` cu `status not in ("passed", "exited")` și simbolurile care au o `CompanyAnalysis` creată în ultimele 90 de zile.
2. **Suprapunere Live peste `verified_data` (`live_verified_overlay`):**
   - Pentru verificarea predicatelor `watch` între două generări de rapoarte AI, construiește în memorie un dict `verified` pornind de la `verified_data` al ultimei `CompanyAnalysis` (sau `{}` dacă nu există încă o analiză) și suprascriind cu cele mai proaspete valori din ultimul `FundamentalsSnapshot` / `DailyPrice` (`price_usd`, `pe_forward`, `ev_ebitda`, `gross_margin_ttm_pct`, `operating_margin_ttm_pct`, `revenue_growth_yoy_pct`, `current_ratio` și `eps_estimate_revisions` din `notes_json["revisions"]` când moneda coincide).
3. **Cei 6 Detectori Determiniști (0 apeluri LLM, deduplicare strictă prin `event_key`):**
   - **`sec_filing`:** (când `SEC_CONTACT_EMAIL` e configurat sau există cache pe disc; cu parametru `cached_only: bool = False` — în teste sau fără cheie SEC folosește cache-ul/stub-ul fără a bloca): pentru filing-urile din ultimele `14` zile din `submissions`:
     - `high` pentru `10-Q`, `10-K`, `20-F`, `40-F`, `6-K` și `8-K` cu item `2.02` (rezultate), `1.01` (contract major) sau `5.02` (schimbare conducere); `info` pentru alte `8-K`-uri. `event_key = f"sec:{symbol}:{accession}"`.
   - **`insider`:** din `insider_scoring.cached_insider_view(symbol)` (sau după refresh SEC pentru watchlist):
     - `high` pentru Cluster Buy (`>= 3` cumpărători în 30z, `event_key = f"insider:cluster:{symbol}:{end_date}"`) și pentru Executive Open-Market Buy (`>= $100K` în ultimele 30z, `event_key = f"insider:exec:{symbol}:{latest_exec_buy_date}"`);
     - `medium` pentru vânzări discreționare fără plan `10b5-1` (`> $5M` în 90z sau o vânzare `> 20%` din deținere în ultimele 30z, fără cumpărări).
   - **`watch_rule`:** rulează `watch.check_watch()` pe `live_verified_overlay` pentru (a) lista `report.watch` a ultimei analize a simbolului și (b) `custom_rules_json` din `InvestmentThesis`. Când o regulă are `status == "met"`, emite o alertă `high` cu valoarea curentă formatată (`watch.format_value`), având `event_key` determinist pe `(symbol, rule_signature, period_or_analysis_anchor)` astfel încât două rulări consecutive pe aceleași date să creeze **0 duplicate**!
   - **`earnings`:** din `EarningsEvent`:
     - `info` când `0 <= (earnings_date - today).days <= 5` (`event_key = f"earnings:upcoming:{symbol}:{earnings_date}"`);
     - `high` când `eps_reported is not None` și `0 <= (today - earnings_date).days <= 7` (`event_key = f"earnings:reported:{symbol}:{earnings_date}"`, incluzând surpriza EPS `%` când `eps_estimate` există).
   - **`valuation` & `revision`:**
     - `valuation` (`high`): când prețul curent atinge zona țintă din teză (`price <= target_entry_price` → `event_key = f"val:entry:{symbol}:{target_entry_price:.2f}:{yyyy_mm}"`, sau `price >= target_exit_price` → `event_key = f"val:exit:{symbol}:{target_exit_price:.2f}:{yyyy_mm}"`);
     - `revision` (`medium`): când schimbarea consensului EPS pe 30 de zile din ultimul `FundamentalsSnapshot` este `>= +5.0%` sau `<= -5.0%` (`event_key = f"rev30d:{symbol}:{'up' if chg > 0 else 'down'}:{as_of_month}"`).
   - **`hype`:** `medium` când ultimul `ScoreSnapshot` al unui simbol urmărit are `hype_risk.flag == True` (`event_key = f"hype:{symbol}:{snapshot_date}"`).
4. **Integrare Job & CLI:**
   - Adaugă `ALERTS_INTERVAL_MIN: int = 60` în `app/core/config.py`.
   - Înregistrează jobul `"alerts"` în `app/tasks/jobs.py`, `app/tasks/scheduler.py` (`STARTUP_ORDER`) și `app/cli.py` (`python -m app.cli alerts`).

#### Task 3.5 — Interfață Web: `/alerts`, Badge în Sidebar (`G L`), Portfolio & Thesis Desk (`/watchlist`) și Card în `/analiza/{symbol}`
1. **Ruta & Pagina `/alerts` (`app/web/routes/alerts.py`, `app/web/templates/alerts.html`, înregistrată în `app/web/routes/__init__.py`):**
   - `GET /alerts`: 100% read-only din DB (0 rețea, 0 scrieri), cu filtre query (`severity`, `category`, `symbol`, `unread` = `1`/`0`, excluzând implicit alertele `dismissed`), afișare grupată clar, linkuri spre `/analiza/{symbol}`, `/watchlist/{symbol}` sau URL-ul SEC, buton de declanșare scanare în fundal (`/admin/alerts/now`) și buton *Mark all as read*.
   - `POST /alerts/{alert_id}/read`, `POST /alerts/{alert_id}/dismiss`, `POST /alerts/read-all`: actualizează `read_at` / `dismissed_at` (suportă atât HTMX partial/200 cât și `303 RedirectResponse` la `/alerts`).
2. **Sidebar & Scurtătură Tastatură (`app/web/templates/base.html`, `app/web/routes/admin.py`, `app/web/static/js/shell.js`, `app/web/static/css/console.css`):**
   - Adaugă **Alerts** (`G L`) în meniul lateral (`base.html` + `shell.js` keymap `{ ..., l: "/alerts" }`).
   - Extinde `GET /api/status/summary` (`routes/admin.py`, 0 cereri HTTP suplimentare din browser!) cu `"unread_alerts": unread_count(db)`; `shell.js` afișează un mic badge numeric discret lângă linkul `/alerts` din sidebar când `unread_alerts > 0`.
3. **Portfolio & Thesis Desk (`app/web/routes/watchlist.py`, `app/web/templates/watchlist.html`, plus template/partial pentru fișa tezei `/watchlist/{symbol}`):**
   - **Păstrează intacte** rutele existente `POST /watchlist` (`action=add|update|remove`, `symbol`, `notes`) și `POST /watchlist/toggle` pentru compatibilitate 100% cu testele și steaua din clasament!
   - Reproiectează `GET /watchlist` ca **Portfolio & Thesis Desk**: tabel complet cu Simbol, Starea Tezei & Convingere (`1–5`), Preț vs. Target Entry / Exit, Scor Quant v2, Ultimul Verdict AI + vechime, Următorul Earnings, Alerte necitite și link rapid spre fișa tezei `/watchlist/{symbol}`.
   - Adaugă pagina/panoul **`GET /watchlist/{symbol}`** (și acțiunile `POST /watchlist/{symbol}/thesis`, `POST /watchlist/{symbol}/rules`, `POST /watchlist/{symbol}/journal`, `POST /watchlist/{symbol}/journal/{entry_id}/delete`): editarea completă a tezei (status, convingere, rezumat, bull/bear, invalidare, target entry/exit), adăugarea/ștergerea regulilor custom `watch` (dropdown cu metricile din `watch.METRIC_KEYS`, operator `<`/`<=`/`>`/`>=`, prag numeric) și Jurnalul de Decizii cu afișarea randamentului acțiunii și a excesului vs. SPY de la prețul fiecărei note!
4. **Legătura cu `/analiza/{symbol}` (`app/web/routes/analysis.py`, `app/web/templates/analysis.html`):**
   - Când simbolul are o teză salvată (sau este în watchlist), afișează o bară/card compact în partea superioară a paginii `/analiza/{symbol}` cu starea tezei, convingerea, prețul țintă de intrare/ieșire și link direct *„Edit thesis & journal →”* către `/watchlist/{symbol}` (0 apeluri de rețea, doar o citire SQLite!).

#### Task 3.6 — Traduceri RO, Teste Offline (`< 400` linii peste tot) & Documentație
1. Adaugă toate traducerile românești noi în `app/locales/ro/*.json` (`test_i18n_coverage.py` trece 100%).
2. Actualizează `docs/ARHITECTURA.md` și `docs/CERINTE.md` cu tabelele din migrarea `0014`, jobul `alerts`, pagina `/alerts` și reproiectarea `/watchlist`.
3. Adaugă suite complete de teste offline:
   - `tests/test_thesis.py`: CRUD teză, validare reguli custom `watch`, jurnal de decizii cu calcul P&L + Excess vs SPY, `desk_rows()`, rutele `/watchlist` și `/watchlist/{symbol}`;
   - `tests/test_alerts.py`: toți cei 6 detectori (`sec_filing` 8-K 2.02/5.02 + 10-Q/6-K, `insider` cluster buy & CEO buy & discretionary sale, `watch_rule` din raportul AI + din regulile custom ale tezei cu `live_verified_overlay`, `earnings` T-5 și T+1, `valuation` target entry/exit + `revision` ±5%, `hype`), **idempotența strictă** (a doua rulare produce `0` alerte noi), mark read / dismiss / read-all și badge-ul `unread_alerts` în `/api/status/summary`;
   - `tests/test_migrations.py`: upgrade `0006 → 0014` (`cli db-upgrade` cu backup), idempotență cu `init_db()` și `downgrade` `0014 → 0013`.

---

### 3.3 Criterii de Acceptare (`AC`) pentru Ciclul 3 (Verificate la Gate)

- **`AC-3.1` (Polish Ciclul 2):** Ponderile pre-v2 deja salvate în `settings_kv` nu se mai amestecă silențios cu `0.25/0.20`, butonul/acțiunea de reset la ponderile recomandate v2 (`30/25/20/25`) funcționează pe `/settings`, iar `.env.example` este complet la zi.
- **`AC-3.2` (Schema `0014` & Modularitate `< 400` linii):** `app/db/thesis_models.py` și migrarea `0014_thesis_and_alerts.py` (upgrade + downgrade + idempotență `init_db` / `db-upgrade`) funcționează fără erori FK, iar **absolut toate** fișierele `.py` din `app/` au **`< 400` de linii** (`0` excepții).
- **`AC-3.3` (Thesis & Decision Journal):** CRUD complet pe teze, reguli custom `watch` validate și intrări în jurnal cu captură automată a prețului acțiunii și a `SPY`, plus calcul exact al randamentului total și excedentar vs. `SPY`.
- **`AC-3.4` (Alert Engine & Idempotență):** Jobul `alerts` (`python -m app.cli alerts` și scheduler) generează corect toate cele 6 familii de alerte fără niciun apel LLM, iar rularea repetată pe aceleași date creează **`0` duplicate** datorită `uq_market_alerts_event_key`.
- **`AC-3.5` (UI `/alerts`, `/watchlist`, Sidebar `G L` & `/analiza`):** Toate rutele `GET` (`/alerts`, `/watchlist`, `/watchlist/{symbol}`, `/analiza/{symbol}`, `/api/status/summary`) fac **0 apeluri de rețea** și **0 scrieri DB**; compatibilitatea cu vechile `POST /watchlist` și `POST /watchlist/toggle` este 100% păstrată; `test_i18n_coverage.py` trece integral.
- **`AC-3.6` (Invarianți Globali & Git):** `python -m pytest -q` trece 100% într-un singur proces cu **0 warnings** și **0 apeluri de rețea**, `ticker-precision` și `quality` (pe copie temporară!) fără regresii, `data/app.db*` complet neatinsă (SHA-256 identic), commit curat pe branch-ul `cycle-3-thesis-alerts` și raport complet în `docs/workflow/DEV_REPORT.md`.

---

## 3.4 Specificație Detaliată pentru SUB-CICLUL 3.1 (ACTIV) — `WP-09.1: Remediere Constatări QA Ciclul 3`

### Context & Decizii de Arbitraj Arhitect (pe baza auditului QA pe `8ff13e7..d968464`)

QA (`Claude Sonnet 5.6`) a validat `AC-3.1`, `AC-3.2`, `AC-3.3`, `AC-3.5`, `AC-3.6` ca `PASS` (`968 passed, 0 warnings`, migrare `0014` idempotentă, 0 scrieri pe GET, 0 vulnerabilități XSS/CSRF/SSRF), dar a respins `AC-3.4` (`FAIL_NEEDS_FIX`) din cauza unui defect real **`P1` (`QA-3.1`)**, confirmat prin reproducere directă de Arhitect, plus 3 constatări **`P2` (`QA-3.2`..`QA-3.4`)** și 10 note **`P3` (`QA-3.5`..`QA-3.14`)**.

1. **Decizie Arhitect pe `QA-3.1` (`P1`) + `QA-3.5` (`P3`):** Se adoptă modelul cu **proveniență explicită pe fiecare metrică și perioadă reîmprospătată** în `verified_overlay.overlay()`, cu interzicerea scrierii în `verified` a prețului fără dată (`PricePoint(val, None)`) și cu alinierea afișării regulilor pe `/watchlist/{symbol}` (`thesis_views._rules_view`) la aceeași verificare `is_current()`.
2. **Decizie Arhitect pe cheile `insider:cluster` și `insider:exec`:** **Se păstrează formatul actual din plan** (`insider:cluster:{symbol}:{cluster['end']}` și `insider:exec:{symbol}:{last['date']}`). Spre deosebire de `QA-3.2` (unde alerta de vânzări se repeta la simpla trecere a timpului fără nicio depunere nouă), fiecare achiziție nouă pe piața deschisă (Form 4 cod `P`) a unui executiv sau care extinde un cluster de ≥ 3 insideri este un eveniment SEC nou, rar și cu semnal ridicat.
3. **Triajul `P2` / `P3`:**
   - **Intră în Sub-ciclul 3.1:** `QA-3.1` (`P1`), `QA-3.2` (`P2`), `QA-3.3` (`P2`), `QA-3.4` (`P2`), plus `P3`-urile locale cu risc minim pe fișierele deja deschise: `QA-3.5`, `QA-3.6`, `QA-3.7a`, `QA-3.8`, `QA-3.9`, `QA-3.14`. (`QA-3.11` a fost remediat direct de Arhitect în `docs/ARHITECTURA.md`, iar `QA-3.12` se închide prin noul `DEV_REPORT.md`.)
   - **Amânate explicit pentru Ciclul 5 (`WP-14 — Polish & Ops`):** `QA-3.7b/c` (afișarea datei prețului vechi în jurnal), `QA-3.10` (traducerile preexistente `"Pret"` / `"Notes"` / `"Update"` din `dashboard.json`) și `QA-3.13` (redirectul generic `/admin/{job}/now` fără JS din `routes/admin.py`).

---

### Sarcini Exacte de Remediere pentru DEV (pe branch-ul `cycle-3-thesis-alerts`)

#### Task 3.1.1 — Proveniență Exactă pe Metrică/Perioadă & Guard pe Preț Fără Dată (`QA-3.1` + `QA-3.5`)
- **Fișiere vizate:** `app/services/verified_overlay.py`, `app/services/alert_types.py`, `app/services/analysis/watch.py`, `app/services/alert_detectors.py`, `app/web/thesis_views.py`, `app/locales/ro/thesis.json`, `tests/test_verified_overlay.py`, `tests/test_alerts.py`, `tests/test_thesis.py`.
- **Design tehnic obligatoriu:**
  1. **Interzicerea prețului fără dată (`S5`):** În `verified_overlay.overlay()`, un `PricePoint` cu `price.as_of is None` (fallback din `tickers.current_price`) **nu se scrie niciodată** în `valuation["price_usd"]` și nu primește dată! Un `PricePoint` cu `price.as_of is not None` se scrie când `analysed_on is None or price.as_of >= analysed_on or valuation.get("price_usd") is None` și înregistrează data efectivă `price.as_of`.
  2. **Proveniență atașată rezultatului `overlay()` (`OverlayDict(dict)`):**
     - `overlay(verified, snapshot, price, analysed_on)` întoarce o subclasă ușoară de `dict` (ex. `OverlayDict(dict)`, 100% compatibilă cu `isinstance(..., dict)` și cu apelurile existente `SymbolContext(..., verified=overlay(...))`, inclusiv blocul de reproducere din `QA_REPORT.md` §3!), purtând:
       - `metric_dates: dict[str, date]` — populat inițial cu `analysed_on` **doar** când `analysed_on is not None` și **doar** pentru metricile din `watch.METRIC_KEYS` care au efectiv o valoare non-`None` în `verified`-ul de bază (ex. în `S5`, dacă analiza de azi are `verified = {}`, `price_usd` **nu** intră în `metric_dates`!);
       - `period_dates: dict[str, date]` — populat inițial cu `analysed_on` (dacă `analysed_on is not None`) pentru fiecare cheie de perioadă (`"FY26"`, `"FY27"`, etc.) prezentă în `verified["eps_estimate_revisions"]`.
     - La suprapunerea `snapshot` (`snapshot is not None` și `analysed_on is None or snapshot.as_of_date >= analysed_on`):
       - Fiecare câmp scalar din `snapshot` (`pe_forward`, `ev_ebitda`, `gross_margin_ttm_pct`, `operating_margin_ttm_pct`, `revenue_growth_yoy_pct`, `current_ratio`) actualizează `metric_dates[metric] = snapshot.as_of_date` **numai dacă valoarea din `snapshot` nu a fost `None` și a fost scrisă efectiv** (`S1`);
       - În `_revisions()`: **numai** etichetele de an fiscal scrise efectiv din `snapshot` primesc `period_dates[label] = snapshot.as_of_date`. Dacă anul fiscal s-a schimbat (`S2`), moneda diferă la un ADR (`S3`), sau lipsește `trend` (`S4`), perioadele nescrise păstrează `analysed_on` (sau nimic dacă `analysed_on is None`). Pentru `eps_rev_30d_pct` cu perioada `"latest"` / `None`, data efectivă este `period_dates.get(first_key)` pentru prima cheie din `eps_estimate_revisions` (exact rândul pe care îl evaluează `watch.metric_value`!).
  3. **Potrivire metrică/perioadă în `watch.py` și `SymbolContext.is_current()`:**
     - `watch.check_predicate` și `watch.check_watch` atașează pe rezultatul fiecărui item evaluat `"matched_metric"` și `"matched_period"` (inclusiv când un item textual legacy din raport potrivește reviziile sau o metrică prin `_revisions` / `_metric`).
     - `SymbolContext.is_current(metric: str | None, period: str | None = None) -> bool` citește data efectivă din `self.verified` (`OverlayDict`), aplicând `STALE_DAYS = 14` pentru `MARKET_METRICS` și `REPORTED_DAYS = 100` pentru metricile raportate periodic. Dacă într-un test unitar izolat `self.verified` este un `dict` simplu (netrecut prin `overlay()`), fallback-ul nu creditează niciodată `self.snapshot.as_of_date` (folosește `self.price.as_of` doar pentru `price_usd` când e datat și mai nou, respectiv `self.analysed_on` doar dacă metrica există în `self.verified`).
     - `alert_detectors._met` apelează `ctx.is_current(item.get("matched_metric") or _predicate(item).get("metric_key"), item.get("matched_period") or _predicate(item).get("period"))`.
  4. **Alinierea UI pe `/watchlist/{symbol}` (`QA-3.5`):**
     - În `app/web/thesis_views.py` (`_rules_view(ctx)`), dacă o regulă are `state["status"] in ("met", "not_met")`, dar `not ctx.is_current(rule["metric_key"], rule.get("period"))`, starea afișată devine `"stale"` cu eticheta `_("stale data")` (tradusă `"date vechi"` în `app/locales/ro/thesis.json`), astfel încât pagina tezei să nu mai afișeze `"met now"` pe cifre expirate de 200 de zile.
  5. **Corectarea `tests/test_alerts.py:185` + Testele `S0`–`S5`:**
     - În `test_an_old_number_meets_no_rule()` (`tests/test_alerts.py`), helperul `met()` trebuie să treacă `verified` prin `overlay(VERIFIED, snapshot, price, analysed_on)`: linia 185 cu `FundamentalsSnapshot(symbol="MU", as_of_date=TODAY)` **fără** `gross_margin` trebuie să dea `False` (`not met(...)`), iar un `FundamentalsSnapshot(symbol="MU", as_of_date=TODAY, gross_margin=0.65)` trebuie să dea `True`.
     - Adaugă teste explicite pentru **toate cele 6 scenarii `S0`–`S5`** din `QA_REPORT.md` §3 (atât pentru regulile proprii ale tezei, cât și pentru pragurile din raportul AI și pentru afișarea `"stale data"` în `thesis_views`).

#### Task 3.1.2 — Eliminarea Re-Alertării la Îmbătrânirea Ferestrei de 90 Zile la `insider:sales` (`QA-3.2`)
- **Fișiere vizate:** `app/services/alert_detectors.py`, `app/services/alerts.py`, `tests/test_alerts.py`.
- **Design tehnic obligatoriu:**
  1. Păstrează `alert_detectors.py` 100% funcție pură (fără acces la DB): adaugă parametrul keyword opțional `covered_sales_until: str | None = None` la `insider_events(symbol, view, today, *, covered_sales_until=None)` și `_sales(...)`.
  2. La emiterea unui `AlertDraft` pentru totalul vânzărilor (`insider:sales:{symbol}:{largest['date']}`), include în `params` și `"latest_date": max(r["date"] for r in unplanned)` (salvat automat în `detail_json`).
  3. Când `covered_sales_until is not None`, `_sales()` emite o alertă `insider:sales` **numai dacă** vânzările neplanificate cu `r["date"] > covered_sales_until` însumează cel puțin `EXECUTIVE_BUY_USD` (`$100,000`). Astfel:
     - ieșirea celei mai mari vânzări din fereastra de 90 de zile **fără depuneri noi** (`QA-3.2`: `new_sales_usd == 0`) produce **0 alerte**;
     - o vânzare minoră ulterioară (`$1,000`, „a small one later is not news”) nu declanșează o alertă nouă nici după ieșirea vârfului anterior din fereastră;
     - un nou val real de vânzări discreționare (`>= $100,000` după `covered_sales_until`, cu totalul pe 90z `> $5,000,000` și `0` cumpărări) emite normal alerta.
  4. În `app/services/alerts.py`, încarcă într-o singură interogare batch (fără N+1!) pentru simbolurile urmărite ultima dată acoperită din rândurile `MarketAlert` existente cu `event_key LIKE 'insider:sales:%'` (`max` peste `detail_json.params.latest_date` sau sufixul `<YYYY-MM-DD>` al `event_key` pentru rândurile existente) și transmite `covered_sales_until` către `det.insider_events(...)`.
  5. Adaugă în `tests/test_alerts.py` testul exact de regresie `QA-3.2` (vânzări de \$4.0M la `-80z`, \$3.0M la `-20z`, \$2.5M la `-10z` → 1 alertă azi; rulat din nou peste 11 zile fără depuneri noi → **0 alerte noi**; rulat cu o vânzare nouă de \$500k peste 15 zile → 1 alertă nouă).

#### Task 3.1.3 — Repararea Testului de Ponderi Vechi (`QA-3.3`) & Testele de Graniță Anti-Mutanți (`QA-3.4`)
- **Fișiere vizate:** `tests/test_thesis.py`, `tests/test_alerts.py`, `tests/test_watch.py` (sau modulul existent care testează `watch.py`).
- **Cerințe exacte:**
  1. **`QA-3.3` (`tests/test_thesis.py:352-358`):** În `test_weights_saved_before_the_new_factors_leave_them_at_zero`, scrie în `settings_kv` **doar cele 4 chei v1** (`KEY_WEIGHT_TREND`, `KEY_WEIGHT_SENTIMENT`, `KEY_WEIGHT_FUTURE`, `KEY_WEIGHT_MOMENTUM`) prin `kv.set_raw`, fără `save_scoring_weights` (care scria și cheile v2), astfel încât ramura `saved_before_v2` din `runtime_settings.py:117-120` să fie efectiv testată.
  2. **`QA-3.4` (omorârea tuturor celor 6 mutanți rămași):**
     - cumpărare executiv de `$99,999` → `0` alerte (`$100,000` → `1` alertă);
     - total vânzări discreționare de exact `$5,000,000` → `0` alerte (`$5,000,001` → `1` alertă);
     - vânzare individuală de exact `20.0%` din deținere → `0` alerte (`20.1%` → `1` alertă);
     - vânzări mari cu `planned=None` (plan necunoscut) → excluse din totalul discreționar (`0` alerte);
     - schimbarea procentuală a unui EPS negativ în `watch.py`: de la `-2.0` la `-1.0` este **`+50.0%`** (îmbunătățire), iar de la `-1.0` la `-2.0` este **`-100.0%`** (adâncirea pierderii).

#### Task 3.1.4 — P3 Hardening Local (`QA-3.6`, `QA-3.7a`, `QA-3.8`, `QA-3.9`, `QA-3.14`)
- **Fișiere vizate:** `app/web/routes/alerts.py`, `app/web/routes/watchlist.py`, `app/services/thesis.py`, `app/web/templates/thesis.html`, `app/web/templates/alerts.html`, `app/web/templates/partials/alert_row.html` (sau `routes/alerts.py`), plus testele aferente în `tests/test_thesis.py` și `tests/test_alert_center.py`.
- **Cerințe exacte:**
  1. **`QA-3.6`:** Adaugă `Path(..., ge=1, le=2**63 - 1)` pe `alert_id` în `app/web/routes/alerts.py` și pe `entry_id` în `app/web/routes/watchlist.py`, astfel încât ID-uri peste `int64` să întoarcă `422` (nu `500 OverflowError`).
  2. **`QA-3.7a`:** În `app/services/thesis.py` (`add_journal_entry`), când apelantul/utilizatorul furnizează manual `price_at_entry` (câmp nevid), lasă `spy_price_at_entry = None` (întrucât data achiziției istorice nu e cunoscută, excesul față de SPY-ul de azi ar fi înșelător; când prețul acțiunii este preluat automat, `spy_price_at_entry` se populează identic ca până acum).
  3. **`QA-3.8`:** În `app/services/thesis.py` (`_clean_text` / validarea textelor), normalizează `\r\n` → `\n` înainte de verificarea lungimii `MAX_TEXT = 20_000`.
  4. **`QA-3.9`:** În `app/web/templates/thesis.html`, dezactivează și golește câmpul `period` din formularul de adăugare a unei reguli atunci când metrica selectată nu suportă perioadă fiscală (adică nu este în `QUARTER_METRICS + YEAR_METRICS`), cu un `placeholder` / `title` clar; păstrează comportamentul tolerant din `thesis_rules.py` astfel încât `test_rules_are_checked_normalized_and_kept_once` să rămână valid.
  5. **`QA-3.14`:** Pe `/alerts`, la acțiunile HTMX `POST /alerts/{id}/read` și `POST /alerts/{id}/dismiss`, actualizează și linia de sumar (`X of Y alerts shown, Z unread in all` — ex. prin `hx-swap-oob="true"` pe elementul de sumar sau reîmprospătare ușoară la evenimentul `alerts-changed`).

---

### 3.5 Criterii de Acceptare (`AC`) pentru Sub-ciclul 3.1 (Verificate la Gate)

- **`AC-3.1.1` (`QA-3.1` + `QA-3.5` închise):** Toate cele 6 scenarii `S0`–`S5` din `QA_REPORT.md` §3 produc **`0` alerte** (atât pe reguli proprii, cât și pe praguri din raport); `tests/test_alerts.py:185` este corectat; `/watchlist/{symbol}` afișează `"stale data"` / `"date vechi"` (nu `"met now"`) pentru cifre expirate; cifrele efectiv reîmprospătate de `snapshot` sau `price` datat continuă să funcționeze identic.
- **`AC-3.1.2` (`QA-3.2` închis):** Ieșirea din fereastra de 90 de zile a celei mai mari vânzări fără depuneri noi (sau urmată doar de o vânzare nesemnificativă `< $100k`) produce **`0` alerte noi** `insider:sales`, iar `alert_detectors.py` rămâne modul pur fără acces la DB.
- **`AC-3.1.3` (`QA-3.3` + `QA-3.4` închise):** `test_weights_saved_before_the_new_factors_leave_them_at_zero` scrie doar cele 4 chei v1 cu `kv.set_raw`, iar toți cei 7 mutanți semnalați de QA în `QA-3.3` / `QA-3.4` pică suita de teste.
- **`AC-3.1.4` (`P3` selectate închise):** `QA-3.6` (`422` pe ID `10^30`), `QA-3.7a` (`spy_price_at_entry = None` la preț manual), `QA-3.8` (`\r\n` normalizat înainte de `MAX_TEXT`), `QA-3.9` (câmp `period` dezactivat pe metrici fără perioadă în `thesis.html`) și `QA-3.14` (sumarul `/alerts` actualizat la HTMX `read`/`dismiss`) au teste verzi și `test_i18n_coverage.py` trece 100%.
- **`AC-3.1.5` (Invarianți Globali & Git):** `python -m pytest -q` verde cu **`0` warnings** și **`0` apeluri de rețea**; **toate** fișierele `.py` din `app/` au **`< 400` de linii**; `data/app.db*` este **100% neatinsă** (SHA-256 identic: `FCB34D43...`); commit curat & push pe branch-ul `cycle-3-thesis-alerts` (fără merge în `main` înainte de re-auditul QA!) și raport complet în `docs/workflow/DEV_REPORT.md`.

---

## 3.6 Specificație Detaliată pentru SUB-CICLUL 3.2 (ACTIV) — `WP-09.2: Remediere QA-3.15..3.18 & Teste Anti-Mutanți QA-3.23`

### Context & Decizii de Arbitraj Arhitect (după re-auditul Sub-ciclului 3.1 pe `6220c9c..acb313a`)

Sub-ciclul 3.1 (`9df22ce` / `acb313a`, `996 passed, 0 warnings`) a închis integral `QA-3.1` (`S0`–`S5`), `QA-3.2` (fereastra care îmbătrânește fără depuneri noi), `QA-3.3`, `QA-3.4` și `P3`-urile selectate (`QA-3.5`, `QA-3.6`, `QA-3.7a`, `QA-3.8`, `QA-3.9`, `QA-3.14`). **Arhitectul ratifică oficial** și decizia DEV din `3.1` de a data tabelele de estimări Yahoo cu `tables_at` (când există în `notes_json` din `keep_last_tables`) în `verified_overlay._tables_day`.

Re-auditul QA pe `acb313a` a identificat însă o contradicție reală în specificația `Task 3.1.2` (`QA-3.15`, `P1`) și 4 constatări `P2` (`QA-3.16`, `QA-3.17`, `QA-3.18`, `QA-3.23`), toate verificate și reproduse direct în cod de Arhitect:

1. **Decizie Arhitect pe `QA-3.15` (`P1` — cheia alertei `insider:sales`):**
   - Păstrarea cheii vechi `insider:sales:{symbol}:{largest['date']}` (pct. 2 din `Task 3.1.2`) bloca prin `ON CONFLICT DO NOTHING` orice val nou real de vânzări discreționare (`>= $100,000`, pct. 3) cât timp o vânzare mai veche și mai mare rămânea în fereastra de 90 de zile (`3.15a`, `3.15b`).
   - **Noua cheie canonică pentru totalul vânzărilor:** **`insider:sales:{symbol}:{latest_seen}`**, unde `latest_seen = max(_seen_on(r) for r in unplanned)` este cea mai nouă dată de publicare (`filed`, cu fallback la `date`) dintre vânzările neplanificate din fereastră (identică cu `params["latest_date"]`).
2. **Decizie Arhitect pe `QA-3.16` (`P2` — pragul de noutate pe data depunerii `filed`):**
   - **DA:** atât `_sold_since(unplanned, covered_sales_until)`, cât și `latest_seen` folosesc **`_seen_on(row) = str(row.get("filed") or row["date"])`**. Astfel, un Form 4 de \$20M–\$50M tranzacționat cu 2–3 zile în urmă dar depus la SEC *după* alerta precedentă este recunoscut ca informație nouă (`3.16a`, `3.16b`), în timp ce apartenența la fereastra de 90 de zile rămâne pe data tranzacției (`r["date"] >= quarter.isoformat()`).
3. **Decizie Arhitect pe `QA-3.18` (`P2` — prospețimea sumei vânzărilor pe 90 de zile din analiză):**
   - **`14` zile (`STALE_DAYS = 14`):** `insider_discretionary_sell_90d_usd` se adaugă în `MARKET_METRICS` din `app/services/alert_types.py`. Este o sumă pe fereastră mobilă de 90 de zile (nu un raport trimestrial static); la 91–100 de zile niciuna dintre tranzacțiile însumate în analiză nu mai este în fereastră, iar vânzările curente Form 4 sunt oricum monitorizate zilnic de detectorul dedicat `insider`.
4. **Triajul pentru Sub-ciclul 3.2 vs. Backlog:**
   - **Intră în Sub-ciclul 3.2:** **`QA-3.15` (`P1`)**, **`QA-3.16` (`P2`)**, **`QA-3.17` (`P2`)**, **`QA-3.18` (`P2`)** și cele 4 teste anti-mutant din **`QA-3.23` (`P2`)**.
   - **Trec în backlog-ul Ciclului 5 (`WP-14 — Polish & Ops`):** `QA-3.19`..`QA-3.22` și `QA-3.24` (`P3`), alături de `QA-3.7b/c`, `QA-3.10` și `QA-3.13`.
5. **Independența modelelor la Gate-ul 3.2:**
   - Întrucât Sub-ciclul 3.1 a fost implementat și auditat de același model (`Claude Sonnet 5.6`), **DEV pe Sub-ciclul 3.2** va rula pe **`Claude Opus 5.6` (`High`)**, iar **re-auditul QA al Sub-ciclului 3.2 (Gate-ul final pentru tot Ciclul 3: `8ff13e7..HEAD` cu focus pe `acb313a..HEAD`)** se va executa **obligatoriu într-o sesiune nouă cu un model din alt laborator: `Gemini 4 Neon (High)`**.

---

### Sarcini Exacte de Remediere pentru DEV (pe branch-ul `cycle-3-thesis-alerts`)

#### Task 3.2.1 — Cheia `insider:sales` & Pragul de Noutate pe Data Depunerii (`QA-3.15` + `QA-3.16`)
- **Fișiere vizate:** `app/services/alert_detectors.py`, `tests/test_alerts.py`.
- **Design tehnic obligatoriu:**
  1. În `app/services/alert_detectors.py`, definește helperul pur:
     ```python
     def _seen_on(row: dict[str, Any]) -> str:
         return str(row.get("filed") or row["date"])
     ```
     *(Pe rândurile SEC din `form4.py`, `filed` este data depunerii `YYYY-MM-DD`; pe rândurile sintetice din teste sau fallback fără `filed`, revine la `row["date"]`.)*
  2. În `_sold_since(rows, covered)`: compară `_seen_on(r) > covered` (nu `r["date"] > covered`), păstrând pragul `>= EXECUTIVE_BUY_USD` (`$100,000`).
  3. În `_sales(...)`:
     - filtrarea ferestrei de 90 de zile rămâne pe data tranzacției (`r["date"] >= quarter.isoformat()`);
     - când `total > MASSIVE_SALES_USD and _sold_since(unplanned, covered_sales_until)`:
       calculează `latest_seen = max(_seen_on(r) for r in unplanned)` și emite alerta cu cheia **`f"insider:sales:{symbol}:{latest_seen}"`** și `params={"value": _usd(total), "latest_date": latest_seen}` (actualizând și docstring-ul lui `_sales` și `insider_events`).
  4. În `tests/test_alerts.py`:
     - actualizează `test_large_sales_outside_a_plan` la noua cheie `insider:sales:MU:{_days(3)}` pentru `big` și verifică explicit că o vânzare ulterioară de `$1,000` cu `covered_sales_until=str(_days(40))` produce `[]`;
     - adaugă teste explicite pentru toate cele 4 scenarii din `QA_REPORT.md` §3 (`3.15a`: trei vânzări noi de \$5M sub un vârf vechi de \$6M; `3.15b`: o vânzare nouă de \$4M sub vârful de \$6M; `3.16a`: vânzare de \$20M tranzacționată înainte, depusă a doua zi; `3.16b`: vânzare de \$1,000 în ziua 0 urmată de \$50M depusă în ziua +2 cu dată de tranzacție mai veche) + cazul în care o depunere întârziată iese ulterior din fereastra de 90 de zile fără să re-alerteze pe tranzacțiile rămase deja acoperite.

#### Task 3.2.2 — Potrivire Doar pe Anii Fiscali la Reviziile EPS din Text (`QA-3.17`) & Prospețime 14 Zile la Vânzările pe 90 Zile (`QA-3.18`)
- **Fișiere vizate:** `app/services/analysis/watch.py`, `app/services/alert_types.py`, `tests/test_watch.py`, `tests/test_alert_freshness.py`.
- **Design tehnic obligatoriu:**
  1. **`QA-3.17` (`app/services/analysis/watch.py:118-123`):** În `watch._revisions(indicator, threshold, verified)`, atunci când indicatorul numește un an fiscal (`FY27`, fără trimestru `Q1..Q4`), caută cheia doar în **`fiscal_years(rows)`** (și nu potrivi un an fiscal dacă `_QUARTER_RE.search(indicator)` este prezent!), astfel încât într-un payload real cu ordinea `{"Q1 FY27": ..., "Q2 FY27": ..., "FY27": ..., "FY28": ...}` indicatorul `"EPS FY27 revisions"` să citească întotdeauna rândul anual `"FY27"`, niciodată trimestrul `"Q1 FY27"`.
  2. **`QA-3.18` (`app/services/alert_types.py:17`):** Adaugă `"insider_discretionary_sell_90d_usd"` în tuplul `MARKET_METRICS`, astfel încât limita de prospețime pentru această metrică să fie `STALE_DAYS` (`14` zile, nu `100` de zile).
  3. Adaugă teste dedicate în `tests/test_watch.py` (payload cu `"Q1 FY27"`, `"Q2 FY27"` înaintea lui `"FY27"`) și în `tests/test_alert_freshness.py` (`insider_discretionary_sell_90d_usd` la `14` zile → actuală, la `15` zile și la `100` de zile → `False` / `"stale"`).

#### Task 3.2.3 — Închiderea Golurilor de Testare Anti-Mutanți (`QA-3.23`)
- **Fișiere vizate:** `tests/test_alert_freshness.py`, `tests/test_thesis.py`, `tests/test_alerts.py`.
- **Adaugă cele 4 teste care opresc mutanții semnalați în `QA-3.23`:**
  1. **`QA-3.23a` (anul fiscal numit în `is_current`):** Când o analiză veche de 200 de zile conține `FY27` și `FY28` în `eps_estimate_revisions`, iar snapshot-ul de azi reîmprospătează doar `FY27` (ex. `0y`, fără `+1y` în `trend`), o regulă cu `period="FY28"` nu dă alertă (`[]`) și apare ca `"stale"` în `_rules_view`, în timp ce o regulă cu `period="FY27"` este proaspătă.
  2. **`QA-3.23b` (`not_met` pe date vechi în UI):** O regulă a cărei condiție este **neîndeplinită** (`status == "not_met"`) pe o analiză veche de 200 de zile apare în `_rules_view` (și pe `/watchlist/{symbol}`) ca **`"stale"` (`"stale data"` / `"date vechi"`)**, nu ca `"not_met"`.
  3. **`QA-3.23c` (`max` peste mai multe alerte în `covered_sales`):** Când în `market_alerts` există mai multe rânduri `insider:sales:MU:*` (inclusiv când rândul cu data mai veche este inserat *după* rândul cu data mai nouă), `alerts.covered_sales()` întoarce data **maximă**, nu data ultimului rând citit.
  4. **`QA-3.23d` (alertele ascunse rămân acoperite în `covered_sales`):** După ce utilizatorul ascunde (`dismiss_alert` / `is_dismissed=True`) o alertă `insider:sales:MU:*`, o rulare ulterioară a `run_alerts` fără vânzări noi ≥ \$100k (inclusiv după ce o vânzare veche iese din fereastra de 90 de zile) produce **`0` alerte noi**.

---

### 3.7 Criterii de Acceptare (`AC`) pentru Sub-ciclul 3.2 (Verificate la Gate-ul Cross-Model `Gemini 4 Neon`)

- **`AC-3.2.1` (`QA-3.15` + `QA-3.16` închise):** Blocul de reproducere din `QA_REPORT.md` §3 produce alertele așteptate pe valurile noi și pe depunerile întârziate (`3.15a` în zilele `0, 10, 11, 12` și tăcere în ziua `81`; `3.15b` în zilele `0, 10`; `3.16a` în zilele `0, 1`; `3.16b` în zilele `0, 2`), în timp ce îmbătrânirea ferestrei fără depuneri noi și vânzările minore (`$1,000`) rămân la `0` alerte.
- **`AC-3.2.2` (`QA-3.17` + `QA-3.18` închise):** În blocul de reproducere, `3.17` citește rândul anual `FY27` (`not_met`, `+80.0`, `FY27`, nu `Q1 FY27`), iar `3.18` întoarce `False` la `15` și la `100` de zile (`True` la `14` zile).
- **`AC-3.2.3` (`QA-3.23` închis):** Toate cele 4 teste anti-mutant (`3.23a`, `3.23b`, `3.23c`, `3.23d`) există și pică dacă se aplică mutanții corespunzători.
- **`AC-3.2.4` (Invarianți Globali & Git):** `python -m pytest -q` trece 100% cu **`0` warnings** și **`0` apeluri de rețea**; `python -m app.cli ticker-precision` fără regresii; toate fișierele `.py` din `app/` au **`< 400` de linii**; `data/app.db*` are exact aceleași hash-uri SHA-256 (`FCB34D43...`); commit curat și `git push origin cycle-3-thesis-alerts` (fără merge în `main` înainte de auditul independent `Gemini 4 Neon`!).

---

## 3.8 Specificație Detaliată pentru SUB-CICLUL 3.3 (ACTIV) — `WP-09.3: Remediere QA-3.26 & QA-3.29`

### Context & Decizii de Arbitraj Arhitect (după auditul Sub-ciclului 3.2 pe `e221257..fd1de4c`, cod `4c51a15`)

Conform ștafetei stricte **`ARHITECT → DEV → QA → ARHITECT`** și pentru că Gate-ul Ciclului 3 nu a fost încă auditat independent de `Gemini 4 Neon` (`main` rămâne la `8ff13e7`), închidem acum curat `QA-3.26` și `QA-3.29` în **Sub-ciclul 3.3** pe `cycle-3-thesis-alerts`, după care **DEV** va genera promptul de QA pentru **`Gemini 4 Neon (High)` într-o sesiune nouă**:

1. **`QA-3.26` (`P2` — predicat structurat din raport pe un trimestru absent din tabelul de estimări):** **Intră acum în Sub-ciclul 3.3** (`Task 3.3.1`), ca Ciclul 3 să nu lase datorie în `watch.py`.
2. **`QA-3.25` (`P2` — granularitate pe zi de depunere `filed` la alerta agregată `insider:sales`):** **Rămâne limită arhitecturală acceptată și documentată** în `docs/ARHITECTURA.md` §5 (cel mult o alertă agregată `insider:sales` pe simbol și zi de depunere; alertele individuale `> 20%` din deținere rămân active, iar suma intră în totalul următoarei zile de depunere).
3. **`QA-3.29` (`P3` — testul cheii vechi devenit redundant în `3.2` + 4 cazuri de graniță anti-mutant):** **Intră acum în Sub-ciclul 3.3** (`Task 3.3.2`) împreună cu `QA-3.26`.
4. **Backlog Ciclul 5 (`WP-14 — Polish & Ops`):** `QA-3.27` (limita preexistentă `FILING_LIMIT = 80` Form 4), `QA-3.28` (formulări libere în praguri textuale fără predicat) și scrollul orizontal preexistent pe `an-table` la `375 px` în `/analiza/{symbol}`, alături de `QA-3.7b/c`, `QA-3.10`, `QA-3.13`, `QA-3.19`–`QA-3.22`, `QA-3.24`. (`docs/CERINTE.md:199` a fost actualizat la `1024+` teste.)

---

### Sarcini Exacte de Remediere pentru DEV (pe branch-ul `cycle-3-thesis-alerts`)

#### Task 3.3.1 — Trimestru Absent din Tabelul de Estimări în Predicatele Structurate (`QA-3.26`)
- **Fișiere vizate:** `app/services/analysis/watch.py` (`_period_row` la liniile `199–207` și `_period_read` la liniile `252–260`), `tests/test_watch.py`.
- **Design tehnic obligatoriu:**
  1. În `_period_row(rows, period, offset)`:
     - dacă `period` există direct în `rows` (sau numește un trimestru `_QUARTER_RE` prezent în `rows` cu altă spațiere/casse, ex. `"q2 fy27"` vs `"Q2 FY27"`), întoarce rândul acelui trimestru;
     - dacă `period` numește un trimestru (`_QUARTER_RE.search(period or "")` sau `_ANY_QUARTER_RE.search(period or "")`) care **nu există** în `rows`, întoarce **`None`** (exact ca la un an fiscal absent — niciodată `rows[years[offset]]`!).
  2. În `_period_read(key, verified, period)`:
     - pentru `eps_rev_30d_pct` (și consistent pentru `eps_consensus_0y` / `eps_consensus_1y`), dacă `period` numește un trimestru absent din tabel, nu raporta anul fiscal (`FY27`) ca `matched_period` (întoarce `None`, iar `check_predicate` va da `status = "unknown"`, `value = None`).
  3. În `tests/test_watch.py`: adaugă teste pentru `eps_rev_30d_pct`, `eps_consensus_0y` și `eps_consensus_1y` cu `period="Q3 FY27"` pe un tabel care conține `Q1 FY27`, `Q2 FY27`, `FY27` (`status == "unknown"`, `value is None`), precum și cu `period="Q2 FY27"` prezent în tabel (`status == "met"` / `"not_met"` pe cifra trimestrului `Q2 FY27`).

#### Task 3.3.2 — Repararea Testului Cheii Vechi & Aserțiuni Anti-Mutanți (`QA-3.29`)
- **Fișiere vizate:** `tests/test_alerts.py`, `tests/test_watch.py`.
- **Cerințe exacte:**
  1. În `tests/test_alerts.py` (`test_an_alert_saved_without_its_latest_sale_counts_from_its_key`): rulează și cu o vânzare minoră ulterioară (`[*WAVE, _row("sell", 1_000, -12, planned=False)]` la ziua `13`, ca în `3.23d`), astfel încât cheia candidată (`_days(-12)`) să fie diferită de cheia semănată (`_days(10)`), iar ștergerea fallback-ului pe sufixul `event_key` din `_latest_sale` să pice efectiv testul (`0` alerte noi așteptate).
  2. Adaugă cele 4 aserțiuni de graniță din `QA-3.29`:
     - în `tests/test_alerts.py`: după o alertă `insider:sales` deja acoperită, vânzări neplanificate noi de exact `$100,000` (`EXECUTIVE_BUY_USD`) emit `1` alertă nouă, iar de `$99,999` emit `0` (omoară mutantul `>` în loc de `>=` în `_sold_since`);
     - în `tests/test_alerts.py`: o alertă individuală pe persoană `insider:sale:MU:<dată mai nouă>:Doe Jane` salvată în `market_alerts` este ignorată de `alerts.covered_sales()` și nu blochează alerta pe total `insider:sales:`;
     - în `tests/test_watch.py`: `"EPS Q1 FY28 revisions"` nu potrivește `"Q1 FY27"` (anul trimestrului este comparat, nu doar numărul trimestrului), iar anul pe 4 cifre (`"Q1 FY2027"`) potrivește `"Q1 FY27"`.

---

### 3.9 Criterii de Acceptare (`AC`) pentru Sub-ciclul 3.3 & Ștafeta către QA (`Gemini 4 Neon`)

- **`AC-3.3.1` (`QA-3.26` închis):** Cazurile `3.26` din `QA_REPORT.md` §4 întorc `status == "unknown"` și `value is None` (nicio alertă falsă pe anul fiscal când predicatul cere un trimestru absent).
- **`AC-3.3.2` (`QA-3.29` închis):** Toți cei 5 mutanți din `QA-3.29` (inclusiv fallback-ul pe sufixul cheii vechi fără `detail_json`) sunt opriți de teste.
- **`AC-3.3.3` (Invarianți Globali, Git & Ștafetă către QA `Gemini 4 Neon`):** `python -m pytest -q` într-un singur proces trece 100% cu **`0` warnings** și **`0` rețea**; toate fișierele `.py` din `app/` au **`< 400` de linii**; `data/app.db*` are exact aceleași SHA-256 (`FCB34D43...`); commit curat și `git push origin cycle-3-thesis-alerts` (fără merge în `main`!), completarea `docs/workflow/DEV_REPORT.md` și **emiterea de către DEV la final a promptului gata de lipit pentru QA într-o sesiune nouă `Gemini 4 Neon (High)`** (audit final pe tot Ciclul 3 `8ff13e7..HEAD`).

---

## 3.10 Specificație Detaliată pentru SUB-CICLUL 3.4 (ACTIV) — `WP-09.4: Remediere QA-3.30..3.36 & Pregătire Gate Final`

### Context, Condiție de Gate & Instrucțiune Post-Merge (`db-upgrade`)

Sub-ciclul 3.3 (`dc299b4` / `bee7677`, `1068 passed, 0 warnings`) a închis integral `AC-3.3.1`–`AC-3.3.3` (`QA-3.26` și `QA-3.29`). Auditul extins de pe `bee7677` (rulat încă pe `Claude Sonnet 5.6`, deci **condiția de Gate independent cross-lab NU este încă îndeplinită**) a scos la iveală câteva defecte preexistente scăpate de turele anterioare, toate reproduse direct de Arhitect pe cod:

> **Reguli de Gate & Migrare Bază Reală (obligatorii):**
> 1. **Înainte de orice merge în `main` (`8ff13e7`)**, este obligatoriu **auditul QA independent cu `Gemini 4 Neon (High)` într-o sesiune nouă** (sau **renunțarea explicită a utilizatorului** la această condiție).
> 2. **Baza de date reală `data/app.db` este încă la versiunea Alembic `0013`:** testele și auditurile nu o ating; **după** merge-ul Ciclului 3 în `main`, utilizatorul va rula cu aplicația oprită `python -m app.cli db-upgrade` (care creează automat backup-ul dedicat în `data/backups/` și aplică migrarea `0014_thesis_and_alerts`).

### Arbitraj Arhitect pe Constatările `QA-3.30` .. `QA-3.46` & Observația `Host`

1. **`QA-3.30` (`P1` — păstrat ca `P1`, intră în `Task 3.4.1`):** Condiție de cursă reală pe `POST /watchlist/{symbol}/rules` (`[303, 303]`, o regulă pierdută din două) și pe prima salvare dublă `POST /watchlist/NEW/thesis` (`[303, 500]`). Avem deja `begin_immediate(db)` în `app/db/session.py:63`; serializarea citirii+scrierii în rutele `POST /watchlist/{symbol}/*` sub `begin_immediate(db)` elimină curat atât pierderea regulii, cât și eroarea `500`.
2. **`QA-3.32` (`P2` — intră în `Task 3.4.2`):** Alertă falsă reală pe `SMCI` (`"Net Debt"` / `"Decrease from $2.3 billion"` → `met` pe `$2.27B` chiar pe cifrele raportului din 23.11 care rotunjise `2.266B` la `2.3B`). Expresiile fără prag țintă (`"decrease/increase/drop/rise/scădere/creștere ... from / de la <X>"`) devin `"unknown"`.
3. **`QA-3.31` & `QA-3.33` (`P2`), plus `QA-3.38` & `QA-3.39` (`P3`, în același fișier `watch.py` / `test_watch.py` — intră în `Task 3.4.2`):**
   - `3.31`: pe metricile trimestriale (`eps_actual_quarter`, `revenue_quarter`, `gross_margin_quarter`), orice perioadă diferită de gol / `"latest"` care nu este un trimestru recunoscut întoarce `unknown` (`None`), nu ultimul trimestru raportat; iar `_ANY_QUARTER_RE` acoperă și formele lipite / în cuvinte (`FY27Q3`, `3QFY27`, `FQ3`, `first..fourth quarter`, `primul..al patrulea trimestru`, `trim. 1..4`);
   - `3.33`: în `watch._revisions`, comparația în dolari cu consensul EPS cere explicit `$` sau `USD` (nu numere de revizii ca `">5 downward revisions vs <3 upward"` → `unknown`), iar pragurile procentuale (`"downward revisions of more than 10%"`) compară magnitudinea procentului (`change < -10%`), nu doar semnul;
   - `3.38` & `3.39`: `_period_key` normalizează și formele `"fy27"`, `"FY 27"`, `"FY'27"`, `"FY2027"` către cheia anuală din tabel, iar cele 2 aserțiuni anti-mutant din `3.38` se adaugă în `tests/test_watch.py`.
   - *(Atenție la `Q-10`: `app/services/analysis/watch.py` are `360` de linii; păstrează-l strict `< 400` linii sau extrage parsarea textuală într-un helper mic `watch_text.py` dacă se apropie de `390`!)*
4. **`QA-3.34` & `QA-3.35` (`P2` — intră în `Task 3.4.3`):**
   - `3.34`: în `thesis._benchmark` (și la calculul curent din `journal_entries`), închiderea `SPY` se asociază doar cu un preț datat al acțiunii (`price.as_of is not None`) și doar dacă `abs((price.as_of - spy.as_of).days) <= 5` zile calendaristice (`MAX_BENCHMARK_LAG_DAYS = 5`, acoperind weekenduri/sărbători și refuzând un `SPY` vechi de 30 de zile → `None`);
   - `3.35`: simbolurile care au intrări în `ThesisJournalEntry` apar în `desk_rows()` (când nu e filtrat după un status de teză) și afișează `thesis_bar` pe `/analiza/{symbol}`, astfel încât jurnalul să nu devină niciodată orfan după ștergerea tezei sau scoaterea din watchlist.
5. **`QA-3.36` (`P2` — intră în `Task 3.4.4`):** `alert_detectors.revision_events` folosește `verified_overlay.tables_day(metrics, ctx.snapshot)` atât pentru verificarea de prospețime (`ctx.is_recent(read_on)`), cât și pentru luna din cheia `rev30d:{symbol}:{dir}:{read_on:%Y-%m}`.
6. **Amânate explicit în Backlog-ul Ciclului 5 (`WP-14 — Security & Ops Hardening`):**
   - **`QA-3.37` (`P2`):** schimbarea anului fiscal când EPS anual a variat cu `< 2%` (cere câmpul nou `nextFiscalYearEnd` în `fundamentals_extra.py` și `verified_data.py`, absent din snapshoturile și cele 28 de analize existente);
   - **`P3` `QA-3.40` – `QA-3.45` și restul micro-notelor `QA-3.46`** (numărul de teste din `docs/CERINTE.md:199` a fost actualizat acum de Arhitect);
   - **Observația `Host` header pe `GET` (protecție DNS rebinding citire locală):** validarea antetului `Host` față de `LOCAL_NAMES + extra_local_hosts + ("testserver",)` în middleware-ul HTTP global se va integra dedicat în `WP-14` (aplicația ascultă exclusiv pe `127.0.0.1`, iar toate mutațiile `POST/PUT/PATCH/DELETE` sunt deja protejate de `SameOriginMiddleware`).

---

### Sarcini Exacte de Remediere pentru DEV (pe branch-ul `cycle-3-thesis-alerts`)

#### Task 3.4.1 — Serializare Atomică `begin_immediate` pe Rutele `POST /watchlist/{symbol}/*` (`QA-3.30`)
- **Fișiere vizate:** `app/web/routes/watchlist.py`, `app/services/thesis.py`, `tests/test_thesis.py`.
- **Design tehnic obligatoriu:**
  1. În `app/web/routes/watchlist.py`, în rutele `thesis_save`, `thesis_rules`, `journal_add` și `journal_delete` (inclusiv ramura `action == "delete"` din `thesis_save`):
     - execută citirea stării curente (`saved = load_rules(...)` în `thesis_rules`!) și scrierea (`ensure_ticker`, `save_thesis`, `save_rules`, `add_journal_entry`, `delete_thesis`, `delete_journal_entry`) **în interiorul unui bloc `with begin_immediate(db):`** (din `app.db.session`), astfel încât SQLite să ia lock-ul de scriere *înainte* de citirea listei de reguli și înainte de verificarea existenței în `tickers` / `investment_theses`;
     - ajustează `_saved(...)` să nu mai facă un al doilea `db.commit()` redundant după ieșirea din `begin_immediate(db)`, iar la `ValueError` ieșirea prin excepție din `begin_immediate(db)` face automat `rollback()` înainte de `_refused(...)`.
  2. Adaugă în `tests/test_thesis.py` un test de concurență pe un fișier SQLite temporar (`tmp_path`, 0 atingere `data/app.db`!) cu `httpx.AsyncClient(transport=ASGITransport(app=app))` și `asyncio.gather`:
     - două cereri `POST /watchlist/MU/rules` cu reguli diferite trimise simultan → ambele `303` și **ambele reguli (`2`) rămân salvate**;
     - două cereri `POST /watchlist/NEW/thesis` pe un simbol nou trimise simultan → ambele `303` (**`0` răspunsuri `500`**).

#### Task 3.4.2 — Eliminarea Alertelor False în `watch.py` (`QA-3.31`, `QA-3.32`, `QA-3.33`, `QA-3.38`, `QA-3.39`)
- **Fișiere vizate:** `app/services/analysis/watch.py` *(sau + un sub-modul mic `app/services/analysis/watch_text.py` dacă `watch.py` s-ar apropia de `400` linii!)*, `tests/test_watch.py`.
- **Design tehnic obligatoriu:**
  1. **`QA-3.31` (perioade pe metrici trimestriale + forme de trimestre lipite/în cuvinte):**
     - În `metric_value` (și `_period_read`) pentru `quarterly = {"eps_actual_quarter", "revenue_quarter", "gross_margin_quarter"}`: **doar** când `not period or period == "latest"` se citește ultimul trimestru raportat (`history[-1]`). Dacă `period` este nevid și diferit de `"latest"`, trebuie să potrivească un trimestru recunoscut prin `_QUARTER_RE` (întorcând `(row, pending)` și perioada normalizată); orice altă scriere (`"FY27"`, `"FY27 Q1"`, `"1Q FY27"`, `"next quarter"`) întoarce `(None, unit, False)` și `matched_period = None` (`status = "unknown"`).
     - Lărgește `_ANY_QUARTER_RE` să includă și formele lipite / în cuvinte (`FY\s*'?\d{2,4}\s*Q[1-4]`, `[1-4]Q\s*FY`, `\bFQ[1-4]\b`, `\b(first|second|third|fourth)\s+quarter\b`, `\b(primul|al\s+doilea|al\s+treilea|al\s+patrulea)\s+trimestru\b`, `\btrim\.\s*[1-4]\b`), astfel încât nici pe metricile de estimări să nu cadă pe rândul anual.
  2. **`QA-3.32` (`"Decrease from $2.3 billion"` pe `SMCI` → `"unknown"`):**
     - În `watch._condition(threshold, unit)`, dacă singurul număr este precedat imediat de `"from"` / `"de la"` / `"fata de"` într-o formulare relativă (`decrease/increase/drop/rise/scadere/crestere ... from/de la <număr>`) fără un comparator de prag țintă distinct (`below`, `under`, `sub`, `above`, `over`, `peste`, `<`, `≤`, `>`, `≥`), întoarce `None` (`status = "unknown"`). Actualizează `tests/test_watch.py:27` (`"Decrease from $2.3 billion"` → `"unknown"` și adaugă `"below $2.3 billion"` → `"not_met"`).
  3. **`QA-3.33` (număr de revizii vs. nivel EPS în `$` și prag procentual la revizii din text):**
     - În `watch._revisions(indicator, threshold, verified)`:
       * ramura care compară nivelul consensului EPS (`row["current"]`) cu un număr se activează **doar** când pragul menționează explicit moneda (`$` sau `USD`, ex. `"below 15.00 USD"` / `"sub $15"`), și **nu** când numărul numără revizii/analiști (`">5 downward revisions vs <3 upward"` → `"unknown"`);
       * când pragul conține un procent (`found and found[1] == "%"`), compară magnitudinea schimbării (`change < -abs(found[0])` pentru regulă negativă, respectiv `change > abs(found[0])` pentru regulă pozitivă, sau cu semnul explicit dacă pragul scrie `"-10%"`), astfel încât `"downward revisions of more than 10%"` la `-0.1%` să dea `"not_met"`, iar la `-12.0%` să dea `"met"`.
  4. **`QA-3.38` & `QA-3.39`:**
     - În `_period_key`, când `period` este un an fiscal scris cu spațiu/apostrof/4 cifre/litere mici (`"fy27"`, `"FY 27"`, `"FY'27"`, `"FY2027"`), normalizează-l la `FY{yy}` și caută-l în `fiscal_years(rows)` (întorcând cheia găsită sau `None` dacă anul lipsește din tabel).
     - Adaugă în `tests/test_watch.py` cele 2 aserțiuni din `QA-3.38` (`period="FY29"` absent pe `eps_consensus_0y` → `unknown`, `value is None`; `eps_consensus_1y` cu `period="latest"` → `matched_period == "FY28"`).

#### Task 3.4.3 — Aliniere Maxim 5 Zile la Benchmark-ul SPY (`QA-3.34`) & Vizibilitate Jurnal Fără Teză/Watchlist (`QA-3.35`)
- **Fișiere vizate:** `app/services/thesis.py`, `app/services/thesis_desk.py`, `app/web/thesis_views.py`, `app/web/templates/partials/analysis/thesis_bar.html`, `app/locales/ro/thesis.json`, `tests/test_thesis.py`.
- **Design tehnic obligatoriu:**
  1. **`QA-3.34` (`app/services/thesis.py`):**
     - Definește `MAX_BENCHMARK_LAG_DAYS = 5`.
     - În `_benchmark(db, price)`: întoarce închiderea `SPY` (până la `price.as_of`) **numai dacă** `price is not None and price.as_of is not None` și `spy is not None and spy.as_of is not None and abs((price.as_of - spy.as_of).days) <= MAX_BENCHMARK_LAG_DAYS`; altfel întoarce `None` (deci `spy_price_at_entry = None`, fără exces fals din SPY vechi de 30 de zile). Aplică aceeași regulă de aliniere (`<= 5` zile) și în `journal_entries()` pentru prețul curent `SPY` folosit la `spy_return_pct` / `excess_pct`.
  2. **`QA-3.35` (`app/services/thesis_desk.py`, `app/web/thesis_views.py`, `thesis_bar.html`, `thesis.json`):**
     - În `desk_rows(db, status=None, symbols=None)`: când `symbols is None`, include în `wanted` și simbolurile care au cel puțin o notă în `ThesisJournalEntry` (`select(ThesisJournalEntry.symbol).distinct()`), astfel încât un simbol scos din watchlist și fără teză activă, dar cu istoric în jurnal, să rămână accesibil pe `/watchlist` (când `status in THESIS_STATUSES`, filtrul pe statusul tezei rămâne neschimbat).
     - În `thesis_views.thesis_bar(db, symbol)`: afișează cardul pe `/analiza/{symbol}` și când simbolul are cel puțin o intrare în `ThesisJournalEntry` (chiar fără teză și fără watchlist activ), afișând în `thesis_bar.html` textul `_("Saved notes in your decision journal")` (tradus `"Note salvate în jurnalul de decizii"` în `app/locales/ro/thesis.json`).

#### Task 3.4.4 — `tables_at` în Detectorul `revision_events` (`QA-3.36`)
- **Fișiere vizate:** `app/services/verified_overlay.py`, `app/services/alert_detectors.py`, `tests/test_alerts.py`.
- **Design tehnic obligatoriu:**
  1. Expune public `tables_day(metrics: dict[str, Any], snapshot: FundamentalsSnapshot) -> date` în `app/services/verified_overlay.py` (păstrând aliasul `_tables_day = tables_day` dacă vreun test îl importă).
  2. În `app/services/alert_detectors.py` (`revision_events`), citește `metrics = snapshot_to_dict(ctx.snapshot)` și `read_on = tables_day(metrics, ctx.snapshot)`, verifică `if not ctx.is_recent(read_on): return []`, și construiește cheia cu **`{read_on:%Y-%m}`** (nu `{ctx.snapshot.as_of_date:%Y-%m}`), astfel încât tabelele preluate prin `keep_last_tables` să nu dea nici alerte după > 14 zile, nici alerte dublate la trecerea într-o lună nouă.

---

### 3.11 Criterii de Acceptare (`AC`) pentru Sub-ciclul 3.4

- **`AC-3.4.1` (`QA-3.30` închis):** Testul de concurență cu două `POST /watchlist/MU/rules` simultane păstrează ambele reguli (`[303, 303]`, `kept == 2`), iar două `POST /watchlist/NEW/thesis` simultane pe un simbol nou răspund ambele `303` (`0` erori `500`).
- **`AC-3.4.2` (`QA-3.31`, `3.32`, `3.33`, `3.38`, `3.39` închise):** În blocul de reproducere din `QA_REPORT.md` §4: `3.31` întoarce `pending` pentru `'Q1 FY27'` și `unknown` pentru `'FY27'`, `'FY27 Q1'`, `'1Q FY27'`; `3.32` (`"Decrease from $2.3 billion"`) întoarce `unknown` (și pe copia bazei reale `SMCI` nu mai emite alerta falsă); `3.33a` întoarce `unknown`, `3.33b` întoarce `not_met` la `-0.1%` și `met` la `-12.0%`; `3.38` și `3.39` trec integral.
- **`AC-3.4.3` (`QA-3.34` + `QA-3.35` închise):** În reproducerea `3.34`, un `SPY` vechi de 30 de zile față de prețul de azi lasă `spy_price_at_entry = None` (`excess_pct is None`), iar un `SPY` din aceeași zi sau la ≤ 5 zile funcționează normal; după ștergerea tezei și scoaterea din watchlist, un simbol cu note în jurnal rămâne vizibil în `/watchlist` și are bară cu link pe `/analiza/{symbol}` (EN + RO, `test_i18n_coverage.py` verde).
- **`AC-3.4.4` (`QA-3.36` închis):** În reproducerea `3.36`, tabelele citite cu 21 de zile în urmă (`tables_at = 2027-01-01`, `as_of_date = 2027-01-08`, `today = 2027-01-22`) produc `[]`, iar tabelele din `2027-01-28` purtate într-un snapshot din `2027-02-02` păstrează cheia `rev30d:...:2027-01` (fără dublură la schimbarea lunii).
- **`AC-3.4.5` (Invarianți Globali, `< 400` linii, DB intactă & Ștafetă către QA `Gemini 4 Neon`):** `python -m pytest -q` într-un singur proces trece 100% cu **`0` warnings** și **`0` rețea**; **absolut toate** fișierele `.py` din `app/` (inclusiv `watch.py`!) au **`< 400` de linii**; `data/app.db*` are exact aceleași SHA-256 (`FCB34D43...`); commit curat & `git push origin cycle-3-thesis-alerts` (fără merge în `main`!), completarea `docs/workflow/DEV_REPORT.md` și **emiterea la final de către DEV a promptului gata de lipit pentru QA (`Gemini 4 Neon`, sesiune nouă)**.

---

## 3.12 Specificație Detaliată pentru SUB-CICLUL 3.5 (ACTIV) — `WP-09.5: Remediere QA-3.47, QA-3.48 & Hardening Final Ciclu 3`

### Context & Decizii de Arbitraj Arhitect (după auditul Sub-ciclului 3.4 pe `e681c03..08a15b1`, cod `a917658`)

Sub-ciclul 3.4 (`a917658` / `08a15b1`, `1401 passed, 0 warnings`) a închis integral `AC-3.4.1`–`AC-3.4.5` (`QA-3.30`–`QA-3.36`, `QA-3.38`, `QA-3.39`). Auditul de pe `08a15b1` (rulat tot pe `Claude Sonnet 5.6`, deci **condiția de Gate independent `Gemini 4 Neon` rămâne obligatorie înainte de merge în `main`**) a identificat un defect `P1` real de domeniu SEC (`QA-3.47`) și o regresie `P2` în noul `watch_text.py` (`QA-3.48`), ambele verificate și reproduse direct de Arhitect:

1. **`QA-3.47` (`P1` — păstrat ca `P1`, intră în `Task 3.5.1`):** În indexul SEC EDGAR al unei companii apar și formularele Form 4 depuse de ea ca *reporting owner* (`10% owner`) în acțiunile **altui emitent** (confirmat pe cache-ul real `Alphabet` cu 5 formulare ale fondurilor `GV` însumând \$11.7M la ~\$19/acțiune). Deoarece `parse_form4` nu citea `<issuer><issuerCik>`, Ciclul 3 transforma aceste tranzacții străine în alerte false `insider:sales` (și o achiziție într-o altă firmă ar fi pus `recent.buys > 0`, ascunzând vânzările reale ale conducerii). Se repară acum în `form4.py` + `insiders.py` + `alert_detectors.py` (rezolvând simultan alertele `WP-09`, scorul `WP-08` și analiza `insiders.py`).
2. **`QA-3.48` (`P2` — regresie din `3.4` în `watch_text.py`, intră în `Task 3.5.2`) + submulțimea curată din `QA-3.49` & `QA-3.51`:**
   - **Intră în `Task 3.5.2`:** toate cazurile `QA-3.48` (mărimi de variație după un punct de plecare citite ca nivel, `by at least/most`, negații românești `"nu mai mult/puțin/mare/mic de"`), împreună cu negațiile și mărimile fără bază din `QA-3.49` (`"not below"`, `"nu sub"`, `"no more than"`, `"no downward revisions"`, `"fără revizii"`, `"scade cu peste 2 puncte"`, minusul Unicode `−` → `-`, `"Operating margin Q1 FY28"` cu trimestru în indicator → `unknown`) și `QA-3.51` (`"anul 2028"`, `"in FY28"`, `"FY28 consensus"` în `_period_key` să rezolve anul numit `FY28`, nu `FY27`).
   - **Rămân în backlog-ul Ciclului 5 (`WP-14`):** restul formelor rare de limbaj natural din `QA-3.49` (numere în litere `"two"`, virgula de mii fără scară ambiguă cu româna) și `P3`-urile `QA-3.52`–`QA-3.57`.
3. **`QA-3.50` (`P2` — toleranța de `5` zile la benchmark-ul `SPY` în jurnal):**
   - **Decizie Arhitect: Toleranța `MAX_BENCHMARK_LAG_DAYS = 5` RĂMÂNE.** Fără ea, orice notă scrisă înainte de rularea jobului zilnic de prețuri sau în weekend/sărbătoare ar pierde definitiv benchmark-ul `SPY` (`None`). În `Task 3.5.3` se aliniază doar docstring-ul din `thesis._benchmark` ca să descrie onest fereastra de `<= 5` zile; cadența jobului `momentum.refresh_prices` rămâne pentru `WP-14`.
4. **`QA-3.25` & cursa de pe vechiul `POST /watchlist` / `/toggle`:**
   - **`QA-3.25`:** Menținem decizia din `§3.8` — **rămâne limită arhitecturală acceptată și documentată** în `docs/ARHITECTURA.md` §5 (cel mult o alertă agregată `insider:sales` pe simbol și zi de depunere `filed`; alertele individuale `> 20%` din deținere rămân active, iar suma intră în totalul următoarei zile de depunere; nu redeschidem mașina de stări `insider:sales`).
   - **Cursa dintre vechiul `POST /watchlist` / `/watchlist/toggle` și `POST /watchlist/{symbol}/*` (`500` la creare simultană pe simbol nou):** Se închide simplu în `Task 3.5.3` (3 linii: `with begin_immediate(db):` în `_set_active` / `watchlist_toggle` din `app/web/routes/watchlist.py`, fără a schimba semantica `active` / `notes`).

> **Reguli de Gate & Migrare Post-Merge (neschimbate):**
> - **Înainte de merge în `main` (`8ff13e7`):** este obligatoriu **auditul QA independent cu `Gemini 4 Neon (High)` într-o sesiune nouă** (sau **renunțarea explicită a utilizatorului**).
> - **După merge în `main`:** baza reală `data/app.db` (aflată la `0013`) se migrează de utilizator cu aplicația oprită prin `python -m app.cli db-upgrade`. (`docs/CERINTE.md:199` a fost actualizat la `1401+` teste.)

---

### Sarcini Exacte de Remediere pentru DEV (pe branch-ul `cycle-3-thesis-alerts`)

#### Task 3.5.1 — Filtrarea Emitentului (`issuerCik`) în Form 4 & Upgrade Cache (`QA-3.47`)
- **Fișiere vizate:** `app/services/analysis/form4.py`, `app/services/analysis/insiders.py`, `app/services/alert_detectors.py`, `tests/test_ownership.py`, `tests/test_insider_scoring.py`, `tests/test_sec_cache.py`, `tests/test_alerts.py`.
- **Design tehnic obligatoriu:**
  1. În `form4.parse_form4(xml_text)`: extrage emitentul din `<issuer>`:
     - `raw_cik = _value(root, "issuer/issuerCik")` → `"issuer_cik": int(raw_cik) if raw_cik and raw_cik.isdigit() else None`;
     - `"issuer_symbol": (_value(root, "issuer/issuerTradingSymbol") or "").strip().upper() or None`.
  2. În `form4.form4_filings(submissions, cik, since, ...)`: include `"cik": int(cik)` pe fiecare dicționar `filing` din lista returnată.
  3. În `form4.filing_rows(doc, filing)`:
     - dacă `filing.get("cik") is not None and doc.get("issuer_cik") is not None`: când `int(doc["issuer_cik"]) != int(filing["cik"])`, întoarce imediat **`[]`** (astfel formularele depuse de companie ca acționar în altă firmă sunt ignorate în `insiders.py`, `insider_scoring.py` și `alerts.py`, în timp ce companiile cu mai multe clase de acțiuni sub același CIK, ex. `GOOG`/`GOOGL`, sunt păstrate corect!); când `int(doc["issuer_cik"]) == int(filing["cik"])`, marchează rândurile ca verificate pe CIK (ex. fără `foreign_issuer` / `"cik_verified": True`);
     - când `filing.get("cik") is None` (apel direct în teste sintetice, precum blocul `QA-3.47`), propagă `"issuer_symbol": doc.get("issuer_symbol")` pe rânduri, iar în `alert_detectors.insider_events(symbol, view, today, ...)` exclude rândurile neverificate pe CIK al căror `issuer_symbol` este nevid și diferit de `symbol` (normalizat `.` ↔ `-`), ajustând corespunzător totalul vânzărilor/cumpărărilor pe rândurile rămase astfel încât blocul exact din `QA_REPORT.md` §4 să întoarcă `[]`;
     - când XML-ul sau dict-ul sintetic dintr-un test existent nu are `<issuer>` (`issuer_cik is None` și `issuer_symbol is None`), păstrează comportamentul existent (100% compatibil cu `tests/test_ownership.py` și `tests/test_insider_scoring.py`).
  4. În `insiders._load_document(client, filing)` (calea cu `SecClient`): dacă documentul citit din cache-ul de pe disc nu are cheia `"issuer_cik"` (`doc is None or "issuer_cik" not in doc`), descarcă XML-ul, parsează-l cu noul `parse_form4` și rescrie fișierul în `disk.write("form4", accession, doc)`. *(Calea offline `cached_only` din `insider_scoring._read_cached_view` rămâne strict fără rețea.)*
  5. Adaugă teste pentru: (a) blocul `QA-3.47` (`MU` vinde acțiuni `OTHER` → `0` alerte); (b) prin `form4_filings` + cache: o vânzare în alt `issuerCik` nu scade `compute_insider_score` și nu dă alertă, o cumpărare în alt `issuerCik` **nu** ascunde vânzările discreționare proprii, iar același `issuerCik` cu simbol `GOOG` pe `GOOGL` este păstrat; (c) un document vechi pe disc fără `"issuer_cik"` este re-parsat o singură dată de `_load_document`, apoi citit de pe disc.

#### Task 3.5.2 — Eliminarea Citirilor `met` False din `watch_text.py` & `watch.py` (`QA-3.48`, Negații/Mărimi & `QA-3.51`)
- **Fișiere vizate:** `app/services/analysis/watch_text.py`, `app/services/analysis/watch.py`, `tests/test_watch.py`.
- **Design tehnic obligatoriu:**
  1. **Negații → `unknown` (`None`):** în `watch_text.py`, orice prag cu negație în fața comparatorului sau a direcției (`nu mai mult de`, `nu mai putin de`, `nu mai mare de`, `nu mai mic de`, `nu sub`, `nu peste`, `not below`, `not above`, `not under`, `not over`, `no more than`, `no less than`, `no downward`, `no upward`, `no negative`, `no positive`, `fara revizii`) întoarce `None` (`status = "unknown"`).
  2. **Mărimea unei schimbări (cu sau fără `from` în față) → `unknown` (`None`):**
     - un număr urmat de `points` / `puncte` / `pts` / `pp` / `bps` / `basis` întoarce `None` **oriunde** apare (nu doar după un punct de plecare `from`!);
     - în `value_condition` (și în ramura `"level"` în dolari din `revision_condition`), o expresie de variație relativă (`by more than`, `by at least`, `by at most`, `cu peste`, `cu cel putin`, `cu mai mult de`, ori după un punct de plecare `from X, expands/rises/urca/up/down more than Y` unde numărul `Y` reprezintă delta și nu noul nivel — ex. după `from` nu există `to` / `la` și verbul e de expansiune/variație sau delta e incompatibilă / precedată de verb de mișcare `expands/improves/rises/up/down/urca` + `more than / at least / at most`) întoarce `None` (`status = "unknown"`). *(Păstrează funcționale formele legitime de nivel: `"from $2.3B to below $2.0B"` și, pe `revision_condition` procentual, `"downward revisions of more than 10%"` / `"more than 10% down"` / `"<-5%"`!)*
  3. **Minus Unicode & `Operating margin <trimestru>`:** în `watch_text.norm()`, înlocuiește `"\u2212"` (`−`) cu `"-"` (și acceptă `-\$` / `-$` la sume negative precum `-$4 billion`), iar în `watch._metric`, la `"operating margin"` / `"marja operationala"`, dacă `names_quarter(indicator)` este `True`, întoarce `None` (`unknown`).
  4. **`QA-3.51` (`watch.py` — an fiscal în `period` pe predicate):** în `watch.py`, repară expresia / căutarea anului din `_period_key` astfel încât o perioadă de predicat care conține explicit un an (`"anul 2028"`, `"in FY28"`, `"FY28 consensus"`, `"fiscal 2028"`) să extragă acel an (`FY28`, sau `None` dacă `FY29` lipsește din tabel), niciodată `FY27` (`years[offset]`).

#### Task 3.5.3 — Docstring `QA-3.50` & `begin_immediate` pe Rutele Vechi `/watchlist`
- **Fișiere vizate:** `app/services/thesis.py`, `app/web/routes/watchlist.py`, `tests/test_thesis.py`.
- **Cerințe exacte:**
  1. Actualizează docstring-ul lui `thesis._benchmark` ca să precizeze onest că folosește ultima închidere `SPY` de până la `price.as_of`, cu cel mult `MAX_BENCHMARK_LAG_DAYS` (`5`) zile calendaristice în urmă.
  2. În `app/web/routes/watchlist.py`, execută citirea și scrierea din `watchlist_toggle` și `watchlist_post` (`_set_active`) în interiorul unui bloc `with begin_immediate(db):` (fără a modifica semantica parametrilor `active` și `notes` față de `8ff13e7`), și adaugă un test de concurență între `POST /watchlist` și `POST /watchlist/NEW/thesis` pe același simbol nou (`0` răspunsuri `500`).

---

### 3.13 Criterii de Acceptare (`AC`) pentru Sub-ciclul 3.5

- **`AC-3.5.1` (`QA-3.47` închis):** Blocul `QA-3.47` din `QA_REPORT.md` §4 produce `0` alerte; un Form 4 cu alt `issuerCik` nu afectează nici alertele, nici `compute_insider_score`, nici nu ascunde vânzările proprii prin `recent.buys`, în timp ce clasele multiple sub același `issuerCik` (`GOOG` / `GOOGL`) rămân active, iar `_load_document` re-parsează automat fișierele din cache fără `"issuer_cik"`.
- **`AC-3.5.2` (`QA-3.48` + `QA-3.51` + negații/puncte/minus Unicode închise):** Toate cele 5 cazuri `3.48` din `QA_REPORT.md` §4 întorc `unknown` (niciun `met` fals); negațiile (`not below 70%`, `no downward revisions`), variațiile în puncte (`scade cu peste 2 puncte`), `Operating margin Q1 FY28` și `below −5%` nu mai dau `met` fals; iar în `3.51` toate cele 3 forme (`'anul 2028'`, `'in FY28'`, `'FY28 consensus'`) citesc `FY28` (`not_met 18.0 FY28`), nu `FY27`. Cele 67 de praguri reale din cele 28 de analize salvate rămân fără regresii.
- **`AC-3.5.3` (`QA-3.50` docstring & lock pe rutele vechi `/watchlist`):** Docstring-ul `_benchmark` este aliniat, iar trimiterea simultană `POST /watchlist` + `POST /watchlist/NEW/thesis` (sau două `POST /watchlist` pe un simbol nou) nu produce niciun `500`, păstrând compatibilitatea 100% cu vechile `POST /watchlist` și `/watchlist/toggle`.
- **`AC-3.5.4` (Invarianți Globali & Ștafetă către QA `Gemini 4 Neon`):** `python -m pytest -q` într-un singur proces trece 100% cu **`0` warnings** și **`0` rețea**; toate fișierele `.py` din `app/` au **`< 400` de linii**; `data/app.db*` are exact aceleași SHA-256 (`FCB34D43...`); commit curat & `git push origin cycle-3-thesis-alerts` (fără merge în `main`!), completarea `docs/workflow/DEV_REPORT.md` și **emiterea la final de către DEV a promptului gata de lipit pentru QA (`Gemini 4 Neon`, sesiune nouă)**.

---

## 3.14 Specificație Detaliată pentru SUB-CICLUL 3.6 (ACTIV) — `WP-09.6: Remediere QA-3.62, QA-3.58/3.59 & QA-3.63`

### Context, Runbook Post-Merge & Decizii de Arbitraj Arhitect (după auditul Sub-ciclului 3.5 pe `b057aaf..1603574`, cod `d1df97c`)

Sub-ciclul 3.5 (`d1df97c` / `1603574`, `1690 passed, 0 warnings`) a închis integral `AC-3.5.1`–`AC-3.5.4` (`QA-3.47`, `QA-3.48`, `QA-3.51` și lock-ul pe rutele vechi `/watchlist`). Auditul de pe `1603574` (rulat încă pe `Claude Sonnet 5.6`, deci **Gate-ul independent `Gemini 4 Neon` rămâne obligatoriu înainte de merge în `main`**) a semnalat `QA-3.62` (`P1`), 4 constatări `P2` (`QA-3.58`, `3.59`, `3.63`, `3.64`) și 3 note `P3` (`QA-3.60`, `3.61`, `3.65`), toate reproduse direct de Arhitect:

1. **`QA-3.62` (`P1` — păstrat ca `P1`, intră în `Task 3.6.1`):** În `finance_provider.refresh_earnings`, un upsert pur pe `(symbol, earnings_date)` lăsa în `earnings_events` datele estimative neraportate (`eps_reported is None`) chiar după ce Yahoo muta raportarea sau după ce compania raporta mai devreme, producând alerte false `"Earnings expected on ..."` și o dată greșită la `"next earnings"` pe `/watchlist`. Reparația are ~6 linii și curăță estimările neraportate dispărute din răspunsul nevid al Yahoo (fără a șterge vreodată trimestre deja raportate `eps_reported is not None`). *(Atenție la `Q-10`: `app/services/finance_provider.py` are `375` de linii — păstrează-l strict `< 400` linii!)*
2. **`QA-3.58` & `QA-3.59` (`P2` — regresii noi din `3.5` în `watch_text.py`, intră în `Task 3.6.2`):**
   - `3.58`: după un punct de plecare (`from` / `vs.`), prepozițiile `of` / `de` înaintea comparatorului (`"from 72%, a change of >2%"`, `"vs. 71%, a gap of below 2%"`, `"from 2x, a change of >0.5x"`) descriu o variație, nu un nivel țintă → `"unknown"`;
   - `3.59`: expresiile bilaterale de bandă (`"plus or minus 5%"`, `"plus/minus"`, `"plus-minus"`, `"+/-"`, `"±"`) erau transformate de `_SIGN_RE` în `"-5%"` → vor întoarce `"unknown"`.
3. **`QA-3.63` (`P2` — `"no purchases"` cu depuneri Form 4 listate dar încă nedescărcate, intră în `Task 3.6.3`):** Jobul orar `alerts` reîmprospătează indexul SEC `submissions`, în timp ce documentele XML Form 4 se descarcă în jobul zilnic `fundamentals`. Dacă în fereastra recentă există depuneri Form 4 listate în index dar încă necitite de pe disc (`unread > 0`), `_sales` nu va afirma `"no purchases"` (suprimă emisia alertei de vânzări până la descărcarea formularelor lipsă, în timp ce alertele pozitive `_purchases` deja dovedite pe disc rămân active).
4. **`QA-3.64` (`P2` — duplicat al lui `QA-3.25`, a doua vânzare depusă în aceeași zi după o alertă deja emisă):**
   - **Decizie Arhitect: Menținem decizia din `§3.8` și `§3.12` — rămâne limită arhitecturală acceptată și documentată** în `docs/ARHITECTURA.md` §5 (cel mult o alertă agregată `insider:sales` pe simbol și zi de depunere `filed`; cu `QA-3.63` rezolvat, nici măcar un index parțial descărcat nu mai poate declanșa prematur alerta zilei, alertele individuale `> 20%` din deținere rămân active, iar suma intră în totalul următoarei zile de depunere).
5. **`QA-3.60`, `QA-3.61`, `QA-3.65` (`P3`):** Trec în backlog-ul **Ciclului 5 (`WP-14 — Polish & Ops`)**, conform propunerii QA (`3.60` cade în direcția sigură `unknown` fără a atinge vreunul din cele 67 de praguri reale, `3.61` privește perioade în afara formatului cerut promptului, iar `3.65` ține de semantica veche a `POST /watchlist`).

> **Condiție de Gate & Runbook Obligatoriu Post-Merge (`0013 → 0014` + Cache Form 4):**
> 1. **Înainte de merge în `main` (`8ff13e7`):** este obligatoriu **auditul QA independent cu `Gemini 4 Neon (High)` într-o sesiune nouă** (sau **renunțarea explicită a utilizatorului** la această condiție). La momentul merge-ului în `main`, `docs/CERINTE.md:199` se aduce la numărul exact de teste din suită.
> 2. **Imediat după merge în `main`, cu aplicația oprită**, utilizatorul rulează în această ordine:
>    - `python -m app.cli db-upgrade` *(backup dedicat + migrare `0013 → 0014` pe `data/app.db`)*;
>    - `python -m app.cli fundamentals` *(înainte de pornirea serverului și înainte de `alerts`, pentru ca cele 80 de documente Form 4 vechi din `data/cache/sec/form4` să fie recitite cu `issuer_cik`; după o repornire, dacă `fundamentals` a rulat în ultimele 24 h, scheduler-ul ar rula `alerts` la +4,5 min înaintea lui!)*.

---

### Sarcini Exacte de Remediere pentru DEV (pe branch-ul `cycle-3-thesis-alerts`)

#### Task 3.6.1 — Curățarea Datelor Earnings Neraportate Mutate / Înlocuite (`QA-3.62`)
- **Fișiere vizate:** `app/services/finance_provider.py` *(atenție: are `375` linii — păstrează-l strict `< 400`!)*, `tests/test_finance_and_settings.py`, `tests/test_alerts.py`.
- **Design tehnic obligatoriu:**
  1. În `finance_provider.refresh_earnings(db, symbol)`:
     - dacă răspunsul `events` este vid (`if not events: return 0`), **nu șterge nimic** (o eroare/limitare temporară Yahoo nu trebuie să golească calendarul);
     - după upsert-ul pe `events`, construiește `seen = {e["earnings_date"] for e in events}` și `cutoff = _now().date() - timedelta(days=45)`, apoi șterge din `existing` rândurile ale căror date **nu mai apar în `seen`**, sunt **neraportate** (`row.eps_reported is None`) și au `row.earnings_date >= cutoff` (`db.delete(row)` înainte de `db.flush()`). Astfel, niciun trimestru istoric deja raportat (`row.eps_reported is not None`) nu este șters vreodată, iar orice estimare mutată sau înlocuită de o raportare mai devreme dispare din `/alerts`, `/watchlist` (`next_earnings`) și `/calendar`.
  2. Adaugă teste pentru: (a) dată estimată mutată de Yahoo (ex. `azi + 4z` → `azi + 18z`: vechea dată dispare, `0` alerte `upcoming` false); (b) raportare venită cu 2 zile mai devreme decât estimarea (`QA-3.62` din `QA_REPORT.md` §4: apare doar `Earnings reported`, nu și `Earnings expected`, iar `next_earnings` nu mai arată estimarea veche); (c) răspuns Yahoo gol (`[]`) sau excepție → rândurile existente rămân intacte, iar rândurile istorice cu `eps_reported is not None` nu sunt șterse niciodată.

#### Task 3.6.2 — Repararea Regresiilor `QA-3.58` & `QA-3.59` în `watch_text.py`
- **Fișiere vizate:** `app/services/analysis/watch_text.py`, `tests/test_watch.py`.
- **Design tehnic obligatoriu:**
  1. **`QA-3.58` (`"from 72%, a change of >2%"`, `"vs. 71%, a gap of below 2%"`, `"from 72%, a swing of >2%"`, `"from 2x, a change of >0.5x"` → `unknown`):** în `watch_text.py`, după un punct de plecare (`after_base`), prezența lui `of` / `de` imediat înaintea comparatorului/operatorului (`<`, `>`, `below`, `above`, `sub`, `peste`, etc.) marchează mărimea unei diferențe, nu un nivel țintă → `UNCLEAR` (`None` / `"unknown"`), păstrând intacte nivelurile legitime (`"from 72% to below 70%"`, `"from 72%, below 70%"`).
  2. **`QA-3.59` (`"plus or minus 5%"`, `"plus/minus"`, `"plus-minus"`, `"+/-"`, `"±"` → `unknown`):** în `watch_text.py`, orice prag care conține un indicator bilateral de bandă (`±`, `\+/-`, `-/+`, `\bplus\s*(?:or|sau|/|-|\s)\s*minus\b`) întoarce `None` (`"unknown"`), astfel încât `_SIGN_RE` să nu mai transforme `"plus or minus 5%"` în `"-5%"` (păstrând funcțional `"minus 5%"` simplu fără `"plus"` în față!).

#### Task 3.6.3 — Suprimarea Afirmației `"no purchases"` Când Există Depuneri Form 4 Necitite (`QA-3.63`)
- **Fișiere vizate:** `app/services/insider_scoring.py`, `app/services/alert_detectors.py`, `tests/test_alerts.py`, `tests/test_insider_scoring.py`.
- **Design tehnic obligatoriu:**
  1. În `insider_scoring._read_cached_view(symbol, now)`: calculează numărul de formulare Form 4 din fereastra recentă de 90 de zile (`RECENT_DAYS`, `str(f.get("filed") or "") >= (now.date() - timedelta(days=RECENT_DAYS)).isoformat()`) care sunt listate în `filings`, dar lipsesc încă din cache-ul `form4` de pe disc (`unread_recent`), și include `"unread_recent": unread_recent` în dicționarul returnat.
  2. În `alert_detectors.insider_events` / `_sales`: determină `unread = view.get("unread_recent")` (cu fallback la `max(0, int(listed) - int(read))` când `unread_recent is None` dar `filings` și `filings_read` sunt prezente în `view`, ca în blocul de reproducere `QA-3.63`). Când `unread > 0`, `_sales` întoarce **`[]`** (nu emite alerte de vânzări care afirmă `"no purchases"` până când formularele lipsă nu sunt descărcate, păstrând însă active alertele pozitive `_purchases` deja dovedite!).
  3. Adaugă teste pentru blocul `QA-3.63` (o depunere listată și necitită în ultimele 90 de zile → `0` alerte de vânzări; după ce depunerea este citită și nu e cumpărare → alerta apare; o depunere necitită mai veche de 90 de zile, ex. ziua 105 din fereastra de 120z `READ_DAYS`, **nu** blochează alerta pe ultimele 90 de zile; o cumpărare în grup deja citită în `_purchases` rămâne activă).

---

### 3.15 Criterii de Acceptare (`AC`) pentru Sub-ciclul 3.6

- **`AC-3.6.1` (`QA-3.62` închis):** Blocul `QA-3.62` din `QA_REPORT.md` §4 afișează doar `"Earnings reported on ..."` (fără `"Earnings expected"` pe estimarea veche) și `next_earnings` este `None` (sau următorul trimestru real), iar trimestre raportate anterior și răspunsuri Yahoo goale nu pierd niciodată date.
- **`AC-3.6.2` (`QA-3.58` + `QA-3.59` închise):** Toate cazurile `3.58` și `3.59` din `QA_REPORT.md` §4 întorc `unknown` (inclusiv `+/-5%` și `±5%`), `"minus 5%"` simplu își păstrează semnul, iar cele 67 de praguri reale din cele 28 de analize salvate rămân fără regresii.
- **`AC-3.6.3` (`QA-3.63` închis):** Blocul `QA-3.63` din `QA_REPORT.md` §4 produce `[]` cât timp există depuneri Form 4 recente necitite, fără a bloca `_purchases` sau cazurile cu depuneri necitite mai vechi de 90 de zile.
- **`AC-3.6.4` (Invarianți Globali & Ștafetă către QA `Gemini 4 Neon`):** `python -m pytest -q` într-un singur proces trece 100% cu **`0` warnings** și **`0` rețea**; **toate** fișierele `.py` din `app/` (inclusiv `finance_provider.py`!) au **`< 400` de linii**; `data/app.db*` are exact aceleași SHA-256 (`FCB34D43...`); commit curat & `git push origin cycle-3-thesis-alerts` (fără merge în `main`!), completarea `docs/workflow/DEV_REPORT.md` și **emiterea la final de către DEV a promptului gata de lipit pentru QA (`Gemini 4 Neon`, sesiune nouă)**.
