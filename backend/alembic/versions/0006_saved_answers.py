"""Create the saved_answers table: what a signed-in reader asked, and the answers they got.

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "saved_answers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "filing_id", sa.Integer, sa.ForeignKey("filings.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("answered", sa.Boolean, nullable=False),
        sa.Column("answer", sa.Text, nullable=False),
        sa.Column("citations", JSONB, nullable=False),
        sa.Column(
            "asked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("company_name", sa.Text, nullable=False),
        sa.Column("ticker", sa.Text),
        sa.Column("form_type", sa.Text, nullable=False),
        sa.Column("period_end", sa.Date),
        sa.Column("filing_date", sa.Date, nullable=False),
    )
    op.create_index("ix_saved_answers_user_id_id", "saved_answers", ["user_id", "id"])
    op.create_index("ix_saved_answers_filing_id", "saved_answers", ["filing_id"])


def downgrade() -> None:
    op.drop_table("saved_answers")
