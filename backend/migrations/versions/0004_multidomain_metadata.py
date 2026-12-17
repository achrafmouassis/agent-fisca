"""Add domain, authority, text_type, language, and section provenance columns."""

from alembic import op
import sqlalchemy as sa

revision = "0004_multidomain_metadata"
down_revision = "0003_versioned_hash"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("source_documents", sa.Column("authority", sa.Text(), nullable=True))
    op.add_column("source_documents", sa.Column("domain", sa.String(32), server_default="fiscal", nullable=False))
    op.add_column("source_documents", sa.Column("text_type", sa.String(32), nullable=True))
    op.add_column("source_documents", sa.Column("language", sa.String(8), server_default="fr", nullable=False))
    op.add_column("source_excerpts", sa.Column("section", sa.Text(), nullable=True))
    op.create_index("ix_source_documents_domain_year", "source_documents", ["domain", "edition_year"])


def downgrade() -> None:
    op.drop_index("ix_source_documents_domain_year", table_name="source_documents")
    op.drop_column("source_excerpts", "section")
    op.drop_column("source_documents", "language")
    op.drop_column("source_documents", "text_type")
    op.drop_column("source_documents", "domain")
    op.drop_column("source_documents", "authority")
