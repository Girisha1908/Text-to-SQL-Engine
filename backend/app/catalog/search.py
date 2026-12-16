"""Search the approved catalog by meaning (pgvector cosine similarity)."""

from typing import Protocol

from sqlalchemy import Engine, text

from app.catalog.models import CatalogEntry, embedding_text
from app.catalog.store import _entry

TOP_K = 8


class Embedder(Protocol):
    def embed(self, texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]: ...


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def embed_missing(engine: Engine, dataset: str, embedder: Embedder) -> int:
    """Embed approved terms that have no embedding yet (new or changed since the last sync), in batches."""
    cols = "name, synonyms, description, table_name, column_name, sql_expression, is_ambiguous, readings, source"
    with engine.connect() as conn:
        rows = conn.execute(text(f"SELECT {cols} FROM catalog.business_terms "
                                 "WHERE dataset = :d AND embedding IS NULL ORDER BY name"),
                            {"d": dataset}).mappings().all()
    if not rows:
        return 0
    entries = [_entry(r) for r in rows]
    vectors = embedder.embed([embedding_text(e) for e in entries], "RETRIEVAL_DOCUMENT")
    with engine.begin() as conn:
        conn.execute(text("UPDATE catalog.business_terms SET embedding = CAST(:v AS public.vector) "
                          "WHERE dataset = :d AND name = :n"),
                     [{"v": _vec(v), "d": dataset, "n": e.name} for e, v in zip(entries, vectors, strict=True)])
    return len(entries)


def nearest(engine: Engine, dataset: str, query_vector: list[float], k: int = TOP_K) -> list[tuple[CatalogEntry, float]]:
    """The k approved terms closest in meaning to the query, with cosine similarity."""
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT name, synonyms, description, table_name, column_name, sql_expression, is_ambiguous, readings, "
            "source, 1 - (embedding OPERATOR(public.<=>) CAST(:q AS public.vector)) AS similarity "
            "FROM catalog.business_terms WHERE dataset = :d AND embedding IS NOT NULL "
            "ORDER BY embedding OPERATOR(public.<=>) CAST(:q AS public.vector) LIMIT :k"),
            {"q": _vec(query_vector), "d": dataset, "k": int(k)}).mappings().all()
    return [(_entry(r), round(float(r["similarity"]), 4)) for r in rows]
