"""add future scoring fields

Revision ID: 0003_add_future_fields
Revises: 0002_add_fundamentals_fields
Create Date: 2026-06-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_add_future_fields"
down_revision = "0002_add_fundamentals_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("fundamentals_snapshots") as batch_op:
        batch_op.add_column(sa.Column("earnings_growth", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("recommendation_mean", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("analyst_count", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("target_mean_price", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("fundamentals_snapshots") as batch_op:
        batch_op.drop_column("target_mean_price")
        batch_op.drop_column("analyst_count")
        batch_op.drop_column("recommendation_mean")
        batch_op.drop_column("earnings_growth")
