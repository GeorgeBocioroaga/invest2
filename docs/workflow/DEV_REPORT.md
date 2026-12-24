# Raport de Implementare DEV (`Invest2`)

> **Instrucțiuni pentru DEV:** Completează acest fișier la finalul implementării ciclului sau sub-ciclului activ din `docs/workflow/ARCHITECT_PLAN.md`, după ce ai rulat toate comenzile de verificare din `docs/workflow/WORKFLOW_PROTOCOL.md`. Nu modifica `ARCHITECT_PLAN.md` sau `QA_REPORT.md`.

---

## Starea Curentă

- **Ciclu / Sub-ciclu:** `Ciclu 2 (WP-08 — Multi-Factor Quant Scoring Engine v2)`
- **Status:** `READY_FOR_QA`
- **Model DEV:** `Claude Opus 5.6`
- **Branch:** `cycle-2-quant-v2`
- **Base Git SHA:** `4def757`
- **HEAD Git SHA:** `592a89833a804d9b293a108ae2071ecf238dee61` *(commitul implementării; după el urmează doar commitul care notează acest SHA)*
- **Data completării:** `2026-12-24`

---

## 1. Rezumatul Modificărilor Efectuate

**Rulare QA: `python -m app.cli quality` apelează `init_db()`.** Pe acest branch, comanda adaugă coloanele noi în baza spre care arată `DATABASE_URL`. Ruleaz-o pe o copie, altfel `data/app.db` se modifică (vezi §6.1).

- **Task 2.1:** setările Gemini sunt în `gemini_settings.py`, re-exportate din `runtime_settings.py`. Configurația are 7 ponderi, cu valorile implicite din plan.
- **Task 2.2:** `future_scoring` folosește, în ordine, consensul `0y → +1y`, `forward_eps / trailing_eps` și `earnings_growth`. Estimările împrăștiate peste 50% scad până la 10 puncte. Unul sau doi analiști reduc acoperirea (×0,60 / ×0,80).
- **Task 2.3:** cei trei factori noi, fiecare cu acoperire proprie. Clasamentul citește insiderii doar de pe disc; jobul zilnic `fundamentals` umple cache-ul pentru watchlist și primele 30 de companii.
- **Task 2.4:** `mom_12_1_vol` (volatilitate minimă 15%) intră în scorul de momentum. `sector_pct` se calculează la minimum 3 acțiuni cu scor în sector și doar se afișează.
- **Task 2.5:** migrarea 0013, ponderi adaptive pe pilon, scorurile noi în captură și evaluare.
- **Task 2.6:** toate componentele apar în clasament, în panoul companiei, în `/settings`, `/performance` și CSV, cu traduceri în română.

**Abateri și decizii față de textul planului**

1. **Schimbarea estimărilor** este `(actual − vechi) / |vechi|`. Formula simplă ar trata o pierdere în scădere (−1,00 → −0,95) ca revizie negativă.
2. **Un factor fără date se salvează ca `NULL`**, nu 0 sau 50, ca să nu strice evaluarea de pe `/performance`. În formula scorului, insiderii și momentumul lipsă intră cu 50, cum cere planul.
3. **Randamentul FCF se omite când monedele diferă** (TSMC: numerar în TWD, capitalizare în USD) și la snapshoturile vechi, care nu spun moneda. În acest al doilea caz nu se folosește `ticker.market_cap`.
4. **Când Yahoo nu dă tabelele de estimări**, se păstrează ultimele, cel mult 7 zile (`tables_at`).
5. **Procentele din interfață** sunt normalizate la suma ponderilor, adică arată mixul real.

**Revizie independentă (subagent):** nimic P0/P1, 3 × P2, 4 × P3. Am reparat F3–F7: monedele la snapshoturile vechi, tabelele refuzate de Yahoo, vânzările mari ascunse de cele planificate sau făcute de deținători de 10%, cumpărările pierdute după 150 de rânduri și testul lipsă al jobului. F1 și F2 (ponderile din `.env` și cele salvate) sunt la §6.2.

---

## 2. Fișiere Create / Modificate (cu număr de linii final pentru modulele `.py`)

| Fișier | Acțiune | Linii finale | Scopul modificării |
|---|---|---|---|
| `app/services/gemini_settings.py` | Creat | 218 | Setările Gemini, scoase din `runtime_settings.py` (re-exportate de acolo) |
| `app/services/factor_score.py` | Creat | 50 | `FactorScore` și funcțiile comune: scalare, medie ponderată, comparația monedelor |
| `app/services/revision_scoring.py` | Creat | 71 | Factorul revizii ale estimărilor |
| `app/services/quality_scoring.py` | Creat | 112 | Factorul calitate |
| `app/services/insider_scoring.py` | Creat | 206 | Factorul insideri și umplerea cache-ului SEC |
| `app/services/fundamentals_extra.py` | Creat | 104 | Câmpuri suplimentare din Yahoo și tabelele de estimări |
| `alembic/versions/0013_multifactor_v2.py` | Creat | 38 | Cele 3 coloane noi pe `score_snapshots` și `signal_outcomes` |
| `app/core/config.py` | Modificat | 237 | Ponderile implicite v2, `INSIDER_REFRESH_TOP` |
| `app/db/models.py` | Modificat | 345 | `revision_score`, `quality_score`, `insider_score` |
| `app/services/runtime_settings.py` | Modificat | 264 | 7 ponderi, validate înainte de salvare |
| `app/services/finance_provider.py` | Modificat | 375 | Salvează și expune `extra`, `estimates`, `revisions`, `tables_at` |
| `app/services/future_scoring.py` | Modificat | 164 | Creșterea EPS forward, dispersia, puțini analiști |
| `app/services/price_factors.py` | Modificat | 170 | `mom_12_1_vol` |
| `app/services/momentum.py` | Modificat | 129 | `mom_12_1_vol` în scor, `sector_pct` |
| `app/services/ranking.py` | Modificat | 265 | Scorul v2, acoperire pe piloni, `top_ranked_symbols` |
| `app/services/backtest.py` | Modificat | 358 | Captura și componentele noi |
| `app/tasks/jobs.py` | Modificat | 228 | Jobul zilnic umple cache-ul Form 4 |
| `app/web/dashboard_views.py` | Modificat | 78 | `weight_percents` |
| `app/web/queries.py` | Modificat | 317 | Scorurile noi în clasament |
| `app/web/routes/dashboard.py` | Modificat | 145 | CSV și ponderile din antet |
| `app/web/routes/settings.py` | Modificat | 235 | 7 ponderi în JSON |
| `tests/conftest.py` | Modificat | 113 | Stub pentru tabelele Yahoo; Hugging Face pe offline |
| `tests/test_factor_scoring.py` | Creat | 285 | Future v2, revizii, calitate, tabele |
| `tests/test_insider_scoring.py` | Creat | 263 | Insideri, 0 HTTP, jobul zilnic |
| `tests/test_multifactor_ranking.py` | Creat | 284 | Ranking, evaluare, pagini, limita de linii |
| `tests/test_migrations.py` | Modificat | 308 | 0013 sus/jos, idempotență |
| `tests/test_momentum.py` | Modificat | 173 | Volatilitate, sector |
| `tests/test_hype.py` | Modificat | 78 | Suma noilor ponderi implicite |
| `tests/test_finance_and_settings.py` | Modificat | 146 | 7 ponderi la dus-întors |

Fără cod Python: `index.html`, `settings.html`, `performance.html`, `partials/dashboard/detail.html`, `app/locales/ro/console.json`, `app/locales/ro/operations.json`, `docs/ARHITECTURA.md`, `docs/CERINTE.md`.

Cel mai lung fișier din `app/` rămâne `web_research.py` (399 de linii, neatins).

---

## 3. Mapare pe Criteriile de Acceptare (`AC-2.1` .. `AC-2.7`)

- **`AC-2.1`:** îndeplinit. 0 fișiere din `app/` cu 400 de linii sau mai mult; `test_every_module_stays_under_400_lines` păzește regula.
- **`AC-2.2`:** îndeplinit. `test_scoring.py` trece nemodificat; testele noi sunt în `test_factor_scoring.py`.
- **`AC-2.3`:** îndeplinit. Testele de insideri rulează cu clientul SEC blocat, deci orice cerere le-ar pica.
- **`AC-2.4`:** îndeplinit. Dovadă pe istoric (copia bazei, 474 de săptămâni, 610 simboluri): `mom_12_1_vol` la 20 de ședințe are IC +0,050, t 2,9 pe perioade independente, pozitiv în ambele jumătăți. `mom_12_1` are +0,052, t 2,9.
- **`AC-2.5`:** îndeplinit. `db-upgrade` 0006 → 0013 pe o copie temporară: `integrity_check` ok, 0 încălcări de chei externe, 27 de analize păstrate; a doua rulare nu schimbă nimic. Downgrade testat în `test_migrations.py`.
- **`AC-2.6`:** îndeplinit. `test_pages_write_nothing_and_ask_no_one` verifică 0 scrieri și 0 cereri pe GET. Clasamentul cu panoul companiei, `/settings` și partea de sus a `/performance` au fost verificate și vizual, în română.
- **`AC-2.7`:** îndeplinit, cu o precizare: `quality` a rulat pe copia temporară (§6.1). Hash-urile SHA-256 ale `data/app.db`, `-wal` și `-shm` sunt identice cu cele de la început.

---

## 4. Teste Noi Adăugate

891 de teste, față de 769 la finalul Ciclului 1 (+122).

| Fișier test | Funcție test | Ce defect / scenariu acoperă |
|---|---|---|
| `test_factor_scoring.py` | `test_eps_growth_prefers_forward_figures` | Ordinea surselor, baze negative, monede diferite |
| `test_factor_scoring.py` | `test_a_smaller_expected_loss_is_a_raise` | Semnul reviziei la companii pe pierdere |
| `test_factor_scoring.py` | `test_a_bank_is_not_judged_on_cash_flow_and_debt` | Regimul financiar |
| `test_factor_scoring.py` | `test_cash_flow_and_market_cap_in_two_currencies_are_not_divided` | Emitenți străini |
| `test_factor_scoring.py` | `test_the_snapshot_survives_a_refused_request` | Yahoo refuză tabelele |
| `test_insider_scoring.py` | `test_purchases`, `test_sales` | Cumpărări în grup, conducere, vânzări, 10b5-1 neutru |
| `test_insider_scoring.py` | `test_a_drastic_sale_is_found_behind_newer_planned_ones_and_for_any_owner` | Vânzare mare ascunsă de cele planificate |
| `test_insider_scoring.py` | `test_a_damaged_file_does_not_stop_the_ranking` | Cache stricat |
| `test_insider_scoring.py` | `test_the_fundamentals_job_fills_the_insider_cache` | Legătura cu jobul zilnic |
| `test_multifactor_ranking.py` | `test_each_pillar_gives_way_by_its_own_coverage` | Renormalizarea ponderilor |
| `test_multifactor_ranking.py` | `test_missing_factors_are_null_and_neutral_not_zero` | Date lipsă |
| `test_multifactor_ranking.py` | `test_evaluation_covers_the_new_factors_and_skips_the_dates_without_them` | Captură veche cu `NULL` |
| `test_multifactor_ranking.py` | `test_settings_offer_and_save_the_seven_weights` | JSON cu 7 chei și JSON vechi |
| `test_migrations.py` | `test_0013_adds_the_factor_columns_and_takes_them_back` | Upgrade, downgrade, date și indexuri păstrate |
| `test_migrations.py` | `test_0013_on_a_database_where_init_db_already_added_the_columns` | Idempotență |
| `test_momentum.py` | `test_sector_percentile_needs_three_scored_stocks` | Sectoare mici |

---

## 5. Rezultatul Exact al Comenzilor de Verificare

**1) `python -m pytest -q`** (un singur proces)

```text
........................................................................ [  8%]
........................................................................ [ 16%]
........................................................................ [ 24%]
........................................................................ [ 32%]
........................................................................ [ 40%]
........................................................................ [ 48%]
........................................................................ [ 56%]
........................................................................ [ 64%]
........................................................................ [ 72%]
........................................................................ [ 80%]
........................................................................ [ 88%]
........................................................................ [ 96%]
...........................                                              [100%]
891 passed in 48.17s
exit 0
```

Separat, aceeași suită a rulat cu un plugin temporar care înregistrează și refuză conexiunile din afara mașinii: 0 cereri către un host extern. Așa a ieșit la iveală un test vechi care contacta `huggingface.co` pentru un model deja descărcat; acum rulează offline.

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

**3) `python -m app.cli quality`** (cu `DATABASE_URL` spre copia temporară; tabelul e identic cu cel din Ciclul 1)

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
exit 0
```

**4) Fișiere `app/**/*.py` cu 400 de linii sau mai mult:** 0.

**5) `git status --short`** după commit: doar `?? docs/OPUS_5_5_IMPLEMENTATION_PLAN.md` (preexistent, necomis intenționat).

---

## 6. Note / Zone de Atenție pentru QA

1. **Baza reală și `quality`.** `app.cli quality` cheamă `init_db()` înainte de citire (comportament vechi), iar pe acest branch asta adaugă 3 coloane pe câte 2 tabele. La fel va face prima repornire a aplicației. Pentru audit, setează `DATABASE_URL` spre o copie a bazei.
2. **Ponderile salvate au prioritate.** În copia bazei din 27.11 sunt salvate Future 0,5 / Momentum 0,5 / trend 0 / sentiment 0. Reviziile (0,25) și calitatea (0,20) vin din valorile implicite, deci mixul real devine circa 34 / 17 / 14 / 34 (Future / revizii / calitate / momentum), nu 30 / 25 / 20 / 25. Pentru mixul din plan, ponderile trebuie salvate din nou în `/settings`. Fără ele s-ar aplica cele din `.env`, unde trendul are 0,20 și sentimentul 0,10.
3. **`.env.example`** are încă 0,5 / 0,5 și nu are cheile noi. E în afara fișierelor permise pentru DEV; de actualizat de ARHITECT.
4. **Reviziile și calitatea nu au dovezi pe istoricul propriu.** Au ponderi implicite de 0,25 și 0,20 conform planului, dar Yahoo nu oferă istoric al estimărilor, deci se verifică doar pe captura live.
5. **În primele 24 de ore**, snapshoturile vechi nu au tabelele de estimări: reviziile sunt `NULL`, iar penalizarea `low_data` crește. Pe copia bazei, 607 companii s-au clasat în 6,7 s, cu calitate pentru 562 și revizii pentru 0.
6. **Insiderii** au scor doar după primul job `fundamentals`, care cere `SEC_CONTACT_EMAIL`. Pe copie aveau date 2 companii (GOOGL și GOOG).
7. **O cerere Yahoo în plus** pe simbol la fiecare reîmprospătare zilnică a fundamentalelor.
8. **`ticker.html`** nu afișează factorii noi; planul nu o cere.

---

## Istoric Cicluri Închise

- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** Implementat de `Claude Opus 5.6` (+80 teste, `769 passed, 0 warnings`), auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)` și integrat în `main` la commit-ul `0271942` (raportul complet al Ciclului 1 este arhivat în Git la `git show 0271942:docs/workflow/DEV_REPORT.md`).
