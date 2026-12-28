"""Linia de comandă: python -m app.cli <comandă>

Exemple:
    python -m app.cli reddit          # ingestie + procesare
    python -m app.cli ranking
    python -m app.cli revalidate      # re-verifică toate tickerele valide cu regulile curente
    python -m app.cli rescore-sentiment   # recalculează sentimentul mențiunilor cu SENTIMENT_MODEL
    python -m app.cli show-config
    python -m app.cli quality          # cifre verzi / albastre / roșii pe setul de referință (fără rețea)
    python -m app.cli reddit-history   # importul istoric Arctic Shift (2 ani de titluri) + prețuri + backtest
    python -m app.cli ticker-precision # precizia extragerii tickerelor pe setul etichetat (TKR-03, fără rețea)
    python -m app.cli sentiment-eval   # metodele de sentiment pe mențiunile etichetate (SEN-03)
    python -m app.cli price-factors    # backtestul factorilor de preț pe prețurile zilnice (momentum etc.)
    python -m app.cli alerts           # caută evenimente noi (SEC, insideri, praguri, raportări, ținte), fără AI
    python -m app.cli compact          # retention: old hourly scores to one a day, old analysis stage outputs
    python -m app.cli reprocess        # reads the last 7 days of posts again (after changing the ticker rules)
    python -m app.cli backup           # retention, then the daily copy of data/app.db (VACUUM INTO)
    python -m app.cli db-upgrade       # a new copy of the database, then the Alembic migrations up to the latest
"""

from __future__ import annotations

import argparse
import json
import sys

from app.core.config import get_settings
from app.db.session import SessionLocal, init_db
from app.services.ticker_validator import revalidate_tickers
from app.tasks.jobs import JOBS, run_job


def print_ticker_precision() -> None:
    """TKR-03: the extraction rules on the hand-labelled mentions (eval/ticker_precision.jsonl)."""
    from app.services import ticker_precision as tp

    result = tp.report(get_settings().ticker_exclusions_set)
    pct = lambda v: "-" if v is None else f"{v:.1%}"  # noqa: E731
    print(f"{'kind':<10}{'n':>5}{'labelled ok':>13}{'now':>8}{'kept':>8}")
    for kind, v in result["per_kind"].items():
        print(f"{kind:<10}{v['n']:>5}{pct(v['before']):>13}{pct(v['now']):>8}{pct(v['kept']):>8}")
    print()
    print(f"weighted by how common each kind is: {pct(result['before'])} as labelled, {pct(result['now'])} with the "
          f"current rules (target {result['target']:.0%}); real tickers kept: {pct(result['kept'])}")
    for title, rows in (("no longer extracted (wrong before):", result["rejected_false"]),
                        ("REAL TICKERS LOST:", result["lost_true"])):
        if rows:
            print(title, ", ".join(f"#{r['n']} {r['symbol']}" for r in rows))


def print_sentiment_eval() -> None:
    """SEN-03: VADER and the app's method on the hand-labelled mentions (eval/sentiment_labels.jsonl)."""
    from app.services import sentiment_eval

    result = sentiment_eval.evaluate()
    print(f"{result['total']} labelled mentions, {result['vader']['n']} about the stock (the rest: not about it)")
    print(f"{'method':<34}{'Spearman':>9}{'bullish':>9}{'bearish':>9}{'neutral':>9}")
    for name, v in (("VADER + WSB lexicon", result["vader"]), (result["app_method"], result["app"])):
        cells = "".join(f"{a}/{b}".rjust(9) for a, b in (v["bullish"], v["bearish"], v["neutral"]))
        rho = "-" if v["spearman"] is None else f"{v['spearman']:.2f}"
        print(f"{name[:33]:<34}{rho:>9}{cells}")
    print("bullish / bearish: on the right side of +/-0.05; neutral: inside it")


def print_price_factors() -> None:
    """The price-factor backtest on daily_prices (saved for the performance page)."""
    from app.services import price_factors

    with SessionLocal() as db:
        result = price_factors.run_and_store(db)
    if not result.get("available"):
        print("no prices: run python -m app.cli reddit-history --skip-import first")
        return
    print(f"{result['weeks']} weeks {result['start']} -> {result['end']}, {result['symbols']} stocks, "
          f"{result['observations']} stock-weeks")
    print(f"{'factor':<10}{'h':>4}{'exp':>5}{'IC':>8}{'t indep':>9}{'1st':>8}{'2nd':>8}{'spread%':>9}  holds")
    for r in result["results"]:
        a, i, f, s, sp = r["all"], r["independent"], r["first_half"], r["second_half"], r["spread"]
        print(f"{r['factor']:<10}{r['horizon']:>4}{'+' if r['expected'] > 0 else '-':>5}{a['mean']!s:>8}"
              f"{i['t']!s:>9}{f['mean']!s:>8}{s['mean']!s:>8}{sp['mean']!s:>9}  {'yes' if r['holds'] else 'no'}")


def print_quality(symbols: list[str], strict: bool = False) -> int:
    """The reference-set table: per ticker the green / calculated / blue / red figures, the wrong signs and the
    dealbreaker gate. `strict`: exit with 1 when a measured ticker fails the gate (for scripts); returns 0 otherwise."""
    from app.services.analysis import quality

    with SessionLocal() as db:
        table = quality.reference_table(db, tuple(s.upper() for s in symbols) or quality.REFERENCE_SET)
    print(f"{'ticker':7} {'date':10} {'by':22} {'green':>5} {'calc':>4} {'blue':>4} {'red':>4} {'red%':>5} "
          f"{'verdict':>7} {'sign':>4} {'min':>5}  result")
    for row in table:
        if row["missing"]:
            print(f"{row['symbol']:7} (no saved report: generate one on /analiza/{row['symbol']})")
            continue
        c = row["counts"]
        by = f"{row.get('provider') or '-'}:{(row.get('model') or '-')[:14]}"
        minutes = f"{row['seconds'] / 60:.1f}" if row.get("seconds") else "-"
        print(f"{row['symbol']:7} {row['created_at']:%Y-%m-%d} {by:22} {c['ok']:5} {c['calc']:4} {c['src']:4} "
              f"{c['flag']:4} {row['red_share'] * 100:4.0f}% {row['verdict_red']:7} {row.get('sign_errors', 0):4} "
              f"{minutes:>5}  {'OK' if row['passes'] else 'FAIL: ' + ', '.join(row.get('failures') or [])}"
              f"{' (partial)' if row.get('partial') else ''}")
    total = quality.summary(table)
    print()
    print(f"{total['measured']} of {total['of']} measured, {total['passing']} pass "
          f"(at most {quality.RED_TARGET:.0%} red, none in the verdict); red overall {total['red_share']:.1%}")
    failing = total["measured"] - total["passing"]
    if strict and failing:
        print(f"strict: {failing} reference report(s) fail the dealbreaker gate")
        raise SystemExit(1)
    return 0


def run_db_upgrade(backup: bool) -> None:
    """D-06: the copy, then `alembic upgrade head`, with the schema version before and after."""
    from app.services import db_upgrade

    try:
        result = db_upgrade.upgrade_database(backup=backup)
    except db_upgrade.UpgradeError as exc:
        raise SystemExit(f"db-upgrade: {exc}") from exc
    print(f"backup:  {result.backup or 'none'}")
    print(f"version: {result.before or 'none'} -> {result.after}")
    print(f"foreign key violations: {result.foreign_key_violations}")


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
    sub.add_parser("reprocess", help="Reads every post and comment of the last 7 days again (the processing job "
                                     "reads each one once); after a change to the ticker rules")
    resc = sub.add_parser("rescore-sentiment",
                          help="Recalculează sentimentul mențiunilor existente cu metoda curentă (SENTIMENT_MODEL)")
    resc.add_argument("--days", type=int, default=None, help="Doar mențiunile din ultimele N zile (implicit: toate)")
    sub.add_parser("show-config", help="Afișează configurarea (fără secrete)")
    qual = sub.add_parser("quality", help="Calitatea rapoartelor salvate pe setul de referință (Q-01), fără rețea")
    qual.add_argument("symbols", nargs="*", help="Alte tickere decât setul de referință")
    qual.add_argument("--strict", action="store_true",
                      help="Exit code 1 if a measured ticker fails the dealbreaker gate (red > 10%, red in the "
                           "verdict, a wrong sign, an unknown {F…} id, a sector theme without a finding)")
    sub.add_parser("ticker-precision", help="Precizia extragerii tickerelor pe mențiunile etichetate (TKR-03)")
    sub.add_parser("sentiment-eval", help="Metodele de sentiment pe mențiunile etichetate manual (SEN-03)")
    sub.add_parser("price-factors", help="Backtestul factorilor de preț (momentum, maxim 52 săpt.) pe prețurile zilnice")
    upgrade = sub.add_parser("db-upgrade", help="Backs the database up, then brings its schema to the latest Alembic "
                                                "migration (stop the app first)")
    upgrade.add_argument("--no-backup", action="store_true", help="Skip the copy (only if you have just made one)")
    hist = sub.add_parser("reddit-history", help="Import istoric din arhiva Arctic Shift (titluri de postări), apoi "
                                                 "prețurile zilnice și backtestul istoric")
    hist.add_argument("--since", default=None, help="Prima zi (implicit: acum 2 ani)")
    hist.add_argument("--until", default=None, help="Ultima zi (implicit: ieri)")
    hist.add_argument("--subreddits", default=None, help="Listă separată prin virgulă (implicit: cele active din setări)")
    hist.add_argument("--skip-import", action="store_true", help="Doar prețurile și backtestul")
    hist.add_argument("--skip-prices", action="store_true", help="Fără descărcarea prețurilor")
    args = parser.parse_args()

    if args.command == "ticker-precision":
        print_ticker_precision()
        return
    if args.command == "sentiment-eval":
        print_sentiment_eval()
        return
    if args.command == "price-factors":
        init_db()
        print_price_factors()
        return
    if args.command == "db-upgrade":  # before init_db(): the copy must hold the database as it was
        run_db_upgrade(backup=not args.no_backup)
        return
    if args.command == "show-config":
        data = get_settings().model_dump()
        for key in ("GEMINI_API_KEY", "REDDIT_CLIENT_SECRET"):
            if data.get(key):
                data[key] = "***"
        print(json.dumps(data, indent=2, default=str))
        return

    init_db()
    if args.command == "quality":
        print_quality(args.symbols, strict=args.strict)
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
    if args.command == "reprocess":
        from app.services.aggregations import compute_daily_aggs, process_posts

        with SessionLocal() as db:
            stats = {"process": process_posts(db, get_settings(), reprocess=True),
                     "aggregations": compute_daily_aggs(db)}
        print(json.dumps(stats, indent=2, default=str))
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
