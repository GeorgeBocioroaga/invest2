# Raport de Audit și Verificare QA (`Invest2`)

> **Instrucțiuni pentru QA:** Citește `docs/workflow/WORKFLOW_PROTOCOL.md`, `docs/workflow/ARCHITECT_PLAN.md` (ciclul activ) și `docs/workflow/DEV_REPORT.md`. Inspectează direct codul real și `git diff` — nu presupune că raportul DEV este complet sau exact. **Nu modifica niciun fișier din `app/`, `tests/` sau `alembic/`**; scrie constatările exclusiv în acest fișier.

---

## Starea Curentă

- **Ciclu / Sub-ciclu Auditare:** `Ciclu 3 (WP-09 — Investment Thesis Desk, Decision Journal & Automated Alerts)`
- **Status:** `QA_COMPLETED`
- **Verdict Propus:** `FAIL_NEEDS_FIX` (un defect P1: `QA-3.1`)
- **Model QA:** `Claude Sonnet 5.6 (claude-sonnet-5-6)`
- **Base Git SHA verificat:** `8ff13e7`
- **HEAD SHA auditat:** `d968464` (implementarea în `98de3e5`; `45b2bc4` și `d968464` ating doar `DEV_REPORT.md`)
- **Data auditului:** `2026-12-29`

---

## 1. Verificarea Criteriilor de Acceptare (`AC`)

| Criteriu | Verdict (`PASS` / `FAIL`) | Dovada verificării independente (fișier:linie / test / comandă rulată) |
|---|---|---|
| **`AC-3.1` (Polish Ciclul 2: ponderi legacy `settings_kv`, reset v2, `.env.example`)** | `PASS` (test slab: `QA-3.3`) | Script propriu pe 4 stări. Bază goală: future .30 / revisions .25 / quality .20 / momentum .25, restul 0. Profil vechi real (`0 / 0 / .5 / .5`): factorii noi rămân 0. După reset: toate 7 cheile, 30/25/20/25. Salvare v2 completă: respectată. `POST /settings/weights/reset` cu Origin străin → 403, `GET` → 405. `.env.example` la zi. |
| **`AC-3.2` (Schema `0014`, `thesis_models.py` & `< 400` linii în tot `app/`)** | `PASS` | `0006` → `0014` din CLI cu backup în folder temporar; a doua rulare nu schimbă nimic; downgrade la `0013` scoate doar cele 3 tabele; din nou `head`. Bază creată de `init_db()` → `db-upgrade`: datele rămân. Coloane, FK, indexuri și unicitate identice între migrare și modele. Copia bazei reale: `0013` → `0014`, 0 încălcări FK. Niciun fișier din `app/` cu ≥ 400 de linii (maxim 399). |
| **`AC-3.3` (Thesis CRUD, reguli custom `watch` & Jurnal P&L + Excess vs SPY)** | `PASS` (note `QA-3.6` – `QA-3.9`) | Toate formularele greșite (stare, convingere 0/6/2.5, NaN, inf, „1,5”, negative, 20.001 caractere, reguli invalide) → 400 și 0 rânduri scrise; simbol invalid → 404. Calcul manual: randament 10,0%, SPY 1,0%, exces 9,0%, identic cu aplicația. Fără preț → fără randament; fără SPY → fără exces; SPY luat la data prețului acțiunii; companie `exited` încă măsurată și reîmprospătată. |
| **`AC-3.4` (Alert Engine: cei 6 detectori zero-LLM & idempotență `event_key`)** | **`FAIL`** (`QA-3.1`, `QA-3.2`) | Limitele fiecărui detector sunt corecte, formatele `event_key` respectă planul, 0 apeluri LLM, iar două rulări pe aceleași date dau 0 duplicate. **Dar** pragurile și regulile proprii dau alerte „mare” din cifre vechi, prezentate ca actuale (`QA-3.1`). |
| **`AC-3.5` (UI `/alerts`, `/watchlist`, badge `G L`, `/analiza`, i18n RO, 0 DB writes pe GET)** | `PASS` (note `QA-3.5`, `QA-3.10`, `QA-3.13`, `QA-3.14`) | `GET` pe `/alerts`, `/watchlist`, `/watchlist/{s}`, `/analiza/{s}`, `/api/status/summary`, EN și RO: 0 `INSERT/UPDATE/DELETE`, 0 încercări de rețea, maxim 62 ms (105 ms cu 150 de companii). `POST /watchlist` și `/watchlist/toggle`: 11 pași identici cu `8ff13e7`. Browser pe copie: `G L`, badge, „Mark as read” / „Dismiss” prin HTMX, 375 px fără scroll orizontal pe 4 pagini, 0 erori în consolă. `test_i18n_coverage.py` trece în suită. |
| **`AC-3.6` (Invarianți Globali: 0 warnings, 0 rețea, `data/app.db` intactă, Git curat)** | `PASS` | `968 passed`, 0 warnings; cu o gardă de socket/DNS/libcurl: doar loopback (portul mort 9) și IP-uri literale din testele SSRF. `ticker-precision` 99,9%, `quality` neschimbat. SHA-256 pe `data/app.db*` identic înainte și după. |

---

## 2. Verificări Adversariale & Comenzi Rulate Independent de QA

```text
git status -sb                      cycle-3-thesis-alerts...origin/cycle-3-thesis-alerts (+ docs/OPUS_5_5_IMPLEMENTATION_PLAN.md, neurmărit)
git rev-parse --short HEAD          d968464
git diff --stat 98de3e5..d968464    doar docs/workflow/DEV_REPORT.md
git diff --stat 8ff13e7..d968464    46 fișiere, +3451 / -121

python -m pytest -q                 968 passed, 0 warnings
python -m app.cli ticker-precision  99,9% (țintă 90%), tickere reale păstrate 100%
python -m app.cli quality           pe copie: 6 din 10 măsurate, 5 trec, roșu total 3,6% (AVGO) — identic cu DEV
python -m app.cli db-upgrade --no-backup   pe copie: 0013_multifactor_v2 -> 0014_thesis_and_alerts, 0 FK
Fișiere app/*.py >= 400 linii       niciunul

SHA-256 data/app.db*, identic înainte și după:
  app.db      FCB34D43EA715337D7286C9AA0FD3F5F7B954F5E40BCFDA1DE3AEF287260F5FB
  app.db-shm  3417CA4B23947B88F08660ADDAE9BC76D65531DD32CE3307D3384D6454B979D9
  app.db-wal  36C14DFC58071F842A446D8CD0D06CB07AAF585E8EDDB661FC8EB0A17D6A29BA

Date reale (copie): toate cele 28 de analize se încarcă prin load_payload.
run_alerts(cached_only=True): 11 companii urmărite; la 2026-11-27: 19 alerte, a doua rulare 0;
la 2026-12-29: 5 alerte, a doua rulare 0; failed_checks = 0; nicio încercare de rețea.

Limite de detector (toate corecte):
  depuneri 14/15 zile, severități pe formular și puncte 8-K; grup 3 cumpărători în 30/31 zile, 2 cumpărători, o persoană de 3x;
  conducere 100.000 / 99.999,99 $; vânzări 5.000.000 (nu) / 5.000.001 (da), 90/91 zile, plan sau plan necunoscut excluse;
  deținere 20,0 (nu) / 20,1 (da); raportare T-6/T-5/T0/T+1, publicată 0/-7/-8, surpriză cu estimare negativă și zero;
  preț = țintă (da), la 1 cent (nu), teză închisă (nu); revizii ±5,00 (da) / ±4,99 (nu); hype și preț 14/15 zile.

Idempotență: rulările 2 și 3 -> 0; după ascunderea tuturor -> 0; lună nouă -> se repetă regulile, ținta, revizia, hype (conform
planului); preț care iese și revine la țintă în aceeași lună -> nimic nou; vânzare mică în plus -> nimic nou.
Cazul care dă duplicat: QA-3.2.

Securitate: XSS în teză, jurnal, notă, indicator de regulă, titlu și detalii de alertă -> niciun marcaj brut (EN și RO);
url javascript:, data:, http: -> fără link; 11 rute POST -> 403 cu Origin străin și cu Sec-Fetch-Site: cross-site
(doar Referer străin trece, ca înainte: middleware-ul neschimbat verifică numai Origin și Sec-Fetch-Site);
notă ștearsă prin alt simbol -> 404; id de alertă inexistent -> 404 (id uriaș: QA-3.6).

Straturi: app/services, app/db, app/core nu importă din app/web sau app/tasks. Motorul de alerte nu importă niciun client LLM.

Mutații (monkeypatch în memorie, cele 4 fișiere de test ale ciclului; 2 mutanți și pe toată suita): 34 valide, 27 prinse,
7 supraviețuiesc (QA-3.3, QA-3.4). Cu 6 dintre cele 7 aplicate simultan, suita întreagă dă 968 passed; al 7-lea
(semnul EPS), aplicat separat, dă tot 968 passed.
```

### Cele 6 decizii DEV din afara planului

| Decizie | Judecată |
|---|---|
| 1. Cifrele vechi nu dau alerte (14 / 100 de zile) | **Justificată, dar implementată incomplet** — vezi `QA-3.1`. |
| 2. Joburile zilnice acoperă toate companiile urmărite | **Justificată.** Fără ea, o companie doar analizată n-ar primi alerte de raportare sau revizii. Setul de candidați ai clasamentului e neschimbat. Numărul de cereri crește liniar cu companiile urmărite (azi: 11 urmărite, 7 în plus la fundamentale), iar insiderii au buget de 900 s. |
| 3. Cheile vânzărilor | **Justificată** (planul nu dă format), dar cheia totalului re-alertează — `QA-3.2`. |
| 4. Ancora `watch_rule` | **Justificată**, în limitele planului. |
| 5. Module în plus | **Justificată** de limita de linii; straturile sunt respectate. |
| 6. Semnul schimbării unui EPS negativ în `watch.py` | **Corecție reală** (verificat: pierdere −2 → −1 = +50%; −1 → −2 = −100%), dar fără test — `QA-3.4`. |

---

## 3. Defecte și Probleme Identificate (ordonate `P0` → `P3`)

Niciun defect P0 identificat.

| ID | Severitate | Locație (`fișier:linie`) | Descrierea problemei | Reproducere / Caz care pică | Direcție de remediere |
|---|---|---|---|---|---|
| `QA-3.1` | **P1** | `app/services/alert_types.py:54-63`; `app/services/verified_overlay.py:46-55, 64-74` | **Alerte „mare” din cifre vechi.** `is_current()` consideră proaspătă orice metrică din `SNAPSHOT_METRICS` dacă *există* un snapshot recent, chiar dacă overlay-ul nu a scris metrica respectivă. Separat, overlay-ul scrie prețul fără dată din `tickers` când analiza nu are preț. | S1–S5 de mai jos. | Overlay-ul să întoarcă ce metrici a reîmprospătat efectiv (și din ce dată); `is_current()` să folosească data snapshotului numai pentru acelea. Prețul fără dată să nu fie evaluat. Teste pentru S1–S5 și corectarea `tests/test_alerts.py:185`. |
| `QA-3.2` | **P2** | `app/services/alert_detectors.py:115-120` | Alerta pentru **totalul** vânzărilor e cheiată pe data celei mai mari vânzări din fereastra de 90 de zile. Când aceasta iese din fereastră, cheia se schimbă și apare o alertă nouă, fără nicio depunere nouă. | Vânzări de 4,0 mil. $ (acum 80 de zile), 3,0 și 2,5 mil. $ → 1 alertă. După 11 zile, aceleași depuneri → `insider:sales:MU:2026-12-31`, a doua alertă. | Alertă nouă pentru total numai dacă există o vânzare mai nouă decât cea deja anunțată (comparat cu alertele `insider:sales:{symbol}:*` existente). |
| `QA-3.3` | **P2** | `tests/test_thesis.py:352-358` | Testul de ponderi vechi din `AC-3.1` **nu creează un profil vechi**: `save_scoring_weights` scrie toate cele 7 chei, deci protecția din `runtime_settings.py:117-120` nu e executată. `DEV_REPORT.md` §4 îl prezintă ca acoperire. | Înlocuit `return 0.0 if saved_before_v2 else value` cu `return value` → suita întreagă: **968 passed**. | În test, scrie doar cele 4 chei v1 cu `kv.set_raw`. Comportamentul din producție e corect. |
| `QA-3.4` | **P2** | `tests/test_alerts.py:101-134`; `app/services/analysis/watch.py:108-110` | Cazuri-limită fără test (comportamentul actual e corect, verificat separat). | Mutanți care rămân verzi: prag conducere 99.000 $; total vânzări 4,9 mil. $; deținere 19%; vânzări cu plan necunoscut numărate; formula veche de semn EPS; preț fără dată scris peste analiză (ține de `QA-3.1`). | Câte o aserțiune imediat sub prag; un caz cu `planned=None`; un test pentru EPS negativ. |
| `QA-3.5` | P3 | `app/web/thesis_views.py:65-75` | Pagina tezei arată „met now” / „îndeplinită acum” și pentru cifre prea vechi ca să dea alertă. | Marjă din analiză de acum 200 de zile: pagina spune `met · 60.0%`, motorul creează 0 alerte. | Aceeași verificare de vechime ca la alerte sau afișarea datei cifrei. De rezolvat împreună cu `QA-3.1`. |
| `QA-3.6` | P3 | `app/web/routes/alerts.py:63-74`; `app/web/routes/watchlist.py:162-168` | HTTP 500 pe un ID foarte mare (`OverflowError` netratat). Doar cu un URL construit manual; fără efect asupra datelor. | `POST /alerts/10^30/read`, `…/dismiss`, `/watchlist/MU/journal/10^30/delete` → 500. | `Path(..., ge=1, le=2**63-1)`. |
| `QA-3.7` | P3 | `app/services/thesis.py:128-133, 145-152` | Cifre de jurnal care pot induce în eroare. (a) Un preț scris de mână (cumpărare veche) e comparat cu SPY de azi. (b) Un preț vechi al unei companii nereîmprospătate e salvat fără avertisment. (c) Dacă seria SPY rămâne în urma prețului acțiunii, excesul devine egal cu randamentul. | (a) preț scris 50, închidere 100 → randament 100%, SPY 0%, exces 100%. | (a) fără SPY când prețul e scris de mână, sau cerută data; (b, c) afișată data prețului folosit. (a) respectă textul planului. |
| `QA-3.8` | P3 | `app/services/thesis.py:57-61` | Limita de 20.000 numără `\r\n` ca 2 caractere, iar `maxlength` din browser ca 1. | 6.800 de linii „a”: 13.600 caractere scrise, 20.400 trimise → 400. | Normalizează `\r\n` → `\n` înainte de măsurare. |
| `QA-3.9` | P3 | `app/services/thesis_rules.py:53-62` | O perioadă scrisă la o metrică TTM e ignorată fără mesaj. | `gross_margin_ttm_pct` cu `FY27` → salvată fără perioadă. | Mesaj de eroare sau câmp dezactivat pentru aceste metrici. |
| `QA-3.10` | P3 (preexistent) | `app/locales/ro/dashboard.json:23, 55, 57`; `watchlist.html:19, 31`; `thesis.html:10, 133, 134` | În RO, paginile noi arată „Pret” (fără diacritică), „Notes” și „Update”. Valorile din catalog nu au fost schimbate în acest ciclu. | `/watchlist` și `/watchlist/MU` cu `lang=ro`. | „Preț”, „Note”, „Actualizează”. |
| `QA-3.11` | P3 | `docs/ARHITECTURA.md:153-154` | Tabelul de straturi e stricat: rândul „domeniu A” a pierdut coloana a treia, iar rândul nou are 4 coloane. | Randare Markdown. | Mută „clienți, db, core” înapoi pe rândul „domeniu A”. |
| `QA-3.12` | P3 | `docs/workflow/DEV_REPORT.md:117` | „153 de companii” pe copia bazei reale; am obținut 11, ca și `DEV_REPORT.md:282`. | `run_alerts(cached_only=True)` pe copie. | Corectează cifra. |
| `QA-3.13` | P3 | `app/web/templates/alerts.html:29`; `app/web/routes/admin.py:138-150` | Fără JavaScript, „Check now” trimite utilizatorul pe `/admin/status`, nu înapoi pe `/alerts` (din cod; butonul nu a fost apăsat). | Formular simplu cu `Accept: text/html`. | Redirect înapoi la pagina de origine. |
| `QA-3.14` | P3 | `app/web/templates/alerts.html:32-37` | După „Mark as read” / „Dismiss” (HTMX), rândul de sumar nu se actualizează; badge-ul din meniu da. | 5 alerte: una citită, una ascunsă → 4 rânduri, 4 necitite, dar textul rămâne „5 of 5 alerts shown, 5 unread in all”. | Actualizează rândul la evenimentul `alerts-changed` sau printr-un swap out-of-band. |

### `QA-3.1` — reproducere

```python
# din rădăcina proiectului; fără bază de date și fără rețea
import json
from datetime import date, timedelta
from app.db.models import FundamentalsSnapshot, InvestmentThesis
from app.services import alert_detectors as det
from app.services.alert_types import SymbolContext
from app.services.latest_data import PricePoint
from app.services.verified_overlay import overlay

today = date.today()
old = today - timedelta(days=200)

def alert(verified, metric, op, value, *, snapshot=None, price=None, analysed_on=old):
    thesis = InvestmentThesis(symbol="MU", status="holding", custom_rules_json=json.dumps(
        [{"metric_key": metric, "operator": op, "value": value}]))
    ctx = SymbolContext(symbol="MU", today=today, thesis=thesis, snapshot=snapshot, price=price,
                        analysed_on=analysed_on, verified=overlay(verified, snapshot, price, analysed_on))
    return [(d.severity, d.params.get("value")) for d in det.watch_rules(ctx)]

margin = {"profitability_and_health": {"gross_margin_ttm_pct": 60.0}}
empty = FundamentalsSnapshot(symbol="MU", as_of_date=today)          # snapshot de azi, fără marjă
print(alert(margin, "gross_margin_ttm_pct", "<", 65))                  # S0: []
print(alert(margin, "gross_margin_ttm_pct", "<", 65, snapshot=empty))  # S1: [('high', '60.0%')]

adr = FundamentalsSnapshot(symbol="TSM", as_of_date=today, notes_json=json.dumps(
    {"extra": {"currency": "USD", "financial_currency": "TWD"},
     "revisions": {"trend": {"0y": {"current": 11.0, "30daysAgo": 11.0}}}}))
rows = {"eps_estimate_revisions": {"FY26": {"current": 10.0, "days_ago_30": 11.0}}}
print(alert(rows, "eps_rev_30d_pct", "<", -5, snapshot=adr))           # S3: [('high', '-9.1%')]

print(alert({}, "price_usd", "<", 60, price=PricePoint(55.0, None), analysed_on=today))  # S5: [('high', '$55.00')]
```

| Caz | Situație | Rezultat | Așteptat |
|---|---|---|---|
| S0 | Marjă de acum 200 de zile, fără date mai noi (control) | 0 alerte | 0 alerte |
| S1 | La fel, plus un snapshot de azi **fără** marjă brută | „now 60.0%” | 0 alerte |
| S2 | Anul fiscal s-a schimbat (`year_ago` 8 → 10): overlay-ul păstrează corect rândurile vechi, dar ele trec drept actuale | „now -9.1%” | 0 alerte |
| S3 | ADR cu altă monedă în rapoarte (USD / TWD): reviziile rămân pentru totdeauna cele din analiză | „now -9.1%”, repetat lunar prin cheia cu luna (`alert_detectors.py:176`) | 0 alerte |
| S4 | Snapshot fără tabelul de trend EPS (cerere Yahoo eșuată) | „now -9.1%” | 0 alerte |
| S5 | Preț fără dată în `tickers`, analiză de azi fără preț | „price_usd < $60.00 (now $55.00)” | 0 alerte (decizia DEV 1) |

Afectează și pragurile din raport, nu doar regulile proprii (ambele trec prin `alert_detectors.py:157`). Contrazice decizia DEV 1, docstring-ul `verified_overlay.py` și `docs/ARHITECTURA.md` („o estimare mai veche de 14 zile nu dă alerte”). `tests/test_alerts.py:185` cere explicit comportamentul din S1 (snapshot gol → marja veche contează), deci testul trebuie schimbat odată cu codul.

### Observații pentru Arhitect (nu sunt defecte)

- Cheile `insider:cluster` și `insider:exec` urmează planul, deci fiecare cumpărare nouă dă o alertă nouă (un al patrulea director cu 500 $; CEO-ul cu încă 1.000 $). Se poate aplica aceeași regulă „o tranzacție mică ulterioară nu e un eveniment nou” ca la vânzări.
- Pe baza reală rămâne activ profilul vechi salvat (`future .5 / momentum .5`, factorii noi 0) până când utilizatorul apasă resetarea pe `/settings`.
- `.env` de pe această mașină are încă ponderile vechi (`trend .20 / sentiment .10 / fundamental .70`); pe o bază fără ponderi salvate, suma ar fi 1,7. `.env.example` e corect.

### Ce nu am putut verifica

- **Cât de des apare `QA-3.1` pe date reale:** snapshoturile existente sunt dinaintea câmpurilor `revisions` / `extra` din Ciclul 2.
- **Cereri reale la SEC:** interzise în audit; rularea cu rețea raportată de DEV (11 companii, 4 depuneri) nu e confirmată.
- **Scheduler-ul în timp real** (intervalul de 60 de minute): verificată doar înregistrarea și ordinea jobului, prin teste.
- **Browser cu JavaScript dezactivat:** verificat doar prin formulare HTTP simple. „Check now” nu a fost apăsat în browser.
- **Procentul de acoperire** a testelor nu a fost măsurat.

---

## 4. Concluzie pentru Arhitect

Ciclul 3 **nu poate fi închis** încă: `AC-3.4` pică din cauza `QA-3.1` (P1), alerte „mare” calculate din cifre vechi și prezentate ca actuale.
Pentru sub-ciclul `3.1`: `QA-3.1` cu testele S1–S5 (inclusiv `test_alerts.py:185`), de preferat împreună cu `QA-3.5`.
`QA-3.2` – `QA-3.4` sunt mici și merită preluate în aceeași rundă; restul P3 rămân la latitudinea Arhitectului.
`AC-3.1`, `3.2`, `3.3`, `3.5` și `3.6` trec; nu am găsit probleme de securitate, de migrare sau de compatibilitate.

---

## Istoric Cicluri Închise

- **Ciclu 1 (`WP-07B — Hardening Post-v6`):** Auditat `PASS_WITH_MINOR_NOTES` de `Gemini 4 Neon (High)`, închis la `0271942`.
- **Ciclu 2 (`WP-08 — Multi-Factor Quant Engine v2`):** Închis prin review direct Arhitect la `9957e3f` (Varianta B confirmată de utilizator; `891 passed, 0 warnings`).
