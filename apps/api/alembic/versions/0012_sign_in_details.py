"""The user table says how a person signed in last, and when Neon Auth first confirmed the address."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("sign_in_method", sa.String(16)))
    op.create_check_constraint("ck_users_sign_in_method", "users", "sign_in_method in ('password', 'email', 'google')")
    # A linked account can only be opened with Neon's note, which says the address is confirmed. Which way they came was not kept.
    op.execute("update users set email_verified_at = last_login_at where neon_sub is not null")
    op.execute("update users set sign_in_method = 'password' where neon_sub is null and last_login_at is not null")


def downgrade() -> None:
    op.drop_constraint("ck_users_sign_in_method", "users", type_="check")
    op.drop_column("users", "sign_in_method")
    op.drop_column("users", "email_verified_at")
