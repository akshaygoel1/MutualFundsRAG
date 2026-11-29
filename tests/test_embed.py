"""P3 tests: Chroma collection, facts side-channel, config-hash rebuild."""

from __future__ import annotations

import json
import zlib
from pathlib import Path
from typing import Any

import pytest

from config.settings import Settings, get_settings
from pipeline import stage3_embed
from pipeline.artifacts import write_json, write_jsonl


class FakeEmbedder:
    """Deterministic local stand-in so unit tests never download MiniLM."""

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def encode(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dim
            for token in "".join(ch.lower() if ch.isalnum() else " " for ch in text).split():
                vector[zlib.crc32(token.encode("utf-8")) % self.dim] += 1.0
            norm = sum(value * value for value in vector) ** 0.5 or 1.0
            vectors.append([value / norm for value in vector])
        return vectors


def _settings(tmp_path: Path, model: str = "fake/model-a") -> Settings:
    base = get_settings()
    data_dir = tmp_path / "data"
    return base.model_copy(
        update={
            "artifacts_dir": str(data_dir),
            "chroma_path": str(data_dir / "chroma"),
            "embedding_model": model,
        }
    )


def _seed(tmp_path: Path, settings: Settings) -> list[dict[str, Any]]:
    settings.chunks_path.parent.mkdir(parents=True, exist_ok=True)
    chunks = [
        {
            "chunk_id": "hdfc-elss#holdings#0",
            "source_url": "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth",
            "page_role": "elss",
            "scheme_name": "HDFC ELSS Tax Saver Fund - Direct Plan Growth",
            "section_heading": "Holdings ( 64 )",
            "fact_type": None,
            "text": "ICICI Bank Ltd Financial Equity 9.48%",
            "token_count": 8,
            "crawled_at": "2026-11-29T10:12:00+00:00",
        },
        {
            "chunk_id": "hdfc-large-cap#holdings#0",
            "source_url": "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
            "page_role": "large_cap",
            "scheme_name": "HDFC Large Cap Fund - Direct Growth",
            "section_heading": "Holdings ( 48 )",
            "fact_type": None,
            "text": "ICICI Bank Ltd Financial Equity 10.30%",
            "token_count": 8,
            "crawled_at": "2026-11-29T10:12:00+00:00",
        },
    ]
    write_jsonl(settings.chunks_path, chunks)
    write_json(
        settings.raw_dir / "hdfc-elss.json",
        {
            "slug": "hdfc-elss",
            "role": "elss",
            "scheme_name": chunks[0]["scheme_name"],
            "url": chunks[0]["source_url"],
            "crawled_at": chunks[0]["crawled_at"],
            "facts": {"expense_ratio": "1.18%", "lock_in": "3 years"},
        },
    )
    return chunks


@pytest.fixture
def fake_embedder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        stage3_embed,
        "get_embedder",
        lambda settings=None: FakeEmbedder(settings.embedding_dim if settings else 384),
    )


def test_run_upserts_all_chunks_and_facts(
    tmp_path: Path, fake_embedder: None
) -> None:
    settings = _settings(tmp_path)
    chunks = _seed(tmp_path, settings)

    result = stage3_embed.run(settings)

    collection = stage3_embed._client(settings).get_collection(settings.chroma_collection)
    stored = collection.get(include=["documents", "metadatas"])

    assert result["count"] == len(chunks) == collection.count()
    assert stored["ids"] == [chunk["chunk_id"] for chunk in chunks]
    assert stored["documents"] == [chunk["text"] for chunk in chunks]  # unprefixed
    assert stored["metadatas"][0]["scheme_name"] == chunks[0]["scheme_name"]
    assert collection.metadata["config_hash"] == stage3_embed.config_hash(settings)
    assert collection.metadata["normalization"] == "l2"

    facts = json.loads(settings.facts_path.read_text(encoding="utf-8"))
    assert len(facts) == 2
    assert facts[0]["fact_type"] in {"expense_ratio", "lock_in"}
    assert facts[0]["source_url"] == chunks[0]["source_url"]


def test_sample_query_returns_elss_neighbour(
    tmp_path: Path, fake_embedder: None
) -> None:
    settings = _settings(tmp_path)
    _seed(tmp_path, settings)
    stage3_embed.run(settings)
    collection = stage3_embed._client(settings).get_collection(settings.chroma_collection)

    query_vector = stage3_embed.embed_one("ELSS lock-in period", settings)
    hits = collection.query(query_embeddings=[query_vector], n_results=3)

    assert any("hdfc-elss" in chunk_id for chunk_id in hits["ids"][0])


def test_model_change_forces_collection_rebuild(
    tmp_path: Path, fake_embedder: None
) -> None:
    first = _settings(tmp_path, "fake/model-a")
    _seed(tmp_path, first)
    stage3_embed.run(first)

    second = _settings(tmp_path, "fake/model-b")
    stage3_embed.run(second)

    collection = stage3_embed._client(second).get_collection(second.chroma_collection)
    assert collection.metadata["embedding_model"] == "fake/model-b"
    assert collection.metadata["config_hash"] == stage3_embed.config_hash(second)
    assert collection.count() == 2


def test_embed_many_rejects_wrong_dimension(
    monkeypatch: pytest.MonkeyPatch, fake_embedder: None
) -> None:
    settings = get_settings().model_copy(update={"embedding_dim": 8})
    monkeypatch.setattr(
        stage3_embed, "get_embedder", lambda settings=None: FakeEmbedder(384)
    )
    with pytest.raises(stage3_embed.EmbeddingSetupError, match="dim 384"):
        stage3_embed.embed_many(["test"], settings)
