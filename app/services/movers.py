from __future__ import annotations

"""
Top Movers (NOU, 2026-06)

Răspunde la întrebarea cea mai utilă pentru un radar de investiții:
"Ce s-a SCHIMBAT azi?" — nu doar "ce e sus în clasament" (care e adesea static).

Compară cel mai recent ScoreSnapshot per simbol cu snapshot-ul de dinainte de
fereastra de timp (default 24h) și returnează:
  - risers:  cele mai mari creșteri de scor
  - fallers: cele mai mari scăderi de scor
  - fresh:   simboluri apărute în ranking abia în fereastra curentă

Nu necesită migrare DB — folosește exclusiv score_snapshots existente.
Endpoint sugerat (vezi IMBUNATATIRI.md): GET /api/movers?window=24&limit=10
"""

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.db.models import ScoreSnapshot, Ticker


def compute_movers(db: Session, window_hours: int = 24, limit: int = 10,
                   min_abs_delta: float = 0.5) -> dict[str, Any]:
    now = datetime.now(tz=timezone.utc)
    cutoff = now - timedelta(hours=window_hours)

    latest_sub = (
        select(ScoreSnapshot.symbol.label("symbol"),
               func.max(ScoreSnapshot.as_of_ts).label("ts"))
        .group_by(ScoreSnapshot.symbol)
        .subquery()
    )
    baseline_sub = (
        select(ScoreSnapshot.symbol.label("symbol"),
               func.max(ScoreSnapshot.as_of_ts).label("ts"))
        .where(ScoreSnapshot.as_of_ts <= cutoff)
        .group_by(ScoreSnapshot.symbol)
        .subquery()
    )

    L = aliased(ScoreSnapshot)
    B = aliased(ScoreSnapshot)

    rows = db.execute(
        select(L, B)
        .join(latest_sub, (L.symbol == latest_sub.c.symbol) & (L.as_of_ts == latest_sub.c.ts))
        .outerjoin(baseline_sub, baseline_sub.c.symbol == L.symbol)
        .outerjoin(B, (B.symbol == baseline_sub.c.symbol) & (B.as_of_ts == baseline_sub.c.ts))
    ).all()

    # Dedup pe simbol (în caz de timestamps identice)
    by_symbol: dict[str, tuple] = {}
    for latest, baseline in rows:
        if latest.symbol not in by_symbol:
            by_symbol[latest.symbol] = (latest, baseline)

    symbols = list(by_symbol.keys())
    names: dict[str, str | None] = {}
    if symbols:
        for i in range(0, len(symbols), 800):
            chunk = symbols[i:i + 800]
            for sym, name in db.execute(
                select(Ticker.symbol, Ticker.company_name).where(Ticker.symbol.in_(chunk))
            ).all():
                names[sym] = name

    changed: list[dict[str, Any]] = []
    fresh: list[dict[str, Any]] = []
    for symbol, (latest, baseline) in by_symbol.items():
        if latest.total_score is None:
            continue
        item_base = {
            "symbol": symbol,
            "company_name": names.get(symbol),
            "score_now": round(latest.total_score, 2),
            "ts_now": latest.as_of_ts.isoformat() if latest.as_of_ts else None,
        }
        if baseline is None or baseline.total_score is None:
            # Apărut în ranking abia în fereastra curentă
            if latest.as_of_ts and latest.as_of_ts.replace(tzinfo=timezone.utc) > cutoff:
                fresh.append(item_base)
            continue
        delta = latest.total_score - baseline.total_score
        if abs(delta) < min_abs_delta:
            continue
        changed.append({
            **item_base,
            "score_prev": round(baseline.total_score, 2),
            "delta": round(delta, 2),
            "ts_prev": baseline.as_of_ts.isoformat() if baseline.as_of_ts else None,
        })

    risers = sorted([c for c in changed if c["delta"] > 0], key=lambda c: c["delta"], reverse=True)[:limit]
    fallers = sorted([c for c in changed if c["delta"] < 0], key=lambda c: c["delta"])[:limit]
    fresh = sorted(fresh, key=lambda c: c["score_now"], reverse=True)[:limit]

    return {
        "window_hours": window_hours,
        "generated_at": now.isoformat(),
        "risers": risers,
        "fallers": fallers,
        "fresh": fresh,
        "symbols_compared": len(changed),
    }
