"""Accounts people create themselves: Google identities, mailed codes, and sessions that a new password ends."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("users", "password_hash", existing_type=sa.String(length=100), nullable=True)
    op.add_column("users", sa.Column("google_sub", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("session_version", sa.Integer(), server_default="0", nullable=False))
    op.create_unique_constraint("uq_users_google_sub", "users", ["google_sub"])
    op.create_table(
        "email_codes",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("purpose", sa.String(length=8), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("code_hash", sa.String(length=64), server_default="", nullable=False),
        sa.Column("full_name", sa.String(length=120), server_default="", nullable=False),
        sa.Column("password_hash", sa.String(length=100), nullable=True),
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("replaced", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("purpose IN ('signup','reset')", name="ck_email_codes_purpose"),
    )
    op.create_index("ix_email_codes_email", "email_codes", ["email", "created_at"])
    op.create_index("ix_email_codes_created_at", "email_codes", ["created_at"])


def downgrade() -> None:
    op.drop_table("email_codes")
    op.drop_constraint("uq_users_google_sub", "users")
    op.drop_column("users", "session_version")
    op.drop_column("users", "google_sub")
    # an account made with Google has no password; this one matches nothing, and a reset replaces it
    op.execute("update users set password_hash = '!' where password_hash is null")
    op.alter_column("users", "password_hash", existing_type=sa.String(length=100), nullable=False)
