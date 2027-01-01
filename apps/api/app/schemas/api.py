import re
import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

Difficulty = Literal["easy", "medium", "hard"]
Letter = Literal["A", "B", "C", "D"]
SubjectCode = Literal["physics", "chemistry", "biology"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _email(v: str) -> str:
    v = v.strip().lower()
    if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+", v):
        raise ValueError("Enter a valid email address")
    return v


def _password(v: str) -> str:
    if len(v) < 8:
        raise ValueError("Use at least 8 characters")
    if len(v.encode()) > 72:  # the hash reads no further, so a longer one would only look stronger
        raise ValueError("Use at most 72 characters")
    if v.lower() in EASY_PASSWORDS or len(set(v)) < 3:
        raise ValueError("This password is too easy to guess")
    return v


EASY_PASSWORDS = {"password", "password1", "password123", "12345678", "123456789", "1234567890", "qwertyuiop", "qwerty123", "11111111", "iloveyou",
                  "student123", "admin123", "abcd1234", "abc12345", "neet2026", "neet2027", "neet2028"}  # fmt: skip
Email = Annotated[str, Field(max_length=254), AfterValidator(_email)]
NewPassword = Annotated[str, AfterValidator(_password)]


class SignupIn(Strict):
    full_name: str = Field(min_length=1, max_length=120)
    email: Email
    password: NewPassword


class NeonIn(Strict):
    token: str = Field(min_length=20, max_length=4096)
    new_password: bool = False  # it was just changed, so every other device is signed out
    method: Literal["email", "google"] = "email"  # Neon's note does not say; kept for information only


class PasswordIn(Strict):
    current: str = Field("", max_length=200)  # empty is refused like a wrong one
    password: NewPassword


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
    collection: Literal["all", "past", "bank"] = "all"  # stored questions: past papers, the coaching question bank, or both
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
    path: list[Letter | None] | None = Field(None, max_length=60)  # every choice since the last save, when there was more than one


class WarningIn(Strict):
    count: int = Field(ge=1, le=99)  # how many warnings the browser has shown so far, so sending one twice is harmless


class NotebookAnswerIn(Strict):
    selected: Letter | None = None  # blank: "I don't know"
    guessed: bool = False
    time_spent_seconds: int = Field(0, ge=0, le=36000)


class ReportIn(Strict):
    kind: Literal["answer", "text", "figure", "place", "syllabus", "other"]
    note: str = Field("", max_length=1000)

    @model_validator(mode="after")
    def _explained(self):
        self.note = self.note.strip()
        if self.kind == "other" and not self.note:
            raise ValueError("say what is wrong")
        return self


class FeedbackIn(Strict):
    rating: int = Field(ge=1, le=5)
    difficulty: Literal["easy", "right", "hard"] | None = None
    note: str = Field("", max_length=1000)


class ReportCloseIn(Strict):
    status: Literal["fixed", "dismissed"]
    reply: str = Field("", max_length=500)


class ReviewPatch(Strict):
    checked: bool | None = None
    allow: str | None = Field(None, max_length=200)  # a group of questions that the old syllabus left out by name
    allowed: bool = True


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
    section_id: uuid.UUID | None = None  # a book section from /admin/chapters/{id}/sections
    difficulty: Difficulty | None = None
    status: Literal["approved", "pending", "rejected"] | None = None
    solution: str | None = Field(None, max_length=8000)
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
