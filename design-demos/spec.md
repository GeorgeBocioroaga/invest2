# Spec — invest2, reproiectarea paginii principale (clasamentul)

Intrarea comună pentru cele trei direcții. Spune ce trebuie să comunice pagina, nu cum arată.

## Ce e produsul
invest2 e o aplicație personală, locală, de cercetare a acțiunilor americane:
- află ce acțiuni se discută pe Reddit (ApeWisdom: mențiuni în 24 h, voturi, rang; Reddit RSS e blocat acum);
- le clasează după fundamentale (ponderi active: trend 0, sentiment 0,05, fundamentale 0,95);
- pentru o companie scrie un raport de analist cu un model AI, în care **fiecare cifră e verificată**:
  verde = din datele yfinance/SEC, verde punctat = calculată din două valori verificate, albastru = din sursele
  citite, roșu = negăsită. Raportul NVDA de azi: 18 verzi, 2 calculate, 2 din surse, 0 roșii.

## Public și context
Un singur utilizator (George), pe desktop zilnic (1440×900), uneori pe telefon (375). Deschide pagina ca să vadă
dintr-o privire: ce e solid fundamental printre acțiunile discutate, cât de proaspete sunt datele, și să intre
în analiza unei companii.

## Ce trebuie să comunice prima ecranare (în ordinea importanței)
1. Clasamentul: simbol, companie, scor total, scorul fundamental, atenția Reddit (mențiuni 24 h, variația față de
   ziua anterioară, rang ApeWisdom), prețul și variația, potențialul până la ținta analiștilor, avertismentul „hype risk”.
2. Prospețimea datelor: ultima captură ApeWisdom, Reddit RSS blocat, câte zile din ultimele 30 au date.
3. Intrarea în analiză: compania selectată, verdictul raportului (evaluare / momentum / încredere) și cifrele
   verificate pe culori.

## Ton
Calm, de încredere, instrument de cercetare. Nu cazinou de trading, nu hype. Atenția de pe Reddit e un semnal
de avertizare, nu o recomandare (studiile o leagă de scăderi ulterioare).

## Format (identic la toate trei)
- un fișier HTML, aceeași informație; prima ecranare la 1440×900, responsiv până la 375
- limba interfeței: română
- meniu: Clasament · Analiză · Performanță · Watchlist · Calendar · Setări · Stare; avertismentul juridic în subsol
- text ≥14px, etichete ≥12px, contrast text ≥4,5:1

## Constrângeri
- doar date reale din `data.json` (exportate din baza aplicației pe 22–23.11.2026); fără cifre inventate
- „Mișcările 24 h” existente compară cu capturi din iunie, deci sunt înșelătoare: nu apar în ciorne
- doar raportul NVDA e nou; pentru celelalte companii, starea „fără analiză încă” trebuie arătată cinstit

## Imagini
Fără fotografii. Imaginile sunt datele: prețul pe o lună (23 de închideri reale, yfinance) pentru 30 de tickere,
scorurile, mențiunile.
