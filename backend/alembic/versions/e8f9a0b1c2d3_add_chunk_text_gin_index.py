"""Add English full-text GIN index for lexical retrieval.

Revision ID: e8f9a0b1c2d3
Revises: d7e8f9a0b1c2

This transactional index build includes existing rows and blocks writes to
chunk_embeddings while building. Apply with ingestion paused or in a
maintenance window. No document reprocessing is necessary.
"""

import sqlalchemy as sa

from alembic import op

revision: str = "e8f9a0b1c2d3"
down_revision: str = "d7e8f9a0b1c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_chunk_embeddings_text_gin",
        "chunk_embeddings",
        [sa.text("to_tsvector('english'::regconfig, chunk_text)")],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_chunk_embeddings_text_gin", table_name="chunk_embeddings")
