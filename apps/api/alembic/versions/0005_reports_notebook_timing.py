"""Mistake reports, the mistake notebook, the order in which answers were chosen, and the checklist of a new syllabus."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.add_column("student_responses", sa.Column("answer_path", sa.String(length=240), server_default="", nullable=False))
    op.add_column("syllabus_versions", sa.Column("review", postgresql.JSONB(), server_default="[]", nullable=False))
    op.create_table(
        "question_reports",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("question_id", sa.UUID(), sa.ForeignKey("questions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("note", sa.String(length=1000), server_default="", nullable=False),
        sa.Column("status", sa.String(length=10), server_default="open", nullable=False),
        sa.Column("reply", sa.String(length=500), server_default="", nullable=False),
        sa.Column("closed_by", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        _now("created_at"),
        sa.CheckConstraint("kind IN ('answer','text','figure','place','syllabus','other')", name="ck_reports_kind"),
        sa.CheckConstraint("status IN ('open','fixed','dismissed')", name="ck_reports_status"),
    )
    op.create_index("ix_question_reports_question_id", "question_reports", ["question_id"])
    op.create_index("ix_question_reports_user_id", "question_reports", ["user_id"])
    op.create_index("uq_open_report", "question_reports", ["question_id", "user_id"], unique=True, postgresql_where=sa.text("status = 'open'"))
    op.create_table(
        "mistakes",
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("question_id", sa.UUID(), sa.ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("reason", sa.String(length=8), nullable=False),
        sa.Column("step", sa.SmallInteger(), nullable=False),
        sa.Column("missed", sa.SmallInteger(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("learned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("reason IN ('wrong','guessed')", name="ck_mistakes_reason"),
        sa.CheckConstraint("step BETWEEN 0 AND 3", name="ck_mistakes_step"),
    )
    op.create_index("ix_mistakes_due", "mistakes", ["user_id", "due_at"])
    op.create_table(
        "mistake_reviews",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("question_id", sa.UUID(), sa.ForeignKey("questions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("selected", sa.String(length=1), nullable=True),
        sa.Column("guessed", sa.Boolean(), nullable=False),
        sa.Column("seconds", sa.Integer(), nullable=False),
        _now("created_at"),
        sa.CheckConstraint("selected IS NULL OR selected IN ('A','B','C','D')", name="ck_reviews_selected"),
    )
    op.create_index("ix_mistake_reviews_user", "mistake_reviews", ["user_id", "question_id", "created_at"])


def downgrade() -> None:
    op.drop_table("mistake_reviews")
    op.drop_table("mistakes")
    op.drop_table("question_reports")
    op.drop_column("syllabus_versions", "review")
    op.drop_column("student_responses", "answer_path")
