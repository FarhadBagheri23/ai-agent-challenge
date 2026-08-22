"""one row per crawled page, so a re-crawl updates instead of duplicating

Revision ID: 0003
Revises: 0002

Partial, so it constrains only crawled documents. Uploads leave `source_url`
empty and several of them per tenant is normal; a plain unique index would make
a second upload fail.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

INDEX = "uq_documents_tenant_source_url"


def upgrade() -> None:
    op.create_index(
        INDEX,
        "documents",
        ["tenant_id", "source_url"],
        unique=True,
        postgresql_where="source_url <> ''",
    )


def downgrade() -> None:
    op.drop_index(INDEX, table_name="documents")
