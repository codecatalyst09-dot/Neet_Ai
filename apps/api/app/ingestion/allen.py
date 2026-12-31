"""Reads the Allen question-bank PDFs in `Question Bank/`.

Every question is typed twice, first in English and then in Hindi, with the options (1) to (4) after each version or once
at the end. Only the English version is kept. Letters, subscripts, fraction bars and roots have exact positions in the
file, so formulas are rebuilt from those positions. Whatever does not fit the rules is flagged, and the question is then
shown as printed. The answer keys are pictures: they are typed into `data/syllabus/allen_private.json`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings
from app.core.pdf import pymupdf

from .pyqbox import Figure

LEFT, STEM_X, RIGHT = 48.4, 76.2, 547.0
COLUMNS = (73.0, 76.2, 193.9, 311.6, 315.0, 429.3, 436.0)
TOP, BOTTOM = 62.0, 815.0
FULL = 10.5  # size of ordinary text after normalising; anything smaller is a script, a label on an arrow, or a sign set a little smaller
_HINDI = re.compile(r"[\u0900-\u097f]")
_SKIP = ("BlondieBurton", "Calibri", "ArialBlack", "Arial Black")
_TEX = {
    "×": r"\times ", "π": r"\pi ", "Ω": r"\Omega ", "Δ": r"\Delta ", "α": r"\alpha ", "β": r"\beta ", "μ": r"\mu ", "µ": r"\mu ",
    "θ": r"\theta ", "τ": r"\tau ", "ω": r"\omega ", "ε": r"\varepsilon ", "∝": r"\propto ", "±": r"\pm ", "≠": r"\neq ", "σ": r"\sigma ",
    "ν": r"\nu ", "λ": r"\lambda ", "ρ": r"\rho ", "ϕ": r"\phi ", "χ": r"\chi ", "𝛘": r"\chi ", "≥": r"\geq ", "≡": r"\equiv ", "∈": r"\varepsilon ",
    "→": r"\rightarrow ", "⇌": r"\rightleftharpoons ", "⊕": r"\oplus ", "⊗": r"\otimes ", "⊙": r"\odot ", "ℓ": r"\ell ", "−": "-", "–": "-", "—": "-",
    "°": r"^{\circ}", "º": r"^{\circ}", "Å": r"\text{Å}", "%": r"\%", "′": "'", "’": "'", "#": r"\#", "&": r"\&", "∞": r"\infty ", "√": r"\surd ",
    "γ": r"\gamma ", "δ": r"\delta ", "η": r"\eta ", "φ": r"\phi ", "ψ": r"\psi ", "∆": r"\Delta ", "≈": r"\approx ", "≤": r"\leq ", "·": r"\cdot ",
}  # fmt: skip


@dataclass
class Glyph:
    x0: float
    x1: float
    base: float
    size: float  # as if printed in 10.8pt Times
    text: str
    bold: bool = False
    tex: str | None = None  # a finished fraction or root
    top: float = 0.0
    bottom: float = 0.0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Page:
    glyphs: list[Glyph]
    bars: list[tuple[float, float, float]]  # y, x0, x1
    posts: list[tuple[float, float, float]]  # x, y0, y1
    images: list[tuple[float, float, float, float]]
    heads: list[tuple[float, int]] = field(default_factory=list)


@dataclass
class BankQuestion:
    unit: int  # position in the book, from 0
    number: int
    stem: str
    options: dict[str, str]
    page: int  # 1-based
    crops: list[tuple[int, tuple[float, float, float, float]]]
    figures: list[Figure]
    issues: list[str]


# With the code and not in data/, because a hosted server gets only the API's folder and has to name the source of every question.
LISTS = Path(__file__).parent / "lists"


@lru_cache
def private() -> dict[str, dict]:
    """Answer keys and typed questions. They belong to a copyrighted book, so a copy of the project from GitHub is without them."""
    path = get_settings().syllabus_dir / "allen_private.json"
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {"keys": {}, "text": {}}


@lru_cache
def catalogue() -> dict[str, dict]:
    """The books, with each unit as [title, first page, answer key, chapters]. The key is empty where it is not on this computer."""
    books = json.loads((LISTS / "allen_bank.json").read_text(encoding="utf8"))["books"]
    for name, book in books.items():
        keys = private()["keys"].get(name) or [""] * len(book["units"])
        book["units"] = [[title, page, key, chapters] for (title, page, chapters), key in zip(book["units"], keys, strict=True)]
    return books


def identify(filename: str) -> str | None:
    """The book a file is, by its name: PHY.pdf, Chem.pdf, Botany.pdf or Zology.pdf."""
    stem = Path(filename).stem.lower()
    return next((k for k in catalogue() if k.lower() == stem), None)


CODES = {"PHY": "PHY", "Chem": "CHE", "Botany": "BOT", "Zology": "ZOO"}  # book -> the part of a question's public id


def source_name(paper_code: str | None) -> str:
    """`PHY-05` -> `Allen Question Bank: Physics, Rotational Motion`"""
    code, _, unit = (paper_code or "").partition("-")
    for key, book in catalogue().items():
        if code == CODES[key] and unit.isdigit() and int(unit) <= len(book["units"]):
            return f"{book['title']}, {book['units'][int(unit) - 1][0]}"
    return "Question bank"


# ---------------------------------------------------------------- one page


def _read_page(page: "pymupdf.Page") -> Page:
    out = Page([], [], [], [])
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            if line["dir"][0] < 0.999:
                continue
            for s in line["spans"]:
                font, raw = s["font"].split("+")[-1], s["size"]
                if raw > 20 or raw < 2 or font.startswith(_SKIP):
                    continue
                if abs(raw - 12.3) < 0.2:
                    continue  # "SUBJECT : ..." over the first question
                bold = font.startswith("Type3") and raw > 13
                # Kokila and the fonts mixed into its lines are set larger than MathType's Times for the same look
                size = raw * 10.8 / 13.8 if font.startswith(("Kokila", "Kruti", "AAText")) or bold or raw > 12.5 else raw
                for c in s["chars"]:
                    x0, y0, x1, y1 = c["bbox"]
                    base = c["origin"][1]
                    if not TOP < base < BOTTOM or c["c"] == "\u200b":
                        continue
                    ch = "ऀ" if font.startswith(("Kruti", "AAText")) else c["c"].replace("\xa0", " ")
                    top, bottom = (y0, y1) if ch == "√" else (base - 0.72 * size, base + 0.24 * size)
                    out.glyphs.append(Glyph(x0, x1, base, size, ch, bold, None, top, bottom))
    for g in page.get_drawings():
        if g["type"] != "f" or g.get("fill") != (0.0, 0.0, 0.0):
            continue
        r = g["rect"]
        if r.height < 1.3 and r.width > 2.5:
            out.bars.append((r.y0, r.x0, r.x1))
        elif r.width < 1.3 and r.height > 4:
            out.posts.append((r.x0, r.y0, r.y1))
    for info in page.get_image_info():
        x0, y0, x1, y1 = info["bbox"]
        if y0 > 95 and x1 - x0 > 5 and y1 - y0 > 5 or (y0 > TOP and x1 - x0 < 400 and y1 > 75):
            out.images.append((x0, y0, x1, y1))
    margin = sorted((g for g in out.glyphs if g.bold and g.x1 < STEM_X - 4), key=lambda g: (round(g.base), g.x0))
    for base in sorted({round(g.base, 1) for g in margin}):
        if m := re.fullmatch(r"(\d+)\.", "".join(g.text for g in margin if round(g.base, 1) == base).strip()):
            out.heads.append((base, int(m.group(1))))
    ids = {id(g) for g in margin}
    out.glyphs = [g for g in out.glyphs if id(g) not in ids]
    return out


# ---------------------------------------------------------------- formulas


def _over(bar: tuple[float, float, float], glyphs: list[Glyph]) -> tuple[list[Glyph], list[Glyph]]:
    y, x0, x1 = bar
    col = [g for g in glyphs if x0 - 1.2 <= g.cx <= x1 + (2.6 if g.size < 9 else 1.2) and (g.text.strip() or g.tex)]
    above = [g for g in col if y - 13 < g.base <= y + 0.6 and g.bottom > y - 11]
    below = [g for g in col if y + 3 < g.base and g.top < y + (11 if g.size < 9 else 8) and g.base < y + 20 and g not in above]
    for part in (above, below):  # what stands beside a small fraction belongs to the same row
        for tall in [g for g in part if g.bottom - g.top > 16]:
            part += [g for g in col if tall.top < g.base < tall.bottom and g not in above and g not in below]
    return above, below


def _reduce(glyphs: list[Glyph], bars: list[tuple[float, float, float]], issues: set[str]) -> list[Glyph]:
    """Turn every fraction, root and overline into one glyph, innermost first."""
    glyphs = _arrows(_accents(list(glyphs), issues), issues)
    roots = {}
    for g in (g for g in glyphs if g.text == "√"):  # the line of a root starts exactly where its sign ends
        height = 3.3 + 0.47 * (g.bottom - g.top)  # a taller sign has its line further up
        if over := [b for b in bars if abs(b[1] - g.x1) < 0.6 and abs(g.base - b[0] - height) < 2.2]:
            roots[min(over, key=lambda b: abs(g.base - b[0] - height))] = g
    for bar in sorted(bars, key=lambda b: b[2] - b[1] + (5 if b in roots else 0)):
        y, x0, x1 = bar
        above, below = _over(bar, glyphs)
        root = roots.get(bar)
        if root is not None:
            inside = [g for g in glyphs if g is not root and x0 - 1 <= g.cx <= x1 + 0.4 and y - 2 < g.base < max(root.bottom, root.base) + 1.5 and g.top > y - 5 and (g.text.strip() or g.tex)]
            if not inside:
                issues.add("empty_root")
                continue
            base = _baseline(inside)
            new = Glyph(root.x0, x1, base, 10.8, "", False, rf"\sqrt{{{_math(inside, base, issues)}}}", y, max(g.bottom for g in inside))
            gone = {id(root), *map(id, inside)}
        elif above and below:
            top, low = _math(above, _baseline(above), issues), _math(below, _baseline(below), issues)
            small = max(g.size for g in above + below) < 9 and all(g.tex is None for g in above + below)
            new = Glyph(x0, x1, y + 3.4, 7.6 if small else 10.8, "", False, rf"\frac{{{top}}}{{{low}}}",
                        min(g.top for g in above), max(g.bottom for g in below))  # fmt: skip
            gone = set(map(id, above + below))
        elif below:
            base = _baseline(below)
            new = Glyph(x0, x1, base, 10.8, "", False, rf"\overline{{{_math(below, base, issues)}}}", y, max(g.bottom for g in below))
            gone = set(map(id, below))
        else:
            issues.add("loose_line")
            continue
        glyphs = [g for g in glyphs if id(g) not in gone] + [new]
    return glyphs


def _accents(glyphs: list[Glyph], issues: set[str]) -> list[Glyph]:
    """A small arrow or hat over a letter belongs to that letter."""
    gone = set()
    for g in glyphs:
        if g.text not in ("→", "^"):
            continue
        near = 3 if g.text == "→" else 5
        under = [h for h in glyphs if h.text.isalpha() and not _HINDI.match(h.text) and abs(h.cx - g.cx) < near and 0 <= h.base - g.base < 11 and h.tex is None]
        if not under:
            if g.text == "^":
                issues.add("loose_hat")
                gone.add(id(g))
            continue
        h = min(under, key=lambda h: (abs(h.cx - g.cx), h.base))
        h.tex, h.top = rf"\{'vec' if g.text == '→' else 'hat'}{{{_plain_tex(h.text).strip()}}}", h.base - 9
        gone.add(id(g))
    return [g for g in glyphs if id(g) not in gone]


def _arrows(glyphs: list[Glyph], issues: set[str]) -> list[Glyph]:
    """A reaction arrow is drawn as dashes and an arrow head, with the reagents in small letters above and below it."""
    for head in [g for g in glyphs if g.text == "→" and g.tex is None]:
        gone, x0 = {id(head)}, head.x0
        for d in sorted((g for g in glyphs if g.text in ("-", "−", "–", "—") and abs(g.base - head.base) < 1.5 and g.x1 < head.x1 + 1), key=lambda g: -g.x0):
            if x0 - d.x1 > 1.5:
                break
            gone.add(id(d))
            x0 = d.x0
        near = [g for g in glyphs if x0 - 1 < g.cx < head.x1 + 1 and g.size < 9 and g.text.strip() and g.tex is None and id(g) not in gone]
        over = [g for g in near if 2 < head.base - g.base < 17]
        under = [g for g in near if 2 < g.base - head.base < 12]
        if not over and not under:
            if len(gone) > 1:
                head.tex, head.x0 = r"\longrightarrow ", x0
                glyphs = [g for g in glyphs if g is head or id(g) not in gone]
            continue
        above, below = (_math(gs, _baseline(gs), issues) if gs else "" for gs in (over, under))
        tex = rf"\xrightarrow[{below}]{{{above}}}" if below else rf"\xrightarrow{{{above}}}"
        gone |= set(map(id, over + under))
        glyphs = [g for g in glyphs if id(g) not in gone] + [Glyph(x0, head.x1, head.base, 10.8, "", False, tex, head.base - 14, head.base + 8)]
    return glyphs


def _baseline(glyphs: list[Glyph]) -> float:
    full = [g for g in glyphs if g.size >= FULL] or glyphs
    biggest = max(g.size for g in full)
    return sorted(g.base for g in full if g.size > biggest - 2)[len([g for g in full if g.size > biggest - 2]) // 2]


def _level(g: Glyph, base: float) -> int:
    if g.tex is not None and g.size >= 9:
        return 0
    d = g.base - base
    if g.size >= FULL:
        return 0
    if g.size < 9:
        return -1 if d > 0.9 else 1 if d < -1.6 else 0
    return -1 if d > 2.2 else 1 if d < -2.2 else 0


def _plain_tex(chars: str) -> str:
    out = re.sub(r"[A-Za-z]+(?: +[A-Za-z]+)*", lambda m: rf"\mathrm{{{m.group().replace(' ', chr(92) + ' ')}}}", chars) if chars.isascii() else None
    if out is not None:
        return out.replace("%", r"\%").replace("#", r"\#").replace("&", r"\&")
    return "".join(_TEX.get(p, None) or (_plain_tex(p) if p.isascii() else p) for p in re.findall(r"[ -~]+|[^ -~]", chars))


_FUNCTIONS = re.compile(r"\\mathrm\{(sin|cos|tan|cot|sec|log|ln|cosec)\}")


def _math(glyphs: list[Glyph], base: float, issues: set[str]) -> str:
    """Glyphs around one baseline -> LaTeX."""
    glyphs = sorted((g for g in glyphs if g.text.strip() or g.tex), key=lambda g: g.x0)
    parts: list[tuple[int, str]] = []
    last = None
    for g in glyphs:
        lv = _level(g, base)
        piece = g.tex if g.tex is not None else g.text
        gap = last is not None and g.x0 - last.x1 > 2.2 and lv == 0
        if parts and parts[-1][0] == lv and g.tex is None and not parts[-1][1].startswith("\\") and not gap:
            parts[-1] = lv, parts[-1][1] + piece
        else:
            parts.append((lv, piece))
        last = g
    out, scripts = "", {1: "", -1: ""}

    def flush() -> str:
        done = "".join(f"{sign}{{{scripts[lv]}}}" for lv, sign in ((-1, "_"), (1, "^")) if scripts[lv])
        scripts.update({1: "", -1: ""})
        return ("{}" if done and not out else "") + done

    for lv, piece in parts:
        body = piece if piece.startswith("\\") else _plain_tex(piece)
        if lv:
            scripts[lv] += body.replace("^{\\circ}", "\\circ ")
            continue
        out += flush()
        out += (" " if out and body[:1].isalnum() and out[-1].isalpha() else "") + body
    out += flush()
    out = _FUNCTIONS.sub(lambda m: rf"\{m.group(1)} ", out).strip()
    if r"\frac" in out and all(out.count(a) == out.count(b) for a, b in ("()", "[]")):
        out = re.sub(r"(?<!\\left)([(\[])", r"\\left\1", re.sub(r"(?<!\\right)([)\]])", r"\\right\1", out))
    return out


# ---------------------------------------------------------------- lines


@dataclass
class Line:
    base: float
    glyphs: list[Glyph]

    @property
    def hindi(self) -> bool:
        return any(_HINDI.match(g.text) for g in self.glyphs if g.text)

    @property
    def top(self) -> float:
        return min(g.top for g in self.glyphs)

    @property
    def bottom(self) -> float:
        return max(g.bottom for g in self.glyphs)


def _lines(glyphs: list[Glyph]) -> list[Line]:
    """Baselines come from full-size text. Everything smaller joins the nearest one."""
    bases: list[list[float]] = []
    for b in sorted(g.base for g in glyphs if g.size >= FULL and (g.text.strip() or g.tex)):
        if bases and b - bases[-1][-1] <= 3.2:
            bases[-1].append(b)
        else:
            bases.append([b])
    if not bases:
        bases = [[b] for b in sorted({round(g.base) for g in glyphs if g.text.strip()})]
    middle = [sorted(b)[len(b) // 2] for b in bases]
    out = [Line(b, []) for b in middle]
    for g in glyphs:
        if out:
            # a superscript sits further from its line than a subscript
            min(out, key=lambda ln: abs(g.base - ln.base + (2 if g.size < FULL else 0))).glyphs.append(g)
    return [ln for ln in out if any(g.text.strip() or g.tex for g in ln.glyphs)]


def _open(word: list[Glyph]) -> int:
    """Brackets opened and not closed in this word; negative when they close without being opened."""
    depth = low = 0
    for g in word:
        depth += (g.text in ("(", "[", "{")) - (g.text in (")", "]", "}")) if g.tex is None and g.text else 0
        low = min(low, depth)
    return low or depth


def _text(glyphs: list[Glyph], base: float, issues: set[str]) -> str:
    """One printed line -> text, with `$...$` around every word that holds a script, a fraction or a root."""
    glyphs = sorted(glyphs, key=lambda g: g.x0)
    scripts = [g for g in glyphs if g.text.strip() and _level(g, base)]
    # the file keeps an empty space on the line where a script is printed
    glyphs = [g for g in glyphs if g.tex or g.text.strip() or not any(min(g.x1, h.x1) - max(g.x0, h.x0) > 0.4 * min(g.x1 - g.x0, h.x1 - h.x0) for h in scripts)]
    words: list[list[Glyph]] = [[]]
    for g in glyphs:
        lv = _level(g, base)
        prev = words[-1][-1] if words[-1] else None
        if g.tex is None and not g.text.strip():
            after = next((h for h in glyphs if h.x0 >= g.x0 and (h.text.strip() or h.tex)), None)
            if prev is not None and after is not None and _level(after, base) and after.x0 - prev.x1 < 2.6:
                continue
            if lv == 0:
                words.append([])
            continue
        if prev is not None and lv == 0 and g.x0 - max(h.x1 for h in words[-1]) > (1.3 if _level(prev, base) and g.text.isalpha() else 2.4):
            words.append([])
        words[-1].append(g)
    split = []
    for w in words:
        depth, cur = 0, []
        for k, g in enumerate(w):
            cur.append(g)
            depth += (g.text in ("(", "[", "{")) - (g.text in (")", "]", "}")) if g.tex is None and g.text else 0
            if g.text in (",", ";") and g.tex is None and not depth and _level(g, base) == 0 and k + 1 < len(w) and any(_level(h, base) or h.tex for h in w):
                split.append(cur)
                cur = []
        split.append(cur)
    words = [w for w in split if w]
    i = 0
    while i < len(words):
        if any(g.tex for g in words[i]):
            while i and _open(words[i]) < 0 and len(words[i]) < 40:
                words[i - 1 : i + 1] = [words[i - 1] + words[i]]
                i -= 1
            while i + 1 < len(words) and _open(words[i]) > 0 and len(words[i]) < 40:
                words[i : i + 2] = [words[i] + words[i + 1]]
        i += 1
    out = []
    for w in words:
        if all(_level(g, base) == 0 and g.tex is None for g in w):
            out.append("".join(g.text for g in w))
            continue
        head = tail = ""
        while w and w[-1].tex is None and w[-1].text in ",;:?." and _level(w[-1], base) == 0:
            tail = w.pop().text + tail
        while w and w[0].tex is None and w[0].text in ",;:" and _level(w[0], base) == 0:
            head += w.pop(0).text
        out.append(f"{head}${_math(w, base, issues)}${tail}" if w else head + tail)
    s = " ".join(out)
    if any(g.text == "√" and g.tex is None for g in glyphs):
        issues.add("bare_root")
    return re.sub(r" +", " ", s).strip()


def _join(lines: list[Line], right: float, issues: set[str]) -> str:
    """Wrapped lines are joined with a space. A line that ended early was a deliberate break."""
    out, end = "", None
    for ln in lines:
        t = _text(ln.glyphs, ln.base, issues)
        if not t:
            continue
        ink = sorted((g for g in ln.glyphs if g.text.strip() or g.tex), key=lambda g: g.x0)
        if end is not None:
            word = ink[0].x1
            for a, b in zip(ink, ink[1:], strict=False):
                if b.x0 - a.x1 > 1.2:
                    break
                word = b.x1
            out += " " if end + 3 + word - ink[0].x0 > right - 1 else "\n"
        out += t
        end = max(g.x1 for g in ink)
    return out


# ---------------------------------------------------------------- tables


def _tables(pg: Page) -> list[tuple[float, float, float, float]]:
    """Boxes (x0, y0, x1, y1) of the ruled tables."""
    groups: list[list[float]] = []
    for x, a, b in sorted(pg.posts, key=lambda p: p[1]):
        if groups and a <= groups[-1][3] + 2:
            g = groups[-1]
            g[0], g[1], g[2], g[3] = min(g[0], x), min(g[1], a), max(g[2], x), max(g[3], b)
        else:
            groups.append([x, a, x, b])
    return [tuple(g) for g in groups if g[2] - g[0] > 20]


def _cluster(values: list[float], tol: float = 2.5) -> list[float]:
    out: list[float] = []
    for v in sorted(values):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def _table(box, glyphs: list[Glyph], pg: Page, issues: set[str]) -> str:
    x0, y0, x1, y1 = box
    xs = _cluster([x for x, a, b in pg.posts if y0 - 1 <= a and b <= y1 + 1])
    ys = _cluster([y for y, a, b in pg.bars if y0 - 2 <= y <= y1 + 2 and a >= x0 - 2 and b <= x1 + 3 and any(abs(a - x) < 2.5 for x in xs)])
    rows = []
    for r0, r1 in zip(ys, ys[1:], strict=False):
        cells = []
        mid = (r0 + r1) / 2
        cols = [x for x in xs if any(abs(p[0] - x) < 2.5 and p[1] <= mid <= p[2] for p in pg.posts)]
        for c0, c1 in zip(cols, cols[1:], strict=False):
            gs = [g for g in glyphs if c0 <= g.cx < c1 and r0 - 1 <= (g.top + g.bottom) / 2 < r1]
            bars = [b for b in pg.bars if c0 + 2 < b[1] and b[2] < c1 - 2 and r0 + 2 < b[0] < r1 - 2]
            cells += [""] * (xs.index(c0) - len(cells))  # the cell before this one spans several columns
            cells.append(_join(_lines(_reduce(gs, bars, issues)), 0, issues).replace("\n", " ").replace("|", r"\|"))
        if any(cells):
            rows.append(cells + [""] * (len(xs) - 1 - len(cells)))
    if len(xs) < 2 or len(rows) < 2:
        issues.add("odd_table")
    md = ["| " + " | ".join(r) + " |" for r in rows]
    if md:
        md.insert(1, "|" + " --- |" * len(rows[0]))
    return "\n".join(md)


# ---------------------------------------------------------------- one question


def _markers(lines: list[Line]) -> list[dict[int, tuple[Line, float]]]:
    """Runs of (1) (2) (3) (4), each marker at the edge of one of the four option columns."""
    runs: list[dict[int, tuple[Line, float]]] = []
    for ln in lines:
        gs = sorted((g for g in ln.glyphs if g.tex is None), key=lambda g: g.x0)
        for a, b, c in zip(gs, gs[1:], gs[2:], strict=False):
            if a.text == "(" and c.text == ")" and b.text in "1234" and c.x1 - a.x0 < 18 and any(abs(a.x0 - x) < 2.5 for x in COLUMNS):
                n = int(b.text)
                if n == 1:
                    runs.append({1: (ln, a.x0)})
                elif runs and len(runs[-1]) == n - 1:
                    runs[-1][n] = (ln, a.x0)
    return [r for r in runs if len(r) == 4]


_BOTH = re.compile(r"\bBoth \(?([1-4])\)? & \(?([1-4])\)?")  # an option that names other options, which are lettered here
_ORDINAL = re.compile(r"(\^\{\\mathrm\{(?:th|st|nd|rd)\}\})\s*\\mathrm\{([a-z]+)\}\$")


def _tidy(text: str) -> str:
    text = _ORDINAL.sub(r"\1$ \2", text).rstrip("`")
    return re.sub(r"\bi n\b", "in", re.sub(r"^([MI]) (?=atch |n )", r"\1", text))


def _parse(pieces: list[tuple[int, Page, float, float]], unit: int, number: int) -> BankQuestion:
    """`pieces` are the bands (page index, page, top, bottom) the question covers. A page break is folded away first."""
    issues: set[str] = set()
    pg, back, offset = Page([], [], [], []), [], 0.0
    for idx, p, y0, y1 in pieces:
        d = offset - y0
        pg.glyphs += [replace(g, base=g.base + d, top=g.top + d, bottom=g.bottom + d) for g in p.glyphs if y0 <= g.base <= y1]
        pg.bars += [(y + d, a, b) for y, a, b in p.bars if y0 <= y <= y1]
        pg.posts += [(x, a + d, b + d) for x, a, b in p.posts if y0 <= a <= y1]
        pg.images += [(a, b + d, c, e + d) for a, b, c, e in p.images if y0 - 6 <= b and (b + e) / 2 <= y1]
        back.append((offset, y0, idx))
        offset += y1 - y0

    def place(x0: float, y0: float, x1: float, y1: float) -> tuple[int, tuple[float, float, float, float]]:
        off, start, idx = next(b for b in reversed(back) if y0 >= b[0] - 8 or b is back[0])
        return idx, (x0, y0 - off + start, x1, y1 - off + start)

    boxes = _tables(pg)

    def in_table(x: float, y: float) -> bool:
        return any(b[0] - 1 <= x <= b[2] + 1 and b[1] - 1 <= y <= b[3] + 1 for b in boxes)

    loose = [g for g in pg.glyphs if not in_table(g.cx, (g.top + g.bottom) / 2)]
    bars = [b for b in pg.bars if not in_table((b[1] + b[2]) / 2, b[0])]
    lines = _lines(_reduce(loose, bars, issues))
    hindi_at = min((ln.top for ln in lines if ln.hindi), default=offset)
    for b in boxes:
        if any(_HINDI.match(g.text) for g in pg.glyphs if g.text and in_table(g.cx, g.base) and b[1] <= g.base <= b[3]):
            hindi_at = min(hindi_at, b[1])
    runs = _markers(lines)
    options: dict[str, str] = {}
    figures: list[Figure] = []
    crops: list[tuple[float, float]] = []
    if not runs:
        cut, first_row = hindi_at, hindi_at
    else:
        run = runs[0]
        rows = list(dict.fromkeys(ln.base for ln, _ in run.values()))
        shared = run[1][0].base > hindi_at
        first_row = run[1][0].base
        if shared:  # the Hindi version may start with its own copy of the picture
            stem_pics = sorted((im for im in pg.images if im[3] < hindi_at + 12), key=lambda im: im[1])
            low = max((ln.base for ln in lines if ln.base < hindi_at), default=0)
            for im in stem_pics[1:]:
                if im[1] > low - 6 and any(abs((im[2] - im[0]) / (o[2] - o[0]) - 1) < 0.12 and abs((im[3] - im[1]) / (o[3] - o[1]) - 1) < 0.15 for o in stem_pics if o[3] < im[1] + 4):
                    hindi_at = min(hindi_at, im[1])
        after = [ln.base for ln in lines if ln.base > rows[-1] + 1]
        # where the last option ends: at the Hindi version, at the next marker run or at the end of the question
        end = offset + 1
        if not shared:
            # the Hindi version may start with its own copy of a picture, a table or a formula, at the left edge below the last option
            again = [im[1] for im in pg.images if im[1] > rows[-1] + 2 and im[0] < STEM_X + 8 and im[1] < hindi_at + 12]
            again += [b[1] for b in boxes if b[1] > rows[-1] + 2 and b[0] < STEM_X + 8]
            again += [ln.top for ln in lines if ln.base > rows[-1] + 8 and min(g.x0 for g in ln.glyphs if g.text.strip() or g.tex) < STEM_X + 4]
            hindi_at = min([hindi_at, *again])
            end = min([hindi_at] + [r[1][0].top for r in runs[1:]] + [offset + 1])
        elif len(runs) > 1:
            issues.add("two_option_sets")
        bases = [*rows, end + 9]
        pics = [im for im in pg.images if not in_table((im[0] + im[2]) / 2, (im[1] + im[3]) / 2)]
        tops = []
        for i, r in enumerate(rows):
            row = next(ln for ln in lines if ln.base == r)
            own = [im for im in pics if im[1] - 2 <= r <= im[3] + 3 and (im[0] > STEM_X + 8)]
            above = [ln.top for ln in lines if r - 14 < ln.base < r + 4 and (not i or ln.base > rows[i - 1] + 8) and (ln is row or any(g.tex for g in ln.glyphs))]
            top = min([row.top, *above] + [im[1] for im in own if i or im[3] - im[1] < 150])
            tops.append(top)
        del after
        for n, (ln, x) in run.items():
            i = rows.index(ln.base)
            right = min((x2 for l2, x2 in run.values() if l2 is ln and x2 > x + 5), default=RIGHT + 30)
            lo, hi = tops[i] - 1, (tops[i + 1] if i + 1 < len(tops) else end)
            label = "ABCD"[n - 1]
            mine = []
            for l2 in lines:
                if lo <= l2.base < hi - 1 or l2 is ln:
                    gs = [g for g in l2.glyphs if x - 1 <= g.x0 < right - 1 and not (l2 is ln and g.x1 < x + 14.5)]
                    if gs:
                        mine.append(Line(l2.base, gs))
            options[label] = _join(mine, (right - 8) if right < RIGHT else RIGHT, issues)
            if any(_HINDI.search(m.text or "") for l2 in mine for m in l2.glyphs):
                issues.add("hindi_option")
            for im in pics:
                if x - 2 <= im[0] < right - 2 and lo <= (im[1] + im[3]) / 2 < hi:
                    figures.append(Figure(*place(*im), label))
        del bases
        cut = min(hindi_at, tops[0]) if not shared else hindi_at
        crops.append((tops[0], end) if shared else (0, end))
    stem_bottom = cut
    if not crops or crops[0][0] > 0:
        crops.insert(0, (0, hindi_at))
    # the stem: lines, tables and pictures from top to bottom
    blocks: list[tuple[float, str]] = []
    for b in boxes:
        if b[1] < stem_bottom - 2:
            if any((b[0] <= (im[0] + im[2]) / 2 <= b[2]) and b[1] <= (im[1] + im[3]) / 2 <= b[3] for im in pg.images):
                issues.add("picture_in_table")
            blocks.append((b[1], table := _table(b, [g for g in pg.glyphs if in_table(g.cx, (g.top + g.bottom) / 2) and b[1] - 1 <= (g.top + g.bottom) / 2 <= b[3] + 1], pg, issues)))
            if not runs and all(f"\n| ({n}) |" in table for n in range(1, 5)):
                options = {"ABCD"[n - 1]: f"Row ({n})" for n in range(1, 5)}  # the rows of the table are the options
    for im in sorted(pg.images, key=lambda i: (round(i[1] / 10), i[0])):
        if (im[1] + im[3]) / 2 < stem_bottom - 1 and not in_table((im[0] + im[2]) / 2, (im[1] + im[3]) / 2):
            figures.append(Figure(*place(*im), "stem"))
            blocks.append((im[1], "[[figure]]"))
    blocks.sort(key=lambda b: b[0])
    text, lo = "", -1e9
    stem_lines = [ln for ln in lines if ln.base < stem_bottom and (not runs or ln.base < first_row - 1)]
    for y, body in [*blocks, (1e9, "")]:
        part = _join([ln for ln in stem_lines if lo <= ln.base - 3 < y], RIGHT, issues)
        text += ("\n" if text and part else "") + part + (("\n" if text or part else "") + body if body else "")
        lo = y
    figures.sort(key=lambda f: (f.slot != "stem", f.slot))
    if not options:
        issues.add("options_not_found")
    if any(f[1] + 4 < ln.base < f[3] + 1 and any(g.text.strip() or g.tex for g in ln.glyphs) for ln in stem_lines for f in pg.images if (f[1] + f[3]) / 2 < stem_bottom - 1):
        issues.add("text_beside_picture")
    if any(options.get(f.slot, "").strip() for f in figures):
        issues.add("text_beside_picture")
    for k in "ABCD":
        if options and not options.get(k) and not any(f.slot == k for f in figures):
            issues.add(f"empty_option_{k}")
    if not text.replace("[[figure]]", "").strip():
        issues.add("empty_stem")
    printed = []
    for a, b in crops:
        ink = [ln.bottom for ln in lines if a <= ln.base <= b] + [im[3] for im in pg.images if a - 2 <= (im[1] + im[3]) / 2 <= b] + [t[3] for t in boxes if a - 2 <= t[1] <= b]
        low = min(max(ink, default=b) + 3, max(b - (5 if b == hindi_at else 0), a + 12))
        for i, (off, _, _) in enumerate(back):
            stop = back[i + 1][0] if i + 1 < len(back) else offset + 10
            above = min((im[1] for im in pg.images if im[1] < 0), default=0) if not i else 0  # a picture taller than the first line
            s, e = max(a - (2 if a else 0), off) + (above if a <= 0 else 0), min(low, stop)
            if e - s > 6:
                printed.append(place(STEM_X - 4, s, RIGHT + 5, e))
    text = re.sub(r"(?<=\S) (?=(?:Reason(?: ?\(R\))?|Statement[ -]?(?:II|2)) ?:)", "\n", text)
    text = _tidy(text)
    options = {k: _BOTH.sub(lambda m: f"Both ({'ABCD'[int(m[1]) - 1]}) & ({'ABCD'[int(m[2]) - 1]})", _tidy(v)) for k, v in options.items()}
    return BankQuestion(unit, number, text.strip(), options, pieces[0][0] + 1, printed, figures, sorted(issues))


def parse_book(path: str | Path, filename: str | None = None) -> tuple[list[BankQuestion], list[str]]:
    key = identify(filename or Path(path).name)
    if key is None:
        raise ValueError("This is not one of the question-bank books that can be read")
    units = catalogue()[key]["units"]
    warnings: list[str] = []
    questions: list[BankQuestion] = []
    with pymupdf.open(path) as doc:
        starts = [u[1] - 1 for u in units]
        keys_at = [i for i in range(len(doc)) if "ANSWER KEY" in doc[i].get_text()[:400]]
        pages = {i: _read_page(doc[i]) for i in range(1, len(doc)) if i not in keys_at}
    for n, unit in enumerate(units):
        last = min([s for s in starts if s > starts[n]] + [k for k in keys_at if k > starts[n]])
        heads = [(p, y, q) for p in range(starts[n], last) if p in pages for y, q in pages[p].heads]
        if [q for *_, q in heads] != list(range(1, len(unit[2]) + 1)):
            warnings.append(f"{unit[0]}: the key has {len(unit[2])} answers, found questions {[q for *_, q in heads]}")
        for i, (p, y, q) in enumerate(heads):
            np, ny = heads[i + 1][:2] if i + 1 < len(heads) else (last - 1, BOTTOM + 11)
            pieces = []
            for k in range(p, np + 1):
                a = y - 11 if k == p else TOP
                b = ny - 11 if k == np else BOTTOM
                if k in pages and b - a > 8 and (any(a <= g.base <= b and g.text.strip() for g in pages[k].glyphs) or any(a <= (im[1] + im[3]) / 2 <= b for im in pages[k].images)):
                    pieces.append((k, pages[k], a, b))
            questions.append(_parse(pieces, n, q))
    return questions, warnings
