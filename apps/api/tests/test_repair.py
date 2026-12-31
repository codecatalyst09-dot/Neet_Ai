"""Damaged copies: repaired from the page where possible, withdrawn otherwise, and never shown in a test."""

from types import SimpleNamespace as NS

from sqlalchemy import select

from app.ingestion import allen
from app.ingestion.repair import DAMAGED, UNREAD, corrections, damage, link_repeats, repair, same_question
from app.models import Question


def q(stem="What is it?", options=("one", "two", "three", "four"), right="A", **more):
    return NS(**{"public_id": "X", "stem": stem, "options": [NS(label=k, text=t) for k, t in zip("ABCD", options, strict=True)],
                 "correct_answers": [right], "figures": [], "show_original": False, "scoring": "normal"} | more)  # fmt: skip


def test_damage_is_recognised():
    assert damage(q()) is None
    assert damage(q("See the circuit. [IMG: 738f16aa.png]")) == "The figure is missing"
    assert damage(q(options=("$n=4$", "$n = 4$", "8", "9"))) == "The correct option is printed twice"
    assert damage(q(options=("8", "$n=4$", "$n = 4$", "9"))) is None  # two wrong options alike: still one right answer
    assert damage(q(options=(r"$\bar{B}$", "$B$", "8", "9"))) is None  # a bar over the letter is a difference
    assert damage(q(options=("[[figure]]",) * 4)) is None  # pictures are not compared
    assert damage(q(show_original=True)) == UNREAD
    assert damage(q(public_id="AIPMT_2011_SCREENING_PHY_003")) == "The options are missing"


def test_same_question():
    a = q("A body of mass 2 kg falls from rest through a height of 10 m. Its speed is", ("14 m/s", "10 m/s", "7 m/s", "5 m/s"))
    assert same_question(a, q("A body of mass 2 kg falls from rest through a height of 10 m. Its speed is :", ("10 m/s", "14 m/s", "7 m/s", "5 m/s")))
    assert not same_question(a, q("A body of mass 3 kg falls from rest through a height of 10 m. Its speed is", ("14 m/s", "10 m/s", "7 m/s", "5 m/s")))
    assert not same_question(q("Which of the following statements about enzymes is correct?"), q("Which of the following statements about enzymes is not correct?"))


def test_one_changed_word_makes_another_question():
    a = q("What amount of energy is released from glucose during lactic acid fermentation?", ("7%", "15%", "18%", "10%"))
    assert not same_question(a, q("What amount of energy is released from glucose during alcoholic fermentation ?", ("7%", "15%", "18%", "10%")))
    assert same_question(a, q("What amount of energy is released from glucose during lactic acid fermentatoin ?", ("7%", "15%", "18%", "10%")))


def test_the_correction_list_is_consistent():
    c = corrections()
    assert set(c) == {"_note", "chapters", "text", "rows", "withdrawn", "repeats", "answers", "disputed", "settled"}
    assert all(a.startswith("ALLEN_") and not b.startswith("ALLEN_") for a, b in c["repeats"].items())
    assert not set(c["rows"]) & set(c["withdrawn"]) and len(set(c["rows"])) == len(c["rows"])


def test_typed_questions_are_complete():
    """Every formula closes, and every place for a picture has one."""
    typed = {k: t for k, t in corrections()["text"].items() if {"stem", "options"} <= t.keys()}
    assert len(typed) >= (115 if allen.private()["text"] else 90)
    for pid, t in typed.items():
        assert list(t["options"]) == list("ABCD"), pid
        for slot, text in {"stem": t["stem"], **t["options"]}.items():
            assert text.strip() and text.count("$") % 2 == 0 and text.count("{") == text.count("}"), (pid, slot)
            if "figures" in t:
                assert text.count("[[figure]]") == sum(f["slot"] == slot for f in t["figures"]), (pid, slot)


def test_students_never_get_a_question_that_was_not_read(db):
    typed = [k for k, t in corrections()["text"].items() if {"stem", "options"} <= t.keys()]
    stored = db.scalars(select(Question).where(Question.public_id.in_(typed), Question.updated_by.is_(None))).unique().all()
    assert stored and not any(x.show_original for x in stored)
    for x in stored:
        for slot, text in {"stem": x.stem, **{o.label: o.text for o in x.options}}.items():
            assert text.strip() and text.count("[[figure]]") <= sum(f["slot"] == slot for f in x.figures), (x.public_id, slot)
    assert not db.scalars(select(Question).where(Question.show_original, Question.verified)).first()
    x = db.scalars(select(Question).where(Question.verified, Question.origin == "pyq", Question.updated_by.is_(None), Question.public_id.not_in(typed))).first()
    x.show_original = True
    assert repair(db, [x])["withdrawn"] == 1 and not x.verified and UNREAD in x.parse_issues
    db.rollback()


def test_repair_on_stored_questions(db):
    pick = db.scalars(select(Question).where(Question.verified, Question.duplicate_of.is_(None), Question.updated_by.is_(None), Question.scoring == "normal",
                                             Question.figures == [], ~Question.show_original).order_by(Question.public_id).limit(3)).unique().all()  # fmt: skip
    damaged, headed, copy = pick
    copy.duplicate_of = damaged.id
    stem = headed.stem
    damaged.stem, headed.stem = "See this figure [IMG: a.png]", "Question Stem " + stem
    db.flush()
    n = repair(db, pick)
    assert n["withdrawn"] == 1 and n["text_repaired"] == 1
    assert not damaged.verified and damaged.answer_source == DAMAGED and "The figure is missing" in damaged.parse_issues
    assert headed.stem == stem and headed.verified
    assert copy.duplicate_of is None  # the sound copy is used instead
    assert repair(db, pick)["text_repaired"] == 0  # safe to run again
    headed.stem = "Passage for Questions 56 & 60\n" + stem
    assert repair(db, pick)["text_repaired"] == 1 and headed.stem == stem
    db.rollback()


def test_no_question_in_use_is_damaged_or_repeated(db):
    used = db.scalars(select(Question).where(Question.origin == "pyq", Question.verified, Question.duplicate_of.is_(None))).unique().all()
    assert len(used) > 1500
    assert not [x.public_id for x in used if damage(x)]
    assert not [x.public_id for x in used if x.stem.startswith(("Question Stem", "Passage for Questions"))]
    assert link_repeats(db) == 0
    withdrawn = {x.public_id for x in db.scalars(select(Question).where(Question.public_id.in_(corrections()["withdrawn"]))).unique() if x.verified}
    assert not withdrawn
