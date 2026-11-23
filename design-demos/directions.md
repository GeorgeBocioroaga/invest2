# Șase fișe de direcție (trei alese pentru versiuni complete)

Roata de stiluri: secunda 57 → web nr. 18 „galerie întunecată”, est nr. 10 „Hattori, decalaj jucăuș”.
Referințe reale: Linear (refs/board-2.jpg, văzut); Koyfin (refs/board2-2.jpg, văzut parțial: doar marginea
produsului, sub un banner de cookies); Fey (refs/board-1.jpg: site-ul arată doar anunțul că s-a alăturat
Wealthsimple, produsul nu se mai vede); Finviz Map (refs/board2-1.jpg: blocat de verificarea anti-bot, nevăzut).

---

## 1 · Cel mai bun designer — Edward Tufte (reținut) ✅ ALEASĂ → dir-1
- **Logică și sursă:** Tufte, *The Visual Display of Quantitative Information* și *Beautiful Evidence*:
  minigrafice („sparklines”) în rând cu textul, note pe margine, raportul cerneală/date.
- **Ce împrumută:** un tabel tipografic fără cutii, doar linii de 1px; în fiecare rând un minigrafic de preț
  (23 de puncte, ~120×22px) cu ultimul punct marcat; note pe o coloană laterală (~26% din lățime) lângă rândurile
  despre care spun ceva.
- **Ce nu împrumută:** hârtia crem și fontul ET Book (familia „hârtie caldă + serif” e și estetica implicită a
  modelelor AI). Aici: alb rece, serif Newsreader pentru text, IBM Plex Mono pentru cifre; culoarea doar pentru
  stări (verde / albastru / roșu de verificare, roșu scădere).
- **Material principal:** datele, ca grafic: 30 de minigrafice reale de preț și puncte de scor.
- **Schelet:** o singură coloană de lectură: titlu-propoziție scris din date, apoi tabelul; în dreapta, notele.
- **Unde e curajul:** titlul paginii e o propoziție scrisă din date („45 de acțiuni discutate; cele mai solide…”).
- **Forma din conținut:** aplicația e despre „codul calculează, modelul scrie”: pagina se citește ca nota unui analist.

## 2 · Cel mai bun designer — Studio Dumbar (îndrăzneț)
- **Ce ar împrumuta:** o identitate dinamică în care o formă simplă răspunde la date (aici: o bandă pe rând, lungimea =
  scorul, grosimea = atenția de pe Reddit), câmpuri de culoare mari.
- **Schelet:** benzi orizontale pe toată lățimea, una pe companie, ca un afiș cinetic.
- **De ce nu e aleasă:** ca „afișul îndrăzneț” e mai slabă decât 6 (forma nu are o idee proprie conținutului);
  benzile ar ascunde cifrele exacte, care sunt miezul aplicației. Rezervă.

## 3 · Referință reală — Linear ✅ ALEASĂ → dir-2
- **Logică și sursă:** linear.app (refs/board-2.jpg): aplicația se vede în pagină: listă densă, detaliu persistent,
  coloană de proprietăți.
- **Ce împrumută (mecanismul):** listă stânga + detaliu care rămâne deschis + coloană îngustă de proprietăți; navighezi
  cu tastatura (↑ ↓) și detaliul se schimbă pe loc. Măsurat pe captură: rânduri ~30px, meniu lateral ~16% din
  lățime, coloana de proprietăți ~18%, titlul de 64px față de textul de 15px.
- **Ce nu împrumută:** negrul cu gri și violet al Linear, fontul Inter Display, iconițele lui. Aici: cărbune cu o tentă
  verde-oliv (culoarea dolarului, foarte stinsă), Geist + Geist Mono, iar singurul sistem de culoare e cel de
  verificare (verde / albastru / roșu), care devine semnătura vizuală.
- **Material principal:** raportul NVDA real în detaliu, cu cifrele colorate după verificare; minigraficul pe o lună.
- **Schelet:** trei panouri: meniu + listă (30 de rânduri) | companie selectată | proprietăți (date, atenție, verificare).
- **Unde e curajul:** cifrele verificate pe culori ocupă centrul paginii principale, nu doar pagina de analiză.
- **Forma din conținut:** verificarea cifrelor e ce o deosebește de alte aplicații: ea e chipul.

## 4 · Referință reală — Koyfin
- **Ce ar împrumuta:** spațiu de lucru din panouri mici cu tabele compacte (Preț / Var. / %), antete de panou cu acțiuni.
- **De ce nu e aleasă:** văzut doar parțial; ca schelet seamănă cu 3 (panouri dense, întunecat) și ar fi a doua
  variantă „aplicație de terminal”. Rezervă.

## 5 · Roata — web nr. 18, galerie întunecată
- **Ce ar împrumuta:** fond aproape negru, o lucrare pe ecran cu înrămare amplă, metadate mici ca etichetele EXIF.
- **Aplicat:** fiecare companie din top expusă ca un grafic mare de preț, cu metadate mici (scor, atenție, verdict).
- **De ce nu e aleasă:** pune o companie pe ecran: densitatea scade de la 30 la ~3 pe ecranare, iar pagina se
  transformă în recuzită. Scoaterea procedeului ar face informația mai clară, deci e prea mult. Rezervă.

## 6 · Roata — est nr. 10, Hattori, decalaj jucăuș ✅ ALEASĂ → dir-3
- **Logică și sursă:** Hattori Kazunari (afișul „旗”, 2007: rasterul înlocuit cu dungi); eșantionul
  assets/style-specimens/east/10-hattori-playful-offset.jpg.
- **Ce împrumută (mecanismul):** un singur glif uriaș umplut cu două straturi de dungi orizontale decalate ca o
  tipărire nealiniată; jocul e concentrat într-un loc, iar coloana de informații e așezată cuminte.
- **Ce nu împrumută:** glifele chinezești, fontul ZCOOL KuaiLe, galbenul autocolant al eșantionului. Aici glifa e
  simbolul bursier al locului 1 (AVGO); cele două straturi de dungi sunt cele două forțe ale aplicației:
  **portocaliul Reddit** (atenția) și **albastrul de cerneală** (fundamentalele). Decalajul dintre straturi e
  calculat din date: cât de departe e atenția de fundamentale.
- **Material principal:** simbolul uriaș cu dungi, generat din date.
- **Schelet:** afiș sus (simbol uriaș + verdict + trei cifre), dedesubt grila „afișelor mici” pentru locurile 2–9 și
  apoi tabelul cuminte pentru restul.
- **Unde e curajul:** prima ecranare e un afiș despre o singură acțiune.
- **Forma din conținut:** tensiunea dintre ce se discută pe Reddit și ce e solid fundamental, desenată.
