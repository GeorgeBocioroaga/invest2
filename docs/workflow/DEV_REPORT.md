# Raport de Implementare DEV (`Invest2`)

> **Instrucțiuni pentru DEV:** Completează acest fișier la finalul implementării ciclului sau sub-ciclului activ din `docs/workflow/ARCHITECT_PLAN.md` (§3.6–§3.7 — Sub-ciclul 3.2), după ce ai rulat toate comenzile de verificare din `docs/workflow/WORKFLOW_PROTOCOL.md`. Nu modifica `ARCHITECT_PLAN.md` sau `QA_REPORT.md`.

---

## Starea Curentă

- **Ciclu / Sub-ciclu:** `Sub-ciclul 3.2 (WP-09.2 — Cheie & Dată Depunere insider:sales, Revizii FY27, Prospețime 14z Vânzări 90z & Teste QA-3.23)`
- **Status:** `READY_FOR_QA`
- **Model DEV:** `Claude Opus 5.6`
- **Branch:** `cycle-3-thesis-alerts`
- **Base Git SHA:** `e221257` *(cod Sub-ciclul 3.1: `9df22ce` / `acb313a`; `main` `8ff13e7`)*
- **HEAD Git SHA:** `4c51a15` *(cod și teste; commitul următor modifică doar acest raport)*
- **Data completării:** `2026-12-30`

---

## 1. Rezumatul Modificărilor Efectuate (`Task 3.2.1` .. `Task 3.2.3`)

**Task 3.2.1 — vânzările insiderilor, după data depunerii (`QA-3.15`, `QA-3.16`)**
- `_seen_on(row)` întoarce data depunerii (`filed`), iar fără ea data tranzacției. O folosesc `_sold_since` și `latest_seen`.
- Cheia alertei pe total este `insider:sales:{symbol}:{latest_seen}`, aceeași dată ca `params["latest_date"]`. Un val nou are deci altă cheie și nu mai este blocat de `ON CONFLICT DO NOTHING`.
- Pragul de 100.000 $ și fereastra de 90 de zile pe data tranzacției au rămas la fel.

**Task 3.2.2 — reviziile din text și vechimea sumei pe 90 de zile (`QA-3.17`, `QA-3.18`)**
- `watch._estimate_period` alege rândul: un an fiscal se caută doar în `fiscal_years(rows)`, iar un trimestru doar printre trimestre.
- `insider_discretionary_sell_90d_usd` este în `MARKET_METRICS`, deci valabilă 14 zile.

**Task 3.2.3 — teste anti-mutant (`QA-3.23a`–`d`)**
- Codul era deja corect; am adăugat testele care pică dacă logica este stricată.

**Decizii în afara textului din plan**
1. **Un trimestru numit își citește propriul rând.** Planul cere doar să nu citească anul. Înainte, „EPS Q2 FY27 revisions” citea rândul `Q1 FY27`; acum citește `Q2 FY27`, iar dacă lipsește, răspunsul este `unknown`.
2. **Un trimestru scris altfel** („FY27 Q1”, „T1 FY27”, „trimestrul 1 FY27”) dă `unknown`, nu cifra anului. Cazul a fost găsit la revizia dinaintea commitului.

---

## 2. Fișiere Create / Modificate (cu număr de linii final pentru modulele `.py`, toate `< 400`)

| Fișier | Acțiune (`Creat` / `Modificat`) | Linii finale | Scopul modificării |
|---|---|---|---|
| `app/services/alert_detectors.py` | `Modificat` | `268` | `_seen_on`, pragul de noutate și cheia pe data depunerii |
| `app/services/alert_types.py` | `Modificat` | `72` | `insider_discretionary_sell_90d_usd` în `MARKET_METRICS` |
| `app/services/alerts.py` | `Modificat` | `245` | Doar docstring-uri: data acoperită este a depunerii |
| `app/services/analysis/watch.py` | `Modificat` | `345` | `_estimate_period`: anul și trimestrul nu se mai confundă |
| `tests/test_alerts.py` | `Modificat` | `501` | Scenariile `3.15a`–`3.16b`, `3.23c`, `3.23d`; `_sales_view` ține cont de data depunerii |
| `tests/test_watch.py` | `Modificat` | `172` | `QA-3.17` |
| `tests/test_alert_freshness.py` | `Modificat` | `180` | `QA-3.18`, `3.23a`, `3.23b` |
| `docs/workflow/DEV_REPORT.md` | `Modificat` | — | Acest raport |

---

## 3. Mapare pe Criteriile de Acceptare (`AC-3.2.1` .. `AC-3.2.4`)

- **`AC-3.2.1`:** îndeplinit. Blocul QA dă `3.15a` în zilele 0, 10, 11, 12 (tăcere în ziua 81), `3.15b` în 0, 10, `3.16a` în 0, 1 și `3.16b` în 0, 2. Aceleași scenarii trec și prin `run_alerts`, cu alertele salvate în bază. Vânzarea de 1.000 $ și ieșirea din fereastră, inclusiv a unei vânzări depuse târziu, dau 0 alerte.
- **`AC-3.2.2`:** îndeplinit. `3.17` = `not_met 80.0 FY27`; `3.18` = `True` la 14 zile, `False` la 15 și la 100.
- **`AC-3.2.3`:** îndeplinit. Cele 4 teste există; am aplicat mutanții pe o copie a proiectului și toți sunt opriți (§5).
- **`AC-3.2.4`:** îndeplinit. 1024 de teste trecute, 0 warnings, 0 cereri de rețea; niciun fișier `.py` din `app/` cu ≥ 400 de linii; `data/app.db*` neschimbat; branch urcat, `main` neatins.

---

## 4. Teste Noi / Corectate în Sub-ciclul 3.2

28 de cazuri noi (996 → 1024).

| Fișier test | Funcție test | Ce defect / scenariu QA acoperă |
|---|---|---|
| `tests/test_alerts.py` | `test_large_sales_outside_a_plan` *(corectat)* | Cheia nouă; vânzarea ulterioară de 1.000 $ dă `[]` |
| `tests/test_alerts.py` | `test_the_total_of_the_sales_is_named_by_its_newest_filing` | Cheia, `latest_date` și pragul pe `filed`; fără `filed`, data tranzacției; fereastra rămâne pe data tranzacției |
| `tests/test_alerts.py` | `test_only_newly_filed_sales_are_announced` (6 cazuri) | `3.15a`, `3.15b`, `3.16a`, `3.16b`, vânzare depusă târziu care iese din fereastră, vânzare mică; rulări zilnice cu baza de date |
| `tests/test_alerts.py` | `test_the_newest_sale_counts_whatever_the_order_of_the_alerts` (2 cazuri) | `QA-3.23c`, în ambele ordini de inserare |
| `tests/test_alerts.py` | `test_a_dismissed_alert_still_covers_its_sales` | `QA-3.23d` |
| `tests/test_watch.py` | `test_revisions_read_the_year_or_the_quarter_they_name` (6 cazuri) | `QA-3.17`: ani, trimestre, perioade care lipsesc |
| `tests/test_watch.py` | `test_a_quarter_never_answers_for_a_year_that_is_missing` | `QA-3.17`: fără rând anual, `unknown` |
| `tests/test_watch.py` | `test_a_quarter_written_another_way_does_not_read_the_year` (6 cazuri) | Trimestru scris altfel decât `Q1 FY27` |
| `tests/test_alert_freshness.py` | `test_a_fiscal_year_the_snapshot_did_not_bring_stays_old` | `QA-3.23a`, pentru regula proprie și pragul din text |
| `tests/test_alert_freshness.py` | `test_a_condition_not_met_on_an_old_number_is_stale_too` | `QA-3.23b` |
| `tests/test_alert_freshness.py` | `test_the_sales_of_90_days_are_current_for_14_days` (3 cazuri) | `QA-3.18`: 14, 15 și 100 de zile |

---

## 5. Rezultatul Exact al Comenzilor de Verificare

Suita a rulat în 4 grupuri de fișiere în paralel, care împreună cuprind toate cele 65 de fișiere de test, nu ca un singur `python -m pytest -q`. Garda de rețea a înregistrat doar cele 6 adrese IP scrise în testele SSRF vechi (`test_security.py`, `test_web_research.py`), pe care aplicația le refuză; nicio conexiune.

```text
$ python -m pytest -q <grup>   # x4, cu garda de rețea
== part 1/4
NETGUARD hits=1 ['10.0.0.5']
272 passed in 15.24s
== part 2/4
NETGUARD hits=0 []
309 passed in 22.90s
== part 3/4
NETGUARD hits=5 ['::ffff:127.0.0.1', '::ffff:10.0.0.5', '169.254.169.254', '10.1.2.3', '0.0.0.0']
225 passed in 17.73s
== part 4/4
NETGUARD hits=0 []
218 passed in 5.94s
files: 65
TOTAL passed=1024 failed=0 warnings=0
exit 0

$ PYTHONPATH=. python <blocul de reproducere din QA_REPORT.md §3>   # plus limitele de 14 și 15 zile
3.15a [(0, '$6 M'), (10, '$11 M'), (11, '$16 M'), (12, '$21 M')]
3.15b [(0, '$6 M'), (10, '$10 M')]
3.16a [(0, '$6 M'), (1, '$26 M')]
3.16b [(0, '$6 M'), (2, '$56 M')]
3.17 not_met 80.0 FY27
3.18 False
3.18 14 zile: True
3.18 15 zile: False

$ mutanți, fiecare pe o copie temporară a proiectului (numărul de teste care pică)
OPRIT  3.15 cheia dupa cea mai mare vanzare: 4
OPRIT  3.16 pragul pe data tranzactiei: 3
OPRIT  3.16 latest_seen pe data tranzactiei: 3
OPRIT  3.16 fereastra pe data depunerii: 1
OPRIT  3.2 fara prag de noutate: 6
OPRIT  3.17 orice rand care se termina in FY27: 2
OPRIT  3.17 trimestrul ignorat: 2
OPRIT  3.18 100 de zile: 2
OPRIT  3.23a anul numit ignorat: 1
OPRIT  3.23b doar met devine stale: 1
OPRIT  3.23c ultimul rand: 1
OPRIT  3.23c primul rand: 1
OPRIT  3.23d alertele ascunse uitate: 1

$ python -m app.cli ticker-precision
kind          n  labelled ok     now    kept
plain       115        94.8%  100.0%  100.0%
cashtag      62        93.5%   98.3%  100.0%
shout        18        88.9%  100.0%  100.0%
exchange      5       100.0%  100.0%  100.0%

weighted by how common each kind is: 94.6% as labelled, 99.9% with the current rules (target 90%); real tickers kept: 100.0%
no longer extracted (wrong before): #85 BNY, #88 CATL, #89 CL, #111 MA, #145 SBC, #146 SBC, #39 PY, #59 WES, #61 XXX, #186 BYD, #187 ES
exit 0

$ python -m app.cli quality   # pe o copie temporară, ștearsă; rulat înainte de ultima corectură din watch.py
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

$ fișiere .py din app/ cu >= 400 de linii: 0 (maximul: 399, web_research.py, neschimbat)

$ sha256sum data/app.db*   # identic înainte și după
fcb34d43ea715337d7286c9aa0fd3f5f7b954f5e40bcfda1de3aef287260f5fb *data/app.db
3417ca4b23947b88f08660addae9bc76d65531dd32ce3307d3384d6454b979d9 *data/app.db-shm
36c14dfc58071f842a446d8cd0d06cb07aaf585e8eddb661fc8eb0a17d6a29ba *data/app.db-wal

$ git log --oneline -2   # înainte de commitul raportului
4c51a15 WP-09.2 (Sub-ciclul 3.2): vânzări insideri după data depunerii, revizii pe anul fiscal, teste anti-mutant
e221257 Workflow: arbitraj QA Sub-ciclu 3.1 și deschidere Sub-ciclu 3.2 (WP-09.2)
```

---

## 6. Note / Zone de Atenție pentru Gate-ul QA Cross-Model (`Gemini 4 Neon`)

1. **Limită rămasă la `QA-3.16`: două depuneri din aceeași zi.** Comparația prescrisă este `_seen_on(r) > covered`. Dacă o alertă a numărat o depunere din ziua D, iar o altă depunere din aceeași zi D ajunge în cache mai târziu, ea nu este anunțată. Reprodus: 6 mil. $ anunțate, apoi 50 mil. $ cu același `filed` → `[]`. Vânzarea intră totuși în totalul alertei următoare. O corectură ar cere reținerea numerelor de depunere deja numărate; decizia este a Arhitectului.
2. **Alerte salvate de codul din 3.0 / 3.1** au în `latest_date` data tranzacției, nu a depunerii. Prima rulare poate repeta o dată totalul deja anunțat. Se poate întâmpla doar într-o bază în care a rulat deja acest branch; înrudit cu `QA-3.19`, din backlog.
3. **Testul `3.23d` conține și o vânzare de 1.000 $.** Doar cu ieșirea din fereastră, cheia nouă ar rămâne aceeași, iar mutantul ar fi ascuns de `ON CONFLICT`.
4. **`alert_detectors.py` are 268 de linii.** Limita activă este `< 400`; cea de 250 din Task 3.4 era depășită și la 3.1, acceptat de QA.
5. **`docs/CERINTE.md` spune încă 968 de teste**; fișierul nu este în lista acestui sub-ciclu.
6. **`quality` și `alerts` din `app.cli` scriu în baza din `DATABASE_URL`**: doar pe o copie temporară. Pentru alerte fără rețea: `run_alerts(db, settings, cached_only=True)`.

---

## Istoric Iteratii Anterioare

- **Sub-ciclul 3.1 (`WP-09.1`, `9df22ce` / `acb313a` pe `cycle-3-thesis-alerts`):** `+28` teste (`996 passed, 0 warnings`), `QA-3.1` (`S0`–`S5`), `QA-3.2`–`QA-3.4` și `P3`-urile selectate închise; `tables_at` ratificat de Arhitect; re-auditat `FAIL_NEEDS_FIX` pentru contradicția de cheie `QA-3.15` (`P1`) și `QA-3.16`..`3.18`, `3.23` (`P2`) — vezi `git show acb313a:docs/workflow/DEV_REPORT.md` și `docs/workflow/QA_REPORT.md`.
- **Ciclu 3 — Iteratia 1 (`WP-09`, `98de3e5` / `d968464` pe `cycle-3-thesis-alerts`):** `+77` teste (`968 passed, 0 warnings`); vezi `git show d968464:docs/workflow/DEV_REPORT.md` și `git show 6220c9c:docs/workflow/QA_REPORT.md`.
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** `+122` teste (`891 passed, 0 warnings`), integrat la `592a898` / `d189cac` / `9957e3f`.
- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** `+80` teste (`769 passed, 0 warnings`), auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, integrat la `0271942`.
