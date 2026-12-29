"""Deterministic labels: question format and a heuristic difficulty.

NTA publishes no difficulty data. The heuristic below is a starting point and is always stored with
difficulty_source='heuristic'; once enough students have answered a question, `analytics.recalibrate`
replaces it with the observed success rate (difficulty_source='observed').
"""

import re

from .textnorm import plain


def question_type(stem: str, options: dict[str, str], has_figure: bool) -> str:
    low = stem.lower()
    if re.search(r"match (the )?(list|column|following)|list[- ]i\b.*list[- ]ii\b|column[- ]i\b.*column[- ]ii\b", low, re.S):
        return "match"
    if "assertion" in low and "reason" in low:
        return "assertion_reason"
    if re.search(r"statement[- ]?i\b.*statement[- ]?ii\b|given below are two statements", low, re.S):
        return "statements"
    if len(re.findall(r"(?m)^\s*\(?(?:[A-E]|[ivx]+|[a-e]|\d)[.)]\s", stem)) >= 3:
        return "statements"
    numeric = sum(bool(re.search(r"\d", plain(o))) for o in options.values())
    if numeric >= 3 and re.search(r"\d", plain(stem)):
        return "numerical"
    return "diagram" if has_figure else "conceptual"


def difficulty(stem: str, options: dict[str, str], qtype: str, subject: str) -> str:
    text = plain(stem)
    words = len(text.split()) + sum(len(plain(o).split()) for o in options.values())
    maths = stem.count("$") // 2 + sum(o.count("$") // 2 for o in options.values())
    score = {"match": 2.0, "assertion_reason": 1.4, "statements": 1.7, "numerical": 1.5, "diagram": 1.0}.get(qtype, 0.0)
    score += min(words / 45, 2.2)
    if subject != "biology":
        score += min(maths / 6, 1.5)
        given = len(re.findall(r"\d+(?:\.\d+)?", text))
        score += 0.5 if given >= 4 else 0
        score -= 0.85
    if re.search(r"incorrect|not correct|\bexcept\b|\bnot\b", stem.lower()):
        score += 0.3
    return "easy" if score < 1.15 else "medium" if score < 2.95 else "hard"
