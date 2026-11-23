"""add reddit_history_daily, subreddit_daily_posts, daily_prices (historical backtest from the Arctic Shift archive)

Revision ID: 0010_add_reddit_history
Revises: 0009_add_reddit_attention
Create Date: 2026-11-23
"""
from alembic import op
import sqlalchemy as sa

revision = "0010_add_reddit_history"
down_revision = "0009_add_reddit_attention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # AUTO_CREATE_DB may already have created the tables at startup (Base.metadata.create_all)
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "reddit_history_daily" not in existing:
        op.create_table(
            "reddit_history_daily",
            sa.Column("date", sa.Date(), primary_key=True),
            sa.Column("subreddit", sa.String(80), primary_key=True),
            sa.Column("symbol", sa.String(10), primary_key=True),
            sa.Column("posts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("score_sum", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sentiment_sum", sa.Float(), nullable=False, server_default="0"),
        )
        op.create_index("ix_reddit_history_daily_symbol", "reddit_history_daily", ["symbol"])
    if "subreddit_daily_posts" not in existing:
        op.create_table(
            "subreddit_daily_posts",
            sa.Column("date", sa.Date(), primary_key=True),
            sa.Column("subreddit", sa.String(80), primary_key=True),
            sa.Column("posts", sa.Integer(), nullable=False, server_default="0"),
        )
    if "daily_prices" not in existing:
        op.create_table(
            "daily_prices",
            sa.Column("symbol", sa.String(10), primary_key=True),
            sa.Column("date", sa.Date(), primary_key=True),
            sa.Column("close", sa.Float(), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("daily_prices")
    op.drop_table("subreddit_daily_posts")
    op.drop_index("ix_reddit_history_daily_symbol", table_name="reddit_history_daily")
    op.drop_table("reddit_history_daily")
