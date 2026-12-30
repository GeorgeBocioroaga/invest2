# Raport de Audit și Verificare QA (`Invest2`)

> **Instrucțiuni pentru QA:** Citește `docs/workflow/WORKFLOW_PROTOCOL.md`, `docs/workflow/ARCHITECT_PLAN.md` (ciclul activ) și `docs/workflow/DEV_REPORT.md`. Inspectează direct codul real și `git diff` — nu presupune că raportul DEV este complet sau exact. **Nu modifica niciun fișier din `app/`, `tests/` sau `alembic/`**; scrie constatările exclusiv în acest fișier.

---

## Starea Curentă

- **Ciclu / Sub-ciclu Auditare:** audit final `Ciclul 3 (WP-09)`, cu `Sub-ciclul 3.4 (WP-09.4)`
- **Status:** `QA_COMPLETED`
- **Verdict Propus:** `FAIL_NEEDS_FIX` (0 `P0`, 1 `P1`, 3 `P2`, 7 `P3`)
- **Model QA:** `Claude Sonnet 5.6 (claude-sonnet-5-6)` — **nu** `Gemini 4 Neon`
- **Base Git SHA:** `e681c03` (Ciclul 3 și `main`: `8ff13e7`)
- **HEAD SHA auditat:** `08a15b1` (cod și teste `a917658`)
- **Data auditului:** `2026-12-30`

### ⚠ Condiția de gate independent NU este îndeplinită

Nu sunt `Gemini 4 Neon` și aceasta nu e o sesiune nouă: e sesiunea care a implementat sub-ciclul 3.1 și a scris toate auditurile anterioare, inclusiv constatările pe care 3.4 le repară. Codul 3.2 – 3.4 l-a scris `Claude Opus 5.6`, din același laborator.

Atenuare parțială: doi agenți cu context curat (același model), fără `docs/` — unul a atacat citirea textului, unul a citit integral cele 45 de fișiere de cod și teste ale ciclului. Ce am preluat de la ei am reprodus cu scripturi proprii. Defectul `P1` l-a găsit al doilea.

---

## 1. Criteriile Sub-ciclului 3.4 (`AC-3.4.1` – `AC-3.4.5`)

Toate cinci trec. Verdictul `FAIL` vine din criteriul de ciclu `AC-3.4` (§2), nu din fix-urile 3.4.

| Criteriu | Verdict | Dovada verificării |
|---|---|---|
| **`AC-3.4.1`** (cereri simultane) | `PASS` | 14 combinații (teză, regulă adăugată / ștearsă, notă adăugată / ștearsă, ștergere teză) × 25, apoi × 20 cu fereastra lărgită la 50 ms: 0 eșecuri; aceeași probă pică 10 din 14 pe `e681c03`. Formular refuzat: `400`, nimic scris, lock liber imediat. A doua ștergere a aceleiași note: `404`. Cu lock-ul de scriere ținut de altă conexiune, toate `GET`-urile probate răspund imediat. |
| **`AC-3.4.2`** (praguri și perioade) | `PASS` (limite: `QA-3.48`, `3.49`, `3.51`) | Blocul din auditul 3.3 dă exact valorile cerute. Pe copia bazei migrată: codul nou dă 3 alerte `sec_filing`, apoi 0; codul vechi dă și alerta falsă `SMCI`. Toate cele 67 de praguri salvate: 4 diferențe față de `e681c03`, toate corecte. |
| **`AC-3.4.3`** (SPY, jurnal orfan) | `PASS` (vezi `QA-3.50`) | SPY vechi de 0 / 1 / 5 zile: folosit; 6 / 30: `None`, la salvare și la afișare; preț fără dată: fără SPY; preț vechi de 10 zile: primește SPY din ziua lui. Simbolul cu note rămâne în `/watchlist` și are bara cu link pe `/analiza/{symbol}`, EN și RO; dispare odată cu ultima notă. |
| **`AC-3.4.4`** (ziua tabelelor) | `PASS` | 0 / 13 / 14 zile: alertă; 15 / 21: nu. Tabele din 28.02 într-un snapshot din 03.03: cheia rămâne pe februarie. Fără `tables_at`: ziua snapshotului. |
| **`AC-3.4.5`** (invarianți, Git) | `PASS` | `1401 passed`, 0 warnings, 0 încercări de rețea; maxim 399 de linii (`watch.py` 325, `watch_text.py` 169); SHA-256 pe `data/app.db*` identic; `HEAD` egal cu referința `origin`; `main` neschimbat. |

**Stare defecte din auditul 3.3:** închise `QA-3.30` – `QA-3.36`, `QA-3.38`, `QA-3.39`. Amânate conform planului: `QA-3.37`, `QA-3.40` – `QA-3.46`.

---

## 2. Tot Ciclul 3 (`AC-3.1` – `AC-3.6`)

| Criteriu | Verdict | Dovada |
|---|---|---|
| **`AC-3.1`** (ponderi) | `PASS` | Bază goală: 0,30 / 0,25 / 0,20 / 0,25. Profil v1 (4 chei): revizii, calitate și insideri 0; `/settings` arată zerourile și le păstrează la salvarea formularului; reset: toate 7 salvate; salvare completă respectată. |
| **`AC-3.2`** (schema `0014`) | `PASS` | `0006` → `0014` din CLI, cu un backup în `BACKUP_DIR` temporar; a doua rulare nu schimbă nimic; downgrade la `0013` scoate doar cele 3 tabele, rândurile rămân; din nou `head`; `init_db()` dă aceeași schemă; 0 încălcări FK, `integrity_check` ok. Copia bazei reale: `0013` → `0014`. |
| **`AC-3.3`** (teze, reguli, jurnal) | `PASS`, cu `P2`: `QA-3.50` | 31 de formulare greșite (NaN, inf, „1,5”, negative, peste 20.000 de caractere, metrică sau tip necunoscut): `400`, nimic scris. Calcul manual: −25% / SPY +10% / exces −35%, identic. Preț tastat: fără exces. |
| **`AC-3.4`** (motorul de alerte) | **`FAIL`**: `QA-3.47`; `P2`: `QA-3.48`, `QA-3.49` | Alertele de insideri pot număra vânzări ale **altei companii**. Restul probelor trec: limitele detectorilor, la prag și imediat sub / peste, 0 nepotriviri; copia bazei reale: 3 alerte, apoi 0 noi la o oră, la o zi, după ascunderea tuturor și la 35 de zile, chei unice; `S0` – `S5` dau `[]` (`S2`, `S4` cu scripturi proprii); blocul `3.15` – `3.18` ca înainte; pe cele mai noi rapoarte salvate niciun prag nu e `met` (27 de itemi). |
| **`AC-3.5`** (UI, i18n) | `PASS` | 14 rute `GET`, EN și RO: `200`, 0 scrieri, maxim 297 ms; textele ostile apar escapate, linkurile `javascript:` și `http:` nu sunt legate. 14 cereri pe `POST /watchlist` și `/toggle`: răspuns și bază identice cu `8ff13e7`. Cererile HTMX și cele fără JavaScript, cu clientul de test. Browser, pe copie: `G L`, perioada dezactivată pe preț, XSS inert, consolă curată, 375 px fără depășire în afară de `/analiza/NVDA` (310 px, cunoscut). |
| **`AC-3.6`** (invarianți, securitate) | `PASS` | Niciun import din `app/web` în afara stratului web și a `app/main.py`; niciun apel AI în motorul de alerte; 28 din 28 de analize salvate se încarcă; 0 secrete în diff; 10 `POST` cu `Origin` străin: `403`; ID uriaș / inexistent: `422` / `404`; nota altui simbol: `404`. |

---

## 3. Comenzi Rulate Independent de QA

```text
git status -sb                      cycle-3-thesis-alerts...origin/cycle-3-thesis-alerts (+ docs/OPUS_5_5_IMPLEMENTATION_PLAN.md, neurmărit)
git diff --stat 8ff13e7..HEAD       52 fișiere, +5157 / -274
git diff --stat e681c03..HEAD       14 fișiere, +761 / -149
python -m pytest -q                 1401 passed, 0 warnings (un proces, cu rețeaua blocată: 0 încercări)
python -m app.cli ticker-precision  94,6% pe etichete, 99,9% cu regulile curente
python -m app.cli quality (copie)   6 din 10 măsurate, 5 trec, AVGO pică (17% roșu, ca înainte)
module app/*.py >= 400 linii        niciunul (maxim 399, web_research.py)
sha256 data/app.db*                 FCB34D43… / 3417CA4B… / 36C14DFC…, identic înainte și după
blocurile din auditul 3.3 (§4)      3.31: pending + 3 × unknown; 3.32, 3.33a unknown; 3.33b not_met -0.1; 3.36 []; 3.30 kept 2 și [303, 303];
                                    3.34 TypeError la formatare (excess_pct e None, cum se cere)
run_alerts(cached_only) × 2 (copie) 3 create, apoi 0; fără SMCI (codul e681c03: 4, cu watch_rule SMCI)
```

**Citirea textului:** 122 de praguri EN / RO și 79 de perioade, scrise de mine. După judecata mea, 48 de răspunsuri `met` / `not_met` greșite față de 59 la `e681c03`, și un singur răspuns corect pierdut (`up to 15% down`). Perioadele ies corect, în afară de `QA-3.51`. Pe texte de 2.000 de caractere, maxim 28 ms: nicio explozie de regex.

**Mutanți proprii** pe codul din 3.4 (copie din `git archive`, fără `.env` și `data/`): 34, din care 31 opriți; 3 trec de toate cele 1401 teste (`QA-3.53`).

Toate probele au folosit copii temporare (șterse), iar serverul a rulat cu `SCHEDULER_ENABLED=0` pe alt port; „Check now” nu a fost apăsat.

---

## 4. Defecte Identificate (ordonate `P0` → `P3`)

**Niciun defect `P0`.**

### `P1`

**`QA-3.47` — Tranzacții în acțiunile altei companii sunt numărate ca tranzacții ale insiderilor.** `app/services/analysis/form4.py:94` (emitentul nu e citit), `app/services/insider_scoring.py:73-76` (alerte și clasament), `app/services/analysis/insiders.py:93, 129` (analiza).

Indexul SEC al unei companii conține și formularele pe care ea le depune ca **raportor** (deținător în altă companie). Toate sunt numărate drept insideri ai ei.

- **Pe cache-ul real:** în indexul `Alphabet` sunt 5 formulare (din 80 de documente în cache) depuse de fondurile `GV`, cu vânzări la 18,68 – 19,66 $ pe acțiune — nu sunt acțiuni `GOOGL`. Cu formularele depuse până la 30.07.2026, detectorul dă `Insider sales without a 10b5-1 plan: $12 M in 90 days, no purchases`; cei 11,7 mil. $ sunt **în întregime** din aceste formulare. `GOOGL` nu e azi urmărit în baza reală, iar vânzările au ieșit din fereastră, deci nu există acum o alertă falsă.
- **Efecte din cod, nereproduse separat:** o cumpărare a companiei în altă firmă pune `recent.buys > 0` și ascunde vânzările reale ale insiderilor ei (`alert_detectors.py:128`); formularele străine ocupă din limita de 80 (`QA-3.27`).
- Cititorul e din Ciclul 2 (pe `main` distorsionează deja scorul de insideri); Ciclul 3 îl transformă în alertă care afirmă ceva fals. De aceea `P1`: `AC-3.4` cere alerte generate corect. Arhitectul poate decide că e defect de Ciclu 2, tratat separat; atunci verdictul devine `PASS_WITH_MINOR_NOTES`.

*Remediere:* `parse_form4` citește `issuer/issuerCik`, iar rândurile al căror emitent nu e compania se ignoră. Documentele parsate din cache nu au câmpul, deci trebuie marcate cu versiune și recitite. Test: blocul de mai jos, plus o cumpărare străină care nu ascunde vânzările proprii.

```python
from datetime import date, datetime, timezone

from app.services import alert_detectors as det, insider_scoring as ins
from app.services.analysis import form4

# the followed company (MU) is the reporting owner; the shares sold are OTHER's
XML = """<ownershipDocument>
<issuer><issuerCik>0000000999</issuerCik><issuerTradingSymbol>OTHER</issuerTradingSymbol></issuer>
<reportingOwner><reportingOwnerId><rptOwnerName>MICRON TECHNOLOGY INC</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><isTenPercentOwner>1</isTenPercentOwner></reportingOwnerRelationship></reportingOwner>
<nonDerivativeTable><nonDerivativeTransaction><transactionDate><value>2027-01-11</value></transactionDate>
<transactionCoding><transactionCode>S</transactionCode></transactionCoding><transactionAmounts>
<transactionShares><value>1000000</value></transactionShares>
<transactionPricePerShare><value>90</value></transactionPricePerShare>
<transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode></transactionAmounts>
<postTransactionAmounts><sharesOwnedFollowingTransaction><value>9000000</value></sharesOwnedFollowingTransaction>
</postTransactionAmounts></nonDerivativeTransaction></nonDerivativeTable><aff10b5One>0</aff10b5One></ownershipDocument>"""

rows = ins.filing_rows(form4.parse_form4(XML), {"accession": "a", "filed": "2027-01-12", "url": "https://x"})
view = ins.build_insider_view({"transactions": rows, "filings": 1}, [], datetime(2027, 1, 13, tzinfo=timezone.utc))
for draft in det.insider_events("MU", {**view, "transactions": rows}, date(2027, 1, 13)):
    print(draft.event_key, draft.params["value"])
```

Rezultat pe `a917658`: `insider:sales:MU:2027-01-12 $90 M` (corect: nimic).

### `P2`

**`QA-3.48` — 3.4 aduce citiri `met` false pe care `e681c03` nu le avea.** `app/services/analysis/watch_text.py:30-31, 94-107`. Nu apar în cele 67 de praguri reale.

| Formă | Exemple (toate `met`, fals) | La `e681c03` |
|---|---|---|
| Mărimea unei schimbări, după un punct de plecare, citită ca nivel | `from 72%, expands more than 3%` (marja 60); `de la 72%, urcă peste 3%`; `from $1.50, up more than $0.10`; revizii: `from $15, up more than $1` | `not_met` |
| `at least` / `at most`, nou recunoscute, pe o mărime | `improves by at least 2 points`; `drops by at most 70 bps`; `rises by at least $0.05`; `expands by at least 50 bps` | `unknown` |
| Negații românești citite pe dos | `nu mai mult de 3x`, `nu mai mare de 3x` (raportul 4); `nu mai puțin de 70%`, `nu mai mic de 70%` (marja 60) | `unknown` |

*Remediere:* un număr precedat de `by` / `cu` / `of` sau de un verb de schimbare, ori urmat de `points` / `pp` / `bps`, → `unknown` pe **toate** ramurile, nu doar după un punct de plecare; `nu` / `not` / `no` în fața comparatorului → `unknown`.

**`QA-3.49` — rămân familii de citiri `met` false, preexistente.** Același rezultat la `e681c03` și pe `main` (`8ff13e7`); alerta pe baza lor e nouă în Ciclul 3. Niciuna nu apare în cele 67 de praguri reale.

| Familie | Exemplu `met`, fals | Fișier:linie |
|---|---|---|
| Negații | `not below 70%`, `nu sub 70%`, `no more than 3x`, `no downward revisions`, `fără revizii negative` | `watch_text.py:119-121, 156-169` |
| Mărime fără punct de plecare | `scade cu peste 2 puncte`, `increase of 2 points`, `reduced by more than $500 million` | `watch_text.py:94-103` |
| Separator de mii | `above $2,600 million` citit 2,6 milioane | `watch_text.py:71` |
| Alt număr luat drept prag | `CY27 above 65%`, `trimestrul 3 peste 65%`, `by 31 March above 65%` | `watch_text.py:64-69` |
| Semn minus pierdut | `below −5%` (minus Unicode) cu marja −2; `below -$4 billion` | `watch_text.py:21` |
| Trimestru din indicator răspuns cu TTM | `Operating margin Q1 FY28` (neraportat) `below 25%` | `watch.py:53-62` |
| Număr scris în cuvinte | `more than two downward revisions` | `watch_text.py:156-169` |

*Remediere:* aceeași regulă de prudență (`unknown` la negație, la un număr care nu e nivelul sau la o formă neînțeleasă). Poate intra în backlog după `QA-3.48`.

**`QA-3.50` — Excesul față de SPY poate compara zile diferite.** `app/services/thesis.py:129-137`; `app/services/momentum.py:45-57`. Jobul de prețuri sare peste simbolurile care au închiderea de ieri, deci descarcă o zi da, una nu: rulat marți și miercuri cu un `download` fals, miercuri a descărcat 0, iar un preț al acțiunii de miercuri e împerecheat cu `SPY` de marți. Perechea se salvează în jurnal (`spy_price_at_entry`). Toleranța de 5 zile e cerută de plan (`Task 3.4.3`), dar docstring-ul spune că ambele randamente acoperă aceleași zile; eroarea este mișcarea `SPY` în zilele de decalaj. *Remediere:* jobul să aducă `SPY` până azi, sau exces doar când datele coincid (cu excepția weekendului).

### `P3`

| ID | Fișier:linie | Constatare |
|---|---|---|
| `QA-3.51` | `watch.py:28, 176-179` | Perioada de predicat `anul 2028`, `in FY28` sau `FY28 consensus` primește cifra `FY27`. `anul 20xx` e intenția expresiei, dar nu se potrivește niciodată (ancora `^20` din interior). Preexistent. |
| `QA-3.52` | `watch.py:193-198`; `watch_text.py:142-153` | Pierderi spre `unknown`, noi: perioada `Latest` / `latest quarter` / `Q4-FY26`; `for at least two quarters` scris în cuvinte; `negative revisions (consensus now $14.20)`. Direcția e cea sigură. |
| `QA-3.53` | `tests/test_watch.py` | 3 mutanți supraviețuiesc: `watch_text.py:100` (`from 70% then 60% below 65%`), `:137` (`above $2 billion` pe o marjă) și `:122` (`below 60% or above 70%`). Codul e corect pe toate trei. |
| `QA-3.54` | `watch_text.py:139` | Exact pe prag, `≥ 68%`, `at least 68%`, `cel puțin 68%` dau `not_met` (comparație strictă). |
| `QA-3.55` | `templates/watchlist.html:8`; `docs/CERINTE.md:199` | Subtitlul paginii nu pomenește companiile care au doar note; documentul spune „1068+” teste (sunt 1401). |
| `QA-3.56` | `templates/thesis.html:147`; `web/routes/watchlist.py:50-51` | Nota de watchlist din pagina tezei vine precompletată, dar trimisă goală răspunde `303` și păstrează textul vechi: nu poate fi ștearsă. |
| `QA-3.57` | `watch.py:324` | Sume sub 500.000 $ apar „$0 M” în textul regulii și în titlul alertei. Formatorul e de pe `main`; alerta e nouă. |

### Observații (nenumărate în verdict)

- **`QA-3.25` (limită acceptată):** cititorul cu context curat o consideră gravă și de reparat înainte de merge — o vânzare de 50 mil. $ depusă în aceeași zi cu una deja anunțată, fără alte depuneri, nu e anunțată niciodată dacă nu trece de 20% din deținere. Efectul este cel deja documentat; nu am găsit unul mai grav.
- `POST /watchlist` sau `/toggle` trimis odată cu un `POST` pe același simbol nou: ruta veche dă `500` (20 din 20 cu fereastra lărgită), datele rămân coerente. Două adăugări vechi simultane dau `500` și pe `main` (25 din 25). Protocolul pune o cursă reală la `P1`; o las aici fiindcă e a rutei vechi, preexistentă, în afara `Task 3.4.1`, și cere două formulare trimise în aceeași clipă. Arhitectul o poate reclasifica.
- `below 70% for 2 consecutive quarters` se evaluează dintr-o singură cifră (preexistent).
- „Numărul de revizii în jos” (raport `NVDA` mai vechi) e citit ca „există revizii în jos” → `met` (preexistent).
- Rămân cele acceptate sau amânate: `QA-3.37`, `QA-3.40` – `QA-3.46`, antetul `Host` pe `GET` (`WP-14`), splitul de acțiuni la ținte.

### Reproducere (`QA-3.48`, `3.49`, `3.51`)

Din rădăcina proiectului, cu `PYTHONPATH=.`; funcții pure, fără bază și fără rețea.

```python
from app.services.analysis import watch

VERIFIED = {
    "profitability_and_health": {"gross_margin_ttm_pct": 60.0, "operating_margin_ttm_pct": -2.0,
                                 "net_debt_to_ebitda": 4.0},
    "quarterly_history": [{"quarter": "Q4 FY26", "eps_actual_usd": 1.2, "revenue_usd": 2.5e9}],
    "eps_estimate_revisions": {"FY27": {"current": 14.2, "days_ago_30": 15.0}},  # -5.3%
    "consensus_estimates": {"eps_usd": {"FY27": {"mean": 14.2}, "FY28": {"mean": 18.0}}}}

for qa, indicator, threshold in (
        ("3.48", "Gross margin", "from 72%, expands more than 3%"),
        ("3.48", "EPS Q4 FY26", "from $1.50, up more than $0.10"),
        ("3.48", "Gross margin", "improves by at least 2 points"),
        ("3.48", "Net debt to EBITDA", "nu mai mult de 3x"),
        ("3.48", "Gross margin", "nu mai puțin de 70%"),
        ("3.49", "Gross margin", "not below 70%"),
        ("3.49", "EPS FY27 revisions", "no downward revisions"),
        ("3.49", "Gross margin", "scade cu peste 2 puncte"),
        ("3.49", "Revenue Q4 FY26", "above $2,600 million"),
        ("3.49", "Gross margin", "CY27 above 65%"),
        ("3.49", "Operating margin", "below −5%"),
        ("3.49", "Operating margin Q1 FY28", "below 25%"),
        ("3.49", "EPS FY27 revisions", "more than two downward revisions")):
    [r] = watch.check_watch([{"indicator": indicator, "threshold": threshold}], VERIFIED)
    print(qa, repr(threshold), r["status"])

for period in ("anul 2028", "in FY28", "FY28 consensus"):
    rule = {"metric_key": "eps_consensus_0y", "operator": "<", "value": 15, "period": period}
    [r] = watch.check_watch([{"indicator": "EPS", "threshold": "x", "predicate": rule}], VERIFIED)
    print("3.51", repr(period), r["status"], r["value"], r["matched_period"])
```

Rezultat pe `a917658`: toate cele 13 rânduri `3.48` / `3.49` dau `met` (corect ar fi `not_met` sau `unknown`); cele 3 rânduri `3.51` dau `met 14.2 FY27`.

---

## 5. „Consecințe de știut” și `DEV_REPORT.md` §6

| Subiect | Judecată |
|---|---|
| Consecințele 1 – 4 (reguli cu semn, procent + dolari, preț fără dată, subtitlu) | Confirmate; subtitlul e `QA-3.55`. |
| §6.1: alertele false găsite de revizorul DEV sunt reparate | Exemplele lui, da. Varianta finală are încă `QA-3.48`; „cu peste 2 puncte” e reparat doar după un punct de plecare. |
| §6.3: marja cu trimestru în indicator citește TTM | Confirmat, preexistent (în `QA-3.49`). |
| §6.4: „next report”, `CY2028` citesc anul metricii | Confirmat; la fel `anul 2028` (`QA-3.51`). |

---

## 6. Ce nu am putut verifica

- **Independența** (vezi avertismentul de la început).
- **Emitentul celor 5 formulare `GV`** nu se poate citi din cache (nu e păstrat), iar în rețea nu am făcut cereri. Concluzia vine din raportori (fonduri `GV`, în indexul `Alphabet`) și din preț (~19 $ față de ~270 $).
- Date SEC / Yahoo vii. Scheduler-ul nu a rulat viu.
- Fișierele ciclului neschimbate după `bee7677` nu le-am recitit integral în această tură (le-a citit agentul cu context curat). CSS-ul și cataloagele RO nu le-am citit rând cu rând.
- Fără analiză statică: `ruff` nu e instalat.
- Sincronizarea cu GitHub este cea din referința locală de urmărire.

---

## 7. Concluzie pentru Arhitect

Sub-ciclul 3.4 își îndeplinește criteriile: cursa de scriere, alerta falsă `SMCI`, SPY-ul vechi, jurnalul orfan și tabelele vechi sunt reparate. Ciclul nu trece din cauza `QA-3.47`, un defect mai vechi de citire pe care motorul de alerte îl face vizibil. Recomandare pentru Sub-ciclul 3.5, pe același branch: `QA-3.47` și `QA-3.48`; la `QA-3.50` decide Arhitectul; `QA-3.49` și `P3`-urile în backlog. **Merge-ul cere și auditul `Gemini 4 Neon` într-o sesiune nouă, sau renunțarea explicită a utilizatorului la el.**

---

## Istoric Cicluri Închise

- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** Auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, închis la `0271942`.
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** Închis prin review direct Arhitect la `9957e3f` (Varianta B confirmată de utilizator; `891 passed, 0 warnings`).

## Istoric Iterații Ciclu 3

- **Iterația 1 (`d968464`, `Claude Sonnet 5.6`):** `FAIL_NEEDS_FIX` — `QA-3.1` (P1), `QA-3.2`–`QA-3.4` (P2), `QA-3.5`–`QA-3.14` (P3). Raportul integral, cu blocul de reproducere `S0`–`S5` la care trimite `ARCHITECT_PLAN.md`: `git show 6220c9c:docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.1 (`acb313a`, `Claude Sonnet 5.6`, neindependent):** `FAIL_NEEDS_FIX` — `QA-3.15` (P1), `QA-3.16`–`QA-3.18` și `QA-3.23` (P2), `QA-3.19`–`QA-3.22` și `QA-3.24` (P3). Raportul integral, cu blocul de reproducere `3.15`–`3.18`: `git show e221257:docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.2 (`fd1de4c`, `Claude Sonnet 5.6`, neindependent):** `PASS_WITH_MINOR_NOTES` — `QA-3.25`, `QA-3.26` (P2), `QA-3.27`–`QA-3.29` (P3). Raportul integral, cu blocul de reproducere `3.25`–`3.26`: `git show 527efff:docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.3 (`bee7677`, `Claude Sonnet 5.6`, neindependent):** `FAIL_NEEDS_FIX` — `QA-3.30` (P1), `QA-3.31`–`QA-3.37` (P2), `QA-3.38`–`QA-3.46` (P3). Raportul integral, cu blocurile de reproducere `3.30`–`3.37`: `git show e681c03:docs/workflow/QA_REPORT.md`.
