"""LangGraph workflow that assembles a test.

request -> syllabus -> blueprint -> (previous-year selection) -> retrieve -> generate -> solve -> evaluate
        -> duplicates -> compliance -> [retry failed slots, bounded] -> assemble

A slot is filled only by a question that passed every gate. A test that cannot be filled fails with a
reason; it is never padded with questions that failed.
"""

import logging
import operator
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any, TypedDict

import numpy as np
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.ingestion import classify
from app.ingestion.pipeline import predict_chapter
from app.ingestion.syllabus import EligibilityChecker
from app.ingestion.textnorm import content_hash, jaccard, plain, shingles
from app.models import (
    AIGenerationLog, Chapter, Question, QuestionEligibility, QuestionOption, QuestionSource, SyllabusTopic,
    SyllabusUnit, SyllabusVersion, Topic,
)
from app.rag.embeddings import get_embedder
from app.rag.retriever import retrieve
from app.rag.store import Filters, get_store

from . import prompts as P
from .blueprint import BlueprintError, Slot, build
from .llm import LLM, LLMBadOutput, LLMUnavailable, get_llm
from .pyq_select import pick
from .validators import check_numeric, check_structure

log = logging.getLogger("agent")
MAX_PER_CALL = 3
SIMILAR = 0.965  # cosine above which two questions are treated as the same question


class GenerationFailed(Exception):
    """The test could not be completed. The message is shown to the student."""


class State(TypedDict, total=False):
    config: dict
    user_id: uuid.UUID | None
    version_id: uuid.UUID
    seed: int | None
    slots: list[Slot]
    filled: dict[int, dict]  # slot index -> {"question_id"} or {"draft"}
    open: list[int]  # slots still to be generated
    context: dict[int, dict]
    drafts: dict[int, dict]
    feedback: dict[int, str]
    round: int
    rejections: Annotated[list, operator.add]
    trace: Annotated[list, operator.add]
    questions: list[tuple[uuid.UUID, str]]
    composition: dict


Progress = Callable[[str, int], None]


def _node(name: str, fn):
    """Time every node and record it in the generation log."""

    def run(state: State) -> dict:
        t = time.perf_counter()
        out = fn(state)
        note = out.pop("_note", {})
        out["trace"] = [{"node": name, "round": state.get("round", 0), "ms": round((time.perf_counter() - t) * 1000), **note}]
        return out

    return run


class Workflow:
    def __init__(self, llm: LLM | None = None, progress: Progress = lambda s, p: None, log_id: uuid.UUID | None = None):
        self._llm, self.progress, self.log_id = llm, progress, log_id
        self.max_rounds = get_settings().max_generation_retries + 1

    @property
    def llm(self) -> LLM:
        if self._llm is None:
            self._llm = get_llm()
        return self._llm

    # 1 ------------------------------------------------------------------
    def analyze_request(self, s: State) -> dict:
        c = dict(s["config"])
        c.setdefault("source", "pyq")
        c["ai_share"] = {"pyq": 0.0, "ai": 1.0, "mixed": c.get("ai_share") or 0.5}[c["source"]]
        if c["kind"] != "full" and not c.get("count"):
            raise GenerationFailed("Choose how many questions the test should have")
        if c["ai_share"] and self._llm is None:
            self._llm = get_llm()  # fail before any work if no model is configured
        return {"config": c, "filled": {}, "round": 0, "feedback": {}, "drafts": {}, "_note": {"source": c["source"], "kind": c["kind"]}}

    # 2 ------------------------------------------------------------------
    def validate_syllabus(self, s: State) -> dict:
        with session_scope() as db:
            v = db.get(SyllabusVersion, s["version_id"])
            if v is None:
                raise GenerationFailed("That syllabus version does not exist")
            topics = s["config"].get("topic_ids") or []
            if topics:
                ok = set(db.scalars(select(SyllabusTopic.topic_id).where(
                    SyllabusTopic.version_id == v.id, SyllabusTopic.topic_id.in_(topics), SyllabusTopic.included)))  # fmt: skip
                if bad := set(topics) - ok:
                    names = db.scalars(select(Topic.name).where(Topic.id.in_(bad))).all()
                    raise GenerationFailed(f"Not in this syllabus: {', '.join(names) or 'unknown topic'}")
            return {"_note": {"syllabus": v.code}}

    # 3 ------------------------------------------------------------------
    def build_blueprint(self, s: State) -> dict:
        self.progress("Planning chapter coverage", 5)
        with session_scope() as db:
            try:
                slots = build(db, db.get(SyllabusVersion, s["version_id"]), s["config"], s.get("user_id"), s.get("seed"))
            except BlueprintError as e:
                raise GenerationFailed(str(e)) from e
        share = s["config"]["ai_share"]
        # spread AI slots evenly so a mixed test is mixed in every subject
        ai = [x.index for x in slots if int((x.index + 1) * share) > int(x.index * share)]
        return {"slots": slots, "open": ai, "_note": {"slots": len(slots), "ai_slots": len(ai)}}

    # previous-year selection ---------------------------------------------
    def select_pyqs(self, s: State) -> dict:
        self.progress("Selecting questions", 10)
        want = [x for x in s["slots"] if x.index not in set(s["open"])]
        with session_scope() as db:
            got = pick(db, s["version_id"], s.get("user_id"), want, set(), s.get("seed"), collection=s["config"].get("collection", "all"))
        filled = {i: {"question_id": q} for i, q in got.items()}
        return {"filled": filled, "_note": {"wanted": len(want), "found": len(got)}}

    # 4 ------------------------------------------------------------------
    def rag_retrieve(self, s: State) -> dict:
        ctx = dict(s.get("context") or {})
        by_id = {x.index: x for x in s["slots"]}
        chapters = {by_id[i].chapter_id for i in s["open"]} - set(ctx)
        with session_scope() as db:
            code = db.get(SyllabusVersion, s["version_id"]).code
            for cid in chapters:
                ch = db.get(Chapter, cid)
                topics = [t.name for t in ch.topics]
                f = Filters(kind="question", chapter_ids=[cid], syllabus=code, verified=True, origin="pyq", year_from=2016)
                style = retrieve(db, f"{ch.name}: {'; '.join(topics)}", f, limit=8, rerank=False)
                notes = retrieve(db, f"{ch.name} {'; '.join(topics)}", Filters(kind="passage", chapter_ids=[cid]), limit=4, rerank=False)
                books = [n for n in notes if n.entity.document.kind == "ncert"]
                units = db.scalars(
                    select(SyllabusUnit).where(SyllabusUnit.id.in_(
                        select(SyllabusTopic.unit_id).where(SyllabusTopic.version_id == s["version_id"], SyllabusTopic.chapter_id == cid)
                    )).order_by(SyllabusUnit.number)
                ).all()  # fmt: skip
                ctx[cid] = {
                    "chapter": ch.name, "subject": ch.subject.code, "topics": topics,
                    "official": "\n".join(u.official_text for u in units),
                    "style": [{"id": r.id, "text": self._pyq_text(r.entity)} for r in style if not r.entity.figures],
                    "books": [{"id": r.id, "doc": r.entity.document_id, "page": r.entity.page, "text": r.entity.text} for r in books],
                }  # fmt: skip
        return {"context": ctx, "_note": {"chapters": len(chapters), "ncert_passages": sum(len(c["books"]) for c in ctx.values())}}

    @staticmethod
    def _pyq_text(q: Question) -> str:
        return f"{q.exam} {q.year}: {q.stem}\n" + "\n".join(f"({o.label}) {o.text}" for o in q.options)

    def _parallel(self, fn, items: list) -> list:
        with ThreadPoolExecutor(max(1, get_settings().llm_max_concurrency)) as pool:
            return list(pool.map(fn, items))

    # 5 ------------------------------------------------------------------
    def generate(self, s: State) -> dict:
        done = len(s["slots"]) - len(s["open"])
        self.progress(f"Writing questions (round {s['round'] + 1})", 15 + 70 * done // max(len(s["slots"]), 1))
        by_id = {x.index: x for x in s["slots"]}
        groups: dict[tuple, list[int]] = defaultdict(list)
        for i in s["open"]:
            groups[by_id[i].chapter_id, by_id[i].difficulty, tuple(by_id[i].topic_ids)].append(i)
        jobs = [(k, v[j : j + MAX_PER_CALL]) for k, v in groups.items() for j in range(0, len(v), MAX_PER_CALL)]
        names: dict[int, str] = {}
        if any(k[2] for k, _ in jobs):
            with session_scope() as db:
                names = dict(db.execute(select(Topic.id, Topic.name)).all())

        def one(job):
            (cid, level, tids), idx = job
            c = s["context"][cid]
            allowed = [names[t] for t in tids] or c["topics"]
            offset = (s["round"] * 3 + idx[0]) % max(1, len(c["style"]) - 2)
            notes = [s["feedback"][i] for i in idx if i in s["feedback"]]
            user = (
                f"Write {len(idx)} different {level} question(s).\nSubject: {c['subject']}. Chapter: {c['chapter']}.\n"
                f"Allowed topics: {'; '.join(allowed)}\n\nOfficial syllabus unit:\n{c['official'][:1800]}\n\n"
                + "Previous-year questions for style:\n" + "\n\n".join(x["text"] for x in c["style"][offset : offset + 3])
                + ("\n\nNCERT passages:\n" + "\n\n".join(b["text"] for b in c["books"][:3]) if c["books"] else "")
                + ("\n\nEarlier attempts were rejected. Avoid these problems:\n- " + "\n- ".join(notes) if notes else "")
            )  # fmt: skip
            try:
                out = self.llm.structured(P.GENERATE, user, P.DraftBatch, temperature=0.8).questions
            except LLMBadOutput as e:
                return [(i, None, str(e)) for i in idx]
            return [(i, out[n] if n < len(out) else None, "the model returned too few questions") for n, i in enumerate(idx)]

        drafts, rejected = {}, []
        for batch in self._parallel(one, jobs):
            for i, d, why in batch:
                if d is None:
                    rejected.append(self._reject(s, i, "generate", why))
                    continue
                opts = {k: v.strip() for k, v in d.options.model_dump().items()}
                problems = check_structure(d.stem, opts, d.correct_option)
                if problems:
                    rejected.append(self._reject(s, i, "structure", "; ".join(problems), d.stem))
                    continue
                drafts[i] = {
                    "stem": d.stem.strip(), "options": opts, "answer": d.correct_option, "solution": d.solution.strip(),
                    "topic": d.topic, "arithmetic": d.arithmetic, "checks": {"structure": "ok"},
                }  # fmt: skip
        return {"drafts": drafts, "rejections": rejected, "_note": {"calls": len(jobs), "drafted": len(drafts), "rejected": len(rejected)}}

    @staticmethod
    def _reject(s: State, i: int, gate: str, why: str, stem: str = "") -> dict:
        return {"slot": i, "round": s.get("round", 0), "gate": gate, "reason": why[:400], "stem": stem[:200]}

    # 6 ------------------------------------------------------------------
    def solve(self, s: State) -> dict:
        def one(item, order: str = "ABCD"):
            """`order` lists the original letters in the order they are shown."""
            i, d = item
            q = f"{d['stem']}\n" + "\n".join(f"({k}) {d['options'][o]}" for k, o in zip("ABCD", order, strict=True))
            try:
                r = self.llm.structured(P.SOLVE, q, P.Solved, temperature=0.0, solver=True)
                return i, r.model_copy(update={"answer": dict(zip("ABCD", order, strict=True)).get(r.answer, r.answer)}), ""
            except LLMBadOutput as e:
                return i, None, str(e)

        keep, rejected = {}, []
        for i, r, err in self._parallel(one, list(s["drafts"].items())):
            d = s["drafts"][i]
            why = ""
            if r is None:
                why = f"the independent solver gave no usable answer ({err})"
            elif r.answer != d["answer"]:
                why = f"the independent solver chose {r.answer}, the author chose {d['answer']}"
            elif r.confidence < 60:
                why = f"the independent solver was only {r.confidence}% sure"
            else:
                state, detail = check_numeric(d["arithmetic"], d["options"], d["answer"])
                state2, detail2 = check_numeric(r.arithmetic, d["options"], d["answer"])
                if "failed" in (state, state2):
                    why = detail if state == "failed" else detail2
                d["checks"] |= {"solver": "agreed", "solver_confidence": r.confidence,
                                "arithmetic": "ok" if "ok" in (state, state2) else "skipped"}  # fmt: skip
            if why:
                rejected.append(self._reject(s, i, "answer", why, d["stem"]))
            else:
                keep[i] = d
        # a guess or a favourite letter does not survive having the options moved
        for i, r, _ in self._parallel(lambda x: one(x, "CDAB"), list(keep.items())):
            if r is None or r.answer != keep[i]["answer"]:
                said = r.answer if r else "nothing usable"
                rejected.append(self._reject(s, i, "answer", f"with the options in another order the solver chose {said}, not {keep[i]['answer']}", keep.pop(i)["stem"]))
        return {"drafts": keep, "rejections": rejected, "_note": {"agreed": len(keep), "rejected": len(rejected)}}

    # 7 ------------------------------------------------------------------
    def evaluate(self, s: State) -> dict:
        by_id = {x.index: x for x in s["slots"]}

        def one(item):
            i, d = item
            c = s["context"][by_id[i].chapter_id]
            user = (
                f"Chapter: {c['chapter']} ({c['subject']}). Intended difficulty: {by_id[i].difficulty}.\n"
                f"Official syllabus unit:\n{c['official'][:1500]}\n\nQuestion:\n{d['stem']}\n"
                + "\n".join(f"({k}) {v}" for k, v in d["options"].items())
                + f"\n\nIntended answer: {d['answer']}\nSolution: {d['solution'][:1500]}"
            )
            try:
                return i, self.llm.structured(P.JUDGE, user, P.Scorecard, temperature=0.0, solver=True), ""
            except LLMBadOutput as e:
                return i, None, str(e)

        keep, rejected = {}, []
        for i, card, err in self._parallel(one, list(s["drafts"].items())):
            d = s["drafts"][i]
            if card is None:
                rejected.append(self._reject(s, i, "quality", f"no scorecard ({err})", d["stem"]))
                continue
            scores = card.model_dump(exclude={"problems"})
            low = [k for k, v in scores.items() if v < (4 if k in P.CRITICAL else 3)]
            if low:
                why = "; ".join(card.problems[:3]) or f"low score for {', '.join(low)}"
                rejected.append(self._reject(s, i, "quality", why, d["stem"]))
                continue
            d["scorecard"] = scores | {"overall": round(sum(scores.values()) / len(scores), 2), "notes": card.problems[:5]}
            keep[i] = d
        return {"drafts": keep, "rejections": rejected, "_note": {"passed": len(keep), "rejected": len(rejected)}}

    # 8 ------------------------------------------------------------------
    def detect_duplicates(self, s: State) -> dict:
        drafts = s["drafts"]
        if not drafts:
            return {"_note": {"checked": 0}}
        ids = list(drafts)
        by_id = {x.index: x for x in s["slots"]}
        # same text layout as the index, so cosine scores are comparable
        texts = [
            f"{by_id[i].chapter}. {plain(drafts[i]['stem'])} Options: " + " ; ".join(plain(o) for o in drafts[i]["options"].values())
            for i in ids
        ]
        vecs = get_embedder().documents(texts)
        grams = {i: shingles(drafts[i]["stem"], drafts[i]["options"]) for i in ids}
        earlier = [(f["draft"]["vector"], f["draft"]["grams"]) for f in s["filled"].values() if "draft" in f]
        keep, rejected = {}, []
        with session_scope() as db:
            # questions still waiting for review are not in the search index, so compare with them directly
            waiting = [
                (q.chapter_id, q.public_id, shingles(q.stem, {o.label: o.text for o in q.options}))
                for q in db.scalars(select(Question).where(
                    Question.origin == "ai", Question.status == "pending", Question.deleted_at.is_(None),
                    Question.chapter_id.in_({by_id[i].chapter_id for i in ids}))).unique()
            ]  # fmt: skip
            for i, v in zip(ids, vecs, strict=True):
                hits = get_store(db).dense(v, Filters(kind="question"), 3)
                near = {q.id: q for q in db.scalars(select(Question).where(Question.id.in_([h.id for h in hits]))).unique()}
                top = hits[0].score if hits else 0.0
                why = ""
                for h in hits:
                    q = near.get(h.id)
                    if q is None:
                        continue
                    overlap = jaccard(grams[i], shingles(q.stem, {o.label: o.text for o in q.options}))
                    if h.score >= SIMILAR or overlap >= 0.6:
                        why = f"too close to {q.public_id} (similarity {h.score:.2f}, overlap {overlap:.2f})"
                        break
                if not why:
                    same = (p for c, p, g in waiting if c == by_id[i].chapter_id and jaccard(grams[i], g) >= 0.6)
                    if p := next(same, None):
                        why = f"too close to {p}, which is waiting for review"
                if not why:
                    for ov, og in earlier:
                        if float(np.dot(v, ov)) >= SIMILAR or jaccard(grams[i], og) >= 0.6:
                            why = "repeats another question in this test"
                            break
                if why:
                    rejected.append(self._reject(s, i, "duplicate", why, drafts[i]["stem"]))
                    continue
                d = drafts[i] | {"vector": v, "grams": grams[i]}
                d["checks"] = d["checks"] | {"nearest_similarity": round(top, 3)}
                earlier.append((v, grams[i]))
                keep[i] = d
        return {"drafts": keep, "rejections": rejected, "_note": {"unique": len(keep), "rejected": len(rejected)}}

    # 9 ------------------------------------------------------------------
    def check_compliance(self, s: State) -> dict:
        by_id = {x.index: x for x in s["slots"]}
        filled, rejected = dict(s["filled"]), []
        with session_scope() as db:
            checker = EligibilityChecker(db, db.get(SyllabusVersion, s["version_id"]))
            subject_of = {c.id: c.subject.code for c in db.scalars(select(Chapter)).unique()}
            for i, d in s["drafts"].items():
                slot = by_id[i]
                ok, why = checker.check(slot.chapter_id, None, d["stem"], [*d["options"].values(), d["solution"]])
                if ok:
                    cid, conf = predict_chapter(db, f"{plain(d['stem'])} {' ; '.join(plain(o) for o in d['options'].values())}", None)
                    if cid and conf > 0.85 and subject_of[cid] != slot.subject:
                        ok, why = False, f"reads like a {subject_of[cid]} question, not {slot.subject}"
                if ok:
                    d["checks"] = d["checks"] | {"syllabus": "ok"}
                    filled[i] = {"draft": d}
                else:
                    rejected.append(self._reject(s, i, "syllabus", why, d["stem"]))
        still = [i for i in s["open"] if i not in filled]
        feedback = {r["slot"]: r["reason"] for r in (s.get("rejections") or []) + rejected}
        return {"filled": filled, "open": still, "drafts": {}, "feedback": feedback, "rejections": rejected,
                "round": s["round"] + 1, "_note": {"accepted": len(s["open"]) - len(still), "still_open": len(still)}}  # fmt: skip

    def after_pyqs(self, s: State) -> str:
        return "rag_retriever" if s["open"] else "assembler"

    def after_compliance(self, s: State) -> str:
        return "rag_retriever" if s["open"] and s["round"] < self.max_rounds else "assembler"

    # 10 -----------------------------------------------------------------
    def assemble(self, s: State) -> dict:
        self.progress("Assembling the test", 92)
        slots, filled = s["slots"], dict(s["filled"])
        missing = [x for x in slots if x.index not in filled]
        short_ai = [x for x in missing if x.index in set(s["open"])]
        topped_up = 0
        if missing and s["config"].get("fill_with_pyq", True):
            with session_scope() as db:
                used = {f["question_id"] for f in filled.values() if "question_id" in f}
                got = pick(db, s["version_id"], s.get("user_id"), missing, used, s.get("seed"),
                           include_approved_ai=s["config"]["source"] != "pyq", collection=s["config"].get("collection", "all"))  # fmt: skip
            filled |= {i: {"question_id": q} for i, q in got.items()}
            topped_up = sum(x.index in got for x in short_ai)
            missing = [x for x in slots if x.index not in filled]
        if missing and s["config"].get("allow_partial") and len(missing) < len(slots):
            gone = {x.index for x in missing}
            slots, missing = [x for x in slots if x.index not in gone], []
        if missing:
            by = Counter(x.chapter for x in missing)
            detail = ", ".join(f"{c} ({n})" for c, n in by.most_common(4))
            if short_ai:
                reasons = Counter(r["gate"] for r in s.get("rejections") or [])
                gates = ", ".join(f"{k}: {v}" for k, v in reasons.most_common())
                raise GenerationFailed(
                    f"{len(missing)} of {len(slots)} questions did not pass the checks after {s['round']} rounds "
                    f"({detail}). Rejected at: {gates}. No unchecked questions were used."
                )
            raise GenerationFailed(
                f"The verified bank has {len(slots) - len(missing)} suitable questions, but this test needs {len(slots)}. "
                f"Short in: {detail}. Ask for fewer questions or add chapters."
            )
        ordered = []
        with session_scope() as db:
            for x in slots:
                f = filled[x.index]
                qid = f.get("question_id") or self._save(db, s, x, f["draft"])
                ordered.append((qid, x.subject))
            got = db.execute(select(Question.origin, Question.question_type, Question.difficulty).where(Question.id.in_([q for q, _ in ordered]))).all()
            kinds = Counter(r.origin for r in got)
        ai = kinds["ai"]
        comp = {
            "pyq": kinds["pyq"], "bank": kinds["bank"], "ai": ai, "ai_requested": round(len(slots) * s["config"]["ai_share"]),
            "ai_shortfall_filled_with_pyq": topped_up, "by_subject": dict(Counter(x.subject for x in slots)),
            "by_difficulty": dict(Counter(r.difficulty for r in got)), "by_type": dict(Counter(r.question_type for r in got)), "rounds": s["round"],
            "rejected_drafts": len(s.get("rejections") or []),
        }  # fmt: skip
        return {"questions": ordered, "composition": comp, "_note": {"pyq": comp["pyq"], "bank": comp["bank"], "ai": ai}}

    def _save(self, db, s: State, slot: Slot, d: dict) -> uuid.UUID:
        ch = db.get(Chapter, slot.chapter_id)
        topic = next((t for t in ch.topics if t.name.lower() == d["topic"].strip().lower()), None)
        qtype = classify.question_type(d["stem"], d["options"], False)
        qid = uuid.uuid4()
        q = Question(
            id=qid, public_id=f"AI_{ch.subject.code[:3].upper()}_{qid.hex[:10].upper()}", origin="ai",
            status="pending",  # usable in this test; joins the shared bank only after a human approves it
            exam="NEET", subject_id=ch.subject_id, chapter_id=ch.id, topic_id=topic.id if topic else None,
            difficulty=slot.difficulty, difficulty_source="requested", question_type=qtype, stem=d["stem"],
            correct_answers=[d["answer"]], answer_source="ai_cross_checked", solution=d["solution"],
            solution_source=self.llm.model, content_hash=content_hash(d["stem"], d["options"]), verified=False,
            quality={"checks": d["checks"], "scorecard": d["scorecard"], "human_review": "pending"}, generation_log_id=self.log_id,
        )  # fmt: skip
        q.options = [QuestionOption(label=k, text=v) for k, v in d["options"].items()]
        ctx = s["context"][slot.chapter_id]
        q.sources = [QuestionSource(relation="style_reference", related_question_id=x["id"]) for x in ctx["style"][:3]]
        q.sources += [QuestionSource(relation="grounding", chunk_id=b["id"], document_id=b["doc"], page=b["page"]) for b in ctx["books"][:3]]
        db.add(q)
        db.flush()
        db.add(QuestionEligibility(question_id=q.id, version_id=s["version_id"], eligible=True))
        return q.id

    def compile(self):
        g = StateGraph(State)
        nodes = {
            "request_analyzer": self.analyze_request, "syllabus_validator": self.validate_syllabus,
            "blueprint_generator": self.build_blueprint, "pyq_selector": self.select_pyqs,
            "rag_retriever": self.rag_retrieve, "question_generator": self.generate, "answer_solver": self.solve,
            "quality_evaluator": self.evaluate, "duplicate_detector": self.detect_duplicates,
            "compliance_checker": self.check_compliance, "assembler": self.assemble,
        }  # fmt: skip
        for n, f in nodes.items():
            g.add_node(n, _node(n, f))
        chain = ["request_analyzer", "syllabus_validator", "blueprint_generator", "pyq_selector"]
        g.add_edge(START, chain[0])
        for a, b in zip(chain, chain[1:], strict=False):
            g.add_edge(a, b)
        g.add_conditional_edges("pyq_selector", self.after_pyqs, ["rag_retriever", "assembler"])
        loop = ["rag_retriever", "question_generator", "answer_solver", "quality_evaluator", "duplicate_detector", "compliance_checker"]
        for a, b in zip(loop, loop[1:], strict=False):
            g.add_edge(a, b)
        g.add_conditional_edges("compliance_checker", self.after_compliance, ["rag_retriever", "assembler"])
        g.add_edge("assembler", END)
        return g.compile()


def run_workflow(
    config: dict, version_id: uuid.UUID, user_id: uuid.UUID | None, *, llm: LLM | None = None, progress: Progress = lambda s, p: None,
    seed: int | None = None, kind: str = "mock_test", mock_test_id: uuid.UUID | None = None,
) -> tuple[list[tuple[uuid.UUID, str]], dict]:
    """Run the graph and record it. Returns ordered (question id, section) pairs and the composition."""
    started = time.perf_counter()
    with session_scope() as db:
        entry = AIGenerationLog(kind=kind, user_id=user_id, mock_test_id=mock_test_id, status="running", request=config)
        db.add(entry)
        db.flush()
        log_id = entry.id
    wf = Workflow(llm, progress, log_id)
    last: dict[str, Any] = {}
    error: str | None = None
    try:
        start: State = {"config": config, "version_id": version_id, "user_id": user_id, "seed": seed}
        for last in wf.compile().stream(start, {"recursion_limit": 12 + 7 * wf.max_rounds}, stream_mode="values"):
            pass
        return last["questions"], last["composition"]
    except GenerationFailed as e:
        error = str(e)
        raise
    except LLMUnavailable as e:
        error = str(e)
        raise GenerationFailed(str(e)) from e
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
        log.exception("workflow failed")
        raise
    finally:
        with session_scope() as db:
            entry = db.get(AIGenerationLog, log_id)
            entry.status = "failed" if error else "succeeded"
            entry.error = error
            entry.trace = (last.get("trace") or []) + [{"rejections": last.get("rejections") or []}]
            entry.duration_ms = round((time.perf_counter() - started) * 1000)
            if wf._llm is not None:
                entry.model, u = wf._llm.model, wf._llm.usage
                entry.tokens_in, entry.tokens_out = u.tokens_in, u.tokens_out
