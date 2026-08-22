"""users, per-user content ownership, and the index the weekly quota reads

Revision ID: 0005
Revises: 0004

Three things that arrive together because they are one feature.

`users` is the login table. `owner_id` on documents and chunks is what keeps two
users in the same tenant from reading each other's uploads - it has to be on
`chunks` as well as `documents`, because retrieval reads chunks and never joins,
so a check on the parent row would simply not run.

The composite index on `runs` is the quota query: count this principal's runs in
the last seven days. Without it that is a sequential scan on every question
asked, which is the one query that must never be slow.
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(80), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])

    # Existing rows are the crawled corpus, which is shared by definition. The
    # server default makes that true for every row already in the table without
    # a backfill, and true for the crawler's future inserts without a code change.
    for table in ("documents", "chunks"):
        op.add_column(
            table, sa.Column("owner_id", sa.String(64), nullable=False, server_default="")
        )
        op.create_index(f"ix_{table}_owner_id", table, ["owner_id"])

    # The de-duplication key gains the owner. Without this the second user to
    # upload an identical file conflicts with the first user's rows, stores
    # nothing, and ends up with a document that is "ready" and unsearchable.
    op.drop_constraint("uq_chunks_tenant_hash", "chunks", type_="unique")
    op.create_unique_constraint(
        "uq_chunks_owner_hash", "chunks", ["tenant_id", "owner_id", "content_hash"]
    )

    # Ordered principal-first: the quota query filters an equality on principal
    # and a range on time, which is exactly the order a btree can use for both.
    op.create_index("ix_runs_principal_created", "runs", ["principal_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_runs_principal_created", table_name="runs")
    op.drop_constraint("uq_chunks_owner_hash", "chunks", type_="unique")
    op.create_unique_constraint("uq_chunks_tenant_hash", "chunks", ["tenant_id", "content_hash"])
    for table in ("documents", "chunks"):
        op.drop_index(f"ix_{table}_owner_id", table_name=table)
        op.drop_column(table, "owner_id")
    op.drop_index("ix_users_tenant_id", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
