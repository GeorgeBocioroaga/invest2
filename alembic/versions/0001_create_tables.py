"""create tables

Revision ID: 0001_create_tables
Revises: 
Create Date: 2026-02-03

"""
from alembic import op
import sqlalchemy as sa

revision = "0001_create_tables"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subreddit_configs",
        sa.Column("subreddit", sa.String(length=80), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("weight", sa.Float(), nullable=False, server_default=sa.text("1.0")),
    )

    op.create_table(
        "social_posts",
        sa.Column("source_id", sa.String(length=64), primary_key=True),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("subreddit", sa.String(length=80), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("author", sa.String(length=80), nullable=True),
        sa.Column("created_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("num_comments", sa.Integer(), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("permalink", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source", "source_id", name="uq_social_posts_source_id"),
    )
    op.create_index("ix_social_posts_source_created", "social_posts", ["source", "created_utc"], unique=False)
    op.create_index("ix_social_posts_subreddit", "social_posts", ["subreddit"], unique=False)

    op.create_table(
        "social_comments",
        sa.Column("source_id", sa.String(length=64), primary_key=True),
        sa.Column("post_source_id", sa.String(length=64), nullable=False),
        sa.Column("author", sa.String(length=80), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["post_source_id"], ["social_posts.source_id"]),
    )
    op.create_index("ix_social_comments_post_source_id", "social_comments", ["post_source_id"], unique=False)

    op.create_table(
        "tickers",
        sa.Column("symbol", sa.String(length=10), primary_key=True),
        sa.Column("first_seen", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_valid", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("company_name", sa.String(length=255), nullable=True),
        sa.Column("exchange", sa.String(length=50), nullable=True),
        sa.Column("market_cap", sa.Float(), nullable=True),
    )

    op.create_table(
        "ticker_mentions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("post_source_id", sa.String(length=64), nullable=False),
        sa.Column("comment_source_id", sa.String(length=64), nullable=True),
        sa.Column("created_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("subreddit", sa.String(length=80), nullable=True),
        sa.Column("sentiment_compound", sa.Float(), nullable=True),
        sa.Column("quality_score", sa.Float(), nullable=True),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.ForeignKeyConstraint(["symbol"], ["tickers.symbol"]),
        sa.ForeignKeyConstraint(["post_source_id"], ["social_posts.source_id"]),
        sa.ForeignKeyConstraint(["comment_source_id"], ["social_comments.source_id"]),
    )
    op.create_index("ix_ticker_mentions_symbol", "ticker_mentions", ["symbol"], unique=False)
    op.create_index("ix_ticker_mentions_post_source_id", "ticker_mentions", ["post_source_id"], unique=False)
    op.create_index("ix_ticker_mentions_comment_source_id", "ticker_mentions", ["comment_source_id"], unique=False)
    op.create_index("ix_ticker_mentions_source", "ticker_mentions", ["source"], unique=False)
    op.create_index("ix_ticker_mentions_subreddit", "ticker_mentions", ["subreddit"], unique=False)
    op.create_index("ix_ticker_mentions_symbol_created", "ticker_mentions", ["symbol", "created_utc"], unique=False)

    op.create_table(
        "ticker_daily_aggs",
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("symbol", sa.String(length=10), primary_key=True),
        sa.Column("mentions_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("unique_posts_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("avg_sentiment", sa.Float(), nullable=True),
        sa.Column("trend_24h", sa.Float(), nullable=True),
        sa.Column("trend_7d", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["symbol"], ["tickers.symbol"]),
    )
    op.create_index("ix_ticker_daily_symbol_date", "ticker_daily_aggs", ["symbol", "date"], unique=False)

    op.create_table(
        "fundamentals_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("pe", sa.Float(), nullable=True),
        sa.Column("ps", sa.Float(), nullable=True),
        sa.Column("ev_ebitda", sa.Float(), nullable=True),
        sa.Column("gross_margin", sa.Float(), nullable=True),
        sa.Column("operating_margin", sa.Float(), nullable=True),
        sa.Column("net_margin", sa.Float(), nullable=True),
        sa.Column("revenue_growth_yoy", sa.Float(), nullable=True),
        sa.Column("debt_to_equity", sa.Float(), nullable=True),
        sa.Column("fcf", sa.Float(), nullable=True),
        sa.Column("roe", sa.Float(), nullable=True),
        sa.Column("roa", sa.Float(), nullable=True),
        sa.Column("peg", sa.Float(), nullable=True),
        sa.Column("notes_json", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["symbol"], ["tickers.symbol"]),
    )
    op.create_index("ix_fundamentals_symbol_date", "fundamentals_snapshots", ["symbol", "as_of_date"], unique=False)

    op.create_table(
        "score_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("as_of_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reddit_trend_score", sa.Float(), nullable=True),
        sa.Column("reddit_sentiment_score", sa.Float(), nullable=True),
        sa.Column("fundamental_score", sa.Float(), nullable=True),
        sa.Column("penalties", sa.Float(), nullable=True),
        sa.Column("total_score", sa.Float(), nullable=True),
        sa.Column("explanation_json", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["symbol"], ["tickers.symbol"]),
    )
    op.create_index("ix_score_symbol_ts", "score_snapshots", ["symbol", "as_of_ts"], unique=False)

    op.create_table(
        "watchlist_items",
        sa.Column("symbol", sa.String(length=10), primary_key=True),
        sa.Column("added_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.ForeignKeyConstraint(["symbol"], ["tickers.symbol"]),
    )

    op.create_table(
        "earnings_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("earnings_date", sa.Date(), nullable=False),
        sa.Column("eps_estimate", sa.Float(), nullable=True),
        sa.Column("eps_reported", sa.Float(), nullable=True),
        sa.Column("revenue_estimate", sa.Float(), nullable=True),
        sa.Column("revenue_reported", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["symbol"], ["tickers.symbol"]),
    )
    op.create_index("ix_earnings_symbol_date", "earnings_events", ["symbol", "earnings_date"], unique=False)

    op.create_table(
        "settings_kv",
        sa.Column("key", sa.String(length=128), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("settings_kv")
    op.drop_index("ix_earnings_symbol_date", table_name="earnings_events")
    op.drop_table("earnings_events")
    op.drop_table("watchlist_items")
    op.drop_index("ix_score_symbol_ts", table_name="score_snapshots")
    op.drop_table("score_snapshots")
    op.drop_index("ix_fundamentals_symbol_date", table_name="fundamentals_snapshots")
    op.drop_table("fundamentals_snapshots")
    op.drop_index("ix_ticker_daily_symbol_date", table_name="ticker_daily_aggs")
    op.drop_table("ticker_daily_aggs")
    op.drop_index("ix_ticker_mentions_symbol_created", table_name="ticker_mentions")
    op.drop_index("ix_ticker_mentions_subreddit", table_name="ticker_mentions")
    op.drop_index("ix_ticker_mentions_source", table_name="ticker_mentions")
    op.drop_index("ix_ticker_mentions_comment_source_id", table_name="ticker_mentions")
    op.drop_index("ix_ticker_mentions_post_source_id", table_name="ticker_mentions")
    op.drop_index("ix_ticker_mentions_symbol", table_name="ticker_mentions")
    op.drop_table("ticker_mentions")
    op.drop_table("tickers")
    op.drop_index("ix_social_comments_post_source_id", table_name="social_comments")
    op.drop_table("social_comments")
    op.drop_index("ix_social_posts_subreddit", table_name="social_posts")
    op.drop_index("ix_social_posts_source_created", table_name="social_posts")
    op.drop_table("social_posts")
    op.drop_table("subreddit_configs")
