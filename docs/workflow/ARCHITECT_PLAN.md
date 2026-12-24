# Evaluare Arhitecturală & Plan Master de Execuție (`Invest2`)

> **Arhitect:** Gemini 4 Carbon (High)  
> **Data evaluării:** 2026-12-23  
> **Baseline Git SHA:** `bfb5ee3` (`WP-07: emitenții străini...`)  
> **Ciclu Activ Curent:** **CICLUL 1 (`WP-07B` — Hardening Post-v6, Securitate, Concurență & Aliniere Alembic)**  
> **Stare Ciclu Activ:** `READY_FOR_DEV`

---

## 1. Evaluarea Arhitecturală a Stadiului Actual (`bfb5ee3`)

### 1.1 Ce a fost deja îmbunătățit și verificat în cod (Sprinturile 1–2 / `WP-01`..`WP-07`)

Auditul tehnic direct pe codul sursă și rularea suitei (`689 passed` în 52.6s, `0` apeluri de rețea, `99.9%` precizie tickere) confirmă că fundația din Sprinturile 1 și 2 ale planului `OPUS_5_5_IMPLEMENTATION_PLAN.md` este implementată solid:

- **Persistență & Lock-uri (`WP-01`):** SQLite rulează cu `WAL`, `foreign_keys=ON` (cu `defer_foreign_keys=ON` pe flush ORM), `busy_timeout=30000`, `cache_size=-64000`; lock-urile cross-proces din `app/tasks/job_locks.py` folosesc `BEGIN IMMEDIATE` și detectează PID-uri moarte pe Windows prin `OpenProcess`; retenția scorurilor orare (`retention.py`) și ponderile subredditurilor (`SubredditConfig.weight`) funcționează.
- **Securitate, Cache SEC & Latență UI (`WP-02`):** SSRF verificat hop-cu-hop în `web_search._fetch` (inclusiv IPv6 mapped/6to4/Teredo); `SameOriginMiddleware` anti-CSRF; HTMX, Alpine și fonturile Geist sunt vendored local (`zero CDN`); `SecClient` are connection pooling, retry și `SecDiskCache` cu singleflight; `lmstudio_control.status()` are cache TTL; joburile din `/admin` și steaua Watchlist nu mai blochează request-ul HTTP.
- **NLP Incremental & Backtest Riguros (`WP-03`):** `processed_at` + `sentiment.score_batch()` elimină rescanarea de 7 zile; `backtest.py` folosește închiderile ajustate din `daily_prices` și orizonturi în zile de tranzacționare pe calendarul SPY; `evaluation.py` calculează Newey-West HAC `t`, Block Bootstrap 95% CI, Sector-Neutral IC și matricea de corelație a componentelor.
- **Payload Canonic v3 & Verificator v2 (`WP-04`, `WP-05`):** Chei englezești canonice peste tot + adaptor pur/idempotent `schema.upgrade_payload()`; `facts.py` + `facts_extra.py` (~120 ID-uri `{F…}`); `verify.py` verifică tipul și semnul (`sign_error` eliminatoriu, fără `×100` global, numere `< 32` verificate lângă etichete financiare); `repair.py` primește tokeni structurați; `quality.py` impune Dealbreaker Gate.
- **Raport Local în 3 Pase & Emitenți Străini (`WP-06`, `WP-07`):** Protocolul `LLMProvider`, generare locală în 3 pase cu prefix identic pentru KV-cache și checkpoint per pasă (`report_sectioned.py`), compactarea paginilor vechi în `web_research.py`, predicate structurate în `watch.py`, suport `6-K` + `ifrs-full` cu monedă marcată + extracție deterministă `[S2]` din `10-Q/10-K/20-F` (`sec_filings_text.py`).
- **Modularitate Python (`Q-10`):** Toate modulele Python din `app/` sunt sub 400 de linii (cel mai mare este `runtime_settings.py` cu 388 linii).

---

### 1.2 Defecte, Riscuri și Datorie Tehnică Descoperite la Auditul Curent (Noi / Nerezolvate)

Inspecția arhitecturală a codului actual și a bazei reale `data/app.db` (`119 MB` + `10.5 MB` WAL) a scos la iveală **8 probleme concrete** care trebuie tratate organizat înainte sau în timpul construirii noilor funcționalități:

| ID | Severitate | Locație exactă | Constatare tehnică | Ciclu rezolvare |
|---|---|---|---|---|
| **D-01** | **Critică (Securitate / Build)** | `Dockerfile:18` & rădăcina repo-ului | **Lipsă `.dockerignore` cu `COPY . /app`:** În rădăcină există `.env` (cu chei API), `data/app.db` (119 MB), `.git/` și fișiere străine mari (`PIMS_TR_PESTICIDE_RESIDUES_MRL_LANGUAGE.json` — **368 MB**). Orice `docker compose build` copiază secretele `.env` și ~500 MB de date locale în imaginea Docker. În plus, `docker-compose.yml` încă păstrează serviciul Postgres nefolosit (decizia `D5`). | **Ciclul 1** |
| **D-02** | **Mare (Concurență)** | `app/services/analysis/runs.py:72-145, 254-261` & `app/web/routes/analysis.py:240-245` | **Race conditions în `RunQueue` și `resume_run()`:** (1) Dicționarele `self._contexts` și `self._cancel` sunt modificate din firul worker (`_execute`, `_finish`) și citite/iterate din firele HTTP (`live`, `is_executing`, `cancel`, `shutdown`) **fără lock-ul `self._guard`**. (2) Spre deosebire de `start_run()`, `resume_run()` nu folosește `begin_immediate(db)`, iar verificarea `active_run()` din rută este în afara tranzacției de scriere — două cereri concurente pot porni rulări paralele pe același simbol. | **Ciclul 1** |
| **D-03** | **Mare (Protocol LLM)** | `app/services/analysis/web_research.py:375-377` | **Mesaj OpenAI Tool-Call invalid la întrerupere:** Linia `if messages[-1].get("tool_calls"): messages.append({"role": "assistant", "content": "DONE"})` adaugă un al doilea mesaj `assistant` consecutiv fără mesaje `role: "tool"` pentru `tool_call_id`-urile deschise. Template-urile chat stricte (Qwen3 / llama.cpp / OpenAI) resping conversația cu HTTP 400 la pasul `NOTES_PROMPT`. | **Ciclul 1** |
| **D-04** | **Mare (Fiabilitate Windows)** | `app/services/sec_cache.py:55-89` | **Leak `.tmp-*` și conflict NTFS la `os.replace`:** (1) Dacă `json.dump()` sau `os.replace()` aruncă excepție în `SecDiskCache.write()`, fișierul temporar creat de `tempfile.mkstemp` rămâne orfan pe disc. (2) Pe Windows NTFS, dacă un fir citește `path.read_text()` în timp ce alt fir execută `os.replace(tmp, path)` pe aceeași cheie, Windows poate arunca `PermissionError` (`WinError 5 / 32`) deoarece `read()` nu folosește lock-ul per-cheie și `os.replace` nu are retry scurt. | **Ciclul 1** |
| **D-05** | **Medie-Mare (HTTP / Securitate / Docs)** | `app/main.py:36`, `app/web/routes/settings.py:57-61`, `app/services/runtime_settings.py:296` | **3 abateri de graniță web & securitate:** (1) `ProxyHeadersMiddleware(trusted_hosts="*")` acceptă headere `X-Forwarded-*` falsificate de la orice apelant; implicit trebuie restrâns la `127.0.0.1` / `::1` (configurabil). (2) `GET /settings` face seed în DB și apelează `db.commit()`, încălcând idempotența `GET` și luând write-lock SQLite la simpla deschidere a paginii. (3) `ARHITECTURA.md` §6.1/§7 afirmă că secretele stau *doar* în `.env`, dar `ai.gemini_keys` salvează chei Gemini în clar în `settings_kv` (și implicit în backup-urile DB). | **Ciclul 1** |
| **D-06** | **Mare (Bază de date / Alembic)** | `data/app.db` (`alembic_version`) | **Drift Alembic pe baza reală:** În `data/app.db`, `alembic_version` este încă `0006_add_company_analyses` (deși `init_db()` a adăugat tabelele/coloanele până la echivalentul `0012`, cu `0` încălcări FK). Înainte de migrările `0013`–`0015` (inclusiv tabele virtuale `FTS5`), trebuie o comandă CLI sigură (`db-upgrade`) care face backup automat și rulează `alembic upgrade head` idempotent, aducând `alembic_version` la zi. | **Ciclul 1** |
| **D-07** | **Mare (Calitate Semnal Quant — `F-06`)** | `app/services/future_scoring.py:72` & `app/services/finance_provider.py:52` | **Future Score (50% din scorul total) folosește încă date backward-looking și pierde PEG:** `future_scoring.py` folosește `earningsGrowth` (creștere trimestrială GAAP YoY *trecută*) în loc de creșterea EPS forward de consens, iar `finance_provider.py` citește doar `pegRatio` (adesea `None` în Yahoo) fără fallback la `trailingPegRatio` (spre deosebire de `market_data.py:143`). În plus, lipsesc factorii de Revizii EPS, Calitate Bilanț și Convingere Insideri. | **Ciclul 1** *(fix PEG)* + **Ciclul 2** *(Quant v2)* |
| **D-08** | **Medie (Capabilități & DX lipsă)** | Subsistemele A & B, `styles.css` (1017 linii), `tests/test_web.py:459` | Lipsesc încă Sprinturile 3 și 4 din viziunea v5: Jurnal de Teză & Alerte Automate (`WP-09`), Matrice Comparativă Competitori & AI Stack (`WP-10`), Simulator Interactiv DCF/Burry (`WP-11`), Căutare Globală `FTS5` + `Ctrl+K` (`WP-12`), Export Markdown & Diff Istoric (`WP-13`), Auto-diagnostic `cli doctor` & `pyproject.toml`/`ruff` (`WP-14`). Există și un `DeprecationWarning` Starlette pe cookies în `tests/test_web.py`. | **Ciclul 1** *(warning)* + **Ciclurile 3–5** |

---

## 2. Roadmap-ul Master pe Cicluri (Arhitect → DEV → QA → Arhitect)

Am împărțit munca rămasă în **5 cicluri echilibrate**, astfel încât fiecare ciclu să aibă o rază de impact controlată, să poată fi implementat curat de DEV într-o singură sesiune și verificat adversarial de QA fără pierdere de context:

| Ciclu | Pachete incluse | Obiectiv principal | Stare |
|---|---|---|---|
| **Ciclul 1** | **`WP-07B` (Hardening Post-v6)** | Eliminarea tuturor celor 8 defecte/riscuri din codul existent (`D-01`..`D-08` parțial): `.dockerignore` + `D5`, thread-safety & `begin_immediate` în `runs.py`, fix protocol tool-calls în `web_research.py`, Windows-safe `SecDiskCache`, `GET /settings` read-only + `ProxyHeadersMiddleware` sigur + aliniere docs secrete, fallback `trailingPegRatio`, fix warning Starlette, comandă sigură `cli db-upgrade` (backup + `alembic upgrade head`). | 🟢 **`READY_FOR_DEV` (ACTIV)** |
| **Ciclul 2** | **`WP-08` (Quant Engine v2)** | Repararea `future_scoring.py` (Forward EPS Growth + dispersie/acoperire), module noi `revision_scoring.py`, `quality_scoring.py`, `insider_scoring.py`, Volatility-Adjusted & Sector-Relative Momentum, migrarea `0013_multifactor_v2.py`, integrare în `/settings` și `/performance`. | ⏳ `PLANNED` |
| **Ciclul 3** | **`WP-09` (Thesis Desk & Alerts)** | Migrarea `0014_thesis_and_alerts.py` (`investment_theses`, `thesis_journal_entries`, `market_alerts`), motorul determinist `alerts.py` (SEC 8-K/6-K/10-Q/10-K, Form 4, predicate `watch`, earnings, preț țintă, revizii), pagina `/alerts` + badge în sidebar + `/watchlist` reproiectat ca Portfolio & Thesis Desk cu P&L de la data notei. | ⏳ `PLANNED` |
| **Ciclul 4** | **`WP-10` + `WP-11` (Compare & Lab)** | Pagina `/compare` (matrice 2–6 simboluri pe 7 blocuri + preseturi AI Value-Chain + sinteză comparativă AI verificată) și `valuation_lab.js` (simulator interactiv client-side Reverse/Forward DCF & Burry Capex/SBC Stress-Test cu paritate matematică față de Python). | ⏳ `PLANNED` |
| **Ciclul 5** | **`WP-12` + `WP-13` + `WP-14` (Search, Export & Ops)** | Migrarea `0015_fts5_search_index.py` + căutare globală `FTS5` sanitizată + Command Palette `Ctrl+K`, export dosar Markdown (`/analiza/{symbol}/export.md`) + selector versiuni istorice & diff arbitrar + `@media print`, comanda `python -m app.cli doctor` + `pyproject.toml` (`ruff`/`pytest`) + `scripts/verify.ps1` + sincronizare finală documentație. | ⏳ `PLANNED` |

---

## 3. Specificație Detaliată pentru CICLUL 1 (ACTIV) — `WP-07B: Hardening Post-v6`

### 3.1 Scop
Închiderea tuturor defectelor de concurență, securitate, fiabilitate pe Windows, igienă Docker și aliniere Alembic descoperite la auditul codului `v6` (`bfb5ee3`), fără a schimba încă schema de business și păstrând 100% compatibilitatea cu cele 689 de teste existente.

### 3.2 Sarcini Exacte de Implementare pentru DEV

#### Task 1.1 — Igienă Docker & Închidere Decizie `D5` (`D-01`)
1. Creează **`.dockerignore`** în rădăcina repo-ului (`C:\Users\George\Python\invest2\.dockerignore`) care exclude explicit:
   - `.git`, `.venv`, `venv`, `__pycache__`, `*.pyc`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`
   - `.env`, `.env.*` (dar **păstrează** `.env.example` dacă e util sau nu-l bloca inutil — `.env` real nu are voie să intre niciodată în imagine!)
   - `data/`, `*.db`, `*.sqlite3`, `*.db-wal`, `*.db-shm`, `*.log`
   - `PIMS_TR_PESTICIDE_RESIDUES_MRL_LANGUAGE.json`, `*.pdf`, `*.zip`, `Screenshot*.png`, `design-demos/**/*.png`
2. În **`docker-compose.yml`**: elimină serviciul `db` (`postgres:16`) și volumul `pgdata` nefolosite (închide decizia `D5`), păstrând serviciul `web` legat strict pe `127.0.0.1:8000:8000` (elimină și cheia depreciată `version: "3.9"` dacă Docker Compose v2 o consideră obsoletă, sau păstrează fișierul curat și valid).

#### Task 1.2 — Thread-Safety & Tranzacții Atomice în `RunQueue` (`D-02`)
1. În **`app/services/analysis/runs.py`**:
   - Protejează **toate** citirile, scrierile și ștergerile din `self._contexts`, `self._cancel` și `self._binds` cu `with self._guard:` (în `submit`, `live`, `is_executing`, `cancel`, `shutdown`, `_execute`, `_finish`). Nu ține `self._guard` blocat peste operații DB sau I/O — copiază referința (`context` / `event` / `list(self._contexts.items())`) sub lock și eliberează lock-ul imediat!
   - În **`resume_run(db: Session, run_id_or_run)`** (păstrând semnătura compatibilă cu apelurile și testele existente `resume_run(db, run)`!): folosește `with begin_immediate(db):` pentru a verifica atomic că **nu** există deja un `active_run(db, run.symbol)` și că rândul `AnalysisRun` este încă în `RESUMABLE` înainte de `UPDATE ... SET status='queued'`. Dacă între timp a pornit deja o altă rulare activă pe același simbol, nu o suprascrie (aruncă `builder.AnalysisBusyError(run.symbol)` sau întoarce rularea activă / tratează cu `409` în `app/web/routes/analysis.py`).
   - În **`app/web/routes/analysis.py`** (`analysis_run_resume`): prinde `AnalysisBusyError` și întoarce `409` JSON identic cu verificarea existentă.

#### Task 1.3 — Repararea Protocolului Tool-Call la Timeout/Întrerupere în `web_research.py` (`D-03`)
1. În **`app/services/analysis/web_research.py`** (zona liniilor 374–378):
   - Dacă ultimul mesaj din `messages` este un mesaj `assistant` care conține `tool_calls` fără răspunsuri `role: "tool"` corespunzătoare (sau dacă bucla s-a oprit cu `tool_calls` deschise), **NU** adăuga un al doilea mesaj `{"role": "assistant", "content": "DONE"}`!
   - În schimb, pentru fiecare `call` din `messages[-1]["tool_calls"]` căruia îi lipsește răspunsul `tool`, adaugă un mesaj valid `{"role": "tool", "tool_call_id": call.get("id") or (call.get("function") or {}).get("name") or "call", "content": "Stopped: time budget reached before running this tool."}`. Astfel istoricul conversației respectă 100% protocolul OpenAI / Qwen / llama.cpp înainte de `NOTES_PROMPT`.

#### Task 1.4 — `SecDiskCache` Sigur pe Windows NTFS și Fără Fișiere `.tmp-*` Orfane (`D-04`)
1. În **`app/services/sec_cache.py`**:
   - În `write(self, kind: str, key: str, value: Any)`: dacă apare orice excepție după `tempfile.mkstemp(...)` și înainte ca `os.replace(tmp, path)` să reușească, șterge fișierul temporar `tmp` în siguranță (`try: os.unlink(tmp) except OSError: pass`).
   - Pe Windows, `os.replace(tmp, path)` poate eșua tranzitoriu cu `PermissionError` dacă un alt fir citește fișierul exact în acea milisecundă: protejează `read()` și `write()` cu `self._lock(kind, key)` (atenție la re-entranță în `get_or_fetch()` — nu lua același `threading.Lock` non-reentrant de două ori în același fir! Folosește fie helper intern `_read_unlocked` / `_write_unlocked` apelat din `get_or_fetch` sub lock, fie `threading.RLock()`).

#### Task 1.5 — Granițe Web Curate (`ProxyHeadersMiddleware`, `GET /settings` Read-Only, Clarificare Secrete) (`D-05`)
1. În **`app/core/config.py`** și **`app/main.py`**:
   - Adaugă setarea `TRUSTED_PROXY_HOSTS: str = "127.0.0.1,::1"` (listă separată prin virgulă; `"*"` doar dacă utilizatorul o cere explicit în `.env`). Pasează lista parsată către `ProxyHeadersMiddleware(trusted_hosts=...)` în `app/main.py`.
2. În **`app/web/routes/settings.py`** și **`app/db/session.py`** (sau `runtime_settings.py`):
   - Elimină `db.commit()` și scrierea din ruta **`GET /settings`**!
   - Cum păstrăm comportamentul ca subreddit-urile implicite din `.env` să apară la prima deschidere pe o bază proaspătă? Fă seed-ul la `init_db()` (sau în `_current_values(db)`, dacă lipsesc din DB, construiește lista afișată în memorie combinând `list_subreddits(db)` cu `settings.subreddits_list` fără a face `db.add` + `db.commit()` pe `GET`, lăsând scrierea efectivă pentru `POST /settings` și joburile de ingestie!). Verifică toate testele din `tests/test_web.py` și `tests/test_security.py` să treacă fără efecte secundare pe `GET`.
3. În **`app/web/templates/settings.html`** (+ traducerea RO în `app/locales/ro/pages.json` sau fișierul corespunzător) și în **`docs/ARHITECTURA.md` (§6.1, §7)** + **`docs/CERINTE.md` (D5)**:
   - Actualizează documentația astfel încât să reflecte exact realitatea: cheia principală stă în `.env`, iar profilurile suplimentare de chei Gemini adăugate opțional din `/settings` se salvează local în `settings_kv` (`data/app.db` și copiile din `data/backups/`), afișate mereu mascat în UI; adaugă o notă discretă de informare în `/settings` lângă formularul de adăugare a cheii Gemini. Marchează și decizia `D5` (eliminarea PostgreSQL) ca închisă în `docs/CERINTE.md` și `docs/ARHITECTURA.md`.

#### Task 1.6 — Fallback `trailingPegRatio`, Fix DeprecationWarning TestClient & Comandă CLI `db-upgrade` (`D-06`, `D-07`, `D-08`)
1. În **`app/services/finance_provider.py`**:
   - În `metrics_from_info(info)`: dacă `info.get("pegRatio")` este `None` (caz frecvent în `yfinance`), folosește fallback la `_to_float(info.get("trailingPegRatio"))` — aliniind comportamentul cu `app/services/analysis/market_data.py:143`.
2. În **`tests/test_web.py`**:
   - Rezolvă `DeprecationWarning: Setting per-request cookies=<...> is being deprecated` din `test_settings_save_and_validation` (setează cookie-ul pe instanța `client.cookies.set(...)` și curăță-l după, sau folosește header-ul `Cookie`), astfel încât `python -m pytest -q` să ruleze cu **0 warnings**!
3. În **`app/cli.py`** (și un modul mic dedicat sau funcție testabilă, ex. în `app/services/backup.py` sau `app/db/migrations.py` < 100 linii):
   - Adaugă subcomanda `python -m app.cli db-upgrade` (cu opțiune `--no-backup` doar pentru cazuri speciale; implicit face **întâi backup** prin `backup_database()`, apoi rulează programatic `alembic upgrade head` pe `DATABASE_URL` și afișează versiunea Alembic înainte și după).
   - **IMPORTANT:** DEV **NU** va rula `db-upgrade` pe `data/app.db` de producție în timpul testelor automate; va scrie însă un test dedicat în `tests/test_migrations.py` pe un fișier SQLite temporar care simulează starea reală a bazei (`alembic_version = '0006_add_company_analyses'` + `init_db()` rulat peste ea) și demonstrează că `db-upgrade` creează backup-ul și urcă `alembic_version` curat la `0012_integrity_indexes_watermark` cu `0` erori!

---

### 3.3 Criterii de Acceptare (`AC`) pentru Ciclul 1 (Verificate de QA)

- **`AC-1.1` (Docker & D5):** `.dockerignore` există și exclude `.env`, `data/`, `*.db*`, `.git`, cache-urile și fișierul JSON de 368 MB; `docker-compose.yml` nu mai conține serviciul `postgres`, expune doar `127.0.0.1:8000:8000`, iar `D5` este marcat închis în `docs/CERINTE.md` și `docs/ARHITECTURA.md`.
- **`AC-1.2` (`RunQueue` Concurrency):** Toate accesările `_contexts`, `_cancel`, `_binds` din `RunQueue` sunt thread-safe sub `_guard` (fără deadlock); un test multi-thread de `resume_run` concurent pe același simbol garantează că o singură cerere câștigă, iar a doua este respinsă/nu creează dublură.
- **`AC-1.3` (`web_research` Tool Protocol):** Un test unitar în `tests/test_web_research.py` verifică explicit cazul în care conversația rămâne cu `tool_calls` deschise înainte de `NOTES_PROMPT`: mesajele trimise la `local_llm.chat` conțin câte un mesaj `role: "tool"` cu `tool_call_id` valid pentru fiecare `tool_call`, niciodată două mesaje `assistant` consecutive.
- **`AC-1.4` (`SecDiskCache` Windows Safety):** Un test în `tests/test_sec_cache.py` demonstrează că (a) o eroare la serializare/replace în `write()` nu lasă fișiere `.tmp-*.json` în directorul de cache și (b) citiri și scrieri concurente multi-thread pe aceeași cheie nu aruncă `PermissionError` sau JSON parțial.
- **`AC-1.5` (Web Security & Idempotency):** (a) `GET /settings` pe o bază goală afișează subreddit-urile implicite fără a scrie rânduri în DB și fără a mări contorul de commit-uri/scrieri; (b) `ProxyHeadersMiddleware` nu mai are `trusted_hosts="*"` implicit; (c) orice text nou din `settings.html` are traducere în `app/locales/ro/*.json` și `ARHITECTURA.md` documentează corect stocarea cheilor runtime.
- **`AC-1.6` (`trailingPegRatio`, Zero Warnings & `cli db-upgrade`):** (a) `metrics_from_info({"trailingPegRatio": 1.45})` populează `peg = 1.45` când `pegRatio` lipsește; (b) `python -m pytest -q` trece 100% cu **0 warnings**; (c) `tests/test_migrations.py` validează `db-upgrade` (backup + upgrade de la `0006` + `init_db()` la `head`).
- **`AC-1.7` (Invarianți Globali & Git):** 0 apeluri de rețea în teste, toate modulele Python modificate/noi `< 400` linii, `ticker-precision` și `quality` fără regresii, `data/app.db` neatinsă de teste, commit curat pe branch-ul `cycle-1-hardening` (fără `.env`, `data/` sau fișiere temporare) și raport complet în `docs/workflow/DEV_REPORT.md`.
