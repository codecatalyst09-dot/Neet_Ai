"""Rebuild LaTeX from positioned KaTeX glyphs.

The papers were rendered by KaTeX and printed to PDF, so the text stream has maths in a scrambled
order but every glyph keeps an exact position, font and size. KaTeX's layout rules are deterministic
(script sizes are 0.7/0.5 em, fraction bars sit on the math axis), so the original structure can be
recovered geometrically. Anything this module does not fully understand is reported through `issues`,
and the caller then shows the original page crop instead of a possibly wrong formula.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

AXIS = 0.25  # height of the math axis above the baseline, in em


@dataclass(slots=True)
class Glyph:
    x0: float
    x1: float
    base: float
    size: float
    text: str
    font: str
    latex: str | None = None  # set for composites (fractions, roots, ...)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def is_math(self) -> bool:
        return self.latex is not None or self.font.startswith("KaTeX")

    @property
    def top(self) -> float:
        return self.base - 0.72 * self.size

    @property
    def bottom(self) -> float:
        return self.base + 0.2 * self.size


@dataclass(slots=True)
class Shape:
    kind: str  # bar | sqrt | arrow | vec
    x0: float
    y0: float
    x1: float
    y1: float
    arrow: str = "right"

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class Issues:
    items: Counter = field(default_factory=Counter)

    def add(self, name: str) -> None:
        self.items[name] += 1


_ESC = {"%": r"\%", "#": r"\#", "&": r"\&", "_": r"\_", "{": r"\{", "}": r"\}", "$": r"\$"}
_SYM = {
    "−": "-", "∗": "*", "′": "'", "⁡": "", "∣": r"\mid ", "∥": r"\parallel ", "⟶": r"\longrightarrow ",
    "⇌": r"\rightleftharpoons ", "⇋": r"\leftrightharpoons ", "→": r"\rightarrow ", "↑": r"\uparrow ",
    "⇒": r"\Rightarrow ", "≤": r"\leq ", "≥": r"\geq ", "×": r"\times ", "÷": r"\div ", "±": r"\pm ",
    "∘": r"\circ ", "⋅": r"\cdot ", "∝": r"\propto ", "∞": r"\infty ", "≈": r"\approx ", "≃": r"\simeq ",
    "∼": r"\sim ", "≡": r"\equiv ", "≪": r"\ll ", "≫": r"\gg ", "∈": r"\in ", "∩": r"\cap ",
    "⊕": r"\oplus ", "⊖": r"\ominus ", "⊝": r"\circleddash ", "△": r"\triangle ", "◯": r"\bigcirc ",
    "⟨": r"\langle ", "⟩": r"\rangle ", "ℏ": r"\hbar ", "ℓ": r"\ell ", "∮": r"\oint ", "⨁": r"\bigoplus ",
    "…": r"\ldots ", "α": r"\alpha ", "β": r"\beta ", "γ": r"\gamma ", "δ": r"\delta ", "ε": r"\varepsilon ",
    "ϵ": r"\epsilon ", "η": r"\eta ", "θ": r"\theta ", "λ": r"\lambda ", "μ": r"\mu ", "ν": r"\nu ",
    "π": r"\pi ", "ρ": r"\rho ", "σ": r"\sigma ", "τ": r"\tau ", "υ": r"\upsilon ", "χ": r"\chi ",
    "ψ": r"\psi ", "ω": r"\omega ", "ϕ": r"\phi ", "ς": r"\varsigma ", "Δ": r"\Delta ", "Θ": r"\Theta ",
    "Λ": r"\Lambda ", "Π": r"\Pi ", "Φ": r"\Phi ", "Ω": r"\Omega ", "°": r"^{\circ}",
}  # fmt: skip
_ACCENTS = {"ˉ": r"\bar", "˙": r"\dot", "˚": r"\mathring", "^": r"\hat"}
_NEGATABLE = {"=": r"\neq ", r"\rightleftharpoons ": r"\not\rightleftharpoons ", r"\in ": r"\notin ", r"\equiv ": r"\not\equiv ", r"\rightarrow ": r"\nrightarrow "}
_NEGATION = "\ue020"  # KaTeX draws "not equal" as a private-use slash over "="


def _close(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol


def _take(items: list, pred) -> tuple[list, list]:
    yes, no = [], []
    for it in items:
        (yes if pred(it) else no).append(it)
    return yes, no


def _collapse(glyphs: list[Glyph], shapes: list[Shape], issues: Issues) -> list[Glyph]:
    """Replace every fraction, root and arrow by one composite glyph, outermost first."""
    todo = sorted(shapes, key=lambda s: (-round(s.width, 1), s.kind != "bar"))
    glyphs = list(glyphs)
    while todo:
        s = todo.pop(0)
        lo, hi = s.x0 - 0.6, s.x1 + 0.6
        if s.kind == "sqrt":
            inside, glyphs = _take(
                glyphs, lambda g: lo <= g.cx <= hi and g.is_math and s.y0 - 2 <= g.base - 0.25 * g.size <= s.y1 + 2
            )
            sub, todo = _take(todo, lambda t: lo <= t.cx <= hi and s.y0 - 2 <= t.cy <= s.y1 + 2)
            if not inside and not sub:
                issues.add("empty_root")
                continue
            biggest = max((g.size for g in inside), default=8.9)
            index, body = _take(inside, lambda g: g.x1 < s.x0 + 0.75 * biggest and g.size < biggest * 0.62)
            latex = to_latex(body, sub, issues)
            idx = f"[{to_latex(index, [], issues)}]" if index else ""
            flat = _collapse(body, sub, Issues())
            base = _main_base(flat)
            size = max((g.size for g in flat), default=biggest)
            glyphs.append(Glyph(s.x0, s.x1, base, size, "", "", rf"\sqrt{idx}{{{latex}}}"))
            continue

        near = 30.0
        over, glyphs = _take(glyphs, lambda g: lo <= g.cx <= hi and g.is_math and s.y0 - near <= g.base <= s.y0 + 1.2)
        under, glyphs = _take(
            glyphs, lambda g: lo <= g.cx <= hi and g.is_math and s.y1 + 1.2 < g.base <= s.y1 + near
        )
        over_s, todo = _take(todo, lambda t: lo <= t.cx <= hi and s.y0 - near <= t.cy < s.y0)
        under_s, todo = _take(todo, lambda t: lo <= t.cx <= hi and s.y1 < t.cy <= s.y1 + near)
        has_over, has_under = bool(over or over_s), bool(under or under_s)

        if s.kind == "vec":
            if not has_under:
                issues.add("orphan_vec")
            base = _main_base(under) if under else s.y1
            size = max((g.size for g in under), default=12.7)
            glyphs += over  # an unrelated glyph above a \vec belongs to the surroundings
            glyphs.append(Glyph(s.x0, s.x1, base, size, "", "", rf"\vec{{{to_latex(under, under_s, issues)}}}"))
        elif s.kind == "arrow":
            under_big = has_under and max((g.size for g in under), default=0) > 10.4
            if under_big and not has_over:
                base = _main_base(under)
                body = to_latex(under, under_s, issues)
                name = r"\overleftarrow" if s.arrow == "left" else r"\overrightarrow"
                glyphs.append(Glyph(s.x0, s.x1, base, 12.7, "", "", rf"{name}{{{body}}}"))
            else:
                top = to_latex(over, over_s, issues) if has_over else ""
                bot = f"[{to_latex(under, under_s, issues)}]" if has_under else ""
                name = {"left": r"\xleftarrow", "right": r"\xrightarrow"}.get(s.arrow, r"\xrightarrow")
                glyphs.append(Glyph(s.x0, s.x1, s.cy + AXIS * 12.7, 12.7, "", "", rf"{name}{bot}{{{top}}}"))
        elif has_over and has_under:
            top, bot = to_latex(over, over_s, issues), to_latex(under, under_s, issues)
            flat = _collapse(over, over_s, Issues()) + _collapse(under, under_s, Issues())
            inner = max([g.size for g in flat], default=8.9)
            size = inner if inner >= 10.4 else inner / 0.7
            glyphs.append(Glyph(s.x0, s.x1, s.cy + AXIS * size, size, "", "", rf"\frac{{{top}}}{{{bot}}}"))
        elif has_under:
            base, size = _main_base(under), max((g.size for g in under), default=12.7)
            glyphs.append(Glyph(s.x0, s.x1, base, size, "", "", rf"\overline{{{to_latex(under, under_s, issues)}}}"))
        elif has_over:
            base, size = _main_base(over), max((g.size for g in over), default=12.7)
            glyphs.append(Glyph(s.x0, s.x1, base, size, "", "", rf"\underline{{{to_latex(over, over_s, issues)}}}"))
        else:
            issues.add("orphan_bar")
    return glyphs


def _main_base(glyphs: list[Glyph]) -> float:
    if not glyphs:
        return 0.0
    big = max(g.size for g in glyphs)
    c = Counter(round(g.base, 1) for g in glyphs if g.size >= big * 0.93 and "Size" not in g.font)
    return c.most_common(1)[0][0] if c else glyphs[0].base


def _accents(glyphs: list[Glyph], issues: Issues) -> list[Glyph]:
    marks, rest = _take(glyphs, lambda g: g.latex is None and g.text in _ACCENTS and g.font.startswith("KaTeX"))
    for m in marks:
        under = [g for g in rest if g.x0 - 1.5 <= m.cx <= g.x1 + 2.5 and abs(g.base - m.base) < 5]
        if not under:
            issues.add("orphan_accent")
            continue
        t = min(under, key=lambda g: abs(g.cx - m.cx))
        t.latex = rf"{_ACCENTS[m.text]}{{{_atom(t)}}}"
    return rest


_BIG = {"Size1": r"\big", "Size2": r"\Big", "Size3": r"\bigg", "Size4": r"\Bigg"}


def _atom(g: Glyph) -> str:
    if g.latex is not None:
        return g.latex
    if g.text in "()[]|" and (m := next((v for k, v in _BIG.items() if k in g.font), None)):
        return m + g.text
    return _SYM.get(g.text) if g.text in _SYM else _ESC.get(g.text, g.text)


def to_latex(glyphs: list[Glyph], shapes: list[Shape], issues: Issues, base: float | None = None) -> str:
    glyphs = [g for g in glyphs if g.text not in ("\u200b", "\u2060")]
    items = _accents(_collapse(glyphs, shapes, issues), issues)
    if not items:
        return ""
    big = max(g.size for g in items)
    if base is None:
        base = _main_base(items)
    items.sort(key=lambda g: (g.x0, g.base))

    def is_main(g: Glyph) -> bool:
        # composites have an estimated baseline, so they get more slack than real glyphs
        return "Size" in g.font or (g.size >= big * 0.85 and _close(g.base, base, 3.2 if g.latex else 1.3))

    out: list[tuple[str, str]] = []  # (kind, latex) with kind in main|up|text
    i = 0
    while i < len(items):
        g = items[i]
        if is_main(g):
            if g.text == _NEGATION:
                prev = items[i - 1] if i else None
                if prev is not None and prev.latex is None and abs(prev.x0 - g.x0) < 0.6 * g.size and out[-1][1] in _NEGATABLE:
                    out[-1] = ("main", _NEGATABLE[out[-1][1]])
                else:
                    out.append(("neg", ""))
            elif out and out[-1][0] == "neg":
                if _atom(g) in _NEGATABLE:
                    out[-1] = ("main", _NEGATABLE[_atom(g)])
                else:
                    issues.add("orphan_negation")
                    out[-1] = ("main", _atom(g))
            elif g.latex is None and g.font.startswith("KaTeX_Main-B"):
                out.append(("main", rf"\mathbf{{{_atom(g)}}}"))
            elif g.latex is None and "Main-Regular" in g.font and (g.text.isascii() and g.text.isalpha()):
                out.append(("up", g.text))
            elif g.latex is None and g.text in (" ", "\xa0"):
                out.append(("up", " ") if out and out[-1][0] == "up" else ("main", r"\ "))
            else:
                out.append(("main", _atom(g)))
            i += 1
            continue
        # a run of script glyphs up to the next main glyph
        j = i
        while j < len(items) and not is_main(items[j]):
            j += 1
        run = items[i:j]
        if any(r.size >= big * 0.85 for r in run):
            issues.add("multi_baseline")
        sup = [r for r in run if r.base < base - 0.9]
        sub = [r for r in run if r.base >= base - 0.9]
        # a script that sits *before* the glyph it belongs to (mass number of a nuclide) starts a new group
        piece = ""
        if sub:
            piece += f"_{{{to_latex(sub, [], issues)}}}"
        if sup:
            s = to_latex(sup, [], issues)
            s = r"\circ" if s in ("o", r"\mathrm{o}", "0^{}") else s
            piece += "'" * len(s) if s and set(s) == {"'"} else f"^{{{s}}}"
        out.append(("main", ("{}" if not out else "") + piece))
        i = j

    res, buf = [], ""
    for kind, tex in out + [("end", "")]:
        if kind == "up":
            buf += tex
            continue
        if buf:
            res.append(rf"\text{{{buf}}}" if " " in buf.strip() else rf"\mathrm{{{buf.strip()}}}" if buf.strip() else r"\ ")
            buf = ""
        if kind == "neg":
            issues.add("orphan_negation")
        res.append(tex)
    tex = "".join(res)
    while tex.endswith((" ", "\\ ")) or tex.startswith((" ", "\\ ")):
        tex = tex.removesuffix("\\ ").removeprefix("\\ ").strip() if tex.endswith("\\ ") else tex.removeprefix("\\ ").strip()
    return tex
