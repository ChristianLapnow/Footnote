"""Create the companies and filings tables.

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("cik", sa.Integer, nullable=False, unique=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("tickers", postgresql.ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.Column("filings_synced_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "filings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "company_id",
            sa.Integer,
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("accession_number", sa.Text, nullable=False, unique=True),
        sa.Column("form_type", sa.Text, nullable=False),
        sa.Column("filing_date", sa.Date, nullable=False),
        sa.Column("period_end", sa.Date),
        sa.Column("source_url", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="listed"),
        sa.Column("error", sa.Text),
        sa.Column("raw_html", sa.Text),
        sa.Column("ingested_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_filings_company_id", "filings", ["company_id"])


def downgrade() -> None:
    op.drop_table("filings")
    op.drop_table("companies")
