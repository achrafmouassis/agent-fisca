"""Allow identical PDF content to be retained under distinct source versions."""

from alembic import op

revision = "0003_versioned_hash"
down_revision = "0002_search"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("source_documents_content_sha256_key", "source_documents", type_="unique")


def downgrade() -> None:
    op.create_unique_constraint("source_documents_content_sha256_key", "source_documents", ["content_sha256"])
