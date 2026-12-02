"""Stage 4 — Retrieval (Phase P4).

Rule-first query understanding, metadata-filtered Chroma search, thresholding,
and a high-confidence labeled-fact side-channel.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel

from app.router import QueryPlan, SCHEME_NAMES, parse_query
from config.settings import Settings, get_settings
from pipeline import stage3_embed
from pipeline.artifacts import RetrievedChunk, slugify

# Groww does not expose these valuation ratios in the scheme payload. A prose
# chunk that merely explains the formula must not be mistaken for the value.
NO_DATA_FACT_TYPES = {"pe_ratio", "pb_ratio"}


class RetrievalResult(BaseModel):
    scheme: str | None = None
    scheme_name: str | None = None
    fact_type: str | None = None
    fact_types: list[str] = []
    ambiguous: bool = False
    candidates: list[str] = []
    chunks: list[RetrievedChunk] = []
    coverage_gap: bool = False
    k: int = 5
    threshold: float = 0.42
    embedding_model: str = ""


def build_filter(
    scheme: str | None, fact_type: str | None, settings: Settings | None = None
) -> dict[str, Any] | None:
    """Build a Chroma `where` clause; unresolved slots add no constraint."""
    settings = settings or get_settings()
    conditions: list[dict[str, Any]] = []
    if scheme in SCHEME_NAMES:
        conditions.append({"scheme_name": {"$eq": SCHEME_NAMES[scheme]}})
    if fact_type in settings.fact_types:
        conditions.append({"fact_type": {"$eq": fact_type}})

    if not conditions:
        return None
    if len(conditions) == 1:
        return conditions[0]
    return {"$and": conditions}


def lookup_fact(
    scheme: str | None, fact_type: str | None, settings: Settings | None = None
) -> RetrievedChunk | None:
    """Prepend the labeled fact when both slots are resolved."""
    settings = settings or get_settings()
    if scheme not in SCHEME_NAMES or fact_type not in settings.fact_types:
        return None
    if not settings.facts_path.is_file():
        return None

    records = json.loads(settings.facts_path.read_text(encoding="utf-8"))
    scheme_name = SCHEME_NAMES[scheme]
    slug = next(
        (source.slug for source in settings.sources if source.scheme_name == scheme_name),
        slugify(scheme_name),
    )
    for record in records:
        if record.get("scheme_name") != scheme_name or record.get("fact_type") != fact_type:
            continue
        label = fact_type.replace("_", " ").title()
        return RetrievedChunk(
            chunk_id=f"fact://{slug}#{fact_type}",
            text=f"{label}: {record['value']}",
            source_url=record["source_url"],
            scheme_name=scheme_name,
            score=1.0,
            page_role=scheme,
            section_heading="Labeled Fact",
            fact_type=fact_type,
        )
    return None


def _collection(settings: Settings) -> Any:
    try:
        import chromadb
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise stage3_embed.EmbeddingSetupError(
            "[P4/retrieval] missing dependency — run 'python -m pip install -e \".[embeddings]\"'"
        ) from exc
    try:
        return chromadb.PersistentClient(path=str(settings.chroma_dir)).get_collection(
            settings.chroma_collection
        )
    except Exception as exc:
        raise FileNotFoundError(
            "[P4/retrieval] Chroma collection missing — run 'python -m pipeline embed' first"
        ) from exc


def _query_collection(
    collection: Any,
    query_vector: list[float],
    where: dict[str, Any] | None,
    k: int,
    threshold: float,
) -> list[RetrievedChunk]:
    result = collection.query(
        query_embeddings=[query_vector],
        n_results=k,
        where=where,
        include=["documents", "metadatas", "distances"],
    )
    chunks: list[RetrievedChunk] = []
    for chunk_id, document, metadata, distance in zip(
        result["ids"][0],
        result["documents"][0],
        result["metadatas"][0],
        result["distances"][0],
    ):
        if distance > threshold:
            continue
        chunks.append(
            RetrievedChunk(
                chunk_id=chunk_id,
                text=document,
                source_url=str(metadata.get("source_url", "")),
                scheme_name=str(metadata.get("scheme_name", "")),
                score=round(1.0 - distance, 4),
                page_role=str(metadata.get("page_role", "")),
                section_heading=str(metadata.get("section_heading", "")),
                fact_type=metadata.get("fact_type") or None,
            )
        )
    return chunks


def search(
    query: str,
    scheme: str | None = None,
    fact_type: str | None = None,
    settings: Settings | None = None,
    k: int | None = None,
) -> RetrievalResult:
    """Return ranked chunks plus ambiguity/coverage flags for one question."""
    settings = settings or get_settings()
    top_k = k or settings.top_k
    plan = (
        parse_query(query)
        if scheme is None and fact_type is None
        else QueryPlan(scheme=scheme, fact_type=fact_type)
    )

    fact_types = list(plan.fact_types) or ([plan.fact_type] if plan.fact_type else [])
    result = RetrievalResult(
        scheme=plan.scheme,
        scheme_name=SCHEME_NAMES.get(plan.scheme) if plan.scheme else None,
        fact_type=plan.fact_type,
        fact_types=fact_types,
        ambiguous=plan.ambiguous,
        candidates=plan.candidates,
        coverage_gap=False,
        k=top_k,
        threshold=settings.similarity_threshold,
        embedding_model=settings.embedding_model,
    )
    if plan.ambiguous:
        return result

    collection = _collection(settings)
    query_vector = stage3_embed.embed_one(query, settings)
    # A single fact slot can narrow the vector filter. With several fact slots,
    # filter by scheme only and let the labeled-fact side-channel supply them.
    filter_fact = fact_types[0] if len(fact_types) == 1 else None
    where = build_filter(plan.scheme, filter_fact, settings)
    chunks = _query_collection(
        collection, query_vector, where, top_k, settings.similarity_threshold
    )
    if not chunks and where is not None:
        # A fact_type filter can legitimately match no prose chunk; the labeled
        # fact side-channel may still answer, so retry with the scheme alone.
        chunks = _query_collection(
            collection,
            query_vector,
            build_filter(plan.scheme, None, settings),
            top_k,
            settings.similarity_threshold,
        )

    fact_hits = [
        hit
        for hit in (lookup_fact(plan.scheme, fact_type, settings) for fact_type in fact_types)
        if hit is not None
    ]
    if any(fact_type in NO_DATA_FACT_TYPES for fact_type in fact_types) and not any(
        hit.fact_type in NO_DATA_FACT_TYPES for hit in fact_hits
    ):
        result.chunks = []
        result.coverage_gap = True
        return result
    seen_ids = {hit.chunk_id for hit in fact_hits}
    chunks = fact_hits + [chunk for chunk in chunks if chunk.chunk_id not in seen_ids]

    result.chunks = chunks
    result.coverage_gap = len(chunks) < settings.min_chunks
    return result
