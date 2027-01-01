"""What students think of each finished test."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "test_feedback",
        sa.Column("attempt_id", sa.UUID(), sa.ForeignKey("test_attempts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("difficulty", sa.String(8)),
        sa.Column("note", sa.String(1000), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("rating between 1 and 5", name="ck_feedback_rating"),
        sa.CheckConstraint("difficulty in ('easy', 'right', 'hard')", name="ck_feedback_difficulty"),
    )
    op.create_index("ix_test_feedback_user_id", "test_feedback", ["user_id"])
    op.create_index("ix_test_feedback_created_at", "test_feedback", ["created_at"])


def downgrade() -> None:
    op.drop_table("test_feedback")
