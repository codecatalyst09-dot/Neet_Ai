"""PyMuPDF, loaded on first use. It is 116 MB and only imports and picture rendering need it, so the Vercel build leaves it out."""

import importlib
from typing import Any


class _Lazy:
    def __getattr__(self, name: str) -> Any:
        return getattr(importlib.import_module("pymupdf"), name)


pymupdf: Any = _Lazy()
