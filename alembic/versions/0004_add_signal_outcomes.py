"""add signal_outcomes table for backtesting

Revision ID: 0004_add_signal_outcomes
Revises: 0003_add_future_fields
Create Date: 2026-06-04
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_add_signal_outcomes"
down_revision = "0003_add_future_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signal_outcomes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(length=10), sa.ForeignKey("tickers.symbol"), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("as_of_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_score", sa.Float(), nullable=True),
        sa.Column("trend_score", sa.Float(), nullable=True),
        sa.Column("sentiment_score", sa.Float(), nullable=True),
        sa.Column("fundamental_score", sa.Float(), nullable=True),
        sa.Column("mentions", sa.Integer(), nullable=True),
        sa.Column("entry_price", sa.Float(), nullable=True),
        sa.Column("return_7d_pct", sa.Float(), nullable=True),
        sa.Column("return_30d_pct", sa.Float(), nullable=True),
        sa.Column("bench_return_7d_pct", sa.Float(), nullable=True),
        sa.Column("bench_return_30d_pct", sa.Float(), nullable=True),
        sa.Column("excess_7d_pct", sa.Float(), nullable=True),
        sa.Column("excess_30d_pct", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("symbol", "as_of_date", name="uq_signal_outcome_symbol_date"),
    )
    op.create_index("ix_signal_outcomes_symbol", "signal_outcomes", ["symbol"])
    op.create_index("ix_signal_outcomes_status_date", "signal_outcomes", ["status", "as_of_date"])


def downgrade() -> None:
    op.drop_index("ix_signal_outcomes_status_date", table_name="signal_outcomes")
    op.drop_index("ix_signal_outcomes_symbol", table_name="signal_outcomes")
    op.drop_table("signal_outcomes")
