"""Writes docs/API.md from the running code: apps/api/.venv/.../python scripts/api_docs.py"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["APP_ENV"] = "test"
sys.path.insert(0, str(ROOT / "apps/api"))
from app.main import app  # noqa: E402

TITLES = {"public": "Public", "auth": "Sign-in", "syllabus": "Syllabus and papers", "mock tests": "Tests and attempts", "ai": "Assistant and AI", "admin": "Administration", "health": "Health"}
spec = app.openapi()
groups: dict[str, list[str]] = {}
for path, methods in spec["paths"].items():
    for method, op in methods.items():
        tag = (op.get("tags") or ["other"])[0]
        body = op.get("requestBody", {}).get("content", {})
        kind = "JSON" if "application/json" in body else "form" if body else ""
        ref = next(iter(body.values()), {}).get("schema", {}).get("$ref", "").rsplit("/", 1)[-1] if body else ""
        text = (op.get("description") or op["summary"]).split("\n")[0]
        groups.setdefault(tag, []).append(f"| `{method.upper()}` | `{path}` | {f'{kind} `{ref}`' if kind else ''} | {text} |")

out = ["# API", "", "Generated from the code by `scripts/api_docs.py`. The full request and response schemas are at `/api/docs` on a running server.", "",
       "- **Session.** `POST /api/auth/login`, `POST /api/auth/signup` and `POST /api/auth/neon` set an httpOnly cookie. Scripts can send the same token as `Authorization: Bearer <token>`.",
       "- **Access.** `/api/admin/*` and `/api/ai/generate-questions` need an administrator (403 otherwise). `/api/public/*`, `/api/health` and sign-in are open. Everything else needs a signed-in account (401 otherwise), and a student only ever sees their own tests.",
       "- **Errors.** `{\"detail\": \"a sentence that can be shown to a person\"}`. Validation errors (422) add `errors: [{field, message}]`. Every response carries `X-Request-ID`, which also appears in the server log.",
       "- **Lists.** Paged lists take `page` and `size` and return `{items, total, page, size}`.",
       "- **Limits.** Sign-in, uploads, test creation and AI calls are limited. A refused call gets 429 with `Retry-After`.", ""]
for tag, rows in groups.items():
    out += [f"## {TITLES.get(tag, tag)}", "", "| Method | Path | Body | What it does |", "|---|---|---|---|", *rows, ""]
(ROOT / "docs/API.md").write_text("\n".join(out), encoding="utf8")
print(sum(map(len, groups.values())), "endpoints,", list(groups))
