"""Create the sections and passages tables, with pgvector for the embeddings.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # pgvector adds the "vector" column type and its indexes to PostgreSQL.
    # (On Azure the extension must be allow-listed on the server first.)
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "sections",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "filing_id", sa.Integer, sa.ForeignKey("filings.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("item", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.UniqueConstraint("filing_id", "position", name="uq_sections_filing_position"),
    )
    op.create_table(
        "passages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "section_id",
            sa.Integer,
            sa.ForeignKey("sections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "filing_id", sa.Integer, sa.ForeignKey("filings.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("embedding", Vector(1024), nullable=False),
        sa.Column("embedding_model", sa.Text, nullable=False),
        sa.UniqueConstraint("section_id", "position", name="uq_passages_section_position"),
    )
    op.create_index("ix_passages_filing_id", "passages", ["filing_id"])
    op.create_index(
        "ix_passages_embedding",
        "passages",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_table("passages")
    op.drop_table("sections")
    op.execute("DROP EXTENSION IF EXISTS vector")
