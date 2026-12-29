"""Deterministic checks for generated questions. None of these trust the model."""

import ast
import math
import operator
import re

from app.ingestion.textnorm import plain

_BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow,
}  # fmt: skip
_FUN = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos,
    "atan": math.atan, "log": math.log, "ln": math.log, "log10": math.log10, "exp": math.exp, "radians": math.radians,
    "abs": abs,
}  # fmt: skip
_CONST = {"pi": math.pi, "e": math.e}


def safe_eval(expr: str) -> float:
    """Evaluate plain arithmetic. Anything else (names, attributes, calls) is refused."""
    expr = expr.strip().replace("^", "**").replace("×", "*").replace("−", "-")
    if len(expr) > 300:
        raise ValueError("expression too long")

    def ev(n: ast.AST) -> float:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and (abs(b) > 200 or abs(a) > 1e60):
                raise ValueError("exponent too large")
            return _BIN[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub | ast.UAdd):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUN and len(n.args) == 1 and not n.keywords:
            return _FUN[n.func.id](ev(n.args[0]))
        if isinstance(n, ast.Name) and n.id in _CONST:
            return _CONST[n.id]
        raise ValueError(f"not allowed: {ast.dump(n)[:60]}")

    v = ev(ast.parse(expr, mode="eval"))
    if isinstance(v, complex) or not math.isfinite(v):
        raise ValueError("result is not a finite real number")
    return float(v)


def option_value(text: str) -> float | None:
    """Leading numeric value of an option: `$3 \\times 10^{8}$ m/s` -> 3e8, `$\\frac{3}{4}$` -> 0.75."""
    t = text.replace("$", "").replace("−", "-").replace("\\,", "").replace("\\ ", " ").replace("~", " ")
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t).strip()
    neg = t.startswith("-")
    t = t.lstrip("+- ")
    val: float | None = None
    if m := re.match(r"\\[dt]?frac\{(\d+(?:\.\d+)?)\}\{(\d+(?:\.\d+)?)\}", t):
        val = float(m.group(1)) / float(m.group(2)) if float(m.group(2)) else None
    elif m := re.match(r"\\sqrt\{(\d+(?:\.\d+)?)\}", t):
        val = math.sqrt(float(m.group(1)))
    elif m := re.match(r"10\^\{?(-?\d+)\}?", t):
        val = 10.0 ** int(m.group(1))
    elif m := re.match(r"(\d+(?:\.\d+)?|\.\d+)(.*)$", t, re.S):
        val, rest = float(m.group(1)), m.group(2).lstrip()
        if e := re.match(r"(?:\\times|x|×|\*|\\cdot)\s*10\s*\^\s*\{?\s*(-?\d+)\s*\}?", rest):
            val *= 10.0 ** int(e.group(1))
        elif s := re.match(r"\\sqrt\{(\d+(?:\.\d+)?)\}", rest):
            val *= math.sqrt(float(s.group(1)))
        elif re.match(r"\\pi\b|π", rest):
            val *= math.pi
        elif f := re.match(r"/\s*(\d+(?:\.\d+)?)\b", rest):
            val = val / float(f.group(1)) if float(f.group(1)) else None
    return None if val is None else (-val if neg else val)


ASKS = re.compile(r"\?|:|_{2,}|\.{3}|…|\b(which|what|find|choose|select|identify|calculate|match|arrange|determine|how|why|when|where|then)\b", re.I)


def check_structure(stem: str, options: dict[str, str], answer: str) -> list[str]:
    p: list[str] = []
    if set(options) != set("ABCD"):
        return ["must have exactly four options A-D"]
    if answer not in options:
        p.append("answer is not one of A-D")
    if any(not o.strip() for o in options.values()):
        p.append("empty option")
    norm = [re.sub(r"\s+", " ", plain(o).lower()).strip(" .") for o in options.values()]
    if len(set(norm)) < 4:
        p.append("two options are the same")
    values = [option_value(o) for o in options.values()]
    if all(v is not None for v in values):
        units = {re.sub(r"[\d.\s/^x×-]|sqrt|pi", "", n) for n in norm}
        if len(units) == 1:
            for i in range(4):
                for j in range(i):
                    if math.isclose(values[i], values[j], rel_tol=1e-6, abs_tol=1e-30):
                        p.append("two options have the same value")
    if len(plain(stem).split()) < 5:
        p.append("question is too short")
    if stem.rstrip().endswith(".") and not ASKS.search(stem):
        p.append("the text states something but asks nothing; end with a question or an incomplete statement")
    if len(stem) > 2500:
        p.append("question is too long")
    if any(re.search(r"\b(all|none) of (the above|these)\b|\bboth [a-d] and [a-d]\b", n) for n in norm):
        p.append("uses an 'all/none of the above' option")
    low = stem.lower()
    if re.search(r"(shown|given) in the (figure|diagram|graph)|figure (below|above)|following (figure|diagram|graph)|\[\[figure", low):
        p.append("refers to a figure that does not exist")
    if re.search(r"\b(correct answer|answer is|option [a-d] is correct)\b", low):
        p.append("question gives away the answer")
    for t in [stem, *options.values()]:
        if t.count("$") % 2 or t.count("{") != t.count("}"):
            p.append("broken LaTeX")
            break
    lengths = sorted(len(n) for n in norm)
    if len(plain(options.get(answer, "")).strip()) > 40 and len(plain(options[answer])) > 2.2 * max(1, lengths[1]):
        p.append("the correct option is much longer than the others")
    return p


def check_numeric(expression: str | None, options: dict[str, str], answer: str) -> tuple[str, str]:
    """Compare the arithmetic behind the answer with the options.

    Returns (state, detail) where state is ok | failed | skipped. 'skipped' means nothing could be computed,
    never that the check passed.
    """
    if not expression or not expression.strip():
        return "skipped", "no arithmetic supplied"
    try:
        v = safe_eval(expression)
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, TypeError, RecursionError, MemoryError) as e:
        return "skipped", f"expression could not be evaluated ({e})"
    vals = {k: option_value(o) for k, o in options.items()}
    target = vals.get(answer)
    if target is None:
        return "skipped", "correct option is not a plain number"

    def err(x: float) -> float:
        return abs(x - v) / max(abs(v), 1e-300) if v else abs(x)

    if err(target) > 0.02:
        return "failed", f"arithmetic gives {v:.6g} but option {answer} is {target:.6g}"
    closer = [k for k, x in vals.items() if k != answer and x is not None and err(x) < err(target)]
    if closer:
        return "failed", f"arithmetic gives {v:.6g}, which is closer to option {closer[0]}"
    return "ok", f"arithmetic gives {v:.6g}"
