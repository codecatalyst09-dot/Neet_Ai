"""Accounts no longer need a mailed code, so the table of waiting codes goes."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("email_codes")


def downgrade() -> None:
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
