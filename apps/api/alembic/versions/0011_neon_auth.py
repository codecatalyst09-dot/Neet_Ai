"""Neon Auth now signs people in, with Google as well, so the place for Google's number holds Neon's instead."""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("users", "google_sub", new_column_name="neon_sub")
    op.execute("alter table users rename constraint uq_users_google_sub to uq_users_neon_sub")


def downgrade() -> None:
    op.execute("alter table users rename constraint uq_users_neon_sub to uq_users_google_sub")
    op.alter_column("users", "neon_sub", new_column_name="google_sub")
