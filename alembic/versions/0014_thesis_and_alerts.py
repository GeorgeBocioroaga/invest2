"""add investment_theses, thesis_journal_entries and market_alerts (the thesis desk and the alert center, WP-09)

Idempotent: init_db() (AUTO_CREATE_DB) may already have created the tables and their indexes at startup.

Revision ID: 0014_thesis_and_alerts
Revises: 0013_multifactor_v2
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa

revision = "0014_thesis_and_alerts"
down_revision = "0013_multifactor_v2"
branch_labels = None
depends_on = None


def _theses() -> tuple:
    return (
        sa.Column("symbol", sa.String(10), sa.ForeignKey("tickers.symbol"), primary_key=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("conviction", sa.Integer(), nullable=True),
        sa.Column("thesis_summary", sa.Text(), nullable=True),
        sa.Column("bull_case", sa.Text(), nullable=True),
        sa.Column("bear_case", sa.Text(), nullable=True),
        sa.Column("invalidation_criteria", sa.Text(), nullable=True),
        sa.Column("target_entry_price", sa.Float(), nullable=True),
        sa.Column("target_exit_price", sa.Float(), nullable=True),
        sa.Column("custom_rules_json", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def _journal() -> tuple:
    return (
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(10), sa.ForeignKey("tickers.symbol"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_type", sa.String(24), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("price_at_entry", sa.Float(), nullable=True),
        sa.Column("spy_price_at_entry", sa.Float(), nullable=True),
        sa.Column("analysis_id", sa.Integer(), sa.ForeignKey("company_analyses.id"), nullable=True),
    )


def _alerts() -> tuple:
    return (
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_key", sa.String(180), nullable=False),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("event_key", name="uq_market_alerts_event_key"),
    )


TABLES = (("investment_theses", _theses), ("thesis_journal_entries", _journal), ("market_alerts", _alerts))
INDEXES = (
    ("ix_thesis_journal_entries_symbol", "thesis_journal_entries", ["symbol"]),
    ("ix_thesis_journal_symbol_created", "thesis_journal_entries", ["symbol", "created_at"]),
    ("ix_market_alerts_symbol", "market_alerts", ["symbol"]),
    ("ix_market_alerts_state_created", "market_alerts", ["dismissed_at", "read_at", "created_at"]),
)


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for table, columns in TABLES:
        if table not in existing:
            op.create_table(table, *columns())
    inspector = sa.inspect(bind)  # again: the first one remembers the tables it saw
    for name, table, columns in INDEXES:
        if name not in {ix["name"] for ix in inspector.get_indexes(table)}:
            op.create_index(name, table, columns)


def downgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    for table, _columns in reversed(TABLES):  # their indexes go with them
        if table in existing:
            op.drop_table(table)
