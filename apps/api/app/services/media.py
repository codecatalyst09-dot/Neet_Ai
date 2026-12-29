"""Renders question crops and figures from the source PDF on demand, with a disk cache."""

import hashlib
import json
from pathlib import Path

import pymupdf

from app.core.config import get_settings
from app.models import Question


class MediaMissing(Exception):
    pass


def render(q: Question, index: int | None = None) -> Path:
    """index None renders the original question block, otherwise figure number `index`."""
    src = next((s for s in q.sources if s.relation == "extracted_from" and s.document), None)
    if src is None:
        raise MediaMissing("This question has no source document")
    boxes = q.crops if index is None else q.figures[index : index + 1]
    if not boxes:
        raise MediaMissing("No picture is stored for this question")
    key = hashlib.sha1(json.dumps([src.document.sha256, boxes], sort_keys=True).encode()).hexdigest()
    cache = get_settings().data_dir / "media" / f"{key}.png"
    if cache.exists():
        return cache
    path = Path(src.document.storage_path)
    if not path.exists():
        raise MediaMissing("The source PDF is not available on this server")
    cache.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(path) as doc:
        pics = [doc[b["page"]].get_pixmap(dpi=170, clip=pymupdf.Rect(b["rect"]) if b["rect"] else None, alpha=False) for b in boxes]
    if len(pics) == 1:
        data = pics[0].tobytes("png")
    else:  # a question that continues on the next page
        w, h = max(p.width for p in pics), sum(p.height for p in pics)
        with pymupdf.open() as sheet:
            page, y = sheet.new_page(width=w, height=h), 0
            for p in pics:
                page.insert_image(pymupdf.Rect(0, y, p.width, y + p.height), pixmap=p)
                y += p.height
            data = page.get_pixmap(alpha=False).tobytes("png")
    tmp = cache.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(cache)
    return cache
