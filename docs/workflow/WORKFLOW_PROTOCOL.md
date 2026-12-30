# Protocol de Lucru Multi-Agent: ARHITECT ↔ DEV ↔ QA (`Invest2`)

> **Versiune protocol:** 1.0 (2026-12-23)  
> **Workspace:** `C:\Users\George\Python\invest2`  
> **Scop:** Fiecare rol (Arhitect, DEV, QA) știe dinainte exact ce are de citit, ce are voie să modifice, ce comenzi de verificare trebuie să ruleze și în ce fișier `.md` își predă munca.

---

## 1. Roluri, Modele și Separarea Responsabilităților

| Rol | Model & Nivel de Efort Recomandat | Ce citește la intrare | Ce are voie să modifice | Ce NU are voie să facă |
|---|---|---|---|---|
| **ARHITECT** | **Gemini 4 Carbon (`High`)** | Codul sursă, `ARCHITECT_PLAN.md`, `DEV_REPORT.md`, `QA_REPORT.md` | `docs/workflow/*`, `docs/ARHITECTURA.md`, `docs/CERINTE.md` + **merge pe `main` & `git push origin main` după Gate `PASS`** | Nu scrie cod de producție peste DEV în timpul unui ciclu activ; nu face merge pe `main` dacă QA a dat `FAIL`. |
| **DEV** | **Claude Opus 5.6 (`High`, sau `Max` pe calcule quant / concurență)** | `WORKFLOW_PROTOCOL.md`, `ARCHITECT_PLAN.md` (ciclul activ), și `QA_REPORT.md` (doar la sub-cicluri de fix `N.x`) | `app/**`, `tests/**`, `alembic/**`, `scripts/**`, `.dockerignore`, `pyproject.toml`, `docs/workflow/DEV_REPORT.md` + **commit pe branch-ul ciclului (`cycle-N-...`) & push branch** | **NU** face commit/push direct pe `main`. **NU** modifică `ARCHITECT_PLAN.md` sau `QA_REPORT.md`. **NU** șterge sau modifică `data/app.db` în teste. |
| **QA** | **Gemini 4 Neon (`High` / `Extra`)** *(recomandat pentru verificare cross-lab)* sau **Claude Sonnet 5.6 (`High`)** | `WORKFLOW_PROTOCOL.md`, `ARCHITECT_PLAN.md` (ciclul activ), `DEV_REPORT.md`, plus `git diff` și codul real din `app/` & `tests/` | **DOAR** `docs/workflow/QA_REPORT.md` | **NU** modifică `app/**`, `tests/**`, `alembic/**`, `ARCHITECT_PLAN.md` sau `DEV_REPORT.md`. Dacă vrea să testeze scenarii adversariale noi, le rulează prin `python -c "..."` sau scripturi temporare fără a lăsa fișiere murdare în repo, și pune codul de reproducere în `QA_REPORT.md`. |

---

## 2. Fișierele Oficiale de Handoff (`docs/workflow/`)

Toată comunicarea dintre roluri se face determinist prin aceste 4 fișiere din `docs/workflow/`:

1. **`docs/workflow/WORKFLOW_PROTOCOL.md`** *(acest fișier)* — Regulile permanente ale fluxului și invarianții proiectului.
2. **`docs/workflow/ARCHITECT_PLAN.md`** *(scris de ARHITECT)* — Evaluarea arhitecturală, roadmap-ul pe cicluri și **Specificația Ciclului Activ** (obiective, fișiere vizate, design tehnic, criterii de acceptare `AC-1..AC-k`).
3. **`docs/workflow/DEV_REPORT.md`** *(scris de DEV)* — Raportul de implementare pentru ciclul/sub-ciclul curent (SHA de bază, SHA curent / starea git, fișiere create/modificate, decizii tehnice, teste adăugate, output-ul exact al comenzilor de verificare).
4. **`docs/workflow/QA_REPORT.md`** *(scris de QA)* — Auditul independent pentru ciclul/sub-ciclul curent (verificare criteriu cu criteriu `PASS`/`FAIL`, teste adversariale rulate, lista defectelor găsite clasificate `P0`–`P3` cu `fișier:linie` și pași de reproducere, verdict propus).

---

## 3. Ciclul de Viață al unei Iterații (State Machine)

```
┌──────────────────────────────────────────────────────────────────────────┐
│ PASUL 1 — ARHITECT                                                       │
│ • Definește/actualizează Ciclul N (sau sub-ciclul de fix N.1) în         │
│   docs/workflow/ARCHITECT_PLAN.md.                                       │
│ • Generează promptul exact pentru DEV.                                   │
└───────────────────────────────────┬──────────────────────────────────────┘
                                    ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ PASUL 2 — DEV (Claude Opus 5.6)                                          │
│ • Citește WORKFLOW_PROTOCOL.md + ARCHITECT_PLAN.md (+ QA_REPORT.md la    │
│   sub-ciclu N.1).                                                        │
│ • Notează commit-ul de plecare (Base SHA).                               │
│ • Scrie testele (test-first pentru bug-uri) și implementează codul.      │
│ • Rulează bateria obligatorie de verificări offline (§4).                │
│ • Completează integral docs/workflow/DEV_REPORT.md (suprascrie secțiunea │
│   ciclului curent, păstrând un istoric scurt jos dacă există).           │
│ • Emite la final promptul exact, gata de lipit, pentru QA!               │
└───────────────────────────────────┬──────────────────────────────────────┘
                                    ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ PASUL 3 — QA (Gemini 4 Neon / Claude Sonnet 5.6)                         │
│ • Citește WORKFLOW_PROTOCOL.md + ARCHITECT_PLAN.md + DEV_REPORT.md.      │
│ • Inspectează diff-ul real (`git status`, `git diff <Base_SHA>`) și      │
│   citește integral fișierele atinse — NU crede DEV pe cuvânt!            │
│ • Rulează `pytest`, CLI checks și teste adversariale (edge cases,        │
│   concurență, securitate, i18n RO/EN, limite de linii, zero rețea).      │
│ • Scrie constatările și verdictul în docs/workflow/QA_REPORT.md.         │
│ • Emite la final promptul exact, gata de lipit, pentru ARHITECT!         │
└───────────────────────────────────┬──────────────────────────────────────┘
                                    ▼
┌──────────────────────────────────────────────────────────────────────────┐
│ PASUL 4 — ARHITECT (Arbitraj & Gate — emite ÎNTOTDEAUNA prompt pt. DEV!) │
│ • Citește DEV_REPORT.md + QA_REPORT.md și verifică în cod punctele       │
│   semnalate de QA.                                                       │
│ • CAZ A (Există P0 / P1 / P2 valide sau Gate neîndeplinit): deschide     │
│   Sub-ciclul N.x în ARCHITECT_PLAN.md și emite promptul pentru DEV.      │
│ • CAZ B (Verdict PASS curat + Gate îndeplinit): merge în `main` + push,  │
│   marchează Ciclul N ÎNCHIS ✅, activează Ciclul N+1 și emite promptul   │
│   pentru DEV pe Ciclul N+1. (Ștafeta este STRICT: ARHITECT→DEV→QA→ARH.)  │
└──────────────────────────────────────────────────────────────────────────┘
```

---

## 4. Invarianți Tehnici Nenegociabili (`Invest2`)

Atât **DEV** (la implementare), cât și **QA** (la audit) sunt obligați să verifice respectarea tuturor regulilor de mai jos:

1. **Zero apeluri de rețea în `pytest`:** Niciun test nu are voie să apeleze Yahoo Finance, SEC EDGAR, Reddit, Arctic Shift, ApeWisdom, Google Gemini, `ddgs` sau LM Studio (`localhost:1234`).
2. **Zero apeluri de rețea și zero scrieri DB pe rutele HTTP `GET` de pagină:** Rutele `GET` citesc exclusiv din SQLite (`web/queries.py` / snapshot-uri existente) și se încarcă în `< 1 s`.
3. **Stratificare arhitecturală strictă:**
   - `app/core` ← `app/db` ← clienți externi (`sec_client`, `gemini_client`, `local_llm`, `web_search`, `finance_provider`, etc.) ← domeniu (`app/services/*`, `app/services/analysis/*`) ← `app/tasks` & `app/web`.
   - Domeniul **nu** importă niciodată din `app/web`. Clienții externi **nu** importă din domeniu.
4. **Modularitate (`Q-10`):** Fiecare modul Python nou sau modificat trebuie să rămână **sub ~400 de linii** (ideal `< 350`).
5. **Engleză canonică + Traducere RO completă (`P6`, `UI-06`):**
   - Codul, cheile JSON din payload (`v3`), prompturile AI și textele din șabloane/rute sunt în **engleză**, trecute prin `_("...")`.
   - Orice string nou expus în UI trebuie adăugat cu traducere românească corectă în `app/locales/ro/*.json` (`test_i18n_coverage.py` trebuie să treacă!).
6. **Siguranța bazei de date SQLite (`data/app.db`):**
   - Nu se șterge și nu se suprascrie `data/app.db` în teste.
   - Orice modificare de schemă are **atât** migrare Alembic idempotentă cu `downgrade()` funcțional, **cât și** compatibilitate cu `init_db()` (`Base.metadata.create_all` + `add_missing_columns` + `add_missing_indexes`).
   - Orice operație de migrare pe baza reală `data/app.db` este precedată obligatoriu de backup (`python -m app.cli backup`).
7. **Retrocompatibilitate payload (`v1` / `v2` / `v3`):** Cele 27+ analize existente din `company_analyses` trebuie să se încarce fără erori prin `store.load_payload()` → `schema.upgrade_payload()`.
8. **Politica Git & GitHub (Branch per Ciclu → QA → Merge & Push pe `main`):**
   - **`main` conține doar cod verificat de QA și aprobat de Arhitect.**
   - La începutul Ciclului `N`, **DEV** lucrează pe branch-ul dedicat al ciclului (ex. `cycle-1-hardening`, pornit din `main`), face commit curat pe acel branch la finalul implementării (după ce a completat `DEV_REPORT.md` cu `Base SHA` și `HEAD SHA`) și face `git push -u origin <branch>` dacă `origin` este configurat. Nu face niciodată push direct pe `main` și nu comite `.env`, `data/` sau fișiere temporare.
   - **QA** inspectează exact `git diff <Base_SHA>..HEAD` și `git status` fără a modifica codul, apoi scrie doar `docs/workflow/QA_REPORT.md`.
   - După ce **ARHITECTUL** validează `QA_REPORT.md`:
     - dacă sunt probleme (`FAIL_NEEDS_FIX`) → DEV continuă fix-ul tot pe branch-ul `cycle-N-...` (sub-ciclul `N.1`);
     - dacă totul trece (`PASS`) → **ARHITECTUL** comite raportul QA, face merge curat al branch-ului `cycle-N-...` în `main` și execută `git push origin main` pe GitHub, apoi deschide Ciclul `N+1`.

### Bateria Standard de Comenzi de Verificare (PowerShell, în `C:\Users\George\Python\invest2`)

```powershell
python -m pytest -q
python -m app.cli ticker-precision
python -m app.cli quality
git status --short
```

---

## 5. Clasificarea Severităților pentru QA

| Severitate | Definiție | Efect asupra Gate-ului |
|---|---|---|
| **P0 — Blocker** | Test picat, crash la runtime, corupere/pierdere de date SQLite, vulnerabilitate de securitate (SSRF/XSS/CSRF/secret expus), apel real de rețea în teste, formulă financiară greșită. | **FAIL OBLIGATORIU** (blochează închiderea ciclului). |
| **P1 — High** | Cerință / criteriu de acceptare (`AC-*`) neîndeplinit sau implementat parțial, race condition real, încălcare de strat arhitectural, regresie pe payload-urile v1/v2, lipsă traduceri RO pentru UI nou. | **FAIL OBLIGATORIU** (intră în sub-ciclu de fix `N.1`). |
| **P2 — Medium** | Edge case neacoperit de teste, modul Python trecut peste 400 linii fără motiv, tratare incompletă a unei erori non-fatale, discrepanță între cod și documentație. | Arbitrat de **ARHITECT** (de regulă fixat în `N.1` sau preluat la începutul lui `N+1`). |
| **P3 — Low / Nit** | Sugestii cosmetice, redenumiri minore, micro-optimizări fără impact funcțional. | Nu blochează ciclul (`PASS WITH MINOR NOTES`). |
