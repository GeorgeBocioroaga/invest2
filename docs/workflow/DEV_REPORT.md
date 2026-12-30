# Raport de Implementare DEV (`Invest2`)

> **Instrucțiuni pentru DEV:** Completează acest fișier la finalul implementării ciclului sau sub-ciclului activ din `docs/workflow/ARCHITECT_PLAN.md` (§3.10–§3.11 — Sub-ciclul 3.4), după ce ai rulat toate comenzile de verificare din `docs/workflow/WORKFLOW_PROTOCOL.md`. Nu modifica `ARCHITECT_PLAN.md` sau `QA_REPORT.md`. **La finalul răspunsului tău în chat, emite promptul gata de lipit pentru QA (`Gemini 4 Neon`, sesiune nouă)!**

---

## Starea Curentă

- **Ciclu / Sub-ciclu:** `Sub-ciclul 3.4 (WP-09.4 — Atomicitate begin_immediate, Praguri watch.py, SPY Jurnal & tables_at Revizii)`
- **Status:** `READY_FOR_QA`
- **Model DEV:** `Claude Opus 5.6`
- **Branch:** `cycle-3-thesis-alerts`
- **Base Git SHA:** `e681c03` *(cod Sub-ciclul 3.3: `dc299b4`; `main` `8ff13e7`)*
- **HEAD Git SHA:** `a917658` *(cod și teste; commitul următor modifică doar acest raport)*
- **Data completării:** `2026-12-30`

---

## 1. Rezumatul Modificărilor Efectuate (`Task 3.4.1` .. `Task 3.4.4`)

**Task 3.4.1 — cereri simultane (`QA-3.30`)**
- Toate rutele `POST /watchlist/{symbol}/*` citesc și scriu în `with begin_immediate(db)`, inclusiv ștergerile. Un formular refuzat face `rollback` la ieșirea din bloc, înainte de `_refused`.

**Task 3.4.2 — praguri și perioade (`QA-3.31`, `3.32`, `3.33`, `3.38`, `3.39`)**
- Citirea textului s-a mutat în `watch_text.py`; `watch.py` păstrează datele și predicatele.
- `3.31`: o metrică trimestrială citește ultimul trimestru doar la perioada goală sau `latest`. Orice altceva decât un trimestru scris ca `Q3 FY27` dă `unknown`, fără perioadă.
- `3.32`: numărul de după „from”, „de la”, „față de”, „vs” sau „compared to” este punctul de plecare. Pragul este următorul număr, și numai dacă „below” sau „above” stă chiar înaintea lui.
- `3.33`: nivelul în dolari cere moneda scrisă; un procent se compară cu mărimea schimbării; un număr de revizii dă `unknown`.
- `3.38`, `3.39`: un an fiscal este găsit oricum ar fi scris („fy 2027”, „FY'27”, „FY27E”, „fiscal 2027”); unul absent dă `unknown`.

**Task 3.4.3 — SPY și jurnalul (`QA-3.34`, `QA-3.35`)**
- `_benchmark` cere un preț cu dată și o închidere SPY cu cel mult 5 zile mai veche, la salvare și la afișare.
- Un simbol cu note rămâne în `/watchlist` și are bara cu link pe `/analiza/{symbol}`, și fără teză sau watchlist.

**Task 3.4.4 — ziua tabelelor de estimări (`QA-3.36`)**
- `revision_events` folosește `tables_day` pentru vârstă și pentru luna din cheie.

**Consecințe de știut**
1. Reguli cu semn explicit („<-5%”, „sub -2% în 30 zile”) se pot evalua acum; înainte dădeau mereu `unknown`.
2. Un prag cu procent și sumă în dolari în aceeași frază dă `unknown`: nu se știe de care ține „more than”.
3. O notă scrisă la un preț fără dată (doar câmpul din `tickers`) nu mai primește preț SPY, deci nici exces.
4. Pe `/watchlist` pot apărea companii care au doar note. Subtitlul paginii vorbește în continuare doar de watchlist și teze.

---

## 2. Fișiere Create / Modificate (cu număr de linii final pentru modulele `.py`, toate `< 400`)

| Fișier | Acțiune (`Creat` / `Modificat`) | Linii finale | Scopul modificării |
|---|---|---|---|
| `app/services/analysis/watch_text.py` | `Creat` | `169` | Citirea textului: trimestre, numere, praguri, revizii |
| `app/services/analysis/watch.py` | `Modificat` | `325` | Perioade trimestriale și ani fiscali; folosește `watch_text` |
| `app/web/routes/watchlist.py` | `Modificat` | `172` | `begin_immediate` pe rutele unei companii |
| `app/services/thesis.py` | `Modificat` | `194` | `MAX_BENCHMARK_LAG_DAYS` |
| `app/services/thesis_desk.py` | `Modificat` | `108` | Simbolurile cu note în desk |
| `app/web/thesis_views.py` | `Modificat` | `114` | Bara tezei și pentru simbolurile cu note |
| `app/services/verified_overlay.py` | `Modificat` | `110` | `tables_day` public |
| `app/services/alert_detectors.py` | `Modificat` | `274` | `tables_day` în `revision_events` |
| `tests/test_watch.py` | `Modificat` | `354` | Praguri, revizii, perioade |
| `tests/test_thesis.py` | `Modificat` | `550` | Cereri simultane, SPY, jurnal |
| `tests/test_alerts.py` | `Modificat` | `531` | Ziua tabelelor de estimări |
| `app/web/templates/partials/analysis/thesis_bar.html`, `app/locales/ro/thesis.json` | `Modificat` | — | Textul „Note salvate în jurnalul de decizii” |
| `docs/workflow/DEV_REPORT.md` | `Modificat` | — | Acest raport |

---

## 3. Mapare pe Criteriile de Acceptare (`AC-3.4.1` .. `AC-3.4.5`)

- **`AC-3.4.1`:** îndeplinit. Două reguli simultane: `[303, 303]`, ambele păstrate. Două salvări inițiale: `[303, 303]`. Testele opresc prima scriere până a citit și cealaltă cerere, deci pică mereu fără lock.
- **`AC-3.4.2`:** îndeplinit. Blocul QA dă valorile cerute (§5). Pe copia bazei reale, alerta falsă `SMCI` apare cu `e681c03` și nu mai apare cu codul nou.
- **`AC-3.4.3`:** îndeplinit. SPY vechi de 6 sau 30 de zile nu se folosește, de 0 sau 5 zile da; jurnalul rămâne accesibil, EN și RO.
- **`AC-3.4.4`:** îndeplinit. Tabele de 21 de zile: nicio alertă. Tabele din ianuarie într-un snapshot din februarie: cheia rămâne pe ianuarie.
- **`AC-3.4.5`:** îndeplinit. 1401 de teste într-un singur proces, 0 warnings, 0 cereri de rețea; 0 fișiere `.py` din `app/` cu ≥ 400 de linii; `data/app.db*` neschimbat; `main` neatins; promptul QA emis în chat.

---

## 4. Teste Noi / Corectate în Sub-ciclul 3.4

333 de cazuri noi (1068 → 1401).

| Fișier test | Funcție test | Ce defect / scenariu QA acoperă |
|---|---|---|
| `tests/test_thesis.py` | `test_two_rules_sent_at_once_are_both_kept`, `test_a_new_company_saved_twice_at_once_gives_no_error`, `test_the_same_thing_deleted_twice_at_once`, `test_the_same_note_deleted_twice_at_once`, `test_a_refused_form_releases_the_database` | `QA-3.30` |
| `tests/test_watch.py` | `test_a_quarterly_figure_reads_the_quarter_it_names`, `test_any_other_period_of_a_quarterly_figure_is_unknown`, `test_a_quarter_missing_from_the_estimates_never_reads_the_year` (mai multe scrieri) | `QA-3.31` |
| `tests/test_watch.py` | `test_a_starting_point_is_not_a_threshold`, `test_the_size_of_a_fall_is_not_a_level`, `test_thresholds_on_verified_values_in_english_and_romanian` *(actualizat)* | `QA-3.32` |
| `tests/test_watch.py` | `test_what_is_neither_a_change_nor_a_level_is_unknown`, `test_a_percent_is_compared_with_the_size_of_the_change`, `test_a_percent_without_a_clear_side_is_unknown`, `test_a_level_in_dollars_is_compared_with_the_consensus`, `test_a_consensus_that_only_says_where_it_started_is_unknown` | `QA-3.33` |
| `tests/test_watch.py` | `test_a_fiscal_year_reads_its_own_row_however_written`, `test_a_fiscal_year_missing_from_the_estimates_is_unknown`, `test_a_period_that_only_mentions_a_year_reads_the_year_of_the_metric`, `test_the_latest_consensus_names_the_year_it_read` | `QA-3.38`, `QA-3.39` |
| `tests/test_thesis.py` | `test_an_old_spy_close_does_not_go_with_a_newer_price`, `test_a_note_is_not_measured_with_an_old_spy_close_of_today`, `test_a_price_without_a_date_has_no_spy_close` | `QA-3.34` |
| `tests/test_thesis.py` | `test_the_journal_stays_reachable_without_a_thesis_or_the_watchlist` | `QA-3.35` |
| `tests/test_alerts.py` | `test_eps_revisions_have_the_day_their_tables_were_read` | `QA-3.36` |

---

## 5. Rezultatul Exact al Comenzilor de Verificare

Garda de rețea refuză și notează orice conexiune. Adresele notate sunt cele scrise în testele SSRF vechi (`test_security.py`, `test_web_research.py`), pe care aplicația le refuză.

```text
$ python -m pytest -q   # un singur proces, cu garda de rețea (ultimele linii)
........................................................................ [ 92%]
........................................................................ [ 97%]
.................................                                        [100%]
NETGUARD hits=6 ['::ffff:127.0.0.1', '::ffff:10.0.0.5', '169.254.169.254', '10.1.2.3', '0.0.0.0', '10.0.0.5']
1401 passed in 53.37s

$ PYTHONPATH=. python <primul bloc de reproducere, QA_REPORT.md §4>   # 3.37 = amânat în Ciclul 5
3.31 'Q1 FY27' ('pending', None, 'Q1 FY27')
3.31 'FY27' ('unknown', None, None)
3.31 'FY27 Q1' ('unknown', None, None)
3.31 '1Q FY27' ('unknown', None, None)
3.32 ('unknown', None, None)
3.33a ('unknown', None, 'FY27')
3.33b ('not_met', -0.1, 'FY27')
3.36 tables read 21 days before: []
3.37 year_ago 10.00 -> 10.15 | FY27 row now 10.0
3.37 year_ago 10.00 -> 10.5 | FY27 row now 11.0

$ PYTHONPATH=. python <al doilea bloc>
3.30 two rules at once: [303, 303] kept 2
3.30 first save twice at once: [303, 303]
3.34: scriptul se oprește cu TypeError la formatarea excesului, fiindcă excess_pct este acum None (rezultatul cerut)

$ run_alerts(cached_only=True) de două ori, pe copii temporare ale bazei reale, migrate la 0014
cod nou (3.4):
rulare 1 {'symbols': 11, 'events': 3, 'created': 3, 'by_category': {'sec_filing': 3}, 'failed_checks': 0}
rulare 2 {'symbols': 11, 'events': 3, 'created': 0, 'by_category': {}, 'failed_checks': 0}
3 alerte; praguri: [] ; SMCI: []
cod e681c03:
rulare 1 {'symbols': 11, 'events': 4, 'created': 4, 'by_category': {'sec_filing': 3, 'watch_rule': 1}, 'failed_checks': 0}
rulare 2 {'symbols': 11, 'events': 4, 'created': 0, 'by_category': {}, 'failed_checks': 0}
4 alerte; praguri: [('SMCI', 'Report threshold reached: Net Debt Decrease from $2.3 billion (now $2.27 B)')] ; SMCI: ['watch_rule']

$ pragurile din toate cele 28 de analize salvate (67), cod nou față de e681c03: 4 diferențe
GEV | Revizii EPS FY27 (30 zile) | >5 revizii în jos vs <3 în sus: not_met -> unknown
SMCI | Net Debt | Decrease from $2.3 billion: met -> unknown
GOOGL | Revizii EPS FY27 (30 zile) | <-5%: unknown -> not_met (-1.7)
JPM | Revizia estimărilor EPS FY27 | sub -2% în 30 zile: unknown -> not_met (0.3)

$ mutanți, fiecare pe o copie temporară a proiectului (numărul de teste care pică): 35 din 35 opriți
OPRIT  3.30 jurnalul fara lock: 1
OPRIT  3.30 regulile fara lock: 1
OPRIT  3.30 stergerea notei fara lock: 1
OPRIT  3.30 stergerea tezei fara lock: 1
OPRIT  3.30 teza fara lock: 2
OPRIT  3.31 forme lipite ignorate: 87
OPRIT  3.31 matched_period repeta cererea: 96
OPRIT  3.31 orice perioada citeste ultimul trimestru: 96
OPRIT  3.32 baza nu se sare: 30
OPRIT  3.32 cu peste 2 puncte citit ca prag: 2
OPRIT  3.32 dupa baza nu se cere comparator: 4
OPRIT  3.32 eticheta 3Q citita ca numar: 1
OPRIT  3.32 eticheta Q3 citita ca numar: 3
OPRIT  3.32 from over X ca tinta: 1
OPRIT  3.32 perioada masurata ramane: 2
OPRIT  3.32 punctele citite ca prag: 1
OPRIT  3.32 raportat la ca tinta: 2
OPRIT  3.33 cel mult 10% citit ca peste: 6
OPRIT  3.33 din 5% in 10% citit dupa semn: 1
OPRIT  3.33 doar semnul, in sus: 1
OPRIT  3.33 doar semnul: 4
OPRIT  3.33 fara up to: 3
OPRIT  3.33 ferestrele de zile raman: 3
OPRIT  3.33 numar de revizii ca prag de semn: 6
OPRIT  3.33 procent si suma in dolari: 2
OPRIT  3.34 limita 4 zile: 1
OPRIT  3.34 limita 6 zile: 1
OPRIT  3.35 bara fara jurnal: 1
OPRIT  3.35 desk fara jurnal: 1
OPRIT  3.36 luna din snapshot: 1
OPRIT  3.36 varsta din snapshot: 1
OPRIT  3.38 1y raporteaza anul curent: 4
OPRIT  3.38 an absent raspuns de cel curent: 21
OPRIT  3.39 anul mentionat in treacat: 3
OPRIT  3.39 anul pe 4 cifre: 15

$ python -m app.cli ticker-precision
kind          n  labelled ok     now    kept
plain       115        94.8%  100.0%  100.0%
cashtag      62        93.5%   98.3%  100.0%
shout        18        88.9%  100.0%  100.0%
exchange      5       100.0%  100.0%  100.0%

weighted by how common each kind is: 94.6% as labelled, 99.9% with the current rules (target 90%); real tickers kept: 100.0%
no longer extracted (wrong before): #85 BNY, #88 CATL, #89 CL, #111 MA, #145 SBC, #146 SBC, #39 PY, #59 WES, #61 XXX, #186 BYD, #187 ES

$ python -m app.cli quality   # pe copie temporară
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

$ fișiere .py din app/ cu >= 400 de linii: 0 (maximul: 399, web_research.py, neschimbat)

$ sha256sum data/app.db*   # identic înainte și după
fcb34d43ea715337d7286c9aa0fd3f5f7b954f5e40bcfda1de3aef287260f5fb *data/app.db
3417ca4b23947b88f08660addae9bc76d65531dd32ce3307d3384d6454b979d9 *data/app.db-shm
36c14dfc58071f842a446d8cd0d06cb07aaf585e8eddb661fc8eb0a17d6a29ba *data/app.db-wal

$ git log --oneline -2   # înainte de commitul raportului
a917658 WP-09.4 (Sub-ciclul 3.4): cereri simultane pe teze, praguri din text, SPY și ziua tabelelor EPS
e681c03 Workflow: arbitraj QA Sub-ciclu 3.3 și deschidere Sub-ciclu 3.4 (WP-09.4)
```

---

## 6. Note / Zone de Atenție pentru Gate-ul QA Cross-Model (`Gemini 4 Neon`)

1. **Citirea textului (`watch_text.py`) este zona cea mai sensibilă.** Regula: când textul nu e clar, răspunsul e `unknown`. O revizie independentă, făcută în două runde, a găsit alerte false în primele două variante („Decrease from Q3's $2.3 billion”, „over the year”, „cu peste 2 puncte”). Toate sunt reparate și au teste. Revizorul nu a mai fost chemat pe varianta finală; am rulat din nou scriptul lui de comparație și am judecat eu diferențele.
2. **Corectură la raportul 3.3:** comparația pragurilor salvate citea doar formatul nou al rapoartelor, deci 3 praguri. Refăcută pe toate cele 28 de analize (67 de praguri): codul 3.3 dă rezultate identice cu `527efff`, deci concluzia rămâne.
3. **Neatins, există dinainte:** în textul liber, „Gross margin FY27 Q1” sau „Operating margin Q3 FY27” citește marja TTM (`matched_metric` o spune). Vechiul `POST /watchlist` și `/watchlist/toggle` nu sunt sub `begin_immediate`; planul cere doar `/watchlist/{symbol}/*`.
4. **Perioade neobișnuite pe estimări:** „next report”, „FY2027/28” sau „CY2028” citesc în continuare anul fiscal al metricii, ca înainte.
5. **Datele reale:** proba `SMCI` a rulat pe copii migrate la `0014`, cu aceleași fișiere SEC păstrate local. Singura diferență între codul vechi și cel nou este alerta falsă.
6. **Pentru Arhitect:** `docs/CERINTE.md` spune 1068 de teste. `QA-3.37` și `QA-3.40`–`QA-3.46` au rămas neatinse, conform planului.

---

## Istoric Iteratii Anterioare

- **Sub-ciclul 3.3 (`WP-09.3`, `dc299b4` / `bee7677` pe `cycle-3-thesis-alerts`):** `+44` teste (`1068 passed, 0 warnings`), `AC-3.3.1`–`AC-3.3.3` (`QA-3.26`, `QA-3.29`) închise; audit extins pe tot Ciclul 3 `FAIL_NEEDS_FIX` (`QA-3.30` P1 + `QA-3.31`–`3.36` P2 preluate în `3.4`) — vezi `git show bee7677:docs/workflow/DEV_REPORT.md` și `docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.2 (`WP-09.2`, `4c51a15` / `fd1de4c` pe `cycle-3-thesis-alerts`):** `+28` teste (`1024 passed, 0 warnings`); vezi `git show fd1de4c:docs/workflow/DEV_REPORT.md` și `git show 527efff:docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.1 (`WP-09.1`, `9df22ce` / `acb313a` pe `cycle-3-thesis-alerts`):** `+28` teste (`996 passed, 0 warnings`); vezi `git show acb313a:docs/workflow/DEV_REPORT.md` și `git show e221257:docs/workflow/QA_REPORT.md`.
- **Ciclu 3 — Iteratia 1 (`WP-09`, `98de3e5` / `d968464` pe `cycle-3-thesis-alerts`):** `+77` teste (`968 passed, 0 warnings`); vezi `git show d968464:docs/workflow/DEV_REPORT.md` și `git show 6220c9c:docs/workflow/QA_REPORT.md`.
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** `+122` teste (`891 passed, 0 warnings`), integrat la `592a898` / `d189cac` / `9957e3f`.
- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** `+80` teste (`769 passed, 0 warnings`), auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, integrat la `0271942`.
