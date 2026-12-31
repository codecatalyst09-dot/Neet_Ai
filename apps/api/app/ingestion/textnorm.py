"""Plain-text views of questions, used for search, hashing and duplicate detection."""

import hashlib
import re

_CMD = re.compile(r"\\(?:mathrm|text|mathbf|overline|underline|vec|hat|bar|dot|frac|sqrt|big|Big|bigg|overrightarrow)\b")
_WORDS = {
    r"\rightleftharpoons": " equilibrium ", r"\rightarrow": " gives ", r"\longrightarrow": " gives ",
    r"\xrightarrow": " gives ", r"\times": " x ", r"\neq": " not equal ", r"\circ": " degree ",
}  # fmt: skip


def plain(text: str) -> str:
    """Readable text without LaTeX markup: `$\\mathrm{H}_{2}\\mathrm{O}$` -> `H2O`."""
    t = text.replace("[[figure]]", " ")
    for k, v in _WORDS.items():
        t = t.replace(k, v)
    t = re.sub(r"\\(?:mathrm|text|mathbf)\s*(?=\{)", "", t)
    t = re.sub(r"([_^])\s*\{([^{}]*)\}", r"\1\2", t)  # so that only fraction arguments still meet as }{
    t = _CMD.sub(" " if "frac" in t else "", t)
    t = re.sub(r"\\([a-zA-Z]+)", r"\1", t)
    t = re.sub(r"\}\s*\{", "/", t)
    t = re.sub(r"[${}^_\\|]|---", "", t)
    return re.sub(r"\s+", " ", t).strip()


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z]+|\d+(?:\.\d+)?|[α-ω]", plain(text).lower())


def content_hash(stem: str, options: dict[str, str]) -> str:
    body = " ".join(tokens(stem)) + "||" + "|".join(sorted(" ".join(tokens(o)) for o in options.values()))
    return hashlib.sha1(body.encode()).hexdigest()


def shingles(stem: str, options: dict[str, str]) -> frozenset[str]:
    t = tokens(stem)
    grams = {" ".join(t[i : i + 2]) for i in range(max(1, len(t) - 1))}
    return frozenset(grams | {"o:" + " ".join(tokens(o)) for o in options.values() if o})


def jaccard(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    n = len(a & b)
    return n / (len(a) + len(b) - n)


def paper_name(exam: str | None, year: int | None, code: str | None) -> str:
    """'NEET', 2026, 're-exam' -> 'NEET 2026 re-exam'; places keep their capital."""
    if code in (None, "", "main"):
        return f"{exam} {year}"
    words = "re-exam" if code == "re-exam" else code.replace("-", " ")
    return f"{exam} {year} {words if re.match('re-|phase|mains|screening', code) else words.title()}"


def inner_bullets(line: str) -> str:
    """PYQBox prints a hyphen after a formula as a list bullet: `$\\beta$• glycosidic` is `$\\beta$-glycosidic`."""
    line = re.sub(r"(?<=[$\d])• ?(?=[a-z])", "-", line)
    return re.sub(r"(?<=\S) ?• ?", " - ", line)


_MATH = re.compile(r"(\$\$.+?\$\$|\$(?:\\.|[^$\\\n])+\$)", re.S)


_BARE = re.compile(r"[^\s$]*[_^]\{[^\s$]*")


def _in_dollars(m: re.Match) -> str:
    """A formula that the model left outside the dollar signs, such as Mg^{2+}, without the punctuation around it."""
    head, body, tail = "", m[0], ""
    while body and (body[-1] in ".,;:!?*" or body[-1] in ")]" and body.count(body[-1]) > body.count("(["[body[-1] == "]"])):
        body, tail = body[:-1], body[-1] + tail
    while body and (body[0] in "*," or body[0] in "([" and body.count(body[0]) > body.count(")]"[body[0] == "["])):
        head, body = head + body[0], body[1:]
    return f"{head}${body}${tail}" if body else m[0]


def model_markup(text: str) -> str:
    """Models mark up maths, sources and line breaks in their own ways. Bring them to the one form the web app shows."""
    text = re.sub(r"\\\[(.+?)\\\]", lambda m: f"$${m[1]}$$", text, flags=re.S)
    text = re.sub(r"\\\((.+?)\\\)", lambda m: f"${m[1].strip()}$", text, flags=re.S)
    text = re.sub(r"【\s*(\d+(?:\s*,\s*\d+)*)[^】]*】", r"[\1]", text)
    out = []
    for i, part in enumerate(_MATH.split(text)):
        if i % 2:  # maths stays as written, on one line
            out.append(re.sub(r"\s*\n\s*", " ", part).replace("$$ ", "$$").replace(" $$", "$$"))
            continue
        part = re.sub(r"\\n(?!(?:u|e|eq|ot|i|abla|earrow|warrow)\b)", "\n", part)  # a line break that was escaped twice
        part = re.sub(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", part)  # *italics*
        part = _BARE.sub(_in_dollars, part)
        out.append(re.sub(r"^\s*(?:-{3,}|\*{3,})\s*$", "", part, flags=re.M))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", "".join(out))).strip()
