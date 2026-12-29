"""Best-effort extraction for uploads that are not in the PYQBox layout, with OCR for scanned pages.

Results are never published directly: questions from here are stored as `pending` for an administrator.
"""

import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import get_settings
from app.core.pdf import pymupdf

_Q = re.compile(r"^\s*(?:Q(?:uestion)?\.?\s*)?(\d{1,3})\s*[.)]\s*(.*)$", re.I)
_OPT = re.compile(r"\(\s*([a-dA-D1-4])\s*\)")
_KEY = re.compile(r"(?<!\d)(\d{1,3})\s*[.):\-]?\s*\(?([a-dA-D1-4])\)?(?![\w.])")
_SUBJECT = re.compile(r"^\s*(physics|chemistry|botany|zoology|biology)\b", re.I)


@dataclass
class PageText:
    number: int
    text: str
    ocr: bool = False


@dataclass
class RawQuestion:
    number: int
    subject: str | None
    stem: str
    options: dict[str, str]
    page: int
    ocr: bool = False
    issues: list[str] = field(default_factory=list)


def _letter(c: str) -> str:
    return "ABCD"[int(c) - 1] if c.isdigit() else c.upper()


def ocr_page(page: "pymupdf.Page") -> str:
    import pytesseract
    from PIL import Image

    s = get_settings()
    default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if s.tesseract_cmd or default.exists():
        pytesseract.pytesseract.tesseract_cmd = s.tesseract_cmd or str(default)
    img = Image.open(io.BytesIO(page.get_pixmap(dpi=250).tobytes("png")))
    return pytesseract.image_to_string(img, lang="eng", timeout=60)


def read_pages(path: Path, on_page=lambda i, n: None) -> tuple[list[PageText], list[str]]:
    doc = pymupdf.open(path)
    pages, warnings = [], []
    for i, page in enumerate(doc):
        text = page.get_text(sort=True)
        used_ocr = False
        if len(text.strip()) < 40 and (page.get_images() or page.get_drawings()):
            if get_settings().ocr_enabled:
                try:
                    text, used_ocr = ocr_page(page), True
                except Exception as e:  # noqa: BLE001 - report the page, keep going
                    warnings.append(f"page {i + 1}: OCR failed ({type(e).__name__}: {str(e)[:120]})")
            else:
                warnings.append(f"page {i + 1}: scanned page skipped, OCR is disabled")
        pages.append(PageText(i + 1, text, used_ocr))
        on_page(i + 1, len(doc))
    return pages, warnings


def extract_questions(pages: list[PageText]) -> list[RawQuestion]:
    out: list[RawQuestion] = []
    subject, cur, expected = None, None, 1

    def flush():
        if cur:
            body = " ".join(cur["lines"])
            marks = list(_OPT.finditer(body))
            seq = next((marks[i : i + 4] for i in range(len(marks) - 4, -1, -1)
                        if [_letter(m.group(1)) for m in marks[i : i + 4]] == list("ABCD")), None)  # fmt: skip
            opts = {}
            if seq:
                ends = [m.start() for m in seq[1:]] + [len(body)]
                opts = {_letter(m.group(1)): body[m.end() : e].strip() for m, e in zip(seq, ends, strict=True)}
            q = RawQuestion(cur["n"], cur["subject"], body[: seq[0].start()].strip() if seq else body, opts, cur["page"], cur["ocr"])
            if not seq:
                q.issues.append("options_not_found")
            elif any(not o for o in opts.values()):
                q.issues.append("empty_option")
            if q.ocr:
                q.issues.append("ocr_text")
            out.append(q)

    for p in pages:
        for line in p.text.splitlines():
            if m := _SUBJECT.match(line):
                if len(line.strip()) < 30:
                    subject = m.group(1).lower()
                    continue
            m = _Q.match(line)
            if m and expected <= int(m.group(1)) <= expected + 3:
                flush()
                expected = int(m.group(1)) + 1
                cur = {"n": int(m.group(1)), "subject": subject, "lines": [m.group(2)], "page": p.number, "ocr": p.ocr}
            elif cur and line.strip():
                cur["lines"].append(line.strip())
    flush()
    return [q for q in out if len(q.stem) > 8]


def parse_answer_key(pages: list[PageText]) -> dict[int, str]:
    text = "\n".join(p.text for p in pages)
    key: dict[int, str] = {}
    for n, a in _KEY.findall(text):
        if 1 <= int(n) <= 300:
            key.setdefault(int(n), _letter(a))
    return key


def chunk_pages(pages: list[PageText], size: int = 900, overlap: int = 150) -> list[tuple[int, str, str]]:
    """Split book pages into passages -> (page, heading, text). Pages stay separate so citations are exact."""
    out, heading = [], ""
    for p in pages:
        paras: list[str] = []
        for line in p.text.splitlines():
            t = re.sub(r"\s+", " ", line).strip()
            if not t:
                continue
            if re.match(r"^(\d+(\.\d+)*\s+)?[A-Z][A-Za-z ,'-]{4,70}$", t) and not t.endswith((".", ",")) and len(t.split()) < 10:
                heading = t
            paras.append(t)
        text = " ".join(paras)
        i = 0
        while i < len(text):
            end = min(i + size, len(text))
            if end < len(text):
                dot = text.rfind(". ", i + size // 2, end)
                end = dot + 1 if dot > 0 else end
            piece = text[i:end].strip()
            if len(piece) > 60:
                out.append((p.number, heading, piece))
            if end >= len(text):
                break
            i = max(end - overlap, i + 1)
    return out
