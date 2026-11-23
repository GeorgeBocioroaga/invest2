"""Linia de comandă: python -m app.cli <comandă>

Exemple:
    python -m app.cli reddit          # ingestie + procesare
    python -m app.cli ranking
    python -m app.cli revalidate      # re-verifică toate tickerele valide cu regulile curente
    python -m app.cli rescore-sentiment   # recalculează sentimentul mențiunilor cu SENTIMENT_MODEL
    python -m app.cli show-config
    python -m app.cli quality          # cifre verzi / albastre / roșii pe setul de referință (fără rețea)
    python -m app.cli reddit-history   # importul istoric Arctic Shift (2 ani de titluri) + prețuri + backtest
"""

from __future__ import annotations

import argparse
import json
import sys

from app.core.config import get_settings
from app.db.session import SessionLocal, init_db
from app.services.ticker_validator import revalidate_tickers
from app.tasks.jobs import JOBS, run_job


def print_quality(symbols: list[str]) -> None:
    """The reference-set table: per ticker the green / calculated / blue / red figures and the verdict check."""
    from app.services.analysis import quality

    with SessionLocal() as db:
        table = quality.reference_table(db, tuple(s.upper() for s in symbols) or quality.REFERENCE_SET)
    print(f"{'ticker':7} {'date':10} {'by':22} {'green':>5} {'calc':>4} {'blue':>4} {'red':>4} {'red%':>5} "
          f"{'verdict':>7} {'min':>5}  result")
    for row in table:
        if row["missing"]:
            print(f"{row['symbol']:7} (no saved report: generate one on /analiza/{row['symbol']})")
            continue
        c = row["counts"]
        by = f"{row.get('provider') or '-'}:{(row.get('model') or '-')[:14]}"
        minutes = f"{row['seconds'] / 60:.1f}" if row.get("seconds") else "-"
        print(f"{row['symbol']:7} {row['created_at']:%Y-%m-%d} {by:22} {c['ok']:5} {c['calc']:4} {c['src']:4} "
              f"{c['flag']:4} {row['red_share'] * 100:4.0f}% {row['verdict_red']:7} {minutes:>5}  "
              f"{'OK' if row['passes'] else 'FAIL'}{' (partial)' if row.get('partial') else ''}")
    total = quality.summary(table)
    print()
    print(f"{total['measured']} of {total['of']} measured, {total['passing']} pass "
          f"(at most {quality.RED_TARGET:.0%} red, none in the verdict); red overall {total['red_share']:.1%}")


def run_reddit_history(args) -> None:
    """ING-06: the Arctic Shift import (resumable), the daily prices, then the historical backtest (cached)."""
    from datetime import date, timedelta

    from app.services import history_backtest, reddit_history
    from app.services.arctic_shift import ArcticShift
    from app.services.runtime_settings import get_active_subreddits

    settings = get_settings()
    until = date.fromisoformat(args.until) if args.until else date.today() - timedelta(days=1)
    since = date.fromisoformat(args.since) if args.since else until - timedelta(days=730)
    with SessionLocal() as db:
        subreddits = [s.strip() for s in args.subreddits.split(",")] if args.subreddits else get_active_subreddits(db, settings)
        if not args.skip_import:
            valid = reddit_history.valid_symbols(db)
            api = ArcticShift()
            try:
                for subreddit in subreddits:
                    print(f"[{subreddit}] {since} → {until}", flush=True)
                    result = reddit_history.import_subreddit(
                        db, api, subreddit, since, until, valid,
                        progress=lambda p: print(f"  {p['subreddit']}: până la {p['reached']}, {p['posts']} postări, "
                                                 f"{p['requests']} cereri", flush=True))
                    print(f"  gata: {result}", flush=True)
            finally:
                api.close()
        if not args.skip_prices:
            symbols = reddit_history.discussed_symbols(db)
            print(f"prețuri: {len(symbols)} simboluri discutate", flush=True)
            print(f"  {reddit_history.import_prices(db, symbols, since - timedelta(days=40), until)}", flush=True)
        result = history_backtest.run_and_store(db)
        print(f"backtest: {result.get('summary')}", flush=True)


def main() -> None:
    # Consola Windows redirecționată folosește cp1252: diacriticele nu trebuie să oprească comanda
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Invest2 CLI")
    sub = parser.add_subparsers(dest="command")
    for name, spec in JOBS.items():
        sub.add_parser(name, help=spec.description)
    sub.add_parser("rank", help="Alias pentru ranking")
    reval = sub.add_parser("revalidate", help="Re-verifică tickerele valide cu regulile actuale (apeluri yfinance)")
    reval.add_argument("--all", action="store_true", help="Toate tickerele valide, nu doar cele fără nume")
    resc = sub.add_parser("rescore-sentiment",
                          help="Recalculează sentimentul mențiunilor existente cu metoda curentă (SENTIMENT_MODEL)")
    resc.add_argument("--days", type=int, default=None, help="Doar mențiunile din ultimele N zile (implicit: toate)")
    sub.add_parser("show-config", help="Afișează configurarea (fără secrete)")
    qual = sub.add_parser("quality", help="Calitatea rapoartelor salvate pe setul de referință (Q-01), fără rețea")
    qual.add_argument("symbols", nargs="*", help="Alte tickere decât setul de referință")
    hist = sub.add_parser("reddit-history", help="Import istoric din arhiva Arctic Shift (titluri de postări), apoi "
                                                 "prețurile zilnice și backtestul istoric")
    hist.add_argument("--since", default=None, help="Prima zi (implicit: acum 2 ani)")
    hist.add_argument("--until", default=None, help="Ultima zi (implicit: ieri)")
    hist.add_argument("--subreddits", default=None, help="Listă separată prin virgulă (implicit: cele active din setări)")
    hist.add_argument("--skip-import", action="store_true", help="Doar prețurile și backtestul")
    hist.add_argument("--skip-prices", action="store_true", help="Fără descărcarea prețurilor")
    args = parser.parse_args()

    if args.command == "show-config":
        data = get_settings().model_dump()
        for key in ("GEMINI_API_KEY", "REDDIT_CLIENT_SECRET"):
            if data.get(key):
                data[key] = "***"
        print(json.dumps(data, indent=2, default=str))
        return

    init_db()
    if args.command == "quality":
        print_quality(args.symbols)
        return
    if args.command == "reddit-history":
        run_reddit_history(args)
        return
    from app.services import gemini_quota

    gemini_quota.install()  # Reddit summaries etc. count against the same daily Gemini limit
    if args.command == "revalidate":
        with SessionLocal() as db:
            stats = revalidate_tickers(db, only_suspicious=not args.all)
            db.commit()
        print(json.dumps(stats, indent=2))
        return
    if args.command == "rescore-sentiment":
        from app.services.aggregations import rescore_sentiment

        with SessionLocal() as db:
            stats = rescore_sentiment(db, days=args.days)
        print(json.dumps(stats, indent=2, default=str))
        print("Scorurile din ranking se actualizează la următoarea rulare: python -m app.cli ranking")
        return

    name ="ranking" if args.command == "rank" else args.command
    if name in JOBS:
        print(json.dumps(run_job(name), indent=2, default=str))
        return

    parser.print_help()


if __name__ == "__main__":
    main()
