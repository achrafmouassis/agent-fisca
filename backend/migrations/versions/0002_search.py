"""Add local vector and full text search support."""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import VECTOR

revision = "0002_search"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("source_documents", sa.Column("edition_year", sa.Integer(), nullable=True))
    op.add_column("source_excerpts", sa.Column("embedding", VECTOR(384), nullable=True))
    op.execute("CREATE INDEX ix_excerpts_fts ON source_excerpts USING gin (to_tsvector('french', body))")
    op.execute("CREATE INDEX ix_excerpts_vector ON source_excerpts USING hnsw (embedding vector_cosine_ops)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_excerpts_vector")
    op.execute("DROP INDEX ix_excerpts_fts")
    op.drop_column("source_excerpts", "embedding")
    op.drop_column("source_documents", "edition_year")
