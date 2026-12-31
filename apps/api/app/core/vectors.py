"""Column types of the pgvector extension. Values travel as text, so no extra package is needed."""

from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.types import UserDefinedType

SPARSE_DIM = 1_000_000_000  # the most that sparsevec allows


class Vector(UserDefinedType):
    """A list of floats. The column has no fixed length, so another embedding model only needs a `reindex`."""

    cache_ok = True

    def get_col_spec(self, **_) -> str:
        return "vector"

    def bind_processor(self, dialect):
        return lambda v: None if v is None else "[" + ",".join(map(repr, map(float, v))) + "]"

    def result_processor(self, dialect, coltype):
        return lambda v: None if v is None else [float(x) for x in v[1:-1].split(",")]


class SparseVector(UserDefinedType):
    """Position (from 1) -> value, for the few positions that are not zero."""

    cache_ok = True

    def get_col_spec(self, **_) -> str:
        return f"sparsevec({SPARSE_DIM})"

    def bind_processor(self, dialect):
        return lambda v: None if v is None else "{" + ",".join(f"{k}:{float(x)!r}" for k, x in sorted(v.items())) + f"}}/{SPARSE_DIM}"

    def result_processor(self, dialect, coltype):
        def read(v):
            return None if v is None else {int(k): float(x) for k, _, x in (p.partition(":") for p in v[1 : v.index("}")].split(",") if p)}

        return read


class _AnySparse(SparseVector):
    def __init__(self, dim: str | None = None):  # reading a table's structure passes the number in brackets
        super().__init__()


ischema_names.setdefault("vector", Vector)
ischema_names.setdefault("sparsevec", _AnySparse)
