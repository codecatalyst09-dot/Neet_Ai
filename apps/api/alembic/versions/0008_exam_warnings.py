"""Each attempt remembers how often the student left the test window."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_attempts", sa.Column("warnings", sa.SmallInteger(), server_default="0", nullable=False))


def downgrade() -> None:
    op.drop_column("test_attempts", "warnings")
