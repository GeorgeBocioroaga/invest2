import argparse

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services.aggregations import compute_daily_aggs, process_posts
from sqlalchemy import select

from app.db.models import Ticker
from app.services.finance_provider import get_ratios_and_financials
from app.services.ranking import rank_all
from app.services.reddit_ingest import ingest_all_subreddits


def main() -> None:
    parser = argparse.ArgumentParser(description="Invest2 CLI")
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("ingest", help="Run Reddit ingest now")
    subparsers.add_parser("process", help="Run ticker extraction + aggregations")
    subparsers.add_parser("fundamentals", help="Refresh fundamentals snapshots")
    subparsers.add_parser("rank", help="Compute ranking scores")
    subparsers.add_parser("show-config", help="Print config values")

    args = parser.parse_args()

    if args.command == "show-config":
        settings = get_settings()
        print(settings.model_dump())
        return

    if args.command == "ingest":
        settings = get_settings()
        with SessionLocal() as db:
            stats = ingest_all_subreddits(db, settings)
        print(stats)
        return

    if args.command == "process":
        settings = get_settings()
        with SessionLocal() as db:
            posts_stats = process_posts(db, settings)
            agg_stats = compute_daily_aggs(db)
        print({"process": posts_stats, "aggregations": agg_stats})
        return

    if args.command == "fundamentals":
        settings = get_settings()
        with SessionLocal() as db:
            symbols = [t.symbol for t in db.execute(select(Ticker)).scalars().all()]
            results = []
            for symbol in symbols:
                results.append({"symbol": symbol, "metrics": get_ratios_and_financials(db, symbol)})
            db.commit()
        print({"fundamentals": results})
        return

    if args.command == "rank":
        settings = get_settings()
        with SessionLocal() as db:
            results = rank_all(db, settings)
        print({"rank": results})
        return

    parser.print_help()


if __name__ == "__main__":
    main()
