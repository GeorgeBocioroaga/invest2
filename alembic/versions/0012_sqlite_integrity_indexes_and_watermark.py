"""SQLite integrity before foreign keys are enforced, plus the indexes the time-window queries need (WP-01)

- Orphan rows (a child whose parent row is missing) are removed before the app turns on PRAGMA foreign_keys:
  rows found by PRAGMA foreign_key_check are deleted, except a watchlist entry (the symbol gets a tickers row marked
  not valid and never checked, which the next validation fills in) and an analysis run (its analysis_id is cleared;
  the run stays in the history). Repeated until the check is clean, since deleting a comment can orphan a mention.
- Indexes: social_posts(created_utc), social_comments(created_utc), score_snapshots(as_of_ts), daily_prices(date).
- processed_at on social_posts and social_comments (WP-03): the processing job reads only rows not read yet.

Idempotent: init_db() (AUTO_CREATE_DB) may already have created the indexes and the columns at startup.

Revision ID: 0012_integrity_indexes_watermark
Revises: 0011_add_momentum_score
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = "0012_integrity_indexes_watermark"
down_revision = "0011_add_momentum_score"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_social_posts_created", "social_posts", ["created_utc"]),
    ("ix_social_comments_created", "social_comments", ["created_utc"]),
    ("ix_score_snapshots_ts", "score_snapshots", ["as_of_ts"]),
    ("ix_daily_prices_date", "daily_prices", ["date"]),
)
WATERMARK_TABLES = ("social_posts", "social_comments")
MAX_PASSES = 5


def _clean_orphans(bind) -> dict:
    removed: dict[str, int] = {}
    for _ in range(MAX_PASSES):
        violations = bind.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        if not violations:
            break
        for table, rowid, parent, _fkid in violations:
            if rowid is None:
                continue
            if table == "watchlist_items" and parent == "tickers":
                symbol = bind.exec_driver_sql("SELECT symbol FROM watchlist_items WHERE rowid = ?", (rowid,)).scalar()
                bind.exec_driver_sql("INSERT OR IGNORE INTO tickers (symbol, first_seen, is_valid) "
                                     "VALUES (?, CURRENT_TIMESTAMP, 0)", (symbol,))
                action = "tickers_added"
            elif table == "analysis_runs":
                bind.exec_driver_sql("UPDATE analysis_runs SET analysis_id = NULL WHERE rowid = ?", (rowid,))
                action = "analysis_runs_unlinked"
            else:
                bind.exec_driver_sql(f'DELETE FROM "{table}" WHERE rowid = ?', (rowid,))
                action = f"{table}_deleted"
            removed[action] = removed.get(action, 0) + 1
    return removed


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        removed = _clean_orphans(bind)
        if removed:
            print(f"0012: orphan rows handled: {removed}")
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    for name, table, columns in INDEXES:
        if table in tables and name not in {ix["name"] for ix in inspector.get_indexes(table)}:
            op.create_index(name, table, columns)
    for table in WATERMARK_TABLES:
        if table in tables and "processed_at" not in {c["name"] for c in inspector.get_columns(table)}:
            op.add_column(table, sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table in WATERMARK_TABLES:
        if "processed_at" in {c["name"] for c in inspector.get_columns(table)}:
            with op.batch_alter_table(table) as batch:
                batch.drop_column("processed_at")
    for name, table, _columns in INDEXES:
        if name in {ix["name"] for ix in inspector.get_indexes(table)}:
            op.drop_index(name, table_name=table)
