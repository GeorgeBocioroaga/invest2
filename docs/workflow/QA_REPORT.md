# Raport de Audit și Verificare QA (`Invest2`)

> **Instrucțiuni pentru QA:** Citește `docs/workflow/WORKFLOW_PROTOCOL.md`, `docs/workflow/ARCHITECT_PLAN.md` (ciclul activ) și `docs/workflow/DEV_REPORT.md`. Inspectează direct codul real și `git diff` — nu presupune că raportul DEV este complet sau exact. **Nu modifica niciun fișier din `app/`, `tests/` sau `alembic/`**; scrie constatările exclusiv în acest fișier.

---

## Starea Curentă

- **Ciclu / Sub-ciclu Auditare:** `Ciclu 1 (WP-07B — Hardening Post-v6)`
- **Status:** `QA_COMPLETED`
- **Verdict Propus:** `PASS_WITH_MINOR_NOTES`
- **Model QA:** `Gemini 4 Neon (High)`
- **Base Git SHA verificat:** `bfb5ee3` (audit aplicat pe `git diff bfb5ee3` + fișierele noi din working tree, necomise la cererea utilizatorului)
- **Data auditului:** `2026-12-24`

---

## 1. Verificarea Criteriilor de Acceptare (`AC`)

| Criteriu | Verdict (`PASS` / `FAIL`) | Dovada verificării independente (fișier:linie / test / comandă rulată) |
|---|---|---|
| **`AC-1.1` (Docker & D5)** | `PASS` | `.dockerignore:1-32` exclude `**/.env`, `**/.env.*` (păstrând `!.env.example`), `data/`, `**/*.db*`, `**/*.sqlite3`, `**/*.log`, `.git`, `.venv`/`venv`, cache-urile Python/tool și `PIMS_TR_PESTICIDE_RESIDUES_MRL_LANGUAGE.json` (368 MB). Simulare independentă pe toate fișierele reale din repo: 303 fișiere incluse, **3.83 MB** total, `SUSPICIOUS_INCLUDED = ['.env.example']`. `docker-compose.yml:1-10` conține exclusiv serviciul `web` pe `127.0.0.1:8000:8000` (fără `postgres`, `pgdata`, `version:`), validat cu `docker compose config` (exit 0). Decizia `D5` este marcată închisă în `docs/CERINTE.md:224,234` și `docs/ARHITECTURA.md:361`. |
| **`AC-1.2` (`RunQueue` Concurrency)** | `PASS` | `app/services/analysis/runs.py:72-230` protejează toate accesele la `_contexts`, `_cancel`, `_binds` și `_thread` sub `self._guard` ca lock frunză (eliberat imediat, niciodată ținut peste DB, I/O sau `RunContext` → imposibilitate de deadlock). `_drop_event` (`runs.py:225-229`) previne ștergerea evenimentului de anulare al unei reluări noi de către o încercare veche. `resume_run` (`runs.py:275-290`) execută verificarea `active_run()` + `UPDATE ... WHERE status IN RESUMABLE` atomic în `begin_immediate(db)` și aruncă `AnalysisBusyError`; `app/web/routes/analysis.py:236-254` prinde `AnalysisBusyError` și returnează `409`. Probă adversarială QA fără `db.rollback()` (secvența exactă a rutei HTTP): `raw.in_transaction=False` după `SELECT`, `BEGIN IMMEDIATE` se execută efectiv; 8 fire concurente pe `analysis_run_resume()` produc `1 × 202` + `7 × 409`, `submitted=[5]`. |
| **`AC-1.3` (`web_research` Tool Protocol)** | `PASS` | `app/services/local_llm.py:119-137` implementează `tool_call_id()` și `answer_open_tool_calls()` (cu `Counter`, suportând 0/parțial/complet răspunse, id-uri lipsă sau duplicate, fără mutarea listei primite). `app/services/analysis/web_research.py:364-380` verifică `search_deadline` și între uneltele aceleiași ture, apoi apelează `answer_open_tool_calls(messages, TOOL_NOT_RUN)` înainte de `NOTES_PROMPT`, eliminând vechiul al doilea mesaj `assistant` consecutiv. Probă adversarială QA cu 4 `tool_calls` întrerupte după 0, 1, 2 și 3 unelte, caz `max_calls=1` mid-turn și id-uri duplicate/lipsă: 100% conform protocolului OpenAI / Qwen / llama.cpp. |
| **`AC-1.4` (`SecDiskCache` Windows Safety)** | `PASS` | `app/services/sec_cache.py:55-138`: `write()` închide descriptorul (`with os.fdopen(...)`) înainte de `except BaseException: _remove_quietly(tmp)`, deci fișierul `.tmp-*.json` este șters sigur pe Windows la orice excepție (`ValueError`, `RuntimeError`, `PermissionError`, `OSError`, `KeyboardInterrupt`) — confirmat în proba adversarială QA (`tmps=[]`). Separare lock-uri: `("fetch", kind, key)` în `get_or_fetch()` și lock frunză `("file", kind, key)` în `read()`/`write()`, eliminând riscul de re-entranță/deadlock și permițând citiri neblocate în timpul descărcării. `_replace()` face retry până la 5 ori pe `PermissionError` (backoff 0,02–0,30 s). Probă de stres QA cu 16 fire concurente (`get_or_fetch` + `read` + `write` pe aceeași cheie): 0 deadlock-uri, 0 erori, 0 `.tmp-*`. |
| **`AC-1.5` (Web Security & Idempotency)** | `PASS` | (a) `app/web/routes/settings.py:32-40,64-66` construiește `_subreddit_rows()` în memorie (cu `reversed()` pentru precedență identică cu `ensure_subreddits_seeded`), fără `INSERT`/`UPDATE`/`DELETE`/`commit` pe `GET /settings`; probă adversarială QA pe SQLite proaspăt și existent: `non_select=[]`, `commits=0`, `sub_cnt=0`, iar un `POST /settings` invalid face rollback curat (`sub_cnt=0`). (b) `app/core/config.py:56,211-213` + `app/main.py:37`: `TRUSTED_PROXY_HOSTS` implicit `127.0.0.1,::1` (nu `"*"`), verificat în `tests/test_security.py:130-163`. (c) Nota de stocare a cheilor din `app/web/templates/settings.html:114` are traducere RO corectă în `app/locales/ro/pages.json:109` (`test_i18n_coverage.py` trece), iar `docs/ARHITECTURA.md:222-230,365` și `docs/CERINTE.md:189` reflectă exact stocarea necriptată a cheilor adăugate în `/settings`. |
| **`AC-1.6` (`trailingPegRatio`, 0 Warnings, `db-upgrade`)** | `PASS` | (a) `app/services/finance_provider.py:181-182` folosește fallback la `_to_float(info.get("trailingPegRatio"))` când `metrics["peg"] is None` (inclusiv `NaN`, păstrând `0.0`). (b) `tests/test_web.py:89-91` setează cookie-ul pe instanța `client.cookies`; `python -m pytest -q` într-un singur proces rulează cu **769 passed in 49.47s, 0 warnings** (exit 0). (c) `app/services/db_upgrade.py:1-92`, `app/services/backup.py:42-73` și `app/cli.py:106-116,177-179,197-199` implementează `python -m app.cli db-upgrade [--no-backup]` înainte de `init_db()`, cu backup dedicat `app_before_upgrade_<ts>.db` nerotit, refuz pre-0006 neversionat și refuz `DATABASE_URL` relativ din alt director; `tests/test_migrations.py:100-248` acoperă 9 scenarii inclusiv `0006 + init_db() -> 0012`. |
| **`AC-1.7` (Invarianți Globali: <400 linii, i18n, 0 rețea, DB intactă, Git)** | `PASS` *(cu notă de proces pe Git)* | **0 apeluri de rețea externe / LM Studio 1234** (verificat cu guard pe `socket` pe toate cele 9 suite atinse: 184 passed, singura conexiune interceptată a fost portul dummy `127.0.0.1:9` configurat intenționat de `tests/conftest.py:51`). **Toate cele 12 module `.py` noi/modificate din `app/` au `< 400` linii** (maxim: `web_research.py` = 399). **Stratificare importuri curată** (`bad=[]` pe toate cele 12 module; `db_upgrade.py` plasat corect în `app/services/`). **i18n RO 100%** (`test_i18n_coverage.py` trece; toate cele 11 JSON-uri din `app/locales/ro/` valide). **`ticker-precision` = 99.9%**, **`quality` = 5/6 pass (3.0% red)** fără regresii. **`data/app.db*` complet neatinsă** (SHA-256 identic înainte și după; `alembic_version = 0006_add_company_analyses`, 27 analize). **Notă Git (`QA-1.2`):** modificările nu sunt comise pe `cycle-1-hardening` (rămase în working tree pe `sprint2-ai-integrity` la cererea explicită a utilizatorului). |

---

## 2. Verificări Adversariale & Comenzi Rulate Independent de QA

```text
=== 1) Comenzi standard (un singur proces) + integritate data/app.db* ===
DB HASH BEFORE:
  data\app.db      FCB34D43EA715337D7286C9AA0FD3F5F7B954F5E40BCFDA1DE3AEF287260F5FB
  data\app.db-shm  E1178FBDB9A158BD1CA92784DB18503329390C77E54ED2A6B34890F1D8692195
  data\app.db-wal  33AA123E2E1BC39357E54775F3F771E3027C6C3F4A4F590CB13BBB82E4402151

$ python -m pytest -q
769 passed in 49.47s (0 warnings, exit 0)

$ python -m app.cli ticker-precision
weighted by how common each kind is: 94.6% as labelled, 99.9% with the current rules (target 90%); real tickers kept: 100.0%
exit 0

$ python -m app.cli quality
6 of 10 measured, 5 pass (at most 10% red, none in the verdict); red overall 3.0%
(AVGO 17% pre-existent, neschimbat)
exit 0

DB HASH AFTER:
  data\app.db      FCB34D43EA715337D7286C9AA0FD3F5F7B954F5E40BCFDA1DE3AEF287260F5FB  [IDENTIC]
  data\app.db-shm  E1178FBDB9A158BD1CA92784DB18503329390C77E54ED2A6B34890F1D8692195  [IDENTIC]
  data\app.db-wal  33AA123E2E1BC39357E54775F3F771E3027C6C3F4A4F590CB13BBB82E4402151  [IDENTIC]

=== 2) Probă adversarială A — RunQueue._guard & begin_immediate fără db.rollback() ===
AFTER_SELECT_NO_ROLLBACK: db.in_transaction= True raw.in_transaction= False
ROUTE_NO_ROLLBACK_CONCURRENT_SAME_RUN: Counter({('AnalysisBusyError', 'AVGO'): 7, ('ok', 2, 'queued'): 1}) submitted= [2]
ROUTE_NO_ROLLBACK_CONCURRENT_TWO_RUNS: Counter({('AnalysisBusyError', 'NVDA'): 7, ('ok', 'queued'): 1}) submitted= [4]
ACTUAL_ROUTE_CONCURRENT (8 fire pe analysis_run_resume): Counter({409: 7, 202: 1}) submitted= [5]

=== 3) Probă adversarială B — SecDiskCache re-entranță, .tmp-* cleanup & stres 16 fire ===
REENTRANT_READ_WRITE_OK: {'outer': 2} stored= {'outer': 2}
WRITE_circular_EXC: ValueError tmps= []
WRITE_bad_str_EXC: RuntimeError tmps= []
WRITE_KI_EXC (KeyboardInterrupt în os.replace): tmps= []
STRESS_16T (get_or_fetch + read + write pe aceeași cheie): alive= False errs= [] tmps= []

=== 4) Probă adversarială C — GET /settings read-only (DB proaspăt & existent) + rollback POST invalid ===
FRESH_DB: status=200 non_select=[] commits=0 sub_cnt=0 kv_cnt=0
AFTER_INVALID_POST: 400 sub_cnt= 0
EXISTING_DB: status=200 non_select=[] commits=0 sub_cnt=1 kv_cnt=1

=== 5) Probă adversarială D — web_research.py protocol OpenAI tool_call_id ===
STOP_AFTER_0: truncated=True ran=0 not_run=4 OK
STOP_AFTER_1: truncated=True ran=1 not_run=3 OK
STOP_AFTER_2: truncated=True ran=2 not_run=2 OK
STOP_AFTER_3: truncated=True ran=3 not_run=1 OK
MAX_CALLS_1_MID_TURN: truncated= True roles= ['system', 'user', 'assistant', 'tool', 'tool', 'user'] tool_ids= ['a', 'b']
DUP_AND_MISSING_IDS: [('dup', False), ('dup', True), ('read_page', True), ('call', True)]

=== 6) Probă adversarială E — .dockerignore pe fișierele reale + docker compose config ===
INCLUDED_COUNT=303 TOTAL_MB=3.83
SUSPICIOUS_INCLUDED: ['.env.example']
CHECK_REQUIRED_EXCLUSIONS: .env=True, data/app.db=True, data/app.db-wal=True, data/app.db-shm=True,
  PIMS_TR_PESTICIDE_RESIDUES_MRL_LANGUAGE.json=True, .git/HEAD=True
docker compose config: exit 0 (doar serviciul web, host_ip 127.0.0.1, port 8000, volum ./data:/app/data)

=== 7) Probă adversarială F — Număr linii, straturi import, i18n, zero-network guard ===
Linii module .py modificate/create în app/:
  app/main.py (44), app/services/backup.py (73), app/services/db_upgrade.py (92),
  app/services/sec_cache.py (152), app/core/config.py (230), app/web/routes/settings.py (234),
  app/web/routes/analysis.py (254), app/cli.py (260), app/services/local_llm.py (322),
  app/services/analysis/runs.py (345), app/services/finance_provider.py (378),
  app/services/analysis/web_research.py (399).
Module >400 linii în tot app/: [('app/services/runtime_settings.py', 466)] (pre-existent la bfb5ee3, neatins).
Audit importuri pe straturi (toate cele 12 fișiere): bad=[] pentru toate.
i18n RO: NEW_SETTINGS_STR_IN_RO=True, 11/11 fișiere JSON din app/locales/ro/ valide.
Socket guard pe cele 9 suite atinse (blocare rețea externă + port 1234/80/443/8000/9):
  184 passed in 21.32s, BLOCKED_CALLS=[('create_connection', ('127.0.0.1', 9))] (portul dummy din conftest.py).
```

---

## 3. Defecte și Probleme Identificate (ordonate `P0` → `P3`)

**Niciun defect P0 sau P1 identificat.** Implementarea codului din Ciclul 1 este solidă, bine testată și trece toate verificările funcționale și adversariale. Mai jos sunt consemnate exclusiv observații de proces (`P2`) și note minore de întreținere (`P3`):

| ID | Severitate (`P0`/`P1`/`P2`/`P3`) | Locație (`fișier:linie`) | Descrierea problemei | Reproducere / Caz care pică | Direcție de remediere |
|---|---|---|---|---|---|
| `QA-1.1` | `P2` *(pre-existent / plafon)* | `app/services/runtime_settings.py:1-466` și `app/services/analysis/web_research.py:1-399` | `runtime_settings.py` are **466 linii** (pre-existent la `bfb5ee3`, peste plafonul Q-10 de 400 linii; planul menționa 388). `web_research.py` a ajuns la **399 linii** (limită exactă; orice adăugare viitoare depășește 400). | Numărare directă linii pe `app/**/*.py`. | Nu blochează Ciclul 1 (toate fișierele atinse sunt `< 400`); de planificat extragerea secțiunii Gemini din `runtime_settings.py` și separarea prompturilor/schemelor din `web_research.py` într-un ciclu viitor. |
| `QA-1.2` | `P2` *(proces Git — la cererea userului)* | Branch `sprint2-ai-integrity` (`HEAD = bfb5ee3`) | Modificările Ciclului 1 sunt necomise în working tree pe `sprint2-ai-integrity`, iar branch-ul `cycle-1-hardening` nu a fost creat (conform `DEV_REPORT.md` §6.1, la instrucțiunea utilizatorului de a nu comite). | `git status --short` afișează 23 fișiere modificate + 3 fișiere noi de ciclu necomise. | Arbitraj Arhitect: crearea branch-ului `cycle-1-hardening` / commit-ul curat și strategia de merge spre `main` (care este la `e14acf4`, cu 2 commit-uri în urma `bfb5ee3`). |
| `QA-1.3` | `P3` | `Makefile:11,14`, `.env.example` | `Makefile` mai are `docker run -p 8000:8000` (pe toate interfețele) și `db-upgrade: alembic upgrade head` (fără backup automat); `.env.example` nu documentează noua setare `TRUSTED_PROXY_HOSTS`. (În afara fișierelor permise pentru DEV în Ciclul 1.) | Inspecție `Makefile:10-15`. | Sincronizare în `WP-14` (Ciclul 5) sau într-un micro-commit de housekeeping: `127.0.0.1:8000:8000`, `$(PY) -m app.cli db-upgrade` și `TRUSTED_PROXY_HOSTS=127.0.0.1,::1` în `.env.example`. |
| `QA-1.4` | `P3` | `app/services/analysis/runs.py:78,220-229` și `.dockerignore:32` | (a) `RunQueue._binds` nu elimină `run_id` în `_finish`/`_drop_event` (creștere minoră a dicționarului în memorie pe durata procesului). (b) `.dockerignore` exclude `design-demos/**/*.png`, dar lasă `design-demos/refs/*.jpg` și `design-demos/*.html` (~600 KB; contextul total este oricum doar 3.83 MB, fără secrete). | Inspecție `runs.py:220-229` și scanare context Docker pe repo. | Opțional: `self._binds.pop(run_id, None)` când nu există altă tentativă activă; eventual `design-demos/` în `.dockerignore` dacă nu e necesar în container. |

---

## 4. Concluzie pentru Arhitect

**Recomandare: `PASS_WITH_MINOR_NOTES` — Ciclul 1 (`WP-07B`) poate fi închis fără sub-ciclu de remediere `1.1`.**

Auditul independent confirmă toate cele 6 pachete tehnice (`AC-1.1`..`AC-1.6`) și invarianții globali (`AC-1.7`): **769/769 teste trec cu 0 warnings într-un singur proces**, `0` apeluri de rețea externe, `data/app.db*` intactă (SHA-256 neschimbat), `ticker-precision` la `99.9%`, `quality` fără regresii, zero risc de deadlock în `RunQueue._guard` și `SecDiskCache._lock`, zero fișiere `.tmp-*` orfane, `GET /settings` 100% read-only, protocol OpenAI `tool_call_id` respectat în toate scenariile de întrerupere și `.dockerignore` curat (3.83 MB context, 0 secrete/DB/JSON 368 MB). Singura decizie rămasă la Arhitect este operațiunea Git (commit/branch `cycle-1-hardening` și alinierea cu `main`) și eventuala planificare a reducerii liniilor din `runtime_settings.py` (466) / `web_research.py` (399) înainte de modificări ulterioare.
