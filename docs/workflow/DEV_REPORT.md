# Raport de Implementare DEV (`Invest2`)

> **Instrucțiuni pentru DEV:** Completează acest fișier la finalul implementării ciclului sau sub-ciclului activ din `docs/workflow/ARCHITECT_PLAN.md` (§3.8–§3.9 — Sub-ciclul 3.3), după ce ai rulat toate comenzile de verificare din `docs/workflow/WORKFLOW_PROTOCOL.md`. Nu modifica `ARCHITECT_PLAN.md` sau `QA_REPORT.md`. **La finalul răspunsului tău în chat, emite promptul gata de lipit pentru QA (`Gemini 4 Neon`, sesiune nouă)!**

---

## Starea Curentă

- **Ciclu / Sub-ciclu:** `Sub-ciclul 3.3 (WP-09.3 — Remediere QA-3.26 Predicat Trimestru Absent & QA-3.29 Teste Anti-Mutanți)`
- **Status:** `READY_FOR_QA`
- **Model DEV:** `Claude Opus 5.6`
- **Branch:** `cycle-3-thesis-alerts`
- **Base Git SHA:** `527efff` *(cod Sub-ciclul 3.2: `4c51a15`; `main` `8ff13e7`)*
- **HEAD Git SHA:** `dc299b4` *(cod și teste; commitul următor modifică doar acest raport)*
- **Data completării:** `2026-12-30`

---

## 1. Rezumatul Modificărilor Efectuate (`Task 3.3.1` .. `Task 3.3.2`)

**Task 3.3.1 — predicat pe un trimestru absent din tabelul de estimări (`QA-3.26`)**
- `watch._named_quarter` recunoaște un trimestru și îi caută rândul. Îl folosesc acum și citirea din text, și predicatele, deci cele două căi răspund la fel.
- `watch._period_key` alege rândul unui predicat. Un trimestru prezent își citește rândul, oricum ar fi scris („q2 fy27”, „Q2FY27”, „Q2 FY2027”); unul absent nu are rând și dă `unknown`.
- `_period_row` și `_period_read` pornesc din aceeași alegere, deci `matched_period` este mereu rândul citit cu adevărat.
- Regula acoperă `eps_rev_30d_pct`, `eps_consensus_0y` și `eps_consensus_1y`.

**Task 3.3.2 — testul cheii vechi și cazurile de graniță (`QA-3.29`)**
- Testul cheii vechi rulează și cu o vânzare mică mai nouă, deci nu mai este salvat de cheia unică.
- Am adăugat cele 4 aserțiuni cerute. Codul era deja corect acolo.

**Consecințe de știut**
1. Un trimestru scris altfel într-un predicat („FY27 Q3”, „3Q FY27”, „T3 FY27”) dă `unknown`, ca în text.
2. La consens, un an fiscal absent (`FY29`) are acum `matched_period` gol, nu `FY29`; statusul era deja `unknown`. Când perioada este text liber („next report”), `matched_period` este anul citit, nu textul.
3. `QA-3.25` a rămas neschimbat, conform deciziei Arhitectului.

---

## 2. Fișiere Create / Modificate (cu număr de linii final pentru modulele `.py`, toate `< 400`)

| Fișier | Acțiune (`Creat` / `Modificat`) | Linii finale | Scopul modificării |
|---|---|---|---|
| `app/services/analysis/watch.py` | `Modificat` | `360` | `_named_quarter`, `_period_key`; `_period_row` și `_period_read` pe aceeași alegere |
| `tests/test_watch.py` | `Modificat` | `206` | `QA-3.26` și cazurile cu trimestre din `QA-3.29` |
| `tests/test_alerts.py` | `Modificat` | `519` | Testul cheii vechi, pragul de 100.000 $, alerta pe persoană |
| `docs/workflow/DEV_REPORT.md` | `Modificat` | — | Acest raport |

---

## 3. Mapare pe Criteriile de Acceptare (`AC-3.3.1` .. `AC-3.3.3`)

- **`AC-3.3.1`:** îndeplinit. Ambele linii `3.26` din blocul QA dau `unknown None None`.
- **`AC-3.3.2`:** îndeplinit. Cei 5 mutanți din `QA-3.29`, inclusiv sufixul cheii vechi, sunt opriți; la fel 3 mutanți pe noua logică (§5).
- **`AC-3.3.3`:** îndeplinit. 1068 de teste trecute într-un singur proces, 0 warnings, 0 cereri de rețea; niciun fișier `.py` din `app/` cu ≥ 400 de linii; `data/app.db*` neschimbat; branch urcat, `main` neatins; promptul QA emis în chat.

---

## 4. Teste Noi / Corectate în Sub-ciclul 3.3

44 de cazuri noi (1024 → 1068).

| Fișier test | Funcție test | Ce defect / scenariu QA acoperă |
|---|---|---|
| `tests/test_watch.py` | `test_a_quarter_missing_from_the_estimates_never_reads_the_year` (21 de cazuri) | `QA-3.26`: 7 scrieri ale unui trimestru absent × 3 metrici → `unknown`, fără valoare și fără perioadă |
| `tests/test_watch.py` | `test_a_quarter_of_the_estimates_reads_its_own_row` (12 cazuri) | `QA-3.26`: `Q2 FY27` prezent, în 4 scrieri × 3 metrici, dă cifra trimestrului |
| `tests/test_watch.py` | `test_a_period_that_names_no_quarter_still_reads_the_fiscal_year` (6 cazuri) | Fără regresie: „latest” și textul liber citesc în continuare anul |
| `tests/test_watch.py` | `test_revisions_read_the_year_or_the_quarter_they_name` (+2 cazuri) | `QA-3.29`: `Q1 FY28` nu este `Q1 FY27`; `Q1 FY2027` este |
| `tests/test_alerts.py` | `test_an_alert_saved_without_its_latest_sale_counts_from_its_key` *(corectat)* | `QA-3.29`: ștergerea sufixului din cheie pică acum testul |
| `tests/test_alerts.py` | `test_new_sales_are_news_from_100k` (2 cazuri) | `QA-3.29`: 100.000 $ dă o alertă, 99.999 $ niciuna |
| `tests/test_alerts.py` | `test_an_alert_about_one_person_does_not_cover_the_total` | `QA-3.29`: `insider:sale:` nu acoperă totalul |

---

## 5. Rezultatul Exact al Comenzilor de Verificare

Garda de rețea a înregistrat doar cele 6 adrese IP scrise în testele SSRF vechi (`test_security.py`, `test_web_research.py`), pe care aplicația le refuză; nicio conexiune.

```text
$ python -m pytest -q   # un singur proces, cu garda de rețea (ultimele linii)
........................................................................ [ 94%]
............................................................             [100%]
NETGUARD hits=6 ['::ffff:127.0.0.1', '::ffff:10.0.0.5', '169.254.169.254', '10.1.2.3', '0.0.0.0', '10.0.0.5']
1068 passed in 45.21s
exit 0

$ PYTHONPATH=. python <blocul de reproducere din QA_REPORT.md §4>   # 3.25 = limita acceptată
3.25a same filing day  []
3.25b older, cached late []
control next day        ['$56 M']
3.26 eps_rev_30d_pct unknown None None
3.26 eps_consensus_0y unknown None None

$ mutanți, fiecare pe o copie temporară a proiectului (numărul de teste care pică)
OPRIT  3.26 trimestrul absent citeste anul: 21
OPRIT  3.26 perioada citita ramane cea ceruta (consens): 20
OPRIT  3.26 trimestru scris altfel ignorat: 15
OPRIT  3.29 prag > in loc de >=: 1
OPRIT  3.29 covered_sales citeste si alertele pe persoana: 1
OPRIT  3.29 sufixul cheii vechi ignorat: 1
OPRIT  3.29 trimestru comparat fara an: 4
OPRIT  3.29 an pe 4 cifre: 4

$ pragurile din rapoartele salvate, cod nou față de 527efff (copie temporară, ștearsă)
28 analize, 3 praguri, 0 predicate EPS; rezultate identice

$ python -m app.cli ticker-precision
kind          n  labelled ok     now    kept
plain       115        94.8%  100.0%  100.0%
cashtag      62        93.5%   98.3%  100.0%
shout        18        88.9%  100.0%  100.0%
exchange      5       100.0%  100.0%  100.0%

weighted by how common each kind is: 94.6% as labelled, 99.9% with the current rules (target 90%); real tickers kept: 100.0%
no longer extracted (wrong before): #85 BNY, #88 CATL, #89 CL, #111 MA, #145 SBC, #146 SBC, #39 PY, #59 WES, #61 XXX, #186 BYD, #187 ES
exit 0

$ python -m app.cli quality   # pe o copie temporară, ștearsă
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
dc299b4 WP-09.3 (Sub-ciclul 3.3): predicate EPS pe trimestre absente și teste de graniță pentru alerte
527efff Workflow: deschidere Sub-ciclu 3.3 (WP-09.3) pentru DEV și ștafetă ARHITECT->DEV->QA
```

---

## 6. Note / Zone de Atenție pentru Gate-ul QA Cross-Model (`Gemini 4 Neon`)

1. **Unde merită insistat:** `watch._named_quarter` și `watch._period_key`, folosite de toate pragurile pe estimări EPS, din text și din predicate.
2. **În baza reală nu există încă predicate pe metrici EPS** (3 praguri în 28 de analize), deci `QA-3.26` este acoperit doar de teste și de date construite.
3. **Limite acceptate de Arhitect, neschimbate:** `QA-3.25` (o alertă pe total pe zi de depunere), `QA-3.27` și `QA-3.28` (backlog).
4. **Rămâne din familia `QA-3.28`:** un trimestru scris lipit sau în cuvinte („FY27Q3”, „3QFY27”, „T3FY27”, „third quarter FY27”) nu este recunoscut nici în predicate și citește anul fiscal, ca înainte. Promptul cere forma `Q1 FY27`. Reparația ar fi aceeași ca la `QA-3.28`: lărgirea lui `_ANY_QUARTER_RE`.
5. **Revizie independentă înainte de commit** (agent cu context curat, același laborator): nicio regresie față de `527efff`; punctul 4 vine de acolo.
6. **`quality`, `alerts` și `db-upgrade` din `app.cli` scriu în baza din `DATABASE_URL`**: doar pe o copie temporară. Pentru alerte fără rețea: `run_alerts(db, settings, cached_only=True)`.

---

## Istoric Iteratii Anterioare

- **Sub-ciclul 3.2 (`WP-09.2`, `4c51a15` / `fd1de4c` pe `cycle-3-thesis-alerts`):** `+28` teste (`1024 passed, 0 warnings`), `QA-3.15`–`QA-3.18` și `QA-3.23` închise; audit preliminar `Claude Sonnet 5.6` `PASS_WITH_MINOR_NOTES` (`QA-3.26`, `QA-3.29` preluate în `3.3`; `QA-3.25` acceptat ca limită pe zi de depunere) — vezi `git show fd1de4c:docs/workflow/DEV_REPORT.md` și `docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.1 (`WP-09.1`, `9df22ce` / `acb313a` pe `cycle-3-thesis-alerts`):** `+28` teste (`996 passed, 0 warnings`); vezi `git show acb313a:docs/workflow/DEV_REPORT.md` și `git show e221257:docs/workflow/QA_REPORT.md`.
- **Ciclu 3 — Iteratia 1 (`WP-09`, `98de3e5` / `d968464` pe `cycle-3-thesis-alerts`):** `+77` teste (`968 passed, 0 warnings`); vezi `git show d968464:docs/workflow/DEV_REPORT.md` și `git show 6220c9c:docs/workflow/QA_REPORT.md`.
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** `+122` teste (`891 passed, 0 warnings`), integrat la `592a898` / `d189cac` / `9957e3f`.
- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** `+80` teste (`769 passed, 0 warnings`), auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, integrat la `0271942`.
