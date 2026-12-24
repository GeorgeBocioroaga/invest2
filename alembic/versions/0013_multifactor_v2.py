"""add revision_score, quality_score and insider_score to score_snapshots and signal_outcomes (the score v2, WP-08)

Revision ID: 0013_multifactor_v2
Revises: 0012_integrity_indexes_watermark
Create Date: 2026-12-24
"""
from alembic import op
import sqlalchemy as sa

revision = "0013_multifactor_v2"
down_revision = "0012_integrity_indexes_watermark"
branch_labels = None
depends_on = None

TABLES = ("score_snapshots", "signal_outcomes")
COLUMNS = ("revision_score", "quality_score", "insider_score")


def _existing(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # add_missing_columns may already have added them at startup
    for table in TABLES:
        existing = _existing(table)
        for column in COLUMNS:
            if column not in existing:
                op.add_column(table, sa.Column(column, sa.Float(), nullable=True))


def downgrade() -> None:
    for table in TABLES:
        existing = _existing(table)
        with op.batch_alter_table(table) as batch:
            for column in COLUMNS:
                if column in existing:
                    batch.drop_column(column)
