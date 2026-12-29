"""Semantic retrieval: the embeddings table (pgvector on PostgreSQL), tenant-scoped and behind RLS.

Revision ID: 0002_embeddings
Revises: 0001_baseline
"""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import VECTOR

revision = "0002_embeddings"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None

RLS_PREDICATE = (
    "current_setting('app.rls_bypass', true) = 'on'"
    " OR tenant_id = NULLIF(current_setting('app.tenant_id', true), '')"
)

MISSING_EXTENSION = (
    "The PostgreSQL extension 'vector' (pgvector) is required. The application role cannot create it, by design "
    "(it is not a superuser). As the database superuser, run once: CREATE EXTENSION IF NOT EXISTS vector; "
    "deploy/scripts/install.sh and upgrade.sh do this for Docker Compose installs, using the pgvector/pgvector image."
)


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    if is_pg and not bind.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).scalar():
        raise RuntimeError(MISSING_EXTENSION)
    op.create_table(
        "embeddings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("source_kind", sa.String(length=20), nullable=False),
        sa.Column("source_id", sa.String(length=36), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("embedding", sa.JSON().with_variant(VECTOR(), "postgresql"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_embeddings_tenant_id", "embeddings", ["tenant_id"])
    op.create_index("ix_embeddings_tenant_source", "embeddings", ["tenant_id", "source_kind", "source_id"])
    op.create_index("ix_embeddings_tenant_model", "embeddings", ["tenant_id", "model"])
    if is_pg:
        op.execute("ALTER TABLE embeddings ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE embeddings FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON embeddings USING ({RLS_PREDICATE}) WITH CHECK ({RLS_PREDICATE})")


def downgrade() -> None:
    op.drop_index("ix_embeddings_tenant_model", table_name="embeddings")
    op.drop_index("ix_embeddings_tenant_source", table_name="embeddings")
    op.drop_index("ix_embeddings_tenant_id", table_name="embeddings")
    op.drop_table("embeddings")
