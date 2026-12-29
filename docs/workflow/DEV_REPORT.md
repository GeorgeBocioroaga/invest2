# Raport de Implementare DEV (`Invest2`)

> **Instrucțiuni pentru DEV:** Completează acest fișier la finalul implementării ciclului sau sub-ciclului activ din `docs/workflow/ARCHITECT_PLAN.md`, după ce ai rulat toate comenzile de verificare din `docs/workflow/WORKFLOW_PROTOCOL.md`. Nu modifica `ARCHITECT_PLAN.md` sau `QA_REPORT.md`.

---

## Starea Curentă

- **Ciclu / Sub-ciclu:** `Ciclu 3 (WP-09 — Investment Thesis Desk, Decision Journal & Automated Alerts)`
- **Status:** `READY_FOR_QA`
- **Model DEV:** `Claude Opus 5.6`
- **Branch:** `cycle-3-thesis-alerts`
- **Base Git SHA:** `8ff13e7`
- **HEAD Git SHA:** `98de3e5` *(commitul implementării; commiturile următoare de pe branch modifică doar acest raport)*
- **Data completării:** `2026-12-28`

---

## 1. Rezumatul Modificărilor Efectuate

**Task 3.1 — Housekeeping**
- Un profil de ponderi salvat înainte de Ciclul 2 (există `KEY_WEIGHT_FUTURE`, lipsește `KEY_WEIGHT_REVISIONS`) primește `0.0` pentru `revisions`, `quality`, `insider`.
- `/settings` are butonul „Use recommended v2 weights” (`POST /settings/weights/reset`), care salvează toate cele 7 ponderi.
- `.env.example` conține toate variabilele din Ciclurile 1–3.

**Task 3.2 — Modele și migrare**
- `InvestmentThesis`, `ThesisJournalEntry`, `MarketAlert` sunt în `app/db/thesis_models.py`, re-exportate printr-o linie în `models.py`.
- `0014` creează exact schema modelelor (un test le compară), completează ce lipsește după `init_db()` și are `downgrade()`.
- `market_alerts.symbol` nu are FK, deci un simbol analizat la cerere nu poate bloca o alertă.

**Task 3.3 — Teze și jurnal**
- Totul se validează înainte de scriere: o teză refuzată nu lasă nici rândul din `tickers`.
- Ștergerea tezei șterge și regulile ei. Jurnalul rămâne.
- Randamentul acțiunii și cel al SPY acoperă aceleași zile: se ia închiderea SPY din ziua prețului acțiunii.
- `desk_rows()` face același număr de interogări oricâte companii sunt. Excepție: o companie a cărei ultimă analiză nu are raport AI cere câteva interogări în plus, ca să găsească raportul anterior.

**Task 3.4 — Alerte**
- Detectorii sunt funcții pure. Fiecare e izolat: dacă unul dă eroare, se loghează și ceilalți merg mai departe.
- Salvarea folosește `INSERT … ON CONFLICT DO NOTHING` pe `event_key`.
- Singura rețea a jobului e indexul de depuneri SEC, prin cache-ul de pe disc (maximum o oră vechime). Fără `SEC_CONTACT_EMAIL`, cu `cached_only=True` sau după 3 erori la rând citește doar discul. Nicio tranzacție nu e deschisă în timpul cererilor.
- Titlul se salvează în engleză, iar textul și parametrii în `detail_json`, deci pagina îl arată în limba aleasă.

**Task 3.5 — Interfață**
- `/alerts`, `/watchlist` ca birou de teze, `/watchlist/{symbol}`, cardul din `/analiza/{symbol}`, `G L` și numărul de necitite în meniu, din răspunsul existent `/api/status/summary`.
- Un formular refuzat răspunde 400 și păstrează tot ce a scris utilizatorul.

**Task 3.6 — Traduceri, documentație, teste**
- `app/locales/ro/thesis.json`, `docs/ARHITECTURA.md`, `docs/CERINTE.md` și 77 de teste noi (891 → 968).

**Decizii luate în afara textului din plan**
1. **Cifrele vechi nu dau alerte.** Limita e de 14 zile pentru preț, multipli, revizii și scor, și de 100 de zile pentru marje și rapoarte financiare. Prețul fără dată din `tickers` nu contează.
2. **Joburile zilnice acoperă toate companiile urmărite** (`earnings`, `fundamentals`, insiderii), nu doar watchlist-ul. Altfel, o companie doar analizată nu ar primi niciodată alerte de raportare sau de revizii. Prețurile se aduc și pentru companiile cu note în jurnal. Candidații clasamentului nu s-au schimbat.
3. **Cheile vânzărilor**, pentru care planul nu dă un format: `insider:sales:{symbol}:{data celei mai mari vânzări}` pentru total și `insider:sale:{symbol}:{data}:{persoana}` pentru o vânzare > 20% din deținere.
4. **Ancora `watch_rule`:** perioada numită (`Q3FY26`, `FY27`) când există; altfel id-ul analizei pentru pragurile raportului, respectiv luna pentru regulile proprii.
5. **Module în plus față de plan**, ca limitele de linii să fie respectate: `thesis_rules`, `thesis_desk`, `latest_data`, `verified_overlay`, `alert_types`, `web/thesis_views`.
6. **`watch.py`:** schimbarea procentuală a unui EPS negativ avea semnul inversat; acum o pierdere care se adâncește e negativă.

---

## 2. Fișiere Create / Modificate (cu număr de linii final pentru modulele `.py`)

| Fișier | Acțiune (`Creat` / `Modificat`) | Linii finale | Scopul modificării |
|---|---|---|---|
| `.env.example` | Modificat | — | Interfață, stiluri, documentație sau configurare |
| `alembic/versions/0014_thesis_and_alerts.py` | Creat | 89 | Migrarea 0014, idempotentă, cu downgrade |
| `app/cli.py` | Modificat | 261 | Documentarea comenzii `alerts` |
| `app/core/config.py` | Modificat | 238 | `ALERTS_INTERVAL_MIN` |
| `app/db/models.py` | Modificat | 346 | Re-exportul celor 3 modele (o linie) |
| `app/db/thesis_models.py` | Creat | 78 | Cele 3 modele ORM noi și valorile lor permise |
| `app/locales/ro/pages.json` | Modificat | — | Interfață, stiluri, documentație sau configurare |
| `app/locales/ro/thesis.json` | Creat | — | Traducerile noi |
| `app/services/alert_detectors.py` | Creat | 249 | Detectorii, funcții pure |
| `app/services/alert_types.py` | Creat | 63 | `AlertDraft`, `SymbolContext` |
| `app/services/alerts.py` | Creat | 223 | Rularea, salvarea cu `ON CONFLICT DO NOTHING`, citit / ascuns |
| `app/services/analysis/watch.py` | Modificat | 313 | `rule_signature`, `named_period`, `metric_unit`, `fiscal_years`; semnul corect al reviziilor la EPS negativ |
| `app/services/insider_scoring.py` | Modificat | 206 | `cluster_size` și `cached_cik` publice |
| `app/services/latest_data.py` | Creat | 83 | Ultimul rând pe simbol (preț, scor, analiză, snapshot), pentru multe simboluri odată |
| `app/services/runtime_settings.py` | Modificat | 276 | Ponderile v2 lipsă = 0 la un profil vechi; `RECOMMENDED_WEIGHTS` |
| `app/services/thesis.py` | Creat | 188 | Salvarea tezei și a regulilor, jurnalul cu randament și exces față de SPY |
| `app/services/thesis_desk.py` | Creat | 106 | `desk_rows()` și companiile urmărite, fără N+1 |
| `app/services/thesis_rules.py` | Creat | 104 | Validarea și citirea regulilor proprii (separat, ca `thesis.py` să rămână < 260) |
| `app/services/verified_overlay.py` | Creat | 75 | Cifrele zilnice peste `verified_data`, în memorie |
| `app/tasks/jobs.py` | Modificat | 252 | Jobul `alerts`; tezele deschise intră în joburile zilnice |
| `app/tasks/scheduler.py` | Modificat | 85 | Ordinea și intervalul jobului |
| `app/web/routes/__init__.py` | Modificat | 7 | Înregistrarea rutei |
| `app/web/routes/admin.py` | Modificat | 159 | `unread_alerts` în `/api/status/summary` |
| `app/web/routes/alerts.py` | Creat | 74 | Paginile și acțiunile `/alerts` |
| `app/web/routes/analysis.py` | Modificat | 256 | Cardul tezei |
| `app/web/routes/settings.py` | Modificat | 247 | `POST /settings/weights/reset` |
| `app/web/routes/watchlist.py` | Modificat | 168 | Biroul de teze, fișa tezei, formularele |
| `app/web/static/css/console.css` | Modificat | — | Interfață, stiluri, documentație sau configurare |
| `app/web/static/js/shell.js` | Modificat | — | Interfață, stiluri, documentație sau configurare |
| `app/web/templates/alerts.html` | Creat | — | Centrul de alerte |
| `app/web/templates/analysis.html` | Modificat | — | Interfață, stiluri, documentație sau configurare |
| `app/web/templates/base.html` | Modificat | — | Interfață, stiluri, documentație sau configurare |
| `app/web/templates/partials/alert_row.html` | Creat | — | Interfață, stiluri, documentație sau configurare |
| `app/web/templates/partials/analysis/thesis_bar.html` | Creat | — | Interfață, stiluri, documentație sau configurare |
| `app/web/templates/settings.html` | Modificat | — | Interfață, stiluri, documentație sau configurare |
| `app/web/templates/thesis.html` | Creat | — | Fișa tezei |
| `app/web/templates/watchlist.html` | Modificat | — | Tabelul biroului de teze |
| `app/web/thesis_views.py` | Creat | 100 | Etichete și contextul paginilor noi |
| `docs/ARHITECTURA.md` | Modificat | — | Interfață, stiluri, documentație sau configurare |
| `docs/CERINTE.md` | Modificat | — | Interfață, stiluri, documentație sau configurare |
| `tests/test_alert_center.py` | Creat | 82 | Teste noi |
| `tests/test_alerts.py` | Creat | 381 | Teste noi |
| `tests/test_migrations.py` | Modificat | 363 | Teste 0014 și noul HEAD |
| `tests/test_thesis.py` | Creat | 368 | Teste noi |
| `tests/test_verified_overlay.py` | Creat | 48 | Teste noi |

---

## 3. Mapare pe Criteriile de Acceptare (`AC-3.1` .. `AC-3.6`)

- **`AC-3.1`:** îndeplinit. Profilul vechi nu se mai amestecă cu `0.25/0.20`, butonul de reset salvează 30/25/20/25, `.env.example` e la zi.
- **`AC-3.2`:** îndeplinit. Pe o copie a unei baze reale aflate la `0006`: `db-upgrade` cu backup → `0014`, downgrade → `0013`, din nou `head`; 0 încălcări FK. 0 fișiere din `app/` cu ≥ 400 de linii (maximul e 399, `web_research.py`, neschimbat).
- **`AC-3.3`:** îndeplinit. CRUD, reguli validate, prețul acțiunii și al SPY capturate automat, randament și exces vs SPY.
- **`AC-3.4`:** îndeplinit. Un test produce toate familiile într-o singură rulare, iar a doua rulare creează 0. Verificat și pe copia bazei reale: 153 de companii, a doua rulare 0 alerte.
- **`AC-3.5`:** îndeplinit. 0 scrieri pe rutele GET (test pe instrucțiunile SQL) și 0 cereri de rețea. Vechile `POST /watchlist` și `/watchlist/toggle` merg la fel. Paginile verificate în browser, pe desktop și 375 px, EN și RO.
- **`AC-3.6`:** îndeplinit. 968 passed, 0 warnings, 0 apeluri de rețea în pytest; SHA-256 pe `data/app.db*` identic înainte și după.

---

## 4. Teste Noi Adăugate

| Fișier test | Funcție test | Ce defect / scenariu acoperă |
|---|---|---|
| `tests/test_thesis.py` | `test_a_thesis_is_created_then_replaced_and_keeps_its_rules` | CRUD teză; salvarea nu șterge regulile |
| `tests/test_thesis.py` | `test_a_wrong_thesis_is_refused_and_nothing_is_written` | Stare, convingere, preț sau text greșite: nimic scris, nici în `tickers` |
| `tests/test_thesis.py` | `test_a_thesis_on_an_unknown_company_adds_its_ticker_not_validated` | FK spre `tickers` la un simbol nou |
| `tests/test_thesis.py` | `test_rules_are_checked_normalized_and_kept_once` | Regulile: normalizare, perioade, fără dubluri |
| `tests/test_thesis.py` | `test_a_wrong_rule_is_refused` | Metrică, operator, prag sau perioadă greșite |
| `tests/test_thesis.py` | `test_a_damaged_saved_rule_does_not_stop_the_others` | JSON stricat în bază |
| `tests/test_thesis.py` | `test_every_rule_metric_has_a_name_in_both_languages` | Etichetele tuturor metricilor, EN și RO |
| `tests/test_thesis.py` | `test_a_note_keeps_the_prices_of_its_day_and_measures_against_spy` | Randament și exces vs SPY, analiza legată |
| `tests/test_thesis.py` | `test_the_stock_and_spy_are_measured_over_the_same_days` | Excesul vs SPY când prețul acțiunii e mai vechi |
| `tests/test_thesis.py` | `test_a_note_without_known_prices_shows_no_return` | Fără preț nu se inventează un randament |
| `tests/test_thesis.py` | `test_a_note_is_deleted_only_through_its_own_company` | Ștergerea unei note a altei companii e refuzată |
| `tests/test_thesis.py` | `test_the_newer_of_the_snapshot_and_the_close_is_the_price` | Alegerea ultimului preț |
| `tests/test_thesis.py` | `test_the_desk_shows_the_watchlist_and_the_theses` | `desk_rows()`: toate coloanele și filtrul |
| `tests/test_thesis.py` | `test_the_desk_makes_the_same_number_of_queries_for_more_companies` | Fără N+1 |
| `tests/test_thesis.py` | `test_the_pages_show_the_thesis` | `/watchlist`, `/watchlist/{symbol}`, escaparea HTML, RO |
| `tests/test_thesis.py` | `test_the_analysis_page_links_the_thesis_only_when_followed` | Cardul din `/analiza` |
| `tests/test_thesis.py` | `test_get_pages_write_nothing` | 0 scrieri pe rutele GET |
| `tests/test_thesis.py` | `test_the_forms_save_and_go_back_to_their_section` | Toate rutele POST noi |
| `tests/test_thesis.py` | `test_a_refused_form_keeps_what_was_typed_and_writes_nothing` | Un formular refuzat păstrează textul scris |
| `tests/test_thesis.py` | `test_a_new_company_is_fetched_after_the_answer` | Rețeaua doar după răspuns, doar la o companie nouă |
| `tests/test_thesis.py` | `test_the_old_watchlist_form_still_works` | Compatibilitate `POST /watchlist` |
| `tests/test_thesis.py` | `test_weights_saved_before_the_new_factors_leave_them_at_zero` | Task 3.1: profilul vechi de ponderi |
| `tests/test_thesis.py` | `test_the_reset_button_saves_the_recommended_weights` | Task 3.1: butonul de reset |
| `tests/test_verified_overlay.py` | `test_overlay_writes_only_what_is_newer_and_changes_no_input` | Un număr mai vechi decât analiza nu o suprascrie |
| `tests/test_verified_overlay.py` | `test_overlay_never_mixes_fiscal_years_or_currencies` | Reviziile din alt an fiscal sau altă monedă nu se amestecă |
| `tests/test_verified_overlay.py` | `test_overlay_without_an_analysis_uses_the_daily_numbers` | Companie fără analiză |
| `tests/test_alerts.py` | `test_filings_of_the_last_14_days_by_importance` | 10-Q, 8-K 2.02 / 5.02 / 1.01 / altele, limita de 14 zile, URL |
| `tests/test_alerts.py` | `test_a_filing_index_without_items_or_filings` | Index SEC incomplet |
| `tests/test_alerts.py` | `test_a_cluster_of_three_buyers_in_the_last_30_days` | Cluster buy, limita de 30 de zile |
| `tests/test_alerts.py` | `test_an_executive_purchase_from_100k` | Pragul de 100.000 $, director vs conducere |
| `tests/test_alerts.py` | `test_large_sales_outside_a_plan` | Vânzări > 5 mil. $ sau > 20%, fără cumpărări, fără plan; o vânzare mică nu repetă alerta |
| `tests/test_alerts.py` | `test_a_threshold_of_the_report_is_announced_once_per_report` | Pragurile din raportul AI și ancora cheii |
| `tests/test_alerts.py` | `test_the_rules_of_an_open_thesis` | Regulile proprii, doar la teze deschise |
| `tests/test_alerts.py` | `test_an_old_number_meets_no_rule` | Un preț sau o marjă veche nu dă alerte |
| `tests/test_alerts.py` | `test_earnings_ahead_and_reported` | T-5, T+7, surpriza EPS, estimare negativă sau zero |
| `tests/test_alerts.py` | `test_price_targets_of_an_open_thesis` | Ținte de intrare / ieșire, preț vechi |
| `tests/test_alerts.py` | `test_eps_revisions_of_five_percent` | Revizii ±5% |
| `tests/test_alerts.py` | `test_hype_only_with_the_flag_of_a_recent_score` | `hype_risk.flag`, JSON stricat |
| `tests/test_alerts.py` | `test_every_alert_text_has_a_romanian_translation_with_the_same_fields` | Traduceri cu aceiași parametri |
| `tests/test_alerts.py` | `test_followed_companies` | `tracked_symbols()` |
| `tests/test_alerts.py` | `test_the_same_events_give_no_second_alert` | Idempotența: a doua rulare creează 0; o alertă ascunsă nu revine |
| `tests/test_alerts.py` | `test_one_run_finds_every_kind_of_event` | Toate familiile dintr-o rulare, din rândurile bazei până la alerte; a doua rulare: 0 |
| `tests/test_alerts.py` | `test_the_daily_jobs_bring_data_for_every_followed_company` | Joburile zilnice acoperă companiile analizate și cele cu jurnal |
| `tests/test_alerts.py` | `test_the_unique_key_decides_even_within_one_run` | Cheia unică și în aceeași rulare |
| `tests/test_alerts.py` | `test_a_detector_that_fails_does_not_stop_the_others` | Izolarea erorilor |
| `tests/test_alerts.py` | `test_the_sec_is_asked_only_with_an_email_and_given_up_after_three_failures` | `cached_only`, fără email, renunțare după 3 erori |
| `tests/test_alerts.py` | `test_no_transaction_is_open_while_the_sec_answers` | Nicio tranzacție deschisă în timpul cererilor |
| `tests/test_alerts.py` | `test_the_job_is_registered` | Job, ordine, interval |
| `tests/test_alerts.py` | `test_the_live_overlay_reads_the_newest_price` | `live_verified_overlay` |
| `tests/test_alert_center.py` | `test_filters_of_the_alert_center` | Filtre, filtre necunoscute, link `javascript:` refuzat, RO |
| `tests/test_alert_center.py` | `test_reading_and_dismissing` | Citit / ascuns, HTMX și 303, badge |
| `tests/test_alert_center.py` | `test_mark_all_as_read` | Read-all |
| `tests/test_alert_center.py` | `test_labels_cover_every_category_and_severity` | Etichete complete |
| `tests/test_alert_center.py` | `test_an_alert_with_damaged_details_shows_its_stored_title` | `detail_json` stricat |
| `tests/test_migrations.py` | `test_0014_creates_the_tables_of_the_models_and_takes_them_back` | Aceeași schemă ca modelele; downgrade; înapoi |
| `tests/test_migrations.py` | `test_0014_on_a_database_where_init_db_already_made_the_tables` | Idempotența cu `init_db()`, datele rămân |

---

## 5. Rezultatul Exact al Comenzilor de Verificare

```text
$ python -m pytest -q
........................................................................ [ 96%]
................................                                         [100%]
968 passed in 41.64s

$ python -m app.cli ticker-precision
kind          n  labelled ok     now    kept
plain       115        94.8%  100.0%  100.0%
cashtag      62        93.5%   98.3%  100.0%
shout        18        88.9%  100.0%  100.0%
exchange      5       100.0%  100.0%  100.0%

weighted by how common each kind is: 94.6% as labelled, 99.9% with the current rules (target 90%); real tickers kept: 100.0%
no longer extracted (wrong before): #85 BNY, #88 CATL, #89 CL, #111 MA, #145 SBC, #146 SBC, #39 PY, #59 WES, #61 XXX, #186 BYD, #187 ES

$ python -m app.cli quality   # DATABASE_URL = copie temporară, ștearsă după rulare
ticker  date       by                     green calc blue  red  red% verdict sign   min  result
AVGO    2026-11-23 gemini:gemini-2.5-fla     43    3    4   10   17%       0    0   1.4  FAIL: red_share
NVDA    2026-11-22 gemini:gemini-2.5-fla     18    1    3    0    0%       0    0   0.9  OK
AMAT    2026-11-23 local:qwen/qwen3.8-2      57    1   10    0    0%       0    0  83.3  OK
GOOGL   2026-12-24 gemini:gemini-3.8-fla     37    2    6    1    2%       0    0   3.0  OK
PLTR    (no saved report: generate one on /analiza/PLTR)
GEV     2026-11-14 local:qwen/qwen3.8-2      57    1    0    1    2%       0    0     -  OK
JPM     2026-11-23 local:qwen/qwen3.8-2      63    0   15    0    0%       0    0  66.7  OK
XOM     (no saved report: generate one on /analiza/XOM)
LLY     (no saved report: generate one on /analiza/LLY)
COST    (no saved report: generate one on /analiza/COST)

6 of 10 measured, 5 pass (at most 10% red, none in the verdict); red overall 3.6%
exit 0

$ sha256sum data/app.db*   # înainte = după
fcb34d43ea715337d7286c9aa0fd3f5f7b954f5e40bcfda1de3aef287260f5fb *data/app.db
3417ca4b23947b88f08660addae9bc76d65531dd32ce3307d3384d6454b979d9 *data/app.db-shm
36c14dfc58071f842a446d8cd0d06cb07aaf585e8eddb661fc8eb0a17d6a29ba *data/app.db-wal

$ find app -name "*.py" cu >= 400 de linii: 0

$ git status --short   # înainte de commit
M  .env.example
A  alembic/versions/0014_thesis_and_alerts.py
M  app/cli.py
M  app/core/config.py
M  app/db/models.py
A  app/db/thesis_models.py
M  app/locales/ro/pages.json
A  app/locales/ro/thesis.json
A  app/services/alert_detectors.py
A  app/services/alert_types.py
A  app/services/alerts.py
M  app/services/analysis/watch.py
M  app/services/insider_scoring.py
A  app/services/latest_data.py
M  app/services/runtime_settings.py
A  app/services/thesis.py
A  app/services/thesis_desk.py
A  app/services/thesis_rules.py
A  app/services/verified_overlay.py
M  app/tasks/jobs.py
M  app/tasks/scheduler.py
M  app/web/routes/__init__.py
M  app/web/routes/admin.py
A  app/web/routes/alerts.py
M  app/web/routes/analysis.py
M  app/web/routes/settings.py
M  app/web/routes/watchlist.py
M  app/web/static/css/console.css
M  app/web/static/js/shell.js
A  app/web/templates/alerts.html
M  app/web/templates/analysis.html
M  app/web/templates/base.html
A  app/web/templates/partials/alert_row.html
A  app/web/templates/partials/analysis/thesis_bar.html
M  app/web/templates/settings.html
A  app/web/templates/thesis.html
M  app/web/templates/watchlist.html
A  app/web/thesis_views.py
M  docs/ARHITECTURA.md
M  docs/CERINTE.md
M  docs/workflow/DEV_REPORT.md
A  tests/test_alert_center.py
A  tests/test_alerts.py
M  tests/test_migrations.py
A  tests/test_thesis.py
A  tests/test_verified_overlay.py
?? docs/OPUS_5_5_IMPLEMENTATION_PLAN.md
```

---

## 6. Note / Zone de Atenție pentru QA

1. **`python -m app.cli quality` și `alerts` apelează `init_db()`**, deci scriu în baza din `DATABASE_URL`. Rulează-le doar pe o copie temporară.
2. **`alerts` cu `SEC_CONTACT_EMAIL` în `.env` face cereri reale la SEC.** Pentru o rulare fără rețea, apelează din Python `run_alerts(db, settings, cached_only=True)`. Nu te baza pe variabila goală: în PowerShell, `$env:SEC_CONTACT_EMAIL = ""` o șterge, iar aplicația citește din nou emailul din `.env`. Am rulat jobul o dată și cu cereri reale, pe copie: 11 companii, 4 depuneri găsite, 2,5 s, 0 erori. A actualizat și cache-ul de pe disc din `data/cache/sec`.
3. **`quality`: 5 din 6 trec, ca la Ciclul 2.** Procentul total de cifre roșii e 3,6%, față de 3,0% atunci, din cauza unui raport GOOGL generat pe 24.12. Codul de bază (`8ff13e7`), rulat pe aceeași copie, dă aceleași cifre. AVGO nu trece nici acum (17% roșii, raport din 23.11).
4. **Baza reală e încă la `0013`.** Se actualizează cu `python -m app.cli db-upgrade`, cu aplicația oprită, sau la pornire prin `init_db()`, care creează tabelele fără să schimbe versiunea Alembic.
5. **Limite cunoscute:**
   - Dividendele și splitările nu sunt ajustate în jurnal; pagina o spune.
   - Când Yahoo mută data unei raportări, rândul vechi rămâne în `earnings_events` (comportament dinainte), deci pot apărea alerte pentru ambele date.
   - `/alerts` arată cel mult 200 de alerte. „Mark all as read” le marchează pe toate, și pe cele ascunse de filtru.
   - O regulă pe un indicator care vine doar din raport (de exemplu Piotroski) rămâne fără date până la o analiză; pagina o spune.
   - Un prag din raport fără predicat structurat se citește din text, ca înainte.
6. **Unde merită insistat:** `verified_overlay._year_labels` (schimbarea anului fiscal), `SymbolContext.is_current` (limitele de vechime) și cheile din `alert_detectors.py`.
7. **Revizie independentă înainte de commit:** a găsit 3 probleme importante (alerte din cifre vechi, exces vs SPY pe zile diferite, companii doar analizate fără date noi) și 2 medii. Toate 5 sunt corectate și au teste, cu o excepție: mesajul pentru regulile fără date nu are un test propriu.

---

## Istoric Cicluri Închise

- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** `+80` teste (`769 passed, 0 warnings`), auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, integrat la `0271942` (`git show 0271942:docs/workflow/DEV_REPORT.md`).
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** `+122` teste (`891 passed, 0 warnings`), integrat la `592a898` / `d189cac` / `9957e3f` (`git show d189cac:docs/workflow/DEV_REPORT.md`).
