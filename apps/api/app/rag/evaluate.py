"""Measures retrieval and automatic labelling against labels we already have.

Relevance labels: the publisher filed every previous-year question under a chapter, so for a held-out question the
relevant results are other questions of the same chapter. That is a proxy for usefulness, not a human judgement.
"""

import json
import random
import time
from collections import Counter

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.ingestion.pipeline import predict_chapter
from app.ingestion.textnorm import plain
from app.models import Chapter, Question, SyllabusVersion

from .index import question_text
from .retriever import retrieve
from .store import Filters

MODES = {"keyword": ("keyword", False), "dense": ("dense", False), "hybrid": ("hybrid", False), "hybrid + rerank": ("hybrid", True)}


def run(n: int = 150, n_rerank: int = 60, seed: int = 7) -> dict:
    rng = random.Random(seed)
    with session_scope() as db:
        version = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
        pool = db.scalars(select(Question).where(Question.origin == "pyq", Question.verified, Question.duplicate_of.is_(None),
                                                 Question.status == "approved").order_by(Question.public_id)).unique().all()  # fmt: skip
        sample = rng.sample(pool, min(n, len(pool)))
        modes = {}
        for name, (mode, rerank) in MODES.items():
            part = sample[:n_rerank] if rerank else sample
            p5, rr, hit1, took, leaks = 0.0, 0.0, 0, 0.0, 0
            for q in part:
                f = Filters(kind="question", subject=q.chapter.subject.code, syllabus=version.code, exclude_ids=[q.id])
                t = time.perf_counter()
                got = retrieve(db, plain(q.stem), f, limit=5, mode=mode, rerank=rerank)
                took += time.perf_counter() - t
                same = [r.entity.chapter_id == q.chapter_id for r in got]
                p5 += sum(same) / 5
                rr += next((1 / (i + 1) for i, s in enumerate(same) if s), 0)
                hit1 += bool(same and same[0])
                leaks += sum(r.id == q.id or r.entity.chapter.subject.code != q.chapter.subject.code for r in got)
            k = len(part)
            modes[name] = {"queries": k, "precision_at_5": round(p5 / k, 3), "mrr": round(rr / k, 3), "top_1": round(hit1 / k, 3),
                           "ms_per_query": round(1000 * took / k), "filter_violations": leaks}  # fmt: skip
        right = top_conf = top_right = subject_right = 0
        misses: Counter = Counter()
        subject = {c.id: c.subject.code for c in db.scalars(select(Chapter)).unique()}
        names = {c.id: c.name for c in db.scalars(select(Chapter)).unique()}
        for q in sample:  # leave-one-out: the question itself is hidden from the vote
            cid, conf = predict_chapter(db, question_text(q).split(".", 2)[-1], None, exclude=[q.id])
            right += cid == q.chapter_id
            subject_right += subject.get(cid) == q.chapter.subject.code
            if conf >= 0.6:
                top_conf += 1
                top_right += cid == q.chapter_id
            if cid != q.chapter_id:
                misses[f"{names[q.chapter_id]} -> {names.get(cid)}"] += 1
        report = {
            "syllabus": version.code, "seed": seed, "embedding_model": get_settings().embedding_model, "reranker": get_settings().reranker_model,
            "retrieval": modes,
            "chapter_prediction": {
                "questions": len(sample), "chapter_accuracy": round(right / len(sample), 3), "subject_accuracy": round(subject_right / len(sample), 3),
                "confident_share": round(top_conf / len(sample), 3), "accuracy_when_confident": round(top_right / max(top_conf, 1), 3),
                "common_confusions": misses.most_common(6),
            },
        }  # fmt: skip
    out = get_settings().data_dir / "eval"
    out.mkdir(parents=True, exist_ok=True)
    (out / "rag.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report
