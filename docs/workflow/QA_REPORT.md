# Raport de Audit și Verificare QA (`Invest2`)

> **Instrucțiuni pentru QA:** Citește `docs/workflow/WORKFLOW_PROTOCOL.md`, `docs/workflow/ARCHITECT_PLAN.md` (ciclul activ) și `docs/workflow/DEV_REPORT.md`. Inspectează direct codul real și `git diff` — nu presupune că raportul DEV este complet sau exact. **Nu modifica niciun fișier din `app/`, `tests/` sau `alembic/`**; scrie constatările exclusiv în acest fișier.

---

## Starea Curentă

- **Ciclu / Sub-ciclu Auditare:** audit final `Ciclul 3 (WP-09)`, cu `Sub-ciclul 3.3 (WP-09.3)`
- **Status:** `QA_COMPLETED`
- **Verdict Propus:** `FAIL_NEEDS_FIX` (0 `P0`, 1 `P1`, 7 `P2`, 9 `P3`)
- **Model QA:** `Claude Sonnet 5.6 (claude-sonnet-5-6)` — **nu** `Gemini 4 Neon`
- **Base Git SHA:** `527efff` (Ciclul 3 și `main`: `8ff13e7`)
- **HEAD SHA auditat:** `bee7677` (cod și teste `dc299b4`)
- **Data auditului:** `2026-12-30`

### ⚠ Condiția de gate independent NU este îndeplinită

Nu sunt `Gemini 4 Neon` și aceasta nu e o sesiune nouă: e sesiunea care a implementat sub-ciclul 3.1 și a făcut toate auditurile anterioare ale Ciclului 3; designul din 3.2 a fost propunerea mea. Codul 3.2 și 3.3 l-a scris `Claude Opus 5.6`, din același laborator.

Atenuare parțială: doi agenți cu context curat (același model), fără `docs/`, au atacat stratul web și motorul de alerte. Ce am preluat de la ei am reprodus cu scripturi proprii. **Defectele `QA-3.30` – `QA-3.37` existau și la auditurile mele anterioare, care le-au scăpat.** La `QA-3.36`, funcția `_tables_day` am adăugat-o eu în 3.1, doar pentru praguri, nu și pentru detectorul de revizii.

---

## 1. Criteriile Sub-ciclului 3.3 (`AC-3.3.1` – `AC-3.3.3`)

| Criteriu | Verdict | Dovada verificării |
|---|---|---|
| **`AC-3.3.1`** (`QA-3.26`) | `PASS` (limită: `QA-3.31`) | Ambele linii `3.26` din blocul auditului 3.2 dau `unknown None None`. Matrice de 26 de scrieri × 3 metrici × 3 tabele, `HEAD` față de `527efff`: nicio regresie; fiecare schimbare e de la cifra anului la rândul trimestrului sau la `unknown`, plus `matched_period` normalizat. Alerte: predicatele pe `Q2` alertează la 0 și 14 zile, nu la 15; `Q3` (absent) deloc. |
| **`AC-3.3.2`** (`QA-3.29`) | `PASS` | Cei 5 mutanți, scriși de mine, pică testele („an pe 4 cifre” pe partea textului; pe partea cheii din tabel mutantul e echivalent). |
| **`AC-3.3.3`** (invarianți, Git) | `PASS`, mai puțin auditul `Gemini 4 Neon` | `1068 passed`, 0 warnings, 0 încercări de rețea; maxim 399 de linii; SHA-256 pe `data/app.db*` identic; `main` neschimbat; branch egal cu referința `origin`. |

---

## 2. Tot Ciclul 3 (`AC-3.1` – `AC-3.6`)

| Criteriu | Verdict | Dovada |
|---|---|---|
| **`AC-3.1`** (ponderi) | `PASS` | Bază goală: 0,30/0,25/0,20/0,25. Profil v1 (4 chei): revizii, calitate și insideri 0. `/settings` arată zerourile și le păstrează la salvare; reset: toate 7 salvate; salvare completă respectată. `.env.example` complet. |
| **`AC-3.2`** (schema `0014`) | `PASS` | `0006` → `0014` din CLI, cu backup într-un `BACKUP_DIR` temporar; a doua rulare nu schimbă nimic; downgrade la `0013` scoate doar cele 3 tabele; din nou `head`; `init_db()` dă aceeași schemă; 0 încălcări FK. Copia bazei reale: `0013` (20 de tabele) → `0014`, rânduri neschimbate. |
| **`AC-3.3`** (teze, reguli, jurnal) | **`PARȚIAL`** (`QA-3.30`, `QA-3.34`, `QA-3.35`) | 31 de formulare greșite (NaN, inf, „1,5”, negative, peste 20.000 de caractere, metrică sau tip necunoscut): 400, nimic scris. Calcul manual: −25% / SPY +10% / exces −35%, identic. Preț tastat: fără exces. Dar o regulă se poate pierde la cereri simultane. |
| **`AC-3.4`** (motorul de alerte) | `PASS`, cu `P2`: `QA-3.31` – `QA-3.33`, `QA-3.36`, `QA-3.37` | Limitele celor 6 detectori, la prag și imediat sub / peste: 0 nepotriviri. Copia bazei reale: 4 alerte, apoi 0 noi la o oră, la o zi, după ascunderea tuturor și la 35 de zile; chei unice. `S0`–`S5` dau `[]` (`S2`, `S4` cu scripturi proprii); blocul `3.15`–`3.18`: noutate doar la depuneri noi, `3.17` = `not_met 80.0 FY27`, `3.18` = `False`. 0 apeluri LLM în motor. |
| **`AC-3.5`** (UI, i18n) | `PASS` (note `QA-3.44`, `QA-3.45`) | 14 rute `GET`, EN și RO: 200, 0 scrieri, 0 rețea, maxim 261 ms; paginile celor 7 companii analizate: 200. 10 `POST` + „Check now” cu `Origin` străin: 403. ID uriaș / inexistent: 422 / 404. 14 cereri pe `POST /watchlist` și `/toggle` (add, update, remove): răspuns și bază identice cu `8ff13e7`. HTMX și fără JavaScript merg. Browser, pe copie: `G L`, „Marchează ca citită”, perioada dezactivată pe preț, XSS inert, 375 px fără depășire pe `/alerts`, `/watchlist`, `/watchlist/{s}`, consolă curată. |
| **`AC-3.6`** (invarianți) | `PASS` | Ca `AC-3.3.3`. Niciun import din `app/web` în afara stratului web; 0 secrete în diff; 28 din 28 de analize salvate se încarcă. |

---

## 3. Comenzi Rulate Independent de QA

```text
git status -sb                      cycle-3-thesis-alerts...origin/cycle-3-thesis-alerts (+ docs/OPUS_5_5_IMPLEMENTATION_PLAN.md, neurmărit)
git diff --stat 8ff13e7..HEAD       51 fișiere, +4355 / -195
git diff --stat 527efff..HEAD       4 fișiere, +197 / -36
python -m pytest -q                 1068 passed, 0 warnings (un proces; și cu rețeaua blocată: 0 încercări)
python -m app.cli ticker-precision  94,6% pe etichete, 99,9% cu regulile curente
python -m app.cli quality (copie)   6 din 10 măsurate, 5 trec, AVGO pică (ca înainte)
module app/*.py >= 400 linii        niciunul (maxim 399, web_research.py)
sha256 data/app.db*                 FCB34D43… / 3417CA4B… / 36C14DFC…, identic înainte și după
bloc din auditul 3.2 (§4)           3.25a [], 3.25b [], control ['$56 M'], 3.26 ×2 unknown None None
```

**Mutanți proprii** (copie din `git archive`, fără `.env` și `data/`): 22, din care 19 opriți; 1 echivalent și 2 reali care trec de toate testele (`QA-3.38`).

Toate probele au folosit copii din `%TEMP%` (șterse), serverul cu `SCHEDULER_ENABLED=0` pe alt port; „Check now” nu a fost apăsat.

---

## 4. Defecte Identificate (ordonate `P0` → `P3`)

**Niciun defect `P0`.**

### `P1`

**`QA-3.30` — condiție de cursă: o regulă salvată se pierde fără eroare.** `app/web/routes/watchlist.py:137-144` (citește lista, apoi o scrie întreagă, fără tranzacție de scriere); `app/services/thesis.py:64-83` (verifică, apoi inserează).

- Două reguli diferite trimise simultan: ambele `303`, rămâne una (20 din 20 de încercări).
- Prima salvare trimisă de două ori simultan pe un simbol nou: `303` și `500` (20 din 20).

`WORKFLOW_PROTOCOL.md` §5 pune „race condition real” la `P1`. Declanșarea cere două trimiteri suprapuse de la același utilizator (de exemplu din două file), deci în folosire normală probabilitatea e mică. **Dacă Arhitectul îl retrogradează la `P2`, verdictul devine `PASS_WITH_MINOR_NOTES`** (tot fără gate).

*Remediere:* `begin_immediate` (`app/db/session.py:63`) în jurul citirii și scrierii din rutele `POST`, sau `ON CONFLICT DO NOTHING` la inserările de ticker și teză; test cu două cereri simultane.

### `P2`

| ID | Fișier:linie | Constatare | Direcție de remediere |
|---|---|---|---|
| `QA-3.31` | `app/services/analysis/watch.py:231-236,275` | **Metrici trimestriale cu perioada scrisă altfel citesc ultimul trimestru raportat.** `FY27`, `FY27 Q1`, `1Q FY27`, `next quarter` dau `met` pe `eps_actual_quarter`, `revenue_quarter`, `gross_margin_quarter`, iar `matched_period` repetă cererea. Promptul permite `FY27` (`report_prompts.py:52-54`). Contrazice „Consecința 1” din `DEV_REPORT.md` pentru aceste metrici. Aceeași familie, pe estimări: formele lipite sau în cuvinte citesc anul (§6.4 DEV). Regulile proprii refuză asemenea perioade. În baza reală: 3 predicate, toate `latest`. | Un singur cititor de perioade: orice în afară de gol, `latest` sau un trimestru recunoscut dă `unknown`. |
| `QA-3.32` | `app/services/analysis/watch.py:163-180` | **Alertă falsă pe datele reale.** Pe copia bazei, singura alertă de prag este SMCI „Net Debt Decrease from $2.3 billion (now $2.27 B)”. Pragul e „îndeplinit” chiar pe cifrele raportului din 23.11 care l-a scris (2.265.954.304 $, rotunjit în text la 2,3 miliarde), deși raportul cere urmărirea la următorul trimestru. Citirea textului e identică la `8ff13e7`; alerta „mare” e nouă. Va apărea la prima rulare după merge. | „from X” / „de la X” → `unknown`; sau nu anunța un prag din raport deja îndeplinit pe datele raportului. |
| `QA-3.33` | `app/services/analysis/watch.py:137-162` | **Revizii din text, `met` fals.** „>5 downward revisions vs <3 upward” compară numărul 5 cu consensul EPS în dolari (`met` la 4,00). Pragul cu acest tipar există în raportul GEV; azi nu se declanșează doar fiindcă EPS e 25,96. „downward revisions of more than 10%” dă `met` la −0,1%. La fel la `8ff13e7`. | Număr de revizii → `unknown`; compară mărimea când pragul are procent. |
| `QA-3.34` | `app/services/thesis.py:128-133` | **Excesul față de SPY poate folosi o închidere SPY mult mai veche decât prețul**, iar valoarea se salvează definitiv. Preț de azi, SPY de acum 30 de zile: pagina arată −10%, excesul real e 0%. Apare când companiile primesc snapshot înaintea descărcării prețurilor (companie abia adăugată, descărcare eșuată). Codul urmează planul („ultima închidere SPY”). În baza reală SPY e la 25.11, snapshoturile la 27.11. | SPY doar la câteva zile de data prețului, altfel `None` („—”). |
| `QA-3.35` | `app/services/thesis_desk.py:79`; `app/web/thesis_views.py:57-61` | **Jurnalul rămâne inaccesibil din interfață** după scoaterea din watchlist (sau ștergerea tezei): nicio pagină nu mai leagă la `/watchlist/{s}`, deși mesajele spun că jurnalul rămâne. | Adaugă simbolurile cu note în desk sau afișează bara pe `/analiza`. |
| `QA-3.36` | `app/services/alert_detectors.py:237-249` | **Detectorul de revizii ignoră `tables_at`.** Tabele repetate de `keep_last_tables` trec drept noi: alertă pe date de 21 de zile și a doua alertă cu aceleași tabele peste granița de lună. `ARHITECTURA.md` §5 spune 14 zile. | Folosește `verified_overlay._tables_day` pentru vârstă și pentru luna din cheie. |
| `QA-3.37` | `app/services/verified_overlay.py:44-55` | **Schimbarea anului fiscal nu e observată când EPS a crescut sub 2%.** Rândul `FY27` primește cifrele `FY28`; regula „FY27 < −5%” dă „−9,1%”. | Decide anul după data de încheiere a exercițiului, nu după apropierea EPS. |

### `P3`

| ID | Fișier:linie | Constatare |
|---|---|---|
| `QA-3.38` | `tests/test_watch.py` | 2 mutanți supraviețuiesc: un an fiscal absent răspuns de cel curent (`_period_key`); `matched_period` la `eps_consensus_1y` mutat pe anul curent (`_period_read`). Codul e corect. |
| `QA-3.39` | `watch.py:196-215` | „FY 27”, „FY'27”, „fy27”, „FY2027” într-un predicat nu se evaluează niciodată (`unknown`). Preexistent. |
| `QA-3.40` | `alert_detectors.py:178` | Un prag din text care numește un trimestru, fără predicat, e anunțat din nou la fiecare raport nou. |
| `QA-3.41` | `verified_overlay.py:85-131` | Consensul EPS nu e reîmprospătat, deci regulile `eps_consensus_0y/1y` pot da alertă doar 14 zile după o analiză. |
| `QA-3.42` | `finance_provider.py:342` | O dată de raportare mutată lasă rândul vechi, care poate da „raportare așteptată” pe data greșită. |
| `QA-3.43` | `alerts.py:59` | Un JSON salvat cu formă greșită (`valuation_and_price` listă) oprește toată rularea. Aplicația nu scrie asemenea forme. |
| `QA-3.44` | `templates/base.html:46` | Schimbarea limbii pe o pagină venită dintr-un `POST` refuzat duce la `405`. |
| `QA-3.45` | `web/routes/alerts.py:29-30` | Un filtru de simbol nevalid (`$ZZZZ`) e ignorat și se văd toate alertele. |
| `QA-3.46` | diverse | `thesis_desk.py:3` promite o interogare pe tip de date (40 pentru 30 de companii fără raport); ținta „1_5” e acceptată ca 15; o regulă salvată cu metrică necunoscută se șterge la următoarea salvare; `CERINTE.md:199` spune 1024 de teste (sunt 1068). |

### Observații (nenumărate în verdict)

- **Antet `Host` străin pe `GET`:** `/watchlist/{s}` răspunde `200`; un atac DNS rebinding ar putea citi tezele și jurnalul (atacul nu l-am încercat). Preexistent pe toate paginile; jurnalul îi ridică miza. De arbitrat (`TrustedHostMiddleware`).
- **Split de acțiuni:** țintele de preț și regulile `price_usd` nu se ajustează (după 10:1, ținta de intrare se declanșează). Jurnalul spune în pagină că splitul nu e ajustat.
- **Acceptate sau documentate:** fiecare cumpărare nouă de insider se anunță (decizia Arhitectului, `ARCHITECT_PLAN.md` §3.4 pct. 2); hype o dată pe zi; cifre trimestriale valabile 100 de zile; `QA-3.25`.
- `/analiza/NVDA` are scroll orizontal la 375 px (310 px), preexistent, în backlog. Simboluri nevalide acceptate de vechiul `POST /watchlist` au în desk un link care dă `404`.

### Reproducere (`QA-3.31` – `QA-3.33`, `QA-3.36`, `QA-3.37`)

Din rădăcina proiectului, cu `PYTHONPATH=.`; funcții pure, fără bază și fără rețea.

```python
import json
from datetime import date, timedelta

from app.db.models import FundamentalsSnapshot
from app.services import alert_detectors as det
from app.services.alert_types import SymbolContext
from app.services.analysis import watch
from app.services.verified_overlay import overlay

T = date(2026, 12, 30)


def check(indicator, threshold, verified, predicate=None):
    [r] = watch.check_watch([{"indicator": indicator, "threshold": threshold, "predicate": predicate}], verified)
    return r["status"], r["value"], r.get("matched_period")


history = {"quarterly_history": [{"quarter": "Q4 FY26", "eps_actual_usd": 4.1, "revenue_usd": 1e9}]}
for period in ("Q1 FY27", "FY27", "FY27 Q1", "1Q FY27"):
    rule = {"metric_key": "eps_actual_quarter", "operator": ">", "value": 4.0, "period": period}
    print("3.31", repr(period), check("EPS", "x", history, rule))

debt = {"profitability_and_health": {"cash_usd": 1_000_000_000, "total_debt_usd": 3_265_954_304}}
print("3.32", check("Net Debt", "Decrease from $2.3 billion", debt))

eps = {"eps_estimate_revisions": {"FY27": {"current": 4.0, "days_ago_30": 4.004}}}
print("3.33a", check("EPS FY27 revisions", ">5 downward revisions vs <3 upward", eps))
print("3.33b", check("EPS FY27 revisions", "downward revisions of more than 10%", eps))

tables = {"revisions": {"trend": {p: {"current": 1.2, "30daysAgo": 1.0} for p in ("0y", "+1y")}}}
snap = FundamentalsSnapshot(symbol="A", as_of_date=date(2027, 1, 8),
                            notes_json=json.dumps({**tables, "tables_at": "2027-01-01"}))
found = det.revision_events(SymbolContext(symbol="A", today=date(2027, 1, 22), snapshot=snap))
print("3.36 tables read 21 days before:", [d.event_key for d in found])

analysis = {"eps_estimate_revisions": {"FY27": {"current": 11.0, "days_ago_30": 11.0}},
            "consensus_estimates": {"eps_usd": {"FY27": {"mean": 11.0, "year_ago": 10.0}}}}
for year_ago in (10.15, 10.5):  # FY27 is over, 0y is now FY28
    snap = FundamentalsSnapshot(symbol="A", as_of_date=T, notes_json=json.dumps(
        {"revisions": {"trend": {"0y": {"current": 10.0, "30daysAgo": 11.0}}},
         "estimates": {"0y": {"yearAgoEps": year_ago}}}))
    row = overlay(analysis, snap, None, T - timedelta(days=40))["eps_estimate_revisions"]["FY27"]
    print("3.37 year_ago 10.00 ->", year_ago, "| FY27 row now", row["current"])
```

Rezultat pe `dc299b4`:

```text
3.31 'Q1 FY27' ('pending', None, 'Q1 FY27')
3.31 'FY27' ('met', 4.1, 'FY27')
3.31 'FY27 Q1' ('met', 4.1, 'FY27 Q1')
3.31 '1Q FY27' ('met', 4.1, '1Q FY27')
3.32 ('met', 2265954304, None)
3.33a ('met', 4.0, 'FY27')
3.33b ('met', -0.1, 'FY27')
3.36 tables read 21 days before: ['rev30d:A:up:2027-01']
3.37 year_ago 10.00 -> 10.15 | FY27 row now 10.0
3.37 year_ago 10.00 -> 10.5 | FY27 row now 11.0
```

### Reproducere (`QA-3.30`, `QA-3.34`)

Din rădăcina proiectului, cu `PYTHONPATH=.`. Scriptul își face singur o bază temporară (nu atinge `data/`) și nu cere nimic din rețea.

```python
import asyncio
import json
import os
import shutil
import tempfile
from datetime import date, timedelta

# never the real database: a throwaway file, set before the app is imported
FOLDER = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = "sqlite:///" + FOLDER.replace("\\", "/") + "/qa.db"
os.environ["SCHEDULER_ENABLED"] = "0"

import httpx

from app.db.models import DailyPrice, FundamentalsSnapshot, InvestmentThesis, Ticker
from app.db.session import SessionLocal, engine, init_db
from app.main import app
from app.services import thesis
from app.web.routes import watchlist as routes

init_db()
routes._warm_ticker = lambda bind, symbol: None  # no request to Yahoo
today = date.today()


async def together(path, forms):
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
        return sorted(r.status_code for r in await asyncio.gather(*(http.post(path, data=f) for f in forms)))


with SessionLocal() as db:
    db.add_all([Ticker(symbol="MU", is_valid=True), Ticker(symbol="SPY", is_valid=True)])
    db.flush()
    db.add(DailyPrice(symbol="SPY", date=today - timedelta(days=30), close=500.0))
    db.add(FundamentalsSnapshot(symbol="MU", as_of_date=today, current_price=100.0))
    db.commit()
    thesis.save_thesis(db, "MU", status="watching")
    db.commit()

rules = [{"metric_key": "price_usd", "operator": op, "value": v} for op, v in (("<", "1"), (">", "2"))]
codes = asyncio.run(together("/watchlist/MU/rules", rules))
with SessionLocal() as db:
    print("3.30 two rules at once:", codes, "kept", len(json.loads(db.get(InvestmentThesis, "MU").custom_rules_json)))
print("3.30 first save twice at once:", asyncio.run(together("/watchlist/NEW/thesis", [{"status": "watching"}] * 2)))

asyncio.run(together("/watchlist/MU/journal", [{"body": "buy", "entry_type": "note"}]))
with SessionLocal() as db:
    db.add(DailyPrice(symbol="SPY", date=today, close=550.0))  # the price job runs later; SPY was 550 all day
    db.commit()
    e = thesis.journal_entries(db, "MU")[0]
    print(f"3.34 price {e['price_at_entry']} of today, SPY stored {e['spy_price_at_entry']}: excess {e['excess_pct']:+.1f}% (true 0.0%)")
engine.dispose()
shutil.rmtree(FOLDER, ignore_errors=True)
```

Rezultat pe `dc299b4` (plus jurnalul erorii pentru cererea cu `500`):

```text
3.30 two rules at once: [303, 303] kept 1
3.30 first save twice at once: [303, 500]
3.34 price 100.0 of today, SPY stored 500.0: excess -10.0% (true 0.0%)
```

---

## 5. „Consecințe de știut” și `DEV_REPORT.md` §6

| Subiect | Judecată |
|---|---|
| Consecința 1: trimestru scris altfel → `unknown` | Adevărat pentru estimări (formele separate); **fals pentru metricile trimestriale** (`QA-3.31`). |
| Consecința 2: `FY29` fără `matched_period`; textul liber arată anul citit | Acceptată. |
| Consecința 3: `QA-3.25` neschimbat | Confirmat. |
| §6.2: în baza reală 0 predicate EPS | Confirmat (3 predicate, niciunul pe EPS). |
| §6.4: „FY27Q3”, „third quarter FY27” citesc anul | Confirmat și preexistent (la fel la `527efff`; și „FQ3 FY27”). Familia `QA-3.28`; se poate repara odată cu `QA-3.31`. |
| §6.5: revizie independentă fără regresii | Matricea mea confirmă. |

---

## 6. Ce nu am putut verifica

- **Independența** (vezi avertismentul de la început).
- Date SEC / Yahoo vii: nicio cerere în rețea. Scheduler-ul nu a rulat viu.
- Fișierele de test atinse nu le-am citit integral în această tură; le-am verificat prin rulare și mutanți. CSS-ul și cataloagele RO nu le-am citit rând cu rând.
- Raportate de agenți și **nereproduse de mine** (toate preexistente, în afara ciclului): `form4.py` supraestimează procentul vândut când un formular acoperă mai multe zile; „fără cumpărări” când un formular listat nu e încă descărcat; două `POST /watchlist` simultane pe un simbol nou dau `500`.
- Fără analiză statică: `ruff` nu e instalat.
- Sincronizarea cu GitHub este cea din referința locală de urmărire.

---

## 7. Concluzie pentru Arhitect

Sub-ciclul 3.3 își îndeplinește criteriile. Pe tot Ciclul 3 rămân un `P1` (`QA-3.30`) și șapte `P2`. Recomandare pentru un Sub-ciclu 3.4 pe același branch, în ordinea efectului: `QA-3.30`, `QA-3.32` (alertă falsă vizibilă pe datele reale), `QA-3.31` + `QA-3.33` (același cititor de praguri), apoi `QA-3.34` – `QA-3.37` la arbitraj. **Merge-ul cere și auditul `Gemini 4 Neon` într-o sesiune nouă, sau renunțarea explicită a utilizatorului la el.**

---

## Istoric Cicluri Închise

- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** Auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, închis la `0271942`.
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** Închis prin review direct Arhitect la `9957e3f` (Varianta B confirmată de utilizator; `891 passed, 0 warnings`).

## Istoric Iterații Ciclu 3

- **Iterația 1 (`d968464`, `Claude Sonnet 5.6`):** `FAIL_NEEDS_FIX` — `QA-3.1` (P1), `QA-3.2`–`QA-3.4` (P2), `QA-3.5`–`QA-3.14` (P3). Raportul integral, cu blocul de reproducere `S0`–`S5` la care trimite `ARCHITECT_PLAN.md`: `git show 6220c9c:docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.1 (`acb313a`, `Claude Sonnet 5.6`, neindependent):** `FAIL_NEEDS_FIX` — `QA-3.15` (P1), `QA-3.16`–`QA-3.18` și `QA-3.23` (P2), `QA-3.19`–`QA-3.22` și `QA-3.24` (P3). Raportul integral, cu blocul de reproducere `3.15`–`3.18`: `git show e221257:docs/workflow/QA_REPORT.md`.
- **Sub-ciclul 3.2 (`fd1de4c`, `Claude Sonnet 5.6`, neindependent):** `PASS_WITH_MINOR_NOTES` — `QA-3.25`, `QA-3.26` (P2), `QA-3.27`–`QA-3.29` (P3). Raportul integral, cu blocul de reproducere `3.25`–`3.26`: `git show 527efff:docs/workflow/QA_REPORT.md`.
