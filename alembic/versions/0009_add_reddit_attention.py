"""add reddit_attention (daily ApeWisdom snapshots: mentions across Reddit in the past 24 hours)

Revision ID: 0009_add_reddit_attention
Revises: 0008_add_signal_outcome_extra
Create Date: 2026-11-22
"""
from alembic import op
import sqlalchemy as sa

revision = "0009_add_reddit_attention"
down_revision = "0008_add_signal_outcome_extra"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # AUTO_CREATE_DB may already have created the table at startup (Base.metadata.create_all)
    if "reddit_attention" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "reddit_attention",
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("symbol", sa.String(10), primary_key=True),
        sa.Column("source", sa.String(20), nullable=False, server_default="apewisdom"),
        sa.Column("name", sa.String(200), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("mentions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("upvotes", sa.Integer(), nullable=True),
        sa.Column("mentions_24h_ago", sa.Integer(), nullable=True),
        sa.Column("rank_24h_ago", sa.Integer(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_reddit_attention_symbol", "reddit_attention", ["symbol"])


def downgrade() -> None:
    op.drop_index("ix_reddit_attention_symbol", table_name="reddit_attention")
    op.drop_table("reddit_attention")
