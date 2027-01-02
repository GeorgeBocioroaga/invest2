# Raport de Implementare DEV (`Invest2`)

> **Instrucțiuni pentru DEV:** Completează acest fișier la finalul implementării ciclului sau sub-ciclului activ din `docs/workflow/ARCHITECT_PLAN.md` (§3.12–§3.13 — Sub-ciclul 3.5), după ce ai rulat toate comenzile de verificare din `docs/workflow/WORKFLOW_PROTOCOL.md`. Nu modifica `ARCHITECT_PLAN.md` sau `QA_REPORT.md`. **La finalul răspunsului tău în chat, emite promptul gata de lipit pentru QA (`Gemini 4 Neon`, sesiune nouă)!**

---

## Starea Curentă

- **Ciclu / Sub-ciclu:** `Sub-ciclul 3.5 (WP-09.5 — Filtrare Emitent issuerCik Form 4, Negații & Variații watch_text.py, An Fiscal QA-3.51 & Lock Rute Vechi Watchlist)`
- **Status:** `READY_FOR_QA`
- **Model DEV:** `Claude Opus 5.6`
- **Branch:** `cycle-3-thesis-alerts`
- **Base Git SHA:** `b057aaf` *(cod `a917658`; `main` `8ff13e7`)*
- **HEAD Git SHA:** `d1df97c` *(cod și teste; commit-ul următor modifică doar acest raport)*
- **Data completării:** `2027-01-02`

---

## 1. Rezumatul Modificărilor Efectuate (`Task 3.5.1` .. `Task 3.5.3`)

**Task 3.5.1 — emitentul din Form 4 (`QA-3.47`)**
- `parse_form4` citește `issuer_cik` și `issuer_symbol`; `form4_filings` pune `cik` pe fiecare formular.
- `filing_rows` întoarce `[]` când formularul e despre acțiunile altui CIK. Regula se aplică o singură dată, deci acoperă alertele, scorul de insideri și analiza. Contează CIK-ul, nu simbolul: `GOOG` pe `GOOGL` rămâne. Rândurile verificate au `cik_verified: True`.
- Când unul dintre cele două CIK-uri lipsește, rândurile primesc `issuer_symbol`, iar `alert_detectors.insider_events` exclude simbolurile diferite și reface sumarul din rândurile rămase, cu `build_insider_view`.
- `_load_document` descarcă încă o dată un document vechi, fără cheia `issuer_cik`, și îl rescrie pe disc.

**Task 3.5.2 — citirea pragurilor (`QA-3.48`, parte din `QA-3.49`, `QA-3.51`)**
- O negație în fața comparatorului sau a direcției dă `unknown`. O negație aflată după un prag deja complet („above 70%, with no increase in costs”) nu schimbă citirea.
- Punctele (`points`, `puncte`, `pp`, `bps`…) și mărimea unei schimbări (`by more than`, `cu peste`, `increase of`, `expands more than`, `up >3%`, `3% higher`) dau `unknown`, cu sau fără punct de plecare. La reviziile în procente, mărimea schimbării rămâne citită, fiindcă exact ea e cerută („downward revisions of more than 10%”).
- După un punct de plecare, `over`, `peste`, `more than`, `at least`… sunt un nivel doar cu `to` / `la` în față; `below`, `sub`, `above`, `<`, `>` rămân nivel.
- Minusul Unicode, `-$4 billion` și `minus 5%` își păstrează semnul.
- `Operating margin` cu un trimestru în indicator dă `unknown`.
- Perioada unui predicat care numește un an citește acel an, sau nimic dacă anul lipsește din tabel. Când anul cerut nu e clar (doi ani, `FY2027/28`, `CY2028`, `H1 FY28`, „growth over FY27”, o dată), răspunsul e `unknown`.

**Task 3.5.3 — SPY și rutele vechi**
- Docstring-ul `_benchmark` spune că închiderea `SPY` poate fi cu până la 5 zile mai veche și că excesul nu cuprinde mișcarea din acele zile. Codul nu s-a schimbat.
- `_set_active` citește și scrie în `begin_immediate`, și pentru comutare (starea veche se citește tot sub lock).

**Consecințe de știut**
1. **Documentele Form 4 vechi din cache nu spun cine e emitentul.** Calea offline le numără ca înainte, până la prima rulare a jobului zilnic de fundamentale (companiile urmărite și vârful clasamentului, 120 de zile) sau până la o analiză nouă. Toate cele 80 de documente din cache-ul real sunt vechi. După merge, jobul de fundamentale trebuie rulat înaintea alertelor; în ordinea normală a scheduler-ului așa se întâmplă.
2. Dacă documentul vechi nu poate fi descărcat din nou, analiza îl numără la `failed`, nu îl folosește. Fișierul de pe disc rămâne.
3. Două forme corecte sunt acum `unknown` din prudență: `rises > 3x` și `from 2x, rises over 3x` (nu se deosebesc de mărimea unei schimbări).
4. Testul din 3.4 `test_a_period_that_only_mentions_a_year_reads_the_year_of_the_metric` a fost înlocuit: cerea anul metricii pentru „growth over FY27”, ceea ce contrazice `Task 3.5.2` pct. 4. Acum rezultatul e `unknown`.
5. `norm()` intră și în semnătura regulilor din text: un prag salvat cu minus Unicode își schimbă semnătura o dată. Nu există niciunul în cele 28 de analize salvate.

---

## 2. Fișiere Create / Modificate (cu număr de linii final pentru modulele `.py`, toate `< 400`)

| Fișier | Acțiune | Linii finale | Scopul modificării |
|---|---|---|---|
| `app/services/analysis/form4.py` | `Modificat` | 240 | emitentul, `cik` pe formular, `_issuer_mark` |
| `app/services/analysis/insiders.py` | `Modificat` | 310 | recitirea documentelor vechi în `_load_document` |
| `app/services/alert_detectors.py` | `Modificat` | 291 | `_is_own`, `_own_trades` |
| `app/services/analysis/watch_text.py` | `Modificat` | 226 | negații, puncte, mărimi, semnul numerelor |
| `app/services/analysis/watch.py` | `Modificat` | 350 | `_year_row`, marja operațională a unui trimestru |
| `app/services/thesis.py` | `Modificat` | 195 | docstring `_benchmark` |
| `app/web/routes/watchlist.py` | `Modificat` | 175 | lock pe rutele vechi |
| `tests/test_watch.py`, `test_thesis.py`, `test_alerts.py`, `test_insider_scoring.py`, `test_ownership.py`, `test_sec_cache.py` | `Modificat` | — | `+289` cazuri |

---

## 3. Mapare pe Criteriile de Acceptare (`AC-3.5.1` .. `AC-3.5.4`)

- **`AC-3.5.1`:** îndeplinit. Blocul `QA-3.47` nu mai afișează nicio alertă. Testele trec prin indexul și documentele de pe disc: vânzarea străină nu schimbă scorul și nu dă alertă, cumpărarea străină nu ascunde vânzările proprii, `GOOG` pe `GOOGL` rămâne, documentul vechi e descărcat o singură dată la trei reporniri. Neverificat pe date vii: emitentul celor 5 formulare `GV` (ar cere rețea).
- **`AC-3.5.2`:** îndeplinit. Cele 5 cazuri `3.48` dau `unknown`, cele 3 cazuri `3.51` dau `not_met 18.0 FY28`, iar negațiile, punctele, minusul și marja trimestrului nu mai dau `met`. Cele 67 de praguri reale se citesc identic cu `a917658`.
- **`AC-3.5.3`:** îndeplinit. Fără lock, testele de concurență dau `500`; cu el, niciunul. Testul care fixează răspunsurile, notele și descărcarea în fundal trece și pe codul vechi.
- **`AC-3.5.4`:** îndeplinit: vezi §5.

---

## 4. Teste Noi / Corectate în Sub-ciclul 3.5

| Fișier test | Funcție test | Ce defect / scenariu QA acoperă |
|---|---|---|
| `test_ownership.py` | `test_parse_form4_reads_the_issuer`, `test_a_form_about_the_shares_of_another_company_has_no_rows`, `test_rows_not_checked_by_cik_say_which_ticker_the_form_names` | `QA-3.47`, parsare și rânduri |
| `test_sec_cache.py` | `test_a_form4_stored_before_the_issuer_was_read_is_downloaded_once_more`, `test_a_form4_without_an_issuer_is_not_downloaded_again`, `test_an_old_form4_that_cannot_be_downloaded_counts_as_failed_and_stays_on_disk` | `QA-3.47`, cache |
| `test_insider_scoring.py` | `test_trades_in_the_shares_of_another_company_do_not_count`, `test_a_purchase_in_another_company_does_not_hide_the_sales`, `test_the_analysis_ignores_the_shares_of_another_company` | `QA-3.47`, scor și analiză |
| `test_alerts.py` | `test_the_company_selling_another_company_is_not_an_insider_sale`, `test_a_purchase_in_another_company_neither_alerts_nor_hides_the_sales`, `test_without_a_cik_the_ticker_of_the_form_decides` | `QA-3.47`, alerte |
| `test_watch.py` | `test_a_negated_threshold_is_unknown`, `test_negated_revisions_are_unknown`, `test_a_negation_about_something_else_keeps_the_threshold` | negații |
| `test_watch.py` | `test_the_size_of_a_change_is_unknown`, `test_the_size_of_a_change_in_dollars_is_unknown`, `test_a_level_next_to_a_change_is_still_a_level`, `test_the_size_of_a_revision_in_percent_is_still_read` | `QA-3.48`, mărimi și puncte |
| `test_watch.py` | `test_a_negative_number_keeps_its_sign`, `test_a_negative_consensus_in_dollars`, `test_an_operating_margin_of_a_quarter_is_not_the_yearly_one` | `QA-3.49`, semn și trimestru |
| `test_watch.py` | `test_a_period_with_a_year_among_other_words_reads_that_year`, `test_a_named_year_is_never_answered_by_the_year_of_the_metric` | `QA-3.51` |
| `test_thesis.py` | `test_a_new_company_followed_while_something_else_saves_it`, `test_the_star_pressed_twice_at_once_ends_where_it_started`, `test_the_old_watchlist_forms_answer_and_save_as_before` | rutele vechi |

---

## 5. Rezultatul Exact al Comenzilor de Verificare

```text
python -m pytest -q (un proces, cu rețeaua blocată)
  1690 passed in 79.57s, 0 warnings; singurele adrese refuzate: 6 IP-uri literale din testele SSRF vechi

Blocul QA-3.47: nicio linie afișată (0 alerte)
Blocul QA-3.48 / 3.49 / 3.51:
  3.48  toate cele 5: unknown
  3.49  'not below 70%', 'no downward revisions', 'scade cu peste 2 puncte', 'CY27 above 65%', 'below 25%' (Q1 FY28): unknown
        'below −5%': not_met
        'above $2,600 million', 'more than two downward revisions': met (backlog, WP-14)
  3.51  'anul 2028', 'in FY28', 'FY28 consensus': not_met 18.0 FY28

Cele 67 de praguri din 28 de analize (copie), cu și fără predicat: identice cu a917658
run_alerts(cached_only=True) pe copie migrată 0013 -> 0014:
  azi (2027-01-02): 0 evenimente; la data 2026-12-28: 4 create, apoi 0 (aceleași 4 chei ca la a917658); 0 rețea
python -m app.cli ticker-precision   94,6% pe etichete, 99,9% cu regulile curente
python -m app.cli quality (copie)    6 din 10 măsurate, 5 trec, AVGO pică (17% roșu, ca înainte)
mutanți                              41: 40 opriți, 1 echivalent (rândurile verificate pe CIK nu au issuer_symbol)
text ostil de 2.000 de caractere     maxim 6 ms
module app/*.py >= 400 linii         niciunul (maxim 399, web_research.py)
sha256 data/app.db*                  fcb34d43… / 3417ca4b… / 36c14dfc…, identic înainte și după
```

---

## 6. Note / Zone de Atenție pentru Gate-ul QA Cross-Model (`Gemini 4 Neon`)

1. **Citirea textului rămâne zona cea mai sensibilă.** Un revizor cu context curat a încercat circa 410 formulări și 80 de perioade: nicio citire falsă nouă față de `a917658`. Ce a găsit de reparat („FY28 market consensus” citit ca dată, `by more than USD 0.10`, `contracts more than 3%`, `H1 FY28`) e reparat și testat. Varianta finală am rulat-o eu prin corpusul lui; el nu a mai revăzut-o.
2. **Rămân `met` false, aceleași ca la `a917658`:** `more than 3% QoQ`, `at least 2% year over year`, `change above 2%`, `varies more than 3%`, „end of negative revisions”, `Operating margin, latest quarter` și cele două din §5. Niciuna nu apare în pragurile reale.
3. **`Gross margin FY27 Q1`** (trimestru scris altfel decât `Q1 FY27`) citește încă TTM. E aceeași familie cu marja operațională, dar planul cere doar marja operațională.
4. **Lipsesc probele pe date SEC vii** (vezi „Consecințe de știut”, pct. 1).

---

## Istoric Iteratii Anterioare

- **Sub-ciclul 3.4 (`WP-09.4`, `a917658` / `08a15b1` pe `cycle-3-thesis-alerts`):** `+333` teste (`1401 passed, 0 warnings`), `AC-3.4.1`–`AC-3.4.5` (`QA-3.30`–`3.36`, `3.38`, `3.39`) închise; auditat `FAIL_NEEDS_FIX` pentru `QA-3.47` (P1, emitent străin în Form 4) și `QA-3.48` (P2, `watch_text.py`) — vezi `git show 08a15b1:docs/workflow/DEV_REPORT.md` și `docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.3 (`WP-09.3`, `dc299b4` / `bee7677` pe `cycle-3-thesis-alerts`):** `+44` teste (`1068 passed, 0 warnings`); vezi `git show bee7677:docs/workflow/DEV_REPORT.md` și `git show e681c03:docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.2 (`WP-09.2`, `4c51a15` / `fd1de4c` pe `cycle-3-thesis-alerts`):** `+28` teste (`1024 passed, 0 warnings`); vezi `git show fd1de4c:docs/workflow/DEV_REPORT.md` și `git show 527efff:docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.1 (`WP-09.1`, `9df22ce` / `acb313a` pe `cycle-3-thesis-alerts`):** `+28` teste (`996 passed, 0 warnings`); vezi `git show acb313a:docs/workflow/DEV_REPORT.md` și `git show e221257:docs/workflow/QA_REPORT.md`.
- **Ciclu 3 — Iteratia 1 (`WP-09`, `98de3e5` / `d968464` pe `cycle-3-thesis-alerts`):** `+77` teste (`968 passed, 0 warnings`); vezi `git show d968464:docs/workflow/DEV_REPORT.md` și `git show 6220c9c:docs/workflow/QA_REPORT.md`.
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** `+122` teste (`891 passed, 0 warnings`), integrat la `592a898` / `d189cac` / `9957e3f`.
- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** `+80` teste (`769 passed, 0 warnings`), auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, integrat la `0271942`.
