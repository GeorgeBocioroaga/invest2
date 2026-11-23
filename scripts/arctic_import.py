"""Runs only the Arctic Shift import (all active subreddits, the last 2 years), resumable; the prices and the
backtest come after: python -m app.cli reddit-history --skip-import. Used to run the long import in the background:

    python scripts/arctic_import.py >> data/arctic_import.log 2>&1
"""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings  # noqa: E402
from app.db.session import SessionLocal, init_db  # noqa: E402
from app.services import reddit_history  # noqa: E402
from app.services.arctic_shift import ArcticShift  # noqa: E402
from app.services.runtime_settings import get_active_subreddits  # noqa: E402

if __name__ == "__main__":
    init_db()
    until = date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date.today() - timedelta(days=1)
    since = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else until - timedelta(days=730)
    with SessionLocal() as db:
        subreddits = get_active_subreddits(db, get_settings())
        valid = reddit_history.valid_symbols(db)
        api = ArcticShift()
        try:
            for subreddit in subreddits:
                print(f"[{subreddit}] {since} -> {until}", flush=True)
                result = reddit_history.import_subreddit(
                    db, api, subreddit, since, until, valid,
                    progress=lambda p: print(f"  {p['subreddit']}: {p['reached']}, {p['posts']} posts, "
                                             f"{p['requests']} requests", flush=True))
                print(f"  done: {result}", flush=True)
        finally:
            api.close()
    print("IMPORT FINISHED", flush=True)
