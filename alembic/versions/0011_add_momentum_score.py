"""add momentum_score to score_snapshots and signal_outcomes (the price momentum component of the score)

Revision ID: 0011_add_momentum_score
Revises: 0010_add_reddit_history
Create Date: 2026-11-24
"""
from alembic import op
import sqlalchemy as sa

revision = "0011_add_momentum_score"
down_revision = "0010_add_reddit_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # add_missing_columns may already have added them at startup
    bind = op.get_bind()
    for table in ("score_snapshots", "signal_outcomes"):
        columns = {c["name"] for c in sa.inspect(bind).get_columns(table)}
        if "momentum_score" not in columns:
            op.add_column(table, sa.Column("momentum_score", sa.Float(), nullable=True))


def downgrade() -> None:
    for table in ("score_snapshots", "signal_outcomes"):
        op.drop_column(table, "momentum_score")
