"""Five-stage trace assembly and in-memory trace store (P5/P6)."""

from __future__ import annotations

import threading
import uuid
from typing import Any

from config.settings import Settings, get_settings
from pipeline.artifacts import TraceOut
from pipeline.stage4_retrieve import RetrievalResult


def new_request_id() -> str:
    return str(uuid.uuid4())


# In-memory, process-local store (architecture Q4). Traces contain no raw
# question text, so storing them is safe after the PII gate.
_MAX_TRACES = 500
_traces: dict[str, TraceOut] = {}
_trace_lock = threading.Lock()


def store_trace(trace: TraceOut) -> None:
    """Store one trace, evicting the oldest entry when the cap is reached."""
    with _trace_lock:
        if len(_traces) >= _MAX_TRACES:
            del _traces[next(iter(_traces))]
        _traces[trace.request_id] = trace


def get_trace(request_id: str) -> TraceOut | None:
    with _trace_lock:
        return _traces.get(request_id)


def clear_traces() -> None:
    """Test helper: drop all stored traces."""
    with _trace_lock:
        _traces.clear()


def _ms(start: float, end: float) -> int:
    return max(0, int((end - start) * 1000))


def build_trace(
    retrieval: RetrievalResult | None,
    generation: dict[str, Any] | None,
    settings: Settings | None = None,
    request_id: str | None = None,
    timings: dict[str, tuple[float, float]] | None = None,
    guardrail: dict[str, Any] | None = None,
) -> TraceOut:
    """Build the architecture §8 stage object; every key is always present."""
    settings = settings or get_settings()
    retrieval = retrieval or RetrievalResult()
    timings = timings or {}
    chunks = retrieval.chunks

    def timing(stage: str) -> dict[str, Any]:
        if stage not in timings:
            return {}
        start, end = timings[stage]
        return {"latency_ms": _ms(start, end)}

    loading = {
        "snapshot": sorted({chunk.page_role for chunk in chunks}) or [],
        "crawled_at": "",
        **timing("loading"),
    }
    if chunks:
        import json
        from pathlib import Path

        sources = settings.raw_dir.glob("*.json")
        for path in sources:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if payload.get("scheme_name") in {
                chunk.scheme_name for chunk in chunks
            }:
                loading["crawled_at"] = payload.get("crawled_at", "")
                loading["snapshot"] = path.name
                break

    chunking = {
        "chunk_ids": [chunk.chunk_id for chunk in chunks[: settings.top_k]],
        "chosen_chunk_id": chunks[0].chunk_id if chunks else None,
        **timing("chunking"),
    }
    embedding = {
        "model": settings.embedding_model,
        "dim": settings.embedding_dim,
        **timing("embedding"),
    }
    retrieval_stage = {
        "k": retrieval.k,
        "hits": [
            {"id": chunk.chunk_id, "score": round(chunk.score, 4)}
            for chunk in chunks
        ],
        "scheme": retrieval.scheme,
        "fact_type": retrieval.fact_type,
        "fact_types": retrieval.fact_types,
        "ambiguous": retrieval.ambiguous,
        "coverage_gap": retrieval.coverage_gap,
        **timing("retrieval"),
    }
    generation_stage = dict(generation or {})
    if guardrail:
        generation_stage = {
            "status": "skipped_by_guardrail",
            "reason": guardrail.get("reason", "guardrail"),
            **timing("generation"),
        }
    elif not generation_stage:
        generation_stage = {"status": "not_run", **timing("generation")}
    generation_stage.setdefault("attempts", 0)

    return TraceOut(
        request_id=request_id or new_request_id(),
        stages={
            "loading": loading,
            "chunking": chunking,
            "embedding": embedding,
            "retrieval": retrieval_stage,
            "generation": generation_stage,
        },
    )
