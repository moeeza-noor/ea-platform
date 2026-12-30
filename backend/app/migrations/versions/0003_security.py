"""Security: MFA and SSO identity on users, token versions, per-workspace data keys, one-time token ledger and
workspace deletion records.

Revision ID: 0003_security
Revises: 0002_embeddings
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_security"
down_revision = "0002_embeddings"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("mfa_secret_enc", sa.Text(), nullable=True))
        b.add_column(sa.Column("mfa_last_step", sa.Integer(), nullable=True))
        b.add_column(sa.Column("mfa_recovery_hashes", JSON, nullable=False, server_default="[]"))
        b.add_column(sa.Column("sso_subject", sa.String(length=400), nullable=True))
        b.create_unique_constraint("uq_users_sso_subject", ["sso_subject"])
    with op.batch_alter_table("tenants") as b:
        b.add_column(sa.Column("data_key_enc", sa.Text(), nullable=True))
    op.create_table(
        "used_tokens",
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("jti"),
    )
    op.create_table(
        "deletion_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("deleted_tenant_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_name", sa.String(length=200), nullable=False),
        sa.Column("requested_by", sa.String(length=255), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("summary", JSON, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_deletion_records_deleted_tenant_id", "deletion_records", ["deleted_tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_deletion_records_deleted_tenant_id", table_name="deletion_records")
    op.drop_table("deletion_records")
    op.drop_table("used_tokens")
    with op.batch_alter_table("tenants") as b:
        b.drop_column("data_key_enc")
    with op.batch_alter_table("users") as b:
        b.drop_constraint("uq_users_sso_subject", type_="unique")
        for c in ("sso_subject", "mfa_recovery_hashes", "mfa_last_step", "mfa_secret_enc", "mfa_enabled", "token_version"):
            b.drop_column(c)
