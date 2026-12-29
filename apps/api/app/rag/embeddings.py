"""Dense embeddings and rerankers behind small interfaces, chosen by configuration."""

import hashlib
import sqlite3
import threading
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np

from app.core.config import get_settings


class Embedder(Protocol):
    name: str
    dim: int

    def documents(self, texts: Sequence[str]) -> list[list[float]]: ...
    def query(self, text: str) -> list[float]: ...


class _VectorCache:
    """Text hash -> vector, so re-ingesting a paper does not embed unchanged questions again."""

    def __init__(self, path: Path, model: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self._db.execute("CREATE TABLE IF NOT EXISTS v (k TEXT PRIMARY KEY, x BLOB) WITHOUT ROWID")
        self._model, self._lock = model, threading.Lock()

    def key(self, text: str) -> str:
        return hashlib.sha1(f"{self._model}|{text}".encode()).hexdigest()

    def get(self, keys: list[str]) -> dict[str, list[float]]:
        out = {}
        with self._lock:
            for i in range(0, len(keys), 500):
                part = keys[i : i + 500]
                rows = self._db.execute(f"SELECT k, x FROM v WHERE k IN ({','.join('?' * len(part))})", part)
                out |= {k: np.frombuffer(x, dtype=np.float32).tolist() for k, x in rows}
        return out

    def put(self, items: dict[str, np.ndarray]) -> None:
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO v VALUES (?, ?)", [(k, np.asarray(v, np.float32).tobytes()) for k, v in items.items()]
            )


class FastEmbedder:
    def __init__(self, model: str, dim: int, cache: str):
        from fastembed import TextEmbedding

        self.name, self.dim = model, dim
        self._m = TextEmbedding(model, cache_dir=cache)
        self._cache = _VectorCache(Path(cache).parent / "vectors.sqlite", model)

    def documents(self, texts):
        texts = [t[:1600] for t in texts]
        keys = [self._cache.key(t) for t in texts]
        known = self._cache.get(keys)
        todo = {k: t for k, t in zip(keys, texts, strict=True) if k not in known}
        items = list(todo.items())
        for i in range(0, len(items), 256):
            part = items[i : i + 256]
            fresh = {k: v for (k, _), v in zip(part, self._m.embed([t for _, t in part], batch_size=64), strict=True)}
            self._cache.put(fresh)
            known |= {k: v.tolist() for k, v in fresh.items()}
        return [known[k] for k in keys]

    def query(self, text):
        return next(iter(self._m.query_embed(text[:1600]))).tolist()


class OpenAIEmbedder:
    def __init__(self, model: str, dim: int, base_url: str, key: str):
        from openai import OpenAI

        self.name, self.dim = model, dim
        self._c = OpenAI(base_url=base_url, api_key=key or "none", max_retries=3, timeout=60)

    def documents(self, texts):
        out: list[list[float]] = []
        for i in range(0, len(texts), 128):
            r = self._c.embeddings.create(model=self.name, input=[t[:6000] for t in texts[i : i + 128]])
            out += [d.embedding for d in r.data]
        return out

    def query(self, text):
        return self.documents([text])[0]


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    if s.embedding_provider == "stored":
        raise RuntimeError("EMBEDDING_PROVIDER=stored only reads vectors that are already in the index. Run this on a computer with the model.")
    if s.embedding_provider == "openai":
        return OpenAIEmbedder(s.embedding_model, s.embedding_dim, s.llm_base_url, s.llm_api_key)
    return FastEmbedder(s.embedding_model, s.embedding_dim, str(s.models_path))


@lru_cache
def get_reranker():
    s = get_settings()
    if not (s.rerank_enabled and s.reranker_model):
        return None
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    return TextCrossEncoder(s.reranker_model, cache_dir=str(s.models_path))
