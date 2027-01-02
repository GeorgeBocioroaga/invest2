# Invest2: cerințe

> **Ciclul 2, WP-08** (2026-12-24): scorul v2 pe mai mulți factori; stările schimbate sunt marcate *(WP-08)*.
> **Versiunea 5, sprintul 1** (2026-11-27): WP-01–03 din `docs/OPUS_5_5_IMPLEMENTATION_PLAN.md` (fiabilitate, securitate,
> backtest riguros); stările schimbate sunt marcate *(v5)*.
> **Versiunea 4** (2026-11-27). Pornește de la codul actual, de la deciziile tale din discuții și de la datele din `data/app.db`.
> Versiunea 4 actualizează stadiul după 23–27.11: Reddit din arhiva Arctic Shift (live și 2 ani de istoric), backtestul
> istoric, momentumul în scor, sursele credibile, reacțiile la raportări și DCF-ul invers, investițiile și amortizarea,
> profitul acționarilor, pornirea și oprirea automată a modelului local.
> Versiunea 2 adaugă concluziile din [cercetarea despre aplicații și studii similare](<../reports/Metode folosite de aplicații similare.md>).
> Versiunea 3 actualizează stadiul după implementarea din 22.11 (generarea în fundal, bugetele de timp, contorul Gemini,
> evaluarea pe date, „hype risk”, backup, comparația cu raportul anterior, verificatorul de procente).
>
> Documentul spune **ce** trebuie să facă aplicația și **cât de bine**. Celelalte documente:
> - **cum** e construită: [ARHITECTURA.md](ARHITECTURA.md);
> - formulele și regulile de detaliu: [DESPRE_APLICATIE.md](../DESPRE_APLICATIE.md).

**Legendă**
- **Prioritate:** **M** = obligatoriu · **S** = important · **C** = util, dacă rămâne timp.
- **Stare:** ✅ făcut · ◐ parțial · ✗ lipsește.
- ***(propus)*** = cerință dedusă de mine, pe care nu ai cerut-o explicit. O păstrezi sau o tai.
- ***(v2, rec. N)*** = schimbat sau adăugat în versiunea 2, pe baza cercetării. N e rândul din tabelul de recomandări al raportului.

---

## 1. Scop

Invest2 este un instrument personal de cercetare a acțiunilor americane. Răspunde la două întrebări:

1. **Ce merită atenția mea acum?** (descoperire). Pornește de la acțiunile discutate pe subreddit-urile de investiții, le combină cu
   așteptările analiștilor și le pune într-un clasament explicabil.
2. **Ce cred despre compania X?** (analiză). Face la cerere o analiză din date verificate (surse oficiale), plus un raport scris de AI
   în care fiecare cifră e verificată.

Aplicația ajută la decizie. Nu decide, nu tranzacționează și nu dă sfaturi financiare.

### Principii (din deciziile tale)

| # | Principiu | Ce înseamnă în practică |
|---|---|---|
| P1 | Calitatea semnalului înaintea vitezei și a interfeței | Preferi o analiză lentă și corectă uneia rapide. O funcție nouă nu are voie să scadă calitatea datelor. |
| P2 | Nicio cifră fără proveniență | Fiecare valoare are în pagină o sursă vizibilă: date verificate, o sursă citată sau eticheta „neverificat”. |
| P3 | Întâi librăriile, AI doar pentru ce lipsește | Gemini gratuit dă ~20 de cereri/zi. Ce se găsește în yfinance, SEC sau RSS nu se cere de la AI. |
| P4 | Întâi local; calitatea înaintea vitezei | Modelul local are prioritate când e pornit. Ai ales Qwen3.8-27B cu „gândire” în locul unui model mai rapid, dar mai slab. |
| P5 | Explicabil | Orice scor se descompune în componente și formule. |
| P6 | Engleza principală, româna la un clic | Interfața, prompturile și rapoartele sunt în engleză. Comutatorul RO trece interfața în română. |

## 2. Utilizator și mod de folosire

- **Un singur utilizator** (proprietarul), pe PC-ul lui cu Windows, în browser la `127.0.0.1:8000`. Nu există conturi.
- **Hardware:** RX 9070 XT cu 16 GB și 48 GB RAM. LM Studio îl pornește aplicația când e nevoie (butonul din meniul
  lateral sau un raport cu „Model local”) și descarcă modelul după 60 de minute nefolosit.
- **Interes principal:** companiile din AI: cipuri, echipamente, infrastructură, hyperscaleri, software.
- **Aplicația nu rulează continuu** (pornirea la logare nu e instalată, D4). Postările Reddit au acum 2 ani de istoric
  (importul Arctic Shift) și 25 din ultimele 30 de zile acoperite live; semnalele de backtest sunt capturate în doar 11
  zile (1.06–26.11). Asta slăbește evaluarea live a scorului (vezi SCR-06 și D4).

## 3. Cazuri de utilizare

| ID | Caz | Pagini |
|---|---|---|
| UC1 | Văd ce acțiuni se discută și cum se clasează. Filtrez după perioadă, sursă și numărul minim de mențiuni. Export CSV. | `/`, `/export.csv` |
| UC2 | Văd ce s-a schimbat față de ieri: urcări, coborâri, apariții noi. | `/` (movers) |
| UC3 | Deschid un ticker și văd: mențiunile și sentimentul în timp, postările sursă, rezumatul AI al discuției, fundamentalele. | `/ticker/<X>` |
| UC4 | Cer analiza completă a unei companii și citesc raportul. | `/analiza/<X>` |
| UC5 | Aleg cine scrie raportul (automat / local / Gemini), dacă modelul local caută pe internet și profilul de sector. | `/analiza/<X>` |
| UC6 | Urmăresc acțiunile din watchlist și datele lor de raportare. *(WP-09)* Îmi scriu teza, țintele, regulile și deciziile, și văd ce a ieșit față de SPY. | `/watchlist`, `/watchlist/<X>`, `/calendar` |
| UC7 | Verific dacă scorul a prezis randamentele. | `/performance` |
| UC8 | Schimb subreddit-urile, ponderile și pragurile. | `/settings` |
| UC9 | Văd starea joburilor și le pornesc manual. | `/admin/status` |
| UC10 | *(WP-09)* Aflu când se întâmplă ceva la companiile urmărite, fără să le verific pe rând. | `/alerts` |

---

## 4. Cerințe funcționale

### 4.1 Colectare Reddit (ING)

| ID | Cerință | P | Stare |
|---|---|---|---|
| ING-01 | Colectează postări și comentarii din subreddit-urile active (editabile din `/settings`), fără duplicate (după ID-ul Reddit `t3_`/`t1_`) | M | ✅ |
| ING-02 | Folosește API-ul oficial (OAuth) când există credențiale, altfel feed-urile RSS publice. Fără scraping HTML | M | ◐ OAuth e implementat, dar neconfigurat, iar din noiembrie 2025 Reddit aprobă manual aplicațiile noi (vezi D2) *(v2)*. RSS și JSON-ul public sunt blocate din 15.11.2026; din 23.11 sursa implicită e arhiva Arctic Shift (`reddit_arctic.py`): postările noi și cele mai noi comentarii, preluate de arhivă la câteva secunde după publicare, fără cele șterse de moderatori; sursa se alege din `/settings`. Voturile rămân necunoscute (arhiva le înregistrează prea devreme) |
| ING-03 | Respectă limitele Reddit (6,5 s între cereri RSS, oprire după 3 răspunsuri 429) și se identifică cinstit (User-Agent propriu) | M | ✅ |
| ING-04 | Arată acoperirea datelor: ultima ingestie reușită și perioadele fără date. Așa știi cât te poți baza pe trend *(propus)* | S | ✅ `/admin/status` arată pe ultimele 30 de zile postările Reddit și capturile de scor pe zile, cu golurile; dashboard-ul avertizează când cea mai nouă postare are peste 2 zile |
| ING-05 | Atenția curentă (mențiuni pe ticker, agregate pe mai multe subreddit-uri) se poate lua din API-ul ApeWisdom, după ce îi verifici termenii. RSS rămâne sursa de text pentru sentiment și pentru pagina de ticker *(propus, v2, rec. 6)* | S | ✅ (22.11) jobul `apewisdom` (la 30 de minute) salvează zilnic mențiunile din ultimele 24 h, voturile și rangul primelor 200 de tickere din subredditurile de acțiuni; cuvintele (IT, NOW, ALL) și simbolurile de 1–2 litere cu alt sens (ET, MA, ES) sunt eliminate. Tickerele din primele 100 devin candidați, iar trendul, „hype risk” și atenția se calculează din ApeWisdom când vede mai multe mențiuni decât RSS. Termenii: API public, documentat, fără termeni sau limite publicate; aplicația cere 2 pagini la 30 de minute |
| ING-06 | Import din arhiva Arctic Shift (dump-uri lunare), ca backtestul componentelor Reddit să poată rula pe 2018–2026, nu doar pe zilele capturate live *(propus, v2, rec. 6)* | S | ◐ (23.11) importul din API-ul Arctic Shift: titlurile postărilor din ultimii 2 ani, din subredditurile active (~465.000 de postări), tickerele extrase cu regulile aplicației, păstrate doar ca totaluri zilnice (`reddit_history_daily`, migrarea 0010); prețurile zilnice în `daily_prices`; backtestul istoric pe /performance (`history_backtest.py`). Importul s-a terminat pe 23.11: 445.975 de postări din 7 subreddituri (24.11.2024–22.11.2026); backtestul istoric (100 de săptămâni, 161 de simboluri) nu arată semnal în atenție, atenția anormală sau ton, la 5 și 20 de ședințe. Comentariile nu sunt incluse, iar istoricul are 2 ani, nu 2018–2026 |

### 4.2 Tickere și sentiment (TKR, SEN)

| ID | Cerință | P | Stare |
|---|---|---|---|
| TKR-01 | Extrage simbolurile din titlu, text și comentarii ($cashtag, bursă:simbol, majuscule), cu excluderi pentru acronime și cuvinte obișnuite | M | ✅ |
| TKR-02 | Acceptă doar acțiuni și ETF-uri reale de pe bursele americane mari (preț ≥ $0,50, capitalizare ≥ $50M), verificate prin yfinance. O eroare de rețea nu marchează un simbol ca invalid | M | ✅ |
| TKR-03 | Precizie măsurată: ≥ 90% din mențiunile acceptate sunt tickere reale, pe un eșantion etichetat manual păstrat în repo *(propus)* | S | ✅ (23.11) `eval/ticker_precision.jsonl`: 200 de mențiuni acceptate (Arctic Shift, 16–23.11), alese pe tipuri și etichetate manual: 94,6% corecte (ponderat după frecvența tipurilor; țintă 90%). Greșelile (SBC = compensare în acțiuni, MA = media mobilă, ES = futures, CL A = clasa de acțiuni, BYD/CATL chinezești, BNY = banca cu tickerul BK, $WES.AX, $xxx, $py'd) au reguli noi; pe același set: 99,9%, fără niciun ticker real pierdut (măsură optimistă: regulile vin din aceste exemple; un eșantion nou ar da cifra reală). `python -m app.cli ticker-precision` |
| TKR-04 | Simbolurile care sunt și cuvinte (ex. WISH, ALL) se acceptă doar ca $cashtag. „SI” nu e ticker (aproape mereu înseamnă „short interest”). SPY și ETF-urile de indice sunt reper, nu intră în clasament. Sentimentul se atribuie doar din postările cu un singur ticker *(propus, v2, rec. 13)* | S | ✅ „SI”, WISH și ETF-urile de indice. Sentimentul se atribuie deja doar din frazele care menționează tickerul (SEN-01), nu din toată postarea |
| SEN-01 | Sentiment pe fiecare mențiune și pe fiecare ticker, calculat doar din frazele care îl menționează: media VADER + FinTwitBERT; fără torch revine la VADER | M | ✅ |
| SEN-02 | Sentimentul unui ticker cu puține mențiuni e tras spre neutru | M | ✅ |
| SEN-03 | Cele 95 de mențiuni etichetate în testul din 15.11 sunt păstrate în repo, cu o comandă care reface comparația dintre metode *(propus)*. Setul arată și plafonul realist: în studii, chiar FinBERT reantrenat pe 4.000 de postări WSB ajunge la ~69% acuratețe *(v2)* | C | ✅ (23.11) `eval/sentiment_labels.jsonl`: cele 95 de mențiuni (etichetele refăcute din transcrierea sesiunii din 15.11, textele din baza de date); `python -m app.cli sentiment-eval`: VADER 0,36 Spearman, 21/26 bullish, 4/7 bearish, 10/30 neutre; VADER + FinTwitBERT 0,39, 23/26, 6/7, dar doar 1/30 neutre (împinge textele neutre spre pozitiv) |

### 4.3 Scor și clasament (SCR)

| ID | Cerință | P | Stare |
|---|---|---|---|
| SCR-01 | Future Score 0–100 din datele analiștilor (upside, creștere EPS și venituri, consens, PEG), cu acoperirea datelor raportată | M | ✅ *(WP-08)* creșterea EPS e întâi cea din consensul pe anul următor, apoi forward / trailing, apoi cea istorică; estimările foarte împrăștiate scad până la 10 puncte, iar unul sau doi analiști scad acoperirea |
| SCR-02 | Reddit Score pe 7 zile, din două părți: trend (volum, explozie în 24h, calitate, diversitatea autorilor) și sentiment | M | ✅ |
| SCR-03 | Scor total cu ponderi adaptate la acoperirea datelor și cu penalizări (puține mențiuni, microcap, date lipsă). Descompunerea se salvează cu fiecare scor | M | ✅ *(WP-08)* acoperire separată pentru Future, revizii și calitate |
| SCR-04 | Ponderile și pragurile se schimbă din `/settings`, fără repornire | M | ✅ |
| SCR-05 | Fiecare scor se capturează zilnic și se compară cu randamentul față de SPY. `/performance` arată, pe fiecare componentă: <ul><li>corelația calculată separat pe fiecare dată de captură, apoi media, statistica t și procentul de date cu corelație pozitivă;</li><li>quartilele pe fiecare dată;</li><li>orizonturile +1, +5, +10, +20 și +30 de zile;</li><li>rezultatul după controlul pentru randamentul din ultimele 5–20 de zile (mențiunile vin după creșteri).</li></ul> *(v2, rec. 5)* | M | ✅ orizonturile sunt în zile calendaristice; semnalele vechi primesc orizonturile noi treptat (60 de simboluri pe zi). *(v5)* și în zile de tranzacționare (+1/+5/+10/+20/+60 ședințe pe calendarul SPY), din prețurile ajustate din `daily_prices`; intrarea nu mai e prețul curent neajustat |
| SCR-06 | `/performance` spune cât de solidă e evaluarea: numărul de **perioade independente** (date de captură aflate la cel puțin un orizont distanță, ca ferestrele de randament să nu se suprapună), intervalul de încredere calculat pe aceste perioade și mesajul „prea puține date” sub un prag. Ponderile nu se calibrează până nu se atinge pragul. Reper aproximativ, dintr-un calcul al cercetării: 16–36 de perioade pentru o corelație reală de 0,05 *(propus; v2, rec. 5: perioade independente, nu zile)* | M | ✅ *(v5)* perioade independente, pragul de 20 și verdictul; plus t Newey-West pe toate datele, intervalul de 95% (bootstrap pe blocuri) al IC-ului mediu și al Q4 − Q1, IC-ul neutru pe sector și corelațiile dintre componente. Statisticile apar doar când datele le susțin (t HAC de la 3 × (lag + 1) date, intervalul de la două blocuri întregi) |
| SCR-07 | Trendul Reddit nu se recompensează cât timp nu dovedește contrariul: ponderea lui implicită e 0, iar o creștere bruscă a mențiunilor la o acțiune mică, după o creștere recentă de preț, apare ca avertisment „hype risk”. Sentimentul are pondere redusă. Motiv: studiile pe Robinhood, Stocktwits și WSB găsesc randamente negative pe 1–20 de zile după vârfurile de atenție *(propus, v2, rec. 4)* | S | ✅ din 24.11 trendul și sentimentul au pondere 0 (backtestul istoric n-a găsit semnal, SCR-09), iar avertismentul apare pe dashboard și pe pagina de ticker. Ponderile salvate în `/settings` (0 / 0 / 0,5 / 0,5) au prioritate față de `.env` |
| SCR-08 | Trendul se măsoară ca mențiuni **anormale** (față de media tickerului pe 30 de zile), ponderate cu voturile când sursa le are. Raportul dintre mențiunile de call și de put apare ca indicator separat *(propus, v2, rec. 13)* | C | ◐ (22.11) mențiunile pe 7 zile față de media zilnică pe 30 de zile (doar zilele în care aplicația a strâns date) și numărul de mențiuni cu „calls” / „puts”, pe paginile de ticker și de analiză; nu intră în scor. Ponderarea cu voturi = factorul de calitate existent (doar cu OAuth) |
| SCR-09 | Scorul are o componentă de **momentum al prețului** (percentila momentumului pe 12 luni și a prețului față de maximul pe 52 de săptămâni), aleasă după un backtest pe prețuri; ponderile urmează dovezile: Reddit (trend, sentiment) 0 cât timp backtestul istoric nu arată semnal *(cerut 24.11)* | M | ✅ (24.11) `price_factors.py`: 474 de săptămâni, 161 de acțiuni: momentum 12-1 IC +0,052 (t 2,9), maxim 52 săpt. +0,049 (t 2,2), stabile în ambele jumătăți; revenirea și volatilitatea fără semnal. `momentum.py` + migrarea 0011; ponderi Future 0,5 / Momentum 0,5 / trend 0 / sentiment 0; momentum urmărit live pe /performance; fără istoric → 50 neutru. *(WP-08)* scorul include și momentumul raportat la volatilitate; percentila în sector se afișează, nu intră în scor |
| SCR-10 | Scorul are factori separați pentru **reviziile estimărilor** (EPS la 30 și 90 de zile, câte revizii în sus și în jos), **calitatea** companiei (FCF, profitabilitate, bilanț, conversia în numerar; reguli separate pentru sectorul financiar) și **insideri** (Form 4: cumpărări în grup, cumpărări ale conducerii, vânzări discreționare mari). Fiecare se urmărește separat pe `/performance` *(cerut în Ciclul 2)* | M | ✅ *(WP-08)* insiderii au ponderea 0 până când captura live arată semnal; în clasament se citesc doar de pe disc |

> **Situația la 2026-11-27:**
> - **Captura live:** 2.521 de rezultate din 11 zile de captură (1.06–26.11), sub pragul de 20 de perioade independente
>   (SCR-06), deci fără verdict. La 19.11 erau 429 de rezultate din 2 zile (total 0,03, fundamental 0,07, sentiment
>   −0,14, trend −0,17 la 30 de zile, fără valoare statistică).
> - **Reddit, pe istoric** (ING-06, decizia D3): pe 100 de săptămâni din arhiva Arctic Shift (445.975 de postări, 161 de
>   simboluri), atenția, atenția anormală și tonul n-au semnal la 5 și 20 de ședințe (IC între −0,015 și +0,038, |t| ≤ 1,2).
> - **Prețul, pe istoric** (SCR-09): momentumul pe 12 luni și distanța față de maximul pe 52 de săptămâni prezic
>   randamentul pe 20 de ședințe (IC +0,052, t 2,9; +0,049, t 2,2), stabil în ambele jumătăți ale perioadei.
>
> De aici ponderile din 24.11: Future 0,5, Momentum 0,5, trend 0, sentiment 0. Future Score (analiștii) nu are istoric
> gratuit, deci se verifică doar pe captura live.
>
> *(WP-08)* Ponderile implicite sunt acum Future 0,30, revizii 0,25, calitate 0,20, momentum 0,25, insideri 0, trend 0,
> sentiment 0. Reviziile, calitatea și insiderii nu au încă dovezi pe istoricul propriu: se verifică pe captura live.

### 4.4 Pagini de semnal (UI)

| ID | Cerință | P | Stare |
|---|---|---|---|
| UI-01 | Dashboard: clasament cu filtre (perioadă, sursă, număr minim de mențiuni), sumar, movers, export CSV | M | ✅ |
| UI-02 | Pagina de ticker: grafice cu mențiuni și sentiment, postările sursă cu linkuri, fundamentale, link spre analiză | M | ✅ |
| UI-03 | Rezumatul AI al discuției de la o postare, la cerere, în limba paginii | S | ✅ |
| UI-04 | Watchlist și calendar de raportări | S | ✅ |
| UI-05 | Link direct spre analiza companiei din dashboard și din watchlist *(propus)* | C | ✅ săgeata ↗ de lângă simbol |
| UI-07 | *(WP-09)* Birou de teze: un tabel cu prețul față de ținte, scorul, verdictul AI, raportarea și alertele; pe fiecare companie, teza, regulile proprii și jurnalul de decizii (randament de la notă, minus SPY) | M | ✅ limite: dividendele și splitările nu sunt ajustate în jurnal; prețurile se actualizează zilnic |
| UI-08 | *(WP-09)* Centru de alerte fără AI: depuneri SEC, insideri, praguri, raportări, ținte de preț, revizii EPS, hype. Un eveniment dă o singură alertă, oricât de des rulează jobul; număr de necitite în meniu | M | ✅ `python -m app.cli alerts` |
| UI-06 | Comutator EN / RO în antet, cu alegerea memorată. Orice text nou din interfață are traducere | M | ✅ |

### 4.5 Analiza unei companii (ANL)

| ID | Cerință | P | Stare |
|---|---|---|---|
| ANL-01 | Analiză la cerere pentru orice ticker american. Rezultatul se păstrează 24h; „Regenerează” face una nouă, iar analizele vechi rămân în istoric | M | ✅ |
| ANL-02 | Date structurate, fără AI: estimări de consens și revizii, ținte și acțiuni ale analiștilor, bilanț și scoruri (Piotroski, Altman, Beneish), insideri (SEC Form 4), deținători (13F), știri, filing-uri SEC | M | ✅ |
| ANL-03 | Grafice realizat vs. estimat pe 8 trimestre trecute și 4 viitoare (EPS, venituri, OCF, marjă brută, KPI de sector), cu proveniența fiecărei estimări | M | ✅ |
| ANL-04 | Blocul DATE VERIFICATE se construiește doar din yfinance și SEC. Comparațiile (ex. cu mediana competitorilor) le calculează aplicația, nu modelul | M | ✅ |
| ANL-05 | Raportul are o structură fixă: <ul><li>verdict pe 3 axe (evaluare, momentum, încredere);</li><li>rezumat, fundamentale;</li><li>analiză de sector pe temele profilului;</li><li>catalizatori;</li><li>3 puncte forte și 3 riscuri cu semnal timpuriu;</li><li>„de urmărit” (indicator + prag + când);</li><li>discrepanțe, surse.</li></ul> | M | ✅ |
| ANL-06 | Fiecare cifră din raport e verificată și colorată: verde = în date, albastru = în sursele citite, roșu = negăsită | M | ✅ |
| ANL-07 | La fiecare generare alegi furnizorul (automat / local / Gemini), dacă modelul local caută pe internet și profilul de sector (automat sau manual) | M | ✅ |
| ANL-08 | Profiluri de sector cu teme obligatorii, KPI, riscuri, căutări și surse: 5 pentru AI și 8 generale | M | ✅ |
| ANL-09 | Modelul local caută singur pe internet, în cel mult 6 apeluri. Notele lui citează doar surse reale. Adresele locale sunt refuzate. Textul paginilor e tratat ca material, nu ca instrucțiuni | M | ✅ |
| ANL-10 | Comunicatul de rezultate (SEC 8-K) intră în raport ca sursa [S1] | M | ✅ *(v6)* și la emitenții străini (6-K: TSMC, ASML, ARM, Nebius), plus [S2] = textul ultimului 10-Q / 10-K / 20-F (ANL-26) |
| ANL-11 | Economie la Gemini: cercetarea web se refolosește până la următorul trimestru raportat (≤ 30 de zile), așa că o regenerare costă o singură cerere. La limita zilnică, mesaj clar și ultimul raport din ultimele 30 de zile | M | ✅ |
| ANL-12 | Raportul se scrie în limba din pagină de la momentul generării | S | ✅ |
| ANL-13 | **Generarea lungă nu depinde de o cerere HTTP deschisă.** Rulează ca job pe server, cu starea salvată (etapă, timp scurs), vizibilă și după ce închizi sau reîncarci pagina. Se poate anula, iar anularea oprește și generarea din LM Studio. Rezultatul fiecărei etape terminate se salvează. Dacă aplicația repornește: <ul><li>o generare începută e marcată „întreruptă” și are buton de **Reluare**, care sare peste etapele terminate;</li><li>o generare care doar aștepta în coadă se repune automat în coadă.</li></ul> *(propus; v2, rec. 1–2)* | M | ✅ `analysis_runs` + o coadă cu un fir; anularea închide fluxul către LM Studio; Reia sare peste etapele terminate |
| ANL-14 | Raportul local are buget de timp pe etape (cercetare web, raport), în locul unei singure limite de 60 de minute. Când se termină bugetul, aplicația nu dă eroare: <ul><li>cercetarea se oprește, iar raportul se scrie cu ce s-a strâns (marcat „cercetare trunchiată”);</li><li>un raport neterminat se salvează ca rezultat parțial, marcat ca atare.</li></ul> Vezi D1 *(v2, rec. 1–2)* | M | ✅ cercetare 20 min, raport 90 min, total 150 min (setări în `.env`) |
| ANL-15 | Aplicația numără cererile Gemini din ziua curentă (după ora Pacificului) și arată câte au rămas înainte de generare *(propus)* | S | ✅ „Gemini azi: x / 20”, cu oprire la limită (`GEMINI_DAILY_LIMIT`) |
| ANL-16 | Pagina arată ce s-a schimbat față de raportul anterior: verdictul, catalizatorii noi, metricile, 8-K și Form 4 noi, pragurile din „de urmărit” care au fost atinse. Diferența o calculează aplicația, fără apel AI *(propus; v2, rec. 14: urcat de la C la S, pentru că niciun sistem studiat nu o are)* | S | ✅ verdict, cifre, catalizatori, riscuri, 8-K nou, insideri; din 23.11 și pragurile din „de urmărit” ale raportului anterior sunt verificate automat față de noile date (`watch.py`): condiție îndeplinită / neîndeplinită / încă neraportat / nu e în datele verificate (segmente, ghidaj, CEO rămân neverificabile) |
| ANL-17 | Analiza arată și semnalul Reddit al companiei (mențiuni, sentiment, scor), dacă există *(propus)* | C | ✅ mențiunile pe 7 și 30 de zile, sentimentul, scorul și „hype risk”, sub numele companiei |
| ANL-18 | **Codul calculează, modelul scrie.** Toate cifrele derivate (creșteri, marje, CAGR, multipli, randamente, medianele competitorilor) le calculează aplicația și le dă un ID. Modelul scrie ID-ul (ex. `{F17}`), iar aplicația pune cifra formatată *(propus, v2, rec. 8)* | S | ◐ (22.11) `facts.py` calculează până la 45 de cifre cu ID (potențialul până la ținte, distanța față de intervalul de 52 de săptămâni, creșteri YoY / QoQ, marja brută în pp, surpriza medie, creșterea consensului, revizii, marja și randamentul FCF, numerar net, comparația cu mediana, insiderii); promptul le listează (secțiunea 1c), iar aplicația înlocuiește `{F…}` cu valoarea, verde la verificare. Netestat încă pe un model real; CAGR lipsește. *(v6)* registrul v2: până la 120 de ID-uri pe categorii (evaluare, creștere, estimări, bilanț, semnale, competitori), cu CAGR pe 3 ani, EV/FCF, regula lui 40, randamentul profitului, scorurile de bilanț, reacțiile la raportări, DCF invers, scenariile Burry, profitul acționarilor |
| ANL-19 | Verificatorul acceptă rotunjirile, unitățile (mil./mld.), perioadele fiscale și cifrele care se pot deriva din datele verificate. O cifră e albastră doar dacă apare în textul salvat al unei pagini citite la aceeași rulare. După schimbare se remăsoară Q-01 *(propus, v2, rec. 9)* | S | ◐ procentele calculabile din două valori verificate și pragurile standard; „albastru doar din textul capturat” era deja așa (`source_numbers`). *(v6)* verificatorul v2: tipuri din numele cheii (fără înmulțirea globală cu 100), semnul (o eroare de semn e roșie și numărată), numerele mici doar lângă etichete financiare, cifrele doar de la competitori marcate |
| ANL-20 | După verificare, un singur apel scurt repară doar frazele cu cifre roșii („înlocuiește cu un ID sau șterge”). Promptul interzice valorile alternative („între X și Y”) *(propus, v2, rec. 11)* | C | ◐ (22.11) `repair.py`: un apel scurt rescrie frazele cu cifre roșii, păstrate doar dacă au mai puține roșii; implicit doar pentru modelul local (`REPORT_REPAIR=local`; `all` include Gemini). Pagina arată frazele înainte / după. Netestat încă pe un model real. *(v6)* frazele roșii și cele cu semn greșit se trimit structurat (fără regex pe HTML), verdictul primul |
| ANL-21 | Modelul local primește context mic: din paginile citite doar fragmentele relevante, paginile deja citite din cache, ~10 știri deduplicate; raportul se poate scrie pe secțiuni. Gândirea rămâne cel puțin „low” pe turele cu unelte *(propus, v2, rec. 10)* | S | ◐ paragrafele relevante din paginile citite (5.000 din 30.000 de caractere), cache de pagini pe disc (7 zile; refuzurile o zi), cel mult 10 știri, fără aceeași poveste de la mai multe publicații; raportul pe secțiuni lipsește. ✅ *(v6)* raportul local în 3 pase cu prefix identic (cache KV), câte un punct de reluare pe pasă; paginile citite în turele anterioare se compactează (~600 de caractere) |
| ANL-22 | Analiza folosește o listă de surse credibile în engleză: surse primare (compania, SEC, agențiile de comunicate), presa financiară cu standarde editoriale (Reuters, AP, Bloomberg, WSJ, FT, CNBC, Barron's, MarketWatch, Morningstar …) și presa de specialitate a sectorului. Site-urile de promovare a acțiunilor, paginile generate automat, brokerii, rețelele sociale și motoarele AI nu se folosesc; celelalte doar când lista dă prea puține rezultate, marcate ca neverificate *(cerut 23.11)* | M | ✅ (23.11) `credible_sources.py`: căutările modelului local (blocate eliminate, celelalte doar sub 3 rezultate credibile și cel mult 2), citirea paginilor (refuzate cele blocate), știrile (blocate eliminate, celelalte doar sub 8 știri credibile, marcate), Gemini (regula în fiecare prompt cu Google Search; estimările atribuite unui site blocat se elimină). Căutările erau deja în engleză (us-en, Google News en-US); doar raportul se scrie în limba paginii |
| ANL-23 | Pagina companiei arată reacția acțiunii la ultimele 8 raportări (1 și 5 ședințe, față de SPY, lângă surpriza EPS) și creșterea pe care o presupune prețul (DCF invers, pe fluxul ultimelor 12 luni și pe al ultimului an fiscal, cu sensibilitate ±1 punct la rata de actualizare); ambele intră în DATE VERIFICATE *(cerut 24.11)* | S | ✅ (24.11) `valuation_signals.py`; ora anunțului din yfinance decide ziua reacției; nu pentru bănci și asigurători |
| ANL-24 | Pagina companiei verifică argumentul amortizării (Burry): investiții față de venituri, flux operațional și amortizare, durata de viață implicită a activelor și tendința ei, partea deja amortizată, plus un scenariu cu echipamentele amortizate în 3 ani; intră în DATE VERIFICATE și în riscurile profilurilor AI *(cerut 25.11)* | S | ✅ (25.11) `capex_depreciation.py`; anii fără lucrările în curs nu se compară; nu pentru bănci. (26.11) reevaluat cu căutare pe internet: duratele declarate verificate (Oracle 6, Nebius 5 adăugate), schimbările de politică afișate, scenariu realist (servere = 50% din investițiile pe 3 ani, ~68 mld. $/an pentru cei 5 mari, cât estimarea lui Burry) lângă limita superioară (~181 mld. $/an) |
| ANL-26 | Emitenții străini și textul rapoartelor periodice: [S1] din 6-K când nu există 8-K; seriile XBRL din `ifrs-full`, cu moneda marcată și fără amestec EUR / TWD cu USD; [S2] = MD&A (venituri, segmente, lichiditate, capex), RPO / backlog și durata de viață declarată a serverelor, extrase determinist din ultimul 10-Q / 10-K / 20-F, cu cifrele numărate „din surse" *(v6, WP-07)* | S | ✅ (27.11) `earnings_release.py`, `sec_filings_text.py`, `sec_edgar.reporting_basis`; verificat pe documentele reale: [S1] pentru TSM, ASML, ARM, NBIS; durata serverelor ca în tabelul verificat manual pentru MSFT 6, GOOGL 6, META 5,5, AMZN 5, ORCL 6. TSM, ASML și NBIS au în XBRL doar valori anuale (20-F), deci SEC nu le adaugă serii trimestriale |
| ANL-25 | Pagina companiei verifică argumentul răscumpărărilor (Burry, Nvidia): pe ultimii ani fiscali, fluxul de numerar liber, compensarea în acțiuni, răscumpărările, taxele plătite pentru angajați, variația numărului de acțiuni, costul de piață al acțiunilor date angajaților, partea din răscumpărări care doar l-a compensat și profitul rămas acționarilor; intră în DATE VERIFICATE și în riscurile profilurilor AI *(cerut 26.11)* | S | ✅ (26.11) `owner_earnings.py` + `sec_edgar.extract_annual` (taxele, din SEC); estimare la prețul mediu al anului; anii cu +10% acțiuni (achiziții) lăsați deoparte; băncile fără FCF |

### 4.6 Operare (OPS)

| ID | Cerință | P | Stare |
|---|---|---|---|
| OPS-01 | Joburi periodice: Reddit și ApeWisdom la 30 min, ranking la 60 min, fundamentale (cu prețurile zilnice pentru momentum și formularele SEC 4), earnings, backtest și backup zilnic. Rulează câte unul odată, cu blocare și istoric. La pornire, joburile întârziate rulează imediat | M | ✅ |
| OPS-02 | `/health`, `/metrics` (Prometheus), loguri JSON, `/admin/status` cu butonul „Rulează acum” | M | ✅ |
| OPS-03 | Comenzi CLI pentru fiecare job și pentru reprocesări (revalidare, recalcularea sentimentului) | M | ✅ |
| OPS-04 | Backup automat al bazei de date: zilnic, cu păstrarea ultimelor N copii *(propus)* | S | ✅ jobul `backup`, zilnic, păstrează ultimele 7 copii automate; *(v5)* înainte, păstrarea datelor (`compact`): scorurile orare mai vechi de 14 zile → ultimul pe zi |
| OPS-05 | Aplicația poate porni automat la logare (Task Scheduler), ca joburile și backtestul să nu aibă goluri. Vezi D4 *(propus)* | S | ◐ scriptul `scripts/install_autostart.ps1` există; îl rulezi tu dacă alegi D4 a) |
| OPS-06 | Oprirea aplicației (Ctrl+C, `--reload`) nu așteaptă după o generare în curs: aplicația o anulează, o marchează „întreruptă” și se oprește în câteva secunde *(propus, v2, rec. 3)* | S | ✅ |

---

## 5. Cerințe de calitate

| ID | Atribut | Cerință măsurabilă | Stare |
|---|---|---|---|
| Q-01 | Corectitudine | Cifrele despre evaluare, marje, consens, bilanț, ținte și insideri vin doar din DATE VERIFICATE. Pe un set de referință de ~10 tickere *(v2, rec. 12: de la 5)*, urmărit la fiecare versiune (verde / albastru / roșu, durată, apeluri de unelte): ≤ 10% din cifrele unui raport sunt roșii și niciuna nu apare în motivele verdictului. Ultimul test (AVGO, Gemini): 26 verzi / 6 albastre / 4 roșii (11%) | ◐ setul de referință e definit (10 tickere, câte unul sau mai multe pe profil de sector): `python -m app.cli quality` și `/admin/status`. Pe 27.11 sunt măsurate 6 din 10, cu 3,1% cifre roșii în total: AMAT, GOOGL, JPM (model local) și NVDA (Gemini) 0%, GEV 2%; AVGO (Gemini, 23.11) 17%, peste țintă. PLTR, XOM, LLY și COST n-au încă raport. *(v6)* poarta eliminatorie: ≤ 10% roșu, nicio roșie în verdict, nicio eroare de semn, niciun `{F…}` necunoscut, o constatare pe fiecare temă de sector; `cli quality --strict` iese cu cod 1 la un eșec |
| Q-02 | Timp de răspuns | Paginile se încarcă în < 1 s. La afișare nu se fac apeluri de rețea; ele pornesc doar din butoanele de generare și din joburi | ✅ graficul de preț, prima citire a fundamentalelor și întrebarea către LM Studio pornesc din pagină, după afișare (endpoint-uri JSON) |
| Q-03 | Durata analizei | <ul><li>Gemini: ≤ 2 min.</li><li>Local, fără web: ~6 min fără gândire, până la ~30 min cu gândire medie.</li><li>Local, cu web: în bugetul ales la D1.</li></ul> | ◐ |
| Q-04 | Cost | 0 lei pe lună: doar surse gratuite și Gemini pe planul gratuit (~20 de cereri/zi). Consum Gemini: <ul><li>3 cereri la prima analiză sau după un trimestru nou;</li><li>1 cerere la regenerare;</li><li>1 cerere pentru fiecare rezumat Reddit.</li></ul> | ✅ |
| Q-05 | Funcționare parțială | Aplicația merge și fără: cheie Gemini, LM Studio, email SEC, torch, OAuth Reddit. Fiecare lipsă e explicată în pagină, nu ascunsă | ✅ |
| Q-06 | Reziliență | O sursă externă căzută nu strică pagina. Un raport eșuat păstrează cercetarea web și arată raportul anterior. O repornire nu pierde joburi, pentru că cele întârziate se recuperează la pornire | ✅ o generare întreruptă se poate relua (ANL-13) |
| Q-07 | Securitate | <ul><li>Aplicația ascultă doar pe `127.0.0.1`.</li><li>Cheile stau în `.env`; cheile Gemini adăugate opțional din `/settings` stau în baza locală (`data/app.db` și copiile ei). Niciodată în loguri; în pagini doar mascate.</li><li>Căutarea web refuză adresele locale.</li><li>Textul de pe web nu poate da comenzi modelului.</li></ul> | ✅ (dacă expui aplicația în rețea, vezi ARHITECTURA §7). *(v5)* Redirecturile verificate pas cu pas, cererile POST de pe alte site-uri refuzate, fără scripturi și fonturi din CDN, Docker doar pe 127.0.0.1 |
| Q-08 | Conformitate | Respectă termenii API-ului Reddit și regula SEC (≤ 10 cereri/s, email de contact; aplicația face 5/s). User-Agent cinstit. Disclaimer în subsolul fiecărei pagini. Nu stochează date personale, în afara numelor publice ale utilizatorilor Reddit | ✅ |
| Q-09 | Testabilitate | Testele nu ating rețeaua, LM Studio sau Gemini. Toate trec înainte de orice commit (acum sunt 1690+, *(WP-09.5)*) | ✅ |
| Q-10 | Mentenabilitate | Modulele noi sub ~400 de linii. Textul din interfață e în engleză, prin `_()`, cu traducerea în `app/locales/ro`. Documentația se actualizează odată cu funcția | ✅ *(WP-09)* tabelele noi stau în `db/thesis_models.py`, ca `models.py` să rămână sub 400 de linii. *(WP-08)* toate fișierele din `app/` sub 400 de linii, verificat de un test; setările Gemini s-au mutat din `runtime_settings.py` în `gemini_settings.py`. *(v6)* `builder.py` are 350 de linii (scrierea raportului s-a mutat în `report_writer.py`); toate modulele sub 400. ◐ (27.11) `builder.py` a crescut la 436 de linii, peste țintă; restul sub 400. (22.11) după împărțire, cel mai mare modul era `builder.py` (408 linii); restul sub 400 (`pipeline.py`, `evaluation.py`, `page_excerpt.py`, `health_scores.py`, `form4.py`, `run_context.py`, `web/analysis_views.py` sunt noi) |
| Q-11 | Trasabilitate | Fiecare analiză își salvează intrările: date verificate, surse, cercetare, opțiuni, model, limbă. Așa un raport se poate reverifica față de datele lui | ✅ |

## 6. Constrângeri

- **Doar surse gratuite:**
  - yfinance (neoficial; se poate strica atunci când Yahoo schimbă ceva);
  - SEC EDGAR;
  - Google News și Yahoo RSS;
  - Reddit: arhiva Arctic Shift (gratuită, fără cheie) și ApeWisdom. RSS și JSON-ul public sunt blocate din 15.11.2026.
    *(v2)* Endpoint-urile `.json` fără autentificare întorc 403, iar din noiembrie 2025 aplicațiile OAuth noi au
    nevoie de aprobarea Reddit. Paginile oficiale cu regulile au refuzat accesul automat, deci informația vine din surse secundare (vezi D2);
  - căutare fără cheie (`ddgs`).
- **Limitele datelor gratuite:**
  - nu există consens istoric pentru venituri, OCF și marje;
  - estimările yfinance acoperă doar 2 trimestre și 2 ani fiscali.
- **Gemini** pe planul gratuit: ~20 de cereri/zi, cu resetare la miezul nopții, ora Pacificului.
- **GPU-ul de 16 GB:** Qwen3.8-27B nu încape complet și scrie ~3–5 token/s. Contextul de 32768 de tokeni e necesar pentru „gândire”.
- **LM Studio:** aplicația îl pornește prin comanda `lms` când e nevoie și încarcă modelul ales (`LOCAL_LLM_LOAD_MODEL`),
  care se descarcă singur după 60 de minute nefolosit. Testele nu ating LM Studio.
- **Python din Microsoft Store:** căile lungi din Windows sunt dezactivate, așa că torch a cerut o instalare specială.
- **Un singur dezvoltator,** fără CI.

## 7. În afara scopului

| Ce | De ce |
|---|---|
| Tranzacții, conectare la broker, ordine | Aplicația e de cercetare. |
| Sfaturi personalizate, recomandări de cumpărare | Vezi disclaimerul. |
| Mai mulți utilizatori, conturi, acces din internet | Aplicația are un singur utilizator și rulează local. |
| Burse din afara SUA | Validarea acceptă doar bursele americane. Emitenții străini listați în SUA (TSM, ASML) merg, dar nu au comunicat 8-K. |
| Prețuri în timp real, surse de date plătite | Costul ar trece de 0 lei/lună (Q-04). |
| PostgreSQL | MVP-ul cerea „migrare ușoară spre Postgres”, dar cu un singur utilizator nu e nevoie. SQLAlchemy + Alembic lasă oricum varianta deschisă. Scos din cerințe și din `docker-compose.yml` (D5, închisă). |

## 8. Decizii deschise

| ID | Întrebare | Variante | Recomandarea mea |
|---|---|---|---|
| D1 | Cât are voie să dureze raportul local cu căutare pe internet? NVDA a depășit 60 de minute. | <ul><li>**a)** limită de 2h, cu gândire medie;</li><li>**b)** gândire redusă (low) când caută pe web;</li><li>**c)** buget separat pe etape: cercetare ≤ 20 min, raport ≤ 90 min.</li></ul> | **c)**, după ANL-13. Cu generarea pe server, așteptarea nu mai blochează pagina, iar prioritatea ta e calitatea. Bugetul pe etape arată și unde se duce timpul. *(v3: implementat așa, cu valorile în `.env`.)* *(v2)* Plus **b)** în forma „low” pe turele cu unelte și contextul mic din ANL-21: durata vine din contextul mare și din gândirea la 3–5 token/s, nu din numărul de căutări (deja cel mult 6). |
| D2 | Ce sursă folosește aplicația pentru Reddit? *(v2: întrebarea s-a schimbat)* | <ul><li>**a)** ceri aprobare pentru o aplicație OAuth de tip „script”: din noiembrie 2025 Reddit aprobă manual, în ~7 zile, cu respingeri raportate; unele surse spun că cererile noi s-au oprit pe 2026-10-31 (neverificat);</li><li>**b)** rămâi doar pe RSS;</li><li>**c)** ApeWisdom pentru atenție, RSS pentru text, Arctic Shift pentru istoric (ING-05, ING-06).</li></ul> | Verifici întâi tu, pe support.reddithelp.com, dacă se mai acceptă cereri. Dacă da: **a)** + **c)**; dacă nu: **c)**. Recomandarea din versiunea 1 („~5 minute”) nu mai e valabilă. **Decis pe 22.11: c), partea ApeWisdom** (ING-05, implementat); Reddit RSS răspundea atunci cu 429. Arctic Shift (ING-06) rămâne de făcut. *(v4)* Făcut pe 23.11: Arctic Shift e sursa live implicită (ING-02) și a dat 2 ani de istoric (ING-06). |
| D3 | Ce rol are clasamentul Reddit cât timp nu e dovedit? | <ul><li>**a)** rămâne scorul principal;</li><li>**b)** devine un „radar de atenție” (ce se discută), iar decizia se ia din analiză;</li><li>**c)** colectăm date 2–3 luni și decidem după SCR-06;</li><li>**d)** *(v2)* testăm acum pe istoricul Arctic Shift (doar componentele Reddit, fiindcă Future Score nu are istoric) și confirmăm pe datele capturate live.</li></ul> | *(v2)* **b)** + **d)**. 2–3 luni de captură live nu ajung pentru un verdict (SCR-06), iar studiile arată deja că trendul e mai degrabă urmat de scăderi (SCR-07). *(v3: ponderea implicită a trendului e 0; varianta d) cere ING-06, încă nefăcut.)* *(v4)* **d) făcut:** pe 100 de săptămâni de istoric, componentele Reddit n-au semnal, deci au pondere 0; scorul folosește Future Score și momentumul (SCR-09). |
| D4 | Rulează aplicația continuu? | <ul><li>**a)** pornire automată la logare;</li><li>**b)** o pornești manual.</li></ul> | **a)**. Altfel trendul pe 7 zile și backtestul rămân cu goluri. *(v2)* Captura zilnică la aceeași oră face și evaluarea pe date (SCR-05) mai curată. *(v4)* Încă deschisă: scriptul `scripts/install_autostart.ps1` există, dar nu e instalat. |
| D5 | Scoatem PostgreSQL din cerințe? | da / nu | **da**. ✅ **Închisă** (WP-07B, 2026-12-24): serviciul `db` și volumul `pgdata` au fost scoase din `docker-compose.yml`; aplicația folosește doar SQLite. |
