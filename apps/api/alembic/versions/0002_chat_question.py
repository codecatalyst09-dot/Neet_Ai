"""Chats belong to the question they are about, so follow-up messages stay on it."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("chat_messages", sa.Column("question_id", sa.UUID(), nullable=True))
    op.create_foreign_key("fk_chat_messages_question_id_questions", "chat_messages", "questions", ["question_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_chat_messages_question_id_questions", "chat_messages", type_="foreignkey")
    op.drop_column("chat_messages", "question_id")
