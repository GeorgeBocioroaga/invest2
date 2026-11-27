# Invest2

Aplicație personală de cercetare a acțiunilor americane. Urmărește acțiunile discutate pe subreddit-urile de investiții
(arhiva Arctic Shift și ApeWisdom), le pune într-un clasament explicabil din datele analiștilor (yfinance) și momentumul
prețului, iar la cerere face analiza completă a unei companii, cu un raport scris de AI în care fiecare cifră e verificată.
**Nu este sfat financiar.**

Locația: `C:\Users\George\Python\invest2`; pagina: http://127.0.0.1:8000. Iconița „invest2” de pe desktop pornește
serverul (dacă nu rulează deja) și deschide pagina.

Documentație:
- [docs/CERINTE.md](docs/CERINTE.md): ce trebuie să facă aplicația, stadiul fiecărei cerințe, deciziile deschise;
- [docs/ARHITECTURA.md](docs/ARHITECTURA.md): componente, fluxuri, date, decizii de arhitectură, probleme cunoscute și direcția propusă;
- [DESPRE_APLICATIE.md](DESPRE_APLICATIE.md): funcționarea în detaliu (algoritm, pipeline, limitări);
- [docs/PROMPT_APLICATIE.md](docs/PROMPT_APLICATIE.md): cerințele într-un singur prompt în engleză, de dat unui alt chat AI;
- [reports/Metode folosite de aplicații similare.md](<reports/Metode folosite de aplicații similare.md>): ce fac aplicațiile și studiile similare și ce ar trebui schimbat în invest2 (notele sursă în `research_notes/`).

**Limba**: interfața, prompturile AI și rapoartele sunt în engleză (limba principală). Din antet, butoanele **EN / RO**
comută interfața în română (alegerea rămâne într-un cookie); raportul de analist, analiza de sector, notele de
cercetare și rezumatele Reddit se scriu în limba aleasă în momentul generării. Traducerile românești stau în
`app/locales/ro/*.json` (text englez → text românesc); un text fără traducere apare în engleză. Limba implicită:
`DEFAULT_LANGUAGE=en` în `.env`.

## Pornire rapidă

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # apoi completează ce ai nevoie
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- UI: http://127.0.0.1:8000 · Admin/joburi: http://127.0.0.1:8000/admin/status
- Pe PC-ul tău (Python din Microsoft Store, fără venv): iconița de pe desktop sau `scripts\start_invest2.ps1` pornește
  serverul ascuns, cu jurnalul în `data\server.log`; `scripts\stop_invest2.ps1` îl oprește.
- Health: `/health` · Metrics Prometheus: `/metrics`

La pornire, scheduler-ul rulează imediat joburile întârziate (ingestie Reddit, ApeWisdom, ranking,
fundamentale și prețurile zilnice, earnings, backtest, backup), apoi la intervalele din `.env`.

## Comenzi manuale

```powershell
python -m app.cli reddit          # ingestie + extragere tickere + agregate
python -m app.cli apewisdom       # mențiunile ApeWisdom din ultimele 24 h
python -m app.cli ranking
python -m app.cli fundamentals    # re-validare tickere suspecte + fundamentale + prețurile zilnice (momentum)
python -m app.cli earnings        # calendarul de raportări al watchlist-ului
python -m app.cli backtest        # captura semnalelor + randamentele
python -m app.cli backup          # copia bazei de date
python -m app.cli revalidate      # re-verifică tickerele fără nume de companie (--all = toate)
python -m app.cli rescore-sentiment   # recalculează sentimentul mențiunilor (--days N = doar ultimele N zile)
python -m app.cli show-config
python -m app.cli quality         # cifrele verzi / albastre / roșii ale rapoartelor de referință (fără rețea)
python -m app.cli ticker-precision    # precizia extragerii tickerelor pe setul etichetat (TKR-03)
python -m app.cli sentiment-eval      # metodele de sentiment pe mențiunile etichetate (SEN-03)
python -m app.cli price-factors       # backtestul factorilor de preț (momentum, maxim 52 săpt.)
python -m app.cli reddit-history      # importul istoric Arctic Shift + backtestul istoric (durează ore)
```

Sau din UI, butonul „Rulează acum” din `/admin/status`, sau HTTP:
`Invoke-RestMethod -Method Post http://127.0.0.1:8000/admin/ranking/now`

## Analiză companie (`/analiza/<TICKER>`)

Introduci un ticker și apeși „Generează" (Gemini: 1–2 min; modelul local: 6–60+ min). Generarea rulează în fundal, cu
progres pe etape, anulare și reluare; rezultatul se păstrează 24h (`ANALYSIS_CACHE_HOURS`). Pagina conține:

- **Raport de analist** (sus): verdict pe 3 axe (evaluare / momentum / încredere în date), rezumat,
  interpretarea indicatorilor, catalizatori recenți, „de urmărit" măsurabil (indicator + prag + când),
  discrepanțe. Modelul (local sau Gemini) primește un bloc **DATE VERIFICATE** (yfinance + SEC: evaluare, marje, datorii,
  istoric surprize, estimări, **revizii ale estimărilor**, ținte analiști și **competitorii din aceeași industrie
  cu mediana lor**) și caută pe web doar informații calitative. Fiecare cifră din raport e **verificată automat**
  față de aceste date, după tip și semn: verde = există în date, albastru = în textul surselor, roșu = nu (web,
  calcul nearătat sau semn greșit). Sursele primare SEC: **[S1]** comunicatul de rezultate (8-K sau, la emitenții
  străini precum TSMC, ASML, ARM, Nebius, 6-K) și **[S2]** extrasul din ultimul 10-Q / 10-K / 20-F (MD&A, RPO /
  backlog, durata de viață a serverelor). Seriile SEC în EUR / TWD nu se amestecă cu cele în dolari.
- **Estimări viitoare**: EPS și venituri de consens pentru trimestrul curent, următorul și anii fiscali curent/următor,
  cu interval min–max, **revizii** față de acum 30 / 90 de zile (↑/↓), **dispersia** estimărilor și creșterea vs. S&P 500.
- **Price target-uri ale analiștilor**: consensul (min / medie / mediană / max vs. preț), graficul **ținte vs. preț pe
  12 luni** și tabelul ultimelor acțiuni, fiecare cu **data și ora**, firma, ratingul vechi → nou, ținta veche → nouă,
  modificarea și potențialul față de preț (sursa: istoricul Yahoo Finance prin yfinance); tendința recomandărilor pe 4 luni.
- **Analiza bilanțului**: indicatori pe 4 ani fiscali (lichiditate, îndatorare, rentabilitate/ROIC, ciclul de conversie
  a numerarului, calitatea profitului — acumulări Sloan, conversia în FCF, compensații în acțiuni —, diluare,
  răscumpărări), bilanțul pe ultimele trimestre și scorurile **Piotroski F** (9 criterii), **Altman Z / Z''** și
  **Beneish M**, fiecare cu criteriile explicate.
- **Reacții și creșterea inclusă în preț**: mișcarea prețului (față de S&P 500) după ultimele 8 raportări și creșterea
  anuală a fluxului de numerar pe care o presupune prețul de azi (DCF invers, pe ultimele 4 trimestre și pe ultimul an
  fiscal).
- **Investiții și amortizare** (argumentul lui Michael Burry despre serverele AI): investițiile față de venituri, fluxul
  operațional și amortizare, durata de viață implicită a activelor, duratele declarate de companii și un scenariu cu
  serverele amortizate în 3 ani.
- **Profitul acționarilor și răscumpărările** (al doilea argument al lui Burry): cât din răscumpărări doar compensează
  acțiunile date angajaților, cât costă acestea la prețul pieței și cât din fluxul de numerar liber rămâne acționarilor.
- **Tranzacțiile insiderilor**: din formularele **SEC Form 4** din ultimele 12 luni (Yahoo doar ca rezervă) — fiecare
  cumpărare / vânzare pe piață cu data, insiderul și funcția, prețul mediu și intervalul, valoarea, **% din deținere**
  și dacă a fost făcută printr-un **plan 10b5-1** (programată dinainte); separat acordările, exercitările, reținerile
  pentru taxe și donațiile. Sumar pe 90 de zile / 12 luni și observații: cumpărare în grup (≥ 3 insideri în 30 de zile),
  cumpărări ale conducerii executive, vânzări fără plan, vânzări de peste 20% din deținere.
- **Deținători instituționali și fonduri**: structura acționariatului (instituții / insideri / restul), numărul de
  instituții și cele mai mari 10 instituții și 10 fonduri (raportările 13F / N-PORT), cu data raportului și schimbarea
  poziției față de raportul anterior.
- **Grafice realizat vs. estimat** pe 8 trimestre raportate + 4 viitoare: EPS ajustat, venituri,
  OCF, marjă brută și un KPI de sector ales de Gemini (ex. venituri AI). Sub fiecare trimestru:
  surpriza față de consens (verde/roșu), „Est." pentru viitor. La marje surpriza e în puncte procentuale.
- **Puncte Forte și Avantaje Competitive** (3, fiecare cu dovadă) lângă **Zone Vulnerabile și Indicatori
  de Risc în Viitor** (3, fiecare cu indicatorul de urmărit) — din raport.
- **Profil** (puncte cheie cu surse), **știri** (Google News + Yahoo Finance RSS, sursele majore primele),
  **filing-uri SEC** recente.

Proveniența estimărilor e afișată pe fiecare bară:

| Culoare | Sursă | Încredere |
|---|---|---|
| gri | consens yfinance (EPS istoric, EPS/venituri pentru următoarele 2 trimestre) | mare |
| mov | Gemini cu Google Search (consens venituri istoric, ghidaje, KPI sector) | de verificat |
| gri punctat | derivat din estimarea anuală de consens (trimestrele +3/+4) | aproximare |

Surse: yfinance (+`lxml`), SEC EDGAR (`SEC_CONTACT_EMAIL`), Google News/Yahoo RSS și Gemini doar pentru ce nu oferă
librăriile. La prima analiză se fac 3 apeluri cu căutare (în paralel); apoi, cât timp nu s-a raportat alt trimestru,
cercetarea web (consens istoric, KPI sector, profil) se refolosește (cel mult `ANALYSIS_RESEARCH_CACHE_DAYS` = 30 de zile)
și o regenerare face **un singur apel**, pentru raport. JSON-ul stricat se repară local (`json-repair`), fără alt apel.
Fără `GEMINI_API_KEY` pagina merge cu datele structurate.

**Raport scris local (LM Studio)**: cu `REPORT_PROVIDER=auto` (implicit), dacă serverul LM Studio e pornit și are un
model încărcat, raportul e scris pe PC, fără tokeni Gemini; altfel (sau dacă modelul local eșuează) îl scrie Gemini.
Modelul local primește aceleași date verificate, comunicatul de rezultate din SEC [S1], extrasul raportului periodic
[S2] și știrile RSS, scrie raportul în 3 pase care refolosesc același început de conversație (`LOCAL_LLM_SECTIONED`;
fiecare pasă e un punct de reluare), iar implicit
**caută singur pe internet** înainte (căutare web și de știri + citirea paginilor, fără cheie API; `LOCAL_LLM_WEB`).
Implicit „gândește" înainte (`LOCAL_LLM_REASONING=medium`): pe AVGO, cu Qwen3.8-27B pe o placă de 16 GB, raportul a
durat 20–31 min și a avut 46–50 de cifre verificate (fără gândire: ~6 min, 24); căutarea pe internet adaugă 5–15 min.
Căutările, știrile și cercetarea Gemini trec prin lista surselor credibile în engleză (`credible_sources.py`: surse
primare, presă financiară, publicații de specialitate); site-urile blocate sunt eliminate.

În pagina de analiză alegi, la fiecare generare, **cine scrie raportul** (automat / model local / Gemini), dacă modelul
local caută pe internet și **profilul de sector** (detectat automat; profilurile AI: cipuri, echipamente,
infrastructură data center, hyperscaleri, software). Profilul dă temele obligatorii ale raportului (secțiunea
„Analiză de sector"), KPI-urile, riscurile tipice, căutările standard și sursele de specialitate. Detalii și setări în
DESPRE_APLICATIE.md.

Butonul **Pornește modelul local** din meniul lateral pornește LM Studio și încarcă modelul (prin comanda `lms`); un
raport cu „Model local” ales îl pornește singur (`LOCAL_LLM_AUTOSTART`), iar modelul se descarcă după 60 de minute
nefolosit (`LOCAL_LLM_IDLE_MINUTES`), ca placa video să fie liberă. Manual:

```powershell
lms server start
lms load qwen/qwen3.8-27b --context-length 32768
lms unload --all   # eliberează placa video
```

Limitele Gemini (`app/services/gemini_client.py`): la limita **pe minut** (cereri sau tokeni) și la supraîncărcare (503)
aplicația așteaptă cât indică Google și reîncearcă automat; la limita **zilnică** se oprește imediat și spune
că se resetează la miezul nopții (ora Pacificului). Dacă Gemini schimbă structura răspunsului, un apel scurt fără
căutare, cu schemă JSON impusă, o aduce la formatul așteptat. Dacă raportul nou nu se poate genera (ex. limita
zilnică), pagina arată ultimul raport din ultimele 30 de zile, marcat cu data lui și verificat față de datele de atunci.

## Sursa de date Reddit

| `REDDIT_MODE` | Ce primești |
|---|---|
| `auto` (implicit) | `oauth` dacă există `REDDIT_CLIENT_ID`/`SECRET`, altfel `arctic` |
| `arctic` | Arhiva Arctic Shift (`reddit_arctic.py`): postările noi și cele mai noi comentarii, preluate la câteva secunde după publicare, fără cele șterse de moderatori; fără voturi (factorul de calitate e neutru) |
| `oauth` | API oficial: scor + nr. comentarii per postare, arborele de comentarii al celor mai discutate postări |
| `rss` | Feed-uri publice: postări + cele mai noi comentarii; blocate de Reddit din 15.11.2026 |
| `public_json` | Endpoint-urile `.json` publice — blocate de Reddit (403); la primul 403 trece pe RSS |

Sursa se alege și din `/settings`. Atenția pe tot Reddit-ul vine separat, de la ApeWisdom (jobul `apewisdom`). Dacă alegi
RSS: 6,5 s între cereri și oprire după 3 răspunsuri 429 consecutive.

## Teste

```powershell
python -m pytest -q
```

Testele nu fac apeluri de rețea (yfinance, Reddit, SEC și Gemini sunt înlocuite cu fake-uri) și nu pornesc LM Studio.
Sunt 689 și trec toate înainte de fiecare commit.

## Structură

```
app/
  main.py                 FastAPI + lifespan (init DB, scheduler)
  cli.py                  comenzi manuale
  core/                   config (.env), logging JSON, metrici Prometheus
  db/                     modele ORM, sesiune SQLite (WAL), kv.py (tabela settings_kv)
  services/
    reddit_client.py      JSON public + OAuth, parsere postări/comentarii
    reddit_rss.py         feed-uri RSS postări + comentarii
    reddit_arctic.py      sursa Reddit implicită: postările noi și comentariile din arhiva Arctic Shift
    reddit_ingest.py      orchestrare ingestie pe moduri
    ticker_extractor.py   extragere simboluri ($cashtag / bursă / majuscule)
    ticker_precision.py   precizia extragerii pe mențiunile etichetate (TKR-03)
    sentiment_eval.py     metodele de sentiment pe mențiunile etichetate (SEN-03)
    ticker_validator.py   validare yfinance + cache în tabela tickers
    sentiment.py          VADER + lexicon WSB, mediat cu FinTwitBERT (local, CPU); sentiment per ticker
    aggregations.py       mențiuni + agregate zilnice
    reddit_scoring.py     trend / burst / calitate / diversitate / sentiment
    future_scoring.py     Future Score din date analyst
    ranking.py            scor total + penalizări
    hype.py               avertismentul „hype risk” (vârf de atenție + companie mică / creștere recentă)
    finance_provider.py   yfinance cu cache (info, fundamentale, earnings, prețuri)
    runtime_settings.py   setările editabile din UI (o singură sursă)
    backtest.py           randamente la +1…+30 zile (captură, rezultate, performanța pe quartile)
    evaluation.py         evaluarea pe date: IC, perioade independente, verdict, IC pe orizonturi
    backup.py             copia zilnică a bazei de date (VACUUM INTO)
    gemini_quota.py       contorul zilnic de cereri Gemini
    rss_news.py           feed-uri RSS de știri (Google News, Yahoo), parsate
    sec_client.py         clientul HTTP SEC EDGAR (ritm, User-Agent, ticker → CIK)
    page_cache.py         cache pe disc pentru paginile citite de modelul local (data/cache/pages)
    coverage.py           acoperirea datelor pe zile (postări, capturi ApeWisdom, capturi de scor) și golurile
    apewisdom.py          clientul ApeWisdom: mențiunile pe ticker din ultimele 24 h, în subredditurile de acțiuni
    arctic_shift.py       clientul Arctic Shift (arhiva Reddit): pagini de titluri, cu ritm și așteptare la refuz
    reddit_history.py     importul istoric (totaluri zilnice pe subreddit și simbol, reluabil) și prețurile zilnice
    history_backtest.py   backtestul istoric: atenția, atenția anormală și tonul față de randamentele următoare
    price_factors.py      backtestul factorilor de preț pe 10 ani (momentum, maxim 52 săpt., revenire, volatilitate)
    momentum.py           componenta momentum a scorului (percentile) și prețurile zilnice ținute la zi
    lmstudio_control.py   butonul „Pornește modelul local”: serverul LM Studio și modelul, prin comanda lms
    reddit_attention.py   capturile zilnice ApeWisdom: filtrarea simbolurilor, salvarea, statisticile pentru scor
    movers.py             schimbările de scor pe 24 h (doar față de o captură de cel mult 3 ferestre)
    gemini_summarizer.py
    local_llm.py          model local prin LM Studio (API compatibil OpenAI): chat, unelte, JSON impus
    llm_provider.py       protocolul LLMProvider: LocalOpenAIProvider și GeminiProvider (cheia și modelul din setări)
    web_search.py         căutare web / știri fără cheie (ddgs) + citirea paginilor (trafilatura)
    analysis/             /analiza: quarters, market_data (yfinance), sec_edgar, news,
                          research (Gemini + Google Search), report (date verificate + raport),
                          verify + verify_numbers (verificarea cifrelor, cu tip și semn), analysts (price target-uri), financial_health (bilanț + scoruri),
                          insiders + form4 (SEC Form 4), holders (deținători 13F), builder (asamblare + cache),
                          pipeline (opțiunile generării, fire de execuție, contextul cercetării),
                          sectors (profiluri de sector), earnings_release (comunicatul 8-K / 6-K, [S1]),
                          sec_filings_text (extrasul [S2] din 10-Q / 10-K / 20-F), primary_sources (id-urile S1 / S2),
                          schema (payload v3 și adaptorul pentru analizele vechi),
                          report_writer (lanțul de furnizori), report_sectioned (raportul local în 3 pase),
                          report_prompts (prompturi și scheme), watch (predicatele „de urmărit"),
                          web_research (cercetarea pe internet a modelului local),
                          valuation_signals (reacția la raportări, creșterea inclusă în preț — DCF invers),
                          capex_depreciation (investiții vs. amortizare, durata de viață implicită, scenariul pe 3 ani),
                          owner_earnings (răscumpărări vs. acțiunile date angajaților, profitul rămas acționarilor),
                          credible_sources (lista surselor credibile în engleză: primare, presă, de sector, blocate),
                          runs + run_context + progress (generarea în fundal: coadă, etape, anulare, reluare),
                          diff (ce s-a schimbat față de raportul anterior), indicators (realizat vs. estimat),
                          store (cache, raportul anterior), verified_data (blocul DATE VERIFICATE),
                          report_normalize (normalizarea răspunsului modelului),
                          quality (cifre verzi / albastre / roșii pe setul de referință, poarta eliminatorie),
                          facts + facts_extra (registrul de cifre calculate de aplicație, citate ca {F…}),
                          repair (rescrierea frazelor cu cifre roșii), page_excerpt (paragrafele relevante),
                          health_scores (Piotroski, Altman, Beneish)
  tasks/jobs.py           registrul joburilor (lock + ultima rulare)
  tasks/scheduler.py      APScheduler, câte un job odată
  web/queries.py          interogări pentru pagini
  web/charts.py           grafice SVG realizat vs. estimat
  web/analysis_views.py   payload-ul unei analize → ce arată pagina (fără DB, fără rețea)
  web/dashboard_views.py  compania selectată pe clasament: scor și ponderi, atenție, analiști, raportul marcat
  web/static/css/console.css  interfața „consolă”: tokeni, meniul lateral, componente, clasamentul
  web/static/js/shell.js  starea datelor din meniul lateral, meniul pe telefon, scurtăturile g + literă
  web/routes/             câte un router pe pagină + admin
alembic/                  migrări schemă
eval/                     seturi etichetate manual: ticker_precision.jsonl (200 de mențiuni, TKR-03),
                          sentiment_labels.jsonl (95 de mențiuni, SEN-03)
scripts/                  start_invest2.ps1 / stop_invest2.ps1 (pornire ascunsă + browser / oprire),
                          arctic_import.py + after_arctic_import.ps1 (importul istoric în fundal, apoi backtestul),
                          create_desktop_shortcut.ps1 (iconița de pe desktop), make_icon.py (iconița),
                          install_autostart.ps1 / uninstall_autostart.ps1 (pornire la logare, Task Scheduler)
docs/CERINTE.md           cerințe (ID, prioritate, stare) și decizii deschise
docs/ARHITECTURA.md       arhitectura actuală și direcția propusă
docs/arhiva/              documente vechi (hartă cod, prompturi, pachetul de îmbunătățiri din iunie)
```
