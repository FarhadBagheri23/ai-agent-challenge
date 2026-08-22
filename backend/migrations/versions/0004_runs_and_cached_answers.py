"""cost and monitoring: a semantic answer cache and a record of every run

Revision ID: 0004
Revises: 0003

`cached_answers` reuses the same 768-dim vector column and HNSW index as
`chunks`, because the cache key is the embedding of the question - the same
question asked in different words has to hit, and a text key cannot do that.

`runs` is persistence for numbers app/agent/executor.py already computes to
enforce its budgets. `cost_usd` is Numeric, not double precision: /metrics sums
it over every row ever written and binary floats drift when you add a very large
number of very small values.
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

EMBEDDING_DIMENSIONS = 768


def upgrade() -> None:
    op.create_table(
        "cached_answers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("hits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_cached_answers_tenant_id", "cached_answers", ["tenant_id"])
    op.create_index("ix_cached_answers_created_at", "cached_answers", ["created_at"])
    op.create_index(
        "ix_cached_answers_embedding_hnsw",
        "cached_answers",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.create_table(
        "runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("principal_id", sa.String(64), nullable=False),
        sa.Column("conversation_id", sa.String(64), nullable=False),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tools", sa.ARRAY(sa.String(64)), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("cache_hit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("grounded", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("error_code", sa.String(64), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_runs_tenant_id", "runs", ["tenant_id"])
    # /admin/runs orders by this and /metrics has no other filter, so it is the
    # only index either of them needs.
    op.create_index("ix_runs_created_at", "runs", ["created_at"])


def downgrade() -> None:
    op.drop_table("runs")
    op.drop_table("cached_answers")
