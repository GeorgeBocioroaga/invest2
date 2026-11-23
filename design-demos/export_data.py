"""Real data for the three design drafts (same content in all three)."""
import json, sys
sys.path.insert(0, r"C:\Users\George\Python\invest2")
from datetime import datetime
from app.db.session import SessionLocal
from app.web.queries import scoreboard, reddit_signal, latest_apewisdom
from app.services.analysis.store import latest_analysis
from app.web.analysis_views import report_view
from app.services.coverage import daily_coverage
from app.services.movers import compute_movers
from app.services.analysis import quality

def clean(o):
    if isinstance(o, datetime): return o.isoformat()
    if isinstance(o, dict): return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    return o

with SessionLocal() as db:
    rows = scoreboard(db, days=30, min_mentions=1, source="all")
    keep = ("symbol company_name total_score trend_score sentiment_score fundamental_score mentions ape_mentions "
            "current_price price_change_pct sector market_cap upside_pct earnings_growth_pct revenue_growth_pct "
            "analyst_label analyst_count peg hype_risk in_watchlist").split()
    board = [{k: r.get(k) for k in keep} for r in rows[:30]]
    row = latest_analysis(db, "NVDA")
    payload = json.loads(row.payload_json)
    rv = report_view(payload)
    rep = payload["report"]
    nvda = {
        "created_at": row.created_at, "provider": payload.get("report_provider"), "model": payload.get("report_model"),
        "profile": {k: payload["profile"].get(k) for k in ("name", "sector", "industry", "price", "market_cap", "forward_pe", "target_mean", "recommendation", "analysts")},
        "verdict": {axis: {"rating": v.get("rating"), "reason_html": str(rv["verdict"][axis]["motiv"])} for axis, v in rep["verdict"].items()},
        "summary_html": str(rv["rezumat"]),
        "fundamentals_html": [str(f["text"]) for f in rv["fundamentale"][:5]],
        "strengths": [{"title": s["titlu"], "detail_html": str(s["detaliu"])} for s in rv["puncte_forte"]],
        "risks": [{"title": r["titlu"], "detail_html": str(r["detaliu"]), "watch": r.get("semnal")} for r in rv["riscuri"]],
        "check": rv["check"],
        "reddit": reddit_signal(db, "NVDA"),
        "facts_count": len(payload.get("facts") or []),
        "price_history": payload.get("price_history_1y"),
    }
    cov = daily_coverage(db)
    data = {
        "generated": datetime.now().isoformat(timespec="minutes"),
        "board": board,
        "movers": compute_movers(db, window_hours=24, limit=5),
        "nvda": nvda,
        "coverage": {"covered": cov["covered"], "span": cov["span"], "days": cov["days"]},
        "quality": quality.summary(quality.reference_table(db)),
    }
json.dump(clean(data), open(r"C:\Users\George\Python\invest2\design-demos\data.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(board), "rows;", board[0]["symbol"], board[0]["total_score"], "| nvda check", nvda["check"], "| verdict", {k: v["rating"] for k, v in nvda["verdict"].items()})
