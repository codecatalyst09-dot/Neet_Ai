"""Question generation for the review queue (not tied to a test)."""

import logging
import uuid

from app.agents.graph import GenerationFailed, run_workflow
from app.agents.llm import get_llm

from .exam import _pool

log = logging.getLogger("generation")


def generate_batch(version_id: uuid.UUID, user_id: uuid.UUID | None, body: dict, llm=None) -> list[uuid.UUID]:
    cfg = {
        "kind": "chapter", "source": "ai", "count": body["count"], "chapter_ids": [body["chapter_id"]], "topic_ids": body.get("topic_ids") or [],
        "fill_with_pyq": False, "allow_partial": True,
    }  # fmt: skip
    if body.get("difficulty"):
        cfg["difficulty_mix"] = {body["difficulty"]: 100}
    questions, _ = run_workflow(cfg, version_id, user_id, llm=llm, kind="questions")
    return [q for q, _ in questions]


def start(version_id: uuid.UUID, user_id: uuid.UUID, body: dict) -> None:
    get_llm()  # raises LLMUnavailable now, while the administrator can see it

    def run() -> None:
        try:
            generate_batch(version_id, user_id, body)
        except GenerationFailed as e:
            log.info("question generation stopped: %s", e)  # the reason is stored in ai_generation_logs
        except Exception:
            log.exception("question generation failed")

    _pool.submit(run)
