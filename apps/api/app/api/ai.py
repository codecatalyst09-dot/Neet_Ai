import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select

from app.agents import qualify
from app.agents.llm import is_configured
from app.core.config import get_settings
from app.core.limits import rate_limit
from app.core.security import DB, AdminUser, CurrentUser
from app.models import Chapter, ChatMessage, Question
from app.schemas.api import ChatIn, ExplainIn, GenerateQuestionsIn
from app.services import generation, tutor

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/status")
def status(user: CurrentUser) -> dict:
    """What the language model may be used for, so the interface offers only what works."""
    return {"model_available": is_configured(), "trusted": qualify.is_trusted()}


@router.post("/chat", dependencies=[Depends(rate_limit("chat", 30, 300))])
def chat(body: ChatIn, user: CurrentUser, db: DB) -> dict:
    return tutor.chat(db, user.id, body.message.strip(), body.thread_id, body.question_id)


@router.get("/threads")
def threads(user: CurrentUser, db: DB) -> list[dict]:
    last = (
        select(ChatMessage.thread_id, func.max(ChatMessage.created_at).label("at"), func.min(ChatMessage.created_at).label("first"))
        .where(ChatMessage.user_id == user.id).group_by(ChatMessage.thread_id).order_by(func.max(ChatMessage.created_at).desc()).limit(30).subquery()
    )  # fmt: skip
    rows = db.execute(
        select(last.c.thread_id, last.c.at, ChatMessage.content)
        .join(ChatMessage, (ChatMessage.thread_id == last.c.thread_id) & (ChatMessage.created_at == last.c.first) & (ChatMessage.user_id == user.id))
        .order_by(last.c.at.desc())
    )  # fmt: skip
    return [{"id": str(t), "title": c[:80], "updated_at": at} for t, at, c in rows]


@router.get("/threads/{thread_id}")
def thread(thread_id: uuid.UUID, user: CurrentUser, db: DB) -> list[dict]:
    rows = db.scalars(
        select(ChatMessage).where(ChatMessage.user_id == user.id, ChatMessage.thread_id == thread_id).order_by(ChatMessage.created_at)
    ).all()
    if not rows:
        raise HTTPException(404, "Conversation not found")
    return [{"id": str(m.id), "role": m.role, "content": m.content, "citations": m.citations, "actions": m.actions, "created_at": m.created_at} for m in rows]


@router.delete("/threads/{thread_id}", status_code=204)
def delete_thread(thread_id: uuid.UUID, user: CurrentUser, db: DB) -> None:
    db.execute(delete(ChatMessage).where(ChatMessage.user_id == user.id, ChatMessage.thread_id == thread_id))
    db.commit()


@router.post("/explain-question", dependencies=[Depends(rate_limit("explain", 40, 600))])
def explain(body: ExplainIn, user: CurrentUser, db: DB) -> dict:
    q = db.get(Question, body.question_id)
    if q is None or q.deleted_at:
        raise HTTPException(404, "Question not found")
    return tutor.explain(db, user.id, q)


@router.post("/generate-questions", status_code=202, dependencies=[Depends(rate_limit("generate-questions", 10, 600))])
def generate_questions(body: GenerateQuestionsIn, user: AdminUser, db: DB) -> dict:
    """Write new questions for one chapter. They go to the review queue and reach students only after approval."""
    if get_settings().ai_scope != "full":
        raise HTTPException(409, "AI question writing is switched off. Questions come only from previous-year papers and the question bank.")
    if db.get(Chapter, body.chapter_id) is None:
        raise HTTPException(404, "Chapter not found")
    generation.start(tutor.active_version(db).id, user.id, body.model_dump())
    return {"status": "started", "message": "Questions that pass every check will appear in the review queue."}
