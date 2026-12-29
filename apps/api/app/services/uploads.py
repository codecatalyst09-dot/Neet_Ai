"""Receives PDFs from administrators, by upload or from an allowed official website."""

import urllib.robotparser
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.pdf import pymupdf
from app.ingestion.jobs import enqueue
from app.ingestion.pipeline import register_document
from app.models import Document, IngestionJob

MAX_PAGES = 1500
AGENT = "neet-ai-ingest/1.0"


class UploadError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _target() -> Path:
    folder = get_settings().data_dir / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{uuid.uuid4().hex}.pdf"


def _check_pdf(path: Path) -> None:
    with path.open("rb") as f:
        if not f.read(1024).lstrip().startswith(b"%PDF-"):
            raise UploadError("This file is not a PDF", 415)
    try:
        with pymupdf.open(stream=path.read_bytes(), filetype="pdf") as doc:  # a failed open by path keeps the file locked on Windows
            if doc.needs_pass:
                raise UploadError("This PDF is password protected. Upload an unlocked copy.")
            if not 0 < len(doc) <= MAX_PAGES:
                raise UploadError(f"A PDF must have between 1 and {MAX_PAGES} pages")
    except pymupdf.FileDataError as e:
        raise UploadError("This PDF is damaged and cannot be opened") from e


def _too_big() -> UploadError:
    return UploadError(f"The file is larger than {get_settings().max_upload_mb} MB", 413)


def _register(db: Session, path: Path, kind: str, filename: str, fields: dict) -> tuple[Document, IngestionJob | None]:
    subject = fields.pop("subject", None)
    doc, created = register_document(db, path, kind, filename=filename, **{k: v for k, v in fields.items() if v is not None})
    if not created:
        path.unlink(missing_ok=True)  # same content is already stored; `path` is always our own fresh copy
        return doc, None
    if subject:
        doc.meta = doc.meta | {"subject": subject}
    return doc, enqueue(db, doc)


def receive(db: Session, file: UploadFile, kind: str, fields: dict) -> tuple[Document, IngestionJob | None]:
    """Store, check and queue one upload. The job is None when the same file is already in the library."""
    limit, path, size = get_settings().max_upload_mb * 1024 * 1024, _target(), 0
    try:
        with path.open("wb") as out:
            while block := file.file.read(1 << 20):
                size += len(block)
                if size > limit:
                    raise _too_big()
                out.write(block)
        _check_pdf(path)
        name = Path((file.filename or "document.pdf").replace("\\", "/")).name[:200]
        return _register(db, path, kind, name, fields)
    except Exception:
        path.unlink(missing_ok=True)
        raise


def host_allowed(url: str) -> bool:
    u = urlsplit(url)
    allowed = [h.strip().lower() for h in get_settings().url_ingest_hosts.split(",") if h.strip()]
    host = (u.hostname or "").lower()
    return u.scheme == "https" and u.port in (None, 443) and not u.username and any(host == h or host.endswith("." + h) for h in allowed)


def fetch(db: Session, url: str, kind: str, fields: dict, client: httpx.Client | None = None) -> tuple[Document, IngestionJob | None]:
    """Download a public PDF from an allow-listed host, if its robots.txt permits. Redirects are not followed."""
    if not host_allowed(url):
        raise UploadError(f"Only https links on these sites can be ingested: {get_settings().url_ingest_hosts}")
    u, limit, path, size = urlsplit(url), get_settings().max_upload_mb * 1024 * 1024, _target(), 0
    own = client is None
    client = client or httpx.Client(timeout=30, headers={"User-Agent": AGENT})
    try:
        r = client.get(f"https://{u.netloc}/robots.txt")
        if r.status_code in (401, 403) or r.status_code >= 500:
            raise UploadError("This site does not currently allow automated downloads. Download the file yourself and upload it.")
        if r.status_code == 200:
            rp = urllib.robotparser.RobotFileParser()
            rp.parse(r.text.splitlines())
            if not rp.can_fetch(AGENT, url):
                raise UploadError("This site's robots.txt does not allow downloading that file. Download it yourself and upload it.")
        with client.stream("GET", url) as r:
            if r.is_redirect:
                raise UploadError("That link redirects. Use the final address of the PDF.")
            if r.status_code != 200:
                raise UploadError(f"The site answered with status {r.status_code}")
            with path.open("wb") as out:
                for block in r.iter_bytes(1 << 16):
                    size += len(block)
                    if size > limit:
                        raise _too_big()
                    out.write(block)
        _check_pdf(path)
        doc, job = _register(db, path, kind, (Path(u.path).name or "document.pdf")[:200], fields)
        if job:
            doc.meta = doc.meta | {"source_url": url}
        return doc, job
    except httpx.HTTPError as e:
        path.unlink(missing_ok=True)
        raise UploadError(f"The file could not be downloaded ({type(e).__name__})") from e
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        if own:
            client.close()
