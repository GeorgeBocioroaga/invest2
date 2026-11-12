"""add fundamentals fields

Revision ID: 0002_add_fundamentals_fields
Revises: 0001_create_tables
Create Date: 2026-06-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_add_fundamentals_fields"
down_revision = "0001_create_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("fundamentals_snapshots") as batch_op:
        batch_op.add_column(sa.Column("current_price", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("price_change_pct", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("week_52_high", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("week_52_low", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("forward_pe", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("forward_eps", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("dividend_yield", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("sector", sa.String(100), nullable=True))
        batch_op.add_column(sa.Column("industry", sa.String(150), nullable=True))
    with op.batch_alter_table("tickers") as batch_op:
        batch_op.add_column(sa.Column("current_price", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("sector", sa.String(100), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tickers") as batch_op:
        batch_op.drop_column("sector")
        batch_op.drop_column("current_price")
    with op.batch_alter_table("fundamentals_snapshots") as batch_op:
        batch_op.drop_column("industry")
        batch_op.drop_column("sector")
        batch_op.drop_column("dividend_yield")
        batch_op.drop_column("forward_eps")
        batch_op.drop_column("forward_pe")
        batch_op.drop_column("week_52_low")
        batch_op.drop_column("week_52_high")
        batch_op.drop_column("price_change_pct")
        batch_op.drop_column("current_price")
