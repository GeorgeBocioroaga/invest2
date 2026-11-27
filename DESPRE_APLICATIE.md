# Invest2 — Documentație completă

> Aplicație personală de investment intelligence — semnal Reddit, fundamentale forward-looking, momentum și analiza companiilor
> Ultima actualizare: 2026-11-27 (Arctic Shift live și istoric, momentumul în scor, surse credibile, reacții și DCF invers,
> investiții și amortizare, profitul acționarilor, pornirea și oprirea automată a modelului local)

---

## Ce face aplicația

Invest2 scanează subreddit-uri de investiții, extrage acțiunile discutate în postări **și
comentarii**, le analizează cu date analyst forward-looking (prețuri țintă, creștere EPS,
consens) și produce un ranking orientat spre viitor.

**Premisa**: „Când cumperi o acțiune, cumperi rezultatele ei VIITOARE, nu trecutul."
Fundamentalele backward-looking (PE trailing, ROE) se afișează, dar nu intră în scor. Excepția e momentumul prețului,
care intră din 24.11, pentru că backtestul pe 9 ani îl susține; mențiunile și tonul de pe Reddit au pondere 0, pentru că
backtestul pe doi ani de arhivă n-a găsit semnal în ele (vezi „Ponderi implicite”). Reddit-ul alege doar candidații.

La cerere, `/analiza/<SIMBOL>` face analiza completă a unei companii: date verificate (yfinance + SEC), calcule ale
aplicației (bilanț, reacții la raportări, DCF invers, investiții și amortizare, profitul acționarilor) și un raport
scris de AI (model local sau Gemini) în care fiecare cifră e verificată (vezi „Analiză companie”).

---

## Stack tehnic

- **Backend**: FastAPI + Uvicorn
- **Baza de date**: SQLite (WAL), SQLAlchemy 2, Alembic (11 migrări; coloanele noi nule se adaugă și automat la pornire)
- **Scheduler**: APScheduler — joburi rulate pe rând, cu lock și istoric în `settings_kv`
- **Date financiare**: yfinance (fără API key), cu cache în memorie (1h) și în DB (24h)
- **Reddit**: arhiva Arctic Shift (implicit), API oficial OAuth (opțional) sau feed-uri RSS publice (blocate)
- **NLP**: VADER + lexicon WSB, mediat cu FinTwitBERT (model HF local, CPU) — sentiment calculat per ticker
- **Prețuri zilnice**: yfinance, în tabela `daily_prices` (momentumul și backtesturile)
- **AI**: Google Gemini (REST, model din `GEMINI_MODEL`) pentru cercetare, rapoarte și rezumatul discuțiilor; un model
  local prin LM Studio (API compatibil OpenAI, `LOCAL_LLM_*`) pentru rapoarte și cercetarea pe internet
- **Frontend**: Jinja2 + Vanilla JS + Canvas
- **Observabilitate**: `/health`, `/metrics` (Prometheus), logging JSON, `/admin/status`

---

## Algoritmul de scoring

### Future Score (0–100)

| Componentă | Pondere | Sursă | Interpretare |
|---|---|---|---|
| Upside analist | 35% | target_price / current_price − 1 | −20%→0, +40%→100 |
| Creștere EPS | 25% | earningsGrowth | −30%→0, +50%→100 |
| Creștere venituri | 15% | revenueGrowth | −15%→0, +35%→100 |
| Consens analiști | 15% | recommendationMean (1=Strong Buy, 5=Sell) | inversat liniar |
| PEG Ratio | 10% | pegRatio | <0.5→100, 1.0→70, 2.0→40, 3+→10 |

Componentele lipsă sunt sărite, iar ponderile rămase se renormalizează.
`weight_coverage` (0–1) spune cât din ponderea nominală are date reale.

### Reddit Score — fereastră de 7 zile

**Trend** (0–100):
- bază logaritmică: `log1p(mențiuni_7z) / log1p(100) × 100`
- × **burst** (z-score al mențiunilor din ultimele 24h față de istoricul zilnic), clamp [0.5, 2.0]
- × **calitate** `0.6 + 0.4 × medie(calitate)` — doar dacă sursa dă scoruri (OAuth); la RSS e neutru
- × **diversitate** `0.5 + 0.5 × autori_unici / mențiuni_cu_autor` (anti-pump), pe toată fereastra

**Sentiment** (0–100):
- per mențiune: **media dintre VADER și FinTwitBERT** (`SENTIMENT_MODEL=ensemble`, implicit).
  VADER măsoară tonul cuvintelor. FinTwitBERT e un model mic de pe Hugging Face, antrenat pe
  tweet-uri financiare, care rulează local pe CPU. El clasifică poziția autorului pe fiecare frază
  (p(bullish) − p(bearish), mediat pe frazele textului), așa că „am deschis short pe SOXX" și
  „Time to exit TSLA?" ies negative, deși VADER le dă scor pozitiv.
  Testul din 2026-11-15, pe 63 de mențiuni etichetate manual:
  - doar VADER: 21/26 bullish și 4/7 bearish prinse;
  - media VADER + FinTwitBERT: 23/26 bullish și 6/7 bearish prinse.
  FinBERT și FinSense (antrenate pe știri) au dat aproape tot „neutru" pe Reddit.
  Setul e în `eval/sentiment_labels.jsonl`; `python -m app.cli sentiment-eval` reface comparația (Spearman: VADER
  0,36, media 0,39). Tot acolo se vede un defect al mediei: din 30 de mențiuni neutre doar una rămâne între ±0,05
  (VADER: 10), adică media împinge textele neutre (liste de poziții, întrebări) spre pozitiv.
  Fără torch/transformers revine automat la VADER (`SENTIMENT_MODEL=vader` îl oprește explicit).
- ambele metode folosesc doar **frazele care menționează tickerul** când textul are mai multe tickere
  („NVDA zboară, INTC e un dezastru" nu mai dă același scor ambelor)
- după schimbarea metodei: `python -m app.cli rescore-sentiment` recalculează mențiunile existente
  (curăță și HTML-ul brut din postările vechi, salvate înainte de 2026-11-12)
- medie pe 7 zile, ponderată cu calitatea când există
- **micșorată spre neutru** cu puține mențiuni: `medie × n / (n + 2)` — o singură postare
  entuziastă nu mai dă scor 90
- 50 (neutru) dacă nu există date

**Arctic Shift live** (din 23.11): în locul feed-urilor RSS, pe care Reddit le blochează din 15.11.2026, jobul Reddit
citește arhiva Arctic Shift, care preia postările și comentariile la câteva secunde după publicare (`reddit_arctic.py`).
La fiecare rulare (30 de minute), pe subreddit: postările noi de la oprirea precedentă (prima dată ultimele 7 zile),
fără cele șterse de moderatori sau de filtrul de spam al Reddit (~un sfert în r/wallstreetbets), și cele mai noi
300 de comentarii din ultimele 24 h, la postările pe care aplicația le are (fără AutoModerator). Ultima oră se
recitește, pentru ce ajunge în arhivă cu întârziere. Voturile rămân necunoscute: arhiva le înregistrează la câteva
secunde după publicare (aproape mereu 0 sau 1), deci calitatea nu se aplică, ca la RSS. Sursa se schimbă din
`/settings` (Arhiva Arctic Shift / OAuth / JSON public / RSS).

**ApeWisdom** (decizia D2, ING-05): Reddit refuză tot mai des feed-urile RSS (429), așa că atenția vine și de la
ApeWisdom, care scanează de două ori pe oră r/wallstreetbets, r/stocks, r/investing, r/options și alte subreddituri
de acțiuni (postări și comentarii) și numără tickerele. Jobul `apewisdom` (la 30 de minute) ia primele 200 de tickere
(`APEWISDOM_PAGES=2`) și salvează, o dată pe zi și simbol, mențiunile din ultimele 24 h, voturile, rangul și cifrele
de acum 24 h (tabela `reddit_attention`). ApeWisdom numără orice cuvânt scris cu majuscule care e și simbol, deci
aplicația aplică regulile ei: cuvintele din listele de excludere (IT, NOW, ALL, YOU) se elimină, la fel simbolurile de
1–2 litere care pe Reddit înseamnă altceva (ET = Eastern Time, MA = medie mobilă, ES = futures S&P), în afara celor
aproape mereu folosite pentru acțiune (MU, KO, GE, GM, HD…) și a celor din watchlist. Simbolurile noi se validează cu
yfinance, câte 15 pe rulare. Folosire:
- tickerele din primele 100 (`APEWISDOM_TOP_RANK`) devin candidați pentru clasament;
- când ApeWisdom vede mai multe mențiuni pe 7 zile decât postările citite de aplicație, trendul se calculează din el
  (scară logaritmică pe `APEWISDOM_TREND_SCALE` = 2.000 de mențiuni în 7 zile, × burst față de zilele anterioare),
  la fel „hype risk” și atenția față de media pe 30 de zile; sentimentul vine tot din textele citite de aplicație;
- dashboard-ul are coloana „Reddit 24h” și filtrul de sursă `apewisdom`; pagina de ticker și analiza arată
  „ApeWisdom: 34 mențiuni în 24 h (−69% față de ziua anterioară) · #6 · 207 voturi”; acoperirea datelor are un rând
  pentru capturile ApeWisdom.
API-ul e public și documentat (https://apewisdom.io/api/), fără cheie; termeni sau limite nu sunt publicate, deci
aplicația cere puțin: 2 pagini la 30 de minute, cu pauză între ele și un User-Agent cinstit.

**Indicatori de atenție** (SCR-08, afișați separat, nu intră în scor): mențiunile din ultimele 7 zile față de media
zilnică a tickerului din cele 30 de zile dinainte („2,5× atenția obișnuită”), numărată doar pe zilele în care
aplicația a strâns postări (o zi cu aplicația oprită nu e o zi cu zero mențiuni; sub 5 mențiuni în bază nu se
calculează), și câte mențiuni vorbesc de „calls” / „puts” (doar formele de plural și „call/put options”, „leaps”,
pentru că „put” și „call” singure sunt verbe). Apar pe pagina de ticker și sub numele companiei în analiză.

### Scor total

```
ponderi efective = ponderi × [1, 1, acoperire_future], renormalizate la 1
total = Σ ponderi_efective × componente − penalizări
```

Penalizări:
- `low_mentions`: liniar, după mențiunile din 7 zile (`penalty × (1 − n/prag)`)
- `microcap`: fix, dacă market cap < prag
- `low_data`: proporțional cu datele analyst lipsă

Ponderile, pragul microcap și sortările Reddit se modifică din `/settings`
(salvate în `settings_kv`, suprascriu `.env`).

**Ponderi implicite (din 2026-11-24): Future 0,5, Momentum 0,5, trend 0, sentiment 0.** De ce:
- **Reddit nu prezice randamentele.** Backtestul istoric (446.000 de titluri, 100 de săptămâni, 161 de acțiuni) a dat
  corelații de ~0 pentru atenție, atenția anormală și ton, la 5 și 20 de ședințe (t ≤ 1). Clasamentul rămâne un
  „radar de atenție”: apar acțiunile discutate, ordonate după fundamentale și momentum.
- **Momentumul prețului prezice.** Backtestul factorilor de preț (`python -m app.cli price-factors`, 474 de
  săptămâni, 2017–2026, aceleași acțiuni): momentumul pe 12 luni fără ultima lună (IC +0,052 la 20 de ședințe,
  t 2,9) și prețul față de maximul pe 52 de săptămâni (IC +0,049, t 2,2), cu același semn în ambele jumătăți ale
  perioadei; cincimea cu cel mai bun momentum a bătut-o pe cea mai slabă cu ~1,9% pe 20 de ședințe. Revenirea pe o
  lună și volatilitatea nu au arătat nimic. Limită: acțiunile sunt cele discutate azi pe Reddit (înclină spre
  câștigătoare care încă există), deci mărimea efectului poate fi umflată.
- **Future Score** (analiștii) nu are istoric gratuit; se măsoară live pe `/performance`. Până atunci 50/50.
Dacă `.env` fixează alte ponderi, ele au prioritate; `/settings` le schimbă pe toate (cheia `momentum` în JSON).

**Momentum** (0–100, `momentum.py`): pentru fiecare acțiune, percentila între acțiunile clasate în aceeași rulare
pentru momentumul pe 12 luni (fără ultima lună) și pentru prețul față de maximul pe 52 de săptămâni, mediate (sub un
an de prețuri: momentumul pe 6 luni). Fără ~6 luni de prețuri (listare recentă) scorul e necunoscut și contează
mijlocul neutru, 50 — altfel ponderea s-ar muta la Future Score (des 95–100) și listările noi ar urca în vârf.
Prețurile zilnice (`daily_prices`) le aduce la zi jobul `fundamentals` (zilnic, o descărcare yfinance la 40 de
simboluri); clasamentul doar le citește.

**Avertismentul „hype risk”** (doar afișat, nu schimbă scorul) apare pe dashboard și pe pagina de ticker când:
- mențiunile din ultimele 24h sunt ≥ 3× media zilnică din cele 7 zile anterioare (sau burst ≥ 1,5), cu cel puțin 5 mențiuni;
- **și** compania e mică (< $10B) **sau** prețul a crescut cu ≥ 10% în ultimele 5–20 de zile (din snapshot-urile zilnice).

---

## Extragerea tickerelor

| Tip | Exemplu | Regula |
|---|---|---|
| `exchange` | `NYSE:IBM` | acceptat după validare |
| `cashtag` | `$NVDA`, `$f` | acceptat după validare (și 1 literă, și litere mici) |
| `plain` | `NVDA` | doar dacă nu e acronim/cuvânt ambiguu (NOW, ALL, IRA, EV, DYOR, CAPE, WISH…; „SI” = short interest; SBC = compensare în acțiuni; ES = futures; BYD, CATL = companiile chineze; BNY = banca, cu tickerul BK); „MA” nu după un număr / „day” / „the” (media mobilă); „CL” nu înainte de „A/B/C” (clasa de acțiuni); simbolurile din 2 litere doar pentru companii > $10B; ETF-urile doar dacă sunt populare (SPY, VTI, SCHD…) |
| `shout` | `WHY I'M BUYING NVDA` | majuscule într-o frază „strigată": doar tickere deja confirmate, fără apel de rețea |

Un sufix de bursă străină (`$WES.AX`, `RRU.DE`, `SHOP.TO`) nu e tickerul american; o literă după punct e clasa
(`BRK.B`). O contracție după cashtag (`$py'd` = paid) e cuvânt; posesivul (`$NVDA's`) rămâne.

**Precizia măsurată** (TKR-03): `eval/ticker_precision.jsonl` are 200 de mențiuni acceptate de aplicație
(16–23.11, alese pe tipuri) etichetate manual. Erau corecte 94,6% (ponderat: majusculele simple sunt ~90% din
mențiuni). Regulile de mai sus au venit din cele 12 greșeli; pe același set ajung la 99,9%, fără niciun ticker real
pierdut — o cifră optimistă, pentru că regulile vin din aceste exemple. `python -m app.cli ticker-precision` reface
măsurătoarea după orice schimbare de reguli; un test o verifică la fiecare rulare.

**Validare** (yfinance, cache în tabela `tickers`): EQUITY sau ETF, bursă americană majoră
(NYSE, Nasdaq, NYSE American, Arca, Cboe), preț ≥ $0.50, market cap ≥ $50M.
Validele se re-verifică după 24h, invalidele după 30 de zile; o eroare de rețea nu
marchează un simbol ca invalid.

ETF-urile pe indici largi (SPY, VOO, QQQ, IWM, TQQQ…) sunt extrase, dar nu intră în clasament: sunt reperul,
nu idei de investiție. Excepție: dacă sunt în watchlist.

---

## Pipeline de date

```
[reddit, la 30 min]
  1. Ingestie: postări (hot,new) + comentarii → social_posts / social_comments
       Arctic Shift (implicit): postările noi (prima dată ultimele 7 zile), fără cele șterse de moderatori,
              + cele mai noi 300 de comentarii per subreddit, doar la postările pe care aplicația le are
       OAuth: arborele de comentarii al celor mai discutate 5 postări per subreddit
       RSS:   feed-ul cu cele mai noi comentarii din subreddit (+ postarea părinte ca stub); blocat din 15.11.2026
  2. Extragere tickere + validare + sentiment per ticker → ticker_mentions; doar postările și comentariile
     necitite încă (processed_at gol), sentimentul tuturor într-un singur apel al modelului; un text cu un simbol
     a cărui validare a picat din cauza rețelei rămâne necitit și se reia la rularea următoare
  3. Agregate zilnice: mențiuni, autori unici, sentiment, trend 24h/7z → ticker_daily_aggs (o interogare pe fereastră)

[apewisdom, la 30 min]  mențiunile din ultimele 24 h, voturile și rangul primelor 200 de tickere → reddit_attention

[ranking, la 60 min]
  4. Pentru tickerele discutate în ultimele 7 zile, primele 100 din ApeWisdom și watchlist:
     fundamentale (cache 24h) → Future Score + Reddit Score + Momentum (din daily_prices) → score_snapshots

[fundamentals, zilnic]  re-validează tickerele suspecte + reîmprospătează fundamentalele + prețurile zilnice
                        (daily_prices, pentru momentum)
[earnings, zilnic]      calendar earnings pentru watchlist (upsert, fără duplicate)
[backtest, zilnic]      captează ultimul scor al zilei (ultimele 7 zile de snapshot-uri, fără explicații) +
                        randamentele la +1/+5/+7/+10/+20/+30 zile calendaristice și la +1/+5/+10/+20/+60 ședințe
                        (calendarul SPY) vs SPY, din prețurile ajustate din daily_prices; yfinance doar pentru
                        simbolurile fără prețuri, salvate imediat; randamentul din cele 20 de zile dinainte (control)
[backup, zilnic]        păstrarea datelor (scorurile orare mai vechi de 14 zile → ultimul pe zi), apoi copia bazei
                        de date în data/backups/app_auto_<data>.db; păstrează ultimele 7
```

La pornire, joburile întârziate rulează imediat (eșalonat la 45 s), nu după un interval complet.

---

## Structura proiectului

```
invest2/
├── app/
│   ├── main.py                  # FastAPI + lifespan
│   ├── cli.py                   # python -m app.cli <job>
│   ├── core/                    # config, logging, metrics
│   ├── db/                      # models, session, kv (settings_kv)
│   ├── services/                # logica de business (vezi README)
│   ├── tasks/jobs.py            # registrul joburilor: lock + ultima rulare
│   ├── tasks/job_locks.py       # lock-ul atomic din settings_kv (BEGIN IMMEDIATE, pid, preluare după crash)
│   ├── tasks/scheduler.py       # APScheduler
│   └── web/
│       ├── queries.py           # interogări pentru pagini (fără rețea)
│       ├── routes/              # dashboard, ticker, analysis, watchlist, calendar, settings, pages, admin, lmstudio
│       ├── static/  templates/
├── alembic/versions/            # 0001–0012
├── data/app.db                  # baza de date (+ data/backups/, data/server.log, data/cache/pages, data/cache/sec)
├── eval/                        # seturile etichetate manual (tickere TKR-03, sentiment SEN-03)
├── scripts/                     # pornire / oprire, iconița, pornirea la logare, importul istoric
├── docs/arhiva/                 # documente vechi
└── tests/                       # fără rețea
```

---

## Baza de date

| Tabel | Conținut |
|---|---|
| `social_posts` | Postări Reddit (ID = fullname `t3_…`, comun tuturor surselor); `processed_at` = citită de extragerea tickerelor (0012) |
| `social_comments` | Comentarii Reddit (`t1_…`), tot cu `processed_at` |
| `tickers` | Simboluri verificate (valid/invalid, nume, bursă, market cap, preț) |
| `ticker_mentions` | Mențiune post/comentariu ↔ ticker, cu sentiment și calitate |
| `ticker_daily_aggs` | Agregat zilnic |
| `reddit_attention` | Capturile zilnice ApeWisdom: mențiuni în 24 h, voturi, rang (migrarea 0009) |
| `reddit_history_daily`, `subreddit_daily_posts` | Importul istoric Arctic Shift: totaluri pe zi, subreddit și simbol; postările pe zi ale fiecărui subreddit (0010) |
| `daily_prices` | Prețurile zilnice ajustate (yfinance): momentumul și backtesturile (0010) |
| `fundamentals_snapshots` | Un snapshot yfinance per ticker per zi; extra (target high/low, recomandare) în `notes_json` |
| `score_snapshots` | Scoruri cu `explanation_json` complet; `momentum_score` din 24.11 (0011); după 14 zile rămâne ultimul snapshot pe simbol și zi |
| `signal_outcomes` | Backtesting: scor → randament la +7/+30 zile vs SPY; în `extra_json` orizonturile +1/+5/+10/+20, randamentul din cele 20 de zile anterioare și, din 27.11, randamentele la +1/+5/+10/+20/+60 ședințe (`trading_returns`, cu ziua și prețul de intrare în `trading_entry`) |
| `watchlist_items`, `earnings_events` | Watchlist și calendar earnings |
| `subreddit_configs` | Subreddit-uri active (editabile din /settings) |
| `settings_kv` | Setări runtime, lock-uri și ultima rulare a joburilor, contoare erori |
| `company_analyses` | Analizele /analiza (payload JSON complet, cache 24h) |
| `analysis_runs` | Generările în fundal: stare (queued / running / done / done_partial / failed / cancelled / interrupted), progres pe etape, eroare |
| `analysis_run_stages` | Rezultatul etapelor terminate (cercetare web, cercetare Gemini, raport), refolosit la „Reia” |

---

## Joburi

| Job | Interval | Ce face |
|---|---|---|
| `reddit` | 30 min | ingestie + extragere + agregate (`ingest` / `process` separat, manual) |
| `apewisdom` | 30 min | mențiunile ApeWisdom din ultimele 24 h (primele 200 de tickere) |
| `ranking` | 60 min | scoruri pentru tickerele active |
| `fundamentals` | 24h | re-validare + fundamentale + prețurile zilnice pentru momentum (`daily_prices`) |
| `earnings` | 24h | calendar earnings watchlist |
| `backtest` | 24h | semnale + randamente |
| `backup` | 24h | întâi păstrarea datelor (ca `compact`), apoi copia `VACUUM INTO`; se păstrează ultimele `BACKUP_KEEP` (7) copii automate |
| `compact` | manual | păstrarea datelor: scorurile mai vechi de `RETENTION_HOURLY_SCORE_DAYS` (14) zile → ultimul pe simbol și zi; rezultatele etapelor rulărilor de analiză terminate de peste `RETENTION_RUN_STAGE_DAYS` (30) zile; `PRAGMA optimize` |

Rulare manuală: `/admin/status` → „Rulează acum" (jobul pornește în fundal, pagina se reîncarcă la final),
`python -m app.cli <job>`, sau `POST /admin/<job>/now` (răspunde cu rezultatul; `?async=1` doar îl pornește; aliasul
vechi `/admin/rank/now` funcționează în continuare). `python -m app.cli reprocess` citește din nou postările din
ultimele 7 zile (după o schimbare a regulilor de extragere; jobul obișnuit citește fiecare text o singură dată).

**Lock-urile joburilor**: un `threading.Lock` pe grup în proces și `job_lock:<grup>` în `settings_kv`, citit și scris
într-o singură tranzacție `BEGIN IMMEDIATE` (doar unul din două procese / fire îl ia), cu pid-ul, mașina și un token al
procesului. Lock-ul unui proces mort de pe aceeași mașină se preia imediat, nu după expirare (30–60 min).

**Baza de date**: fiecare conexiune are `foreign_keys=ON` (cheile externe se verifică la COMMIT pentru salvările ORM),
`busy_timeout` 30 s, cache 64 MB. Migrarea 0012 curăță rândurile orfane și adaugă indexurile pe `created_utc`,
`as_of_ts`, `date`; `init_db()` adaugă la pornire și indexurile lipsă, nu doar coloanele.

**Acoperirea datelor** (`coverage.py`, ING-04): `/admin/status` arată pe ultimele 30 de zile câte un pătrat pe zi
pentru postările Reddit și pentru capturile de scor (roșu = nimic în ziua aceea) și intervalele fără postări. Joburile
rulează doar cât rulează aplicația, deci zilele cu aplicația oprită devin goluri în trend și în backtest. Când cea mai
nouă postare are peste 2 zile, dashboard-ul afișează un avertisment.

---

## Analiză companie — `/analiza/<TICKER>`

Dashboard la cerere pentru o acțiune aleasă de tine, după modelul „analiză financiară pentru
dashboard": grafice bar comparative realizat vs. estimat, apoi zonele de risc.

| Indicator | Realizat | Estimat istoric | Estimat viitor |
|---|---|---|---|
| EPS ajustat | yfinance | consens yfinance (cu surpriză) | consens 0q/+1q, apoi derivat din anual |
| Venituri | SEC (oficial) / yfinance | Gemini web (consens publicat la raportare) | consens 0q/+1q, apoi derivat |
| OCF | SEC (din cumulări 10-Q) / yfinance | rar publicat — Gemini web | Gemini web |
| Marjă brută | SEC: profit brut / venituri (GAAP) | Gemini web, doar aceeași bază (±3 pp) | ghidaj companie (web) |
| KPI sector | Gemini web | Gemini web | Gemini web |

Reguli de siguranță pentru valorile venite de la Gemini: nu înlocuiesc consensul yfinance;
scara (miliarde/milioane) se corectează față de valoarea realizată, iar valorile implauzibile se
resping; estimările de marjă cu altă bază (non-GAAP) se resping. Răspunsul brut se păstrează în analiză.

**Reacția la raportări și creșterea inclusă în preț** (din 24.11, `valuation_signals.py`; secțiunea „Reacții și
creștere implicită”, intră și în DATE VERIFICATE, deci modelul le poate cita):
- *reacția la ultimele 8 raportări*: mișcarea din prima ședință după raportare (după închidere: ziua următoare;
  înainte de deschidere: aceeași zi, din ora anunțului dată de yfinance) și din următoarele 5 ședințe, ambele față
  de SPY, lângă surpriza EPS; rezumat: mișcarea medie (în orice sens), de câte ori o depășire a estimărilor a fost
  urmată de creștere, reacția medie după depășiri și după rezultate sub estimări. Exemplu: NVDA a depășit estimările
  la toate cele 8 raportări, dar a bătut SPY a doua zi doar de 2 ori (în medie −0,7%): depășirile erau deja în preț;
- *creșterea inclusă în preț (DCF invers)*: creșterea anuală constantă a fluxului de numerar liber, pe 10 ani, care
  dă valoarea de azi a firmei (capitalizare + datorii − numerar), cu rata fără risc 4,3% + beta × 5% (între 7% și
  13%) și 3% creștere după aceea; și la ±1 punct de rată. Pe două baze, pentru că diferă mult: ultimele 12 luni
  (Yahoo; actual, dar un an de investiții mari îl aduce aproape de zero — GOOGL: −1,2 mld. $) și ultimul an fiscal
  (situațiile anuale). Nu pentru bănci și asigurători și nici la un flux negativ.

**Investiții și amortizare** (din 25.11, `capex_depreciation.py`; secțiunea cu același nume, în DATE VERIFICATE și
în riscurile profilurilor „AI — infrastructură” și „AI — hyperscaleri”). Verifică argumentul lui Michael Burry
(nov. 2025): marii furnizori de cloud își amortizează serverele în 5–6 ani, deși ele durează 2–3, deci profitul e umflat.
Din situațiile anuale și trimestriale yfinance, pe fiecare an fiscal: investiții / venituri, investiții / fluxul
operațional, investiții / amortizare, durata de viață implicită (activele amortizabile, fără teren și lucrări în curs,
împărțite la amortizarea anului; amestecă clădiri și servere, deci contează tendința), cât e deja amortizat și lucrările
în curs; plus ultimele 4 trimestre. Semnale: investiții de peste 2,5× amortizarea (vine un val de amortizare), durată
care se lungește când investițiile cresc (comparată doar între ani la fel de completi: Yahoo omite uneori lucrările în
curs, ceea ce umflă durata — marcat cu *), active amortizate sub 30%. Două scenarii, cu 3 ani în loc de durata
declarată a serverelor (verificată pe 26.11 în rapoartele anuale: Microsoft, Alphabet, Oracle, CoreWeave 6 ani; Meta
5,5; Amazon și Nebius 5; schimbările declarate apar pe pagină — din 2020 aproape toate au lungit duratele, iar Microsoft
trece clădirile și centrele de date de la 15 la 25 de ani din anul fiscal 2027):
- *realist*: jumătate din investițiile ultimilor 3 ani fiscali sunt servere (directoarea financiară a Microsoft: cam
  jumătate merge în CPU, GPU și alte active de scurtă durată; două treimi în trimestrul până în decembrie 2025);
- *limită superioară*: toată linia de echipamente (activele brute minus teren, clădiri, leasing, lucrări în curs).
Pentru cei cinci mari furnizori de cloud, scenariul realist dă ~68 de miliarde $ pe an (Microsoft −11% din profitul
înainte de taxe, Alphabet −9%, Meta −12%, Amazon −18%, Oracle −36%), aproape de estimarea lui Burry (176 de miliarde $
în 2026–2028); limita superioară, ~181 de miliarde $ pe an. Contra-argument afișat: cipurile H100 din 2022–23 se
închiriază și în 2026 (~3 $/oră), deci durata fizică depășește 2–3 ani; scade repede valoarea (chiriile −60–75% față
de vârful din 2024). Nu pentru bănci și asigurători.

**Profitul acționarilor și răscumpărările** (din 26.11, `owner_earnings.py`; secțiunea cu același nume, în DATE
VERIFICATE și în riscurile profilurilor AI). Verifică al doilea argument al lui Burry (nov. 2025): Nvidia a cheltuit
112,5 miliarde $ pe răscumpărări din 2018 și numărul de acțiuni tot a crescut, deci răscumpărările doar compensează
acțiunile date angajaților. Pe ultimii 3 ani fiscali, din situațiile Yahoo (numărul de acțiuni ajustat la split-uri),
istoricul de prețuri pe 5 ani și rapoartele anuale la SEC (taxele plătite de companie când se livrează acțiunile
angajaților; Alphabet și Amazon nu le marchează — la Alphabet, Yahoo le dă ca încasări negative, folosite în locul
lor): fluxul de numerar liber, compensarea în acțiuni (cheltuiala, la valoarea de la acordare), răscumpărările, taxele,
variația numărului de acțiuni și o estimare a **costului de piață al acțiunilor angajaților** = răscumpărări + taxe −
banii primiți pe acțiuni noi − acțiunile retrase net × prețul mediu al anului. De aici: cât din banii de răscumpărare
doar au compensat acțiunile angajaților și două variante de profit al acționarilor (FCF − cheltuiala; FCF − costul de
piață). Un an cu numărul de acțiuni în creștere cu peste 10% (achiziție plătită în acțiuni, emisiune) e lăsat în afara
costului. Exemple (26.11): Microsoft 95% din răscumpărări doar au compensat (numărul de acțiuni stă pe loc); Nvidia
44%, costul de piață de 3,6× cheltuiala, rămân 71% din FCF; Meta 60%, rămân 41%; Apple 16%, numărul de acțiuni −6,5%.
Băncile: fără FCF, doar partea de răscumpărări.

Punctele forte (3, cu dovadă) și zonele vulnerabile (3) vin din raportul de analist (mai jos). Apelul de cercetare cu
Google Search completează doar ce nu oferă nicio librărie gratuită: consensul istoric, KPI-ul de sector și 3–5 puncte
despre afacere (segmente, clienți, poziție competitivă). Știrile vin din RSS, ratingurile și țintele analiștilor din
yfinance. Generarea durează ~1 minut și se păstrează 24h.

**Economia de cereri și tokeni Gemini** (planul gratuit are ~20 de cereri pe zi):

- **Cercetarea web se refolosește** cât timp nu s-a raportat alt trimestru, cel mult `ANALYSIS_RESEARCH_CACHE_DAYS`
  (30) de zile: consensul de dinaintea unui trimestru raportat nu se mai schimbă, deci o căutare nouă ar găsi aceleași
  cifre. O regenerare face doar apelul pentru raport (1 cerere în loc de 3); pagina spune din ce dată e cercetarea.
  Dacă apelul pentru consensul de venituri a eșuat, doar el se reîncearcă.
- **JSON-ul stricat se repară local**, cu librăria `json-repair` (ghilimele neescapate, virgule lipsă); apelul Gemini de
  reparare rămâne ultima variantă. Un răspuns trunchiat (MAX_TOKENS) sau fără JSON e respins, nu „reparat" cu cifre tăiate.
- **Datele verificate** se trimit ca JSON compact (~20% mai puțini tokeni), iar prompt-ul de cercetare nu mai conține
  titlurile știrilor.
- **Raportul local**: cu LM Studio pornit și un model încărcat, raportul e scris pe PC (secțiunea „Raport cu model
  local"), deci o regenerare nu mai folosește deloc Gemini.
- **Raportul anterior**: dacă raportul nou nu se poate genera (ex. limita zilnică), pagina arată ultimul raport din
  ultimele 30 de zile, marcat cu data lui; cifrele lui se verifică față de datele de atunci, nu față de cele noi.

---

### Price target-uri ale analiștilor

Din istoricul Yahoo Finance (yfinance `upgrades_downgrades`): pentru fiecare acțiune a unui analist — **data și ora**,
firma, tipul (upgrade / downgrade / inițiere / menținere), ratingul vechi → nou, ținta veche → nouă și modificarea %.
Se afișează ultimele 25 din ultimele 12 luni, un grafic al țintelor față de preț (verde = majorare, roșu = reducere,
gri = menținere, mov = inițiere, contur alb = schimbare de rating), consensul (min / medie / mediană / max) și un sumar
pe 90 de zile (majorări, reduceri, upgrade-uri, downgrade-uri) cu **media ultimei ținte a fiecărei firme** — arată încotro
s-au mișcat țintele recent, nu doar consensul agregat. Plus tendința recomandărilor (strong buy … strong sell) pe 4 luni.

### Analiza bilanțului

Din situațiile financiare anuale (4 ani fiscali) și bilanțul trimestrial (yfinance):

| Grup | Indicatori |
|---|---|
| Lichiditate | lichiditate curentă / rapidă / imediată, numerar |
| Îndatorare | datorie totală și netă, datorie / capital propriu, datorie netă / EBITDA, acoperirea dobânzii, goodwill / active |
| Rentabilitate | ROE, ROA, ROIC (EBIT după impozit / capital investit), rotația activelor |
| Eficiență | DSO, DIO, DPO, ciclul de conversie a numerarului |
| Calitatea profitului | conversia profitului în FCF, acumulări Sloan ((profit − OCF) / active), compensații în acțiuni / venituri |
| Acționari | variația numărului de acțiuni (diluare), răscumpărări, dividende |

Scoruri: **Piotroski F** (9 criterii: profitabilitate, îndatorare/lichiditate, eficiență; 8–9 puternic, 0–2 slab;
un criteriu fără date rămâne „neevaluat"), **Altman Z** (original pentru producători, praguri 1,81 / 2,99) și **Z''**
(non-producători, praguri 1,1 / 2,6; modelul principal se alege după sector; nu se aplică băncilor),
**Beneish M** (8 indici; peste −1,78 = semnal de verificat; creșterea rapidă a vânzărilor îl ridică artificial).
Toate intră și în blocul DATE VERIFICATE al raportului.

### Tranzacțiile insiderilor (SEC Form 4)

Sursa primară sunt formularele **Form 4** depuse la SEC în ultimele 12 luni (XML-ul brut din arhiva EDGAR, cel mult 80
de formulare, ~10–20 s la ritmul de 5 cereri/s; se citesc în paralel cu restul datelor). Formularele parsate rămân pe
disc pentru totdeauna (`data/cache/sec/form4`: un Form 4 depus nu se mai schimbă), deci o regenerare le citește de pe
disc. Tot acolo: lista companiilor SEC (7 zile), indexul de filing-uri (6 h; analiza cere cel mult 15 minute) și
datele XBRL (24 h, reluate dacă SEC a acceptat între timp un 10-Q / 10-K). Clientul SEC păstrează conexiunea deschisă
și reîncearcă după 1, 3, 8 s la 429 / 5xx / timeout.
Yahoo (`insider_transactions`) e doar rezervă: întârzie câteva luni (la AVGO, în noiembrie 2026, lipseau vânzările din
septembrie) și nu spune dacă o vânzare e programată.

| Cod | Tip | E decizie de piață? |
|---|---|---|
| P | cumpărare pe piață | da — semnalul cel mai informativ |
| S | vânzare pe piață | da, dar spune mai puțin (diversificare, taxe, lichiditate) |
| A / M, X, O, C | acordare (grant) / exercitare, conversie | nu |
| F | acțiuni reținute pentru taxe | nu |
| G | donație | nu |

- **Plan 10b5-1**: din aprilie 2023 Form 4 are o bifă (`aff10b5One`) pentru tranzacțiile făcute printr-un plan stabilit
  dinainte. Dacă formularul are note de subsol despre plan, ele decid tranzacție cu tranzacție (inclusiv negațiile:
  „not pursuant to a Rule 10b5-1 plan"); altfel decide bifa.
- Tranșele din aceeași zi se grupează într-un rând: preț mediu ponderat, interval de preț, valoare totală.
- **% din deținere** = acțiunile tranzacționate / acțiunile deținute înainte, unde deținerea = suma ultimelor valori
  raportate pe fiecare linie (directă și fiecare trust — trusturile apar toate ca „See Footnote" și se deosebesc prin
  nota de subsol). Doar acțiuni, fără opțiuni.
- **Sumar** pe 90 de zile și 12 luni: cumpărări și vânzări pe piață (număr, insideri distincți, valoare), ponderea
  vânzărilor prin plan și valoarea celor fără plan. **Observații**: cumpărare în grup (≥ 3 insideri distincți în 30 de
  zile), cumpărări ale conducerii executive (CEO, CFO, „Chief … Officer", președinte), vânzări fără plan în ultimele
  90 de zile, vânzări de peste 20% din deținere.
- Nu se citesc amendamentele (4/A) și formularele anuale (Form 5), ca să nu dubleze tranzacțiile.

De ce contează diferența cumpărare / vânzare: cumpărările insiderilor anticipează randamente peste piață, vânzările mult
mai puțin (Lakonishok & Lee, „Are Insider Trades Informative?", Review of Financial Studies, 2001); tranzacțiile de
rutină, repetate în aceeași lună an de an, nu au putere predictivă, cele „oportuniste" au (Cohen, Malloy & Pomorski,
„Decoding Inside Information", Journal of Finance, 2012).

### Deținători instituționali și fonduri

Din Yahoo Finance (`major_holders`, `institutional_holders`, `mutualfund_holders`): ponderea instituțiilor (din total și
din float), a insiderilor, numărul de instituții și cei mai mari 10 deținători instituționali (raportările **13F**) și
10 fonduri (**N-PORT**), cu procentul deținut, acțiunile, valoarea și schimbarea față de raportul anterior (sub ±1% =
stabil). Sumarul top 10: câți au cumpărat / vândut și schimbarea netă a pozițiilor.

Atenție la date: „raport la" e sfârșitul trimestrului; formularele 13F se depun la cel mult 45 de zile după, deci datele
întârzie 1,5–4,5 luni, iar deținători diferiți pot fi la trimestre diferite. Valoarea e la prețul curent. Fondurile
indexate (Vanguard, iShares, SPDR) cumpără mecanic, după ponderea din indice.

Ambele secțiuni intră în DATE VERIFICATE („insideri", „detinatori"); raportul le menționează doar dacă sunt notabile.

### Raportul de analist

Apelul Gemini pentru raport (singurul făcut la fiecare generare) primește blocul **DATE VERIFICATE**, construit doar din yfinance și SEC:
evaluare și preț, profitabilitate și sănătate financiară, ținte analiști, istoricul pe 8 trimestre (EPS vs. consens,
venituri, OCF, marjă GAAP), estimări de consens, revizii ale estimărilor EPS (acum vs. 7/30/90 zile) și reperele de
evaluare: competitorii din aceeași industrie Yahoo (cei mai mari după capitalizare) cu mediana lor. Comparația companiei
cu mediana e **calculată de aplicație** (`comparatie_cu_mediana`: diferența %, peste/sub și ce înseamnă — la multipli,
peste mediană = mai scump), pentru că modelele greșesc uneori comparațiile (un model local a scris „P/E 17,8 sub 10,3").

Pe lângă date, raportul primește **comunicatul de rezultate al companiei** (`earnings_release.py`: ultimul 8-K cu
item 2.02 din SEC, exhibit 99.1, doar textul narativ — rezultate, ghidaj, segmente — fără tabele și fără secțiunile
de formă; citat ca [S1]). Emitenții străini (TSMC, ASML, ARM, Nebius) nu au item 2.02: aplicația ia atunci 6-K-urile din
ultimele 150 de zile (întâi cele descrise ca rezultate, apoi cele mai noi; venitul lunar, dividendele, consiliul,
adunările se sar după numele fișierului) și primul al cărui exhibit 99 (sau document principal) e un comunicat de
rezultate: titlul anunță rezultatele trimestrului („TSMC Reports Third Quarter EPS…") sau textul are cel puțin 4
semnale (profit net, EPS, marjă, venituri, trimestru, ghidaj).

**Textul ultimului raport periodic** (`sec_filings_text.py`, sursa [S2]): din ultimul 10-Q / 10-K / 20-F, fără model,
cel mult 900 de cuvinte:
- din MD&A (10-Q Item 2, 10-K Item 7, 20-F Item 5): frazele cu o cifră care explică veniturile și segmentele
  („Intelligent Cloud revenue increased $21.4 billion or 20%, driven by Azure"), apoi lichiditatea și capex;
- RPO / backlog („remaining performance obligations … $683 billion");
- durata de viață declarată pentru servere, echipamente de calcul și rețea (nota despre imobilizări: „5 to 6 years",
  „six years"); o schimbare declarată („from six years to five years") e politica nouă, iar dintre mai multe schimbări
  câștigă cea cu anul cel mai recent. Un 10-Q fără notă ia duratele din ultimul 10-K / 20-F, cu sursa scrisă.
Extrasul se păstrează pe disc pentru totdeauna (`data/cache/sec/filings_text/<accession>.json`). Cifrele lui sunt
„din surse" (albastre) la verificare. Durata serverelor completează tabelul verificat manual (`SERVER_LIFE`): pentru o
companie din tabel câștigă tabelul, iar o durată diferită în raport e semnalată; pentru celelalte, scenariul Burry
folosește durata declarată în locul celor 6 ani obișnuiți.

**Moneda.** Seriile XBRL se citesc din `us-gaap` sau, la emitenții străini, din `ifrs-full`, numai în moneda faptelor
celor mai recente (ASML raportează în EUR, TSMC în TWD). O serie SEC într-o altă monedă decât situațiile din Yahoo
Finance nu intră în grafice (pagina spune de ce), iar graficele își arată moneda (`€7.5B`, `NT$17.44`).

**Cifrele calculate de aplicație** (`facts.py`, ANL-18): din datele verificate aplicația calculează până la 45 de
cifre derivate și le dă un ID — F1 = +20,0% potențialul până la ținta medie, distanța față de maximul și minimul pe
52 de săptămâni, creșterea veniturilor / EPS / OCF față de același trimestru de anul trecut și față de trimestrul
anterior, schimbarea marjei brute (pp), surpriza EPS medie, creșterea consensului, reviziile pe 30 / 90 de zile,
marja și randamentul FCF, numerarul net, comparațiile cu mediana competitorilor, vânzările nete ale insiderilor.
Promptul le listează (secțiunea 1c) și cere modelului să scrie `{F1}` în loc de cifră; după generare aplicația pune
valoarea exactă, formatată în limba raportului, iar verificatorul o marchează verde. Un ID inexistent apare ca `[?]`
și e listat sub raport. Lista întreagă e în „Sursele raportului”.

Reguli: evaluarea, marjele, istoricul, consensul, bilanțul, țintele și insiderii vin doar din DATE VERIFICATE
(cifrele din secțiunea 1c se citează cu ID-ul; alte calcule simple sunt permise cu formula arătată); ghidajul și KPI-urile de sector (ex. venituri data center, capex,
backlog) pot veni din surse — comunicatul [S1], cercetarea web [W…], știrile [n] — cu sursa în „dovadă"; discrepanțele
surse vs. date sunt listate explicit.

Structura: verdict (evaluare / momentum / încredere în date), rezumat, indicatori fundamentali (cu „dovadă" = câmpul
din date), **analiză de sector** (câte un punct pentru fiecare temă a profilului), catalizatori recenți, 3 puncte
forte, 3 riscuri cu semnalul timpuriu, „de urmărit" (indicator + prag + când și un predicat structurat: metrica din
lista de 19, operatorul `<`, `<=`, `>`, `>=`, valoarea, unitatea, perioada — verificat automat la raportul următor).

**Verificarea cifrelor (v2).** Fiecare cifră din raport e comparată cu datele verificate după tipul ei, luat din numele
cheii: procent (`_pct`), fracție (`_share`, `_fraction` — singurele înmulțite cu 100), dolari (`_usd`), multiplu.
Semnul contează: „−5%" scris pentru o valoare de +5% e roșu, cu explicația „semn greșit"; parantezele singure nu fac
o cifră negativă, iar „sub / peste media sectorului" și „de la 17,5%" nu schimbă semnul. Numerele mici (sub 32) se
verifică doar lângă o etichetă financiară (P/E, marjă, EPS…). Ordinea: verde (date verificate), verde punctat
(calculabil din două valori verificate), albastru (din textul surselor), roșu. O cifră găsită doar la competitori
spune asta în explicație. **Poarta eliminatorie** pentru setul de referință: ≤ 10% cifre roșii, nicio roșie în
verdict, nicio eroare de semn, niciun `{F…}` necunoscut și o constatare pentru fiecare temă de sector
(`python -m app.cli quality --strict`).

**Analizele vechi** se afișează la fel: la citire, `schema.upgrade_payload` aduce payload-urile v1 și v2 (chei
românești) la forma v3, fără să modifice rândul din bază.

### Profiluri de sector

`sectors.py` definește câte un „playbook" pe sector: temele obligatorii ale raportului, KPI-urile, riscurile tipice,
câmpurile relevante din date, căutările standard și sursele de specialitate. Profilul se alege automat (lista de
simboluri → industria Yahoo, cu cuvinte despre AI / data center în descriere unde contează → sectorul) sau manual din
pagină („Profil de sector").

| Profil | Exemple | Teme |
|---|---|---|
| AI — cipuri | NVDA, AMD, AVGO, MRVL, MU, TSM | cererea AI, ghidaj, capacitate (CoWoS / HBM), clienți, competiție GPU vs. ASIC, marje și export |
| AI — echipamente | ASML, AMAT, LRCX, KLAC | cererea WFE, ghidaj și backlog, China, capex-ul clienților, tehnologie |
| AI — infrastructură | ANET, VRT, DELL, CRWV, NBIS, CEG, VST | cererea data center, backlog și contracte, clienți, capacitate și energie, marje și finanțare |
| AI — hyperscaleri | MSFT, GOOGL, AMZN, META, ORCL | creșterea cloud, capex AI, backlog, monetizarea AI, marje și FCF |
| AI — software | PLTR, SNOW, NOW, CRM, DDOG | creștere și ghidaj, monetizarea AI, RPO / NRR, profitabilitate și SBC, disrupție |
| Tehnologie, Financiar, Sănătate, Energie, Consum, Industrie, Utilități și imobiliare, General | — | 4 teme fiecare |

Temele ajung în promptul ambilor furnizori (secțiunea „1b"); modelul local are schema impusă cu exact temele
profilului. La Gemini, profilul adaugă și sugestii de căutare / surse, iar cercetarea de estimări primește KPI-ul de
sector potrivit.

**Verificarea automată a cifrelor** (`verify.py`): fiecare număr din raport (format românesc sau englezesc, cu
unități: %, mld., mil., x) e comparat cu valorile din DATE VERIFICATE, cu toleranța rotunjirii scrise
(„67,9" acceptă doar 67,85–67,95). Rezultatele formulelor arătate („18,8 / 36 = 0,52") sunt acceptate dacă operanzii
sunt verificați și calculul e corect. Patru stări:
- **verde** = în date (sau un prag standard dat în prompt: Beneish −1,78, Altman 1,81 / 2,99 …);
- **verde punctat** = un procent care se obține din două valori verificate ale **aceleiași mărimi** — o schimbare
  între perioade (EPS FY27 vs. FY26), o revizie (acum vs. acum 30 de zile), potențialul până la ținta analiștilor sau
  distanța față de maximul pe 52 de săptămâni — și doar când fraza vorbește despre o schimbare („vs”, „creștere”,
  „potențial”, „sub” …), ca o marjă de 67,9% să nu se potrivească întâmplător cu o scădere de −68%;
- **albastru** = nu e în date, dar apare în textul surselor citite (comunicatul SEC, paginile și fragmentele găsite pe
  web, titlurile știrilor — valorile sunt salvate în `source_numbers`, inclusiv „$16.7 billion" scris în engleză);
- **roșu** = negăsită nicăieri.

Pe rapoartele existente (22.11): AVGO cu Gemini a trecut de la 26 / 6 / 4 roșii (11%) la 26 verzi, 3 calculate,
4 din surse, 3 roșii (8%). Limitare: o cifră inventată poate coincide întâmplător cu o valoare din date.

**Repararea țintită** (`repair.py`, ANL-20): după verificare, frazele care mai au cifre roșii (cel mult 12; fără
catalizatori, care vin din știri) se trimit modelului într-un singur apel scurt: fiecare cifră roșie se înlocuiește
cu un ID din 1c sau cu o valoare din date, ori se scoate. Fără cifre noi și fără intervale („între X și Y”).
Aplicația reverifică fiecare frază rescrisă și o păstrează doar dacă are mai puține cifre roșii. Implicit doar la
rapoartele modelului local (`REPORT_REPAIR=local`); `all` repară și rapoartele Gemini (1 cerere din limita zilnică),
`off` oprește pasul. Sub verificare, pagina arată frazele înainte și după; în panoul de progres apare ca etapă.

**Setul de referință** (`quality.py`, Q-01): 10 tickere, cel puțin unul pe profil de sector — AVGO, NVDA, AMAT, GOOGL,
PLTR, GEV, JPM, XOM, LLY, COST. `python -m app.cli quality` (și tabelul din `/admin/status`) reverifică ultimul
raport salvat al fiecăruia, fără rețea: verzi / calculate / albastre / roșii, roșii în motivele verdictului, durata
generării. Ținta: cel mult 10% roșii și niciuna în verdict. Pe 22.11 sunt măsurate 3 (AVGO 8%, NVDA 0%, GEV 2%);
pentru celelalte se generează câte un raport din `/analiza/<TICKER>`.

**Ce s-a schimbat față de raportul anterior** (`diff.py`, fără AI): sub raport, pagina compară cu analiza anterioară
care are raport (cel mult un an în urmă): verdictul pe fiecare axă, prețul, capitalizarea, P/E forward, ținta medie,
numărul de analiști, consensul EPS pe anul fiscal curent, recomandarea, un comunicat 8-K nou, tranzacțiile insiderilor
pe piață depuse între timp, catalizatorii și riscurile noi sau dispărute (potrivite după cuvinte comune, deci o
reformulare poate apărea ca element nou) și lista „de urmărit” din raportul anterior, cu fiecare prag verificat
(`watch.py`): aplicația recunoaște indicatorii pentru care are o valoare verificată (marja brută, marja operațională,
datoria netă și raportul ei la EBITDA, current ratio, fluxul de numerar operațional, EPS și veniturile unui trimestru
anume, reviziile estimărilor, vânzările insiderilor), citește pragul („below 70%”, „≥ 3,84 USD”, „Positive”, „revizii în
jos”) și spune „condiție îndeplinită” sau „neîndeplinită” cu valoarea nouă, „încă neraportat” pentru un trimestru viitor,
sau „nu e în datele verificate” (venituri pe segmente, ghidaj, cota de piață, un CEO). Cuvintele rămân neutre, pentru că
modelul scrie pragurile când ca risc, când ca țintă.

### Raport cu model local (LM Studio)

Raportul poate fi scris de un model care rulează pe PC, prin serverul LM Studio (API compatibil OpenAI,
`LOCAL_LLM_URL`, implicit `http://localhost:1234`), fără tokeni Gemini. `REPORT_PROVIDER`:

| Valoare | Comportament |
|---|---|
| `auto` (implicit) | modelul încărcat în LM Studio dacă serverul e pornit; altfel, sau dacă modelul local eșuează, Gemini |
| `local` | doar modelul local; dacă e oprit, raportul lipsește (pagina arată raportul anterior) |
| `gemini` | doar Gemini |

În pagină, lângă „Regenerează", alegi pentru fiecare generare: cine scrie raportul (automat / model local / Gemini),
dacă modelul local caută pe internet și profilul de sector. Alegerea rămâne memorată în browser; implicit se folosesc
setările din `.env`. API: `POST /api/analiza/<TICKER>?force=true&provider=local&web=1&sector=ai_chips`.

**Trei pase** (`LOCAL_LLM_SECTIONED=1`, implicit): fundamente și discrepanțe → sector, catalizatori, puncte forte,
riscuri, surse → verdict, rezumat, de urmărit. Fiecare pasă continuă aceeași conversație, cu începutul identic octet
cu octet (datele, sursele, regulile), deci LM Studio refolosește cache-ul KV și nu recitește promptul; fiecare pasă
terminată se salvează, iar o reluare sare peste ea. Dacă bugetul de timp se termină în pasa 2 sau 3, raportul se
păstrează ca parțial.

Diferențe față de Gemini: modelul local primește comunicatul SEC [S1], textul raportului periodic [S2] și știrile RSS (cel mult 10, numerotate [n]; aceeași poveste de la mai multe publicații apare o singură dată);
schimbările de rating vin din „tinte_pret_analisti". Schema JSON (cu exact 3 puncte forte, 3 riscuri și temele
profilului) e impusă la generare prin `response_format`, deci nu mai e nevoie de restructurare. Cercetarea de
estimări (consens istoric, KPI sector pentru grafice) rămâne la Gemini și se refolosește 30 de zile.

**Căutarea pe internet a modelului local** (`web_research.py`, `LOCAL_LLM_WEB=1`, implicit):
1. aplicația rulează cele 3 căutări standard ale profilului (secunde, fără timp de model);
2. modelul primește temele, ce știe deja (date, comunicatul [S1], rezultatele [W1…]) și uneltele `cauta_web`,
   `cauta_stiri`, `citeste_pagina` (tool calling prin LM Studio); alege singur ce mai caută, cel mult
   `LOCAL_LLM_WEB_MAX_CALLS` = 6 apeluri;
   Dintr-o pagină citită, modelul primește paragrafele cele mai utile (până la 5.000 de caractere din primele 30.000):
   cele cu cifre, cu termenii căutați, cu KPI-urile și temele profilului, plus primul paragraf, în ordinea din pagină.
   Paginile citite se păstrează pe disc (`data/cache/pages`, `PAGE_CACHE_DAYS` = 7 zile; un refuz 403 / paywall o zi),
   deci o reluare sau o regenerare nu le descarcă din nou; în jurnalul cercetării apar marcate „din cache”;
3. scrie note de cercetare JSON (fapt + temă + id-ul sursei, impus de schemă: doar id-uri reale);
4. raportul primește notele, iar pagina arată cercetarea: notele pe teme cu linkuri și fiecare căutare făcută.

**Sursele credibile** (`credible_sources.py`, din 23.11). Toate căutările sunt în engleză (regiunea us-en, Google
News en-US); doar raportul se scrie în limba paginii. Sursele se împart în:
- *primare*: compania (site-ul și relațiile cu investitorii), SEC, agențiile de comunicate (Business Wire, PR Newswire,
  GlobeNewswire), statisticile guvernului SUA;
- *presa financiară*: Reuters, AP, Bloomberg, WSJ, FT, NYT, The Economist, Nikkei Asia, CNBC, Barron's, MarketWatch,
  Investor's Business Daily, Fortune, Business Insider, Axios, The Information, Morningstar, S&P Global, LSEG, FactSet …,
  plus firmele de cercetare de industrie (Gartner, IDC, Omdia, Counterpoint, Canalys, TechInsights, SEMI);
- *de specialitate*: presa de sector a fiecărui profil (ex. SemiEngineering, STAT, Data Center Dynamics);
- *blocate* (nu se folosesc niciodată): site-urile de promovare și paginile generate automat (Motley Fool, Zacks,
  MarketBeat, TipRanks, Insider Monkey, Simply Wall St, GuruFocus …), brokerii și bursele crypto, marketingul ETF,
  Reddit, X, YouTube, forumurile, Substack / Medium, motoarele AI (Perplexity), bursele crypto (KuCoin, Binance …)
  și „fabricile” de studii de piață (pmarketresearch, marketgrowthreports …, cu mărimi de piață inventate);
- *altele*: doar când lista dă prea puține rezultate (sub 3 la o căutare: cel mult 2 altele; sub 8 la știri), marcate
  „publicație neverificată”. Primul raport de test (AMAT, 23.11) a arătat că fără plafon o căutare de nișă aducea
  zeci de site-uri neverificate.
Modelul local nu poate citi o pagină blocată; la Gemini regula stă la începutul fiecărui prompt cu Google Search, iar
estimările atribuite unui site blocat se elimină; în lista „Surse folosite de Gemini” site-urile necredibile sunt marcate.
Știrile din feed-ul Yahoo găzduite chiar de Yahoo (editor necunoscut, des pagini preluate de la Zacks sau Insider Monkey)
contează ca „altele”.

Căutarea folosește librăria `ddgs` (metacăutare Bing / DuckDuckGo / Yahoo, fără cont); la știri, dacă eșuează,
Google News RSS. Paginile se citesc cu `trafilatura`, cu un User-Agent onest: multe site-uri (Reuters, Bloomberg,
paginile de relații cu investitorii) refuză — de aceea comunicatul vine direct din SEC. Adresele din rețeaua locală
sunt refuzate (modelul nu poate citi `localhost`). Textul paginilor e tratat ca material, nu ca instrucțiuni. Dacă
cercetarea eșuează, raportul se scrie fără ea și pagina spune de ce.

Modelul trebuie încărcat cu context de 32768 de tokeni (promptul are ~9.500, gândirea ~3.000, răspunsul ~3.000;
fără gândire ajunge 16384):

```powershell
lms server start
lms load qwen/qwen3.8-27b --context-length 32768
```

`LOCAL_LLM_MODEL` gol = modelul de chat încărcat; `LOCAL_LLM_REASONING` = `medium` (implicit: gândește înainte),
`low` / `high` sau `none` (răspunde direct). Răspunsul se citește în flux (`LOCAL_LLM_STREAM=1`): pagina vede tokenii
și viteza, iar anularea închide fluxul, ceea ce oprește generarea în LM Studio. Un apel fără niciun token nou timp de
`LOCAL_LLM_READ_TIMEOUT` = 900 s e considerat blocat.

Măsurat pe AVGO cu Qwen3.8-27B (Q4_K_M, RX 9070 XT 16 GB, 48 GB RAM), aceleași date verificate:

| Variantă | Durată | Cifre verificate / neverificate | Observații |
|---|---|---|---|
| fără gândire, fără comparații calculate | 7 min | 23 / 1 | verdict greșit: „P/E 17,8 sub mediana 10,3" → „ieftină" |
| fără gândire, cu `comparatie_cu_mediana` | 6 min | 24 / 0 | verdict corect („scumpă") |
| cu gândire (`medium`) | 20–31 min | 46 / 0 (din aplicație: 50 / 1) | analiză mai bogată: PEG, conversia FCF, diluare, praguri concrete |
| Gemini 2.5 Flash cu Google Search | ~1 min | 22 / 0 | are acces la web pentru evenimente |
Viteza depinde de placa video: un model dens de 27B care nu încape complet în 16 GB VRAM scrie ~5 token/s, deci un
raport durează câteva minute. Un model MoE („A3B", ~3 miliarde de parametri activi) e mult mai rapid, dar de regulă
mai slab la raționament.

### Generarea în fundal

„Generează” / „Regenerează” nu mai țin cererea din browser deschisă: `POST /api/analiza/<TICKER>` pune o generare în
coadă (`analysis/runs.py`, tabela `analysis_runs`) și răspunde imediat. Un singur fir execută generările pe rând
(placa video e una singură). Pagina citește progresul la 3 secunde (`GET /api/analiza/<TICKER>/run`):

- etapele cu starea și durata lor: date de piață și SEC → indicatori, profil, comunicat → cercetarea Gemini și
  consensul de venituri (sau „refolosită”) → cercetarea pe internet a modelului local → scrierea raportului → salvare;
- la modelul local: tokenii scriși, viteza (token/s) și ultimele rânduri ale textului;
- poți închide sau reîncărca pagina: generarea continuă, iar pagina o regăsește.

**Anulează** (`POST …/run/cancel`) oprește generarea la următorul punct de control. Pasul local se oprește în 1–2 s,
inclusiv cât modelul încă procesează promptul. Un apel Gemini deja trimis nu se poate opri, dar rezultatul lui se
salvează.

**Bugete de timp** (decizia D1 c): cercetarea pe internet are `ANALYSIS_WEB_BUDGET_MIN` = 20 min (un sfert e păstrat
pentru scrierea notelor), raportul local `ANALYSIS_REPORT_BUDGET_MIN` = 90 min, toată rularea
`ANALYSIS_TOTAL_BUDGET_MIN` = 150 min. La expirare nu e eroare: cercetarea se oprește și raportul se scrie cu notele
de până atunci („cercetare trunchiată”); un raport neterminat se repară și se păstrează dacă e utilizabil („raport
parțial”, cu un anunț în pagină), altfel pe `auto` scrie Gemini. Starea finală e `done_partial`.

**Repornire și reluare**: rezultatul etapelor scumpe (cercetarea web, cercetarea Gemini, raportul) se salvează în
`analysis_run_stages`. La pornirea aplicației, o generare rămasă „running” devine „interrupted”, iar una care doar
aștepta în coadă se repune automat în coadă. **Reia** (`POST …/run/resume`) rulează din nou aceeași generare și sare
peste etapele terminate (datele de piață se recitesc, ~15 s). La oprirea aplicației (Ctrl+C, `--reload`), generarea
în curs se anulează și se marchează „interrupted”, fără să blocheze oprirea. O generare întreruptă sau anulată e
oferită pentru reluare 48 de ore. Ultimele 10 generări apar în `/admin/status`.

**Contorul Gemini**: aplicația numără cererile trimise la Gemini în ziua curentă (ora Pacificului) și arată
„Gemini azi: 7 / 20 cereri” lângă butonul de generare și în `/admin/status`. La `GEMINI_DAILY_LIMIT` (20) refuză
cereri noi cu un mesaj clar; 0 = fără limită locală. Contorul nu vede cererile făcute cu aceeași cheie din alte
aplicații.

---

## Backtestul istoric (arhiva Arctic Shift)

Capturile live acoperă câteva zile; arhiva Arctic Shift (https://arctic-shift.photon-reddit.com, un serviciu gratuit
care păstrează Reddit) dă doi ani. `python -m app.cli reddit-history`:
1. citește titlurile tuturor postărilor din subredditurile active, pe ultimii 2 ani (~465.000), câte 100 pe cerere, cel
   mult o cerere pe secundă și cu pauză când serviciul cere (de aceea durează câteva ore); se poate opri și relua;
2. extrage tickerele cu aceleași reguli ca ingestia live și păstrează doar totaluri pe zi, subreddit și simbol
   (postări, voturi, tonul VADER), plus numărul de postări pe zi al fiecărui subreddit;
3. descarcă prețurile zilnice ajustate (yfinance) pentru simbolurile discutate de cel puțin 20 de ori, plus SPY;
4. calculează, săptămânal, corelația (IC) dintre atenție (mențiuni pe 7 zile), atenția anormală (față de cele 4
   săptămâni dinainte) și ton, și randamentul în exces față de SPY în următoarele 5 și 20 de ședințe; t-ul pe săptămâni
   destul de depărtate ca ferestrele să nu se suprapună; corelația după controlul pentru randamentul din cele 20 de
   ședințe dinainte; diferența dintre cincimea cea mai discutată și cea mai puțin discutată; ce urmează după vârfurile
   de atenție (≥ 3× față de obicei, la ≥ 10 mențiuni). Rezultatul se salvează și apare pe `/performance`.

Limite (scrise și în pagină): doar titluri, fără comentarii; universul e format din simbolurile pe care aplicația le
știe azi (înclină spre acțiunile care încă există și se discută); prețuri ajustate, fără costuri.

Rezultatul (23.11): 445.975 de postări din 7 subreddituri (24.11.2024–22.11.2026), 100 de săptămâni, 161 de simboluri.
Atenția, atenția anormală și tonul n-au semnal nici la 5, nici la 20 de ședințe: IC-ul mediu între −0,015 și +0,038,
toate cu |t| ≤ 1,2; cincimea cea mai discutată n-a bătut-o pe cea mai puțin discutată (+0,4% la 5 ședințe, −0,5% la
20, ambele fără valoare statistică); după vârfurile de atenție, randamentul median a fost cam ca în restul săptămânilor.
De aici ponderile Reddit de 0 (vezi „Ponderi implicite”).

## Evaluarea scorului — `/performance`

Toate acțiunile notate în aceeași zi au în comun mișcarea pieței din acea zi, deci unitatea de observație e **data**,
nu acțiunea. Pentru orizontul ales (+1, +5, +7, +10, +20, +30 de zile calendaristice):

- **IC pe fiecare dată**: corelația Spearman scor → randament în exces față de SPY, calculată separat pe fiecare dată
  cu cel puțin 5 acțiuni, apoi media, statistica t (de la 5 date în sus) și procentul de date cu IC pozitiv;
- **perioade independente**: doar datele aflate la cel puțin un orizont distanță (ferestrele de randament nu se
  suprapun); verdictul („prezice randamente mai mari / mai mici”, „fără semnal”) apare abia de la
  **20 de perioade independente** (|t| ≥ 2), altfel „prea puține date”;
- **control pentru randamentul anterior**: IC-ul parțial, cu randamentul din cele 20 de zile dinaintea semnalului
  ținut constant (mențiunile vin după creșteri, deci trendul poate fi doar un ecou al prețului);
- **quartile pe dată**: mediana randamentului în exces pe quartile de scor, mediată pe date (Q4 − Q1);
- **cum scade semnalul** cu orizontul: IC-ul mediu al fiecărei componente la fiecare orizont;
- *(27.11)* **orizontul în zile de tranzacționare** (+1, +5, +10, +20, +60 ședințe pe calendarul SPY), pe prețurile
  ajustate din `daily_prices` (intrarea = închiderea zilei semnalului sau a ședinței următoare);
- *(27.11)* **t Newey-West** pe toate datele (corectează suprapunerea ferestrelor, lag = orizontul − 1; apare de la
  3 × (lag + 1) date) și **intervalul de 95%** al IC-ului mediu și al Q4 − Q1 (bootstrap pe blocuri cât orizontul,
  1.000 de reeșantionări, sămânță fixă; de la două blocuri întregi);
- *(27.11)* **IC neutru pe sector**: scorul și randamentul minus media sectorului (sectoarele cu cel puțin 3 acțiuni),
  deci alegerea în interiorul sectorului, nu pariul pe sector;
- *(27.11)* **corelația dintre componente** (Spearman mediu pe dată): două componente aproape de 1 măsoară același lucru.

Vechiul calcul „pe toate rezultatele la un loc” rămâne afișat, cu avertismentul că pare mai sigur decât este.
Situația la 27.11: 11 date de captură (1.06–26.11), tot sub pragul de 20 de perioade independente, deci verdictul
lipsește încă. La 22.11 erau 2 date de captură, deci „prea puține date” la toate componentele (trend −0,13 și sentiment −0,06
la 30 de zile, ambele cu semnul din literatură, dar fără valoare statistică).

---

## Gemini AI — Rezumat discuție

Butonul „✦ Rezumeaza comentarii" de pe pagina de ticker trimite la Gemini, în ordine:
comentariile postării deja salvate în DB → textul postării → titlul.
Configurare: `GEMINI_API_KEY` (și opțional `GEMINI_MODEL`) în `.env`.

---

## Cum pornești aplicația

```powershell
cd C:\Users\George\Python\invest2
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Deschide **http://127.0.0.1:8000**.

**Modelul local (LM Studio)**: în meniul lateral, la „Model local”, apare starea și butonul **Pornește modelul local**
(și pe pagina de analiză, când e ales „Model local” și nu e pregătit). Butonul face doar ce lipsește: pornește serverul
LM Studio (`lms server start`) și încarcă `LOCAL_LLM_LOAD_MODEL` (implicit `qwen/qwen3.8-27b`) cu contextul
`LOCAL_LLM_CONTEXT` (32.768, necesar pentru rapoartele cu „gândire”). Un model încărcat din fereastra LM Studio cu
contextul implicit (8.192) e reîncărcat cu 32.768. „Descarcă modelul” eliberează memoria plăcii video.
Modelul încărcat de aplicație se descarcă singur după `LOCAL_LLM_IDLE_MINUTES` (60) de minute nefolosit, ca placa video
să fie liberă; un raport cu „Model local” ales îl pornește din nou singur (`LOCAL_LLM_AUTOSTART`, etapa „pornesc
modelul local în LM Studio”, încă 1–2 minute). La „Automat”, un model descărcat înseamnă raport scris de Gemini.

**Iconița de pe desktop** („invest2”, pătratul verde „i2”): pornește serverul ascuns dacă nu rulează deja (jurnalul în
`data\server.log`) și deschide pagina în browser; dacă rulează, doar deschide pagina. Serverul merge până îl oprești
(`scripts\stop_invest2.ps1`) sau închizi calculatorul. Iconița se reface cu `scripts\create_desktop_shortcut.ps1`.

Pornire automată la logare (opțional, decizia D4): `scripts\install_autostart.ps1` creează o sarcină în Task Scheduler
care pornește serverul la un minut după logare, ascuns, cu ieșirea în `data\server.log`;
`scripts\uninstall_autostart.ps1` o șterge.

---

## Limitări cunoscute

| Problemă | Cauză | Situația |
|---|---|---|
| Fără voturi la postări | Arctic Shift înregistrează voturile prea devreme (aproape mereu 0 sau 1); RSS nu le are | Factorul de calitate e neutru; OAuth (`REDDIT_CLIENT_ID`/`SECRET`) le-ar da, dar Reddit aprobă greu aplicațiile noi |
| „Reddit RSS blocat” în meniu | Reddit refuză feed-urile publice (din 15.11.2026) | În `/settings`, sursa Reddit = Arhiva Arctic Shift (implicit fără OAuth) |
| 429 pe RSS (doar dacă alegi RSS) | Limită ~10 cereri/min pentru clienți neautentificați | Pauză 6,5 s între cereri, oprire după 3×429 |
| Future Score parțial pentru small caps | yfinance nu are date analyst | Ponderi adaptive + penalizare `low_data` |
| Fals pozitive rămase | Simboluri reale care sunt și cuvinte | Liste de excluderi + reguli `plain`; `TICKER_EXCLUSIONS` în `.env` |
| Sentiment simplist | VADER nu înțelege ironia și nici poziția („am intrat short") | Media cu FinTwitBERT + lexicon WSB + sentiment pe fraze + micșorare spre neutru; listele de portofoliu tind să iasă ușor bullish |
| Gemini quota | Plan gratuit (~20 cereri/zi) | 1 cerere per regenerare (cercetarea web se refolosește), 3 la prima analiză sau după un trimestru nou; contor zilnic afișat, cu oprire la `GEMINI_DAILY_LIMIT`; la limita pe minut / 503: reîncercare automată; la limita zilnică: mesaj clar (resetare la miezul nopții, ora Pacificului) și raportul anterior afișat |
| Scorul nu e încă dovedit live | 11 zile de captură (1.06–26.11), sub pragul de ~20 de perioade independente | `/performance` evaluează pe fiecare dată și pe perioade independente; până la verdict, ponderile vin din backtestul istoric al Reddit-ului (2 ani, fără semnal) și din cel al factorilor de preț (9 ani, momentum) |
| Insideri incompleți la companii foarte active | Se citesc cel mult 80 de formulare Form 4 | Pagina spune de la ce dată acoperă cifrele pe 12 luni |
| Deținători instituționali cu întârziere | 13F se depune la 45 de zile după trimestru | Data raportului e afișată pe fiecare rând |

---

## Interfața: consola

Reproiectată pe 23.11.2026, după trei variante arătate (folderul `design-demos/`, alegerea în `direction-approved.md`):
- **meniu lateral** pe toate paginile: Clasament, Analiză, Performanță, Watchlist, Calendar, Setări, Stare; dedesubt starea
  datelor (ultima captură ApeWisdom, dacă sursa Reddit răspunde, câte din ultimele 30 de zile au date), limba și avertismentul.
  Pe telefon, meniul se deschide din butonul „Meniu”. Scurtături: g apoi r / a / p / w;
- **pagina principală** e o listă și compania selectată: în stânga clasamentul (simbol, nume, prețul pe o lună ca minigrafic,
  scorul, mențiunile Reddit pe 24 h și variația); în dreapta compania aleasă: prețul pe o lună, raportul cel mai nou cu
  verdictul, rezumatul și cifrele colorate după verificare, bara cifrelor verificate, apoi scorul cu ponderile, atenția
  ApeWisdom, analiștii și butonul de watchlist. ↑ ↓ schimbă compania, Enter deschide analiza; adresa păstrează alegerea (`/?s=NVDA`);
- **culoarea** are un singur rost: verificarea cifrelor (verde = din date, verde punctat = calculată, albastru = din surse,
  roșu = neverificată); fundalul e cărbune cu o tentă oliv, fonturile Geist și Geist Mono;
- la afișare paginile citesc doar din baza de date; prețurile pentru minigrafice și grafic le cere pagina după aceea, într-o
  singură descărcare yfinance (`/api/prices`, cache o oră), iar panoul companiei vine din `/api/dashboard/detail/<SIMBOL>`.

## Limbă (EN / RO)

Engleza e limba principală: toate textele din cod și din șabloane sunt scrise în engleză și trec prin `_()`
(`app/core/i18n.py`). Româna e o traducere: `app/locales/ro/*.json` conține perechi „text englez → text românesc”
(câte un fișier pe zonă: `base`, `dashboard`, `pages`, `analysis_page`, `analysis_labels`, `sectors`, `console`,
`changes`, `performance_v2`, `runs`); fișierele se
unesc la pornire, iar un text fără traducere apare în engleză.

- **Comutatorul** EN / RO din antet duce la `/lang/<cod>?next=<pagina>`, care pune cookie-ul `lang` (un an) și
  revine pe pagină; doar căi interne sunt acceptate la `next`. Fără cookie se folosește `DEFAULT_LANGUAGE` (`en`).
- **Limba fiecărei cereri** e pusă de un middleware ASGI într-o variabilă de context, așa că șabloanele, rutele și
  serviciile apelate în cerere o văd la fel.
- **Prompturile AI** (raport, cercetare Gemini, cercetarea pe internet a modelului local, rezumatele Reddit) sunt în
  engleză; cer textele în limba aleasă în pagină la generare (`report_lang` în analiză). Cheile JSON, calificativele
  (cheap / fair / expensive…), temele de sector și id-urile surselor rămân în engleză și sunt traduse la afișare.
- **Analizele mai vechi** au etichete salvate în română; în modul englez sunt traduse înapoi prin catalog când textul
  se potrivește exact. Textele scrise de AI rămân în limba în care au fost generate.
- Limitări: mesajele de eroare care conțin detalii variabile (ex. codul unui răspuns HTTP) apar în engleză și în
  modul român; punctele de profil din cercetarea Gemini refolosită (până la 30 de zile) rămân în limba în care au fost
  căutate.

## Disclaimer

**Această aplicație nu oferă sfaturi financiare.** Datele provin din surse publice (Reddit,
yfinance) și pot fi incomplete sau incorecte. Scorurile sunt indicatori experimentali.
