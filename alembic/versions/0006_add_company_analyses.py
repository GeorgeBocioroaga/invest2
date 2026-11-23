"""add company_analyses

Revision ID: 0006_add_company_analyses
Revises: 0005_add_signal_quality_fields
Create Date: 2026-11-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_add_company_analyses"
down_revision = "0005_add_signal_quality_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # AUTO_CREATE_DB poate să fi creat deja tabela la pornire
    if "company_analyses" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "company_analyses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ok"),
        sa.Column("payload_json", sa.Text(), nullable=False),
    )
    op.create_index("ix_company_analyses_symbol", "company_analyses", ["symbol"])
    op.create_index("ix_company_analyses_symbol_created", "company_analyses", ["symbol", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_company_analyses_symbol_created", table_name="company_analyses")
    op.drop_index("ix_company_analyses_symbol", table_name="company_analyses")
    op.drop_table("company_analyses")
