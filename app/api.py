"""HTTP routes: health, retrieval debug (P4), chat (P5-P6) and traces (P6)."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.guardrails import classify, detect_pii, redact, safe_answer
from app.router import parse_query
from app.trace import get_trace, new_request_id, store_trace
from config.prompts import VALUATION_GAP_BODY
from config.settings import APP_VERSION, get_settings
from pipeline import stage3_embed, stage4_retrieve, stage5_generate
from pipeline.artifacts import AnswerOut, HealthOut, TraceOut

router = APIRouter()


def _corpus_status() -> dict[str, object]:
    settings = get_settings()

    if not settings.chunks_path.is_file():
        raise HTTPException(
            status_code=503,
            detail="Corpus not built. Run 'python -m pipeline all'.",
        )

    with settings.chunks_path.open("r", encoding="utf-8") as handle:
        chunk_count = sum(1 for line in handle if line.strip())

    collection_ready = settings.chroma_dir.is_dir() and any(settings.chroma_dir.iterdir())

    crawled_at: str | None = None
    if settings.raw_dir.is_dir():
        timestamps = []
        for snapshot in sorted(settings.raw_dir.glob("*.json")):
            try:
                payload = json.loads(snapshot.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            value = payload.get("crawled_at")
            if isinstance(value, str) and value:
                timestamps.append(value)
        crawled_at = max(timestamps) if timestamps else None

    return {
        "collection_ready": collection_ready,
        "chunk_count": chunk_count,
        "crawled_at": crawled_at,
    }


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    session_id: str | None = None


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    return HealthOut(status="ok", version=APP_VERSION, corpus=_corpus_status())


@router.post("/api/v1/retrieve")
def retrieve(payload: QuestionRequest) -> dict:
    try:
        result = stage4_retrieve.search(payload.question)
    except (FileNotFoundError, stage3_embed.EmbeddingSetupError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return result.model_dump()


@router.post("/api/v1/chat", response_model=AnswerOut)
def chat(payload: QuestionRequest) -> AnswerOut:
    """Full P6 chain: PII -> intent -> router -> coverage -> generation."""
    settings = get_settings()
    request_id = new_request_id()
    question = payload.question

    try:
        # [1] PII gate runs before any logging or downstream stage.
        if detect_pii(question):
            answer = safe_answer(
                "pii_block", settings, request_id=request_id, reason="pii_block"
            )
        else:
            safe_question = redact(question)

            # [2] Intent gate: refusals never reach the router, retrieval or Groq.
            intent = classify(safe_question)
            if intent == "advice_or_opinion":
                answer = safe_answer("advice", settings, request_id=request_id)
            elif intent == "performance":
                answer = safe_answer("performance", settings, request_id=request_id)
            elif intent == "out_of_scope":
                answer = safe_answer("out_of_scope", settings, request_id=request_id)
            else:
                # [3] Router ambiguity: ask instead of guessing a scheme.
                plan = parse_query(safe_question)
                if plan.ambiguous:
                    answer = safe_answer(
                        "clarify",
                        settings,
                        request_id=request_id,
                        candidates=plan.candidates,
                    )
                else:
                    # [4] Retrieval threshold and known corpus gaps.
                    retrieval = stage4_retrieve.search(
                        safe_question, settings=settings
                    )
                    if (
                        "statement_download" in retrieval.fact_types
                        or retrieval.coverage_gap
                        or not retrieval.chunks
                    ):
                        valuation_gap = any(
                            fact_type in retrieval.fact_types
                            for fact_type in ("pe_ratio", "pb_ratio")
                        )
                        answer = safe_answer(
                            "coverage_gap",
                            settings,
                            request_id=request_id,
                            retrieval=retrieval,
                            body=VALUATION_GAP_BODY if valuation_gap else None,
                        )
                    else:
                        # [5] Grounded generation is the only Groq-touching path.
                        answer = stage5_generate.generate(
                            safe_question,
                            retrieval,
                            settings=settings,
                            request_id=request_id,
                        )
    except (FileNotFoundError, stage3_embed.EmbeddingSetupError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    store_trace(answer.trace)
    return answer


@router.get("/api/v1/trace/{request_id}", response_model=TraceOut)
def trace_lookup(request_id: str) -> TraceOut:
    trace = get_trace(request_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return trace
