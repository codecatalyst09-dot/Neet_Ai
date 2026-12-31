"""Searches the index in PostgreSQL: one meaning vector and one set of BM25 keyword weights for each question or passage.

Both searches compare the query with every row that passes the filters. That is exact, and quick enough for a few tens of
thousands of rows. An approximate vector index would be faster on millions, but it can miss results when filters are strict.
"""

import re
import uuid
import zlib
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import bindparam, func, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.core.vectors import SPARSE_DIM, Vector
from app.ingestion.textnorm import tokens
from app.models import EmbeddingRecord

STOP = set(
    "a an the of to in is are was were be been by on at as for and or with from that this these those which what "
    "it its will would can may following given one two correct incorrect statement statements option options".split()
)
K1, B, AVG_LEN = 1.2, 0.75, 38.0


def _stem(w: str) -> str:
    return re.sub(r"(ies|es|s|ing|ed)$", "", w) if len(w) > 4 else w


def _terms(text_: str) -> list[int]:
    """The words that count, as numbers from 1 to SPARSE_DIM."""
    return [zlib.crc32(_stem(t).encode()) % SPARSE_DIM + 1 for t in tokens(text_) if t not in STOP]


def weights(text_: str) -> dict[int, float]:
    """The half of BM25 that depends on this text alone. How rare each word is gets counted when someone searches."""
    terms = _terms(text_)
    return {t: c * (K1 + 1) / (c + K1 * (1 - B + B * len(terms) / AVG_LEN)) for t, c in Counter(terms).items()}


@dataclass
class Filters:
    kind: str | None = None  # question | passage
    doc_kind: str | None = None  # the kind of document a passage is from
    not_doc_kind: str | None = None
    subject: str | None = None
    chapter_ids: list[int] = field(default_factory=list)
    topic_ids: list[int] = field(default_factory=list)
    year_from: int | None = None
    year_to: int | None = None
    difficulty: str | None = None
    question_type: str | None = None
    syllabus: str | None = None  # only rows eligible under this syllabus version code
    verified: bool | None = None
    origin: str | None = None
    exclude_ids: list[uuid.UUID] = field(default_factory=list)

    def sql(self) -> tuple[str, dict]:
        """Conditions on the row `e`, each starting with "and", and their values."""
        same = {k: v for k in ("kind", "doc_kind", "subject", "difficulty", "question_type", "verified", "origin") if (v := getattr(self, k)) is not None}
        if self.syllabus:
            same["eligible_in"] = [self.syllabus]
        found: list[tuple[str, dict]] = []
        if same:
            found.append(("e.payload @> :same", {"same": same}))
        for name, ids in (("chapter_id", self.chapter_ids), ("topic_id", self.topic_ids)):
            if ids:
                found.append((f"(e.payload->>'{name}')::int = any(:{name})", {name: list(ids)}))
        if self.year_from:
            found.append(("(e.payload->>'year')::int >= :year_from", {"year_from": self.year_from}))
        if self.year_to:
            found.append(("(e.payload->>'year')::int <= :year_to", {"year_to": self.year_to}))
        if self.not_doc_kind:
            found.append(("e.payload->>'doc_kind' is distinct from :not_doc_kind", {"not_doc_kind": self.not_doc_kind}))
        if self.exclude_ids:
            found.append(("e.point_id <> all(:exclude)", {"exclude": list(self.exclude_ids)}))
        return "".join(f" and {c}" for c, _ in found), {k: v for _, values in found for k, v in values.items()}


@dataclass
class Hit:
    id: uuid.UUID
    score: float
    payload: dict


class VectorStore:
    """Works inside the caller's transaction, so the index never disagrees with the questions it describes."""

    def __init__(self, db: Session):
        self.db = db

    def vectors(self, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, list[float]]:
        """The stored meaning vectors of these rows."""
        q = select(EmbeddingRecord.point_id, EmbeddingRecord.embedding).where(
            EmbeddingRecord.point_id.in_(list(ids)), EmbeddingRecord.embedding.is_not(None))  # fmt: skip
        return {i: v for i, v in self.db.execute(q)}

    def _search(self, sql: str, flt: Filters, values: dict, *types) -> list[Hit]:
        where, more = flt.sql()
        q = text(sql.replace("/*filters*/", where))
        if "same" in more:
            types = (*types, bindparam("same", type_=JSONB))
        self.db.flush()
        return [Hit(i, s, p) for i, s, p in self.db.execute(q.bindparams(*types), values | more)]

    def dense(self, vector: list[float], flt: Filters, limit: int) -> list[Hit]:
        return self._search(
            """
            select e.point_id, 1 - (e.embedding <=> cast(:v as vector)), e.payload
            from question_embeddings e
            where e.embedding is not null /*filters*/
            order by e.embedding <=> cast(:v as vector), e.point_id
            limit :n
            """, flt, {"v": vector, "n": limit}, bindparam("v", type_=Vector))  # fmt: skip

    def keyword(self, text_: str, flt: Filters, limit: int) -> list[Hit]:
        words = list(set(_terms(text_)))
        if not words:
            return []
        # `rare` gives each word of the query its BM25 weight: the fewer rows have it, the more it counts
        return self._search(
            f"""
            with rare as materialized (
              select ('{{' || string_agg(w || ':' || ln((n - df + 0.5) / (df + 0.5) + 1), ',') || '}}/{SPARSE_DIM}')::sparsevec as q
              from (select w, (select count(*) from question_embeddings x where x.words @> array[w])::float8 as df
                    from unnest(cast(:words as int[])) as w) as counted,
                   (select count(*)::float8 as n from question_embeddings where words is not null) as everything
            )
            select e.point_id, -(e.terms <#> (select q from rare)), e.payload
            from question_embeddings e
            where e.words && cast(:words as int[]) /*filters*/
            order by e.terms <#> (select q from rare), e.point_id
            limit :n
            """, flt, {"words": words, "n": limit})  # fmt: skip

    def count(self) -> int:
        return self.db.scalar(select(func.count()).select_from(EmbeddingRecord).where(EmbeddingRecord.words.is_not(None))) or 0


def get_store(db: Session) -> VectorStore:
    return VectorStore(db)
