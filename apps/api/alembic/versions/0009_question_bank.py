"""Questions from the coaching question bank and passages from the formula sheets."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

KINDS = "'question_paper', 'answer_key', 'syllabus', 'ncert', 'official_notice'"


def _check(table: str, name: str, rule: str) -> None:
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, rule)


def upgrade() -> None:
    _check("questions", "ck_questions_origin", "origin IN ('pyq', 'bank', 'ai')")
    _check("documents", "ck_documents_kind", f"kind IN ({KINDS}, 'question_bank', 'formula_sheet')")


def downgrade() -> None:
    op.execute("DELETE FROM questions WHERE origin = 'bank'")
    op.execute("DELETE FROM documents WHERE kind IN ('question_bank', 'formula_sheet')")
    _check("questions", "ck_questions_origin", "origin IN ('pyq', 'ai')")
    _check("documents", "ck_documents_kind", f"kind IN ({KINDS})")
