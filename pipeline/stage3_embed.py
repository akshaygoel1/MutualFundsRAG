"""Stage 3 — Embedding (Phase P3).

Embed prefixed chunk text with all-MiniLM-L6-v2 into a persistent Chroma
collection, and write the structured fact side-channel consumed by P4-P6.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from config.settings import Settings, get_settings
from pipeline.artifacts import FactRecord, read_jsonl, write_json

NORMALIZATION = "l2"


class EmbeddingSetupError(RuntimeError):
    """Raised when the optional P3 dependencies are unavailable."""


def config_hash(settings: Settings) -> str:
    """Fingerprint every setting that changes vector meaning or chunk layout."""
    payload = {
        "embedding_model": settings.embedding_model,
        "dim": settings.embedding_dim,
        "normalization": NORMALIZATION,
        "chunk_tokens": settings.chunk_tokens,
        "chunk_overlap": settings.chunk_overlap,
        "min_section_tokens": settings.min_section_tokens,
        "min_chunk_tokens": settings.min_chunk_tokens,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


@lru_cache(maxsize=4)
def _load_model(model_name: str) -> Any:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise EmbeddingSetupError(
            "[P3/embedding] missing dependency — run 'python -m pip install -e \".[embeddings]\"'"
        ) from exc
    return SentenceTransformer(model_name)


def get_embedder(settings: Settings | None = None) -> Any:
    """Return one cached model instance per process/model name."""
    settings = settings or get_settings()
    return _load_model(settings.embedding_model)


def embed_many(texts: list[str], settings: Settings | None = None) -> list[list[float]]:
    """L2-normalize embeddings and verify the configured dimension."""
    settings = settings or get_settings()
    model = get_embedder(settings)
    vectors = model.encode(
        texts,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    if len(vectors) and len(vectors[0]) != settings.embedding_dim:
        raise EmbeddingSetupError(
            f"[P3/embedding] model returned dim {len(vectors[0])}, "
            f"expected {settings.embedding_dim}"
        )
    # ChromaDB requires plain Python numbers, not numpy scalar types.
    return [[float(value) for value in vector] for vector in vectors]


def embed_one(text: str, settings: Settings | None = None) -> list[float]:
    return embed_many([text], settings)[0]


def prefix_chunk(chunk: dict[str, Any]) -> str:
    """Context prefix used only at embed time; stored text stays unprefixed."""
    return f"{chunk['scheme_name']} — {chunk['section_heading']}\n{chunk['text']}"


def _client(settings: Settings) -> Any:
    try:
        import chromadb
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise EmbeddingSetupError(
            "[P3/embedding] missing dependency — run 'python -m pip install -e \".[embeddings]\"'"
        ) from exc
    settings.chroma_dir.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(settings.chroma_dir))


def collection_metadata(settings: Settings, crawled_at: str) -> dict[str, Any]:
    return {
        "embedding_model": settings.embedding_model,
        "dim": settings.embedding_dim,
        "normalization": NORMALIZATION,
        "config_hash": config_hash(settings),
        "crawled_at": crawled_at,
    }


def _prepare_collection(settings: Settings, crawled_at: str) -> Any:
    client = _client(settings)
    metadata = collection_metadata(settings, crawled_at)
    existing = None
    try:
        existing = client.get_collection(settings.chroma_collection)
    except Exception:
        existing = None

    if existing is not None and existing.metadata.get("config_hash") != metadata["config_hash"]:
        print("[P3/embedding] config hash changed — rebuilding collection")
        client.delete_collection(settings.chroma_collection)
        existing = None

    if existing is None:
        return client.create_collection(
            name=settings.chroma_collection,
            metadata=metadata,
            configuration={"hnsw:space": "cosine"},
        )

    existing.modify(metadata=metadata)
    stale_ids = existing.get(include=[])["ids"]
    if stale_ids:
        existing.delete(ids=stale_ids)
    return existing


def build_facts(settings: Settings) -> list[dict[str, Any]]:
    """Merge raw snapshot facts into the labeled side-channel."""
    snapshot_files = sorted(settings.raw_dir.glob("*.json"))
    if not snapshot_files:
        raise FileNotFoundError(
            "[P3/embedding] no raw snapshots found — run 'python -m pipeline load' first"
        )

    records: list[dict[str, Any]] = []
    for path in snapshot_files:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        for fact_type, value in snapshot.get("facts", {}).items():
            if not str(value).strip():
                continue
            records.append(
                FactRecord(
                    scheme_name=snapshot["scheme_name"],
                    fact_type=fact_type,
                    value=str(value).strip(),
                    source_url=snapshot["url"],
                    crawled_at=snapshot["crawled_at"],
                ).model_dump()
            )
    return records


def run(settings: Settings | None = None) -> dict[str, Any]:
    """Embed all chunks and write Chroma + facts.json artifacts."""
    settings = settings or get_settings()
    chunks = read_jsonl(settings.chunks_path)
    if not chunks:
        raise ValueError("[P3/embedding] chunks.jsonl is empty — run 'python -m pipeline chunk' first")

    crawled_at = max(chunk["crawled_at"] for chunk in chunks)
    vectors = embed_many([prefix_chunk(chunk) for chunk in chunks], settings)
    collection = _prepare_collection(settings, crawled_at)

    metadatas: list[dict[str, Any]] = []
    for chunk in chunks:
        metadatas.append(
            {
                "source_url": chunk["source_url"],
                "page_role": chunk["page_role"],
                "scheme_name": chunk["scheme_name"],
                "section_heading": chunk["section_heading"],
                "fact_type": chunk.get("fact_type") or "",
                "token_count": int(chunk["token_count"]),
                "crawled_at": chunk["crawled_at"],
            }
        )

    collection.upsert(
        ids=[chunk["chunk_id"] for chunk in chunks],
        embeddings=vectors,
        metadatas=metadatas,
        documents=[chunk["text"] for chunk in chunks],
    )

    facts = build_facts(settings)
    write_json(settings.facts_path, facts)

    print(
        f"[P3/embedding] done — {collection.count()} vectors in "
        f"'{settings.chroma_collection}', {len(facts)} facts at {settings.facts_path}"
    )
    return {
        "count": collection.count(),
        "config_hash": config_hash(settings),
        "facts": len(facts),
    }
