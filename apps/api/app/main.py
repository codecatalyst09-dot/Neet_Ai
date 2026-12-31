"""FastAPI application."""

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.agents.llm import LLMBadOutput, LLMUnavailable
from app.api import admin, ai, auth, mocks, notebook, public, syllabus
from app.core.config import get_settings
from app.core.db import engine, session_scope
from app.core.places import Places
from app.core.security import seed_users
from app.ingestion import jobs
from app.rag.index import fill_gaps
from app.services.accounts import AccountError
from app.services.exam import ExamError, recover_interrupted
from app.services.media import MediaMissing
from app.services.neon_auth import NeonAuthError
from app.services.uploads import UploadError

log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=get_settings().log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for noisy in ("httpx", "httpx2"):
        logging.getLogger(noisy).setLevel("WARNING")
    with session_scope() as db:
        seed_users(db)
    if get_settings().on_vercel:  # several copies run at once there, so one must not end another's work
        yield
        return
    with session_scope() as db:
        fill_gaps(db)
    recover_interrupted()
    jobs.start_worker()
    yield
    jobs.stop_worker()


app = FastAPI(
    title="NEET AI API", version="0.1.0", lifespan=lifespan,
    description="Mock tests, previous-year practice, study assistant and content administration. Sign in at `/api/auth/login`; "
    "the session is an httpOnly cookie, or send the token as a Bearer header.",
    docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None,
)  # fmt: skip
app.add_middleware(
    CORSMiddleware, allow_origins=[get_settings().web_origin], allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["content-type", "authorization"],
)  # fmt: skip


app.add_middleware(Places)


@app.middleware("http")
async def access(request: Request, call_next):
    rid, t = uuid.uuid4().hex[:12], time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("%s %s failed [%s]", request.method, request.url.path, rid)
        response = JSONResponse({"detail": "Something went wrong on our side. Try again.", "request_id": rid}, 500)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    if "cache-control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    log.info("%s %s %s %.0fms [%s]", request.method, request.url.path, response.status_code, (time.perf_counter() - t) * 1000, rid)
    return response


def _reply(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status)


@app.exception_handler(AccountError)
@app.exception_handler(NeonAuthError)
@app.exception_handler(ExamError)
@app.exception_handler(UploadError)
async def domain_error(_: Request, e: AccountError | NeonAuthError | ExamError | UploadError):
    return _reply(e.status, str(e))


@app.exception_handler(LLMUnavailable)
async def no_model(_: Request, e: LLMUnavailable):
    return _reply(503, str(e))


@app.exception_handler(LLMBadOutput)
async def bad_model_output(_: Request, e: LLMBadOutput):
    log.warning("unusable model output: %s", e)
    return _reply(502, "The AI model gave an unusable reply. Try again.")


@app.exception_handler(MediaMissing)
async def no_media(_: Request, e: MediaMissing):
    return _reply(404, str(e))


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, e: RequestValidationError):
    problems = [{"field": ".".join(str(p) for p in x["loc"][1:]), "message": x["msg"].removeprefix("Value error, ")} for x in e.errors()]
    first = problems[0]
    return JSONResponse({"detail": f"{first['field']}: {first['message']}" if first["field"] else first["message"], "errors": problems}, 422)


for r in (public, auth, syllabus, mocks, notebook, ai, admin):
    app.include_router(r.router)


@app.get("/api/health", tags=["health"])
def health() -> JSONResponse:
    checks = {}
    try:
        with engine().connect() as c:
            c.execute(text("select 1"))
        checks["database"] = "ok"
    except Exception:
        log.exception("database check failed")
        checks["database"] = "down"
    try:
        with engine().connect() as c:
            c.execute(text("select payload from question_embeddings where words is not null limit 1"))
        checks["vector_store"] = "ok"
    except Exception:
        log.exception("vector store check failed")
        checks["vector_store"] = "down"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ok" if ok else "degraded", **checks}, 200 if ok else 503)
