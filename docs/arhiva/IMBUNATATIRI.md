# Invest2 — Pachet îmbunătățiri (2026-06-10)

7 fișiere actualizate + 1 serviciu nou + teste noi. **Fără migrare DB** — toate
schimbările folosesc schema existentă. Toate testele trec (25/25).

---

## Rezumat schimbări

| # | Fișier | Schimbare | Impact |
|---|---|---|---|
| 1 | `app/services/ranking.py` | **Ponderi adaptive** când lipsesc datele analyst | Rezolvă problema #1: Future Score = 0 nu mai îngroapă ~40% din acțiuni |
| 2 | `app/services/future_scoring.py` | Expune `weight_coverage` (acoperirea datelor 0–1) | Suportă #1; vizibil în explanation ca `data_coverage_pct` |
| 3 | `app/services/sentiment.py` | **Lexicon financiar WSB** peste VADER (~45 termeni) | "tendies", "mooning", "bagholder", "guh", "drilling" detectate corect |
| 4 | `app/services/reddit_scoring.py` | **Detectare spike prin z-score** în loc de raportul trend_24h | Mai puține alarme false pe tickere volatile; spike-urile reale ies în evidență |
| 5 | `app/services/aggregations.py` | **FIX: `unique_authors_count` nu era calculat niciodată** | Factorul anti-pump (diversity) funcționează acum pe autori reali |
| 6 | `app/services/movers.py` | **NOU: Top Movers** — Δ scor pe 24h (risers/fallers/fresh) | Răspunde la "ce s-a schimbat azi?", nu doar "ce e sus" |
| 7 | `app/services/backtest.py` | FIX `pending_count` (`__length_hint__` → COUNT), + mediană și exces SPY per quartile | Statistici corecte și mai bogate în /performance |
| 8 | `app/core/config.py` | 3 setări noi (vezi mai jos) | Tot configurabil, tot dezactivabil |
| 9 | `tests/test_scoring.py` | **Înlocuiește testele picate** (datoria tehnică din project_map §14) | 25 teste, rulează fără rețea |

---

## 1. Ponderi adaptive — fix-ul principal

**Problema veche:** yfinance nu returnează date analyst pentru small caps →
Future Score = 0 → cu pondere 70%, acțiunea pierdea automat 70% din scorul posibil,
indiferent cât de puternic era semnalul Reddit.

**Soluția:** ponderea Future se scalează cu acoperirea datelor și diferența se
redistribuie pro-rata către trend + sentiment:

```
coverage = 1.0  → ponderi neschimbate (0.20 / 0.10 / 0.70)
coverage = 0.35 → 0.367 / 0.183 / 0.45
coverage = 0.0  → 0.667 / 0.333 / 0.0
```

Lipsa datelor rămâne vizibilă printr-o penalizare separată `low_data`
(default 8.0 × procentul lipsă), astfel încât o acțiune cu date complete
păstrează avantaj corect față de una identică fără date.

**Exemplu concret** (trend=80, sentiment=60, zero date analyst):
- Vechi: `0.2×80 + 0.1×60 + 0.7×0 = 22.0`
- Nou: `0.667×80 + 0.333×60 − 8.0 = 65.3`

În `explanation_json` apar acum: `effective_weights`, `future_data_coverage`,
`penalties.low_data` — vizibile direct dacă le afișezi în UI.

## 2. Lexicon WSB pentru sentiment

VADER de bază nu vede limbajul Reddit de investiții. Am adăugat ~45 de termeni
cu valențe în scala VADER (−4..+4): tendies, mooning, rocket, stonks, hodl,
undervalued, moass / bagholder, guh, drilling, tanked, rugpull, overvalued,
downgrade, dilution, delisted etc. Doar token-uri cu sens financiar clar,
fără cuvinte ambigue.

Verificat: *"TSLA to the moon, tendies incoming"* → pozitiv;
*"guh... bagholders everywhere, stock keeps drilling"* → negativ.
Ambele erau ~neutre înainte.

## 3. Z-score burst detection

Raportul simplu `azi / media_7d` nu distingea între un ticker natural volatil
și un spike real. Acum: `z = (mențiuni_24h − media_7d) / deviația_standard_7d`,
multiplicator `1 + 0.15×z` clampat [0.5, 2.0]. Zilele fără mențiuni contează
ca 0 în istoric (serie completă, nu doar zilele cu activitate).
`burst_multiplier` și `mentions_24h` apar în explanation → `signal_quality`.

## 4. Fix anti-pump real

`unique_authors_count` exista în model și era folosit de diversity factor,
dar **nu era niciodată populat** — diversity cădea mereu pe fallback-ul
unique_posts. Acum se calculează din autorii reali ai postărilor/comentariilor
(batch query chunk-uit la 800 pentru limita SQLite; `[deleted]` și
`AutoModerator` excluși). Bonus: mențiunile din comentarii primesc acum
subreddit-ul postării părinte (era `None`).

## 5. Top Movers — serviciu nou

`compute_movers(db, window_hours=24, limit=10)` → risers / fallers / fresh,
doar din `score_snapshots` existente.

**Endpoint de adăugat în `app/web/routes.py`:**

```python
from app.services.movers import compute_movers

@router.get("/api/movers")
def api_movers(window: int = 24, limit: int = 10, db: Session = Depends(get_db)):
    return JSONResponse(compute_movers(db, window_hours=window, limit=limit))
```

**Card opțional pentru dashboard** (de pus în `index.html`, deasupra tabelului):

```html
<div id="movers" style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:16px"></div>
<script>
fetch('/api/movers?limit=5').then(r => r.json()).then(d => {
  const fmt = (items, title, color) => items.length ? `
    <div style="flex:1;min-width:220px;border:1px solid #ddd;border-radius:8px;padding:10px">
      <strong>${title}</strong>
      ${items.map(i => `<div style="display:flex;justify-content:space-between;margin-top:6px">
        <a href="/ticker/${i.symbol}">${i.symbol}</a>
        <span style="color:${color}">${i.delta !== undefined ? (i.delta > 0 ? '+' : '') + i.delta : i.score_now}</span>
      </div>`).join('')}
    </div>` : '';
  document.getElementById('movers').innerHTML =
    fmt(d.risers, '▲ Creșteri 24h', 'green') +
    fmt(d.fallers, '▼ Scăderi 24h', 'red') +
    fmt(d.fresh, '✦ Noi în ranking', '#666');
});
</script>
```

---

## Instalare

1. Copiază fișierele din arhivă peste cele existente (păstrează structura `app/...`):
   - `app/core/config.py`
   - `app/services/sentiment.py`, `future_scoring.py`, `reddit_scoring.py`,
     `ranking.py`, `aggregations.py`, `backtest.py`, `movers.py` (nou)
   - `tests/test_scoring.py` (înlocuiește-l pe cel vechi picat)
2. Adaugă endpoint-ul `/api/movers` în `routes.py` (snippet mai sus). Opțional cardul în `index.html`.
3. (Opțional) în `.env`:

```env
PENALTY_LOW_DATA=8.0            # penalizare maximă pentru date analyst lipsă
LOW_DATA_PENALTY_ENABLED=true
WSB_LEXICON_ENABLED=true        # lexicon financiar pentru VADER
```

4. Repornește aplicația. **Nu e nevoie de migrare Alembic.**
5. Verificare: `pytest tests/test_scoring.py -q` → 25 passed, apoi
   `POST /admin/rank/now` și uită-te în explanation la `effective_weights`
   și `future_data_coverage`.

## Note

- Scorurile totale se vor schimba la primul ranking după instalare (acțiunile
  fără date analyst urcă; e comportamentul dorit). Backtesting-ul va măsura
  în timp dacă noul scoring corelează mai bine cu randamentele.
- Sentimentul recalculat cu lexiconul WSB se aplică doar mențiunilor **noi**;
  cele vechi păstrează scorul VADER de la momentul procesării. Dacă vrei
  recalculare retroactivă, șterge mențiunile din ultimele 7 zile și rulează
  `POST /admin/process/now`.
- Dacă vrei comportamentul vechi exact: `LOW_DATA_PENALTY_ENABLED=false` +
  `WSB_LEXICON_ENABLED=false` și ignoră movers — restul sunt fix-uri pure.
