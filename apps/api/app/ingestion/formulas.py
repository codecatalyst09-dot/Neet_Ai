"""Reads the chapter-wise formula sheets in `Formula sheet/` into short passages.

`data/syllabus/formula_sheets.json` says which syllabus chapters each sheet covers. Fractions, roots and scripts are rebuilt from
their positions, as in the question bank. A line whose formula cannot be rebuilt with certainty is left out, so that a wrong
formula never reaches a student or the model. The sheets are a coaching summary: the NCERT books stay the first authority.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings
from app.core.pdf import pymupdf

from . import allen
from .allen import Glyph, Line
from .textnorm import plain

SIZE = 900
SCALE = 0.9  # the sheets are set in 12pt, the shared rules expect 10.8pt
_FOOT = re.compile(r"^(?:P ?a ?g ?e.*|\d+ ?\| ?\d+)$", re.I)
_BULLET = re.compile(r"^[•▪➢✓❖◦●○] *")
_SIGNS = {
    "\xa0": " ", "\u2008": " ", "∙": "·", "⋅": "·", "\u2061": "", "\u200b": "", "\xad": "", "ˆ": "^", "⎯": "-", "\uf0b7": "•", "\uf0a7": "•", "\uf0d8": "•", "\uf0fc": "•",
}
# Adobe's Symbol encoding, for the signs that are not Latin letters in disguise
_SYMBOL = dict(zip(b"abgdezhqklmnpqrstfjwcyxGDQLXPSFYWJUVi", "αβγδεζηθκλμνπθρστφϕωχψξΓΔΘΛΞΠΣΦΨΩϑΥςι", strict=True)) | {
    0x5C: "∴", 0x5E: "⊥", 0x40: "≅", 0x2D: "−", 0xA2: "'", 0xA3: "≤", 0xA5: "∞", 0xAB: "↔", 0xAE: "→", 0xB0: "°", 0xB1: "±", 0xB3: "≥", 0xB4: "×", 0xB5: "∝", 0xB6: "∂",
    0xB7: "•", 0xB8: "÷", 0xB9: "≠", 0xBA: "≡", 0xBB: "≈", 0xD0: "∠", 0xD1: "∇", 0xD6: "√", 0xD7: "·", 0xDE: "⇒", 0xE5: "∑", 0xF2: "∫", 0x6F: "ο", 0x75: "υ",
    0xE6: "⎛", 0xE7: "⎜", 0xE8: "⎝", 0xF6: "⎞", 0xF7: "⎟", 0xF8: "⎠", 0xE9: "⎡", 0xEA: "⎢", 0xEB: "⎣", 0xF9: "⎤", 0xFA: "⎥", 0xFB: "⎦",
    0xEC: "⎧", 0xED: "⎨", 0xEE: "⎩", 0xEF: "⎪", 0xFC: "⎫", 0xFD: "⎬", 0xFE: "⎭",
}  # fmt: skip
_TOPS = {"⎛": ("(", "⎝", "⎜"), "⎞": (")", "⎠", "⎟"), "⎡": ("[", "⎣", "⎢"), "⎤": ("]", "⎦", "⎥"), "⎧": ("{", "⎩", "⎨⎪"), "⎫": ("}", "⎭", "⎬⎪")}
_PIECES = frozenset("⎛⎜⎝⎞⎟⎠⎡⎢⎣⎤⎥⎦⎧⎨⎩⎪⎫⎬⎭")


@dataclass(frozen=True)
class Sheet:
    name: str  # title shown to readers
    subject: str
    chapters: tuple[str, ...]  # keys such as "physics/waves-and-sound"; empty when the syllabus dropped the chapter


@dataclass
class FormulaPassage:
    heading: str
    page: int  # 1-based
    parts: list[str]  # its sections, each with its own heading, so that one the syllabus dropped can be set aside

    @property
    def text(self) -> str:
        return "\n".join(self.parts)


def _key(filename: str) -> str:
    """`Formula Sheet - Waves (1) (1).pdf` -> `waves`: the numbers a browser adds do not matter."""
    stem = re.sub(r"\(\d+\)", " ", Path(filename).stem.lower())
    stem = re.sub(r"^(?:edited )?formula(?:e| ?_? ?sheet)?[\s_-]*", "", stem)
    return re.sub(r"[^a-z]+", " ", re.sub(r"\((?:revised|after corrections)\)|first edit|\bcopy\b", " ", stem)).strip()


@lru_cache
def catalogue() -> dict[str, Sheet]:
    data = json.loads((get_settings().syllabus_dir / "formula_sheets.json").read_text(encoding="utf8"))["sheets"]
    return {f"{subject}/{key}": Sheet(title, subject, tuple(chapters)) for subject, sheets in data.items() for key, (title, chapters) in sheets.items()}


def identify(path: str | Path, subject: str | None = None) -> str | None:
    """`Thermodynamics` exists twice, so the folder (`Physics PDF`) or the subject decides."""
    p = Path(path)
    key = _key(p.name)
    found = [k for k in catalogue() if k.partition("/")[2] == key]
    if len(found) > 1:
        where = subject or next((s for s in ("biology", "chemistry", "physics") if any(s in part.lower() for part in p.parts[:-1])), None)
        found = [k for k in found if k.startswith(f"{where}/")]
    return found[0] if len(found) == 1 else None


# ---------------------------------------------------------------- one page


def _black(c) -> bool:
    return c is not None and max(c) < 0.15


def _signs(font: str, ch: str, big: bool) -> str:
    if "Symbol" in font and "\uf020" <= ch <= "\uf0ff":
        return _SYMBOL.get(ord(ch) - 0xF000, chr(ord(ch) - 0xF000) if ord(ch) < 0xF080 else "")
    if ch in _SIGNS:
        return _SIGNS[ch]
    return unicodedata.normalize("NFKC", ch) if ch == "ℎ" or ord(ch) > 0x1D3FF else ch


def _brackets(glyphs: list[Glyph]) -> list[Glyph]:
    """Tall brackets are printed in two or more pieces. Each set becomes one bracket in the middle of its height."""
    gone: set[int] = set()
    out = []
    for top in (g for g in glyphs if g.text in _TOPS):
        sign, low, between = _TOPS[top.text]
        ends = [g for g in glyphs if g.text == low and abs(g.x0 - top.x0) < 1 and top.base < g.base < top.base + 130 and id(g) not in gone]
        if not ends:
            continue
        end = min(ends, key=lambda g: g.base)
        gone |= {id(top), id(end)} | {id(g) for g in glyphs if g.text in between and abs(g.x0 - top.x0) < 1 and top.base <= g.base <= end.base}
        out.append(Glyph(top.x0, top.x1, (top.top + end.bottom) / 2 + 3.4, 10.8, sign, False, None, top.top, end.bottom))
    return [g for g in glyphs if id(g) not in gone and g.text not in _PIECES] + out


def _underline(r, ink: list[Glyph]) -> bool:
    """A line that touches the letters above it is an underline. A fraction bar keeps its distance."""
    over = [g for g in ink if r.x0 - 1 < g.cx < r.x1 + 1 and -0.5 <= r.y0 - g.base < 2.4 and g.size > 10]
    return bool(over) and sum(g.x1 - g.x0 for g in over) > 0.75 * r.width


def _settle(glyphs: list[Glyph]) -> list[Glyph]:
    """Formulas set into a sentence may sit a little higher or lower than its line. They are moved onto it."""
    groups: list[list[Glyph]] = []
    for g in sorted((g for g in glyphs if g.size >= allen.FULL and (g.text.strip() or g.tex)), key=lambda g: g.base):
        if groups and g.base - groups[-1][-1].base < 1.2:
            groups[-1].append(g)
        else:
            groups.append([g])
    small = [g for g in glyphs if g.size < allen.FULL and g.text.strip()]
    done: list[list[Glyph]] = []
    for group in groups:
        home = done[-1] if done else None
        if home is None or group[0].base - home[0].base > 7 or any(min(a.x1, b.x1) - max(a.x0, b.x0) > 0.5 for a in group for b in home):
            done.append(group)
            continue
        few, many = sorted((home, group), key=len)
        shift = many[0].base - few[0].base
        x0, x1 = min(g.x0 for g in few) - 1, max(g.x1 for g in few) + 6
        for g in few + [g for g in small if x0 < g.cx < x1 and abs(g.base - few[0].base) < 7 and not any(h.x0 - 1 < g.cx < h.x1 + 5 for h in many)]:
            g.base, g.top, g.bottom = g.base + shift, g.top + shift, g.bottom + shift
        done[-1] = many + few
    return glyphs


def _lost_arrows(page) -> list[tuple[float, float, float, float]]:
    """The two-way arrow of a reaction is a pair of small pictures that print as empty boxes."""
    out: list[tuple[float, float, float, float]] = []
    for i in page.get_image_info():
        x0, y0, x1, y1 = (v * SCALE for v in i["bbox"])
        if 45 < x1 - x0 < 56 and 9 < y1 - y0 < 12 and not any(abs(x0 - o[0]) < 5 and abs(y0 - o[1]) < 6 for o in out):
            out.append((x0, y0, x1, y1))
    return out


def _read_page(page, drawings: list[dict], chemistry: bool = False) -> allen.Page:
    """Letters, fraction bars and root signs, with ordinary text set to the size the shared rules expect."""
    out = allen.Page([], [], [], [])
    h = page.rect.height
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            if line["dir"][0] < 0.999:
                continue
            first = True
            for s in line["spans"]:
                raw, bold = s["size"], bool(re.search("bold", s["font"], re.I))
                size = 10.8 if raw >= 9.6 else raw * 0.9
                last = -1e9
                for c in s["chars"]:
                    base = c["origin"][1]
                    if base < 68 or base > h - 62 or raw > 15 and not s["font"].startswith("Symbol"):
                        continue  # running head, page number and the title of the sheet
                    x0, y0, x1, y1 = (v * SCALE for v in c["bbox"])
                    base *= SCALE
                    if last - 8 < x0 <= last:  # the letters of a ligature share one place
                        x0 = last + 0.05
                    last = x0
                    for ch in _signs(s["font"], c["c"], raw > 15):
                        if ch in _PIECES:
                            top, bottom = y0, y1
                        else:
                            top, bottom = base - 0.72 * size, base + 0.24 * size
                        if first and size > 10 and ch.isalnum():  # a formula set into a sentence brings no space of its own
                            out.glyphs.append(Glyph(x0 - 0.02, x0 - 0.01, base, size, " ", bold, None, top, bottom))
                        first = False
                        out.glyphs.append(Glyph(x0, max(x1, x0 + 0.1), base, size, ch, bold, None, top, bottom))
    for x0, y0, x1, y1 in _lost_arrows(page) if chemistry else ():
        out.glyphs.append(Glyph(x0, x1, y1 - 3, 10.8, "⇌", False, None, y0, y1))
    ink = [g for g in out.glyphs if g.text.strip()]
    for g in ink:  # a tall sum or integral sign stands on the line of the letters beside it
        if g.text in "∫∑" and (near := [o.base for o in ink if 0 < o.x0 - g.x0 < 22 and abs(o.base - g.base) < 12 and o.size > 10 and o.text not in "∫∑"]):
            g.base = min(near, key=lambda b: abs(b - g.base))
    rows: dict[int, list[Glyph]] = {}
    for g in ink:
        rows.setdefault(round(g.base), []).append(g)
    # spaces of an empty line, or under a letter, separate nothing
    out.glyphs = _brackets(ink + [
        g for g in out.glyphs if not g.text.strip() and any(round(g.base) + k in rows for k in (-1, 0, 1)) and not any(min(g.x1, o.x1) - max(g.x0, o.x0) > 0.3 * (g.x1 - g.x0) for k in (-1, 0, 1) for o in rows.get(round(g.base) + k, []))
    ])  # fmt: skip
    roots = set()
    for d in drawings:
        r = d["rect"] * SCALE
        if not _black(d.get("fill")) and not _black(d.get("color")):
            continue
        lines = [(i[1] * SCALE, i[2] * SCALE) for i in d["items"] if i[0] == "l"]
        if d["type"] == "f" and len(lines) >= 4 and 8 < r.height < 90 and (roof := next((b for b in lines[2:] if abs(b[0].y - r.y0) < 0.2 and abs(b[1].y - r.y0) < 0.2 and b[1].x > b[0].x + 3), None)):
            x = roof[0].x
            height = r.y1 - r.y0
            out.glyphs.append(Glyph(r.x0, x, r.y0 + 3.3 + 0.47 * height, 10.8, "√", False, None, r.y0, r.y1))
            out.bars.append((r.y0, x, r.x1))
            roots.add((round(r.y0), round(x)))
    for d in drawings:
        r = d["rect"] * SCALE
        if (_black(d.get("fill")) or _black(d.get("color"))) and not any(abs(r.y0 + 0.6 - y) < 2.2 and abs(r.x0 - x) < 2.5 and r.height < 1.3 for y, x in roots):
            if r.height < 1.3 and r.width > 2.5 and not _underline(r, ink):
                out.bars.append((r.y0, r.x0, r.x1))
            elif r.width < 1.3 and r.height > 4:
                out.posts.append((r.x0, r.y0, r.y1))
    return out


def _bar(bar: tuple[float, float, float], glyphs: list[Glyph]) -> bool:
    """A long line with nothing above it is decoration. A short one can be the bar of a mean value."""
    y, x0, x1 = bar
    root = any(g.text == "√" and abs(g.x1 - x0) < 0.6 for g in glyphs)
    return root or x1 - x0 < 16 or any(x0 - 1 < g.cx < x1 + 1 and y - 13 < g.base <= y + 0.6 for g in glyphs)


def _tables(page, pg: allen.Page, drawings: list[dict]) -> tuple[list[tuple[float, list[str]]], Callable[[float, float], bool]]:
    """Ruled tables as rows of `cell | cell`, with their places, and a test for being inside one."""
    out, boxes = [], []
    # looking for tables is slow, so first see whether the page has ruled lines besides its frame
    edges = [d["rect"] for d in drawings if 30 < d["rect"].x0 and d["rect"].x1 < page.rect.width - 24]
    ruled = sum(r.width < 1.6 and r.height > 8 for r in edges) > 2 and sum(r.height < 1.6 and r.width > 40 for r in edges) > 2
    for t in page.find_tables(strategy="lines").tables if ruled else ():
        x0, y0, x1, y1 = (v * SCALE for v in t.bbox)
        if t.col_count < 2 or t.row_count < 2 or x1 - x0 < 150 or y1 - y0 < 30:
            continue
        rows = []
        for r in t.rows:
            cells = []
            for box in r.cells:
                if box is None:
                    continue
                a, b, c, d = (v * SCALE for v in box)
                issues: set[str] = set()
                bars = [q for q in pg.bars if a + 2 < q[1] and q[2] < c - 2 and b + 3 < q[0] < d - 3]
                gs = [g for g in pg.glyphs if a <= g.cx < c and b <= g.base - 3 < d]
                bars = [q for q in bars if _bar(q, gs)]
                text = " ".join(allen._text(ln.glyphs, ln.base, issues) for ln in allen._lines(_settle(allen._reduce(gs, bars, issues)))) if gs else ""
                if text := _clean(text).replace("\n", " ").strip():
                    cells.append("?" if issues else text)
            if any(re.search(r"[A-Za-z]{2}", c) for c in cells):
                rows.append(" | ".join(cells))
        out.append((y0, rows))
        boxes.append((x0, y0, x1, y1))
    return sorted(out, key=lambda t: t[0]), lambda x, y: any(b[0] - 1 <= x <= b[2] + 1 and b[1] - 1 <= y <= b[3] + 1 for b in boxes)


def _heading(ln: Line) -> str | None:
    ink = [g for g in ln.glyphs if g.text.strip()]
    if len(ink) < 3 or not all(g.bold for g in ink if g.text.isalnum()) or any(g.tex for g in ln.glyphs):
        return None
    text = re.sub(r"\s+", " ", "".join(g.text for g in sorted(ln.glyphs, key=lambda g: g.x0))).strip(" :-–•")
    return text if 3 < len(text) < 90 and min(g.x0 for g in ink) < 118 else None


def _clean(text: str) -> str:
    text = _BULLET.sub("", text)
    text = re.sub(r"\$\\mathrm\{([A-Za-z]{4,})\}(?=\\(?:frac|sqrt))", r"\1 $", text)  # a word in front of a fraction
    text = re.sub(r"(?<=[α-ωϕ])(?=[a-z]{3,})", " ", text)
    return re.sub(r"\b(by|is|as|formula|and|then|that)(?=[A-Z]\b)", r"\1 ", text)


def _lines_of(path: str | Path) -> tuple[list[tuple[str, int, list[str]]], list[str]]:
    sections: list[tuple[str, int, list[str]]] = []
    dropped = 0
    heading = ""
    with pymupdf.open(path) as doc:
        for n, page in enumerate(doc, 1):
            drawings = page.get_drawings()
            pg = _read_page(page, drawings, "chemistry" in str(path).lower())
            tables, inside = _tables(page, pg, drawings)
            pg.glyphs = [g for g in pg.glyphs if not inside(g.cx, g.base - 3)]
            pg.bars = [b for b in pg.bars if not inside((b[1] + b[2]) / 2, b[0]) and _bar(b, pg.glyphs)]
            pg.posts = [p for p in pg.posts if not inside(p[0], (p[1] + p[2]) / 2)]
            sections.append((heading, n, []))
            tall = [(x, a, b) for x, a, b in pg.posts if b - a > 24]
            for ln in allen._lines(_settle(allen._reduce(pg.glyphs, [b for b in pg.bars if b[2] - b[1] < 260], set()))):
                issues: set[str] = set()
                while tables and tables[0][0] < ln.base:
                    sections[-1][2].extend(tables.pop(0)[1])
                if h := _heading(ln):
                    heading = h
                    sections.append((heading, n, []))
                    continue
                text = _clean(allen._text(ln.glyphs, ln.base, issues))
                if (len(re.findall(r"\w", plain(text))) < 4 or not re.search(r"[A-Za-zα-ω]", text)) and "=" not in text or _FOOT.match(text):  # labels of a drawing
                    continue
                if issues or sum(a - 6 < ln.base < b + 6 for _, a, b in tall) > 1:
                    dropped += 1
                    continue
                sections[-1][2].append(text)
            for _, rows in tables:
                sections[-1][2].extend(rows)
    return [x for x in sections if x[2]], ([f"{dropped} lines with a formula that could not be read were left out"] if dropped else [])


def read_sheet(path: str | Path) -> tuple[list[FormulaPassage], list[str]]:
    """Passages of one page each, cut between lines and, where possible, between headings."""
    sections, warnings = _lines_of(path)
    out: list[FormulaPassage] = []
    for heading, page, lines in sections:
        body = [heading, *lines] if heading else lines
        room = SIZE - len(out[-1].text) if out and out[-1].page == page else 0
        if sum(len(x) + 1 for x in body) <= room:
            out[-1].parts.append("\n".join(body))
            out[-1].heading = out[-1].heading or heading
            continue
        part: list[str] = []
        for line in body:
            if part and sum(len(x) + 1 for x in part) + len(line) > SIZE:
                out.append(FormulaPassage(heading, page, ["\n".join(part)]))
                part = [heading] if heading and line != heading else []
            part.append(line)
        if part and part != [heading]:
            out.append(FormulaPassage(heading, page, ["\n".join(part)]))
    return [p for p in out if len(p.text) > 60], warnings
