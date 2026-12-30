# Raport de Audit și Verificare QA (`Invest2`)

> **Instrucțiuni pentru QA:** Citește `docs/workflow/WORKFLOW_PROTOCOL.md`, `docs/workflow/ARCHITECT_PLAN.md` (ciclul activ) și `docs/workflow/DEV_REPORT.md`. Inspectează direct codul real și `git diff` — nu presupune că raportul DEV este complet sau exact. **Nu modifica niciun fișier din `app/`, `tests/` sau `alembic/`**; scrie constatările exclusiv în acest fișier.

---

## Starea Curentă

- **Ciclu / Sub-ciclu Auditare:** `Sub-ciclul 3.2 (WP-09.2)` și verdictul final pentru `Ciclul 3 (WP-09)`
- **Status:** `QA_COMPLETED`
- **Verdict Propus:** `PASS_WITH_MINOR_NOTES` (0 `P0`, 0 `P1`, 2 `P2`, 3 `P3`)
- **Model QA:** `Claude Sonnet 5.6 (claude-sonnet-5-6)` — **nu** `Gemini 4 Neon`
- **Base Git SHA:** `e221257` (Ciclul 3 și `main`: `8ff13e7`)
- **HEAD SHA auditat:** `fd1de4c` (cod și teste `4c51a15`; `fd1de4c` atinge doar `DEV_REPORT.md`)
- **Data auditului:** `2026-12-30`

### ⚠ Condiția de gate din plan NU este îndeplinită de acest audit

`ARCHITECT_PLAN.md` §3.6 pct. 5 și `AC-3.2.4` cer, înainte de merge în `main`, un audit într-o **sesiune nouă cu `Gemini 4 Neon`**. Acesta a rulat ca `Claude Sonnet 5.6`, în **aceeași sesiune** care a implementat sub-ciclul 3.1 și a făcut ambele audituri anterioare. Designul „noutate după data depunerii” din 3.2 a fost propunerea mea. Codul 3.2 l-a scris alt model (`Claude Opus 5.6`), din același laborator. Atenuare parțială: un agent cu context curat (același model), fără `docs/workflow/`, a atacat logica; constatările lui preluate aici le-am reprodus separat. **Merge-ul cere ori auditul `Gemini 4 Neon`, ori renunțarea explicită a utilizatorului la condiție.**

---

## 1. Criteriile Sub-ciclului 3.2 (`AC-3.2.1` – `AC-3.2.4`)

| Criteriu | Verdict | Dovada verificării |
|---|---|---|
| **`AC-3.2.1`** (`QA-3.15` + `QA-3.16`) | `PASS` (limită: `QA-3.25`) | Blocul din auditul 3.1: `3.15a` în zilele 0, 10, 11, 12 (nimic în 81), `3.15b` în 0, 10, `3.16a` în 0, 1, `3.16b` în 0, 2. Pe fluxul real (XML Form 4 → `warm_insider_cache` → cache pe disc → `run_alerts(cached_only=True)`): depunerea de a doua zi anunțată; 99.999 $ nu, 100.000 $ da; total 5.000.000 nu, 5.000.001 da; val apărut în timpul unei cumpărări anunțat după ce ea iese din fereastră. |
| **`AC-3.2.2`** (`QA-3.17` + `QA-3.18`) | `PASS` (note `QA-3.26`, `QA-3.28`) | `3.17` = `not_met 80.0 FY27`, și cu rândurile reordonate. `3.18`: actuală la 14 zile, veche la 15 și 100, identic prin regula proprie, predicatul din raport, textul din raport și pagina tezei. |
| **`AC-3.2.3`** (`QA-3.23`) | `PASS` | Mutanții mei pentru (a), (b), (c) în două variante și (d) sunt toți opriți. |
| **`AC-3.2.4`** (invarianți) | `PASS`, mai puțin auditul `Gemini 4 Neon` | `1024 passed` într-un singur proces, 0 warnings, 0 încercări de rețea (gardă pe socket, DNS, libcurl); `ticker-precision` 99,9%; maxim 399 de linii; SHA-256 pe `data/app.db*` identic; `main` neschimbat (`8ff13e7`). |

---

## 2. Concluzie pentru tot Ciclul 3 (`AC-3.1` – `AC-3.6`)

| Criteriu | Verdict | Dovada |
|---|---|---|
| **`AC-3.1`** (ponderi legacy, reset, `.env.example`) | `PASS` | Testele trec în suită. Codul e neschimbat din auditul 3.1, unde mutantul pe ponderi era oprit (preluat). |
| **`AC-3.2`** (schema `0014`, `< 400` linii) | `PASS` | `0006` → `0014` din CLI cu backup în folder temporar; a doua rulare nu schimbă nimic; downgrade la `0013` scoate doar cele 3 tabele, rândurile celorlalte rămân; din nou `head`. Copia bazei reale: `0013` → `0014`, 0 încălcări FK, `integrity_check` ok. `init_db()` dă aceeași schemă pe cele 3 tabele. |
| **`AC-3.3`** (teze, reguli, jurnal) | `PASS` | Testele trec; `thesis.py` neschimbat din auditul 3.1. Calculul manual P&L / exces vs SPY e din auditul Ciclului 3 (preluat). |
| **`AC-3.4`** (motorul de alerte) | `PASS` (limite: `QA-3.25` – `QA-3.27`) | `S0`–`S5` dau `[]`. Pe copia bazei reale: 7 alerte, apoi 0 noi la o oră și la o zi, 0 verificări eșuate, chei unice. Niciun client LLM în serviciile de alerte și teză. |
| **`AC-3.5`** (UI, i18n, 0 scrieri pe `GET`) | `PASS` | 11 pagini / rute `GET`, EN și RO, pe copie: toate 200, 0 scrieri, 0 rețea, maxim 196 ms. Pe `/alerts` și `/watchlist` în RO n-a rămas text englezesc din catalog. 9 rute `POST` cu `Origin` străin: 403. `POST /watchlist` și `/watchlist/toggle`: 12 cereri cu răspuns și stare a bazei identice cu `8ff13e7`. La 375 px, `/alerts`, `/watchlist`, `/watchlist/{s}` fără scroll orizontal (EN și RO). |
| **`AC-3.6`** (invarianți, Git) | `PASS` | Ca `AC-3.2.4`. În plus: domeniul nu importă `app.web`; 0 secrete în diff; 28 din 28 de analize salvate se încarcă prin `load_payload`. |

`/analiza/NVDA` are scroll orizontal la 375 px (310 px în RO, 250 în EN) din tabelul `an-table`. La `8ff13e7` depășirea e aceeași, deci nu vine din acest ciclu; merită un rând în backlog.

---

## 3. Verificări Adversariale & Comenzi Rulate Independent de QA

```text
git status -sb                      cycle-3-thesis-alerts...origin/cycle-3-thesis-alerts (+ docs/OPUS_5_5_IMPLEMENTATION_PLAN.md, neurmărit)
git diff --stat e221257..HEAD       8 fișiere, +292 / -32
git diff 8ff13e7..HEAD --check -- app tests alembic     curat
python -m pytest -q                 1024 passed, 0 warnings (un proces; și cu rețeaua blocată: 0 încercări)
python -m app.cli ticker-precision  94,6% pe etichete, 99,9% cu regulile curente
python -m app.cli quality (copie)   6 din 10 măsurate, 5 trec, AVGO pică (ca înainte)
module app/*.py >= 400 linii        niciunul (maxim 399, web_research.py)
sha256 data/app.db*                 FCB34D43… / 3417CA4B… / 36C14DFC…, identic înainte și după
```

Toate probele au folosit copii din `%TEMP%` (șterse), serverul cu `SCHEDULER_ENABLED=0` pe alte porturi; „Check now” nu a fost apăsat.

**Mutanți proprii** (copie din `git archive`, fără `.env` și `data/`): 22, din care **17 opriți** și 5 care trec de toate cele 1024 de teste (`QA-3.29`).

---

## 4. Defecte Identificate (ordonate `P0` → `P3`)

**Niciun defect `P0` sau `P1`.**

| ID | Sev. | Fișier:linie | Constatare | Direcție de remediere |
|---|---|---|---|---|
| `QA-3.25` | P2 | `app/services/alert_detectors.py:112-116`; `app/services/insider_scoring.py:73,170-181` | **Pragul de noutate este o singură dată, deci un formular care ajunge în cache după alertă cu o dată de depunere ≤ prag nu e anunțat niciodată.** (a) Al doilea formular din aceeași zi: 6 mil. $ anunțate, 50 mil. $ pierdute. (b) Un formular mai vechi a cărui descărcare eșuează o dată, în timp ce unul mai nou reușește: 20 mil. $ pierdute. Vânzarea intră în totalul alertei următoare și alerta pe persoană (% din deținere) rămâne. Probabilitate mică: formularele se descarcă de jobul zilnic (`jobs.py`, `_refresh_insiders`) și la generarea unei analize, deci o descărcare trebuie să cadă între două depuneri din aceeași zi sau să eșueze (agentul curat a reprodus și varianta cu alertele rulate în timpul descărcării). `P2`: codul urmează întocmai designul prescris. | Reține în detaliul alertei formularele deja numărate (URL / număr de depunere) și judecă noutatea după ele. Atenție: cheia `insider:sales:{symbol}:{latest_seen}` trebuie schimbată și ea, altfel `ON CONFLICT` blochează a doua alertă din aceeași zi. |
| `QA-3.26` | P2 | `app/services/analysis/watch.py:199-207,252-260` | **Un predicat din raport pe un trimestru care nu e în tabelul de estimări citește anul fiscal.** `eps_rev_30d_pct > 5` cu `period="Q3 FY27"` dă alertă „high” cu +80% (cifra FY27); la `eps_consensus_0y` consensul anual apare etichetat `Q3 FY27`. Este oglinda lui `QA-3.17`, pe calea structurată, care e cea principală. Promptul permite trimestre (`report_prompts.py:51-54`), iar tabelul ține doar trimestrul curent și următorul (`verified_data.py:19-25`). Regulile proprii refuză un trimestru aici. În baza reală: 0 predicate pe metrici EPS. Preexistent, scăpat și de auditurile anterioare. | În `_period_row` și `_period_read`, un trimestru absent din tabel nu are rând (ca un an fiscal absent). |
| `QA-3.27` | P3 | `app/services/analysis/form4.py:37,78`; `app/services/insider_scoring.py:72` | **Se citesc doar cele mai noi 80 de formulare.** O cumpărare depusă acum 59 de zile, aflată după 80 de formulare mai noi, dispare, iar alerta spune „fără cumpărări”; o vânzare de 40 mil. $ în aceeași poziție nu dă alertă. În cache-ul real nicio companie din 11 nu depășește limita (maxim 72 în 120 de zile). Preexistent. | Plafon după dată în fereastra citită sau mențiune că lista e incompletă. |
| `QA-3.28` | P3 | `app/services/analysis/watch.py:25,104,115-128` | **Formulări din text, doar pentru praguri fără predicat.** „first quarter FY27”, „primul trimestru FY27”, „trim. 1 FY27” citesc rândul anual (până la 3.2 citeau, din ordinea cheilor, un trimestru). Invers, „EPS FY27 revisions after Q1 results” dă `unknown`. „FY2027” nu e citit. „insider sales” în engleză nu e recunoscut (se caută „sell” / „vanzar”). | Lărgește `_ANY_QUARTER_RE` la cuvinte; acceptă anul pe 4 cifre. |
| `QA-3.29` | P3 | `tests/test_alerts.py:154,454`; `tests/test_watch.py:155` | **5 mutanți supraviețuiesc:** pragul de noutate `>` în loc de `>=` la 100.000 $; `covered_sales` citește și `insider:sale:` pe persoană (ar amuți definitiv alerta pe total); sufixul cheii vechi ignorat; trimestrul comparat fără an; anul trimestrului pe 4 cifre. **`test_an_alert_saved_without_its_latest_sale_counts_from_its_key` a rămas gol din 3.2:** cheia nouă coincide cu cea semănată, iar `ON CONFLICT` ascunde mutantul (pe `e221257` testul pica, pe `fd1de4c` trece). Codul actual e corect în toate cazurile. | În testul vechi, adaugă o vânzare mică mai nouă (ca la `3.23d`), plus cazurile de limită. |

### Reproducere (`QA-3.25`, `QA-3.26`)

Din rădăcina proiectului, cu `PYTHONPATH=.`; funcții pure, fără bază și fără rețea.

```python
from datetime import date, timedelta

from app.services import alert_detectors as det
from app.services.analysis import watch

TODAY = date(2026, 12, 30)


def sale(value, traded, filed):
    return {"kind": "sell", "value": value, "date": str(TODAY + timedelta(days=traded)),
            "filed": str(TODAY + timedelta(days=filed)), "planned": False, "insider": "X"}


def total_alert(rows, covered_day):
    view = {"summary": {"recent": {"buys": 0, "discretionary_sell_value": sum(r["value"] for r in rows)}}, "transactions": rows}
    drafts = det.insider_events("MU", view, TODAY + timedelta(days=1),
                                covered_sales_until=str(TODAY + timedelta(days=covered_day)))
    return [d.params["value"] for d in drafts if d.event_key.startswith("insider:sales:")]


# covered_day = the newest filing the previous alert counted
print("3.25a same filing day ", total_alert([sale(6e6, -1, 0), sale(50e6, -1, 0)], 0))
print("3.25b older, cached late", total_alert([sale(6e6, -2, -1), sale(20e6, -4, -2)], -1))
print("control next day       ", total_alert([sale(6e6, -1, 0), sale(50e6, -1, 1)], 0))

verified = {"eps_estimate_revisions": {"Q1 FY27": {"current": 1.0, "days_ago_30": 1.2},
                                       "Q2 FY27": {"current": 1.1, "days_ago_30": 1.0},
                                       "FY27": {"current": 9.0, "days_ago_30": 5.0}},
            "consensus_estimates": {"eps_usd": {"FY27": {"mean": 10.0}}}}
for key, value in (("eps_rev_30d_pct", 5), ("eps_consensus_0y", 9)):
    rule = {"metric_key": key, "operator": ">", "value": value, "period": "Q3 FY27"}
    [item] = watch.check_watch([{"indicator": "EPS Q3 FY27", "threshold": "x", "predicate": rule}], verified)
    print("3.26", key, item["status"], item["value"], item["matched_period"])
```

Rezultat pe `4c51a15`:

```text
3.25a same filing day  []
3.25b older, cached late []
control next day        ['$56 M']
3.26 eps_rev_30d_pct met 80.0 FY27
3.26 eps_consensus_0y met 10.0 Q3 FY27
```

---

## 5. Deciziile DEV și punctele din `DEV_REPORT.md` §6

| Subiect | Judecată |
|---|---|
| Decizia 1: un trimestru numit își citește propriul rând | **Acceptată.** Corectă și acoperită de teste. |
| Decizia 2: trimestru scris altfel → `unknown` | **Acceptată** ca direcție; incompletă (`QA-3.28`). |
| §6.1: două depuneri din aceeași zi | Confirmat; `P2`, `QA-3.25`. |
| §6.2: alerte 3.0 / 3.1 repetate o dată | Confirmat pe ambele forme (o singură repetare). Acceptabil: baza reală e la `0013`, fără tabelul `market_alerts`. Rămâne la `QA-3.19`. |
| §6.3: vânzarea de 1.000 $ în testul `3.23d` | Corect. Aceeași precauție lipsește în testul cheii vechi (`QA-3.29`). |
| §6.4: `alert_detectors.py` 268 de linii | Acceptabil (limita activă e 400). |
| §6.5: `docs/CERINTE.md` spune 968 de teste | Confirmat (`CERINTE.md:199`); de actualizat de Arhitect la închidere. |
| Suita în 4 grupuri paralele | Rulată de mine într-un singur proces: 1024 trecute. |

**Observație:** o regulă pe `insider_discretionary_sell_90d_usd` nu mai poate da alertă din ziua 15 după analiză, deși pe disc pot fi vânzări noi; reîmprospătarea zilnică Form 4 nu scrie suma în datele verificate. E consecința deciziei de 14 zile; detectorul `insider` acoperă separat vânzările curente.

**Backlog cunoscut** (`QA-3.19` – `QA-3.22`, `QA-3.24`, `QA-3.7b/c`, `QA-3.10`, `QA-3.13`): codul vizat nu a fost schimbat în 3.2; în afară de `QA-3.19`, nu le-am reprodus din nou.

---

## 6. Ce nu am putut verifica

- **Independența** (vezi avertismentul de la început).
- Date SEC vii: probele pe fluxul de formulare au folosit XML sintetic; nicio cerere în rețea.
- Badge-ul `G L` și „Mark as read” / „Dismiss” prin HTMX nu au fost repetate în browser (cod neschimbat din auditul 3.1).
- Fără analiză statică: `ruff` nu e instalat.
- Sincronizarea cu GitHub este cea din referința locală de urmărire.

---

## 7. Concluzie pentru Arhitect

`QA-3.15` – `QA-3.18` și `QA-3.23` sunt remediate, iar Ciclul 3 îndeplinește `AC-3.1` – `AC-3.6`. Rămân două `P2` înguste: `QA-3.26` (reparație locală, câteva linii) și `QA-3.25` (cere o schimbare de design la memorarea vânzărilor numărate). Recomandare: `QA-3.26` și testul gol din `QA-3.29` la începutul Ciclului 4 sau într-un sub-ciclu scurt 3.3; `QA-3.25` la decizia Arhitectului; restul în backlog. **Înainte de merge în `main`: auditul `Gemini 4 Neon` cerut de plan sau renunțarea explicită a utilizatorului la el.**

---

## Istoric Cicluri Închise

- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** Auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, închis la `0271942`.
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** Închis prin review direct Arhitect la `9957e3f` (Varianta B confirmată de utilizator; `891 passed, 0 warnings`).

## Istoric Iterații Ciclu 3

- **Iterația 1 (`d968464`, `Claude Sonnet 5.6`):** `FAIL_NEEDS_FIX` — `QA-3.1` (P1), `QA-3.2`–`QA-3.4` (P2), `QA-3.5`–`QA-3.14` (P3). Raportul integral, cu blocul de reproducere `S0`–`S5` la care trimite `ARCHITECT_PLAN.md`: `git show 6220c9c:docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.1 (`acb313a`, `Claude Sonnet 5.6`, neindependent):** `FAIL_NEEDS_FIX` — `QA-3.15` (P1), `QA-3.16`–`QA-3.18` și `QA-3.23` (P2), `QA-3.19`–`QA-3.22` și `QA-3.24` (P3). Raportul integral, cu blocul de reproducere `3.15`–`3.18`: `git show e221257:docs/workflow/QA_REPORT.md`.
