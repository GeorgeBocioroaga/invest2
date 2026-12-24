# Raport de Implementare DEV (`Invest2`)

> **Instrucțiuni pentru DEV:** Completează acest fișier la finalul implementării ciclului sau sub-ciclului activ din `docs/workflow/ARCHITECT_PLAN.md`, după ce ai rulat toate comenzile de verificare din `docs/workflow/WORKFLOW_PROTOCOL.md`. Nu modifica `ARCHITECT_PLAN.md` sau `QA_REPORT.md`.

---

## Starea Curentă

- **Ciclu / Sub-ciclu:** `Ciclu 1 (WP-07B — Hardening Post-v6)`
- **Status:** `READY_FOR_QA`
- **Model DEV:** `Claude Opus 5.6`
- **Branch:** `sprint2-ai-integrity` (branch-ul `cycle-1-hardening` nu a fost creat, vezi §6.1)
- **Base Git SHA:** `bfb5ee3`
- **HEAD Git SHA:** `bfb5ee3` + modificări necomise în working tree (la cererea utilizatorului: fără `git commit`)
- **Data completării:** `2026-12-24`

---

## 1. Rezumatul Modificărilor Efectuate

**Task 1.1 — Docker și D5**
- `.dockerignore` nou. Tiparele au prefixul `**/`, pentru că în Docker un `*.pyc` simplu se potrivește doar în rădăcină. `.env.example` rămâne în imagine.
- `docker-compose.yml` are doar serviciul `web`; au dispărut `db`, `pgdata` și cheia `version`.
- Verificat cu un build real (`FROM scratch` + `COPY . /app`): contextul are 4 MB și 355 de intrări, fără `.env`, `data/`, `*.db*`, `.git`, `*.log`, cache-uri sau fișierul de 368 MB.

**Task 1.2 — `RunQueue` și `resume_run`**
- Fiecare acces la `_contexts`, `_cancel` și `_binds` ține `_guard`, doar cât durează accesul; nicio operație DB nu se face sub el.
- `resume_run` verifică și actualizează într-un singur `begin_immediate(db)`. Dacă simbolul are deja o rulare activă (inclusiv chiar aceasta), aruncă `AnalysisBusyError`, iar ruta răspunde `409` cu același JSON ca înainte. O rulare care nu mai e reluabilă se întoarce neschimbată și nu se mai trimite la coadă.
- În plus: curățenia de la finalul unei încercări nu mai șterge evenimentul de anulare al unei reluări trimise între timp, iar evenimentul se ia înainte de revendicarea rândului.

**Task 1.3 — protocolul tool-call**
- `local_llm.answer_open_tool_calls()` adaugă câte un mesaj `tool` pentru fiecare apel rămas fără răspuns, inclusiv când doar o parte din apeluri au răspuns sau id-urile lipsesc ori se repetă.
- **Schimbare de comportament:** în codul vechi, ramura reparată nu putea fi atinsă, fiindcă toate uneltele unui tur rulau până la capăt. Acum bugetul de căutare se verifică și între uneltele aceluiași tur, deci timpul rezervat notelor nu mai e consumat de ele.

**Task 1.4 — `SecDiskCache`**
- Fișierul temporar se șterge la orice excepție. O eroare de disc se loghează, ca înainte; o eroare de serializare se propagă, tot ca înainte.
- `read()` și `write()` folosesc un lock per cheie, ținut doar cât se citește sau se înlocuiește fișierul. Lock-ul de descărcare din `get_or_fetch` e separat, deci nu există re-entranță și un cititor nu așteaptă descărcarea altuia.
- `os.replace` se reîncearcă de cel mult 5 ori (0,3 s în total) la `PermissionError`, pentru alte procese (CLI, antivirus), pe care lock-ul din proces nu le acoperă.

**Task 1.5 — granițe web**
- `TRUSTED_PROXY_HOSTS` (implicit `127.0.0.1,::1`) ajunge în `ProxyHeadersMiddleware`.
- `GET /settings` doar citește; subreddit-urile implicite se adaugă la afișare, în memorie.
- `POST /settings` scrie întâi implicitele. Fără asta, un subreddit scos de utilizator la prima salvare ar fi reapărut activ la următoarea ingestie.
- Notă în `/settings` despre stocarea cheilor (EN + RO); actualizate `ARHITECTURA.md` §5, §6.1, §7 și `CERINTE.md` Q-07, §7, D5.

**Task 1.6 — PEG, warnings, `db-upgrade`**
- `peg` folosește `trailingPegRatio` când `pegRatio` lipsește sau e NaN.
- Cookie-ul din `test_settings_save_and_validation` se setează pe client: 0 warnings.
- `python -m app.cli db-upgrade [--no-backup]`, în `app/services/db_upgrade.py`. Nu e în `app/db`, pentru că folosește `services/backup.py`, iar `app/db` nu poate importa din servicii.
- Copia e mereu nouă, `app_before_upgrade_<data>_<ora>.db`, prin `backup_database(..., name=...)`. Copia zilnică `app_auto_*` se face o dată pe zi, deci putea fi veche de câteva ore la migrare. Dacă copia eșuează, nu se migrează nimic.
- O bază creată doar de `init_db()` (fără `alembic_version`) e marcată întâi `0006`; altfel `0001` ar eșua cu „table already exists”.
- Refuză, înainte de orice modificare, o bază neversionată mai veche de `0006` și un `DATABASE_URL` relativ rulat din alt folder.

---

## 2. Fișiere Create / Modificate (cu număr de linii final pentru modulele `.py`)

| Fișier | Acțiune (`Creat` / `Modificat`) | Linii finale | Scopul modificării |
|---|---|---|---|
| `.dockerignore` | Creat | — | 1.1 |
| `docker-compose.yml` | Modificat | — | 1.1, D5 |
| `app/services/analysis/runs.py` | Modificat | 345 | 1.2 |
| `app/web/routes/analysis.py` | Modificat | 254 | 1.2, `409` |
| `app/services/local_llm.py` | Modificat | 322 | 1.3, `answer_open_tool_calls` |
| `app/services/analysis/web_research.py` | Modificat | 399 | 1.3 |
| `app/services/sec_cache.py` | Modificat | 152 | 1.4 |
| `app/core/config.py` | Modificat | 230 | 1.5, `TRUSTED_PROXY_HOSTS` |
| `app/main.py` | Modificat | 44 | 1.5 |
| `app/web/routes/settings.py` | Modificat | 234 | 1.5 |
| `app/web/templates/settings.html`, `app/locales/ro/pages.json` | Modificat | — | 1.5, nota despre chei |
| `app/services/finance_provider.py` | Modificat | 378 | 1.6, PEG |
| `app/services/backup.py` | Modificat | 73 | 1.6, parametrul `name` |
| `app/services/db_upgrade.py` | Creat | 92 | 1.6 |
| `app/cli.py` | Modificat | 260 | 1.6 |
| `docs/ARHITECTURA.md`, `docs/CERINTE.md` | Modificat | — | 1.5, D5 |
| `tests/test_run_queue_concurrency.py` | Creat | 281 | 1.2 |
| `tests/test_{sec_cache,web_research,web,security,migrations,backup,finance_and_settings}.py` | Modificat | 354 / 554 / 228 / 274 / 248 / 44 / 145 | 1.1, 1.3 – 1.6 |

---

## 3. Mapare pe Criteriile de Acceptare (`AC-1.1` .. `AC-1.7`)

- **`AC-1.1`:** Îndeplinit. Teste pe regulile `.dockerignore`, build real al contextului, `docker compose config` valid; D5 închisă în ambele documente.
- **`AC-1.2`:** Îndeplinit. 8 fire reiau simultan aceeași rulare: una câștigă, 7 primesc `AnalysisBusyError`. Testat și cu două rulări ale aceluiași simbol și cu `start_run` concurent.
- **`AC-1.3`:** Îndeplinit. Testul verifică mesajele trimise efectiv la `local_llm.chat` înainte de `NOTES_PROMPT`.
- **`AC-1.4`:** Îndeplinit. (a) și (b) testate pe NTFS real; testul concurent pica pe codul vechi.
- **`AC-1.5`:** Îndeplinit. Testul interceptează SQL-ul și commit-urile: doar `SELECT`, 0 commit, 0 rânduri scrise.
- **`AC-1.6`:** Îndeplinit. (a) PEG 1,45; (b) 769 passed, 0 warnings; (c) `0006` + `init_db()` → `0012`, cu copie făcută înainte de migrare.
- **`AC-1.7`:** Parțial, din cauza instrucțiunii de a nu comite: **commit-ul pe `cycle-1-hardening` nu e făcut**. Restul e îndeplinit: testele noi folosesc doar dubluri locale, modulele atinse au sub 400 de linii, iar SHA-256 al `data/app.db*` e identic înainte și după toate rulările.

---

## 4. Teste Noi Adăugate

80 de cazuri noi (689 → 769). Au fost scrise înaintea codului și rulate pe `bfb5ee3`, unde cele care reproduc defecte au picat; ultimele 3 (două refuzuri `db-upgrade`, curățarea evenimentului) au venit după review.

| Fișier test | Funcție test | Ce defect / scenariu acoperă |
|---|---|---|
| `test_run_queue_concurrency.py` | `test_concurrent_resumes_of_one_run_queue_it_once`, `..._of_two_runs_of_a_symbol_start_only_one`, `test_resume_and_a_new_generation_at_once_start_only_one` | D-02: rulări duble |
| | `test_different_symbols_resume_independently`, `test_a_finished_run_is_not_resumed` | D-02: cazuri vecine |
| | `test_resume_route_answers_409_when_another_run_starts_in_between` | D-02: cursa dintre rută și tranzacție |
| | `test_every_access_to_the_queue_dictionaries_holds_the_guard` | D-02: niciun acces fără `_guard`, nicio sesiune DB sub el |
| | `test_a_run_resumed_while_the_old_attempt_ends_keeps_its_cancel_event`, `test_a_run_cancelled_while_queued_leaves_nothing_behind`, `test_polling_and_cancelling_while_the_worker_runs` | D-02: evenimente de anulare, firul worker real |
| `test_web_research.py` | `test_tool_calls_left_open_by_the_time_budget_are_answered_before_the_notes`, `test_answer_open_tool_calls*` | D-03 |
| `test_sec_cache.py` | `test_a_value_that_cannot_be_serialised_leaves_no_temporary_file`, `test_a_failed_replace_leaves_no_temporary_file`, `test_a_replace_refused_for_a_moment_is_retried` | D-04 (a) |
| | `test_concurrent_reads_and_writes_of_one_key`, `test_a_stored_value_is_read_while_another_thread_downloads_the_key` | D-04 (b) |
| `test_web.py` | `test_get_settings_*` (2), `test_a_default_subreddit_removed_on_the_first_save_stays_off`, `test_settings_says_where_the_added_keys_are_stored` | D-05 |
| `test_security.py` | `test_forwarded_headers_*`, `test_trusted_proxy_hosts_setting`, `test_every_peer_is_trusted_only_when_asked_for`, `test_the_app_uses_the_trusted_proxy_setting` | D-05 |
| | `test_compose_runs_only_the_web_service`, `test_the_docker_image_*` (2) | D-01, D5 |
| `test_migrations.py` | `test_db_upgrade_*` (9) | D-06 |
| `test_backup.py` | `test_a_named_backup_is_always_new_and_rotates_nothing` | D-06 |
| `test_finance_and_settings.py` | `test_peg_falls_back_to_the_trailing_ratio` | D-07 |

---

## 5. Rezultatul Exact al Comenzilor de Verificare

**1) `python -m pytest -q`** — toată suita, împărțită în 4 grupuri de fișiere rulate simultan (`python -m pytest -q -p no:cacheprovider <fișiere>`), toate cele 57 de fișiere incluse. Pe codul final **nu** am rulat comanda într-un singur proces; baseline-ul pe `bfb5ee3` a fost rulat așa (689 passed, 1 warning, 51.59s).

```text
== part 1/4
281 passed in 15.79s
== part 2/4
207 passed in 12.91s
== part 3/4
162 passed in 14.61s
== part 4/4
119 passed in 6.64s
files: 57
TOTAL passed=769 failed=0 warnings=0
exit 0
```

**2) `python -m app.cli ticker-precision`**

```text
kind          n  labelled ok     now    kept
plain       115        94.8%  100.0%  100.0%
cashtag      62        93.5%   98.3%  100.0%
shout        18        88.9%  100.0%  100.0%
exchange      5       100.0%  100.0%  100.0%

weighted by how common each kind is: 94.6% as labelled, 99.9% with the current rules (target 90%); real tickers kept: 100.0%
no longer extracted (wrong before): #85 BNY, #88 CATL, #89 CL, #111 MA, #145 SBC, #146 SBC, #39 PY, #59 WES, #61 XXX, #186 BYD, #187 ES
exit 0
```

**3) `python -m app.cli quality`** (exit 0). AVGO era peste țintă și înainte (17%, vezi `CERINTE.md` Q-01); verificatorul nu a fost modificat.

```text
ticker  date       by                     green calc blue  red  red% verdict sign   min  result
AVGO    2026-11-23 gemini:gemini-2.5-fla     43    3    4   10   17%       0    0   1.4  FAIL: red_share
NVDA    2026-11-22 gemini:gemini-2.5-fla     18    1    3    0    0%       0    0   0.9  OK
AMAT    2026-11-23 local:qwen/qwen3.8-2      57    1   10    0    0%       0    0  83.3  OK
GOOGL   2026-11-23 local:qwen/qwen3.8-2      64    2   13    0    0%       0    0  67.9  OK
PLTR    (no saved report: generate one on /analiza/PLTR)
GEV     2026-11-14 local:qwen/qwen3.8-2      57    1    0    1    2%       0    0     -  OK
JPM     2026-11-23 local:qwen/qwen3.8-2      63    0   15    0    0%       0    0  66.7  OK
XOM     (no saved report: generate one on /analiza/XOM)
LLY     (no saved report: generate one on /analiza/LLY)
COST    (no saved report: generate one on /analiza/COST)

6 of 10 measured, 5 pass (at most 10% red, none in the verdict); red overall 3.0%
```

**4) `git status --short`**

```text
M app/cli.py
 M app/core/config.py
 M app/locales/ro/pages.json
 M app/main.py
 M app/services/analysis/runs.py
 M app/services/analysis/web_research.py
 M app/services/backup.py
 M app/services/finance_provider.py
 M app/services/local_llm.py
 M app/services/sec_cache.py
 M app/web/routes/analysis.py
 M app/web/routes/settings.py
 M app/web/templates/settings.html
 M docker-compose.yml
 M docs/ARHITECTURA.md
 M docs/CERINTE.md
 M tests/test_backup.py
 M tests/test_finance_and_settings.py
 M tests/test_migrations.py
 M tests/test_sec_cache.py
 M tests/test_security.py
 M tests/test_web.py
 M tests/test_web_research.py
?? .dockerignore
?? app/services/db_upgrade.py
?? docs/OPUS_5_5_IMPLEMENTATION_PLAN.md
?? docs/workflow/
?? tests/test_run_queue_concurrency.py
```

`docs/OPUS_5_5_IMPLEMENTATION_PLAN.md` și `docs/workflow/` erau neversionate dinainte.

**Verificare suplimentară:** `db-upgrade` pe o copie temporară a `data/backups/app_auto_2026-11-27.db`: `0006` → `0012`, 27 de analize înainte și după, `integrity_check` ok, 0 violări FK; a doua rulare nu a schimbat versiunea. **Nu** a fost rulat pe `data/app.db`, care rămâne la `alembic_version = 0006`.

---

## 6. Note / Zone de Atenție pentru QA

1. **Commit și branch.** Protocolul §4.8 cere commit pe `cycle-1-hardening`; instrucțiunea utilizatorului a fost să nu fac commit. Auditați `git diff bfb5ee3` plus fișierele neversionate, nu `bfb5ee3..HEAD`. De decis cine creează branch-ul; `main` e la `e14acf4`, cu două commit-uri în urmă.
2. **`app/services/runtime_settings.py` are 466 de linii**, și la `bfb5ee3` (planul spune 388). Încalcă Q-10 dinainte; nu l-am atins. Partea Gemini s-ar putea muta într-un modul separat.
3. **`web_research.py` are 399 de linii:** orice adăugare viitoare cere întâi o împărțire.
4. **De insistat la 1.3:** verificarea bugetului între unelte schimbă comportamentul la limita de timp.
5. **Proxy:** `uvicorn` din linia de comandă are propriul filtru pentru aceleași headere (`FORWARDED_ALLOW_IPS`, implicit `127.0.0.1`), independent de `TRUSTED_PROXY_HOSTS`. Documentat în `ARHITECTURA.md` §7.
6. **Copiile `app_before_upgrade_*`** nu se rotesc: ~120 MB la fiecare `db-upgrade`, de șters manual.
7. **În afara fișierelor permise pentru DEV, lăsate neatinse:** `.env.example` (lipsește `TRUSTED_PROXY_HOSTS`), `README.md` (lipsește `db-upgrade`), `Makefile` (`docker-run` publică portul pe toate interfețele, iar `db-upgrade` rulează Alembic fără backup).
8. **Review independent** (agent separat, doar citire): nimic la P0 – P2, patru P3, toate tratate; după ele a fost rulată din nou toată suita.
