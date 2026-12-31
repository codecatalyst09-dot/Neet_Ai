"""Book references on questions, book sections on passages, and questions a syllabus leaves out by name."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("questions", sa.Column("reference", postgresql.JSONB(), nullable=True))
    op.add_column("knowledge_chunks", sa.Column("section", sa.String(length=12), server_default="", nullable=False))
    op.add_column("knowledge_chunks", sa.Column("in_syllabus", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("syllabus_versions", sa.Column("excluded_questions", postgresql.JSONB(), server_default="{}", nullable=False))


def downgrade() -> None:
    op.drop_column("syllabus_versions", "excluded_questions")
    op.drop_column("knowledge_chunks", "in_syllabus")
    op.drop_column("knowledge_chunks", "section")
    op.drop_column("questions", "reference")
