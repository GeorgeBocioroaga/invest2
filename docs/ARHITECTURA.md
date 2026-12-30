# Invest2: arhitectura

> **Ciclul 2, WP-08** (2026-12-24): scorul v2 pe mai mulți factori (revizii ale estimărilor, calitate, momentum ajustat la
> volatilitate, insideri), cu acoperire proprie pentru fiecare pilon. Marcat *(WP-08)* mai jos.
> **Versiunea 6, sprintul 2** (2026-11-27, `docs/OPUS_5_5_IMPLEMENTATION_PLAN.md`, WP-04–07): payload canonic în
> engleză (v3) cu un singur adaptor pentru analizele vechi, registrul de cifre v2 și verificatorul cu semn și tipuri,
> poarta eliminatorie de calitate, `LLMProvider`, raportul local în 3 pase cu prefix comun, predicate pentru „de
> urmărit", emitenții străini (6-K, `ifrs-full`, moneda marcată) și textul 10-Q / 10-K / 20-F ca sursa [S2]. Marcate
> *(v6)* mai jos.
> **Versiunea 5, sprintul 1** (2026-11-27, `docs/OPUS_5_5_IMPLEMENTATION_PLAN.md`, WP-01–03): SQLite cu chei externe și
> lock-uri atomice, păstrarea datelor, cache SEC pe disc, protecția la cereri de pe alte site-uri și la redirecturi spre
> rețeaua locală, interfața fără CDN, procesarea incrementală, backtestul din `daily_prices` cu zile de tranzacționare
> și statistica Newey-West / bootstrap / IC neutru pe sector. Marcate *(v5)* mai jos.
> **Versiunea 4** (2026-11-27). Descrie aplicația așa cum e acum și direcția propusă.
> Versiunea 4: Reddit din arhiva Arctic Shift (live și istoric), momentumul în scor, calculele noi ale analizei
> (reacții și DCF invers, investiții și amortizare, profitul acționarilor), lista surselor credibile, pornirea și oprirea
> automată a modelului local; T2 și T13 sunt închise. §1–§6 și §9 descriu codul actual.
> Versiunea 3: T1, T3, T6, T9, T10, T12 și T16 sunt implementate (marcate ✅ în §9).
> Versiunea 2 adaugă în §6.3, §8 și §9 concluziile din [cercetarea despre aplicații similare](<../reports/Metode folosite de aplicații similare.md>),
> marcate *(v2)*.
>
> - Cerințele (ID-urile ING-, ANL-, Q- etc.) sunt în [CERINTE.md](CERINTE.md).
> - Formulele și regulile de detaliu sunt în [DESPRE_APLICATIE.md](../DESPRE_APLICATIE.md).

---

## 1. Context

```
Tu ──► browser ──► Invest2 (uvicorn, 127.0.0.1:8000) ──► data/app.db (SQLite, WAL)
                        │
                        ├──► LM Studio (localhost:1234, pornit prin lms)  raport local, unelte de căutare
                        ├──► Arctic Shift (arhiva Reddit; OAuth opțional) postări, comentarii, istoric
                        ├──► ApeWisdom                                    mențiunile pe tot Reddit-ul (24 h)
                        ├──► Yahoo Finance (yfinance)                    prețuri, fundamentale, estimări, analiști
                        ├──► SEC EDGAR                                   situații XBRL, 8-K, Form 4
                        ├──► Google News / Yahoo RSS                     știri
                        ├──► Gemini API (+ Google Search)                cercetare, raport, rezumate Reddit
                        └──► ddgs + paginile citite (trafilatura)        cercetarea modelului local
```

| Sistem extern | Cine îl folosește | Limită | Dacă lipsește |
|---|---|---|---|
| Arctic Shift | ingestie live, importul istoric | fără limită publicată; aplicația face cel mult 1 cerere/s și așteaptă la refuz | Nu apar mențiuni noi; paginile arată datele vechi. (RSS și JSON-ul public Reddit sunt blocate din 15.11.2026.) |
| ApeWisdom | jobul `apewisdom` | fără limită publicată; 2 cereri la 30 min | Candidații și atenția vin doar din postările citite. |
| yfinance | validare tickere, fundamentale, backtest, analiză | Neoficial; limite nedocumentate | <ul><li>Clasament fără Future Score.</li><li>Analiza nu pornește, pentru că datele de piață sunt obligatorii.</li></ul> |
| SEC EDGAR | analiză: situații financiare, 8-K, Form 4 | 10 cereri/s (aplicația folosește 5); cere email de contact | <ul><li>Rezervă din Yahoo.</li><li>Raportul nu are sursa [S1].</li></ul> |
| Gemini | cercetarea de estimări, raport, rezumate | ~20 cereri/zi (plan gratuit) | <ul><li>Raportul e scris local.</li><li>Graficele nu au consens istoric.</li></ul> |
| LM Studio | raport local, cercetare web | un singur GPU; modelul încărcat de aplicație se descarcă după 60 min nefolosit | Pe „Automat”, raportul îl scrie Gemini; pe „Model local”, aplicația pornește LM Studio și încarcă modelul (`lmstudio_control`). |
| ddgs / trafilatura | cercetarea web a modelului local | multe site-uri refuză cererile | Raportul se scrie fără note web. |

## 2. Cum rulează (un singur proces)

```
uvicorn (un proces Python)
├── FastAPI: rutele sunt sincrone și rulează în thread pool-ul AnyIO
│     └── POST /api/analiza/<X> ──► rând în analysis_runs (queued) ──► răspuns imediat; pagina citește /run la 3 s
├── analysis/runs.py: un fir daemon „analysis-runs” execută generările pe rând
│     └── generate_analysis(progress=RunContext)
│            ├── fir daemon: Form 4 de la SEC, în paralel cu restul datelor de piață și SEC
│            └── fire daemon: cercetarea Gemini ∥ consensul de venituri ∥ write_report
│                             (write_report = cercetarea web locală, apoi raportul, ambele în flux de la LM Studio)
├── APScheduler (BackgroundScheduler, 1 worker): reddit · apewisdom · ranking · fundamentals · earnings · backtest · backup
├── LanguageMiddleware (ASGI): cookie-ul `lang` → contextvar, valabil pe toată cererea
├── cache-uri în memorie: yfinance 1h, Form 4, catalogul de traduceri, starea LM Studio (10 s)
└── cache pe disc (v5): paginile citite (data/cache/pages), răspunsurile SEC (data/cache/sec)
```

Consecințe:

- **SQLite are un singur writer.** Scheduler-ul are un singur worker. Analiza scrie o singură dată, la final, cu reîncercare
  (`_save_with_retry`).
- **Blocări:**
  - Joburile au două blocări pe grup: un `threading.Lock` în proces și un lock în `settings_kv` cu durată limitată. Al doilea
    protejează și când rulezi din CLI în timp ce serverul e pornit. *(v5)* Lock-ul din `settings_kv` se ia într-o tranzacție
    `BEGIN IMMEDIATE` scurtă (`tasks/job_locks.py`), ține pid-ul și mașina, iar lock-ul unui proces mort se preia imediat;
    jobul rulează cu sesiunea lui, lock-ul și `job_last` se scriu în sesiuni scurte.
  - *(v5)* Fiecare conexiune: `foreign_keys=ON` (verificate la COMMIT pentru salvările ORM: modelele n-au `relationship()`,
    deci ordinea INSERT-urilor dintr-un flush nu e garantată), `busy_timeout=30000`, `cache_size=-64000`,
    `temp_store=MEMORY`. `begin_immediate()` pentru secțiunile citire-apoi-scriere (lock-uri, `start_run`).
  - Analiza are un lock pe simbol, doar în memorie.
- **Raportul nu depinde de cercetarea Gemini.** Cercetarea alimentează doar graficele (consens istoric, KPI de sector) și
  punctele de profil. De aceea rulează în paralel cu raportul.
- **Generarea lungă rulează în fundal** (T1, rezolvat): progresul pe etape stă în memorie și în `analysis_runs`,
  anularea închide fluxul către LM Studio, iar o repornire lasă generarea „interrupted”, de reluat. Firele sunt
  daemon, deci o generare nu întârzie oprirea aplicației.

## 3. Cele două subsisteme

| | A. Semnal (în loturi, programat) | B. Analiza unei companii (la cerere) |
|---|---|---|
| Declanșare | scheduler, CLI, `/admin/status` | butonul „Generează” |
| Intrări | Reddit, yfinance | yfinance, SEC, RSS, Gemini, LM Studio, web |
| Ieșire | `score_snapshots`, `signal_outcomes` | un rând în `company_analyses` (payload JSON) |
| Durată | secunde–minute pe job | ~1 min (Gemini) până la 60+ min (local cu web) |
| Cod | `app/services/*.py` | `app/services/analysis/*` |
| Pagini | `/`, `/ticker`, `/watchlist`, `/alerts`, `/calendar`, `/performance` | `/analiza` |

Cele două subsisteme au în comun doar infrastructura: config, sesiunea DB, i18n, `gemini_client`,
`finance_provider.fetch_price_history`. Nu își folosesc datele una alteia:

- analiza nu citește mențiunile și scorurile Reddit (ANL-17);
- dashboard-ul nu știe ce companii au analiză (UI-05).

*(WP-09)* Biroul de teze și alertele citesc din amândouă: ultimul scor și ultimele fundamentale (A), verdictul și pragurile
„de urmărit” din ultimul raport (B). Nu scriu nimic în ele.

### 3.1 Fluxul A: semnal

```
[reddit, 30 min]   reddit_ingest ──► reddit_arctic (implicit) | reddit_client (OAuth) | reddit_rss (RSS, blocat)
                        ▼ social_posts, social_comments
                   ticker_extractor ──► ticker_validator (yfinance, cache în tabela tickers)
                   sentiment (VADER + FinTwitBERT, pe frazele cu tickerul)
                        ▼ ticker_mentions
                   aggregations ──► ticker_daily_aggs
[apewisdom, 30 min] apewisdom ──► reddit_attention (candidați, atenția pe 24 h)
[ranking, 60 min]  finance_provider (cache: 1h în memorie, 24h în DB) ──► fundamentals_snapshots
                   future_scoring + revision_scoring + quality_scoring + momentum (daily_prices)
                   + insider_scoring (doar cache-ul SEC de pe disc) + reddit_scoring ──► ranking ──► score_snapshots
[fundamentals, zilnic] fundamentale (+ tabelele de estimări) + momentum.refresh_prices ──► daily_prices
                   warm_insider_cache (companiile urmărite + primele 30 din clasament) ──► data/cache/sec (WP-08)
[alerts, 60 min]   (WP-09) latest_data + verified_overlay + indexul de depuneri SEC ──► alert_detectors ──► market_alerts
[la cerere, CLI]   reddit_history (Arctic Shift, 2 ani) ──► reddit_history_daily ──► history_backtest
                   price_factors (daily_prices) ──► backtestul factorilor de preț (kv, afișat pe /performance)
[backtest, zilnic] capture_signals (v5: doar ultimele 7 zile, fără explanation_json) ──► signal_outcomes
                   ──► update_outcomes (+7 / +30 zile vs. SPY; v5: din daily_prices, plus +1…+60 ședințe pe calendarul
                       SPY; yfinance doar pentru simbolurile fără prețuri, salvate imediat — outcome_prices)
[backup, zilnic]   retention (v5: scorurile orare > 14 zile → ultimul pe zi) ──► VACUUM INTO
[pagini]           web/queries.py (doar DB) ──► dashboard, ticker, movers, performance
```

### 3.2 Fluxul B: `generate_analysis`

| Etapă | Module | Durată tipică | Dacă eșuează |
|---|---|---|---|
| 1. Date de piață și SEC, una după alta (Form 4 în paralel) | `market_data` (inclusiv competitorii, `capex_depreciation` și liniile pentru `owner_earnings`), `sec_edgar` (inclusiv valorile anuale), `news` (filtrate de `credible_sources`), `insiders`, `holders`, `analysts`, `financial_health`; prețurile pe 5 ani | 10–30 s | Secțiunea lipsește și pagina spune de ce. Fără date de piață (`fetch_market_data`), analiza se oprește. |
| 2. Indicatori, profil de sector, comunicatul 8-K (*(v6)* sau 6-K) și textul ultimului 10-Q / 10-K / 20-F *(v6)* | `builder.assemble_indicators` (seriile SEC doar în moneda situațiilor yfinance), `sectors.resolve_playbook`, `earnings_release`, `sec_filings_text` | câteva secunde; textul raportului periodic se descarcă o singură dată (cache pe disc pentru totdeauna) | Se folosește profilul „general”; raportul nu are sursa [S1] / [S2]. |
| 3. Date verificate (doar yfinance + SEC) și calculele aplicației | `verified_data.build_verified_data`; `valuation_signals` (reacțiile la raportări, DCF invers), `capex_depreciation`, `owner_earnings` | instant | Un calcul fără date apare ca indisponibil, cu motivul. |
| 4a. Cercetarea Gemini: estimări istorice, KPI de sector, profil | `research` | ~1 min; refolosită ≤ 30 de zile | Graficele rămân fără consens istoric. |
| 4b. Cercetare web locală (opțională), în paralel cu 4a | `web_research`, `web_search`, `local_llm`; rezultatele trec prin `credible_sources` | 5–15 min, plus gândirea | Raportul se scrie fără ea; motivul se salvează. |
| 4c. Raport, după 4b | `report_writer.write_report` → `report.run_report_local` (*(v6)* 3 pase, `report_sectioned`) sau `report.run_report` (Gemini), prin `llm_provider` | <ul><li>local: 6–60+ min;</li><li>Gemini: ~1 min.</li></ul> | <ul><li>Pe `auto`: dacă localul eșuează, scrie Gemini.</li><li>Eroarea se salvează.</li><li>Pagina arată raportul anterior (≤ 30 de zile).</li></ul> |
| 5. Normalizare, cifre, reparare | `report.normalize_report`, `facts.substitute_facts`, `repair.run_repair` | instant (repararea: un apel scurt) | Nu e cazul. Normalizarea: <ul><li>*(v6)* cheile rămân în engleză (payload v3; aliasurile românești sunt doar la intrare);</li><li>calificativele → forma canonică;</li><li>elimină marcajele `[cite: …]`.</li></ul> |
| 6. Salvare | `builder._save_with_retry` → `company_analyses` | instant | Se reîncearcă de 3 ori. |
| La afișare | `routes/analysis._report_view`, `verify.annotate` | < 1 s | Nu e cazul. Cifrele se colorează verde / albastru / roșu. |

## 4. Straturi și module

| Strat | Module | Are voie să importe |
|---|---|---|
| web | `web/routes/*`, `web/queries.py`, `web/charts.py`, `web/templating.py`, `web/language.py`, `web/security.py`, `templates/`, `static/` (v5: `static/vendor/` cu htmx, Alpine, Geist) | servicii, db, core |
| tasks | `tasks/jobs.py`, `tasks/job_locks.py`, `tasks/scheduler.py` | servicii, db, core |
| domeniu A | `reddit_ingest`, `reddit_arctic`, `reddit_attention`, `reddit_history`, `ticker_extractor`, `ticker_validator`, `sentiment`, `aggregations`, `reddit_scoring`, `factor_score`, `future_scoring`, `revision_scoring`, `quality_scoring`, `insider_scoring`, `momentum`, `ranking`, `hype`, `movers`, `backtest`, `outcome_prices`, `evaluation`, `eval_stats`, `history_backtest`, `price_factors`, `coverage`, `retention`, `ticker_precision`, `sentiment_eval` | clienți, db, core |
| teze și alerte *(WP-09)* | `thesis`, `thesis_rules`, `thesis_desk`, `latest_data`, `verified_overlay`, `alerts`, `alert_detectors`, `alert_types`; citesc și din `services/analysis/*` (`watch`, `store`) | clienți, db, core, domeniile A și B |
| domeniu B | `services/analysis/*` | clienți, db, core |
| clienți externi | `reddit_client`, `reddit_rss`, `arctic_shift`, `apewisdom`, `finance_provider`, `fundamentals_extra`, `gemini_client`, `local_llm`, `lmstudio_control`, `web_search`, `rss_news`, `sec_client`, `sec_cache` | core |
| db | `db/models.py`, `db/thesis_models.py` *(WP-09, re-exportat din `models.py`)*, `db/session.py`, `db/kv.py` | core |
| core | `core/config.py`, `core/i18n.py`, `core/logging.py`, `core/metrics.py` | — |

**Reguli**
1. La afișare, paginile citesc doar din DB (`web/queries.py`). Rețeaua se folosește doar din butoanele de generare și din joburi.
2. Domeniul nu importă din `web`. Clienții nu importă din domeniu.
3. Textul din interfață se scrie în engleză, prin `_()`. Traducerea românească stă în `app/locales/ro/*.json`.
4. Prompturile sunt în engleză. Limba răspunsului vine din `{language}`. Cheile JSON și calificativele rămân în engleză.

**Excepții:** niciuna de la 22.11. T8 a mutat parserul Google News în `rss_news.py` și `SecClient` în `sec_client.py`. Graficul de preț, prima citire a fundamentalelor și întrebarea către LM Studio le cere pagina după afișare, prin endpoint-uri JSON (`/api/ticker/{symbol}/price-history`, `/api/ticker/{symbol}/fundamentals`, `/api/analiza/local-model`). Din 23.11, la fel prețurile clasamentului (`/api/prices`, o descărcare yfinance pentru toată lista), panoul companiei selectate (`/api/dashboard/detail/{symbol}`, doar DB) și starea datelor din meniul lateral (`/api/status/summary`, doar DB).

## 5. Date

SQLite în `data/app.db` (~95 MB la 27.11, mai ales prețurile zilnice și scorurile). Schema e gestionată de Alembic (migrările 0001–0014); la pornire, `init_db` creează
tabelele lipsă și adaugă coloanele nule lipsă (`add_missing_columns`) și *(v5)* indexurile lipsă (`add_missing_indexes`), deci o bază veche merge și fără
`alembic upgrade`. Baza reală avea până la 27.11 `alembic_version` = 0006: schema o ținea la zi doar `init_db`; migrările 0007–0014 sunt
idempotente, deci `alembic upgrade head` merge pe ea (verificat pe o copie). Comanda sigură este `python -m app.cli db-upgrade`
(`services/db_upgrade.py`, WP-07B): face întâi o copie nouă în `data/backups/app_before_upgrade_<data>_<ora>.db` (în afara rotației
zilnice), apoi migrările până la ultima, și afișează versiunea dinainte și de după. Dacă nu se poate face copia, nu migrează nimic.
Oprește aplicația înainte.

| Tabel | Subsistem | Rânduri (27.11) | Rol |
|---|---|---|---|
| `social_posts` / `social_comments` | A | 4.993 / 17.332 | Textul brut de pe Reddit. |
| `tickers` | A | 2.104 | Cache-ul validării: valid 24h, invalid 30 de zile. |
| `ticker_mentions` | A | 4.058 | Legătura dintre mențiune și ticker, cu sentiment și calitate. |
| `ticker_daily_aggs` | A | 1.829 | Agregatele zilnice. |
| `reddit_attention` | A | 793 | Capturile zilnice ApeWisdom (0009). |
| `reddit_history_daily` / `subreddit_daily_posts` | A | 28.956 / 4.495 | Importul istoric Arctic Shift, doar totaluri pe zi (0010). |
| `daily_prices` | A | 473.955 | Prețurile zilnice ajustate: momentumul și backtesturile (0010). |
| `fundamentals_snapshots` | A | 3.479 | Un snapshot yfinance pe ticker pe zi. |
| `score_snapshots` | A | 23.717 | Scorurile, cu `explanation_json`, `momentum_score` (0011) și `revision_score`, `quality_score`, `insider_score` (0013; NULL când factorul nu are date). |
| `signal_outcomes` | A | 2.521 | Backtest live, din 11 zile de captură. `extra_json`: orizonturile +1/+5/+10/+20 și randamentul din cele 20 de zile anterioare. |
| `watchlist_items` / `earnings_events` | A | 3 / 75 | Watchlist și calendar. |
| `investment_theses` | teze | nou (0014) | *(WP-09)* O teză pe simbol: stare, convingere 1–5, scenarii, ținte de preț, regulile proprii (`custom_rules_json`). |
| `thesis_journal_entries` | teze | nou (0014) | *(WP-09)* Jurnalul de decizii, cu prețul acțiunii și al SPY din ziua notei. Rămâne când teza se șterge. |
| `market_alerts` | alerte | nou (0014) | *(WP-09)* Evenimentele găsite; `event_key` e unic (`uq_market_alerts_event_key`), deci un eveniment dă o singură alertă. |
| `subreddit_configs` | A | — | Subreddit-urile active. |
| `company_analyses` | B | 27 (7 simboluri) | Câte un payload JSON imutabil pe fiecare generare. |
| `analysis_runs` | B | 24 | Fiecare generare în fundal: stare, opțiuni, progres pe etape, eroare, analiza rezultată. |
| `analysis_run_stages` | B | 25 | Rezultatul etapelor scumpe terminate (web, cercetare Gemini, raport), refolosit la „Reia”. |
| `settings_kv` | comun | — | Setări din UI, lock-uri, ultima rulare a joburilor. |

*(v5)* Păstrarea datelor (`retention.py`, înaintea fiecărui backup și `python -m app.cli compact`): scorurile mai vechi de
14 zile păstrează ultimul snapshot pe simbol și zi (istoricul zilnic rămâne întreg); rezultatele etapelor rulărilor de
analiză terminate de peste 30 de zile se șterg (rulările rămân). Pe copia bazei din 27.11: 2.423 de rânduri.

*(WP-08)* Scorul total: fiecare pilon fundamental (Future, revizii, calitate) intră cu ponderea lui × acoperirea datelor lui,
apoi ponderile se renormalizează la 1. Momentumul și insiderii fără date primesc 50 (neutru), nu își pierd ponderea.
Ponderi implicite: Future 0,30 / revizii 0,25 / calitate 0,20 / momentum 0,25 / insideri 0 / sentiment 0 / trend 0. Ponderile
salvate în `/settings` au prioritate. `signal_outcomes` copiază cele trei scoruri noi, deci `/performance` le evaluează
separat. Tabelele de estimări Yahoo se salvează în `fundamentals_snapshots.notes_json` (`extra`, `estimates`, `revisions`).

*(WP-09)* **Alertele** (`python -m app.cli alerts`, la 60 de minute: `ALERTS_INTERVAL_MIN`) nu folosesc AI. Companiile urmărite:
watchlist-ul activ, tezele care nu sunt respinse sau vândute și companiile analizate în ultimele 90 de zile.

| Categorie | Când apare | Importanță | Se repetă |
|---|---|---|---|
| `sec_filing` | 10-Q, 10-K, 20-F, 40-F, 6-K sau 8-K din ultimele 14 zile | mare; 8-K fără punctele 2.02, 1.01, 5.02: informativ | o dată pe depunere |
| `insider` | cumpărare în grup (≥ 3 persoane în 30 de zile); conducerea cumpără ≥ 100.000 $; vânzări fără plan > 5 mil. $ în 90 de zile sau > 20% din deținere, fără cumpărări | mare; vânzările: medie | o dată pe grup / cumpărare; totalul vânzărilor, cel mult o dată pe zi de depunere, la depuneri noi de ≥ 100.000 $; vânzarea mare, o dată pe persoană și zi |
| `watch_rule` | prag din ultimul raport sau regulă proprie, îndeplinite pe datele zilei | mare | o dată pe raport sau pe perioada numită; regulile proprii lunar |
| `earnings` | raportare în ≤ 5 zile; rezultate publicate în ultimele 7 zile, cu surpriza EPS | informativ / mare | o dată |
| `valuation` | prețul a atins ținta de intrare sau de ieșire | mare | lunar, cât timp rămâne acolo |
| `revision` | consensul EPS s-a schimbat cu ≥ 5% în 30 de zile | medie | lunar |
| `hype` | ultimul scor are avertismentul „hype risk” | medie | o dată pe zi |

Un preț, un scor, o estimare sau suma vânzărilor pe 90 de zile mai vechi de 14 zile nu dau alerte; o marjă sau un raport financiar, după 100 de zile. Joburile
zilnice (`earnings`, `fundamentals`, cu insiderii) aduc date pentru toate companiile urmărite, iar prețurile și pentru cele cu note în jurnal. Singura sursă din rețea a jobului e indexul de depuneri SEC
(prin cache-ul de pe disc, maximum o oră vechime; fără `SEC_CONTACT_EMAIL` se citește doar discul; după 3 erori la rând, la fel).
`verified_overlay.overlay` pune cifrele zilnice peste datele verificate ale ultimei analize doar în memorie, și doar dacă sunt mai
noi decât analiza; reviziile EPS doar în aceeași monedă și pentru același an fiscal. Titlul se salvează în engleză, iar
`detail_json` păstrează textul și parametrii, deci pagina îl arată în limba aleasă.

### 5.1 Payload-ul unei analize

Fiecare generare salvează un rând nou și nu modifică rândurile vechi. Avantajele:
- istoricul și raportul de rezervă vin gratis;
- cercetarea anterioară se poate refolosi;
- fiecare raport se verifică față de datele lui.

| Grup de chei | Ce conține |
|---|---|
| intrări | `profile`, `indicators`, `verified_data` (chei în engleză; plus calculele aplicației: `earnings_reactions`, `implied_growth`, `capex_depreciation`, `owner_earnings`), `estimates`, `analysts`, `health`, `insiders`, `holders`, `news`, `filings` |
| raport | `report` (normalizat), `report_raw`, `report_error`, `report_sources`, `report_provider`, `report_model`, `report_options`, `report_lang`, `sector_profile`, `earnings_release`, `web_research`, `source_numbers` |
| cercetare | `research_raw`, `research_sources`, `research_queries`, `research_at`, `research_reused_from`, `research_error` |

*(v6)* **Payload v3, canonic în engleză** (`analysis/schema.py`, WP-04). Raportul, datele verificate și notele
cercetării web au aceleași chei englezești peste tot (`summary`, `catalysts`, `strengths`, `evidence`, `reason`).
Analizele salvate înainte (v1: raport și date verificate cu chei românești; v2: raport și note românești) se citesc
printr-un singur adaptor, `store.load_payload` → `schema.upgrade_payload`: pur (nu modifică rândul din bază) și
idempotent. Rândurile vechi din `company_analyses` nu se rescriu. Câmpuri noi: `report_passes` (pasele raportului
local), `sec_filing` ([S2]), `earnings_release.form` (8-K / 6-K); `indicators.currency` și
`indicators.sec_currency_skipped`. T4 (cele două vocabulare) e închis.

## 6. Aspecte transversale

### 6.1 Configurare

Configurarea are două niveluri:
1. `.env`, citit de `core/config.Settings` (pydantic);
2. pentru valorile editabile din `/settings`: `services/runtime_settings`, care citește întâi din `settings_kv`, apoi din `.env`.
   Valorile editabile sunt ponderile, pragurile, sortările și sursa Reddit, subreddit-urile, modelele și cheia Gemini activă.

Cheile secrete:
- cheia Gemini principală (`GEMINI_API_KEY`) și credențialele Reddit stau în `.env`;
- profilurile suplimentare de chei Gemini, adăugate opțional din `/settings`, se salvează **necriptate** în `settings_kv`
  (`ai.gemini_keys`), deci sunt și în `data/app.db`, și în copiile din `data/backups/`. Pagina o spune lângă formular. Cine
  primește o copie a bazei primește și cheile;
- în interfață, orice cheie apare doar mascată; opțiunile unei generări rețin id-ul profilului, nu cheia.

`GET /settings` doar citește: subreddit-urile din `SUBREDDITS` care nu sunt încă în bază se adaugă la afișare, în memorie,
și se scriu la prima salvare sau la prima ingestie.

### 6.2 Cache-uri

| Ce | Unde | Valabilitate |
|---|---|---|
| Fundamentale yfinance | memorie + `fundamentals_snapshots` | 1h / 24h |
| Validarea unui ticker | `tickers` | valid 24h, invalid 30 de zile |
| Analiza | `company_analyses` | 24h (`ANALYSIS_CACHE_HOURS`) |
| Cercetarea Gemini | payload-ul anterior | până la următorul trimestru raportat, cel mult 30 de zile |
| Form 4 de la SEC | memorie + disc (`data/cache/sec/form4`, v5) | pentru totdeauna (un formular depus nu se schimbă) |
| Extrasul [S2] dintr-un 10-Q / 10-K / 20-F (v6) | disc (`data/cache/sec/filings_text/<accession>.json`) | pentru totdeauna (un raport depus nu se schimbă) |
| Lista companiilor / indexul de filing-uri / XBRL de la SEC (v5) | disc (`data/cache/sec`) | 7 zile / 6 h (analiza: 15 min) / 24 h sau până la un 10-Q / 10-K nou |
| Starea LM Studio (`lms ps`, portul) (v5) | memorie | 10 s; 30 s cu serverul oprit; anulată la orice schimbare făcută de aplicație |
| Traduceri | memorie (`lru_cache`) | până la repornire |
| CSS / JS | `static_version`, stabilit la pornire | până la repornire |

### 6.3 Integrarea AI

**Furnizori**
- `auto`: modelul din LM Studio dacă e încărcat unul, altfel Gemini. Dacă modelul local eșuează, scrie Gemini.
- `local`: doar modelul local. Dacă nu e pregătit, aplicația pornește serverul LM Studio și încarcă modelul prin comanda
  `lms` (`LOCAL_LLM_AUTOSTART`); modelul încărcat de aplicație are `--ttl`, deci se descarcă după
  `LOCAL_LLM_IDLE_MINUTES` (60) de minute nefolosit.
- `gemini`: doar Gemini.

**Răspuns structurat**
- **Local:** schema JSON e impusă prin `response_format`, cu număr fix de elemente și liste închise de valori (temele
  profilului, id-urile surselor).
- **Gemini:** răspunsul e JSON în text, reparat local cu `json-repair`. Ultima variantă e un apel de restructurare, fără căutare.

**Plase de siguranță**
- blocul DATE VERIFICATE;
- comparațiile calculate de aplicație;
- liste închise de id-uri pentru surse;
- lista surselor credibile în engleză (`credible_sources.py`): surse primare, presă financiară și publicații de
  specialitate; site-urile blocate (agregatoare, fabrici de rapoarte de piață) sunt scoase din căutări, știri și
  cercetarea Gemini, iar valorile atribuite lor se elimină (`research.drop_blocked`);
- verificarea fiecărei cifre la afișare;
- eliminarea marcajelor `[cite: …]`.

*(v2)* Direcția este „codul calculează, modelul scrie”: cifrele derivate primesc ID-uri calculate de aplicație, iar verificatorul
tolerează rotunjirile și unitățile (ANL-18, ANL-19, T14). Lucrările din 2026 citate în cercetare ajung la aceeași regulă.

*(v6)* **Furnizorii și raportul local (WP-06).** `services/llm_provider.py` definește protocolul `LLMProvider`
(`chat_json`, `is_available`) cu două implementări: `LocalOpenAIProvider` (LM Studio / Ollama / llama-server, schema
impusă prin `response_format`) și `GeminiProvider` (cheia și modelul aleși în `/settings`, părțile „thought” sărite,
schema convertită pentru Gemini). Raportul local se scrie implicit în 3 pase (`LOCAL_LLM_SECTIONED`,
`report_sectioned.py`): fundamente → sector, catalizatori, puncte forte, riscuri, surse → verdict, rezumat, de urmărit.
Pasele continuă aceeași conversație, cu prefixul identic octet cu octet (datele, sursele, regulile), deci serverul
refolosește cache-ul KV; fiecare pasă e un punct de reluare în `analysis_run_stages`, iar bugetul de timp terminat în
pasa 2 sau 3 lasă un raport parțial marcat. Cercetarea web locală compactează paginile citite în turele anterioare
(antetul și primele fraze cu cifre, ~600 de caractere); un PDF se citește cu `pypdf` dacă e instalat.

*(v6)* **Verificarea cifrelor v2 (WP-05).** `verify.py` + `verify_numbers.py`: fiecare cifră are un tip luat din numele
cheii (procent, fracție, dolari, multiplu) și un semn. Doar fracțiile (`_share`, `_fraction`) se înmulțesc cu 100;
un „−5%” scris pentru o valoare verificată de +5% e o eroare de semn (roșu, numărat separat); numerele mici (< 32) se
verifică doar lângă o etichetă financiară; o cifră găsită doar la competitori e marcată ca atare. Registrul de cifre
(`facts.py` + `facts_extra.py`, până la 120 de ID-uri pe categorii) adaugă CAGR pe 3 ani, EV/FCF, regula lui 40,
randamentul profitului, scorurile de bilanț, reacțiile la raportări, DCF invers, scenariile Burry și profitul
acționarilor. Repararea (`repair.py`) primește frazele roșii structurat. **Poarta eliminatorie** (`quality.py`):
≤ 10% roșu, nicio cifră roșie în verdict, nicio eroare de semn, niciun `{F…}` necunoscut, o constatare pentru fiecare
temă de sector; `python -m app.cli quality --strict` iese cu cod 1 când un ticker pică.

*(v6)* **De urmărit (WP-06).** Fiecare punct are un predicat structurat (`metric_key` dintr-o listă de 19 metrici,
operator, valoare, unitate, perioadă), verificat determinist la raportul următor (`watch.check_predicate`); textul
liber rămâne doar ca rezervă pentru rapoartele vechi.

*(v6)* **Surse primare SEC și emitenți străini (WP-07).** [S1] = comunicatul de rezultate: 8-K cu item 2.02 sau, la
emitenții străini, un 6-K recent al cărui exhibit 99 (sau document principal) e un comunicat de rezultate (titlul
anunță rezultatele trimestrului sau textul are cel puțin 4 semnale), cu 6-K-urile de rutină sărite după numele
fișierului. [S2] = `sec_filings_text.py`: din ultimul 10-Q / 10-K / 20-F, determinist, ≤ 900 de cuvinte: frazele
MD&A despre venituri și segmente, lichiditate și capex, RPO / backlog și duratele de viață declarate pentru servere
(la un 10-Q fără notă, din ultimul raport anual). Cifrele lui [S2] intră în `source_numbers`; durata serverelor
completează tabelul verificat manual din `capex_depreciation` (`with_disclosed_life`). XBRL: `sec_edgar` citește și
taxonomia `ifrs-full`, iar seriile poartă taxonomia și moneda; o serie în EUR / TWD nu se amestecă niciodată cu cifre
în dolari, iar graficele își afișează moneda (`€`, `NT$`).

**Unelte și injecții de prompt.** Uneltele modelului local doar citesc: `search_web`, `search_news`, `read_page`.
O pagină cu instrucțiuni ascunse poate cel mult să strice textul raportului, iar verificarea cifrelor prinde o parte din asta.

**Gândirea:** se reglează din `reasoning_effort`. În LM Studio, doar `none` o oprește de tot.

**Limitele Gemini**
- la limita pe minut sau la eroarea 503: așteaptă și reîncearcă;
- la limita zilnică: se oprește cu un mesaj clar.

Aplicația nu ține socoteala cererilor făcute (vezi ANL-15).

### 6.4 Limbă

- **Textele din cod sunt în engleză.** `app/locales/ro/*.json` conține perechi text englez → text românesc; fișierele se unesc la pornire.
- **Limba cererii:** un middleware ASGI citește cookie-ul `lang` și o pune într-un contextvar.
- **În șabloane** se folosesc `_()` și `_m()` (cu Markup).
- **Etichetele românești din analizele vechi** se traduc înapoi printr-un catalog invers.
- **Limba raportului** se fixează la generare (`report_lang`). Textele scrise de AI nu se traduc ulterior.

### 6.5 Erori și funcționare parțială

**Principiu:** fiecare sursă poate lipsi, iar pagina spune ce lipsește și de ce.

Erorile se salvează în payload (`report_error`, `research_error`, `sec_error`, `web_research.error`) sau în `job_last:<job>`.
`ReportError` păstrează cercetarea web când raportul eșuează.

### 6.6 Observabilitate

- loguri JSON (`python-json-logger`);
- `/metrics` (Prometheus);
- `/health`;
- `/admin/status`: ultima rulare a fiecărui job, cu statistici sau eroarea.

Pentru o generare de analiză, progresul arată durata fiecărei etape, tokenii și token/s ai modelului local (T3);
ultimele 10 generări apar în `/admin/status`, împreună cu contorul zilnic de cereri Gemini.

### 6.7 Teste

689 de teste *(v6)*, toate fără rețea (coada de rulări rulează sincron în teste; *(v5)* cache-ul SEC al fiecărui test stă într-un
dosar temporar, iar `db_session` are aceleași pragma ca aplicația, deci și cheile externe):
- yfinance, Reddit, Gemini și SEC sunt înlocuite cu fake-uri;
- `conftest.py` oprește cercetarea web, detectarea modelului local și comanda `lms`, iar adresa LM Studio din teste
  e un port închis, ca nicio cerere să nu încarce modelul real.

Rulare: `python -m pytest -q`.

## 7. Securitate

| Subiect | Situația | Ce trebuie schimbat dacă aplicația iese de pe `127.0.0.1` |
|---|---|---|
| Acces | Fără autentificare (un singur utilizator local) | Autentificare și HTTPS |
| Formulare POST | *(v5)* `web/security.py`: un POST/PUT/PATCH/DELETE cu `Origin` străin (alt site, `null`, un nume DNS care trimite la 127.0.0.1) sau `Sec-Fetch-Site: cross-site` primește 403; cererile fără `Origin` (curl, CLI) trec | Token CSRF și autentificare |
| Proxy | `X-Forwarded-For` / `X-Forwarded-Proto` sunt crezute doar de la `TRUSTED_PROXY_HOSTS` (implicit `127.0.0.1,::1`). Separat, `uvicorn` pornit din linia de comandă are propriul filtru, tot cu `127.0.0.1` implicit (`FORWARDED_ALLOW_IPS`, `--no-proxy-headers`) | Adresa proxy-ului în `TRUSTED_PROXY_HOSTS`; `*` doar dacă nimeni altcineva nu ajunge la aplicație |
| Docker | *(v5)* `docker-compose.yml` publică doar `127.0.0.1:8000:8000` și are un singur serviciu, `web` (fără PostgreSQL, D5). `.dockerignore` ține în afara imaginii `.env`, `data/`, `.git` și fișierele mari străine | — |
| Redirect după schimbarea limbii | `/lang?next=` acceptă doar căi interne | — |
| Citirea paginilor web | *(v5)* Redirecturile se urmează pas cu pas (cel mult 5) și fiecare adresă se verifică înainte de cerere; adresele IPv6 care conțin un IPv4 (`::ffff:127.0.0.1`, 6to4, Teredo) sunt judecate după IPv4. Rămâne: numele se rezolvă o dată la verificare și încă o dată la conectare (DNS rebinding) | Conectarea la adresa IP verificată |
| Scripturi și fonturi | *(v5)* servite din `static/vendor` (htmx 1.9.12, Alpine 3.14.9, Geist), fără CDN; datele de la server intră în pagină escapate (`shell.js`, rezumatul Reddit) | — |
| Secrete | În `.env`; cheile Gemini adăugate din `/settings`, necriptate în `data/app.db` și în copiile ei (§6.1). Nu apar în loguri, iar în pagini doar mascate | Chei doar în `.env` sau într-un depozit de secrete |

## 8. Decizii de arhitectură

| # | Decizie | De ce | Ce costă | Revezi când |
|---|---|---|---|---|
| A1 | Un singur proces: FastAPI + APScheduler în același proces | Un singur utilizator; pornire cu o comandă | Un job sau o generare lungă trăiește în proces și se pierde la repornire | Când generările lungi devin obișnuite (T1) |
| A2 | SQLite cu WAL | Zero administrare; un fișier | Un singur writer | Dacă apar mai mulți utilizatori |
| A3 | Pagini randate pe server (Jinja2) + JS simplu, fără SPA | Simplu și fără pas de build | Pagini mari (`analysis.html`) | Doar dacă interfața devine foarte interactivă |
| A4 | Analiza ca snapshot JSON imutabil | Istoric, rezervă, refolosirea cercetării, verificare față de datele de atunci | Fără versiune, fără interogări pe câmpuri | La T4 |
| A5 | AI-ul primește date verificate, iar cifrele lui se verifică | AI-ul greșește cifrele și comparațiile (ex. „P/E 17,8 sub 10,3”) | Prompturi mai lungi; o cifră inventată poate coincide cu una reală | — |
| A6 | Modelul local prin API-ul LM Studio, compatibil OpenAI. *(v4)* Aplicația îl pornește și îl încarcă prin comanda `lms`, cu descărcare automată după 60 min nefolosit | Schimbi modelul fără cod (`LOCAL_LLM_LOAD_MODEL`); placa video se eliberează singură | Depinde de `lms` din instalarea LM Studio; încărcarea durează 1–2 minute | — |
| A7 | Căutare fără cheie (`ddgs` + `trafilatura`); comunicatul de rezultate direct din SEC | 0 lei; site-urile IR și agențiile blochează cererile automate | Rezultate mai slabe decât Google Search | Dacă apare o sursă gratuită mai bună |
| A8 | Cercetarea Gemini refolosită până la următorul trimestru raportat | Consensul istoric nu se mai schimbă; economisește 2 din 3 cereri | Profilul companiei poate rămâne vechi până la 30 de zile | — |
| A9 | i18n cu text englez ca cheie și cataloage JSON, plus limba într-un contextvar | Engleza e limba principală; un text fără traducere rămâne lizibil | Traducerea trebuie ținută la zi manual | — |
| A10 | Profilurile de sector ca cod Python (`sectors.py`) | Testabile, versionate odată cu prompturile | O modificare cere editarea codului | Dacă vrei să le editezi din UI |
| A11 | *(v3: implementat)* Coada de analize e un tabel propriu plus un fir, nu o bibliotecă | RQ, arq, SAQ, Dramatiq și Procrastinate cer Redis sau Postgres și un proces separat; Huey pierde sarcina în curs la o oprire bruscă; APScheduler 4 e încă pre-release; un job de 60 de minute reluat de un broker începe oricum de la zero | Recuperarea și reluarea le scriem noi (§9.1) | Dacă apar mai multe fluxuri lungi, cu multe etape. Atunci DBOS Transact (rulează în proces, pe SQLite, cu pașii salvați) |
| A12 | *(v3: implementat)* Progresul se citește prin polling la 2–5 s, nu prin SSE sau WebSocket | Supraviețuiește reîncărcării paginii, somnului PC-ului și repornirii; nu ține conexiuni deschise | Textul nu apare token cu token; ultimele caractere ale raportului pot veni în JSON-ul de polling | Dacă vrei previzualizarea textului în timp real (FastAPI are SSE nativ din 0.135) |

## 9. Probleme cunoscute și direcția propusă

| # | Problemă | Cerințe | Propunere | Efort |
|---|---|---|---|---|
| T1 | Generarea unei analize rulează în firul cererii HTTP: fără progres, fără anulare, pierdută la repornire | ANL-13, Q-06, OPS-06 | ✅ Job de analiză pe server, cu starea și rezultatul fiecărei etape salvate (§9.1) | M |
| T2 | Nimic comis din 2026-11-12: peste 110 fișiere modificate sau noi față de commit-ul de bază `d5d3553` | — | ✅ (23–27.11) commit-uri pe teme: `b624d21` (v3), `72c3fb3` (surse credibile), `145d851` (precizia tickerelor), `d5bd802` (amortizare, evaluare, momentum, sentiment), `f318e05` (profitul acționarilor) | S |
| T3 | O singură limită de timp pentru modelul local; nu se vede unde se duce timpul | ANL-14, D1 | ✅ Buget pe etape; răspuns în flux (streaming) de la LM Studio, cu token/s și etapa curentă salvate în progres. *(v2)* Streaming-ul e o condiție pentru anularea din T1: un apel fără flux nu poate fi oprit curat | M |
| T4 | Payload fără versiune; două vocabulare pentru chei | Q-10 | ✅ *(v6)* `payload_version: 3` cu chei în engleză peste tot, plus un singur adaptor care citește payload-urile vechi (`schema.upgrade_payload`, apelat din `store.load_payload`) | M |
| T5 | Module mari: `report.py` (826 de linii), `builder.py` (742), `analysis.html` (790) | Q-10 | (22.11, a doua tură) `pipeline.py` (opțiuni, fire de execuție, contextul cercetării), `evaluation.py`, `page_excerpt.py`, `health_scores.py`. ✅ (22.11) builder → `indicators.py`, `store.py`; report → `verified_data.py`, `report_normalize.py`; șablonul → `partials/analysis/*`. Împărțire fără schimbare de comportament (§9.2) | M |
| T6 | Cererile Gemini nu sunt numărate | ANL-15 | ✅ Contor zilnic în `settings_kv` (ziua după ora Pacificului), afișat în `/admin/status` și în bara de generare; oprire înainte de apel când s-a atins limita | S |
| T7 | Aplicația nu rulează continuu, deci datele au goluri | OPS-05, D4, SCR-06 | ◐ scriptul `scripts/install_autostart.ps1` există (nu e instalat). Sarcină în Task Scheduler la logare; goluri afișate pe dashboard | S |
| T8 | Excepțiile de strat de la §4 | — | ✅ (22.11) `rss_news.py` (Google News / Yahoo RSS) și `sec_client.py` în stratul de clienți. Parserul Google News mutat în `web_search`; `SecClient` mutat lângă ceilalți clienți | S |
| T9 | Fără backup automat | OPS-04 | ✅ Job zilnic: `VACUUM INTO data/backups/app_<data>.db`, păstrează ultimele 7 | S |
| T10 | Evaluarea scorului nu spune cât de sigură e și pune toate datele de captură la un loc | SCR-05, SCR-06 | ✅ *(v2)* Corelație pe fiecare dată, apoi medie și statistică t; perioade nesuprapuse (sau erori Newey-West); orizonturi +1…+30 de zile; control pentru randamentul anterior; prag pe perioade independente, nu pe zile | S |
| T11 | Cele două subsisteme nu se leagă | ANL-17, UI-05 | ✅ *(WP-09)* Biroul de teze (`/watchlist`) pune scorul, verdictul AI și alertele pe același rând. (22.11) Semnalul Reddit afișat în analiză; linkuri spre analiză din dashboard și din watchlist | S |
| T12 | *(v2)* Clasamentul recompensează trendul Reddit, pe care studiile îl asociază cu scăderi pe 1–20 de zile | SCR-07, D3 | ✅ Imediat, fără cod: ponderea trendului la 0 din `/settings`. Apoi avertismentul „hype risk” | S |
| T13 | *(v2)* RSS dă puține date, iar OAuth cere aprobarea Reddit | ING-02, ING-05, ING-06, D2 | ◐ (22.11) client ApeWisdom (`apewisdom.py`), capturi zilnice în `reddit_attention` (migrarea 0009), jobul `apewisdom`, candidați și trend din ApeWisdom (`reddit_attention.py`). ✅ (23.11) Arctic Shift: sursa live implicită (`reddit_arctic.py`) și importul istoric pe 2 ani (`reddit_history.py`, 445.975 de postări) cu backtestul lui (`history_backtest.py`: fără semnal). Client ApeWisdom (după verificarea termenilor); import Arctic Shift pentru backtestul istoric | M |
| T14 | *(v2)* Cifrele derivate le scrie modelul, iar verificatorul cere potrivire exactă | ANL-18, ANL-19, ANL-20, Q-01 | ◐ (22.11) cifrele cu ID (`facts.py`, `{F…}` în prompt și în raport) și repararea țintită (`repair.py`); netestate încă pe un model real. ◐ (22.11) setul de regresie: 10 tickere, `app/services/analysis/quality.py`, `python -m app.cli quality` și tabelul din `/admin/status`. ◐ verificatorul acceptă procentele calculabile și pragurile standard (v3); ID-urile pentru cifre, repararea țintită și setul de regresie lipsesc. ID-uri pentru toate cifrele calculate; verificator cu toleranțe; reparare țintită; set de regresie de ~10 tickere | M |
| T15 | *(v2)* Contextul mare face raportul local lent | ANL-21, D1 | ◐ (22.11) cache de pagini pe disc (`page_cache.py`, `data/cache/pages`, 7 zile), cel mult 10 știri fără duplicate de poveste. ◐ (22.11) paragrafele relevante din paginile citite (`relevant_excerpt`). Fragmente relevante din pagini, cache de pagini, știri limitate, raport pe secțiuni | M |
| T16 | *(v2)* Simbolurile ambigue și ETF-urile de indice intră în clasament | TKR-04, SCR-08 | ✅ $cashtag obligatoriu pentru simbolurile ambigue; SPY și ETF-urile de indice scoase; mențiuni anormale | S |

### 9.1 Ținta pentru generarea analizei (T1)

*(v3: implementată în `app/services/analysis/runs.py`, `progress.py` și `local_llm._chat_stream`. Diferențe față de
schiță: „Reia” repune în coadă aceeași rulare, nu una nouă; etapa de colectare nu se salvează, ci se reface, în ~15 s;
anularea în timpul procesării promptului e verificată pe un socket local, iar cu LM Studio real rămâne de confirmat.)*
*(v2: completată după cercetare.)* Tiparul e cel din LibreChat și Open WebUI: generarea trăiește pe server, independent de
conexiunea browserului, iar oprirea trece printr-un endpoint separat.

```
POST /api/analiza/<X>?provider=…   ──► rând nou în analysis_runs (status = queued) ──► răspuns imediat {run_id}
                                            │
coada de analize (1 fir: GPU-ul e unul singur)
   preluare: UPDATE analysis_runs SET status='running' WHERE id=? AND status='queued'
   etape: market → research ∥ web → report → save
   după fiecare etapă: rezultatul în run_stages; progress_json = {stage, started_at, elapsed_s, detail, tokens_per_s}
   cercetarea web: fiecare apel de unealtă salvat imediat; raportul: textul parțial salvat la 30–60 s
   toate apelurile către LM Studio în flux (stream=True)
   steagul de anulare (threading.Event): verificat între etape, înaintea fiecărei unelte și la fiecare fragment primit
                                            │
GET  /api/analiza/<X>/run          ──► {status, stage, elapsed_s, error, preview} (pagina îl citește la 2–5 s)
POST /api/analiza/<X>/run/cancel   ──► status = cancelling; închide fluxul către LM Studio
POST /api/analiza/<X>/run/resume   ──► rulează din nou doar etapele fără rezultat în run_stages
la pornire:  running → interrupted (cu buton de Reluare);  queued → repus automat în coadă
la oprire:   setează anularea, marchează running → interrupted, nu așteaptă firul
```

Statusuri: `queued`, `running`, `cancelling`, `cancelled`, `done`, `done_partial`, `failed`, `interrupted`.

Decizii pentru această țintă:

- **Tabel nou `analysis_runs`** (migrarea 0007) în loc de coloane noi în `company_analyses`. `company_analyses` rămâne doar
  cu snapshot-uri terminate, iar `analysis_runs` ține istoricul încercărilor: durata, eroarea, cine a scris raportul.
- **Fără Celery sau Redis.** Un `ThreadPoolExecutor(max_workers=1)` în proces e suficient pentru un singur utilizator. Starea stă
  în DB, deci o repornire o lasă vizibilă.
- **O singură coadă.** O generare cu Gemini poate aștepta după una locală. E acceptabil, pentru că le pornești tu, pe rând.
- **Tabel `run_stages`** *(v2)* (sau JSON pe etapă în `analysis_runs`): rezultatul fiecărei etape terminate. Reluarea sare
  peste ele, iar o etapă întreruptă se reia de la început. Așa lucrează și checkpoint-urile LangGraph, pașii DBOS și fișierele
  de etapă din STORM.
- **Streaming obligatoriu** *(v2)*. Firele Python nu pot fi oprite din afară, iar un apel fără flux de 20 de minute nu poate fi
  întrerupt. Utilizatorii LM Studio raportează că serverul oprește generarea când clientul închide fluxul („Client disconnected.
  Stopping generation…”), dar comportamentul nu e documentat oficial. **De testat o dată local**, inclusiv în timpul procesării
  promptului, înainte de primul token.
- **Trei niveluri de timp** *(v2)*. Timeout-urile httpx sunt pe operație, deci un flux care curge constant nu atinge niciodată o
  limită totală:
  1. timeout de citire, ca detector de blocaj (generos pentru primul token, pentru că procesarea promptului durează minute);
  2. termen pe etapă (D1), verificat în bucle;
  3. termen global pe rulare.
- **Expirarea bugetului nu e o eroare** *(v2)*. Cercetarea se oprește cu `research_truncated=true`, iar raportul se scrie cu ce
  s-a strâns. Un raport expirat se salvează ca `done_partial`; `max_tokens` se poate deriva din timpul rămas și din viteza măsurată.
- **Oprire curată** *(v2)*. `ThreadPoolExecutor` își așteaptă firele la ieșirea interpretorului, deci fără un handler de shutdown
  Ctrl+C sau `--reload` ar bloca aplicația până se termină generarea. Handler-ul de shutdown din FastAPI setează anularea și
  marchează rularea „întreruptă”. Un singur worker uvicorn.
- **SQLite** *(v2)*. Preluarea, anularea și recuperarea se fac printr-un singur `UPDATE ... WHERE status = ...` sau cu
  `BEGIN IMMEDIATE`, pentru că SQLite ignoră `busy_timeout` când o tranzacție de citire devine de scriere. `busy_timeout` de
  15–30 s. Sesiunile DB sunt scurte și nu rămân deschise peste un apel LLM.

### 9.2 Împărțirea modulelor (T5)

*(v3: făcut pe 22.11, fără nicio schimbare de test; paginile randate sunt identice înainte și după.)*

| Înainte | Acum |
|---|---|
| `analysis/report.py` (843) | `report.py` (369: prompturi, secțiunile de surse, scheme, apelurile local / Gemini), `verified_data.py` (332: blocul DATE VERIFICATE), `report_normalize.py` (197: aliasuri, calificative, citări) |
| `analysis/builder.py` (866) | `builder.py` (515: `generate_analysis`, `write_report`, opțiuni), `indicators.py` (291: realizat vs. estimat), `store.py` (cache, raportul anterior, refolosirea cercetării, salvarea) |
| `templates/analysis.html` (957) | `analysis.html` (330) + `partials/analysis/controls.html`, `report_top.html`, `market_data.html`, `script.html` |

Apelurile către modele (`run_report`, `run_report_local`) și `get_or_create_analysis` au rămas în modulele vechi,
pentru că testele le înlocuiesc acolo. Modulele vechi re-exportă numele mutate, deci importurile existente merg.

### 9.3 Ordinea propusă

| Etapă | Ce | De ce în ordinea asta |
|---|---|---|
| 0 | ✅ T2: commit-uri pe teme (23–27.11). Ponderile Reddit la 0, salvate în `/settings` (T12, SCR-09) | Lucrul are acum puncte de revenire. |
| 1 | ✅ T1 + T3 + T6 (22.11) | Generarea în fundal, bugetele de timp, anularea, contorul Gemini. |
| 2 | ✅ T10, T9, T12, T16, ANL-16 (22.11); rămân T13 (după D2) și T7 (D4) | Evaluarea semnalului e corectă; lipsesc datele: sursa Reddit și rularea continuă. |
| 3 | T4 + T5, apoi restul din T14 + T15 | Refactorizarea întâi, ca ID-urile cifrelor (T14) să intre direct în noul format de payload (T4). |
| 3b | ✅ T5, T8, T11 (22.11) | Împărțirea modulelor, straturile, legătura dintre subsisteme. |
| 4 | T4, restul din T14 + T15, T7 (după D4); ✅ T13 (23.11) | Formatul payload-ului, cifrele cu ID-uri, contextul mic. |
