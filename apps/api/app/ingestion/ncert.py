"""Reads NCERT textbook chapters into passages that know their section, printed page and syllabus topics.

`data/syllabus/ncert.psv` lists every section of every chapter with the topics it teaches. A section marked "not in syllabus"
is in the book but not in the official syllabus.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings
from app.core.pdf import pymupdf

OUTSIDE = "not in syllabus"
_CODE = re.compile(r"([kl]e(?:bo|ch|ph)\d\d\d)", re.I)
_BOLD = re.compile(r"demi|bold|tango|black|heavy", re.I)
_END = re.compile(r"(?i)^(summary|exercises?|points to ponder|questions)$")
_NOISE = re.compile(r"(?i)^(reprint \d{4}-\d\d|\d{1,3}|(\d{1,3}\s+)?(biology|physics|chemistry)(\s+\d{1,3})?|table contd.*|continued)$")


@dataclass(frozen=True)
class Section:
    number: str
    title: str
    topics: tuple[tuple[str, str], ...]  # (chapter key "physics/laws-of-motion", topic name; "" is the chapter in general)
    outside: bool = False

    @property
    def label(self) -> str:
        return f"{self.number} {self.title}" if "." in self.number else self.title


@dataclass
class Book:
    code: str
    first_page: int
    klass: int
    subject: str
    part: int | None
    number: int
    title: str
    chapter: str  # default chapter key
    sections: list[Section] = field(default_factory=list)

    @property
    def name(self) -> str:
        return f"NCERT Class {self.klass} {self.subject.title()}" + (f" Part {'I' * self.part}" if self.part else "")


@dataclass
class Passage:
    section: Section
    page: int  # as printed in the book
    text: str


@lru_cache
def catalogue() -> dict[str, Book]:
    books: dict[str, Book] = {}
    for line in (get_settings().syllabus_dir / "ncert.psv").read_text(encoding="utf8").splitlines():
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            code, first, klass, subject, part, number, title, chapter = line[1:].split("|")
            books[code] = Book(code, int(first), int(klass), subject, int(part) or None, int(number), title, chapter)
            continue
        code, number, title, topics = line.split("|")
        book = books[code]
        pairs = []
        for t in topics.split(";"):
            chapter, _, name = t.strip().rpartition(" > ")
            pairs.append((chapter or book.chapter, "" if name == "*" else name))
        outside = topics == OUTSIDE
        book.sections.append(Section(number, title, () if outside else tuple(pairs), outside))
    return books


def identify(filename: str) -> Book | None:
    m = _CODE.search(Path(filename).stem)
    return catalogue().get(m.group(1).lower()) if m else None


# ------------------------------------------------------------------ broken fonts

_GREEK = dict(zip("abgdehqklmnprstfwcyDGLPSWQ°±´", "αβγδεηθκλμνπρστφωχψΔΓΛΠΣΩΘ°±×", strict=True)) | {
    chr(0xBA): "≡", chr(0xB3): "≥", chr(0xA3): "≤", chr(0xAE): "→", chr(0xD7): "·", chr(0xB9): "≠", chr(0xA5): "∞",
}  # fmt: skip


def _shift(text: str) -> str:
    return "".join(chr(ord(c) + 29) if "\x03" <= c <= "`" and c not in " \t" else c for c in text)


def _decode(text: str, font: str, known: frozenset[str], whole: bool) -> str:
    """Some chapters use fonts whose letters are stored under other codes. Both ways of doing it can be undone exactly.

    1. Every letter is moved into a private area (code + 0xF000).
    2. Letters are stored 29 places lower. In a `whole` font this is true of every capital, digit and sign. In other fonts only
       some letters are affected, so a word changes only if it holds a control character or becomes a known word.
    """
    if "Wingdings" in font:
        return " "
    if any("\uf020" <= c <= "\uf0ff" for c in text):
        low = "".join(chr(ord(c) - 0xF000) if "\uf020" <= c <= "\uf0ff" else c for c in text)
        return "".join(_GREEK.get(c, c) for c in low) if "Symbol" in font else low
    if "Symbol" in font:
        return re.sub(r"[\x00-\x1f]", " ", text)
    if whole:
        return _shift(text)
    out = []
    for w in text.replace("\t", " ").split(" "):
        new = _shift(w)
        plain, raw = re.sub(r"[^a-z]", "", new.lower()), re.sub(r"[^a-z]", "", w.lower())
        control = any(c < " " for c in w)
        inner = re.search(r"[a-z][A-Z]+[a-z]", w) and new.strip(".,;:()").isalpha()  # "eleFtronegatiYe", but not "NaCl"
        out.append(new if w and (control or inner or len(plain) > 2 and plain in known and raw not in known) else w)
    return " ".join(out)


def _shifted_fonts(blocks: list[dict]) -> set[str]:
    text: dict[str, str] = defaultdict(str)
    for b in blocks:
        for ln in b.get("lines", []):
            for s in ln["spans"]:
                text[s["font"]] += s["text"]
    out = set()
    for font, t in text.items():
        letters = [c for c in t if c.isascii() and c.isalpha()]
        if len(re.findall(r"[\x03-\x08\x0b\x0c\x0e-\x1c]", t)) > 4 and sum(c.isupper() for c in letters) > 0.35 * len(letters):
            out.add(font)
    return out


def _line_text(spans: list[dict], known: frozenset[str], shifted: set[str]) -> str:
    runs: list[list[str]] = []  # neighbours in one font are read together: a word may be cut into several spans
    for s in spans:
        if runs and runs[-1][0] == s["font"]:
            runs[-1][1] += s["text"]
        else:
            runs.append([s["font"], s["text"]])
    return re.sub(r"\s+", " ", "".join(_decode(t, f, known, f in shifted) for f, t in runs)).strip()


# ------------------------------------------------------------------ page layout


@dataclass
class Row:
    x: float
    y: float
    text: str
    bold: bool
    size: float


def _rows(page, known: frozenset[str] = frozenset()) -> list[Row]:
    """Text rows in reading order. Overprinted headings are read once and two-column pages column by column."""
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    lines: list[tuple] = []
    blocks = page.get_text("dict", flags=flags)["blocks"]
    shifted = _shifted_fonts(blocks)
    for b in blocks:
        for ln in b.get("lines", []):
            spans = [s for s in ln["spans"] if s["text"].strip()]
            if not spans or abs(ln["dir"][0]) < 0.9:
                continue
            text = _line_text(ln["spans"], known, shifted)
            x0, y0, x1, y1 = ln["bbox"]
            clash = next((i for i, o in enumerate(lines) if abs(o[0] - x0) < 2.5 and abs(o[1] - y0) < 2.5), None)
            if not text:
                continue
            row = (x0, y0, x1, y1, text, bool(_BOLD.search(spans[0]["font"])), spans[0]["size"])
            if clash is None:
                lines.append(row)
            elif len(text) > len(lines[clash][4]):
                lines[clash] = row
    gutter = _gutter(lines, page.rect.width)
    out: list[Row] = []
    for col in (0, 1) if gutter else (0,):
        part = sorted((ln for ln in lines if not gutter or (ln[0] >= gutter - 3) == bool(col)), key=lambda ln: (ln[1], ln[0]))
        group: list[tuple] = []
        for ln in [*part, None]:
            if ln and group and abs((ln[1] + ln[3]) - (group[0][1] + group[0][3])) < 7:
                group.append(ln)
                continue
            out += _baseline(group)
            group = [ln] if ln else []
    return out


def _gutter(lines: list[tuple], width: float) -> float | None:
    """The x position of the gap between two columns, or None on a single-column page."""
    body = [ln for ln in lines if len(ln[4]) > 20]
    if len(body) < 8:
        return None
    spots = [width * (0.42 + 0.01 * i) for i in range(17)]
    crossing = {x: sum(ln[0] < x - 1 and ln[2] > x + 1 for ln in body) for x in spots}
    best = min(crossing.values())
    x = sorted(x for x in spots if crossing[x] == best)[sum(c == best for c in crossing.values()) // 2]
    right = sum(ln[0] >= x for ln in body) / len(body)
    return x if best <= 0.15 * len(body) and 0.2 < right < 0.8 else None


def _baseline(group: list[tuple]) -> list[Row]:
    """Pieces on one baseline. A wide gap separates a margin heading from the text beside it."""
    out: list[Row] = []
    end = 0.0
    for g in sorted(group, key=lambda g: g[0]):
        if out and (g[0] - end < 14 or re.fullmatch(r"[\d.]+", out[-1].text) and g[0] - end < 70):
            out[-1].text += " " + g[4]
        else:
            out.append(Row(g[0], g[1], g[4], g[5], g[6]))
        end = max(end, g[2])
    return out


def _words(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z]{3,}", text.lower().replace("’", ""))}


def _headings(pages: list[list[Row]], sections: list[Section]) -> tuple[dict[str, tuple[int, int]], list[str]]:
    """section number -> (page index, row index) of its printed heading."""
    found, missing = {}, []
    sizes = sorted(r.size for rows in pages for r in rows if len(r.text) > 40)
    large = sizes[len(sizes) // 2] * 1.1 if sizes else 99
    numbers = {s.number for s in sections}
    end = _end_page(pages)
    for s in sections:
        if "." not in s.number:
            continue
        want = _words(s.title) or {s.title.lower()[:6]}
        tail = s.number.rpartition(".")[2]  # an overprinted "10.5" may read "10.5.5.5.5"
        start = re.compile(rf"^{re.escape(s.number)}(?:(?:\.{tail}){{3,}})?(?![\d.]*\d)\.?(?=\D|$)")
        best = None
        for p, rows in enumerate(pages[: end + 1]):
            for r, row in enumerate(rows):
                if not start.match(row.text) or not (row.bold or row.size >= large):
                    continue
                block = [x for x in rows[r : r + 12] if 0 <= x.y - row.y < 60 and abs(x.x - row.x) < 80]
                near = " ".join(x.text for x in block)
                contents = p == 0 and len(block) > 1 and block[1].text.split(" ")[0].rstrip(".") in numbers
                joined = re.sub(r"\W", "", near.lower())
                share = max(len(want & _words(near)) / len(want), sum(w in joined for w in want) / len(want))
                rank = (not contents, row.size >= large, share)
                if share >= 0.5 and (best is None or rank >= best[0]):
                    best = (rank, p, r)
        if best:
            found[s.number] = best[1:]
        else:
            missing.append(s.number)
    return found, missing


def _end_page(pages: list[list[Row]]) -> int:
    """The page where the summary or the exercises begin."""
    return next((p for p in range(len(pages) // 2, len(pages)) if any(_is_end(r) for r in pages[p])), len(pages) - 1)


def _is_end(row: Row) -> bool:
    return bool(_END.match(re.sub(r"(?<=\b\w) (?=\w\b)", "", row.text)))


def _join(rows: list[Row]) -> str:
    text = ""
    for row in rows:
        if text.endswith("-") and row.text[:1].islower():
            text = text[:-1] + row.text
        else:
            text += (" " if text else "") + row.text
    return text


def _split(text: str, size: int, overlap: int) -> list[str]:
    out, i = [], 0
    while i < len(text):
        end = min(i + size, len(text))
        if end < len(text):
            dot = text.rfind(". ", i + size // 2, end)
            end = dot + 1 if dot > 0 else end
        out.append(text[i:end].strip())
        if end >= len(text):
            break
        i = text.find(" ", max(end - overlap, i + 1)) + 1 or end
    return out


def read_chapter(path: Path, book: Book, known: frozenset[str] = frozenset(), size: int = 900, overlap: int = 150) -> tuple[list[Passage], list[str]]:
    """Passages of the teaching text. Summaries and exercises are left out: a reference should lead to an explanation.

    `known` holds correctly spelled words. It is needed only for chapters with a broken font.
    """
    with pymupdf.open(path) as doc:
        pages = [_rows(p, known) for p in doc]
        height = doc[0].rect.height
    places, missing = _headings(pages, book.sections)
    warnings = [f"{book.code}: heading {n} was not found" for n in missing]
    starts: dict[tuple[int, int], Section] = {pos: s for s in book.sections if (pos := places.get(s.number))}
    current = book.sections[0]
    blocks: dict[tuple[int, str], list[Row]] = defaultdict(list)
    order: list[tuple[int, Section]] = []
    end = _end_page(pages)
    for p, rows in enumerate(pages[: end + 1]):
        for r, row in enumerate(rows):
            if (p, r) in starts:
                current = starts[p, r]
            elif p == end and _is_end(row):
                break
            elif _NOISE.match(row.text) or row.y < 62 and len(row.text) < 70 or row.y > height - 40:
                continue
            if (p, current.number) not in blocks:
                order.append((p, current))
            blocks[p, current.number].append(row)
    out = [
        Passage(s, book.first_page + p, piece)
        for p, s in order
        for piece in _split(_join(blocks[p, s.number]), size, overlap)
        if len(piece) > 60
    ]
    return out, warnings
