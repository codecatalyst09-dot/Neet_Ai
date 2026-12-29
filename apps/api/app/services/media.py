"""Question crops and figures: rendered from the source PDF where it is available, otherwise read from the database."""

import hashlib
import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.pdf import pymupdf
from app.models import Question, StoredPicture


class MediaMissing(Exception):
    pass


def picture_key(sha256: str, boxes: list) -> str:
    return hashlib.sha1(json.dumps([sha256, boxes], sort_keys=True).encode()).hexdigest()


def render(db: Session, q: Question, index: int | None = None) -> tuple[bytes, str]:
    """(picture, media type). index None gives the original question block, otherwise figure number `index`."""
    src = next((s for s in q.sources if s.relation == "extracted_from" and s.document), None)
    if src is None:
        raise MediaMissing("This question has no source document")
    boxes = q.crops if index is None else q.figures[index : index + 1]
    if not boxes:
        raise MediaMissing("No picture is stored for this question")
    key = picture_key(src.document.sha256, boxes)
    s = get_settings()
    cache = s.data_dir / "media" / f"{key}.png"
    if cache.exists():
        return cache.read_bytes(), "image/png"
    path = Path(src.document.storage_path)
    if s.on_vercel or not path.exists():
        if stored := db.get(StoredPicture, key):
            return stored.data, "image/webp"
        raise MediaMissing("The source PDF is not available on this server")
    data = draw(path, boxes)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(cache)
    return data, "image/png"


def draw(path: Path, boxes: list) -> bytes:
    with pymupdf.open(path) as doc:
        pics = [doc[b["page"]].get_pixmap(dpi=170, clip=pymupdf.Rect(b["rect"]) if b["rect"] else None, alpha=False) for b in boxes]
    if len(pics) == 1:
        return pics[0].tobytes("png")
    w, h = max(p.width for p in pics), sum(p.height for p in pics)  # a question that continues on the next page
    with pymupdf.open() as sheet:
        page, y = sheet.new_page(width=w, height=h), 0
        for p in pics:
            page.insert_image(pymupdf.Rect(0, y, p.width, y + p.height), pixmap=p)
            y += p.height
        return page.get_pixmap(alpha=False).tobytes("png")
