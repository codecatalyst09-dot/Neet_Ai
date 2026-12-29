"""Scorecard for AI-written questions: runs the real workflow with the configured model and records what happened."""

import json
import time
from collections import Counter

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.models import AIGenerationLog, Chapter, Question, SyllabusVersion
from app.models.base import utcnow

from . import qualify
from .graph import GenerationFailed, run_workflow
from .llm import get_llm

SAMPLE = [("physics", "laws-of-motion"), ("chemistry", "chemical-kinetics"), ("biology", "human-reproduction")]


def run(per_chapter: int = 1) -> dict:
    llm = get_llm()
    check = qualify.run(llm)
    print(f"{llm.solver_model} answered {check.get('correct')} of {check.get('total')} past questions correctly", flush=True)
    rows, rejected, accepted = [], Counter(), []
    for subject, slug in SAMPLE:
        with session_scope() as db:
            v = db.scalar(select(SyllabusVersion.id).where(SyllabusVersion.is_active))
            ch = next(c for c in db.scalars(select(Chapter).where(Chapter.slug == slug)).unique() if c.subject.code == subject)
        cfg = {"kind": "chapter", "source": "ai", "count": per_chapter, "chapter_ids": [ch.id], "fill_with_pyq": False, "allow_partial": True}
        t = time.perf_counter()
        try:
            out, _ = run_workflow(cfg, v, None, kind="evaluation")
            ids = [q for q, _ in out]
        except GenerationFailed as e:
            ids = []
            print(f"{ch.name}: {e}", flush=True)
        with session_scope() as db:
            log = db.scalars(select(AIGenerationLog).where(AIGenerationLog.kind == "evaluation").order_by(AIGenerationLog.created_at.desc()).limit(1)).first()
            rej = next((x["rejections"] for x in log.trace if "rejections" in x), [])
            rejected.update(r["gate"] for r in rej)
            accepted += [
                {"id": q.public_id, "chapter": ch.name, "stem": q.stem, "options": {o.label: o.text for o in q.options}, "answer": q.correct_answers,
                 "checks": q.quality["checks"], "scorecard": q.quality["scorecard"]}
                for q in db.scalars(select(Question).where(Question.id.in_(ids))).unique()
            ]  # fmt: skip
            rows.append({"chapter": ch.name, "requested": per_chapter, "accepted": len(ids), "rejected_drafts": len(rej),
                         "seconds": round(time.perf_counter() - t), "tokens_in": log.tokens_in, "tokens_out": log.tokens_out,
                         "reasons": [f"{r['gate']}: {r['reason'][:140]}" for r in rej]})  # fmt: skip
        print(rows[-1], flush=True)
    # these drafts were written to be measured, not to be used
    with session_scope() as db:
        for q in db.scalars(select(Question).where(Question.public_id.in_([a["id"] for a in accepted]))).unique():
            q.deleted_at, q.status = utcnow(), "rejected"
    drafts = len(accepted) + sum(rejected.values())
    report = {"model": llm.model, "solver_model": llm.solver_model, "solver_on_past_questions": {k: check.get(k) for k in ("correct", "total")}, "drafts": drafts, "accepted": len(accepted),
              "acceptance_rate": round(len(accepted) / drafts, 3) if drafts else None, "rejected_by_gate": dict(rejected), "runs": rows,
              "accepted_questions": accepted}  # fmt: skip
    out = get_settings().data_dir / "eval"
    out.mkdir(parents=True, exist_ok=True)
    (out / "generation.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    return report
