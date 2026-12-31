"""A deterministic stand-in for the language model. It writes valid, distinct questions and can be told to misbehave."""

import itertools
import re

from app.agents import prompts as P
from app.agents.llm import LLMBadOutput, Usage

_serial = itertools.count()  # content is unique across tests; self.n numbers the drafts of one test


class ScriptedLLM:
    model = "scripted-author"
    solver_model = "scripted-solver"

    def __init__(self):
        self.usage, self.n, self.calls = Usage(), itertools.count(), []
        self.answers: dict[str, str] = {}
        self.problems: list[list[P.Problem]] = []  # what each reading of an explanation finds
        self.draft_filter = lambda i, d: d  # change or break draft number i
        self.solver_filter = lambda i, s: s
        self.score_filter = lambda i, s: s
        self.reply = "Force is the rate of change of momentum [1]. It is a vector [99]."
        self.solved = itertools.count()
        self.scored = itertools.count()

    def _draft(self, topic: str) -> P.Draft:
        n, i = next(self.n), next(_serial)
        a, b, c = 3 + i * 7 % 89, 2 + i * 13 % 47, 5 + i * 11 % 61
        right = a * b + c
        # different vocabulary each time, so drafts are not near-duplicates of each other
        things = ["trolley", "crate", "pendulum", "satellite", "piston", "sledge", "drone", "barge", "glider", "kart", "lift", "spindle"]
        places = ["laboratory", "warehouse", "harbour", "desert", "tunnel", "orbit", "quarry", "stadium", "glacier", "runway", "mine", "bridge"]
        stem = (
            f"In a {places[i // 12 % 12]} numbered {i}, a {things[i % 12]} marked K{i * 37 % 991} has a reading of {a} units per step for {b} steps, "
            f"after an initial value of {c} units. What is the final reading, in units?"
        )
        values = [right, right + b, right - c - 1, right + 2 * a + 1]
        k = i % 4
        values = values[-k:] + values[:-k] if k else values
        letters = dict(zip("ABCD", (str(v) for v in values), strict=True))
        answer = next(x for x, v in letters.items() if v == str(right))
        self.answers[stem] = str(right)
        return self.draft_filter(n, P.Draft(stem=stem, options=P.Options(**letters), correct_option=answer,
                                            solution=f"{a} x {b} + {c} = {right}.", topic=topic, arithmetic=f"{a}*{b}+{c}"))  # fmt: skip

    def structured(self, system, user, schema, temperature=0.2, solver=False):
        self.calls.append((schema.__name__, user))
        self.usage.add(100, 50)
        if schema is P.DraftBatch:
            n = int(re.search(r"Write (\d+)", user).group(1))
            topic = re.search(r"Allowed topics: ([^;\n]+)", user).group(1)
            return P.DraftBatch(questions=[self._draft(topic) for _ in range(n)])
        if schema is P.Solved:
            stem = user.split("\n(A)")[0]
            right = self.answers.get(stem)  # text of the right option, wherever it is shown
            ans = next((x for x, v in re.findall(r"^\(([A-D])\) (.*)$", user, re.M) if v == right), "none")
            r = P.Solved(reasoning="worked", answer=ans, arithmetic="", confidence=95)
            return self.solver_filter(next(self.solved), r)
        if schema is P.Scorecard:
            dims = {k: 5 for k in P.Scorecard.model_fields if k != "problems"}
            return self.score_filter(next(self.scored), P.Scorecard(**dims, problems=[]))
        if schema is P.Explanation:
            key = re.search(r"Answer key: ([A-D])", user).group(1)
            return P.Explanation(concept="c", steps="s", why_others_are_wrong="w", my_answer=key, agrees_with_key=True)
        if schema is P.Check:
            return P.Check(checks="all right", options=[], problems=self.problems.pop(0) if self.problems else [])
        raise LLMBadOutput(schema.__name__)

    def text(self, system, messages, temperature=0.3):
        self.calls.append(("text", messages[-1]["content"]))
        self.usage.add(200, 80)
        return self.reply
