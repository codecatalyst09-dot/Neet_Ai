"""Unit tests: deterministic validators, apportionment, parsing helpers, scoring."""

import json
from types import SimpleNamespace

import pytest

from app.agents.blueprint import BlueprintError, apportion
from app.agents.llm import LLMBadOutput, parse_json
from app.agents.prompts import Solved
from app.agents.validators import check_numeric, check_structure, option_value, safe_eval
from app.analytics.engine import recommend, weakness
from app.ingestion.generic import PageText, chunk_pages, extract_questions, parse_answer_key
from app.ingestion.textnorm import content_hash, plain
from app.services.exam import mark

GOOD = {"A": "10 m", "B": "20 m", "C": "30 m", "D": "40 m"}
STEM = "A stone falls freely from rest for two seconds. How far does it fall?"


@pytest.mark.parametrize("expr,want", [("0.5*10*2**2", 20), ("sqrt(16)+1", 5), ("2^3", 8), ("6.4*10**6 / 2", 3.2e6), ("-3 + pi*0", -3)])
def test_safe_eval(expr, want):
    assert safe_eval(expr) == pytest.approx(want)


@pytest.mark.parametrize("expr", ["__import__('os').system('x')", "().__class__", "open('x')", "9**9**9**9", "x+1", "[1][0]", "1 if 1 else 2", "1/0"])
def test_safe_eval_refuses_everything_else(expr):
    with pytest.raises((ValueError, SyntaxError, ZeroDivisionError, OverflowError)):
        safe_eval(expr)


@pytest.mark.parametrize("text,want", [
    (r"$3 \times 10^{8}$ m/s", 3e8), (r"$\frac{3}{4}$", 0.75), ("-2.5 V", -2.5), (r"$2\sqrt{3}$", 12**0.5), ("1/4", 0.25), ("zero", None),
])  # fmt: skip
def test_option_value(text, want):
    assert option_value(text) == (None if want is None else pytest.approx(want))


def test_structure_accepts_a_good_question():
    assert check_structure(STEM, GOOD, "B") == []


@pytest.mark.parametrize("change,word", [
    ({"options": {"A": "1", "B": "2", "C": "3"}}, "four options"), ({"options": GOOD | {"D": "10 m"}}, "same"),
    ({"options": GOOD | {"D": "All of the above"}}, "all/none"), ({"options": GOOD | {"C": " "}}, "empty"), ({"answer": "E"}, "answer is not"),
    ({"stem": "In the figure below, how far does the stone fall?"}, "figure"), ({"stem": "Broken $x maths appears in this question here"}, "LaTeX"),
    ({"options": {"A": "0.5 m", "B": "1/2 m", "C": "3 m", "D": "4 m"}}, "same value"),
])  # fmt: skip
def test_structure_rejects(change, word):
    args = {"stem": STEM, "options": GOOD, "answer": "B"} | change
    assert any(word in p for p in check_structure(**args)), check_structure(**args)


def test_numeric_check():
    assert check_numeric("0.5*10*2**2", GOOD, "B")[0] == "ok"
    assert check_numeric("0.5*10*2**2", GOOD, "C")[0] == "failed"
    assert check_numeric("", GOOD, "C")[0] == "skipped"
    assert check_numeric("import os", GOOD, "C")[0] == "skipped"


@pytest.mark.parametrize("total", [1, 7, 45, 90, 180])
def test_apportion_always_adds_up(total):
    out = apportion(total, {i: 1 / (i + 1) for i in range(30)})
    assert sum(out.values()) == total and min(out.values()) >= 0


def test_apportion_with_nothing_to_choose_from():
    with pytest.raises(BlueprintError):
        apportion(5, {})


@pytest.mark.parametrize("scoring,key,selected,want", [
    ("normal", ["B"], "B", (True, 4)), ("normal", ["B"], "A", (False, -1)), ("normal", ["B"], None, (None, 0)),
    ("multiple", ["B", "C"], "C", (True, 4)), ("dropped", [], None, (True, 4)), ("dropped", [], "A", (True, 4)),
])  # fmt: skip
def test_marking_scheme(scoring, key, selected, want):
    assert mark(SimpleNamespace(scoring=scoring, correct_answers=key), selected, 4, -1) == want


def test_weakness_orders_students_sensibly():
    strong, weak = weakness(20, 20, 19, 0, 0, 40), weakness(20, 20, 4, 5, 2, 110)
    assert 0 <= strong < 0.2 < weak <= 1
    assert weakness(2, 2, 0, 0, 0, 50) < weakness(20, 20, 0, 0, 0, 50)  # two answers are weak evidence


def test_recommendations_need_evidence():
    assert [r["config"]["kind"] for r in recommend([], 0)] == ["full"]


def test_model_json_with_single_backslash_latex_is_kept():
    raw = '```json\n{"reasoning": "$\\frac{1}{2} \\times \\theta$", "answer": "A", "arithmetic": "", "confidence": 90}\n```'
    assert parse_json(raw, Solved).reasoning == r"$\frac{1}{2} \times \theta$"
    for bad in ("no json", '{"answer": "Z"}', json.dumps({"reasoning": "", "answer": "A", "arithmetic": "", "confidence": 900})):
        with pytest.raises(LLMBadOutput):
            parse_json(bad, Solved)


def test_plain_text_and_hash_ignore_markup():
    assert plain(r"$\mathrm{H}_{2}\mathrm{O}$") == "H2O"
    assert content_hash("What is  $x$ ?", {"A": "1", "B": "2"}) == content_hash("what is x?", {"A": "2", "B": "1"})


def test_generic_question_and_key_extraction():
    page = PageText(1, "PHYSICS\n1. The SI unit of force is\n(1) joule (2) newton (3) watt (4) pascal\n2. Which one is a vector quantity?\n(a) mass (b) speed (c) force (d) work\n")
    qs = extract_questions([page])
    assert [(q.number, q.subject, len(q.options)) for q in qs] == [(1, "physics", 4), (2, "physics", 4)]
    assert qs[0].options["B"] == "newton"
    key = parse_answer_key([PageText(1, "1. (2)  2. (3)\n3 (a)   4 (d)")])
    assert key == {1: "B", 2: "C", 3: "A", 4: "D"}


def test_chunks_keep_their_page_and_are_bounded():
    text = "Photosynthesis happens in the chloroplast of green plant cells. " * 60
    chunks = chunk_pages([PageText(7, text)])
    assert len(chunks) > 2 and all(p == 7 and len(t) <= 900 for p, _, t in chunks)


@pytest.mark.parametrize("code,name", [("main", "NEET 2023"), (None, "NEET 2023"), ("manipur", "NEET 2023 Manipur"), ("re-exam", "NEET 2023 re-exam"), ("phase-2", "NEET 2023 phase 2")])
def test_paper_names(code, name):
    from app.ingestion.textnorm import paper_name

    assert paper_name("NEET", 2023, code) == name


@pytest.mark.parametrize("raw,fixed", [
    ("$\\beta$• glycosidic bond", "$\\beta$-glycosidic bond"), ("7• celled", "7-celled"), ("(c• velocity of light)", "(c - velocity of light)"),
    ("$5'$• GGAACC", "$5'$ - GGAACC"), ("$k$ • constant", "$k$ - constant"), ("• a real list item", "• a real list item"),
])  # fmt: skip
def test_a_bullet_inside_a_line_is_a_hyphen(raw, fixed):
    from app.ingestion.textnorm import inner_bullets

    assert inner_bullets(raw) == fixed


def test_marking_follows_the_official_scheme():
    from app.services.exam import mark

    q = lambda key, scoring="normal": SimpleNamespace(correct_answers=key, scoring=scoring)  # noqa: E731
    assert mark(q(["B"]), "B", 4, -1) == (True, 4)
    assert mark(q(["B"]), "C", 4, -1) == (False, -1)
    assert mark(q(["B"]), None, 4, -1) == (None, 0)
    assert mark(q(["B", "D"]), "D", 4, -1) == (True, 4)  # NTA sometimes accepts two answers
    for choice in ("A", None):
        assert mark(q([], "dropped"), choice, 4, -1) == (True, 4)


@pytest.mark.parametrize("raw,fixed", [
    ("It stays constant【2】. See 【3†source】 and【1, 4】.", "It stays constant[2]. See [3] and[1, 4]."),
    (r"Force \(F\) gives" + "\n\\[\nF = ma\n\\]\nso", "Force $F$ gives\n$$F = ma$$\nso"),
    (r"First line.\nGiven same material.\nvolume is equal", "First line.\nGiven same material.\nvolume is equal"),
    (r"frequency $\nu$ and \(\nu_0\)", r"frequency $\nu$ and $\nu_0$"),
    ("*Example (NEET 2019)* **bold** 2*3*4 and $a^* b^*$", "Example (NEET 2019) **bold** 2*3*4 and $a^* b^*$"),
    ("One  \n\n---\n\nTwo", "One\n\nTwo"), ("Costs [1] and $5 only", "Costs [1] and $5 only"),
])  # fmt: skip
def test_model_markup_is_brought_to_one_form(raw, fixed):
    from app.ingestion.textnorm import model_markup

    assert model_markup(raw) == fixed == model_markup(fixed)


def test_arithmetic_from_a_model_is_left_alone():
    r = parse_json('{"reasoning": "a\\\\nB【1】", "answer": "B", "arithmetic": "0.5*2*3**2", "confidence": 90}', Solved)
    assert r.arithmetic == "0.5*2*3**2" and r.reasoning == "a\nB[1]"


def test_formulas_left_outside_the_dollar_signs_are_put_inside():
    from app.ingestion.textnorm import model_markup

    assert model_markup("Mg, Mg^{2+}, Al and Al^{3+} differ.") == "Mg, $Mg^{2+}$, Al and $Al^{3+}$ differ."
    assert model_markup("in [AlCl(H_{2}O)_{5}]^{2+} (Cl + 5 H_{2}O), so") == "in $[AlCl(H_{2}O)_{5}]^{2+}$ (Cl + 5 $H_{2}O$), so"
    assert model_markup("**(Na^{+})** and $x_{1}$ + 3") == "**$(Na^{+})$** and $x_{1}$ + 3"
