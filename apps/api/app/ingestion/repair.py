"""Mistakes in the published copies of the papers: put right where the page shows how, withdrawn from tests where it does not.

The list is `data/syllabus/corrections.json`. Nothing is ever made up to fill a gap. A withdrawn question stays in the bank,
unverified and with the reason, so that an administrator can complete it. Questions an administrator has edited are left alone.
"""

import json
import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from difflib import SequenceMatcher
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Chapter, Question

from . import allen, classify, rankup
from .textnorm import content_hash, plain

DAMAGED = "damaged_copy"
DISPUTED = "conflicting_keys"
UNREAD = "The page could not be read reliably. Compare the text with the picture"
# headings of the page that were read as part of the question
_HEAD = re.compile(r"^\s*(?:(?:\*\*)?Question Stem(?:\*\*)?:?|Passage for Questions \d+ & \d+)\s*")
_OPPOSITE = re.compile(r"\b(?:not|incorrect|wrong|wrongly|false|except|least|minimum|lowest)\b")
_LOST_PICTURE = re.compile(r"\[IMG:|\.(?:png|jpe?g)\]")


@lru_cache
def corrections() -> dict:
    found = json.loads((get_settings().syllabus_dir / "corrections.json").read_text(encoding="utf8"))
    return found | {"text": found["text"] | allen.private()["text"]}


def squeeze(text: str) -> str:
    return re.sub(r"[^a-z0-9α-ωΑ-Ω+/<>=√.-]", "", plain(text).lower())


def damage(q: Question) -> str | None:
    """Why this copy of the question cannot be answered, or None."""
    if why := corrections()["withdrawn"].get(q.public_id):
        return why
    if _LOST_PICTURE.search(q.stem):
        return "The figure is missing"
    pictures = {f["slot"] for f in q.figures}
    if q.show_original:
        return UNREAD
    if q.scoring != "normal":
        return None
    # LaTeX is compared as written: plain text would hide a bar or a root sign
    texts = {o.label: re.sub(r"\s+", "", o.text) for o in q.options if o.label not in pictures and o.text.replace("[[figure]]", "").strip()}
    right = q.correct_answers[0] if q.correct_answers else None
    if right in texts and any(k != right and v == texts[right] for k, v in texts.items()):
        return "The correct option is printed twice"
    return None


def regrade(db: Session, question_id: uuid.UUID) -> int:
    from app.services.exam import regrade as mark_again  # the exam service needs the ingestion package

    return mark_again(db, question_id)


def repair(db: Session, questions: Sequence[Question]) -> dict[str, int]:
    chapters = {f"{c.subject.code}/{c.slug}": c for c in db.scalars(select(Chapter)).unique()}
    c = corrections()
    rows = set(c["rows"])
    disputed, settled = set(c["disputed"]), set(c["settled"])
    n = {"refiled": 0, "text_repaired": 0, "typed": 0, "answers_corrected": 0, "disputed": 0, "withdrawn": 0, "tests_marked_again": 0}
    changed: list[Question] = []
    for q in questions:
        if q.origin == "ai" or q.updated_by is not None:
            continue
        ch = chapters[c["chapters"][q.public_id]] if q.public_id in c["chapters"] else None
        if ch and q.chapter_id != ch.id:
            q.chapter, q.chapter_id, q.subject_id = ch, ch.id, ch.subject_id
            n["refiled"] += 1
        new = c["text"].get(q.public_id, {})
        stem = new.get("stem") or _HEAD.sub("", q.stem)
        options = {o.label: f"Row ({o.label.lower()})" if q.public_id in rows else new.get("options", {}).get(o.label, o.text) for o in q.options}
        if stem != q.stem or any(options[o.label] != o.text for o in q.options):
            q.stem, q.content_hash = stem, content_hash(stem, options)
            for o in q.options:
                o.text = options[o.label]
            n["text_repaired"] += 1
        q.figures = new.get("figures", q.figures)
        if {"stem", "options"} <= new.keys():  # typed by hand from the page
            q.question_type = classify.question_type(stem, options, bool(q.figures))
            if q.difficulty_source == "heuristic":
                q.difficulty = classify.difficulty(stem, options, q.question_type, q.chapter.subject.code)
            n["typed"] += q.show_original
            q.show_original = False
        if right := c["answers"].get(q.public_id):
            q.verified, q.answer_source = True, "corrected_key"
            if q.correct_answers != [right]:
                q.correct_answers = [right]
                q.solution = q.solution_source = None  # it explained the wrong option
                n["answers_corrected"] += 1
                changed.append(q)
        if q.public_id in settled and q.answer_source == DISPUTED:
            q.verified, q.answer_source = True, "publisher_key"
        if q.public_id in disputed:
            q.verified, q.answer_source = False, DISPUTED
            n["disputed"] += 1
        if why := damage(q):
            q.verified, q.answer_source = False, DAMAGED
            if why not in q.parse_issues:
                q.parse_issues = [*q.parse_issues, why]
            q.duplicate_of = None
            for copy in db.scalars(select(Question).where(Question.duplicate_of == q.id)).unique():
                copy.duplicate_of = None  # a sound copy takes its place
            n["withdrawn"] += 1
    db.flush()
    for q in changed:
        n["tests_marked_again"] += regrade(db, q.id)
    return n


def other_words(a: Question, b: Question) -> bool:
    """`alcoholic fermentation` is not a misprint of `lactic acid fermentation`: each stem has a long word with nothing like it in the other."""
    x, y = (set(re.findall(r"[a-z]{4,}", plain(q.stem).lower())) for q in (a, b))

    def alone(words: set[str], others: set[str]) -> bool:
        return any(len(w) > 5 and not any(SequenceMatcher(None, w, o).ratio() >= 0.75 for o in others) for w in words - others)

    return alone(x, y) and alone(y, x)


def same_question(a: Question, b: Question) -> bool:
    """Two printings of one question: nearly the same words, the same numbers and the same answer."""
    x, y = plain(a.stem).lower(), plain(b.stem).lower()
    if sorted(re.findall(r"\d+(?:\.\d+)?", x)) != sorted(re.findall(r"\d+(?:\.\d+)?", y)):
        return False
    if len(_OPPOSITE.findall(x)) != len(_OPPOSITE.findall(y)):
        return False
    m = SequenceMatcher(None, x, y, autojunk=False)
    if m.quick_ratio() < 0.9 or m.ratio() < 0.9 or other_words(a, b):
        return False

    def opts(q: Question) -> str:
        return " ".join(sorted(squeeze(o.text) for o in q.options))

    return SequenceMatcher(None, opts(a), opts(b), autojunk=False).ratio() >= 0.9


def _listed_repeats(db: Session) -> int:
    """Question-bank copies of stored questions whose wording or signs differ too much for the comparison; found by reading both.

    A copy is linked to a question that is only disputed, so that it cannot bring the doubt back into a test. When the stored one is
    damaged, the first sound copy takes its place and the others are linked to that one."""
    pairs = corrections()["repeats"] | rankup.stored_copies()
    by_id = {q.public_id: q for q in db.scalars(select(Question).where(Question.public_id.in_({*pairs, *pairs.values()}))).unique()}
    by_key = {q.id: q for q in by_id.values()}
    stand_in: dict[uuid.UUID, Question] = {}
    n = 0

    def first(q: Question) -> Question:
        while q.duplicate_of:
            if q.duplicate_of not in by_key:
                by_key[q.duplicate_of] = db.get(Question, q.duplicate_of)
            q = by_key[q.duplicate_of]
        return q

    for copy, past in ((by_id.get(a), by_id.get(b)) for a, b in pairs.items()):
        if not copy or not past or copy.duplicate_of or copy.updated_by:
            continue
        past = first(past)
        if past.answer_source == DAMAGED:
            past = stand_in.setdefault(past.id, copy)
        if past is not copy:
            copy.duplicate_of = past.id
            n += 1
    db.flush()
    return n


def link_repeats(db: Session) -> int:
    """Papers of 2008 and 2009 were printed in several codes, and the question bank borrows from past papers, so one question can be here twice
    with small typing differences. The past paper is the copy that stays in use."""
    n = _listed_repeats(db)
    groups: dict[tuple, list[Question]] = defaultdict(list)
    found = db.scalars(
        select(Question).where(Question.origin.in_(("pyq", "bank")), Question.duplicate_of.is_(None), Question.verified, Question.scoring == "normal")
        .order_by(Question.origin == "bank", Question.year.asc().nulls_last(), Question.public_id)
    ).unique()  # fmt: skip
    for q in found:
        if any(f["slot"] != "stem" for f in q.figures):
            continue  # pictures cannot be compared as text
        answer = next((o for o in q.options if o.label == q.correct_answers[0]), None)
        if answer is None or not (key := squeeze(answer.text)):
            continue
        pool = groups[q.subject_id, key]
        for other in pool:
            if (q.figures or other.figures) and q.year != other.year:
                continue
            if same_question(q, other):
                q.duplicate_of = other.id
                n += 1
                break
        else:
            pool.append(q)
    db.flush()
    return n

