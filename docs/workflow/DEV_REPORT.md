# Raport de Implementare DEV (`Invest2`)

> **Instrucțiuni pentru DEV:** Completează acest fișier la finalul implementării ciclului sau sub-ciclului activ din `docs/workflow/ARCHITECT_PLAN.md` (§3.4 — Sub-ciclul 3.1), după ce ai rulat toate comenzile de verificare din `docs/workflow/WORKFLOW_PROTOCOL.md`. Nu modifica `ARCHITECT_PLAN.md` sau `QA_REPORT.md`.

---

## Starea Curentă

- **Ciclu / Sub-ciclu:** `Sub-ciclul 3.1 (WP-09.1 — Remediere Constatări QA Ciclul 3)`
- **Status:** `READY_FOR_QA`
- **Model DEV:** `Claude Sonnet 5.6` *(protocolul prevede Opus 5.6)*. Același model a făcut și auditul Ciclului 3, deci re-auditul ar trebui făcut de alt model (de exemplu `Gemini 4 Neon`).
- **Branch:** `cycle-3-thesis-alerts`
- **Base Git SHA:** `6220c9c` *(cod auditat: `d968464`, față de `main` `8ff13e7`)*
- **HEAD Git SHA (cod + teste):** `9df22ce` *(după el vine doar commit-ul acestui raport)*
- **Data completării:** `2026-12-29`

---

## 1. Rezumatul Modificărilor Efectuate (`Task 3.1.1` .. `Task 3.1.4`)

**3.1.1 — Proveniență pe metrică / perioadă (`QA-3.1`, `QA-3.5`)**
- `overlay()` întoarce `OverlayDict` (subclasă de `dict`) cu `metric_dates` și `period_dates`. Analiza dă data ei numerelor pe care le conține; snapshot-ul actualizează data doar pentru multiplii, marjele și anii fiscali pe care îi scrie efectiv. Un preț fără dată nu mai este scris.
- `watch.check_watch()` atașează `matched_metric` / `matched_period`, inclusiv pentru pragurile textuale.
- `SymbolContext.is_current(metric, period)` citește data numărului; data snapshot-ului nu mai este împrumutată. `SNAPSHOT_METRICS` a dispărut.
- Pagina tezei arată „stale data” / „date vechi” pentru o regulă al cărei număr e prea vechi; valoarea apare fără „now”.

**3.1.2 — Vânzările insiderilor (`QA-3.2`)**
- `insider_events(..., covered_sales_until=)`: când există deja o alertă pe total, una nouă cere cel puțin `$100,000` vânzări neplanificate cu data după ultima vânzare numărată. `latest_date` se salvează în `params`.
- `alerts.covered_sales()` citește într-o singură interogare, înainte de `commit`, ultima dată acoperită per simbol (și din alertele ascunse).

**3.1.3 — Teste de graniță (`QA-3.3`, `QA-3.4`)** — profil v1 real (doar 4 chei cu `kv.set_raw`) și aserțiuni imediat la praguri. Cei 7 mutanți din audit pică acum testele.

**3.1.4 — P3 (`QA-3.6`, `3.7a`, `3.8`, `3.9`, `3.14`)**
- ID-uri: `Path(..., ge=1, le=2**63 - 1)` pe `alert_id` și `entry_id` → `422`.
- Preț scris de mână în jurnal → `spy_price_at_entry = None`.
- `\r\n` → `\n` înainte de limita de 20.000 de caractere.
- Câmpul `period` este dezactivat și golit pentru metricile fără perioadă (placeholder „latest value only” / „doar ultima valoare”). `thesis_rules.py` rămâne tolerant.
- Rândul de sumar de pe `/alerts` se recalculează în pagină la evenimentul `alerts-changed`.

---

## 2. Fișiere Create / Modificate (toate modulele `.py` din `app/` `< 400` linii)

| Fișier | Acțiune | Linii finale | Scopul modificării |
|---|---|---|---|
| `app/services/verified_overlay.py` | Modificat | 110 | `OverlayDict`, datele numerelor, preț fără dată nescris, ziua tabelelor de estimări |
| `app/services/analysis/watch.py` | Modificat | 330 | `matched_metric` / `matched_period` |
| `app/services/alert_types.py` | Modificat | 71 | `is_current(metric, period)` pe proveniență |
| `app/services/alert_detectors.py` | Modificat | 261 | `_met` pe metrica citită; `covered_sales_until` |
| `app/services/alerts.py` | Modificat | 244 | `covered_sales()` în rulare |
| `app/services/thesis.py` | Modificat | 190 | CRLF; fără SPY la preț scris de mână |
| `app/web/thesis_views.py` | Modificat | 110 | starea `stale`; metricile cu perioadă |
| `app/web/routes/alerts.py` | Modificat | 75 | limite pe `alert_id` |
| `app/web/routes/watchlist.py` | Modificat | 168 | limite pe `entry_id` |
| `app/web/templates/thesis.html` | Modificat | 159 | valoare veche; câmpul `period` |
| `app/web/templates/alerts.html` | Modificat | 79 | sumarul urmează rândurile |
| `app/locales/ro/thesis.json` | Modificat | 162 | „date vechi”, „doar ultima valoare” |
| `tests/test_alert_freshness.py` | Creat | 153 | `S0`–`S5` și cazurile de prospețime |
| `tests/test_alerts.py` | Modificat | 440 | `:185` corectat; praguri; regresia `QA-3.2` |
| `tests/test_thesis.py` | Modificat | 415 | profil v1; P3-uri; „stale data” în pagină |
| `tests/test_alert_center.py` | Modificat | 94 | ID-uri uriașe; sumar |
| `tests/test_verified_overlay.py` | Modificat | 61 | preț fără dată; datele din overlay |
| `tests/test_watch.py` | Modificat | 142 | metrica citită; semnul EPS negativ |

---

## 3. Mapare pe Criteriile de Acceptare (`AC-3.1.1` .. `AC-3.1.5`)

- **`AC-3.1.1` — îndeplinit.** `S0`–`S5` nu dau nicio alertă pe reguli proprii, pe praguri structurate din raport și pe praguri textuale; pagina tezei arată `stale` (`S0`–`S4`) sau `unknown` (`S5`). `test_alerts.py::test_an_old_number_meets_no_rule` trece prin `overlay()`: snapshot gol → `False`, cu `gross_margin` → `True`.
- **`AC-3.1.2` — îndeplinit.** Fereastra la +11 zile: `0` alerte; cu o vânzare de `$1,000`: `0`; cu una nouă de `$500,000`: `1`; rulare repetată: `0`.
- **`AC-3.1.3` — îndeplinit.** Mutanți aplicați pe rând pe o copie a proiectului (12: cei 7 din audit și 5 pentru logica nouă): niciunul nu supraviețuiește.
- **`AC-3.1.4` — îndeplinit.** Teste Python pentru `QA-3.6`, `3.7a`, `3.8` și „date vechi”. Comportamentul JavaScript (`3.9`, `3.14`) nu are test automat de execuție (testele verifică doar prezența lui în pagină); l-am verificat în browser pe o copie a bazei: `period` dezactivat și golit pentru `price_usd`, activ pentru `eps_actual_quarter`; după „Ascunde” și „Marchează ca citită” sumarul arată „4 din 4; necitite: 3”; 0 erori în consolă.
- **`AC-3.1.5` — îndeplinit** (vezi §5). Push-ul se face după commit-ul acestui raport.

---

## 4. Teste Noi / Corectate în Sub-ciclul 3.1 (`968` → `996`)

| Fișier test | Funcție test | Ce acoperă |
|---|---|---|
| `test_alert_freshness.py` | `test_an_old_number_raises_nothing_however_fresh_the_snapshot` (S0–S4) | `QA-3.1`, `QA-3.5` |
| | `test_a_price_without_a_date_is_not_a_price_to_check` | `S5` |
| | `test_a_number_that_was_brought_still_raises_the_alert` (3 cazuri) | alerta corectă rămâne |
| | `test_a_dated_price_and_the_limit_of_14_days` | 14 / 15 zile |
| | `test_estimate_tables_carried_over_keep_the_day_they_were_read` | tabele preluate dintr-un snapshot anterior |
| | `test_a_multiple_the_snapshot_did_not_bring_is_as_old_as_the_analysis` | multiplu nescris |
| | `test_a_number_only_the_analysis_has_is_dated_by_it` | datorie netă; trimestru numit |
| | `test_a_context_built_without_the_overlay_never_borrows_the_snapshot_date` | fallback pe `dict` simplu |
| `test_alerts.py` | `test_an_old_number_meets_no_rule` (corectat) | `QA-3.5` |
| | `test_the_limits_of_the_insider_alerts` | `QA-3.4`: 99.999 $, 5 mil. $, 20,0%, `planned=None` |
| | `test_a_sale_that_leaves_the_90_days_announces_nothing` | `QA-3.2` |
| | `test_an_alert_saved_without_its_latest_sale_counts_from_its_key` | alerte fără `latest_date` |
| `test_thesis.py` | `test_weights_saved_before_the_new_factors_leave_them_at_zero` (corectat) | `QA-3.3` |
| | `test_a_price_typed_by_hand_is_not_compared_with_spy` | `QA-3.7a` |
| | `test_line_ends_of_a_browser_count_as_one_character` | `QA-3.8` |
| | `test_the_period_field_knows_which_metrics_have_periods` | `QA-3.9` |
| | `test_an_old_number_is_shown_as_stale_not_as_met` | „date vechi” |
| | `test_an_id_too_large_for_the_database_is_refused` | `QA-3.6` |
| `test_alert_center.py` | `test_an_id_too_large_for_the_database_is_refused`, `test_the_summary_line_follows_the_rows` | `QA-3.6`, `QA-3.14` |
| `test_verified_overlay.py` | `..._without_an_analysis_uses_the_daily_numbers` (corectat), `test_overlay_dates_each_number_it_holds` | preț fără dată; datele |
| `test_watch.py` | `test_each_check_names_the_number_it_read`, `test_the_change_of_a_negative_eps` | `matched_*`; `QA-3.4` |

---

## 5. Rezultatul Exact al Comenzilor de Verificare

```text
$ python -m pytest -q
996 passed in 41.73s

$ python -m pytest -q   (cu un plugin temporar care blochează orice conexiune în afara mașinii)
network attempts blocked: 0 []
996 passed in 43.88s

$ reproducerul din QA_REPORT §3, neschimbat (tipărește S0, S1, S3, S5; S2 și S4 sunt în test_alert_freshness.py)
[]
[]
[]
[]

$ python -m app.cli ticker-precision
weighted by how common each kind is: 94.6% as labelled, 99.9% with the current rules (target 90%); real tickers kept: 100.0%

$ module din app/ cu 400 de linii sau mai multe
0

$ sha256sum data/app.db data/app.db-shm data/app.db-wal   (identic înainte și după)
fcb34d43ea715337d7286c9aa0fd3f5f7b954f5e40bcfda1de3aef287260f5fb *data/app.db
3417ca4b23947b88f08660addae9bc76d65531dd32ce3307d3384d6454b979d9 *data/app.db-shm
36c14dfc58071f842a446d8cd0d06cb07aaf585e8eddb661fc8eb0a17d6a29ba *data/app.db-wal

$ probă pe o copie temporară a bazei (ștearsă), run_alerts(cached_only=True), rețea blocată
first run {'symbols': 11, 'events': 5, 'created': 5, 'by_category': {'sec_filing': 4, 'watch_rule': 1}, 'failed_checks': 0}
second run {'symbols': 11, 'events': 5, 'created': 0, 'by_category': {}, 'failed_checks': 0}
pages 13 not 200: []
network attempts []

$ git status --short   (după commit-ul implementării)
?? docs/OPUS_5_5_IMPLEMENTATION_PLAN.md      (preexistent, necomis)

$ git log --oneline -2
9df22ce WP-09.1 (Sub-ciclul 3.1): proveniență pe metrică, vânzări fără re-alertare, teste de graniță și P3-uri QA
6220c9c Workflow: arbitraj QA Ciclu 3 și deschidere Sub-ciclu 3.1 (WP-09.1)
```

`ruff`, `mypy`, `black` și `bandit` nu sunt instalate, deci nu a rulat analiză statică.

---

## 6. Note / Zone de Atenție pentru Re-Auditul QA

**Abateri de la specificație**
1. **Ziua tabelelor de estimări.** `keep_last_tables` copiază în snapshot-ul de azi tabele citite cu până la 7 zile în urmă. Specificația spune `snapshot.as_of_date`; am folosit `tables_at` când există și nu mai scriu peste analiză rânduri citite înaintea ei. Fără asta, o regulă pe revizii putea porni pe numere vechi (constatare `HIGH` a reviziei de cod, reprodusă cu test).
2. **`alert_detectors.py` are 261 de linii.** Respectă `AC-3.1.5` (`< 400`), dar depășește limita `< 250` din `Task 3.4` al Ciclului 3. Nu l-am spart, pentru că specificația 3.1.2 cere modificările în acest modul.
3. **`QA-3.14`** este rezolvat cu o actualizare în pagină la `alerts-changed`, nu cu `hx-swap-oob`; răspunsurile serverului sunt neschimbate.

**Puncte deschise, pentru decizia Arhitectului (nemodificate)**

4. **Vânzare depusă târziu** (`MEDIUM`): „nou” se judecă după data tranzacției, cum cere specificația. O vânzare depusă după alertă, dar tranzacționată înaintea ultimei vânzări numărate, nu intră niciodată într-o alertă pe total. Variantă: comparația pe data depunerii (`filed`).
5. **Suma vânzărilor din analiză** (`MEDIUM`, preexistent): `insider_discretionary_sell_90d_usd` este considerată actuală 100 de zile, deși descrie o fereastră de 90 de zile. Variantă: termenul de 14 zile (`MARKET_METRICS`).
6. **Cheia alertei pe total** a rămas data celei mai mari vânzări. Cât timp aceasta nu se schimbă, vânzări noi de peste 100.000 $ nu dau o alertă nouă (comportament neschimbat).
7. **Alerte salvate înaintea acestui sub-ciclu** nu au `latest_date`; se folosește data din cheie (cea mai mare vânzare), deci pot anunța totalul încă o dată. Pe copia bazei reale nu existau astfel de alerte.

**Corecție `QA-3.12`:** raportul Ciclului 3 spunea „153 de companii” pentru rularea pe copia bazei reale; cifra corectă este `11` companii urmărite.

**Amânate la Ciclul 5:** `QA-3.7b/c`, `QA-3.10`, `QA-3.13`.

---

## Istoric Iteratii Anterioare

- **Ciclu 3 — Iteratia 1 (`WP-09`, `98de3e5` / `d968464` pe `cycle-3-thesis-alerts`):** `+77` teste (`968 passed, 0 warnings`; pe copia bazei reale `run_alerts(cached_only=True)` acoperă `11` companii urmărite, `AC-3.1`..`3.3`, `3.5`, `3.6` `PASS`; `AC-3.4` `FAIL_NEEDS_FIX` la auditul QA pentru `QA-3.1` + `QA-3.2`..`QA-3.4` — vezi `git show d968464:docs/workflow/DEV_REPORT.md` și `docs/workflow/QA_REPORT.md`).
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** `+122` teste (`891 passed, 0 warnings`), integrat la `592a898` / `d189cac` / `9957e3f`.
- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** `+80` teste (`769 passed, 0 warnings`), auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, integrat la `0271942`.
