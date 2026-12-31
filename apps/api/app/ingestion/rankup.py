"""Reads RankUp's chapter-wise past-paper PDFs: questions first, then an answer key with short explanations.

The files are set by a program, so each part has its own font: paper labels are small and grey, questions bold,
options plain and indented. The answer key prints the right option's letter and its text, and the two are compared.
Nearly every question was already stored from the papers themselves. `data/syllabus/rankup.json` says which copy that is."""

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings
from app.core.pdf import pymupdf

LEFT, RIGHT = 57, 540
SUBJECTS = {"BIO": "Biology", "CHE": "Chemistry", "PHY": "Physics"}
_LABEL = re.compile(r"^(NEET|AIPMT) (\d{4})\b(.*)$")
_NUMBER = re.compile(r"\s*·\s*Q(\d+)\s*$")
_ANSWER = re.compile(r"^(\d+)\. Answer: ?(.*)$", re.S)
_COUNT = re.compile(r"· (\d+) real NEET")
_SPLIT = re.compile(r"^\(([A-D])\) ?(.*)$", re.S)


@dataclass
class RankQuestion:
    number: int  # in the file
    label: str  # as printed: "NEET 2016 Phase 1 · Q174"
    exam: str = ""
    year: int = 0
    session: str = ""  # "Phase 1", "Re-exam", …
    paper_number: int | None = None
    page: int = 0
    stem: str = ""
    options: dict[str, str] = field(default_factory=dict)
    answers: list[str] = field(default_factory=list)
    answer_text: str = ""
    solution: str = ""
    crops: list[tuple[int, tuple[float, float, float, float]]] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


@dataclass
class _Line:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    kind: str
    text: str
    first: float  # width of the first word, to tell a wrapped line from a new one


def _kind(span: dict) -> str | None:
    font, size = span["font"], round(span["size"], 1)
    if not font.startswith("DejaVuSans"):
        return None  # advertising
    bold = "Bold" in font
    return {(True, 10.0): "bold", (False, 9.5): "option", (False, 8.0): "label", (False, 9.0): "note", (True, 12.0): "heading", (True, 15.0): "title"}.get((bold, size))


def _lines(doc: "pymupdf.Document") -> list[_Line]:
    out: list[_Line] = []
    for i, page in enumerate(doc):
        rows: list[_Line] = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                spans = [s for s in line["spans"] if s["text"].strip()]
                kinds = {_kind(s) for s in spans}
                if not spans or kinds == {None}:
                    continue
                x0, y0 = min(s["bbox"][0] for s in spans), min(s["bbox"][1] for s in spans)
                x1, y1 = max(s["bbox"][2] for s in spans), max(s["bbox"][3] for s in spans)
                if y0 > 800:
                    continue  # footer
                text = re.sub(r"\s+", " ", "".join(s["text"] for s in line["spans"])).strip()
                text = text.replace("K\0", "Kc")  # the font has no subscript c
                word = len(text.split(" ")[0]) / max(len(text), 1) * (x1 - x0)
                rows.append(_Line(i + 1, x0, y0, x1, y1, next(k for k in kinds if k), text, word))
        out += sorted(rows, key=lambda r: (round(r.y0), r.x0))
    return out


def _join(lines: list[_Line]) -> str:
    """Joins wrapped lines, and keeps the line breaks the author made."""
    text = ""
    for before, line in zip([None, *lines], lines, strict=False):
        if before is None:
            text = line.text
        else:
            wrapped = before.x1 + line.first + 3 > RIGHT - 1
            text += (" " if wrapped else "\n") + line.text
    return text.strip()


def _same(a: str, b: str) -> bool:
    a, b = (re.sub(r"\W+", "", t) for t in (a, b))
    return a == b or (len(b) > 20 and a.startswith(b))


@lru_cache
def catalogue() -> dict[str, dict]:
    """File name without `.pdf` -> code, title, syllabus chapter, and the stored copy of each question."""
    return json.loads((get_settings().syllabus_dir / "rankup.json").read_text(encoding="utf8"))["files"]


def identify(filename: str) -> str | None:
    p = Path(filename)
    return p.stem.lower() if p.suffix.lower() == ".pdf" and p.stem.lower() in catalogue() else None


def public_id(file: str, number: int) -> str:
    return f"RANKUP_{catalogue()[file]['code']}_{number:03d}"


@lru_cache
def stored_copies() -> dict[str, str]:
    """Public id of a RankUp question -> public id of the copy that was stored before it."""
    return {public_id(f, i): past for f, info in catalogue().items() for i, past in enumerate(info["stored_as"], 1) if past}


def label(paper_code: str, number: int) -> str | None:
    """`BIO_02 NEET 2017 (Gujarati paper)`, 28 -> `RankUp Question Bank: Biology, Animal Kingdom, Q28, asked in NEET 2017 (Gujarati paper)`"""
    code, _, paper = paper_code.partition(" ")
    title = next((f["title"] for f in catalogue().values() if f["code"] == code), None)
    return title and f"RankUp Question Bank: {SUBJECTS[code[:3]]}, {title}, Q{number}, asked in {paper}"


def parse(path: str | Path) -> tuple[list[RankQuestion], list[str]]:
    questions: list[RankQuestion] = []
    warnings: list[str] = []
    with pymupdf.open(path) as doc:
        lines = _lines(doc)
        heights = [p.rect.height for p in doc]
    declared = next((int(m[1]) for ln in lines if ln.kind == "note" and (m := _COUNT.search(ln.text))), None)
    label, current, part, group = "", None, "", []
    keys: dict[int, tuple[str, list[_Line], list[_Line]]] = {}
    key_of: int | None = None

    def close() -> None:
        if current is None or not group:
            return
        if part == "stem":
            current.stem = _join(group).split(". ", 1)[-1] if re.match(rf"{current.number}\. ", group[0].text) else _join(group)
        elif part:
            current.options[part] = _join(group)[3:].strip()

    where: dict[int, list[_Line]] = {}
    for ln in lines:
        if ln.kind == "bold" and (m := _ANSWER.match(ln.text)):
            close()
            current, group = None, []
            key_of = int(m[1])
            keys[key_of] = ("", [ln], [])
        elif key_of is not None:
            if ln.kind == "bold":
                keys[key_of][1].append(ln)
            elif ln.kind == "note" and ln.x0 > LEFT + 6:
                keys[key_of][2].append(ln)
        elif ln.kind == "label" and _LABEL.match(ln.text):
            close()
            current, group, label = None, [], ln.text
        elif ln.kind == "bold" and label and current is None and (m := re.match(r"(\d+)\. ?", ln.text)):
            e = _LABEL.match(label)
            n = _NUMBER.search(label)
            current = RankQuestion(int(m[1]), label, e[1], int(e[2]), _NUMBER.sub("", e[3]).strip(), int(n[1]) if n else None, ln.page)
            questions.append(current)
            part, group = "stem", [ln]
            where[current.number] = [ln]
        elif current is not None and ln.kind in ("bold", "option"):
            m = _SPLIT.match(ln.text) if ln.kind == "option" else None
            if m and m[1] == "ABCD"[len([k for k in current.options]) + (part != "stem" and part not in current.options)]:
                close()
                part, group = m[1], [ln]
            else:
                group.append(ln)
            where[current.number].append(ln)
    close()

    for q in questions:
        mine = where[q.number]
        for page in dict.fromkeys(x.page for x in mine):
            here = [x for x in mine if x.page == page]
            q.crops.append((page, (48.0, max(min(x.y0 for x in here) - 4, 0), 552.0, min(max(x.y1 for x in here) + 4, heights[page - 1]))))
        if set(q.options) != set("ABCD") or not q.stem or not all(q.options.values()):
            q.issues.append("options incomplete")
        if any("\0" in x or "\ufffd" in x for x in (q.stem, *q.options.values())):
            q.issues.append("a symbol is missing")
        if q.number not in keys:
            q.issues.append("no answer printed")
            continue
        _, head, body = keys[q.number]
        printed = _ANSWER.match(_join(head))[2].strip()
        m = _SPLIT.match(printed)
        q.answers, q.answer_text = ([m[1]], m[2]) if m else ([], printed)
        q.solution = _join(body)
        if len(q.answers) != 1:
            q.issues.append(f"answer not read: {printed[:80]}")
        elif not _same(q.options.get(q.answers[0], ""), q.answer_text):
            q.issues.append(f"key text differs: {q.answer_text[:80]}")
    if [q.number for q in questions] != list(range(1, len(questions) + 1)):
        warnings.append("question numbers have gaps")
    if declared != len(questions) or set(keys) != {q.number for q in questions}:
        warnings.append(f"{declared} questions announced, {len(questions)} read, {len(keys)} answers")
    return questions, warnings
