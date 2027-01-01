import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import cast, func, or_, select
from sqlalchemy import Date as SADate

from app.agents import qualify
from app.agents.llm import get_llm, is_configured, model_config
from app.core.config import get_settings
from app.core.limits import rate_limit
from app.core.security import DB, AdminUser, current_admin
from app.ingestion.jobs import enqueue, notify
from app.ingestion import linking, newsyllabus
from app.ingestion.repair import DAMAGED
from app.ingestion.syllabus import activate, remap_eligibility
from app.ingestion.textnorm import content_hash
from app.models import (
    AdminAuditLog, AIGenerationLog, AppSetting, Chapter, Document, IngestionJob, KnowledgeChunk, MockTest, Question, QuestionEligibility,
    QuestionSource, Result, Subject, SyllabusExclusion, SyllabusTopic, SyllabusVersion, TestAttempt, Topic, User,
)
from app.models.base import utcnow
from app.rag import index
from app.schemas.api import (
    ExclusionPatch, ModelConfigIn, QuestionPatch, ReportCloseIn, ReviewPatch, SyllabusCloneIn, SyllabusTopicPatch, SyllabusVersionPatch, UrlIngestIn, UserPatch,
)
from app.services import exam, feedback, reports, uploads
from app.services.views import admin_view, reference_label

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(current_admin)])
Page = Annotated[int, Query(ge=1)]
Size = Annotated[int, Query(ge=1, le=100)]
Kind = Literal["question_paper", "answer_key", "syllabus", "ncert", "official_notice"]


def background_work() -> None:
    if get_settings().on_vercel:
        raise HTTPException(409, "This website's server cannot run long jobs. Do this on the computer that holds the papers, then publish it.")


LongJob = Depends(background_work)


def audit(db: DB, actor: User, action: str, entity: str, entity_id: object, **changes) -> None:
    db.add(AdminAuditLog(actor_id=actor.id, action=action, entity=entity, entity_id=str(entity_id), changes=changes))


def paged(db: DB, q, page: int, size: int, order) -> tuple[list, int]:
    total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery()))
    return db.scalars(q.order_by(*order).offset((page - 1) * size).limit(size)).unique().all(), total


# ------------------------------------------------------------------ overview


@router.get("/features")
def features() -> dict:
    """What this server can do, so the admin screens only offer what works."""
    return {"long_jobs": not get_settings().on_vercel}


@router.get("/overview")
def overview(db: DB) -> dict:
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    live = (Question.deleted_at.is_(None),)

    def count(*where) -> int:
        return db.scalar(select(func.count()).select_from(Question).where(*live, *where))

    eligible = db.scalar(select(func.count()).select_from(QuestionEligibility).where(QuestionEligibility.version_id == v.id, QuestionEligibility.eligible)) if v else 0
    by_subject = db.execute(
        select(Subject.code, Question.difficulty, func.count()).join(Subject, Subject.id == Question.subject_id)
        .where(*live, Question.status == "approved").group_by(Subject.code, Question.difficulty)
    ).all()  # fmt: skip
    return {
        "questions": {"total": count(), "approved": count(Question.status == "approved"), "pending": count(Question.status == "pending"),
                      "rejected": count(Question.status == "rejected"), "pyq": count(Question.origin == "pyq"), "bank": count(Question.origin == "bank"), "ai": count(Question.origin == "ai"),
                      "duplicates": count(Question.duplicate_of.is_not(None)), "unverified": count(~Question.verified, Question.status == "approved"),
                      "text_unchecked": count(Question.show_original), "eligible": eligible},
        "by_subject": [{"subject": s, "difficulty": d, "count": n} for s, d, n in by_subject],
        "documents": dict(db.execute(select(Document.kind, func.count()).where(Document.deleted_at.is_(None)).group_by(Document.kind)).all()),
        "ncert_passages": db.scalar(select(func.count()).select_from(KnowledgeChunk).join(Document).where(Document.kind == "ncert")),
        "formula_passages": db.scalar(select(func.count()).select_from(KnowledgeChunk).join(Document).where(Document.kind == "formula_sheet")),
        "jobs": dict(db.execute(select(IngestionJob.status, func.count()).group_by(IngestionJob.status)).all()),
        "users": db.scalar(select(func.count()).select_from(User).where(User.deleted_at.is_(None))),
        "tests_finished": db.scalar(select(func.count()).select_from(Result)),
        "reported": reports.waiting(db), "syllabus": v.code if v else None, "model_available": is_configured(),
    }  # fmt: skip


@router.get("/analytics")
def usage(db: DB) -> dict:
    """Activity and question quality signals, from stored attempts only."""
    day = cast(TestAttempt.submitted_at, SADate)
    per_day = db.execute(
        select(day, func.count(), func.avg(100.0 * Result.score / func.nullif(Result.max_score, 0)))
        .join(Result, Result.attempt_id == TestAttempt.id).group_by(day).order_by(day.desc()).limit(30)
    ).all()  # fmt: skip
    ai = db.execute(
        select(AIGenerationLog.kind, AIGenerationLog.status, func.count(), func.sum(AIGenerationLog.tokens_in), func.sum(AIGenerationLog.tokens_out))
        .group_by(AIGenerationLog.kind, AIGenerationLog.status)
    ).all()  # fmt: skip
    return {
        "attempts_per_day": [{"date": d, "attempts": n, "average_percent": round(float(p), 2) if p is not None else None} for d, n, p in reversed(per_day)],
        "ai_usage": [{"kind": k, "status": s, "runs": n, "tokens_in": i or 0, "tokens_out": o or 0} for k, s, n, i, o in ai],
        "observed_difficulty": db.scalar(select(func.count()).select_from(Question).where(Question.difficulty_source == "observed")),
    }  # fmt: skip


# ------------------------------------------------------------------ documents and ingestion


def job_out(j: IngestionJob) -> dict:
    return {
        "id": str(j.id), "document_id": str(j.document_id), "filename": j.document.filename, "kind": j.document.kind, "status": j.status,
        "stage": j.stage, "progress": j.progress, "attempts": j.attempts, "max_attempts": j.max_attempts, "stats": j.stats,
        "warnings": j.warnings, "error": j.error, "created_at": j.created_at, "started_at": j.started_at, "finished_at": j.finished_at,
    }  # fmt: skip


def doc_out(d: Document) -> dict:
    return {
        "id": str(d.id), "kind": d.kind, "filename": d.filename, "title": d.title, "publisher": d.publisher, "is_official": d.is_official,
        "rights_note": d.rights_note, "exam": d.exam, "year": d.year, "paper_code": d.paper_code, "pages": d.pages, "size_bytes": d.size_bytes,
        "meta": d.meta, "created_at": d.created_at,
    }  # fmt: skip


def _upload_result(doc: Document, job: IngestionJob | None) -> dict:
    return {"document": doc_out(doc), "job_id": str(job.id) if job else None, "duplicate": job is None}


@router.post("/documents/upload", status_code=202, dependencies=[LongJob, Depends(rate_limit("upload", 60, 600))])
def upload(
    admin: AdminUser, db: DB, file: Annotated[UploadFile, File()], kind: Annotated[Kind, Form()],
    exam_name: Annotated[Literal["NEET", "AIPMT"] | None, Form(alias="exam")] = None, year: Annotated[int | None, Form(ge=1990, le=2040)] = None,
    paper_code: Annotated[str | None, Form(max_length=40, pattern=r"^[A-Za-z0-9 _-]*$")] = None,
    subject: Annotated[Literal["physics", "chemistry", "biology"] | None, Form()] = None,
    title: Annotated[str | None, Form(max_length=200)] = None, publisher: Annotated[str | None, Form(max_length=120)] = None,
    rights_note: Annotated[str | None, Form(max_length=1000)] = None, is_official: Annotated[bool, Form()] = False,
) -> dict:  # fmt: skip
    """Store one PDF and queue it for ingestion."""
    doc, job = uploads.receive(db, file, kind, {
        "exam": exam_name, "year": year, "paper_code": paper_code or None, "subject": subject, "title": title or None,
        "publisher": publisher or None, "rights_note": rights_note or None, "is_official": is_official or None,
    })  # fmt: skip
    audit(db, admin, "upload", "document", doc.id, filename=doc.filename, duplicate=job is None)
    db.commit()
    notify()
    return _upload_result(doc, job)


@router.post("/documents/bulk-upload", status_code=202, dependencies=[LongJob, Depends(rate_limit("upload", 60, 600))])
def bulk_upload(admin: AdminUser, db: DB, files: Annotated[list[UploadFile], File()], kind: Annotated[Kind, Form()] = "question_paper") -> dict:
    """Store several PDFs. One bad file does not stop the others; each gets its own outcome."""
    if len(files) > 50:
        raise HTTPException(422, "Upload at most 50 files at a time")
    out = []
    for f in files:
        try:
            doc, job = uploads.receive(db, f, kind, {})
            audit(db, admin, "upload", "document", doc.id, filename=doc.filename, duplicate=job is None)
            db.commit()
            out.append({"filename": f.filename, "error": None} | _upload_result(doc, job))
        except uploads.UploadError as e:
            db.rollback()
            out.append({"filename": f.filename, "error": str(e), "document": None, "job_id": None, "duplicate": False})
    notify()
    return {"results": out}


@router.post("/documents/from-url", status_code=202, dependencies=[LongJob, Depends(rate_limit("upload", 60, 600))])
def from_url(body: UrlIngestIn, admin: AdminUser, db: DB) -> dict:
    """Fetch a public PDF from an allow-listed official site."""
    fields = body.model_dump(exclude={"url", "kind", "permission_confirmed"})
    doc, job = uploads.fetch(db, body.url, body.kind, {k: v or None for k, v in fields.items()})
    audit(db, admin, "fetch", "document", doc.id, url=body.url)
    db.commit()
    notify()
    return _upload_result(doc, job)


@router.get("/documents")
def documents(db: DB, kind: Kind | Literal["question_bank", "formula_sheet"] | None = None, page: Page = 1, size: Size = 50) -> dict:
    q = select(Document).where(Document.deleted_at.is_(None))
    if kind:
        q = q.where(Document.kind == kind)
    rows, total = paged(db, q, page, size, (Document.year.desc().nulls_last(), Document.created_at.desc()))
    n = dict(db.execute(
        select(QuestionSource.document_id, func.count()).where(QuestionSource.relation == "extracted_from", QuestionSource.document_id.in_([d.id for d in rows]))
        .group_by(QuestionSource.document_id)
    ).all())  # fmt: skip
    return {"items": [doc_out(d) | {"questions": n.get(d.id, 0)} for d in rows], "total": total, "page": page, "size": size}


@router.get("/ingestion/jobs")
def jobs(db: DB, status: Literal["queued", "running", "succeeded", "failed"] | None = None, page: Page = 1, size: Size = 25) -> dict:
    q = select(IngestionJob)
    if status:
        q = q.where(IngestionJob.status == status)
    rows, total = paged(db, q, page, size, (IngestionJob.created_at.desc(),))
    return {"items": [job_out(j) for j in rows], "total": total, "page": page, "size": size}


@router.post("/ingestion/jobs/{job_id}/retry", status_code=202, dependencies=[LongJob])
def retry(job_id: uuid.UUID, admin: AdminUser, db: DB) -> dict:
    j = db.get(IngestionJob, job_id)
    if j is None:
        raise HTTPException(404, "Job not found")
    if j.status in ("queued", "running"):
        raise HTTPException(409, "This job is already waiting or running")
    new = enqueue(db, j.document)
    audit(db, admin, "retry", "ingestion_job", j.id)
    db.commit()
    notify()
    return {"job_id": str(new.id)}


# ------------------------------------------------------------------ questions


@router.get("/questions")
def questions(
    db: DB, q: Annotated[str | None, Query(max_length=200)] = None, subject: str | None = None, chapter_id: int | None = None,
    topic_id: int | None = None, year: int | None = None, exam_name: Annotated[str | None, Query(alias="exam")] = None,
    status: Literal["approved", "pending", "rejected"] | None = None, origin: Literal["pyq", "bank", "ai"] | None = None,
    difficulty: Literal["easy", "medium", "hard"] | None = None,
    issue: Literal["unverified", "text_unchecked", "duplicate", "out_of_syllabus"] | None = None, page: Page = 1, size: Size = 25,
) -> dict:  # fmt: skip
    s = select(Question).where(Question.deleted_at.is_(None))
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        s = s.where(or_(Question.stem.ilike(like), Question.public_id.ilike(like)))
    if subject:
        s = s.where(Question.subject_id == select(Subject.id).where(Subject.code == subject).scalar_subquery())
    for col, val in ((Question.chapter_id, chapter_id), (Question.topic_id, topic_id), (Question.year, year), (Question.exam, exam_name),
                     (Question.status, status), (Question.origin, origin), (Question.difficulty, difficulty)):  # fmt: skip
        if val is not None:
            s = s.where(col == val)
    if issue == "unverified":
        s = s.where(~Question.verified)
    elif issue == "text_unchecked":
        s = s.where(Question.show_original)
    elif issue == "duplicate":
        s = s.where(Question.duplicate_of.is_not(None))
    elif issue == "out_of_syllabus":
        v = db.scalar(select(SyllabusVersion.id).where(SyllabusVersion.is_active))
        s = s.where(Question.id.in_(select(QuestionEligibility.question_id).where(QuestionEligibility.version_id == v, ~QuestionEligibility.eligible)))
    rows, total = paged(db, s, page, size, (Question.year.desc().nulls_first(), Question.public_id))
    return {"items": [with_eligibility(db, x) for x in rows], "total": total, "page": page, "size": size}


def with_eligibility(db: DB, q: Question) -> dict:
    e = db.execute(
        select(QuestionEligibility.eligible, QuestionEligibility.reason).join(SyllabusVersion, SyllabusVersion.id == QuestionEligibility.version_id)
        .where(QuestionEligibility.question_id == q.id, SyllabusVersion.is_active)
    ).first()  # fmt: skip
    return admin_view(q) | {"eligible": e.eligible if e else None, "eligibility_reason": e.reason if e else ""}


@router.get("/questions/{question_id}")
def question(question_id: uuid.UUID, db: DB) -> dict:
    x = db.get(Question, question_id)
    if x is None or x.deleted_at:
        raise HTTPException(404, "Question not found")
    return with_eligibility(db, x)


def _set_chapter(db: DB, x: Question, body: QuestionPatch) -> None:
    fields = body.model_fields_set
    if "chapter_id" in fields and body.chapter_id != x.chapter_id:
        ch = db.get(Chapter, body.chapter_id) if body.chapter_id else None
        if ch is None:
            raise HTTPException(422, "Choose an existing chapter")
        x.chapter_id, x.subject_id, x.topic_id = ch.id, ch.subject_id, None
    if "topic_id" in fields:
        t = db.get(Topic, body.topic_id) if body.topic_id else None
        if body.topic_id and (t is None or t.chapter_id != x.chapter_id):
            raise HTTPException(422, "That topic does not belong to the question's chapter")
        x.topic_id = body.topic_id
    if fields & {"chapter_id", "topic_id", "section_id"}:
        db.flush()
        db.refresh(x, ["chapter", "topic"])
        if body.section_id:
            ref = next((s["reference"] for s in linking.chapter_sections(db, x.chapter) if s["reference"]["chunk_id"] == str(body.section_id)), None)
            if ref is None:
                raise HTTPException(422, "That book section does not teach the question's chapter")
            x.reference = ref | {"chosen": True}
        else:  # the old page belonged to the old topic
            x.reference = linking.reference_for(db, x, db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active)))


@router.get("/chapters/{chapter_id}/sections")
def chapter_sections(chapter_id: int, db: DB) -> list[dict]:
    """Book sections that teach a chapter, for correcting a question's reference."""
    c = db.get(Chapter, chapter_id)
    if c is None:
        raise HTTPException(404, "Chapter not found")
    return [{"id": s["reference"]["chunk_id"], "label": reference_label(s["reference"]), "heading": s["reference"]["heading"], "topics": [t for t in s["topics"] if t]}
            for s in linking.chapter_sections(db, c)]  # fmt: skip


@router.patch("/questions/{question_id}")
def edit_question(question_id: uuid.UUID, body: QuestionPatch, admin: AdminUser, db: DB) -> dict:
    """Correct, approve or reject a question. Finished tests are marked again when the answer changes."""
    x = db.scalar(select(Question).where(Question.id == question_id, Question.deleted_at.is_(None)).with_for_update(of=Question))
    if x is None:
        raise HTTPException(404, "Question not found")
    keys = list({k for k in body.model_fields_set if k not in ("options", "section_id")} | {"reference", "stem", "solution"})
    before = {k: getattr(x, k) for k in keys} | {"options": {o.label: o.text for o in x.options}}
    old_key = (sorted(x.correct_answers), x.scoring)
    _set_chapter(db, x, body)
    for k in ("stem", "difficulty", "status", "solution", "verified", "scoring"):
        if k in body.model_fields_set and (k == "solution" or getattr(body, k) is not None):
            setattr(x, k, getattr(body, k))
    if "difficulty" in body.model_fields_set:
        x.difficulty_source = "admin"
    if "solution" in body.model_fields_set:
        x.solution_source = "admin" if body.solution else None
    for o in x.options:
        if body.options and o.label in body.options:
            o.text = body.options[o.label]
    texts = {o.label: o.text for o in x.options}
    if "solution" not in body.model_fields_set and x.solution_source != "admin" and (x.stem != before["stem"] or texts != before["options"]):
        x.solution = x.solution_source = None  # the AI explained the old wording
    if body.correct_answers is not None:
        x.correct_answers, x.answer_source = sorted(set(body.correct_answers)), "admin"
        if "scoring" not in body.model_fields_set:
            x.scoring = "dropped" if not x.correct_answers else "multiple" if len(x.correct_answers) > 1 else "normal"
    if x.scoring != "dropped" and not x.correct_answers:
        raise HTTPException(422, "Set the correct answer first, or mark the question as dropped")
    if x.scoring == "normal" and len(x.correct_answers) > 1:
        raise HTTPException(422, "Several correct answers need the 'multiple' scoring rule")
    if body.status == "approved":
        if x.scoring == "dropped" and x.answer_source == "missing":
            raise HTTPException(422, "Set the correct answer before approving this question")
        if any(not o.text.strip() and not any(f["slot"] == o.label for f in x.figures) for o in x.options):
            raise HTTPException(422, "Every option needs text or a picture before approval")
        x.verified = body.verified if body.verified is not None else True
        x.show_original = False  # the administrator has compared the text with the page
        if x.verified and x.answer_source == DAMAGED:
            x.answer_source = "admin"
        if x.quality:
            x.quality = x.quality | {"human_review": "approved"}
    elif body.status == "rejected" and x.quality:
        x.quality = x.quality | {"human_review": "rejected"}
    x.updated_by = admin.id
    db.flush()
    db.refresh(x, ["chapter", "topic"])
    x.content_hash = content_hash(x.stem, {o.label: o.text for o in x.options})
    for v in db.scalars(select(SyllabusVersion)):
        remap_eligibility(db, v, [x])
    after = {k: getattr(x, k) for k in keys} | {"options": {o.label: o.text for o in x.options}}
    changed = {k: {"from": before[k], "to": after[k]} for k in after if before[k] != after[k]}
    regraded = exam.regrade(db, x.id) if (sorted(x.correct_answers), x.scoring) != old_key else 0
    audit(db, admin, "edit", "question", x.public_id, regraded_attempts=regraded, **changed)
    index.index_questions(db, [x])
    db.commit()
    return with_eligibility(db, x) | {"regraded_attempts": regraded}


@router.delete("/questions/{question_id}", status_code=204)
def delete_question(question_id: uuid.UUID, admin: AdminUser, db: DB) -> None:
    """Takes a question out of the bank. Past tests that used it keep it."""
    x = db.get(Question, question_id)
    if x is None or x.deleted_at:
        raise HTTPException(404, "Question not found")
    x.deleted_at = utcnow()
    audit(db, admin, "delete", "question", x.public_id)
    db.flush()
    index.index_questions(db, [x])
    db.commit()


# ------------------------------------------------------------------ mistakes reported by students


@router.get("/reports")
def reported(db: DB, status: Literal["open", "fixed", "dismissed"] = "open", page: Page = 1, size: Size = 20) -> dict:
    """Questions with reports, the most reported first. Who reported it is not shown."""
    rows, total = reports.grouped(db, status, page, size)
    return {"items": [{"question": with_eligibility(db, q), "reports": [
        {"id": str(r.id), "kind": r.kind, "note": r.note, "created_at": r.created_at, "reply": r.reply, "closed_at": r.closed_at} for r in rs]} for q, rs in rows],
        "total": total, "page": page, "size": size}  # fmt: skip


@router.post("/questions/{question_id}/reports/close")
def close_reports(question_id: uuid.UUID, body: ReportCloseIn, admin: AdminUser, db: DB) -> dict:
    """Close every open report on a question. The reply is shown to the students who reported it."""
    x = db.get(Question, question_id)
    if x is None:
        raise HTTPException(404, "Question not found")
    n = reports.close(db, admin.id, question_id, body.status, body.reply.strip())
    audit(db, admin, "close reports", "question", x.public_id, status=body.status, reports=n, reply=body.reply.strip())
    db.commit()
    return {"closed": n}


@router.get("/feedback")
def test_feedback(db: DB, show: Literal["all", "note", "low"] = "all", page: Page = 1, size: Size = 20) -> dict:
    """What students thought of their tests, newest first, with totals. Who wrote it is not shown."""
    rows, total = feedback.listed(db, show, page, size)
    return {"summary": feedback.summary(db), "items": rows, "total": total, "page": page, "size": size}


# ------------------------------------------------------------------ syllabus


def _version(db: DB, version_id: uuid.UUID) -> SyllabusVersion:
    v = db.get(SyllabusVersion, version_id)
    if v is None:
        raise HTTPException(404, "Syllabus version not found")
    return v


@router.get("/syllabus/{version_id}/rules")
def rules(version_id: uuid.UUID, db: DB) -> dict:
    v = _version(db, version_id)
    n = dict(db.execute(select(QuestionEligibility.eligible, func.count()).where(QuestionEligibility.version_id == v.id).group_by(QuestionEligibility.eligible)).all())
    rows = db.execute(
        select(SyllabusTopic, Chapter, Topic).join(Chapter, Chapter.id == SyllabusTopic.chapter_id).outerjoin(Topic, Topic.id == SyllabusTopic.topic_id)
        .where(SyllabusTopic.version_id == v.id).order_by(Chapter.position, Topic.position.nulls_first())
    ).unique()  # fmt: skip
    return {
        "eligible": n.get(True, 0), "ineligible": n.get(False, 0), "review": v.review,
        "exclusions": [{"id": e.id, "label": e.label, "chapter_ids": e.chapter_ids, "is_enabled": e.is_enabled}
                       for e in db.scalars(select(SyllabusExclusion).where(SyllabusExclusion.version_id == v.id).order_by(SyllabusExclusion.id))],
        "entries": [{"id": s.id, "chapter_id": c.id, "chapter": c.name, "subject": c.subject.code, "topic_id": s.topic_id, "topic": t.name if t else None,
                     "included": s.included, "note": s.note} for s, c, t in rows],
    }  # fmt: skip


def _remap(db: DB, v: SyllabusVersion) -> dict:
    before = dict(db.execute(select(QuestionEligibility.question_id, QuestionEligibility.eligible).where(QuestionEligibility.version_id == v.id)).all())
    stats = remap_eligibility(db, v)
    now = dict(db.execute(select(QuestionEligibility.question_id, QuestionEligibility.eligible).where(QuestionEligibility.version_id == v.id)).all())
    index.refresh_eligibility(db, [q for q, ok in now.items() if before.get(q, False) != ok])
    return stats


@router.patch("/syllabus/entries/{entry_id}")
def edit_entry(entry_id: int, body: SyllabusTopicPatch, admin: AdminUser, db: DB) -> dict:
    """Include or leave out one chapter or topic, then recompute which questions are eligible."""
    s = db.get(SyllabusTopic, entry_id)
    if s is None:
        raise HTTPException(404, "Syllabus entry not found")
    s.included, s.note = body.included, body.note
    db.flush()
    stats = _remap(db, _version(db, s.version_id))
    audit(db, admin, "edit", "syllabus_entry", entry_id, included=body.included, **stats)
    db.commit()
    return stats


@router.patch("/syllabus/exclusions/{exclusion_id}")
def edit_exclusion(exclusion_id: int, body: ExclusionPatch, admin: AdminUser, db: DB) -> dict:
    e = db.get(SyllabusExclusion, exclusion_id)
    if e is None:
        raise HTTPException(404, "Exclusion rule not found")
    e.is_enabled = body.is_enabled
    db.flush()
    stats = _remap(db, _version(db, e.version_id))
    audit(db, admin, "edit", "syllabus_exclusion", exclusion_id, is_enabled=body.is_enabled, **stats)
    db.commit()
    return stats


@router.post("/syllabus/{version_id}/clone", status_code=201)
def clone(version_id: uuid.UUID, body: SyllabusCloneIn, admin: AdminUser, db: DB) -> dict:
    """Start next year's syllabus as an inactive copy, then edit what changed."""
    src = _version(db, version_id)
    if db.scalar(select(SyllabusVersion.id).where(SyllabusVersion.code == body.code)):
        raise HTTPException(409, "A version with that code already exists")
    v = newsyllabus.copy_version(db, src, body.code, body.title, body.exam_year, f"Copied from {src.code}; not yet checked against an official notice")
    v.review = src.review if newsyllabus.unchecked(src) else []
    stats = _remap(db, v)
    audit(db, admin, "clone", "syllabus_version", v.code, source=src.code)
    db.commit()
    return {"id": str(v.id), "code": v.code} | stats


@router.post("/syllabus/load", status_code=201, dependencies=[LongJob, Depends(rate_limit("upload", 60, 600))])
def load_syllabus(admin: AdminUser, db: DB, file: Annotated[UploadFile, File()], year: Annotated[int, Form(ge=2026, le=2040)]) -> dict:
    """Read a new official syllabus PDF, compare it with the active one, and work out which past questions it allows. It stays inactive."""
    src = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    code, title = f"NEET_{year}", f"NEET (UG) {year} syllabus"
    if src is None:
        raise HTTPException(409, "No syllabus is active, so there is nothing to compare with")
    if db.scalar(select(SyllabusVersion.id).where(SyllabusVersion.code == code)):
        raise HTTPException(409, f"{code} already exists. Edit it below, or delete it first if it was only a draft.")
    doc, job = uploads.receive(db, file, "syllabus", {"title": title, "year": year, "publisher": "National Medical Commission", "is_official": True})
    if job is None and db.scalar(select(SyllabusVersion.id).where(SyllabusVersion.document_id == doc.id)):
        raise HTTPException(409, "This is the same file as a syllabus that is already loaded")
    named = newsyllabus.years_named(Path(doc.storage_path))
    warning = f"This PDF mentions NEET {', '.join(map(str, sorted(named)))} but not {year}. Make sure it is the right file." if named and year not in named else ""
    try:
        v = newsyllabus.prepare(db, src, Path(doc.storage_path), doc.id, code, title, year, doc.filename)
    except newsyllabus.SyllabusProblem as e:
        path = Path(doc.storage_path)
        db.rollback()
        if job is not None:
            path.unlink(missing_ok=True)  # our own copy of the upload
        raise HTTPException(422, str(e)) from e
    stats = _remap(db, v)
    audit(db, admin, "load", "syllabus_version", v.code, filename=doc.filename, changed_units=len(v.review), **stats)
    db.commit()
    notify()
    return {"id": str(v.id), "code": v.code, "changed_units": len(v.review), "warning": warning} | stats


@router.get("/syllabus/{version_id}/effect")
def syllabus_effect(version_id: uuid.UUID, db: DB) -> dict:
    """Which past questions this version stops or starts using, compared with the active one."""
    return newsyllabus.effect(db, _version(db, version_id), db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active)))


@router.patch("/syllabus/{version_id}/review/{item_id}")
def review_unit(version_id: uuid.UUID, item_id: int, body: ReviewPatch, admin: AdminUser, db: DB) -> dict:
    """Tick off one changed unit, or let a group of questions back in."""
    v = _version(db, version_id)
    if all(i["id"] != item_id for i in v.review):
        raise HTTPException(404, "That unit is not on the checklist")
    stats = {}
    if body.allow is not None:
        try:
            newsyllabus.allow_named(v, item_id, body.allow, body.allowed)
        except newsyllabus.SyllabusProblem as e:
            raise HTTPException(404, str(e)) from e
        db.flush()
        stats = _remap(db, v)
    if body.checked is not None:
        v.review = [i | {"checked": body.checked} if i["id"] == item_id else i for i in v.review]
    audit(db, admin, "check", "syllabus_version", v.code, unit=item_id, **body.model_dump(exclude_unset=True), **stats)
    db.commit()
    return {"unchecked": newsyllabus.unchecked(v)} | stats


@router.delete("/syllabus/{version_id}", status_code=204)
def delete_version(version_id: uuid.UUID, admin: AdminUser, db: DB) -> None:
    """Throw away a draft. A version that is active or that tests were built from is kept."""
    v = _version(db, version_id)
    if v.is_active or db.scalar(select(MockTest.id).where(MockTest.version_id == v.id).limit(1)):
        raise HTTPException(409, "This version is in use, so it cannot be deleted")
    was = db.scalars(select(QuestionEligibility.question_id).where(QuestionEligibility.version_id == v.id, QuestionEligibility.eligible)).all()
    doc = db.get(Document, v.document_id) if v.document_id else None
    audit(db, admin, "delete", "syllabus_version", v.code)
    db.delete(v)
    db.flush()
    if doc and "uploads" in Path(doc.storage_path).parts and not db.scalar(select(SyllabusVersion.id).where(SyllabusVersion.document_id == doc.id)):
        index.remove_points(db, list(db.scalars(select(KnowledgeChunk.id).where(KnowledgeChunk.document_id == doc.id))))
        Path(doc.storage_path).unlink(missing_ok=True)
        db.delete(doc)
        db.flush()
    index.refresh_eligibility(db, was)
    db.commit()


def check_pattern(p: dict) -> dict:
    try:
        sections = [{"subject": str(s["subject"]), "count": int(s["count"])} for s in p["sections"]]
        out = p | {"sections": sections, "total_questions": int(p["total_questions"]), "duration_minutes": int(p["duration_minutes"]),
                   "marks_correct": int(p["marks_correct"]), "marks_wrong": int(p["marks_wrong"])}  # fmt: skip
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(422, f"The exam pattern is incomplete: {e}") from e
    if {s["subject"] for s in sections} - {"physics", "chemistry", "biology"} or len({s["subject"] for s in sections}) != len(sections):
        raise HTTPException(422, "Each section must be a different subject: physics, chemistry or biology")
    if any(s["count"] < 1 for s in sections) or sum(s["count"] for s in sections) != out["total_questions"]:
        raise HTTPException(422, "Section counts must add up to the total number of questions")
    if not 1 <= out["duration_minutes"] <= 400 or out["marks_correct"] < 1 or out["marks_wrong"] > 0:
        raise HTTPException(422, "Check the duration and the marks")
    return out


@router.patch("/syllabus/{version_id}")
def edit_version(version_id: uuid.UUID, body: SyllabusVersionPatch, admin: AdminUser, db: DB) -> dict:
    v = _version(db, version_id)
    if body.pattern is not None:
        v.pattern = check_pattern(v.pattern | body.pattern)
    if body.is_active:
        if n := newsyllabus.unchecked(v):
            raise HTTPException(409, f"Check the {n} changed unit{'s' if n > 1 else ''} first")
        activate(db, v)
        for q in db.scalars(
            select(Question).join(QuestionEligibility, QuestionEligibility.question_id == Question.id)
            .where(QuestionEligibility.version_id == v.id, QuestionEligibility.eligible, Question.reference.is_(None), Question.origin != "ai")
        ).unique().all():  # fmt: skip
            q.reference = linking.reference_for(db, q, v)  # questions that were outside the syllabus had no page yet
    audit(db, admin, "edit", "syllabus_version", v.code, **body.model_dump(exclude_unset=True))
    db.commit()
    return {"id": str(v.id), "code": v.code, "is_active": v.is_active, "pattern": v.pattern}


# ------------------------------------------------------------------ users, settings, logs


@router.get("/users")
def users(db: DB, page: Page = 1, size: Size = 25) -> dict:
    rows, total = paged(db, select(User).where(User.deleted_at.is_(None)), page, size, (User.created_at,))
    n = dict(db.execute(select(Result.user_id, func.count()).group_by(Result.user_id)).all())
    return {"items": [{"id": str(u.id), "email": u.email, "full_name": u.profile.full_name if u.profile else "", "role": u.role, "is_active": u.is_active, "verified": bool(u.neon_sub),
                       "email_verified_at": u.email_verified_at, "sign_in_method": u.sign_in_method,
                       "last_login_at": u.last_login_at, "tests_finished": n.get(u.id, 0)} for u in rows], "total": total, "page": page, "size": size}  # fmt: skip


@router.patch("/users/{user_id}")
def edit_user(user_id: uuid.UUID, body: UserPatch, admin: AdminUser, db: DB) -> dict:
    u = db.get(User, user_id)
    if u is None or u.deleted_at:
        raise HTTPException(404, "User not found")
    if u.id == admin.id:
        raise HTTPException(409, "You cannot deactivate your own account")
    u.is_active = body.is_active
    audit(db, admin, "edit", "user", u.id, is_active=body.is_active)
    db.commit()
    return {"id": str(u.id), "is_active": u.is_active}


@router.get("/settings/model")
def get_model() -> dict:
    """The API key itself is never returned; it can only be set through the environment."""
    return model_config() | {"api_key_set": bool(get_settings().llm_api_key), "available": is_configured(),
                             "embedding_model": get_settings().embedding_model, "reranker_model": get_settings().reranker_model, "check": qualify.state()}  # fmt: skip


@router.put("/settings/model")
def set_model(body: ModelConfigIn, admin: AdminUser, db: DB) -> dict:
    s = get_settings()
    # the key belongs to the configured provider: sending it to another host would leak it
    if s.llm_api_key and body.base_url.rstrip("/") != s.llm_base_url.rstrip("/"):
        raise HTTPException(422, "An API key is set for the current provider. Change LLM_BASE_URL and LLM_API_KEY together in the environment.")
    row = db.get(AppSetting, "llm") or AppSetting(key="llm", value={})
    row.value, row.updated_by = body.model_dump(), admin.id
    db.add(row)
    audit(db, admin, "edit", "setting", "llm", **body.model_dump())
    db.commit()
    return get_model()


@router.post("/settings/model/test", dependencies=[Depends(rate_limit("model-test", 10, 300))])
def test_model() -> dict:
    """One tiny real request, so a wrong key or model name shows up here and not in a student's test."""
    from app.agents.llm import LLMBadOutput, LLMUnavailable

    try:
        llm = get_llm()
        return {"ok": True, "model": llm.model, "reply": llm.text("Reply with one word.", [{"role": "user", "content": "Say ready."}])[:80]}
    except (LLMUnavailable, LLMBadOutput) as e:
        return {"ok": False, "model": model_config()["model"], "reply": str(e)}


@router.post("/settings/model/check", status_code=202, dependencies=[LongJob, Depends(rate_limit("model-check", 5, 600))])
def check_model(admin: AdminUser, db: DB) -> dict:
    """Measure the model on past questions with known answers. Until it passes, its questions reach students only after review."""
    get_llm()  # raises now if nothing is configured
    if qualify.state()["status"] == "running":
        raise HTTPException(409, "The check is already running")
    audit(db, admin, "check", "setting", "llm")
    db.commit()
    exam._pool.submit(qualify.run)
    return {"status": "running"}


@router.get("/ai-logs")
def ai_logs(db: DB, kind: str | None = None, status: str | None = None, page: Page = 1, size: Size = 25) -> dict:
    q = select(AIGenerationLog)
    if kind:
        q = q.where(AIGenerationLog.kind == kind)
    if status:
        q = q.where(AIGenerationLog.status == status)
    rows, total = paged(db, q, page, size, (AIGenerationLog.created_at.desc(),))
    cols = ("kind", "model", "status", "request", "trace", "tokens_in", "tokens_out", "duration_ms", "error", "created_at")
    return {"items": [{"id": str(x.id)} | {c: getattr(x, c) for c in cols} for x in rows], "total": total, "page": page, "size": size}


@router.get("/audit-log")
def audit_log(db: DB, page: Page = 1, size: Size = 25) -> dict:
    rows, total = paged(db, select(AdminAuditLog), page, size, (AdminAuditLog.created_at.desc(),))
    who = dict(db.execute(select(User.id, User.email)).all())
    return {"items": [{"id": str(x.id), "actor": who.get(x.actor_id), "action": x.action, "entity": x.entity, "entity_id": x.entity_id,
                       "changes": x.changes, "created_at": x.created_at} for x in rows], "total": total, "page": page, "size": size}  # fmt: skip
