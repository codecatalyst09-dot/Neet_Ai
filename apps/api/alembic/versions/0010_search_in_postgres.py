"""The search index moves into PostgreSQL. Run `python -m app.cli reindex` afterwards; the site also fills gaps when it starts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.vectors import SparseVector, Vector

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

TABLE = "question_embeddings"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column(TABLE, sa.Column("embedding", Vector()))
    op.add_column(TABLE, sa.Column("terms", SparseVector()))
    op.add_column(TABLE, sa.Column("words", postgresql.ARRAY(sa.Integer())))
    op.add_column(TABLE, sa.Column("payload", postgresql.JSONB()))
    # every search reads these from all rows, so they stay in the row and are not moved to a side table
    op.execute(f"ALTER TABLE {TABLE} ALTER embedding SET STORAGE PLAIN, ALTER terms SET STORAGE MAIN, ALTER words SET STORAGE MAIN, ALTER payload SET STORAGE MAIN")
    op.create_index("ix_question_embeddings_words", TABLE, ["words"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_question_embeddings_words", TABLE)
    for c in ("payload", "words", "terms", "embedding"):
        op.drop_column(TABLE, c)
