"""add analysis_runs and analysis_run_stages (background analysis generation)

Revision ID: 0007_add_analysis_runs
Revises: 0006_add_company_analyses
Create Date: 2026-11-22
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_add_analysis_runs"
down_revision = "0006_add_company_analyses"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # AUTO_CREATE_DB may already have created the tables at startup
    existing = sa.inspect(op.get_bind()).get_table_names()
    if "analysis_runs" not in existing:
        op.create_table(
            "analysis_runs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("symbol", sa.String(length=10), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="queued"),
            sa.Column("options_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("progress_json", sa.Text(), nullable=True),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("analysis_id", sa.Integer(), sa.ForeignKey("company_analyses.id"), nullable=True),
        )
        op.create_index("ix_analysis_runs_symbol", "analysis_runs", ["symbol"])
        op.create_index("ix_analysis_runs_status", "analysis_runs", ["status"])
        op.create_index("ix_analysis_runs_symbol_created", "analysis_runs", ["symbol", "created_at"])
    if "analysis_run_stages" not in existing:
        op.create_table(
            "analysis_run_stages",
            sa.Column("run_id", sa.Integer(), sa.ForeignKey("analysis_runs.id"), primary_key=True),
            sa.Column("stage", sa.String(length=30), primary_key=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("seconds", sa.Float(), nullable=True),
            sa.Column("data_json", sa.Text(), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("analysis_run_stages")
    op.drop_index("ix_analysis_runs_symbol_created", table_name="analysis_runs")
    op.drop_index("ix_analysis_runs_status", table_name="analysis_runs")
    op.drop_index("ix_analysis_runs_symbol", table_name="analysis_runs")
    op.drop_table("analysis_runs")
