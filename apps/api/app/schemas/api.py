import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Difficulty = Literal["easy", "medium", "hard"]
Letter = Literal["A", "B", "C", "D"]
SubjectCode = Literal["physics", "chemistry", "biology"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginIn(Strict):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class ProfileIn(Strict):
    full_name: str | None = Field(None, min_length=1, max_length=120)
    target_year: int | None = Field(None, ge=2026, le=2040)
    target_score: int | None = Field(None, ge=0, le=720)


class PaperRef(Strict):
    exam: Literal["NEET", "AIPMT"]
    year: int = Field(ge=1990, le=2040)
    paper_code: str = Field(min_length=1, max_length=40)


class GenerateTestIn(Strict):
    kind: Literal["full", "subject", "chapter", "topic", "pyq", "custom", "adaptive"]
    paper: PaperRef | None = None  # required for kind "pyq"
    source: Literal["pyq", "ai", "mixed"] = "pyq"
    subjects: list[SubjectCode] = Field(default_factory=list, max_length=3)
    chapter_ids: list[int] = Field(default_factory=list, max_length=120)
    topic_ids: list[int] = Field(default_factory=list, max_length=200)
    count: int | None = Field(None, ge=1, le=180)
    duration_minutes: int | None = Field(None, ge=1, le=400)
    difficulty_mix: dict[Difficulty, int] | None = None
    ai_share: float | None = Field(None, gt=0, lt=1)
    fill_with_pyq: bool = True
    syllabus_version_id: uuid.UUID | None = None
    title: str | None = Field(None, min_length=1, max_length=160)

    @model_validator(mode="after")
    def _consistent(self):
        if self.kind == "pyq":
            if self.paper is None:
                raise ValueError("choose a previous-year paper")
            self.source = "pyq"
        elif self.kind != "full" and not self.count:
            raise ValueError("count is required unless kind is 'full' or 'pyq'")
        if self.kind == "subject" and not self.subjects:
            raise ValueError("choose at least one subject")
        if self.kind == "chapter" and not self.chapter_ids:
            raise ValueError("choose at least one chapter")
        if self.kind == "topic" and not self.topic_ids:
            raise ValueError("choose at least one topic")
        if self.difficulty_mix is not None:
            if any(v < 0 for v in self.difficulty_mix.values()) or sum(self.difficulty_mix.values()) != 100:
                raise ValueError("difficulty percentages must add up to 100")
        return self


class AnswerIn(Strict):
    question_id: uuid.UUID
    selected: Letter | None = None
    marked_for_review: bool = False
    low_confidence: bool = False
    time_spent_seconds: int = Field(0, ge=0, le=36000)


class ChatIn(Strict):
    message: str = Field(min_length=1, max_length=2000)
    thread_id: uuid.UUID | None = None
    question_id: uuid.UUID | None = None


class GenerateQuestionsIn(Strict):
    chapter_id: int
    topic_ids: list[int] = Field(default_factory=list, max_length=20)
    count: int = Field(5, ge=1, le=30)
    difficulty: Difficulty | None = None


class ExplainIn(Strict):
    question_id: uuid.UUID


class QuestionPatch(Strict):
    stem: str | None = Field(None, min_length=1, max_length=6000)
    options: dict[Letter, str] | None = None
    correct_answers: list[Letter] | None = Field(None, max_length=4)
    scoring: Literal["normal", "multiple", "dropped"] | None = None
    chapter_id: int | None = None
    topic_id: int | None = None
    difficulty: Difficulty | None = None
    status: Literal["approved", "pending", "rejected"] | None = None
    solution: str | None = Field(None, max_length=8000)
    show_original: bool | None = None
    verified: bool | None = None


class SyllabusVersionPatch(Strict):
    is_active: Literal[True] | None = None
    pattern: dict | None = None


class SyllabusTopicPatch(Strict):
    included: bool
    note: str = Field("", max_length=300)


class ExclusionPatch(Strict):
    is_enabled: bool


class SyllabusCloneIn(Strict):
    code: str = Field(pattern=r"^NEET_20\d\d[A-Z0-9_]*$", max_length=40)
    title: str = Field(min_length=3, max_length=200)
    exam_year: int = Field(ge=2026, le=2040)


class UserPatch(Strict):
    is_active: bool


class ModelConfigIn(Strict):
    base_url: str = Field(pattern=r"^https?://", max_length=300)
    model: str = Field(max_length=120)
    solver_model: str = Field("", max_length=120)


class UrlIngestIn(Strict):
    url: str = Field(pattern=r"^https://", max_length=600)
    kind: Literal["question_paper", "answer_key", "syllabus", "ncert", "official_notice"]
    permission_confirmed: Literal[True]
    exam: Literal["NEET", "AIPMT"] | None = None
    year: int | None = Field(None, ge=1990, le=2040)
    paper_code: str | None = Field(None, max_length=40)
    subject: SubjectCode | None = None
    publisher: str = Field("", max_length=120)
    is_official: bool = False
