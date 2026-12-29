"""Qdrant collection holding one dense and one BM25 sparse vector per point."""

import atexit
import re
import threading
import uuid
import zlib
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client import models as qm

from app.core.config import get_settings
from app.ingestion.textnorm import tokens

STOP = set(
    "a an the of to in is are was were be been by on at as for and or with from that this these those which what "
    "it its will would can may following given one two correct incorrect statement statements option options".split()
)
K1, B, AVG_LEN = 1.2, 0.75, 38.0


def _stem(w: str) -> str:
    return re.sub(r"(ies|es|s|ing|ed)$", "", w) if len(w) > 4 else w


def sparse(text: str, query: bool = False) -> qm.SparseVector:
    """BM25 term weights; Qdrant applies the IDF half (Modifier.IDF)."""
    terms = [_stem(t) for t in tokens(text) if t not in STOP]
    tf, n = Counter(terms), len(terms)
    acc: dict[int, float] = {}
    for t, c in tf.items():
        w = 1.0 if query else c * (K1 + 1) / (c + K1 * (1 - B + B * n / AVG_LEN))
        acc[zlib.crc32(t.encode())] = w
    return qm.SparseVector(indices=list(acc), values=list(acc.values()))


@dataclass
class Filters:
    kind: str | None = None  # question | passage
    subject: str | None = None
    chapter_ids: list[int] = field(default_factory=list)
    topic_ids: list[int] = field(default_factory=list)
    year_from: int | None = None
    year_to: int | None = None
    difficulty: str | None = None
    question_type: str | None = None
    syllabus: str | None = None  # only points eligible under this syllabus version code
    verified: bool | None = None
    origin: str | None = None
    exclude_ids: list[uuid.UUID] = field(default_factory=list)

    def to_qdrant(self) -> qm.Filter | None:
        must: list = []

        def eq(key, value):
            must.append(qm.FieldCondition(key=key, match=qm.MatchValue(value=value)))

        for key in ("kind", "subject", "difficulty", "question_type", "verified", "origin"):
            if (v := getattr(self, key)) is not None:
                eq(key, v)
        if self.syllabus:
            eq("eligible_in", self.syllabus)
        if self.chapter_ids:
            must.append(qm.FieldCondition(key="chapter_id", match=qm.MatchAny(any=self.chapter_ids)))
        if self.topic_ids:
            must.append(qm.FieldCondition(key="topic_id", match=qm.MatchAny(any=self.topic_ids)))
        if self.year_from or self.year_to:
            must.append(qm.FieldCondition(key="year", range=qm.Range(gte=self.year_from, lte=self.year_to)))
        must_not = [qm.HasIdCondition(has_id=[str(i) for i in self.exclude_ids])] if self.exclude_ids else None
        return qm.Filter(must=must or None, must_not=must_not) if must or must_not else None


@dataclass
class Point:
    id: uuid.UUID
    text: str
    vector: list[float] | None
    payload: dict


@dataclass
class Hit:
    id: uuid.UUID
    score: float
    payload: dict


class VectorStore:
    def __init__(self, client: QdrantClient, collection: str, dim: int):
        self.client, self.collection, self.dim = client, collection, dim
        self._lock = threading.RLock()  # the embedded client is not thread-safe
        self.ensure()

    def ensure(self) -> None:
        with self._lock:
            if self.client.collection_exists(self.collection):
                size = self.client.get_collection(self.collection).config.params.vectors["dense"].size
                if size != self.dim:
                    raise RuntimeError(
                        f"Collection '{self.collection}' has {size}-d vectors but the embedding model gives {self.dim}. "
                        "Set a new QDRANT_COLLECTION and run `python -m app.cli reindex`."
                    )
                return
            self.client.create_collection(
                self.collection,
                vectors_config={"dense": qm.VectorParams(size=self.dim, distance=qm.Distance.COSINE)},
                sparse_vectors_config={"bm25": qm.SparseVectorParams(modifier=qm.Modifier.IDF)},
            )
            if get_settings().qdrant_url:
                K, I, B_ = qm.PayloadSchemaType.KEYWORD, qm.PayloadSchemaType.INTEGER, qm.PayloadSchemaType.BOOL
                for f, t in {
                    "kind": K, "subject": K, "difficulty": K, "question_type": K, "origin": K, "eligible_in": K,
                    "chapter_id": I, "topic_id": I, "year": I, "verified": B_,
                }.items():  # fmt: skip
                    self.client.create_payload_index(self.collection, f, t)

    def upsert(self, points: Iterable[Point]) -> None:
        batch = [
            qm.PointStruct(id=str(p.id), vector=({"dense": p.vector} if p.vector else {}) | {"bm25": sparse(p.text)}, payload=p.payload)
            for p in points
        ]
        with self._lock:
            for i in range(0, len(batch), 256):
                self.client.upsert(self.collection, batch[i : i + 256])

    def vectors(self, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, list[float]]:
        """The stored meaning vectors of these points."""
        ids, out = [str(i) for i in ids], {}
        with self._lock:
            for i in range(0, len(ids), 256):
                for p in self.client.retrieve(self.collection, ids[i : i + 256], with_payload=False, with_vectors=["dense"]):
                    if isinstance(p.vector, dict) and p.vector.get("dense"):
                        out[uuid.UUID(str(p.id))] = p.vector["dense"]
        return out

    def set_payload(self, ids: Iterable[uuid.UUID], payload: dict) -> None:
        with self._lock:
            self.client.set_payload(self.collection, payload, points=[str(i) for i in ids])

    def delete(self, ids: Iterable[uuid.UUID]) -> None:
        ids = [str(i) for i in ids]
        if ids:
            with self._lock:
                self.client.delete(self.collection, qm.PointIdsList(points=ids))

    def _search(self, query, using: str, flt: Filters, limit: int) -> list[Hit]:
        with self._lock:
            r = self.client.query_points(
                self.collection, query=query, using=using, query_filter=flt.to_qdrant(), limit=limit, with_payload=True
            )
        return [Hit(uuid.UUID(str(p.id)), p.score, p.payload or {}) for p in r.points]

    def dense(self, vector: list[float], flt: Filters, limit: int) -> list[Hit]:
        return self._search(vector, "dense", flt, limit)

    def keyword(self, text: str, flt: Filters, limit: int) -> list[Hit]:
        sv = sparse(text, query=True)
        return self._search(sv, "bm25", flt, limit) if sv.indices else []

    def count(self) -> int:
        with self._lock:
            return self.client.count(self.collection).count


def _fast_commits(client: QdrantClient) -> None:
    """The embedded client commits once per point. WAL makes that cheap and stays safe if the process dies."""
    for c in getattr(client._client, "collections", {}).values():
        if (db := getattr(getattr(c, "storage", None), "storage", None)) is not None:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")


@lru_cache
def get_store() -> VectorStore:
    s = get_settings()
    if s.qdrant_url:
        client = QdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key or None, timeout=30)
    elif s.app_env == "test":
        client = QdrantClient(":memory:")
    else:
        path = s.data_dir / "qdrant"
        path.mkdir(parents=True, exist_ok=True)
        client = QdrantClient(path=str(path), force_disable_check_same_thread=True)
        atexit.register(client.close)
        store = VectorStore(client, s.qdrant_collection, s.embedding_dim)
        _fast_commits(client)
        return store
    return VectorStore(client, s.qdrant_collection, s.embedding_dim)
