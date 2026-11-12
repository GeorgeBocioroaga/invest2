"""add signal-quality fields to ticker_daily_aggs

Revision ID: 0005_add_signal_quality_fields
Revises: 0004_add_signal_outcomes
Create Date: 2026-06-04
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_add_signal_quality_fields"
down_revision = "0004_add_signal_outcomes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ticker_daily_aggs") as batch_op:
        batch_op.add_column(sa.Column("unique_authors_count", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("wt_sentiment", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("avg_quality", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ticker_daily_aggs") as batch_op:
        batch_op.drop_column("avg_quality")
        batch_op.drop_column("wt_sentiment")
        batch_op.drop_column("unique_authors_count")
