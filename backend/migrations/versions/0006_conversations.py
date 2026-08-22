"""conversations follow the account instead of the browser

Revision ID: 0006
Revises: 0005

The rendered transcript, stored per principal so signing in somewhere else
shows the same sidebar. Distinct from the agent's memory, which stays in Redis
under a TTL and is the only thing ever replayed to a model.

This is a deliberate change of what the database holds. Until now `runs` stored
no message text on purpose - operational rows that could be read without
reading anyone's conversation. Message text has to be durable for this feature
to exist at all, so it lives here, in its own table, scoped by principal, and
`runs` keeps its promise unchanged.

`turns` is JSONB rather than a `messages` table: the server never queries into
it, it stores and returns it whole. A second table would buy joins nobody makes.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("principal_id", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column(
            "turns", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_conversations_tenant_id", "conversations", ["tenant_id"])
    op.create_index("ix_conversations_principal_id", "conversations", ["principal_id"])
    # The list query: this principal's conversations, newest first. Equality on
    # principal then a sort on time, which is the order a btree serves directly.
    op.create_index(
        "ix_conversations_principal_updated", "conversations", ["principal_id", "updated_at"]
    )


def downgrade() -> None:
    op.drop_table("conversations")
