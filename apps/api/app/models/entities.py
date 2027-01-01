"""Normalised PostgreSQL schema."""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, SmallInteger, String, Text,
    UniqueConstraint, event, func, true,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.core.vectors import SparseVector, Vector

from .base import Audited, SoftDelete, UUIDPk

ROLES = ("student", "admin")
SIGN_IN_METHODS = ("password", "email", "google")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


# ------------------------------------------------------------------ people


class User(UUIDPk, Audited, SoftDelete, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(_in("role", ROLES), name="ck_users_role"),
        CheckConstraint(_in("sign_in_method", SIGN_IN_METHODS), name="ck_users_sign_in_method"),
    )

    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(100))  # empty for an account that signs in through Neon Auth
    neon_sub: Mapped[str | None] = mapped_column(String(255), unique=True)  # Neon Auth's permanent number for the person
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # when Neon Auth first confirmed the address to us
    sign_in_method: Mapped[str | None] = mapped_column(String(16))  # the last way in, as the page reported it: for information only
    session_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # a new password raises it, which ends older sessions
    role: Mapped[str] = mapped_column(String(16), default="student", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    profile: Mapped["UserProfile"] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")


class UserProfile(Audited, Base):
    __tablename__ = "user_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    target_year: Mapped[int | None] = mapped_column(SmallInteger)
    target_score: Mapped[int | None] = mapped_column(SmallInteger)
    user: Mapped[User] = relationship(back_populates="profile")


class AdminAuditLog(UUIDPk, Base):
    __tablename__ = "admin_audit_logs"

    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    entity: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    changes: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


# ------------------------------------------------------------------ syllabus


class Subject(Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class Chapter(Base):
    __tablename__ = "chapters"
    __table_args__ = (UniqueConstraint("subject_id", "slug"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    section: Mapped[str] = mapped_column(String(20), nullable=False)  # botany, zoology, organic, ...
    class_level: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    subject: Mapped[Subject] = relationship(lazy="joined")
    topics: Mapped[list["Topic"]] = relationship(back_populates="chapter", order_by="Topic.position")


class Topic(Base):
    __tablename__ = "topics"
    __table_args__ = (UniqueConstraint("chapter_id", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    chapter: Mapped[Chapter] = relationship(back_populates="topics")


class SyllabusVersion(UUIDPk, Audited, Base):
    __tablename__ = "syllabus_versions"
    __table_args__ = (
        Index("uq_one_active_syllabus", "is_active", unique=True, postgresql_where="is_active"),
    )

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    exam_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    issued_on: Mapped[date | None] = mapped_column(Date)
    reference: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    pattern: Mapped[dict] = mapped_column(JSONB, nullable=False)
    excluded_questions: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)  # subject -> public ids
    review: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)  # what a person must check; see ingestion/newsyllabus.py
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))


class SyllabusUnit(Base):
    __tablename__ = "syllabus_units"
    __table_args__ = (UniqueConstraint("version_id", "subject_id", "number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("syllabus_versions.id", ondelete="CASCADE"), index=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), nullable=False)
    number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    official_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_page: Mapped[int | None] = mapped_column(SmallInteger)


class SyllabusTopic(Base):
    """Which chapters and topics a syllabus version includes. topic_id NULL is the chapter-level row."""

    __tablename__ = "syllabus_topics"
    __table_args__ = (UniqueConstraint("version_id", "chapter_id", "topic_id", postgresql_nulls_not_distinct=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("syllabus_versions.id", ondelete="CASCADE"), index=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False)
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"))
    unit_id: Mapped[int | None] = mapped_column(ForeignKey("syllabus_units.id", ondelete="SET NULL"))
    included: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    note: Mapped[str] = mapped_column(String(300), default="", nullable=False)


class SyllabusExclusion(Base):
    """A subtopic that a version dropped from a chapter it still contains."""

    __tablename__ = "syllabus_exclusions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("syllabus_versions.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    chapter_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)
    pattern: Mapped[str] = mapped_column(Text, nullable=False)
    absent_terms: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


# ------------------------------------------------------------------ documents

DOC_KINDS = ("question_paper", "answer_key", "syllabus", "ncert", "official_notice", "question_bank", "formula_sheet")
JOB_STATES = ("queued", "running", "succeeded", "failed")


class Document(UUIDPk, Audited, SoftDelete, Base):
    __tablename__ = "documents"
    __table_args__ = (CheckConstraint(_in("kind", DOC_KINDS), name="ck_documents_kind"),)

    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    publisher: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    is_official: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rights_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    exam: Mapped[str | None] = mapped_column(String(10))
    year: Mapped[int | None] = mapped_column(SmallInteger)
    paper_code: Mapped[str | None] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    meta: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class IngestionJob(UUIDPk, Audited, Base):
    __tablename__ = "ingestion_jobs"
    __table_args__ = (CheckConstraint(_in("status", JOB_STATES), name="ck_jobs_status"),)

    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="queued", nullable=False, index=True)
    stage: Mapped[str] = mapped_column(String(40), default="queued", nullable=False)
    progress: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    attempts: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(SmallInteger, default=3, nullable=False)
    stats: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    warnings: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    document: Mapped[Document] = relationship(lazy="joined")


class KnowledgeChunk(UUIDPk, Base):
    """A retrievable passage from an NCERT book, a formula sheet, the syllabus or a notice."""

    __tablename__ = "knowledge_chunks"

    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chapter_id: Mapped[int | None] = mapped_column(ForeignKey("chapters.id"), index=True)
    page: Mapped[int] = mapped_column(Integer, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    section: Mapped[str] = mapped_column(String(12), default="", server_default="", nullable=False)  # "5.3" in an NCERT chapter
    heading: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    in_syllabus: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    document: Mapped[Document] = relationship(lazy="joined")


# ------------------------------------------------------------------ questions

DIFFICULTIES = ("easy", "medium", "hard")


class Question(UUIDPk, Audited, SoftDelete, Base):
    __tablename__ = "questions"
    __table_args__ = (
        CheckConstraint(_in("origin", ("pyq", "bank", "ai")), name="ck_questions_origin"),
        CheckConstraint(_in("status", ("approved", "pending", "rejected")), name="ck_questions_status"),
        CheckConstraint(_in("difficulty", DIFFICULTIES), name="ck_questions_difficulty"),
        CheckConstraint(_in("scoring", ("normal", "multiple", "dropped")), name="ck_questions_scoring"),
        CheckConstraint("scoring = 'dropped' OR cardinality(correct_answers) >= 1", name="ck_questions_answer"),
        Index("ix_questions_pick", "status", "origin", "chapter_id", "difficulty"),
        Index("ix_questions_paper", "exam", "year", "paper_code", "number"),
    )

    public_id: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    origin: Mapped[str] = mapped_column(String(4), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="approved", nullable=False)
    exam: Mapped[str] = mapped_column(String(10), nullable=False)
    year: Mapped[int | None] = mapped_column(SmallInteger)
    paper_code: Mapped[str | None] = mapped_column(String(40))
    number: Mapped[int | None] = mapped_column(SmallInteger)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), nullable=False)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapters.id"), nullable=False, index=True)
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("topics.id", ondelete="SET NULL"), index=True)
    reference: Mapped[dict | None] = mapped_column(JSONB)  # where the books or the syllabus teach it; see ingestion/linking.py
    difficulty: Mapped[str] = mapped_column(String(6), nullable=False)
    difficulty_source: Mapped[str] = mapped_column(String(12), default="heuristic", nullable=False)
    question_type: Mapped[str] = mapped_column(String(20), nullable=False)
    stem: Mapped[str] = mapped_column(Text, nullable=False)
    correct_answers: Mapped[list[str]] = mapped_column(ARRAY(String(1)), nullable=False)
    scoring: Mapped[str] = mapped_column(String(10), default="normal", nullable=False)
    answer_source: Mapped[str] = mapped_column(String(30), nullable=False)
    solution: Mapped[str | None] = mapped_column(Text)
    solution_source: Mapped[str | None] = mapped_column(String(60))
    show_original: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    crops: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    figures: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    parse_issues: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    duplicate_of: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("questions.id", ondelete="SET NULL"))
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    quality: Mapped[dict | None] = mapped_column(JSONB)
    generation_log_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ai_generation_logs.id", ondelete="SET NULL"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    chapter: Mapped[Chapter] = relationship(lazy="joined")
    topic: Mapped[Topic | None] = relationship(lazy="joined")
    options: Mapped[list["QuestionOption"]] = relationship(
        order_by="QuestionOption.label", cascade="all, delete-orphan", lazy="selectin"
    )
    sources: Mapped[list["QuestionSource"]] = relationship(
        cascade="all, delete-orphan", foreign_keys="QuestionSource.question_id", lazy="selectin"
    )


class QuestionOption(Base):
    __tablename__ = "question_options"
    __table_args__ = (CheckConstraint("label IN ('A','B','C','D')", name="ck_options_label"),)

    question_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True)
    label: Mapped[str] = mapped_column(String(1), primary_key=True)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)


class QuestionSource(Base):
    """Provenance: the paper a PYQ was read from, or what a generated question was grounded on."""

    __tablename__ = "question_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    question_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    relation: Mapped[str] = mapped_column(String(20), nullable=False)  # extracted_from | style_reference | grounding
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("knowledge_chunks.id", ondelete="SET NULL"))
    related_question_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("questions.id", ondelete="SET NULL"))
    page: Mapped[int | None] = mapped_column(Integer)
    url: Mapped[str | None] = mapped_column(Text)
    document: Mapped[Document | None] = relationship(lazy="joined")


class QuestionEligibility(Base):
    __tablename__ = "question_eligibility"
    __table_args__ = (Index("ix_eligibility_version", "version_id", "eligible"),)

    question_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("syllabus_versions.id", ondelete="CASCADE"), primary_key=True)
    eligible: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(String(300), default="", nullable=False)


class EmbeddingRecord(Base):
    """The search index: one row for each question or passage that can be found. `python -m app.cli reindex` builds it again."""

    __tablename__ = "question_embeddings"
    __table_args__ = (Index("ix_question_embeddings_words", "words", postgresql_using="gin"),)

    point_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    question_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("knowledge_chunks.id", ondelete="CASCADE"), index=True)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(40), nullable=False)
    embedded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    embedding: Mapped[list[float] | None] = mapped_column(Vector, deferred=True)  # the meaning; empty if no model was at hand
    terms: Mapped[dict[int, float] | None] = mapped_column(SparseVector, deferred=True)  # word number -> BM25 weight
    words: Mapped[list[int] | None] = mapped_column(ARRAY(Integer), deferred=True)  # the same word numbers, to count how rare each is
    payload: Mapped[dict | None] = mapped_column(JSONB)  # what searches filter by


# ------------------------------------------------------------------ tests


class MockTest(UUIDPk, Audited, SoftDelete, Base):
    __tablename__ = "mock_tests"
    __table_args__ = (
        CheckConstraint(_in("status", ("generating", "ready", "failed")), name="ck_mock_status"),
        CheckConstraint("duration_minutes BETWEEN 1 AND 400", name="ck_mock_duration"),
        Index("ix_mock_user", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("syllabus_versions.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(8), nullable=False)  # pyq | ai | mixed
    status: Mapped[str] = mapped_column(String(12), default="generating", nullable=False)
    progress: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    stage: Mapped[str] = mapped_column(String(60), default="queued", nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    composition: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    total_questions: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    marks_correct: Mapped[int] = mapped_column(SmallInteger, default=4, nullable=False)
    marks_wrong: Mapped[int] = mapped_column(SmallInteger, default=-1, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)


class MockTestQuestion(Base):
    __tablename__ = "mock_test_questions"
    __table_args__ = (UniqueConstraint("mock_test_id", "question_id"),)

    mock_test_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mock_tests.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    question_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("questions.id"), nullable=False, index=True)
    section: Mapped[str] = mapped_column(String(20), nullable=False)
    question: Mapped[Question] = relationship(lazy="joined")


class TestAttempt(UUIDPk, Audited, Base):
    __tablename__ = "test_attempts"
    __test__ = False
    __table_args__ = (
        CheckConstraint(_in("status", ("in_progress", "submitted", "auto_submitted")), name="ck_attempt_status"),
        Index("uq_open_attempt", "mock_test_id", "user_id", unique=True, postgresql_where="status = 'in_progress'"),
        Index("ix_attempt_user", "user_id", "started_at"),
    )

    mock_test_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mock_tests.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="in_progress", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    warnings: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0", nullable=False)  # times the student left the test window
    test: Mapped[MockTest] = relationship(lazy="joined")


class StudentResponse(Base):
    __tablename__ = "student_responses"
    __table_args__ = (
        CheckConstraint("selected IS NULL OR selected IN ('A','B','C','D')", name="ck_response_selected"),
        CheckConstraint("time_spent_seconds >= 0", name="ck_response_time"),
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("test_attempts.id", ondelete="CASCADE"), primary_key=True)
    question_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("questions.id"), primary_key=True, index=True)
    selected: Mapped[str | None] = mapped_column(String(1))
    marked_for_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    time_spent_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    answer_changes: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    answer_path: Mapped[str] = mapped_column(String(240), default="", server_default="", nullable=False)  # "BC-": chose B, then C, then cleared it
    is_correct: Mapped[bool | None] = mapped_column(Boolean)
    marks: Mapped[int | None] = mapped_column(SmallInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Result(Base):
    __tablename__ = "results"

    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("test_attempts.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    max_score: Mapped[int] = mapped_column(Integer, nullable=False)
    correct: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    incorrect: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    unanswered: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    accuracy: Mapped[float | None] = mapped_column(Float)
    time_taken_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    breakdown: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChapterPerformance(Base):
    """Rolling per-chapter aggregates, rebuilt from responses after every submission."""

    __tablename__ = "performance_analytics"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapters.id"), primary_key=True)
    seen: Mapped[int] = mapped_column(Integer, nullable=False)
    attempted: Mapped[int] = mapped_column(Integer, nullable=False)
    correct: Mapped[int] = mapped_column(Integer, nullable=False)
    low_confidence: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    repeated_mistakes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_seconds: Mapped[float | None] = mapped_column(Float)
    weakness: Mapped[float] = mapped_column(Float, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Mistake(Base):
    """One question in a student's notebook. Worked out from their answers; see services/notebook.py."""

    __tablename__ = "mistakes"
    __table_args__ = (
        CheckConstraint(_in("reason", ("wrong", "guessed")), name="ck_mistakes_reason"),
        CheckConstraint("step BETWEEN 0 AND 3", name="ck_mistakes_step"),
        Index("ix_mistakes_due", "user_id", "due_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    question_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True)
    reason: Mapped[str] = mapped_column(String(8), nullable=False)
    step: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # which gap it is waiting out: 1, 3, 7 or 21 days
    missed: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # times answered wrongly
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    learned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    question: Mapped[Question] = relationship(lazy="joined")


class MistakeReview(UUIDPk, Base):
    """One answer given in the notebook. A blank answer means "I don't know"."""

    __tablename__ = "mistake_reviews"
    __table_args__ = (
        CheckConstraint("selected IS NULL OR selected IN ('A','B','C','D')", name="ck_reviews_selected"),
        Index("ix_mistake_reviews_user", "user_id", "question_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    question_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    selected: Mapped[str | None] = mapped_column(String(1))
    guessed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


REPORT_KINDS = ("answer", "text", "figure", "place", "syllabus", "other")


class QuestionReport(UUIDPk, Base):
    """A mistake in a question, reported by a student. One open report per student and question."""

    __tablename__ = "question_reports"
    __table_args__ = (
        CheckConstraint(_in("kind", REPORT_KINDS), name="ck_reports_kind"),
        CheckConstraint(_in("status", ("open", "fixed", "dismissed")), name="ck_reports_status"),
        Index("uq_open_report", "question_id", "user_id", unique=True, postgresql_where="status = 'open'"),
    )

    question_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    note: Mapped[str] = mapped_column(String(1000), default="", server_default="", nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open", nullable=False)
    reply: Mapped[str] = mapped_column(String(500), default="", server_default="", nullable=False)  # shown to the students who reported it
    closed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TestFeedback(Base):
    """What a student thought of one finished test."""

    __tablename__ = "test_feedback"
    __test__ = False  # the name starts like a test, and pytest would try to collect it
    __table_args__ = (
        CheckConstraint("rating between 1 and 5", name="ck_feedback_rating"),
        CheckConstraint("difficulty in ('easy', 'right', 'hard')", name="ck_feedback_difficulty"),
    )

    attempt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("test_attempts.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    difficulty: Mapped[str | None] = mapped_column(String(8))
    note: Mapped[str] = mapped_column(String(1000), default="", server_default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


# ------------------------------------------------------------------ AI


@event.listens_for(Question.correct_answers, "set", active_history=True)
def _answer_changed(q: Question, new: list[str], old, _) -> None:
    """An AI explanation argues for the old answer, so it goes when the answer changes. One that an administrator wrote stays."""
    if isinstance(old, list) and old and sorted(old) != sorted(new) and q.solution_source != "admin":
        q.solution = q.solution_source = None


class AIGenerationLog(UUIDPk, Base):
    __tablename__ = "ai_generation_logs"
    __table_args__ = (Index("ix_ai_logs_created", "created_at"),)

    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # mock_test | questions | explain | chat | solution
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    mock_test_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mock_tests.id", ondelete="SET NULL"))
    model: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    request: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    trace: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatMessage(UUIDPk, Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_thread", "user_id", "thread_id", "created_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    thread_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    question_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("questions.id", ondelete="SET NULL"))
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    actions: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())


class StoredPicture(Base):
    """A rendered question crop or figure (WebP), used where the source PDF is not on the server."""

    __tablename__ = "stored_pictures"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class AppSetting(Audited, Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
