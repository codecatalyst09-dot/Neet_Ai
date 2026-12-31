"""Runtime configuration. Every provider is selected here through environment variables."""

import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO = Path(__file__).resolve().parents[4] if len(Path(__file__).resolve().parents) > 4 else Path("/srv")
DEV_PASSWORDS = {"student123", "admin123"}
DEV_SECRET = "dev-only-secret-change-me-please-32b"


# Tests never read .env: they must not reach a real database or spend someone's API credit.
ENV_FILES = None if os.environ.get("APP_ENV") == "test" else (REPO / ".env", ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILES, extra="ignore", env_ignore_empty=True)

    app_env: str = "development"  # development | test | production
    log_level: str = "INFO"
    web_origin: str = "http://localhost:3000"

    # Storage. An empty DATABASE_URL in development starts an embedded PostgreSQL in .local/pg.
    database_url: str = ""
    redis_url: str = ""  # empty: in-process cache and rate limiter
    # Only for `python -m app.cli publish`, which copies this computer's question bank to the hosted database.
    cloud_database_url: str = ""
    data_dir: Path = REPO / ".local"
    model_cache_dir: Path | None = None  # embedding and reranking models; defaults to data_dir/models
    papers_dir: Path = REPO / "Question Paper"
    books_dir: Path = REPO / "Books"  # NCERT chapters as PDF files, in any folder layout
    bank_dir: Path = REPO / "Question Bank"  # the coaching question bank, see ingestion/allen.py
    formulas_dir: Path = REPO / "Formula sheet"  # one PDF per chapter, see ingestion/formulas.py
    syllabus_dir: Path = REPO / "data" / "syllabus"
    syllabus_pdf: Path = REPO / "Syllabus" / "Syllabus.pdf"

    # Accounts made from settings. Everyone else creates their own. In production the shared student exists only if it has a password.
    student_email: str = "student@neet.ai"
    student_password: str = "student123"
    admin_email: str = "admin@neet.ai"
    admin_password: str = "admin123"
    jwt_secret: str = DEV_SECRET
    session_hours: int = 24 * 7

    # Neon Auth: mailed codes, password reset and Google. The website reads the first one too. Empty: accounts with a password only.
    neon_auth_base_url: str = ""
    neon_auth_jwks_url: str = ""  # defaults to the usual place under the address above

    # Any OpenAI-compatible endpoint: OpenAI, Azure, vLLM, Ollama (http://localhost:11434/v1)...
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = ""
    llm_solver_model: str = ""  # defaults to llm_model; a different model gives a more independent check
    llm_timeout_seconds: float = 90
    llm_max_concurrency: int = 4
    llm_max_output_tokens: int = 4000  # stops a model that never finishes its answer

    # "solutions": AI only explains questions a student has already answered. "full" also lets it write questions and chat freely.
    ai_scope: Literal["solutions", "full"] = "solutions"

    # the model must get this share of past questions right before its own questions reach students without review
    min_solver_accuracy: float = Field(default=0.8, ge=0.5, le=1)
    solver_check_size: int = Field(default=30, ge=9, le=200)

    embedding_provider: str = "fastembed"  # fastembed (local ONNX) | openai | stored (vectors already in the index, no model)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"  # empty string disables reranking
    rerank_enabled: bool = True

    # How long a server process may reuse its copy of the question bank when it builds tests. 0 reads it afresh every time.
    bank_cache_seconds: int = Field(default=60, ge=0, le=3600)
    # Server processes sharing the work. uvicorn reads the same variable. With more than one, set REDIS_URL too.
    web_concurrency: int = Field(default=1, ge=1, le=32)
    # A whole school or coaching centre can share one internet address.
    signins_per_address: int = Field(default=1500, ge=10)  # every 5 minutes
    signups_per_address: int = Field(default=1200, ge=10)  # an hour

    max_upload_mb: int = 40
    # URL ingestion is limited to these hosts and their subdomains, and still obeys robots.txt.
    url_ingest_hosts: str = "nta.ac.in,neet.nta.nic.in,nmc.org.in,ncert.nic.in,cdnbbsr.s3waas.gov.in"
    max_generation_retries: int = Field(default=3, ge=0, le=6)
    ocr_enabled: bool = True
    tesseract_cmd: str = ""

    @property
    def on_vercel(self) -> bool:
        """Functions there stop between requests and keep nothing on disk, so background work and imports stay on a computer."""
        return os.environ.get("VERCEL") == "1" and os.environ.get("VERCEL_ENV") != "development"

    @property
    def models_path(self) -> Path:
        return self.model_cache_dir or self.data_dir / "models"

    @property
    def neon_auth_keys(self) -> str:
        return self.neon_auth_jwks_url or self.neon_auth_base_url.rstrip("/") + "/.well-known/jwks.json"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def llm_configured(self) -> bool:
        local = "localhost" in self.llm_base_url or "127.0.0.1" in self.llm_base_url
        return bool(self.llm_model and (self.llm_api_key or local or "api.openai.com" not in self.llm_base_url))

    @model_validator(mode="after")
    def _vercel(self) -> "Settings":
        if self.on_vercel:
            self.app_env = "production"
            self.data_dir = Path(tempfile.gettempdir()) / "neet"  # the only writable folder
            self.rerank_enabled = False
            if "web_origin" not in self.model_fields_set and (host := os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")):
                self.web_origin = f"https://{host}"
            if self.embedding_provider == "fastembed":
                self.embedding_provider = "stored"
            if self.ai_scope == "full":
                raise ValueError("AI_SCOPE=full needs background work, which Vercel does not run")
        return self

    @model_validator(mode="after")
    def _refuse_dev_credentials_in_production(self) -> "Settings":
        if self.is_production:
            if "student_password" not in self.model_fields_set:
                self.student_password = ""  # nobody shares an account unless the server's owner asks for one
            if {self.student_password, self.admin_password} & DEV_PASSWORDS or self.jwt_secret == DEV_SECRET:
                raise ValueError("Set ADMIN_PASSWORD and JWT_SECRET (and STUDENT_PASSWORD, if you want a shared student) before running in production")
            if len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be at least 32 characters")
            if not self.database_url:
                raise ValueError("DATABASE_URL is required in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
