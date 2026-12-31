"""Parser for the PYQBox typeset NEET/AIPMT papers in `Question Paper/`.

Every question block has the same anatomy: a `Qn.` heading, the stem, optional tables/figures, four
bold option markers and a "Full solution" link whose URL names the subject and chapter. The answer key
is the last page. The parser relies on that anatomy (fonts, colours, coordinates), never on text order.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from app.core.pdf import pymupdf
from .mathlayout import _ACCENTS, Glyph, Issues, Shape, to_latex
from .textnorm import inner_bullets

PAGE_TOP, PAGE_BOTTOM = 40.0, 798.0  # raw page units; everything below is normalised to 10.5pt body text
BODY = 10.5
INK = 0.2157  # red channel of the body-text colour, used by KaTeX rules
BORDER = 0.8627  # table borders and separators
_ACCENT_CHARS = set(_ACCENTS)
_NAME = re.compile(r"neet-(\d{4})(?:-(.+?))?-question-paper", re.I)


@dataclass
class Figure:
    page: int
    rect: tuple[float, float, float, float]
    slot: str = "stem"  # stem | A | B | C | D


@dataclass
class ParsedQuestion:
    number: int
    subject: str
    chapter_slug: str
    source_url: str | None
    stem: str
    options: dict[str, str]
    answer: str | None
    page: int  # 1-based page of the heading
    crops: list[tuple[int, tuple[float, float, float, float]]] = field(default_factory=list)
    figures: list[Figure] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    @property
    def needs_original(self) -> bool:
        """True when the rebuilt text may be incomplete, so the page crop must be shown."""
        return bool(self.issues)


@dataclass
class ParsedPaper:
    exam: str
    year: int
    paper_code: str
    title: str
    numbering: str  # "paper" | "chapter-grouped"
    marking_note: str
    questions: list[ParsedQuestion]
    warnings: list[str] = field(default_factory=list)


def paper_identity(filename: str) -> tuple[str, int, str]:
    m = _NAME.search(filename)
    if not m:
        raise ValueError(f"Unrecognised paper file name: {filename}")
    year, code = int(m.group(1)), (m.group(2) or "main").lower()
    # AIPMT was renamed NEET-UG in 2013; it returned as AIPMT for 2014 and 2015 phase 1/2 papers.
    exam = "AIPMT" if year < 2013 or year in (2014, 2015) else "NEET"
    return exam, year, code


@dataclass
class _Frame:
    """Column geometry of one paper. Two papers are printed slightly smaller than the rest."""

    scale: float
    left: float
    col2: float
    stem_right: float = 477.0
    col1_right: float = 254.0
    button_x: float = 483.0


@dataclass
class _Page:
    glyphs: list[Glyph]
    shapes: list[Shape]
    vlines: list[tuple[float, float, float]]  # x, y0, y1
    hlines: list[tuple[float, float, float]]  # y, x0, x1
    images: list[tuple[float, float, float, float]]
    links: list[tuple[float, str]]
    unknown: list[tuple[float, float]]
    heads: list[tuple[float, int]]
    sections: list[float] = field(default_factory=list)


def _flags() -> int:
    return (pymupdf.TEXTFLAGS_RAWDICT | pymupdf.TEXT_INHIBIT_SPACES) & ~pymupdf.TEXT_PRESERVE_IMAGES


def _read_page(page: "pymupdf.Page", fr: _Frame) -> _Page:
    k = fr.scale
    out = _Page([], [], [], [], [], [], [], [])
    for block in page.get_text("rawdict", flags=_flags())["blocks"]:
        for line in block.get("lines", []):
            if line["dir"][0] < 0.999:
                continue  # the diagonal watermark
            for s in line["spans"]:
                font, size = s["font"].split("+")[-1], s["size"] / k
                if size < 2 or not s["chars"]:
                    continue
                y = s["chars"][0]["origin"][1]
                if not PAGE_TOP < y < PAGE_BOTTOM:
                    continue
                text = "".join(c["c"] for c in s["chars"])
                if font == "SegoeUIBlack" and 11 < size < 12.5:
                    if m := re.match(r"Q(\d+)\.", text):
                        out.heads.append((y / k, int(m.group(1))))
                    continue
                if font == "SegoeUI-Bold" and round(size, 1) == 8.5 or font == "SegoeUIBlack" or size > 20:
                    continue
                if font == "SegoeUI-Bold" and size > 12.5:
                    out.sections.append(y / k)  # "Chemistry 45"
                if size > 12.5 and font.startswith("SegoeUI") or font == "SegoeUI-Bold" and round(size, 1) == 9.0:
                    continue
                for c in s["chars"]:
                    x0, _, x1, _ = c["bbox"]
                    out.glyphs.append(Glyph(x0 / k, x1 / k, c["origin"][1] / k, size, c["c"], font))

    clips: list[tuple[int, pymupdf.Rect]] = []
    for g in page.get_drawings(extended=True):
        if g["type"] == "clip":
            clips = [c for c in clips if c[0] < g["level"]] + [(g["level"], g["scissor"] / k)]
            continue
        fill = g.get("fill")
        if g["type"] != "f" or not fill:
            continue
        raw_y = g["rect"].y0
        r, sig = g["rect"] / k, "".join(i[0] for i in g["items"])
        if abs(fill[0] - BORDER) < 0.01:
            if r.width < 1.3:
                out.vlines.append((r.x0, r.y0, r.y1))
            elif r.height < 1.3:
                out.hlines.append((r.y0, r.x0, r.x1))
            continue
        if abs(fill[0] - INK) > 0.01 or not PAGE_TOP < raw_y < PAGE_BOTTOM:
            continue
        if sig == "re":
            if r.height < 1.3 and r.width > 1.5:
                out.shapes.append(Shape("bar", r.x0, r.y0, r.x1, r.y1))
            continue
        inner = [c[1] for c in clips if c[0] < g["level"]]
        clip = inner[-1] if inner else r
        if len(sig) == 22:
            out.shapes.append(Shape("vec", clip.x0, r.y0, clip.x1, r.y1))
        elif len(sig) == 27 and r.x0 < 0:
            out.shapes.append(Shape("arrow", clip.x0, r.y0, clip.x1, r.y1))
        elif r.x1 > 2000 and len(sig) in (24, 25, 26) and "l" not in sig[6:7] + sig[:1]:
            out.shapes.append(Shape("sqrt", clip.x0, clip.y0, clip.x1, clip.y1))
        elif len(sig) in (13, 16) and r.width < 1.3:
            mid = (r.y0 + r.y1) / 2
            out.glyphs.append(Glyph(r.x0 - 1, r.x1 + 1, mid + 3.2, 12.7, "|", "KaTeX_Size1-Regular"))
        else:
            out.unknown.append((r.y0, clip.x0))

    for info in page.get_image_info():
        x0, y0, x1, y1 = (v / k for v in info["bbox"])
        if x1 - x0 > 12 and y1 - y0 > 8:
            out.images.append((x0, y0, x1, y1))
    for ln in page.get_links():
        if uri := ln.get("uri"):
            out.links.append((ln["from"].y0 / k, uri))
    out.heads.sort()
    return out


# ---------------------------------------------------------------- text assembly

_LOW = set("acemnorsuvwxz.,;:-−=+<>~·∙ ")
_DEEP = set("gjpqy,;()[]{}|/QJβγμρφχψηςϕ")


def _extent(g: Glyph) -> tuple[float, float]:
    """Tight vertical ink extent; KaTeX line boxes never overlap, so real gaps exist between lines."""
    if g.latex is not None or "Size" in g.font:
        return g.base - 0.8 * g.size, g.base + 0.3 * g.size
    up = 0.47 if g.text in _LOW else 0.7
    down = 0.22 if g.text in _DEEP else 0.02
    return g.base - up * g.size, g.base + down * g.size


def _bar_parts(bar: Shape, glyphs: list[Glyph]) -> tuple[Glyph | None, Glyph | None]:
    col = [g for g in glyphs if g.is_math and bar.x0 - 0.6 <= g.cx <= bar.x1 + 0.6 and g.text != "\u200b"]
    above = [g for g in col if bar.y0 - 9 < g.base <= bar.y0 + 1.2]
    below = [g for g in col if bar.y1 + 1.2 < g.base < bar.y1 + 13.5]
    return (max(above, key=lambda g: g.base, default=None), min(below, key=lambda g: g.base, default=None))


def _anchors(glyphs: list[Glyph], shapes: list[Shape]) -> list[float]:
    """Baselines of the visual lines: prose baselines, plus full-size maths that stands on its own line."""
    prose = _cluster([g.base for g in glyphs if not g.is_math and g.text.strip() and g.size > 8.5], 1.4)
    in_fraction: set[int] = set()
    for s in shapes:
        if s.kind != "bar":
            continue
        up, down = _bar_parts(s, glyphs)
        if not (up and down):
            continue  # an overline, not a fraction
        for ref in (up, down):
            in_fraction |= {id(g) for g in glyphs if s.x0 - 0.6 <= g.cx <= s.x1 + 0.6 and abs(g.base - ref.base) < 1}
    own = [
        g.base for g in glyphs
        if g.is_math and g.size > 10.8 and g.text not in _ACCENT_CHARS and "Size" not in g.font and id(g) not in in_fraction
        and g.text.strip("\u200b ") and all(abs(g.base - p) > 1.4 for p in prose)
    ]  # fmt: skip
    return sorted(prose + _cluster(own, 1.4))


def _boundary(b1: float, b2: float, glyphs, shapes, images=()) -> tuple[float, bool]:
    """Best horizontal cut between two baselines: the middle of the widest empty strip."""
    spans = [_extent(g) for g in glyphs if g.text.strip("\u200b ") or g.latex]
    for s in shapes:
        lo, hi = s.y0, s.y1
        if s.kind == "bar":
            up, down = _bar_parts(s, glyphs)
            lo = min(lo, _extent(up)[0]) if up else lo
            hi = max(hi, _extent(down)[1]) if down else hi
        elif s.kind == "vec":
            hi += 3
        spans.append((lo, hi))
    spans += [(im[1], im[3]) for im in images]
    spans = sorted((a, b) for a, b in spans if b > b1 - 1 and a < b2 + 1)
    best, cur, gaps = None, b1, []
    for a, b in spans:
        if a > cur and a <= b2 and cur < b2:
            gaps.append((a - cur, (a + cur) / 2))
        cur = max(cur, b)
    if gaps:
        best = max(gaps)[1]
        return best, True
    mids = [b1 + (b2 - b1) * k / 20 for k in range(6, 18)]
    return min(mids, key=lambda m: sum(a < m < b for a, b in spans)), False


def _split_lines(glyphs: list[Glyph], shapes: list[Shape], issues: Issues) -> list[tuple[float | None, list[Glyph], list[Shape]]]:
    anchors = _anchors(glyphs, shapes)
    if not anchors:
        # only fractions or roots: let the maths find its own baseline
        return [(None, glyphs, shapes)] if any(g.text.strip("\u200b ") for g in glyphs) else []
    cuts = []
    for b1, b2 in zip(anchors, anchors[1:], strict=False):
        if b2 - b1 < 9.5:
            issues.add("tight_lines")
        cut, clean = _boundary(b1, b2, glyphs, shapes)
        if not clean:
            issues.add("touching_lines")
        cuts.append(cut)
    lines = [(a, [], []) for a in anchors]
    for g in glyphs:
        lines[sum(g.base - 0.3 * g.size > c for c in cuts)][1].append(g)
    for s in shapes:
        lines[sum(s.cy > c for c in cuts)][2].append(s)
    return lines


def _line_text(glyphs: list[Glyph], shapes: list[Shape], issues: Issues, base: float | None) -> str:
    """One visual line -> plain text with `$...$` maths."""
    prose = [g for g in glyphs if not g.is_math]
    maths = [g for g in glyphs if g.is_math]
    prose.sort(key=lambda g: g.x0)
    if base is not None and any(abs(p.base - base) > 1.5 and p.text.strip() for p in prose):
        issues.add("uneven_text_line")
    # maths is contiguous between two prose glyphs
    parts: list[str] = []
    cuts = [(p.x0, p.x1, p.text) for p in prose]
    segs: dict[int, list[Glyph]] = {}
    segsh: dict[int, list[Shape]] = {}

    def slot(x: float) -> int:
        n = 0
        for i, (a, b, _) in enumerate(cuts):
            if (a + b) / 2 <= x:
                n = i + 1
        return n

    for g in maths:
        segs.setdefault(slot(g.cx), []).append(g)
    for s in shapes:
        segsh.setdefault(slot(s.cx), []).append(s)
    for i in range(len(cuts) + 1):
        if i in segs or i in segsh:
            tex = to_latex(segs.get(i, []), segsh.get(i, []), issues, base)
            if tex:
                parts.append(f"${tex}$")
        if i < len(cuts):
            parts.append(cuts[i][2])
    return inner_bullets(re.sub(r"[ \xa0]+", " ", "".join(parts)).replace("$$", "$ $").strip())


def _flow(glyphs: list[Glyph], shapes: list[Shape], right: float, issues: Issues) -> str:
    """Join wrapped lines with spaces, keep deliberate breaks as newlines."""
    lines = _split_lines(glyphs, shapes, issues)
    out = ""
    prev_end = None
    for base, gs, ss in lines:
        text = _line_text(gs, ss, issues, base)
        if not text:
            continue
        gs.sort(key=lambda g: g.x0)
        if prev_end is not None:
            first = next((k for k, g in enumerate(gs) if g.text == " " and k), len(gs))
            word = gs[first - 1].x1 - gs[0].x0
            out += " " if prev_end + 2.9 + word > right - 1.5 else "\n"
        out += text
        prev_end = max(g.x1 for g in gs if g.text.strip() or g.latex) if gs else None
    return re.sub(r" +", " ", out).strip()


def _tables(pg: _Page, y0: float, y1: float) -> list[tuple[float, float, list[float], list[float]]]:
    """Return (top, bottom, column x's, row y's) of each bordered table in the band."""
    v = sorted((a, b, x) for x, a, b in pg.vlines if y0 <= a and b <= y1 + 1)
    groups: list[list] = []
    for a, b, x in v:
        if groups and a <= groups[-1][1] + 1.6:
            groups[-1][1] = max(groups[-1][1], b)
            groups[-1][2].append(x)
        else:
            groups.append([a, b, [x]])
    tables = []
    for a, b, xs in groups:
        # the header row can sit above the first vertical border
        hs = [h for h in pg.hlines if a - 24 <= h[0] <= b + 1.5 and min(xs) - 2 <= h[1] and h[2] <= max(xs) + 2]
        if not hs:
            continue
        ys = _cluster([h[0] for h in hs])
        cols = _cluster(xs)
        tables.append((min(ys[0], a), max(ys[-1], b), cols, ys))
    return tables


def _cluster(vals: list[float], tol: float = 2.0) -> list[float]:
    out: list[float] = []
    for v in sorted(vals):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def _table_text(glyphs, shapes, table, issues: Issues) -> tuple[str, list[Glyph], list[Shape]]:
    top, bottom, cols, rows = table
    left, right = cols[0], cols[-1]
    # a shaded header row has no top border: include text just above the first rule
    head = [g for g in glyphs if left <= g.cx <= right and top - 17 <= g.base < top and g.font == "SegoeUI-Bold" and g.size < 10.4]
    if head:
        rows = [top - 18] + rows
        top -= 18
    inside_g = [g for g in glyphs if left <= g.cx <= right and top <= g.base - 0.25 * g.size <= bottom]
    inside_s = [s for s in shapes if left <= s.cx <= right and top <= s.cy <= bottom]
    ids, sids = {id(g) for g in inside_g}, {id(s) for s in inside_s}
    if len(cols) < 2 or len(rows) < 2:
        issues.add("odd_table")
    md = []
    for r in range(len(rows) - 1):
        cells = []
        for c in range(len(cols) - 1):
            gs = [g for g in inside_g if cols[c] <= g.cx < cols[c + 1] and rows[r] <= g.base - 0.25 * g.size < rows[r + 1]]
            ss = [s for s in inside_s if cols[c] <= s.cx < cols[c + 1] and rows[r] <= s.cy < rows[r + 1]]
            cells.append(_flow(gs, ss, 0, issues).replace("\n", " ").replace("|", r"\|"))
        if any(cells):
            md.append("| " + " | ".join(cells) + " |")
    if md:
        md.insert(1, "|" + " --- |" * (len(cols) - 1))
    return "\n".join(md), [g for g in glyphs if id(g) not in ids], [s for s in shapes if id(s) not in sids]


# ---------------------------------------------------------------- question assembly


def _marker_rows(glyphs: list[Glyph], fr: _Frame) -> list[tuple[str, float, float]]:
    """Find the last run of bold (A) (B) (C) (D) markers -> [(letter, x0, baseline)]."""
    bold = sorted((g for g in glyphs if g.font == "SegoeUI-Bold" and g.size > 10), key=lambda g: (round(g.base), g.x0))
    found = []
    for a, b, c in zip(bold, bold[1:], bold[2:], strict=False):
        if a.text == "(" and c.text == ")" and b.text in "ABCD" and abs(a.base - c.base) < 1:
            if abs(a.x0 - fr.left) < 4 or b.text in "BD":
                found.append((b.text, a.x0, a.base))
    for i in range(len(found) - 4, -1, -1):
        if [f[0] for f in found[i : i + 4]] == ["A", "B", "C", "D"]:
            return found[i : i + 4]
    return []


def _parse_block(fr: _Frame, pages: list[tuple[int, _Page, float, float]]) -> tuple[str, dict, list[Figure], list[str]]:
    issues = Issues()
    if len(pages) > 1:
        # fold a page break: move the continuation below the first part so one coordinate system applies
        issues.items["page_break"] = 0
    glyphs: list[Glyph] = []
    shapes: list[Shape] = []
    images: list[tuple[float, float, float, float]] = []
    back: list[tuple[float, float, int]] = []
    merged = _Page([], [], [], [], [], [], [], [])
    offset = 0.0
    for idx, pg, y0, y1 in pages:
        d = offset - y0
        for g in pg.glyphs:
            if y0 <= g.base <= y1:
                glyphs.append(Glyph(g.x0, g.x1, g.base + d, g.size, g.text, g.font))
        shapes += [Shape(s.kind, s.x0, s.y0 + d, s.x1, s.y1 + d, s.arrow) for s in pg.shapes if y0 <= s.cy <= y1]
        images += [(a, b + d, c, e + d) for a, b, c, e in pg.images if y0 - 2 <= b and e <= y1 + 4]
        merged.vlines += [(x, a + d, b + d) for x, a, b in pg.vlines if y0 <= a and b <= y1 + 1]
        merged.hlines += [(y + d, a, b) for y, a, b in pg.hlines if y0 <= y <= y1 + 1]
        if any(y0 <= u[0] <= y1 for u in pg.unknown):
            issues.add("unknown_shape")
        back.append((offset, y0, idx))
        offset += y1 - y0

    if any(g.is_math and g.size > 13.4 for g in glyphs):
        issues.add("stacked_structure")  # hand-drawn structural formula built from array cells
    markers = _marker_rows(glyphs, fr)
    options: dict[str, str] = {}
    figures: list[Figure] = []

    def page_rect(r):
        for off, y0, idx in reversed(back):
            if r[1] >= off - 2:
                return idx, (r[0], r[1] - off + y0, r[2], r[3] - off + y0)
        return back[0][2], r

    if len(markers) == 4:
        rows = sorted({round(m[2], 1) for m in markers})
        anchors = _anchors(glyphs, shapes)
        tops = []
        for b in rows:
            # option pictures sit below their marker, so any picture that ends above this row is not part of it
            floor = max([a for a in anchors if a < b - 5] + [im[3] for im in images if im[3] < b - 4], default=0.0)
            cut, clean = _boundary(floor, b, glyphs, shapes, images)
            if not clean:
                issues.add("touching_rows")
            tops.append(cut)
        ends = tops[1:] + [offset + 5]
        for letter, mx, mb in markers:
            r = rows.index(round(mb, 1))
            same = [m for m in markers if abs(m[2] - mb) < 1]
            right = min((m[1] for m in same if m[1] > mx + 5), default=fr.button_x + 80)
            limit = right - 11 if right < fr.button_x else fr.stem_right
            gs = [g for g in glyphs if mx - 1 <= g.cx < right - 1 and tops[r] <= g.base - 0.25 * g.size < ends[r]]
            ss = [s for s in shapes if mx - 1 <= s.cx < right - 1 and tops[r] <= s.cy < ends[r]]
            gs = [g for g in gs if not (g.font == "SegoeUI-Bold" and abs(g.base - mb) < 1 and g.x1 <= mx + 16.5)]
            options[letter] = _flow(gs, ss, limit, issues)
            for im in images:
                if mx - 2 <= im[0] < right - 2 and tops[r] - 1 <= (im[1] + im[3]) / 2 < ends[r]:
                    p, rect = page_rect(im)
                    figures.append(Figure(p, rect, letter))
        cut = tops[0]
    else:
        issues.add("options_not_found")
        cut = offset + 5

    sg = [g for g in glyphs if g.base - 0.25 * g.size < cut]
    ss = [s for s in shapes if s.cy < cut]
    blocks: list[tuple[float, str]] = []
    for t in _tables(merged, 0, cut):
        md, sg, ss = _table_text(sg, ss, t, issues)
        if md:
            blocks.append((t[0], md))
    stem_images = sorted((im for im in images if (im[1] + im[3]) / 2 < cut), key=lambda i: (round(i[1] / 10), i[0]))
    for im in stem_images:
        p, rect = page_rect(im)
        figures.append(Figure(p, rect, "stem"))
        blocks.append((im[1], "[[figure]]"))
    blocks.sort()
    text, lo = "", -1e9
    for y, body in blocks + [(1e9, "")]:
        gs = [g for g in sg if lo <= g.base < y]
        sh = [s for s in ss if lo <= s.cy < y]
        part = _flow(gs, sh, fr.stem_right, issues)
        text += ("\n" if text and part else "") + part + (("\n" if text or part else "") + body if body else "")
        lo = y
    # figures are listed in the same order as their placeholders
    figures.sort(key=lambda f: (f.slot != "stem", f.slot))

    for k, v in options.items():
        if not v and not any(f.slot == k for f in figures):
            issues.add(f"empty_option_{k}")
    if not text.replace("[[figure]]", "").strip():
        issues.add("empty_stem")
    return text.strip(), options, figures, [k for k, n in issues.items.items() if n]


# notes the publisher's typesetter left in some 2026 options and questions: "6... wait", "Passage for Questions 137 to 171"
_LEFTOVER = re.compile(r"\s*\.\.\. ?wait\b.*$", re.S)
_LEFTOVER_HEAD = re.compile(r"^Passage for Questions \d+ to \d+\s*")


def _frame(doc: "pymupdf.Document") -> _Frame:
    """Measure body size and option columns from the document itself."""
    sizes: Counter = Counter()
    xs: dict[str, Counter] = {"(A)": Counter(), "(B)": Counter()}
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for s in line["spans"]:
                    if s["font"] == "SegoeUI" and line["dir"][0] > 0.999:
                        sizes[round(s["size"], 2)] += len(s["text"])
                    elif s["font"] == "SegoeUI-Bold" and s["text"][:3] in xs:
                        xs[s["text"][:3]][round(s["bbox"][0], 1)] += 1
    k = sizes.most_common(1)[0][0] / BODY
    k = 1.0 if abs(k - 1) < 0.01 else k
    left, col2 = (xs[m].most_common(1)[0][0] / k for m in ("(A)", "(B)"))
    if k == 1.0:
        return _Frame(k, left, col2)
    width = 595.3 / k - 2 * left
    return _Frame(k, left, col2, left + width - 75.8, col2 - 11, left + width - 69)


def _answer_key(doc: "pymupdf.Document") -> dict[int, str]:
    for page in reversed(doc):
        t = page.get_text()
        if "Answer key" in t:
            return {int(a): b for a, b in re.findall(r"\n(\d+)\n([A-D](?:\s*,\s*[A-D])*|Dropped|Bonus)(?=\n)", t)}
    return {}


def parse_paper(path: str | Path, filename: str | None = None) -> ParsedPaper:
    path = Path(path)
    exam, year, code = paper_identity(filename or path.name)
    doc = pymupdf.open(path)
    first = doc[0].get_text()
    if "PYQBox" not in first:
        raise ValueError("Not a PYQBox-format paper; use the generic parser")
    grouped = "grouped by chapter" in first
    note = next((ln for ln in first.splitlines() if ln.startswith("Marking:")), "")
    key = _answer_key(doc)
    fr = _frame(doc)
    pages = [_read_page(p, fr) for p in doc]
    warnings: list[str] = []

    heads = [(pi, y, n) for pi, pg in enumerate(pages) for y, n in pg.heads]
    questions: list[ParsedQuestion] = []
    for i, (pi, y, n) in enumerate(heads):
        npi, ny = (heads[i + 1][0], heads[i + 1][1]) if i + 1 < len(heads) else (pi, PAGE_BOTTOM / fr.scale)
        spans = []
        start = y + 3.0
        for p in range(pi, npi + 1):
            top = start if p == pi else PAGE_TOP / fr.scale
            end = ny - 12 if p == npi and i + 1 < len(heads) else PAGE_BOTTOM / fr.scale
            if end - top > 6:
                # stop at the separator rule drawn under the question
                rules = [h[0] for h in pages[p].hlines if h[2] - h[1] > 470 and top < h[0] < end]
                if rules:
                    end = rules[0]
                section = [y - 14 for y in pages[p].sections if top < y < end + 14]
                if section:
                    end = min(section)
                    rules = rules or [end]
                has = any(top <= g.base <= end and g.text.strip() for g in pages[p].glyphs) or any(
                    top - 2 <= im[1] <= end for im in pages[p].images
                )
                if has:
                    spans.append((p, pages[p], top, end))
                if rules:
                    break
        if not spans:
            warnings.append(f"Q{n}: empty block")
            continue
        link = next((u for ly, u in pages[pi].links if abs(ly - y) < 16 and "/neet/" in u and f"content=q{n}" in u), None)
        subject, chapter = "", ""
        if link and (m := re.search(r"/neet/([a-z-]+)/([^/]+)/", link)):
            subject, chapter = m.group(1), m.group(2)
        stem, options, figures, issues = _parse_block(fr, spans)
        stem = _LEFTOVER_HEAD.sub("", stem)
        options = {k: _LEFTOVER.sub("", v) for k, v in options.items()}
        crops = []
        for p, pg, a, b in spans:
            ys = [g.bottom + 2 for g in pg.glyphs if a <= g.base <= b] + [im[3] + 2 for im in pg.images if a - 2 <= im[1] <= b]
            rect = (fr.left - 4, a, fr.button_x, min(max(ys), b))
            crops.append((p, tuple(v * fr.scale for v in rect)))
        for f in figures:
            f.rect = tuple(v * fr.scale for v in f.rect)
        questions.append(
            ParsedQuestion(n, subject, chapter, link.split("?")[0] if link else None, stem, options, key.get(n), pi + 1, crops, figures, issues)
        )
    if len(key) != len(questions):
        warnings.append(f"{len(questions)} questions but {len(key)} answers in the key")
    title = next((ln for ln in first.splitlines() if ln.endswith("Question Paper")), path.stem)
    return ParsedPaper(exam, year, code, title, "chapter-grouped" if grouped else "paper", note, questions, warnings)
