# Raport de Audit și Verificare QA (`Invest2`)

> **Instrucțiuni pentru QA:** Citește `docs/workflow/WORKFLOW_PROTOCOL.md`, `docs/workflow/ARCHITECT_PLAN.md` (ciclul activ) și `docs/workflow/DEV_REPORT.md`. Inspectează direct codul real și `git diff` — nu presupune că raportul DEV este complet sau exact. **Nu modifica niciun fișier din `app/`, `tests/` sau `alembic/`**; scrie constatările exclusiv în acest fișier.

---

## Starea Curentă

- **Ciclu / Sub-ciclu Auditare:** `Sub-ciclul 3.1 (WP-09.1 — Remediere Constatări QA Ciclul 3)`
- **Status:** `QA_COMPLETED`
- **Verdict Propus:** `FAIL_NEEDS_FIX` (un defect P1: `QA-3.15`)
- **Model QA:** `Claude Sonnet 5.6 (claude-sonnet-5-6)`
- **Independență:** **auditul nu este independent.** Același model, în aceeași sesiune, a implementat sub-ciclul 3.1 (și a făcut auditul Ciclului 3). Ca atenuare parțială, atacul pe proveniență și pe vânzările insiderilor l-a făcut un agent cu context curat (același model), fără `DEV_REPORT.md`; constatările lui preluate aici le-am reprodus separat. Pentru un gate independent e nevoie de alt model, într-o sesiune nouă.
- **Base Git SHA:** `6220c9c` (cod auditat anterior `d968464`; `main` `8ff13e7`)
- **HEAD SHA auditat:** `acb313a` (cod și teste `9df22ce`; `acb313a` atinge doar `DEV_REPORT.md`)
- **Data auditului:** `2026-12-30`

---

## 1. Verificarea Criteriilor de Acceptare (`AC`)

| Criteriu | Verdict | Dovada verificării |
|---|---|---|
| **`AC-3.1.1`** (`S0`–`S5`, `test_alerts.py:185`, „date vechi”, cifre reîmprospătate) | `PASS` | Blocul vechi neschimbat (`S0`, `S1`, `S3`, `S5`) dă `[]`; `S2` și `S4` cu script propriu dau `[]`. Testele noi acoperă reguli proprii, praguri structurate și textuale și pagina tezei (nu și regula neîndeplinită pe date vechi, `QA-3.23`). În browser, o regulă pe o analiză de 200 de zile arată „date vechi”, iar una reîmprospătată de snapshot „îndeplinită acum”. Cazurile din afara `S0`–`S5`: `QA-3.17`, `QA-3.18`. |
| **`AC-3.1.2`** (fără re-alertare la ieșirea din fereastră; modul pur) | `PASS` pe textul criteriului; **`FAIL` pe `Task 3.1.2` pct. 3** (`QA-3.15`) | Ieșirea vârfului fără depuneri noi, sau cu o vânzare de 1.000 $, dă 0 alerte; `alert_detectors.py` nu atinge baza. Dar un val nou real nu este anunțat cât timp cea mai mare vânzare veche rămâne în fereastră. |
| **`AC-3.1.3`** (profil v1 real; cei 7 mutanți) | `PASS` | Am aplicat din nou cei 7 mutanți ai auditului anterior, pe o copie a proiectului: toți sunt opriți. |
| **`AC-3.1.4`** (`QA-3.6`, `3.7a`, `3.8`, `3.9`, `3.14`, i18n) | `PASS` | ID `-1`, `0`, `2**63`, `10**30` → 422 pe toate cele 3 rute; `2**63-1` → 404. Preț scris de mână → fără SPY; câmp gol sau cu spații → preț și SPY automate. Exact 20.000 de caractere cu CRLF acceptate, 20.001 refuzate. Browser: `period` activ exact pentru cele 6 metrici din 19; o valoare refuzată rămâne în câmp; sumarul urmează rândurile după „citit” și „ascunde”. Golirea câmpului și textul „doar ultima valoare” verificate doar în cod (`thesis.html:118-125`). |
| **`AC-3.1.5`** (0 warnings, 0 rețea, `< 400` linii, baza intactă, Git curat) | `PASS` | `996 passed`, 0 warnings; 0 încercări de rețea cu gardă pe socket/DNS/libcurl. Niciun modul din `app/` cu ≥ 400 de linii. SHA-256 pe `data/app.db*` identic. Commit-urile ating 18 fișiere de cod, traduceri și teste plus `DEV_REPORT.md`; `main` neschimbat. |

---

## 2. Verificări Adversariale & Comenzi Rulate Independent de QA

```text
git status -sb                      cycle-3-thesis-alerts...origin/cycle-3-thesis-alerts (+ docs/OPUS_5_5_IMPLEMENTATION_PLAN.md, neurmărit)
git log -1 --format=%h HEAD / main  acb313a / 8ff13e7
git diff 6220c9c..acb313a --stat    19 fișiere, +654 / -106
git diff 6220c9c..acb313a --check   curat
python -m pytest -q                 996 passed, 0 warnings (și cu rețeaua blocată: 0 încercări)
python -m app.cli ticker-precision  99,9% (țintă 90%)
module app/*.py >= 400 linii        niciunul
sha256 data/app.db*                 FCB34D43… / 3417CA4B… / 36C14DFC…, identic înainte și după
```

Probele pe date reale au folosit doar o copie a bazei din `%TEMP%` (ștearsă), cu `run_alerts(cached_only=True)` și serverul pe alt port cu `SCHEDULER_ENABLED=0`; „Check now” nu a fost apăsat. Singura eroare din consola browserului este răspunsul 400 provocat intenționat cu o perioadă greșită.

**Mutanți proprii pe testele noi**, pe o copie a proiectului (întâi testele atinse, apoi suita întreagă pentru supraviețuitori): 16 mutanți, **6 opriți**, 10 trec de toate cele 996 de teste.

| Rezultat | Mutanți |
|---|---|
| Opriți (6) | toate rândurile anuale datate după `tables_at`; revizia din text își pierde anul; prag de noutate 1 $; ziua deja acoperită numărată iar; limita ID din jurnal scoasă; preț scris de mână comparat cu SPY |
| Goluri reale (8) | prospețimea ignoră anul numit; „neîndeplinit” pe date vechi arătat ca actual; data acoperită = ultimul rând, nu cea mai nouă; alertele ascunse uitate (`QA-3.23`); preț / snapshot / tabele din ziua analizei ignorate; `MAX_ROW_ID = 2**63` (`QA-3.24`) |
| Echivalenți în aplicație (2) | ramura pentru `dict` simplu din `alert_types._day_of` (aplicația trimite mereu `OverlayDict`); `matched_period` pe pragurile trimestriale din text (nimeni nu îl citește pentru acele metrici) |

---

## 3. Defecte și Probleme Identificate (ordonate `P0` → `P3`)

Severitățile urmează tabelul din `WORKFLOW_PROTOCOL.md`. **`P0`:** niciunul.

| ID | Sev. | Fișier:linie | Constatare | Origine |
|---|---|---|---|---|
| `QA-3.15` | **P1** | `app/services/alert_detectors.py:123-127`; `app/services/alerts.py:166` | **Val nou de vânzări neanunțat.** Cheia alertei rămâne data celei mai mari vânzări, iar `on_conflict_do_nothing` o aruncă. 6 mil. $ acum 10 zile (alertă), apoi trei vânzări de 5 mil. $: următoarea alertă abia în ziua 81. Cu o singură vânzare nouă de 4 mil. $: niciodată. `Task 3.1.2` pct. 3 cere ca un val de ≥ 100.000 $ „să emită normal alerta”. `P1` după tabelul protocolului (cerință îndeplinită parțial); pct. 2 din același task prescrie însă cheia, deci Arhitectul poate arbitra. | Cheia e veche; cerința e nouă și neîndeplinită |
| `QA-3.16` | P2 | `app/services/alert_detectors.py:107-110` | **Vânzare depusă târziu pierdută.** „Nou” se judecă după data tranzacției. 20 mil. $ depusă după alertă, tranzacționată înaintea celei numărate: `d968464` anunța „26 mil. $”, acum nimic. O vânzare de 1.000 $ datată în ziua primei alerte devine pragul și ascunde 50 mil. $ depuse peste două zile. | **Regresie** din 3.1; respectă litera specificației |
| `QA-3.17` | P2 | `app/services/analysis/watch.py:121` | **„EPS FY27 revisions” (text) citește rândul trimestrului.** În payload-urile reale rândurile sunt `Q1 FY27, Q2 FY27, FY27, FY28`, iar prima cheie terminată în `FY27` e trimestrul. Alertă falsă (−16,7%) deși FY27 a crescut cu 80%; alertă ratată când FY27 scade cu 20%. | Preexistent, scăpat de auditul anterior. În cele 3 praguri reale de azi: niciunul pe revizii |
| `QA-3.18` | P2 | `app/services/alert_types.py:17,57` | **Suma vânzărilor pe 90 de zile e actuală 100 de zile.** La 99–100 de zile regula „> 5 mil. $” dă alertă și „îndeplinită acum”, deși nicio vânzare din sumă nu mai e în fereastră. | Preexistent; respectă specificația (`REPORTED_DAYS`) |
| `QA-3.23` | P2 | `tests/` (cod: `alert_types.py` `_day_of`, `thesis_views.py` `_rule_status`, `alerts.py:97-106`) | **Reparațiile din 3.1 pot fi stricate fără ca vreun test să pice.** (a) prospețimea ignoră anul fiscal numit: un FY28 vechi lângă un FY27 proaspăt ar da alertă, ca în `QA-3.1`; (b) o regulă neîndeplinită pe date vechi arătată „neîndeplinită acum”; (c) la mai multe alerte de vânzări, data acoperită luată de pe ultimul rând citit; (d) alertele ascunse nu mai acoperă nimic (`QA-3.2` revine). Codul actual este corect în toate patru. | Goluri în testele noi |
| `QA-3.19` | P3 | `app/services/alerts.py:89-94`; `tests/test_alerts.py:436-437` | O alertă salvată de codul vechi (cheie = cea mai **mare** vânzare) se repetă o dată, fără depuneri noi. Testul folosește `_days(10)`, cea mai nouă vânzare, pe care codul vechi n-ar fi scris-o aici, deci ascunde cazul. | Prescris de specificație; în baza reală nu există astfel de rânduri |
| `QA-3.20` | P3 | `app/services/analysis/watch.py:84-85` | „Operating margin Q4 FY27” (neraportat) este „îndeplinit” pe cifra TTM; la marja brută răspunsul corect e „în așteptare”. | Preexistent |
| `QA-3.21` | P3 | `app/services/alert_detectors.py:230-232` | Detectorul de revizii ignoră `tables_at`: tabele citite acum 21 de zile dau `rev30d:MU:up`, iar regula proprie pe aceleași date arată „date vechi”. | Preexistent; reparația din 3.1 nu îl acoperă |
| `QA-3.22` | P3 | `app/services/verified_overlay.py:44-55` | Dacă analiza nu are `year_ago`, schimbarea anului fiscal nu e detectată: `0y` al anului următor e scris ca FY26 și datat azi (alertă −16,7%). | Preexistent; cere un câmp lipsă de la Yahoo |
| `QA-3.24` | P3 | `tests/` (cod: `verified_overlay.py:80-108`, `web/routes/alerts.py` `MAX_ROW_ID`) | Limite netestate: preț, snapshot și tabele din **aceeași zi** cu analiza; ID exact `2**63` pe rutele de alerte. Codul actual este corect. | Goluri în testele noi |

### Reproducere (`QA-3.15` – `QA-3.18`)

Din rădăcina proiectului, cu `PYTHONPATH=.`; funcții pure, fără bază și fără rețea.

```python
from datetime import date, timedelta

from app.services import alert_detectors as det
from app.services.alert_types import SymbolContext
from app.services.analysis import watch
from app.services.verified_overlay import overlay

TODAY = date(2026, 12, 30)


def day(offset):
    return (TODAY + timedelta(days=offset)).isoformat()


def sale(value, traded, filed=None):
    return {"kind": "sell", "value": value, "date": day(traded), "filed": day(traded if filed is None else filed),
            "planned": False, "insider": "X"}


def announced(rows, days):
    """(day, total) of each new insider:sales alert over daily runs; covered date as alerts.covered_sales keeps it."""
    keys, covered, found = set(), None, []
    for offset in days:
        today = TODAY + timedelta(days=offset)
        seen = [r for r in rows if r["filed"] <= today.isoformat() and r["date"] >= day(offset - 90)]
        total = sum(r["value"] for r in seen)
        view = {"summary": {"recent": {"buys": 0, "discretionary_sell_value": total}}, "transactions": seen}
        for draft in det.insider_events("MU", view, today, covered_sales_until=covered):
            if draft.event_key.startswith("insider:sales:") and draft.event_key not in keys:
                keys.add(draft.event_key)
                found.append((offset, draft.params["value"]))
                covered = max(covered or "", draft.params["latest_date"])
    return found


print("3.15a", announced([sale(6e6, -10), sale(5e6, 10), sale(5e6, 11), sale(5e6, 12)], range(86)))
print("3.15b", announced([sale(6e6, -10), sale(4e6, 10)], range(111)))
print("3.16a", announced([sale(6e6, -1, 0), sale(20e6, -3, 1)], range(6)))
print("3.16b", announced([sale(6e6, -5), sale(1_000, 0), sale(50e6, -2, 2)], range(6)))

rows = {"eps_estimate_revisions": {"Q1 FY27": {"current": 1.0, "days_ago_30": 1.2},  # the order of real payloads
                                   "Q2 FY27": {"current": 1.1, "days_ago_30": 1.1},
                                   "FY27": {"current": 9.0, "days_ago_30": 5.0}}}
text = [{"indicator": "EPS FY27 revisions", "threshold": "negative revisions"}]
[item] = watch.check_watch(text, overlay(rows, None, None, TODAY))
print("3.17", item["status"], item["value"], item["matched_period"])

sold = {"insiders": {"last_90_days": {"discretionary_sell_value_usd": 8e6}}}
old = SymbolContext(symbol="MU", today=TODAY, analysed_on=TODAY - timedelta(days=100),
                    verified=overlay(sold, None, None, TODAY - timedelta(days=100)))
print("3.18", old.is_current("insider_discretionary_sell_90d_usd"))
```

Rezultat pe `9df22ce`:

```text
3.15a [(0, '$6 M'), (81, '$15 M')]
3.15b [(0, '$6 M')]
3.16a [(0, '$6 M')]
3.16b [(0, '$6 M')]
3.17 met -16.7 Q1 FY27
3.18 True
```

### Direcții de remediere (decizia e a Arhitectului)

- **`QA-3.15`:** specificația se contrazice (pct. 2 prescrie cheia după cea mai mare vânzare, pct. 3 cere alertă la val nou). Variantă probată pe o copie a detectorului: cheia `insider:sales:{symbol}:{latest_date}`. Valurile noi sunt anunțate (zilele 10, 11, 12), iar îmbătrânirea ferestrei și vânzarea de 1.000 $ rămân tăcute. `test_large_sales_outside_a_plan` trebuie actualizat. De testat: val nou cu vârful vechi încă în fereastră.
- **`QA-3.16`:** prag pe data depunerii (`filed`, prezentă pe rândurile SEC; lipsește pe cele Yahoo, unde rămâne data tranzacției).
- **`QA-3.17`:** potrivire doar pe `fiscal_years(rows)`; test cu chei pe trimestre înaintea celor anuale.
- **`QA-3.18`:** adăugarea metricii în `MARKET_METRICS` (14 zile).

---

## 4. Abaterile și punctele deschise din `DEV_REPORT.md` §6

| # | Subiect | Acceptabil? | Severitate / observație |
|---|---|---|---|
| 1 | `tables_at` în loc de `snapshot.as_of_date` | **Da** | Corect și necesar; specificația ar trebui actualizată. Incomplet: `QA-3.21`. |
| 2 | `alert_detectors.py` 261 de linii (`Task 3.4` cerea `< 250`) | **Da** | Fără severitate: invariantul activ este `< 400`. |
| 3 | `QA-3.14` prin actualizare în pagină | **Da** | Nu e abatere: specificația permite explicit reîmprospătarea la `alerts-changed`. Cu filtrul „doar necitite”, rândul citit rămâne numărat până la reîncărcare, în acord cu ce se vede. |
| 4 | Vânzare depusă târziu | **Nu** | P2, `QA-3.16`. |
| 5 | Suma pe 90 de zile, actuală 100 de zile | De decis | P2, `QA-3.18`. |
| 6 | Cheia alertei pe total neschimbată | **Nu** | **P1**, `QA-3.15`. `DEV_REPORT.md` o descrie drept „comportament neschimbat”, fără să spună că specificația cere alerta. |
| 7 | Alerte vechi fără `latest_date` | Da, cu corecția testului | P3, `QA-3.19`. |

### Observații (nu sunt defecte)

- O regulă pe trimestru nereportat, pe o analiză de 200 de zile, arată „nepublicat încă”, nu „date vechi”; specificația acoperă doar `met` / `not_met`.
- Comportamentul JavaScript din cele două șabloane nu are test de execuție; testele verifică doar prezența codului în pagină.
- Cheile noi `matched_metric` / `matched_period` ajung și în `previous_watch` din `diff.py`; șablonul nu le folosește, iar nimic nu validează strict cheile.
- Cazuri atacate fără rezultat: preț fără dată; preț vechi; multiplu pe care snapshot-ul nu l-a adus; praguri în română; ADR; companie fără analiză; copiere a `OverlayDict` care să piardă datele; alerte ascunse; cumpărare în fereastră; rulare repetată pe aceleași date.

### Ce nu am putut verifica

- Lățimea de 375 px și interfața în engleză nu au fost parcurse din nou în browser.
- Nu sunt instalate `ruff`, `mypy`, `bandit`; nicio analiză statică.
- Sincronizarea cu GitHub este cea din referința locală de urmărire; nu am contactat rețeaua.
- Etichetarea monedei pentru prețuri non-USD nu a fost atacată.

---

## 5. Concluzie pentru Arhitect

`QA-3.1`–`QA-3.4` și `P3`-urile alese sunt remediate. Gate-ul nu trece din cauza `QA-3.15`: o cerință din `Task 3.1.2` este îndeplinită doar parțial, iar efectul este un val de vânzări ale insiderilor neanunțat. Propunere pentru Sub-ciclul 3.2: `QA-3.15` (obligatoriu), `QA-3.16`, `QA-3.17` și testele din `QA-3.23` (recomandate, locale), decizie pe `QA-3.18`; `QA-3.19`–`QA-3.22` și `QA-3.24` în backlog. Re-auditul ar trebui făcut de alt model.

---

## Istoric Cicluri Închise

- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** Auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, închis la `0271942`.
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** Închis prin review direct Arhitect la `9957e3f` (Varianta B confirmată de utilizator; `891 passed, 0 warnings`).

## Istoric Iterații Ciclu 3

- **Iterația 1 (`d968464`, `Claude Sonnet 5.6`):** `FAIL_NEEDS_FIX` — `QA-3.1` (P1), `QA-3.2`–`QA-3.4` (P2), `QA-3.5`–`QA-3.14` (P3). Raportul integral, cu blocul de reproducere `S0`–`S5` la care trimite `ARCHITECT_PLAN.md`: `git show 6220c9c:docs/workflow/QA_REPORT.md`.
