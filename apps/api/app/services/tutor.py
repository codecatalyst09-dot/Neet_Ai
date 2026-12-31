"""RAG study assistant and answer explanations. Works without a model by returning the sources themselves."""

import re
import uuid
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import prompts as P
from app.agents import qualify
from app.agents.llm import LLMBadOutput, LLMUnavailable, get_llm, is_configured
from app.analytics import engine
from app.core.config import get_settings
from app.ingestion.textnorm import plain
from app.models import AIGenerationLog, Chapter, ChatMessage, KnowledgeChunk, Question, SyllabusVersion
from app.rag.retriever import Retrieved, build_context, chunk_citation, retrieve
from app.rag.store import Filters

from .exam import ExamError, create_test, in_open_attempt

_MAKE = re.compile(r"\b(create|make|generate|build|give|prepare|set)\b.{0,60}\b(test|mock|quiz|paper|questions?|mcqs?)\b", re.I | re.S)
_WEAK = re.compile(r"\bweak(est|er)?\b|\bstruggl", re.I)
_IMPROVE = re.compile(r"\b(improve|increase|raise|boost)\b.*\b(score|marks|accuracy|rank)\b|\bmy (weak|performance|progress)", re.I | re.S)
_STOP = {"and", "of", "in", "the", "to", "its", "their", "basic", "some", "elements", "properties", "principles", "general"}


def active_version(db: Session) -> SyllabusVersion:
    v = db.scalar(select(SyllabusVersion).where(SyllabusVersion.is_active))
    if v is None:
        raise ExamError("No syllabus is loaded. Run the seed command first.", 503)
    return v


# what students call a chapter -> its slug
_ALIASES = {
    "kinematics": "motion-in-one-dimension", "projectile": "motion-in-two-dimensions", "newton's law": "laws-of-motion", "friction": "laws-of-motion",
    "shm": "oscillations", "simple harmonic": "oscillations", "sound": "waves-and-sound", "coulomb": "electrostatics", "emi": "electromagnetic-induction",
    "photoelectric": "dual-nature-of-matter", "radioactivity": "nuclear-physics", "logic gate": "semiconductors", "mole concept": "some-basic-concepts-of-chemistry",
    "goc": "general-organic-chemistry", "periodic table": "classification-of-elements-and-periodicity-in", "alcohols": "alcohols-phenols-and-ethers",
    "genetics": "principles-of-inheritance-and-variation", "dna replication": "molecular-basis-of-inheritance", "photosynthesis": "photosynthesis-in-higher-plants",
    "plant respiration": "respiration-in-plants", "mitosis": "cell-cycle-and-cell-division", "meiosis": "cell-cycle-and-cell-division",
    "hormones": "chemical-coordination-and-integration", "nervous system": "neural-control-and-coordination", "excretion": "excretory-products-and-their-elimination",
    "breathing": "breathing-and-exchange-of-gases", "biodiversity": "biodiversity-and-its-conservation",}  # fmt: skip


def find_chapter(db: Session, text: str) -> Chapter | None:
    """The chapter a message names, if it clearly names one. The longest matching name wins."""
    low = text.lower()
    words = set(re.findall(r"[a-z]+", low))
    named: list[tuple[int, Chapter]] = []
    best, score = None, 0.0
    chapters = db.scalars(select(Chapter).order_by(Chapter.position)).unique().all()
    slugs = {c.slug: c for c in reversed(chapters)}
    for c in chapters:
        name = re.sub(r"\(.*?\)", "", c.name.lower()).strip()
        named += [(len(n), c) for n in (name, c.slug.replace("-", " ")) if re.search(rf"\b{re.escape(n)}\b", low)]
        key = [w for w in re.findall(r"[a-z]+", name) if w not in _STOP and len(w) > 2]
        if block := re.match(r"([a-z])-(?: and ([a-z])-)?block", name):  # "a block on a wedge" is not p-block chemistry
            if re.search(rf"\b[{''.join(filter(None, block.groups()))}][- ]block\b", low):
                named.append((7, c))
            continue
        hit = sum(any(w == k or (len(k) > 5 and SequenceMatcher(None, w, k).ratio() > 0.86) for w in words) for k in key)
        s = hit / len(key) if key else 0
        if s > score:
            best, score = c, s
    if named:
        return max(named, key=lambda x: x[0])[1]
    if score >= 0.99:
        return best
    return next((slugs[slug] for a, slug in _ALIASES.items() if slug in slugs and re.search(rf"\b{re.escape(a)}", low)), None)


def _subject(text: str) -> str | None:
    m = re.search(r"\b(physics|chemistry|biology|botany|zoology)\b", text, re.I)
    return None if not m else {"botany": "biology", "zoology": "biology"}.get(m.group(1).lower(), m.group(1).lower())


def _test_from_message(db: Session, user_id: uuid.UUID, text: str) -> tuple[str, list[dict]]:
    n = re.search(r"\b(\d{1,3})\b", text)
    count = min(max(int(n.group(1)), 1), 180) if n else 20
    source = "ai" if re.search(r"\b(new|original|ai[- ]generated|ai)\b", text, re.I) and get_settings().ai_scope == "full" and is_configured() else "pyq"
    chapter, subject = find_chapter(db, text), _subject(text)
    if _WEAK.search(text):
        weak = [r for r in engine.chapter_rows(db, user_id) if r["enough_data"] and (subject is None or r["subject"] == subject)][:5]
        if not weak:
            return "I need at least one finished test with a few answers per chapter before I can find your weak chapters. A full mock is the quickest way.", [
                {"type": "configure", "label": "Set up a full mock", "href": "/tests/new?kind=full"}]  # fmt: skip
        cfg = {"kind": "custom", "source": source, "count": count, "chapter_ids": [r["chapter_id"] for r in weak]}
        title, what = "Weak chapters practice", ", ".join(f"{r['chapter']} ({r['accuracy']:.0f}%)" for r in weak)
    elif chapter:
        cfg = {"kind": "chapter", "source": source, "count": count, "chapter_ids": [chapter.id]}
        title = what = chapter.name
    elif subject:
        cfg = {"kind": "subject", "source": source, "count": count, "subjects": [subject]}
        title = what = subject.title()
    elif re.search(r"\bfull\b", text, re.I):
        cfg, title, what = {"kind": "full", "source": "pyq"}, "Full NEET mock", "the full 180-question pattern"
    else:
        return "Which chapter or subject should the questions come from? For example: “10 questions on Electrostatics”.", []
    t = create_test(db, user_id, active_version(db), cfg, f"{title} ({cfg.get('count', 180)} questions)")
    if t.status == "failed":
        return f"I could not build that test. {t.error}", []
    kind = "new AI-written questions, each checked before use" if source == "ai" else "verified questions from past papers and the question bank"
    return f"Your test covers {what}, using {kind}.", [{"type": "open_test", "label": f"Open “{t.title}”", "href": f"/tests/{t.id}", "test_id": str(t.id)}]


def _performance_note(db: Session, user_id: uuid.UUID, subject: str | None) -> tuple[str, list[dict]]:
    d = engine.dashboard(db, user_id)
    if not d["tests_attempted"]:
        return "", [{"type": "configure", "label": "Take a full mock", "href": "/tests/new?kind=full"}]
    rows = [r for r in d["chapters"] if r["enough_data"] and (subject is None or r["subject"] == subject)]
    lines = [f"- {r['chapter']}: {r['correct']}/{r['attempted']} correct, {r['avg_seconds']:.0f} s per question" for r in rows[:6]]
    subj = [f"{s['subject']}: {s['accuracy']}% accuracy" for s in d["subjects"] if s["accuracy"] is not None and (subject is None or s["subject"] == subject)]
    text = f"Tests taken: {d['tests_attempted']}. {'; '.join(subj)}.\nWeakest chapters first:\n" + ("\n".join(lines) or "(not enough answers per chapter yet)")
    acts = [{"type": "practice", "label": f"Practise {r['chapter']}", "href": f"/tests/new?kind=chapter&chapter={r['chapter_id']}"} for r in rows[:3]]
    return text, acts


def _tidy_citations(text: str, cites: list[dict]) -> tuple[str, list[dict]]:
    """Drop invented reference numbers and mark which sources were really used."""
    valid = {c["n"] for c in cites}
    used: set[int] = set()

    def fix(m: re.Match) -> str:
        ns = [int(x) for x in re.findall(r"\d+", m.group(0)) if int(x) in valid]
        used.update(ns)
        return "".join(f"[{n}]" for n in ns)

    text = re.sub(r"\[\d+(?:\s*,\s*\d+)*\]", fix, text)
    return text, [c | {"used": c["n"] in used} for c in cites]


def chat(db: Session, user_id: uuid.UUID, message: str, thread_id: uuid.UUID | None, question_id: uuid.UUID | None) -> dict:
    thread_id = thread_id or uuid.uuid4()
    solutions_only = get_settings().ai_scope != "full"
    question_id = question_id or db.scalar(  # follow-up messages stay on the question the conversation is about
        select(ChatMessage.question_id).where(ChatMessage.user_id == user_id, ChatMessage.thread_id == thread_id, ChatMessage.question_id.is_not(None))
        .order_by(ChatMessage.created_at.desc()).limit(1)
    )  # fmt: skip
    if question_id and db.get(Question, question_id) is None:
        raise ExamError("Question not found", 404)
    if solutions_only and not question_id:
        raise ExamError("AI only explains solutions here. Open a question in your results and ask about it there.", 409)
    if question_id and in_open_attempt(db, user_id, question_id):
        raise ExamError("Finish the test first. Explanations open after you submit.", 403)
    history = db.scalars(
        select(ChatMessage).where(ChatMessage.user_id == user_id, ChatMessage.thread_id == thread_id).order_by(ChatMessage.created_at.desc()).limit(8)
    ).all()[::-1]
    db.add(ChatMessage(user_id=user_id, thread_id=thread_id, question_id=question_id, role="user", content=message))
    db.commit()
    cites: list[dict] = []
    actions: list[dict] = []
    grounded = True
    if _MAKE.search(message) and not question_id:
        reply, actions = _test_from_message(db, user_id, message)
    else:
        version, subject = active_version(db), _subject(message)
        q = db.get(Question, question_id) if question_id else None
        ch = q.chapter if q else find_chapter(db, message)
        query = f"{plain(q.stem)} {message}" if q else message
        if len(message.split()) < 6 and history and not q:  # "why?" needs the previous turn to mean anything
            query = f"{next((h.content for h in reversed(history) if h.role == 'user'), '')} {message}"
        f = Filters(syllabus=version.code, chapter_ids=[ch.id] if ch else [], subject=None if ch else subject)
        pq = Filters(**{**f.__dict__, "kind": "question", "exclude_ids": [q.id] if q else []})
        passages = Filters(**{**f.__dict__, "kind": "passage"})
        items = _reading(db, q) if q else []
        items += _formulas(db, query, f, question_id)
        passages.exclude_ids, passages.not_doc_kind = [i.id for i in items], "formula_sheet"
        items += retrieve(db, query, passages, limit=max(3 - len(items), 1), about=question_id) + retrieve(db, query, pq, limit=4, about=question_id)
        items = [i for i in items if i.kind == "passage" or not in_open_attempt(db, user_id, i.id)]
        context, cites = build_context(items)
        extra = ""
        if q:
            opts = "\n".join(f"({o.label}) {o.text}" for o in q.options)
            extra = f"\n\nThe student is asking about this question:\n{q.stem}\n{opts}\nAnswer in the key: {', '.join(q.correct_answers)}"
            if solutions_only:
                extra += "\nOnly explain this question, its solution and the ideas behind it. Do not write new practice questions. If asked for anything else, say so in one sentence."
        if _IMPROVE.search(message) and not q:
            note, actions = _performance_note(db, user_id, subject)
            extra += f"\n\nThe student's real results:\n{note or 'No tests taken yet.'}"
        try:
            llm = get_llm()
            msgs = [{"role": h.role, "content": h.content[:1500]} for h in history]
            msgs.append({"role": "user", "content": f"Sources:\n{context or '(none found)'}{extra}\n\nStudent: {message}"})
            db.commit()  # the model can take a minute: do not keep a database connection waiting for it
            reply = llm.text(P.TUTOR, msgs)
            reply, cites = _tidy_citations(reply, cites)
            db.add(AIGenerationLog(kind="chat", user_id=user_id, model=llm.model, status="succeeded", tokens_in=llm.usage.tokens_in,
                                   tokens_out=llm.usage.tokens_out, request={"thread_id": str(thread_id), "sources": [c["ref"] for c in cites]}))  # fmt: skip
        except (LLMUnavailable, LLMBadOutput) as e:
            grounded = False
            note = extra.split("real results:\n")[-1] if "real results" in extra else ""
            reply = (f"Your results so far:\n{note}\n\n" if note else "") + (
                "I can't write an explanation right now, but these are the closest matches in your question bank and syllabus."
                if cites else "I can't write an explanation right now, and nothing in the question bank matches that closely."
            ) + f"\n\n({e})"
            cites = [c | {"used": True} for c in cites]
    row = ChatMessage(user_id=user_id, thread_id=thread_id, question_id=question_id, role="assistant", content=reply, citations=cites, actions=actions)
    db.add(row)
    db.commit()
    return {"thread_id": thread_id, "id": row.id, "reply": reply, "citations": cites, "actions": actions, "model_available": grounded}


def _reading(db: Session, q: Question) -> list[Retrieved]:
    """The passage of the book that the question refers to."""
    chunk_id = (q.reference or {}).get("chunk_id")
    c = db.get(KnowledgeChunk, uuid.UUID(chunk_id)) if chunk_id else None
    return [Retrieved(c.id, "passage", 1.0, f"{c.heading}. {c.text}", chunk_citation(c), c)] if c else []


def _formulas(db: Session, query: str, f: Filters, about: uuid.UUID | None) -> list[Retrieved]:
    """The best passage of the chapter's formula sheet."""
    if not f.chapter_ids:
        return []
    return retrieve(db, query, Filters(**{**f.__dict__, "kind": "passage", "doc_kind": "formula_sheet"}), limit=1, about=about)


def _with_sources(text: str, cites: list[dict]) -> str:
    """A saved explanation outlives the numbering of its sources, so name them at the end. Only books, formula sheets and the syllabus count."""
    text, cites = _tidy_citations(text, cites)
    names = list(dict.fromkeys(c["label"] for c in cites if c["used"] and c["kind"] != "question"))
    text = re.sub(r" +(?=[.,;](?:\s|$))", "", re.sub(r" ?\[\d+\]", "", text))
    return text + (f"\n\n**Read more.** {'; '.join(names)}" if names else "")


class Faulty(ExamError):
    """The explanation reaches the right answer but says something false on the way."""


def _wording(q: Question) -> tuple:
    return q.stem, list(q.correct_answers), [o.text for o in q.options]


_CODE_WORDS = {"statement", "statements", "both", "only", "correct", "incorrect", "true", "false", "neither", "none", "these", "million", "billion", "assertion", "reason"}


def _says_something(options: list[str]) -> bool:
    """False when the options are only numbers, formulas or codes such as "A-III, B-I" and "B and C only". The working already settles
    those, and models often misquote them when they go through them one by one, so that part is then left out."""
    plain_words = (re.findall(r"[A-Za-z]{4,}", re.sub(r"\$[^$]*\$", " ", o)) for o in options)
    return any(w.lower() not in _CODE_WORDS for ws in plain_words for w in ws)


def _layout(e: P.Explanation, options: list[str]) -> str:
    text = f"**Concept.** {e.concept}\n\n**Working.** {e.steps}"
    return text + (f"\n\n**Other options.** {e.why_others_are_wrong}" if _says_something(options) else "")


def _write(llm, user: str, options: list[str], check: bool) -> tuple[P.Explanation, list[P.Problem]]:
    """An explanation and what is still wrong with it. Reaching the right answer does not prove the working, so an explanation that
    will be saved for everyone is read again claim by claim. It gets one chance to be corrected."""
    e = llm.structured(P.EXPLAIN, user, P.Explanation, temperature=0.1)
    for last in (False, True):
        if not check or not e.agrees_with_key:
            return e, []
        problems = llm.structured(P.CHECK, f"{user}\n\nExplanation to check:\n{_layout(e, options)}", P.Check, temperature=0.0).found()
        if not problems or last:
            return e, problems
        found = "\n".join(f"- {p.quote}: {p.why}" for p in problems)
        e = llm.structured(
            P.EXPLAIN, f"{user}\n\nYour first version:\n{_layout(e, options)}\n\nA checker objected to this. Write it again. Correct what is really wrong:\n{found}",
            P.Explanation, temperature=0.1,
        )  # fmt: skip
    raise AssertionError


def explain(db: Session, user_id: uuid.UUID | None, q: Question) -> dict:
    """Explanation for one question. Saved for everyone only when it agrees with the key, the model passed its accuracy check
    and a second reading found no mistake in it.
    Without a user it is being written in advance."""
    if user_id and in_open_attempt(db, user_id, q.id):
        raise ExamError("Finish the test first. Explanations open after you submit.", 403)
    version = active_version(db)
    items = _reading(db, q)
    items += _formulas(db, plain(q.stem), Filters(chapter_ids=[q.chapter_id], syllabus=version.code), q.id)
    passages = Filters(kind="passage", not_doc_kind="formula_sheet", chapter_ids=[q.chapter_id], syllabus=version.code, exclude_ids=[i.id for i in items])
    items += retrieve(db, plain(q.stem), passages, limit=max(3 - len(items), 1), about=q.id)
    items += retrieve(db, plain(q.stem), Filters(kind="question", chapter_ids=[q.chapter_id], syllabus=version.code, exclude_ids=[q.id]), limit=3, about=q.id)
    items = [i for i in items if i.kind == "passage" or not user_id or not in_open_attempt(db, user_id, i.id)]
    context, cites = build_context(items, 5000)
    base = {"question_id": str(q.id), "correct_answers": q.correct_answers, "citations": cites}
    if q.solution:
        return base | {"explanation": q.solution, "source": q.solution_source, "agrees_with_key": True, "cached": True}
    if q.figures or q.show_original:
        raise ExamError("This question depends on a picture that the text model cannot see. Check your textbook or ask a teacher.", 422)
    llm = get_llm()
    user = (
        f"Question:\n{q.stem}\n" + "\n".join(f"({o.label}) {o.text}" for o in q.options)
        + f"\n\nAnswer key: {', '.join(q.correct_answers)}\n\nReference material:\n{context}"
    )
    db.commit()  # the model can take a minute: do not keep a database connection waiting for it
    asked, trusted = _wording(q), qualify.is_trusted()
    e, problems = _write(llm, user, asked[2], trusted)
    agrees = e.agrees_with_key and e.my_answer in asked[1]
    text = _with_sources(_layout(e, asked[2]), cites)
    db.add(AIGenerationLog(kind="explain", user_id=user_id, model=llm.model, status="disagreed" if not agrees else "failed" if problems else "succeeded",
                           request={"question": q.public_id, "key": q.correct_answers, "model_answer": e.my_answer},
                           error="; ".join(f"{p.quote} -> {p.why}" for p in problems)[:2000] or None,
                           tokens_in=llm.usage.tokens_in, tokens_out=llm.usage.tokens_out))  # fmt: skip
    if agrees and trusted and not problems:
        db.refresh(q)  # someone may have corrected the question while the model was writing
        for o in q.options:
            db.refresh(o)
        if _wording(q) == asked and not q.solution:
            q.solution, q.solution_source = text, llm.model
    db.commit()
    if agrees and problems:
        raise Faulty("The AI wrote an explanation, but a second check found a mistake in it, so it is not shown. Check your textbook or ask a teacher.", 422)
    return base | {"explanation": text if agrees else None, "source": llm.model, "agrees_with_key": agrees, "model_answer": e.my_answer, "cached": False}
