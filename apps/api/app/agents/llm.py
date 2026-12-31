"""Thin client for any OpenAI-compatible chat endpoint, returning validated Pydantic objects."""

import json
import logging
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.core.places import AI_PLACES
from app.ingestion.textnorm import model_markup

log = logging.getLogger("llm")
T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(Exception):
    """No model is configured or the provider cannot be reached."""


class LLMBadOutput(Exception):
    """The model replied, but not with something usable."""


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0

    def add(self, i: int, o: int) -> None:
        self.tokens_in += i
        self.tokens_out += o


class LLM(Protocol):
    model: str
    solver_model: str
    usage: Usage

    def structured(self, system: str, user: str, schema: type[T], temperature: float = 0.2, solver: bool = False) -> T: ...
    def text(self, system: str, messages: list[dict], temperature: float = 0.3) -> str: ...


_gate: threading.BoundedSemaphore | None = None


def _slots() -> threading.BoundedSemaphore:
    global _gate
    if _gate is None:
        _gate = threading.BoundedSemaphore(get_settings().llm_max_concurrency)
    return _gate


_waiting = 0
_count = threading.Lock()


@contextmanager
def _turn() -> Iterator[None]:
    """One of the LLM_MAX_CONCURRENCY places. When too many wait, the next is told so, and tests keep running for everyone else."""
    global _waiting
    with _count:
        if _waiting >= max(1, AI_PLACES - 2 - get_settings().llm_max_concurrency):  # leaves places to say so, and for saved explanations
            raise LLMUnavailable("Many students are asking the AI right now. Try again in a minute.")
        _waiting += 1
    try:
        _slots().acquire()
    finally:
        with _count:
            _waiting -= 1
    try:
        yield
    finally:
        _slots().release()


def _strict(schema: dict) -> dict:
    """JSON-schema subset accepted by strict structured outputs: closed objects, everything required."""
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            schema["additionalProperties"] = False
            schema["required"] = list(schema.get("properties", {}))
        schema.pop("default", None)
        for v in schema.values():
            if isinstance(v, dict):
                _strict(v)
            elif isinstance(v, list):
                for i in v:
                    _strict(i)
    return schema


MAX_WAIT = 75  # seconds one call may spend waiting for a per-minute limit to clear


def _retry_after(e) -> float | None:
    try:
        return float(e.response.headers["retry-after"])
    except (KeyError, ValueError):
        return None


def _limit_message(wait: float | None) -> str:
    if wait is None:
        return "The AI provider's rate limit or quota was reached"
    m = max(1, round(wait / 60))
    when = f"{m} minute{'s' if m > 1 else ''}" if m < 90 else f"{round(m / 60)} hours"
    return f"The AI provider's rate limit or quota was reached. Try again in about {when}."


class OpenAICompatible:
    def __init__(self, base_url: str, api_key: str, model: str, solver_model: str = "", timeout: float = 90):
        from openai import OpenAI

        self.model, self.solver_model = model, solver_model or model
        self.usage = Usage()
        self._c = OpenAI(base_url=base_url, api_key=api_key or "none", timeout=timeout, max_retries=0)
        # OpenAI's newer models refuse max_tokens; most compatible servers only know max_tokens
        self._cap = {("max_completion_tokens" if "api.openai.com" in base_url else "max_tokens"): get_settings().llm_max_output_tokens}

    def _create(self, **kw):
        """One request. Per-minute limits are waited out; daily ones are reported at once."""
        import openai

        waited, dropped = 0.0, False
        while True:
            try:
                return self._c.chat.completions.create(**kw)
            except openai.RateLimitError as e:
                wait = _retry_after(e)
                if wait is None or waited + wait + 1 > MAX_WAIT:
                    raise LLMUnavailable(_limit_message(wait)) from e
                time.sleep(wait + 1)
                waited += wait + 1
            except (openai.APIConnectionError, openai.InternalServerError):
                if dropped:
                    raise
                dropped = True

    def _call(self, **kw) -> str:
        import openai

        kw |= self._cap
        try:
            with _turn():
                try:
                    r = self._create(**kw)
                except openai.BadRequestError as e:
                    if "json_validate_failed" in str(e) or "Failed to generate JSON" in str(e):
                        raise LLMBadOutput("The model did not return JSON in the requested format") from e
                    # reasoning models accept only their default temperature
                    if "temperature" not in str(e):
                        raise
                    kw.pop("temperature", None)
                    r = self._create(**kw)
        except (openai.AuthenticationError, openai.PermissionDeniedError) as e:
            raise LLMUnavailable("The AI provider rejected the API key") from e
        except openai.NotFoundError as e:
            raise LLMUnavailable(f"The AI provider does not have the model '{kw.get('model')}'") from e
        except (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError) as e:
            raise LLMUnavailable(f"The AI provider did not respond ({type(e).__name__})") from e
        if r.usage:
            self.usage.add(r.usage.prompt_tokens or 0, r.usage.completion_tokens or 0)
        if r.choices[0].finish_reason == "length":
            raise LLMBadOutput("The model's answer was cut off before it finished")
        return (r.choices[0].message.content or "").strip()

    def structured(self, system, user, schema, temperature=0.2, solver=False):
        raw = self._call(
            model=self.solver_model if solver else self.model,
            temperature=temperature,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "strict": True, "schema": _strict(schema.model_json_schema())},
            },
        )
        return parse_json(raw, schema)

    def text(self, system, messages, temperature=0.3):
        out = self._call(model=self.model, temperature=temperature, messages=[{"role": "system", "content": system}, *messages])
        if not out:
            raise LLMBadOutput("The model returned an empty reply")
        return model_markup(out)


def _tidy(value, field: str = ""):
    if isinstance(value, dict):
        return {k: _tidy(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_tidy(v, field) for v in value]
    return model_markup(value) if isinstance(value, str) and field != "arithmetic" else value


def parse_json(raw: str, schema: type[T]) -> T:
    body = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end < 0:
        raise LLMBadOutput("The model did not return JSON")
    body = body[start : end + 1]
    try:
        return schema.model_validate(_tidy(json.loads(_protect_latex(body))))
    except (json.JSONDecodeError, ValidationError) as e:
        raise LLMBadOutput(f"The model's JSON did not match {schema.__name__}: {str(e)[:300]}") from e


# LaTeX commands that start with a letter JSON treats as an escape: \times -> TAB + "imes"
_LATEX = r"times|text|theta|tau|tan|to|frac|forall|beta|bar|big|Big|begin|nu|neq|rho|right|rightarrow|rightleftharpoons|not|nabla"


def _protect_latex(body: str) -> str:
    """Models often write single backslashes inside JSON strings; double them where LaTeX is meant."""
    body = re.sub(rf"(?<!\\)\\(?=(?:{_LATEX})(?![a-z]))", r"\\\\", body)
    return re.sub(r'(?<!\\)\\(?![\\"/bfnrtu])', r"\\\\", body)


def model_config() -> dict:
    """Environment settings, overridden by what an administrator saved."""
    from app.core.db import session_scope
    from app.models import AppSetting

    s = get_settings()
    cfg = {"base_url": s.llm_base_url, "model": s.llm_model, "solver_model": s.llm_solver_model}
    with session_scope() as db:
        row = db.get(AppSetting, "llm")
        if row:
            cfg |= {k: v for k, v in row.value.items() if v and k in cfg}
    if s.ai_scope != "full":
        cfg["solver_model"] = ""  # the accuracy check must measure the model that explains, not a second one
    return cfg


_override: LLM | None = None


def set_llm(llm: LLM | None) -> None:
    """Tests install a scripted model here."""
    global _override
    _override = llm


def is_configured() -> bool:
    if _override is not None:
        return True
    s, cfg = get_settings(), model_config()
    needs_key = "api.openai.com" in cfg["base_url"]
    return bool(cfg["model"] and (s.llm_api_key or not needs_key))


def get_llm() -> LLM:
    if _override is not None:
        return _override
    if not is_configured():
        raise LLMUnavailable("No AI model is configured. Set LLM_MODEL and LLM_API_KEY (see .env.example).")
    s, cfg = get_settings(), model_config()
    return OpenAICompatible(cfg["base_url"], s.llm_api_key, cfg["model"], cfg["solver_model"], s.llm_timeout_seconds)
