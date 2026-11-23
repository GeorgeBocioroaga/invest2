"""add signal_outcomes.extra_json (extra horizons 1/5/10/20 days and the prior return)

Revision ID: 0008_add_signal_outcome_extra
Revises: 0007_add_analysis_runs
Create Date: 2026-11-22
"""
from alembic import op
import sqlalchemy as sa

revision = "0008_add_signal_outcome_extra"
down_revision = "0007_add_analysis_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # AUTO_CREATE_DB may already have added the column at startup (app.db.session.add_missing_columns)
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("signal_outcomes")}
    if "extra_json" not in columns:
        with op.batch_alter_table("signal_outcomes") as batch_op:
            batch_op.add_column(sa.Column("extra_json", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("signal_outcomes") as batch_op:
        batch_op.drop_column("extra_json")
