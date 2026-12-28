# Evaluare Arhitecturală & Plan Master de Execuție (`Invest2`)

> **Arhitect:** Gemini 4 Carbon (High)  
> **Ultima actualizare:** 2026-12-28  
> **Baseline Git SHA (`main`):** *(vezi commit-ul de deschidere Ciclu 3 de deasupra lui `9957e3f`)*  
> **Ciclu Activ Curent:** **CICLUL 3 (`WP-09` — Investment Thesis Desk, Decision Journal & Automated Event/Alert Center)**  
> **Stare Ciclu Activ:** `READY_FOR_DEV`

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
| **Ciclul 3** | **`WP-09` (Thesis Desk, Decision Journal & Auto Alerts)** | Polish ponderi `settings_kv` & `.env.example`, migrarea `0014_thesis_and_alerts.py` (`investment_theses`, `thesis_journal_entries`, `market_alerts`), motorul determinist `alerts.py` (SEC 8-K/6-K/10-Q/10-K, Form 4, predicate `watch`, earnings, preț țintă, revizii, hype), pagina `/alerts` + badge în sidebar (`G L`) + `/watchlist` reproiectat ca Portfolio & Thesis Desk cu P&L și Excess vs SPY de la data notei. | 🟢 **`READY_FOR_DEV` (ACTIV)** |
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
