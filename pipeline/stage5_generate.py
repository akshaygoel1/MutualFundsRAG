"""Stage 5 — Generation (Phase P5).

Grounded prompt -> Groq -> strict validation -> one retry -> deterministic
template fallback. Every returned answer has exactly one allow-listed URL and a
``Last updated from sources:`` line.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any

from app.groq_client import GroqClient, GroqGenerationError
from app.trace import build_trace, new_request_id
from app.validator import parse_answer, validate
from config.prompts import (
    DISCLAIMER,
    FACT_TEMPLATES,
    GENERIC_FALLBACK,
    LAST_UPDATED_PREFIX,
    SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE,
    VALUATION_GAP_BODY,
)
from config.settings import ConfigurationError, Settings, get_settings
from pipeline.artifacts import AnswerOut, Citation
from pipeline.stage4_retrieve import RetrievalResult


def fact_chunk(retrieval: RetrievalResult) -> Any | None:
    for chunk in retrieval.chunks:
        if chunk.chunk_id.startswith("fact://"):
            return chunk
    return None


def choose_citation(
    retrieval: RetrievalResult, settings: Settings | None = None
) -> tuple[str, str] | None:
    """(url, title) from the fact hit first, else the top-ranked chunk."""
    settings = settings or get_settings()
    ordered = ([fact_chunk(retrieval)] if fact_chunk(retrieval) else []) + [
        chunk for chunk in retrieval.chunks if not chunk.chunk_id.startswith("fact://")
    ]
    sources = {source.url: source for source in settings.sources}
    for chunk in ordered:
        if chunk is None or chunk.source_url not in sources:
            continue
        source = sources[chunk.source_url]
        return chunk.source_url, f"{source.scheme_name} – Groww"
    return None


def _crawled_at(url: str, settings: Settings) -> str:
    for path in sorted(settings.raw_dir.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if payload.get("url") == url:
            return str(payload.get("crawled_at", ""))[:10]
    if settings.facts_path.is_file():
        for record in json.loads(settings.facts_path.read_text(encoding="utf-8")):
            if record.get("source_url") == url:
                return str(record.get("crawled_at", ""))[:10]
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _context_texts(retrieval: RetrievalResult) -> list[str]:
    return [f"{chunk.source_url}\n{chunk.text}" for chunk in retrieval.chunks]


def missing_requested_facts(answer: str, retrieval: RetrievalResult) -> list[str]:
    """Values from labeled fact hits that the generated answer failed to state."""
    missing: list[str] = []
    haystack = answer.replace(",", "")
    lowered = haystack.lower()
    for chunk in retrieval.chunks:
        if not chunk.chunk_id.startswith("fact://") or ":" not in chunk.text:
            continue
        value = chunk.text.split(":", 1)[1].strip()
        numbers = [
            token.replace(",", "")
            for token in re.findall(r"\d[\d,]*(?:\.\d+)?", value)
        ]
        if numbers:
            if not all(number in haystack for number in numbers):
                missing.append(value)
        elif value.lower() not in lowered:
            missing.append(value)
    return missing


def _fact_value(scheme_name: str, fact_type: str, settings: Settings) -> str | None:
    if not settings.facts_path.is_file():
        return None
    for record in json.loads(settings.facts_path.read_text(encoding="utf-8")):
        if record.get("scheme_name") == scheme_name and record.get("fact_type") == fact_type:
            return str(record.get("value", ""))
    return None


def _fact_sentence(scheme: str, fact_type: str, value: str | None) -> str | None:
    """One template sentence for a labeled fact; never guesses a value."""
    if not scheme or not value:
        return None
    template = FACT_TEMPLATES.get(fact_type)
    if not template:
        return None

    # facts.json keeps Groww's full label ("Exit load of 1% ..."); the template
    # already says "exit load", so drop the duplicate prefix when speaking it.
    if fact_type == "exit_load" and value.lower().startswith("exit load of "):
        value = value[len("exit load of ") :]
    if fact_type == "fund_manager" and " and " in value:
        return f"The fund managers of {scheme} are {value} as listed on Groww."
    return template.format(scheme=scheme, value=value)


def deterministic_answer(
    question: str, retrieval: RetrievalResult, settings: Settings
) -> str:
    """Template built only from facts.json / retrieved text; always valid."""
    chunks = [chunk for chunk in retrieval.chunks if chunk.chunk_id.startswith("fact://")]
    fact_types = list(retrieval.fact_types)
    for chunk in chunks:
        if chunk.fact_type and chunk.fact_type not in fact_types:
            fact_types.append(chunk.fact_type)
    if not fact_types and retrieval.fact_type:
        fact_types = [retrieval.fact_type]

    scheme = retrieval.scheme_name or (chunks[0].scheme_name if chunks else None)
    sentences: list[str] = []
    for fact_type in fact_types:
        value = _fact_value(scheme or "", fact_type, settings) if scheme else None
        if not value:
            chunk = next((item for item in chunks if item.fact_type == fact_type), None)
            if chunk is not None and ":" in chunk.text:
                value = chunk.text.split(":", 1)[-1].strip()
        sentence = _fact_sentence(scheme or "", fact_type, value)
        if (
            sentence
            and sentence not in sentences
            and len(sentences) < settings.max_answer_sentences
        ):
            sentences.append(sentence)

    body = " ".join(sentences) if sentences else GENERIC_FALLBACK
    citation = choose_citation(retrieval, settings)
    url = citation[0] if citation else next(iter(settings.allowed_urls))
    date = _crawled_at(url, settings)
    return f"{body}\nSource: {url}\n{LAST_UPDATED_PREFIX} {date}"


def _coverage_answer(retrieval: RetrievalResult, settings: Settings) -> AnswerOut:
    # No source is shown when the question was not answered.
    body = (
        VALUATION_GAP_BODY
        if any(
            fact_type in retrieval.fact_types
            for fact_type in ("pe_ratio", "pb_ratio")
        )
        else "That fact is not available in the supplied Groww pages."
    )
    return AnswerOut(
        type="coverage_gap",
        answer=body,
        citation=None,
        last_updated=None,
        disclaimer=DISCLAIMER,
        trace=build_trace(retrieval, {"status": "skipped_by_guardrail", "reason": "coverage_gap", "attempts": 0}, settings),
    )


def generate(
    question: str,
    retrieval: RetrievalResult,
    settings: Settings | None = None,
    client: GroqClient | None = None,
    request_id: str | None = None,
) -> AnswerOut:
    """Produce one validated, cited AnswerOut for a factual question."""
    settings = settings or get_settings()
    request_id = request_id or new_request_id()
    timings: dict[str, tuple[float, float]] = {}
    retrieval_start = time.perf_counter()
    retrieval_end = retrieval_start  # retrieval happened in the caller
    timings["retrieval"] = (retrieval_start, retrieval_end)

    if not retrieval.chunks:
        return _coverage_answer(retrieval, settings)

    citation = choose_citation(retrieval, settings)
    if citation is None:
        return _coverage_answer(retrieval, settings)

    url, title = citation
    crawled_at = _crawled_at(url, settings)
    context_texts = _context_texts(retrieval)
    # Include the scheme name alongside each chunk: the labeled-fact chunks are
    # intentionally terse (e.g. "Expense Ratio: 0.74%") and without a scheme
    # label a model can wrongly treat them as unrelated to the question.
    context_block = "\n\n".join(
        f"[{index}] Scheme: {chunk.scheme_name or retrieval.scheme_name or 'unspecified'}\n"
        f"URL: {chunk.source_url}\n"
        f"Crawl date: {crawled_at}\n"
        f"{chunk.text}"
        for index, chunk in enumerate(retrieval.chunks, start=1)
    )
    user = USER_PROMPT_TEMPLATE.format(
        question=question,
        context=context_block,
        allowed_urls="\n".join(settings.allowed_urls),
        crawled_at=crawled_at,
    )

    active_client = client or GroqClient(settings)
    attempts = 0
    raw: str | None = None
    errors: list[str] = []
    validation = "failed"
    gen_start = time.perf_counter()
    try:
        raw = active_client.generate(SYSTEM_PROMPT, user)
        attempts = 1
        ok, errors = validate(
            raw, context_texts, settings.allowed_urls, settings.max_answer_sentences
        )
        missing = missing_requested_facts(raw, retrieval)
        if missing:
            errors = errors + [f"answer omitted labeled facts: {', '.join(missing)}"]
        if not ok or missing:
            raw = active_client.generate_with_retry(SYSTEM_PROMPT, user, errors)
            attempts = 2
            ok, errors = validate(
                raw, context_texts, settings.allowed_urls, settings.max_answer_sentences
            )
            missing = missing_requested_facts(raw, retrieval)
            if missing:
                errors = errors + [f"answer omitted labeled facts: {', '.join(missing)}"]
        validation = "passed" if ok and not missing else "failed"
    except (GroqGenerationError, ConfigurationError) as exc:
        raw = None
        errors = [str(exc)]
    gen_end = time.perf_counter()
    timings["generation"] = (gen_start, gen_end)

    if raw is None or validation != "passed":
        raw = deterministic_answer(question, retrieval, settings)
        validation = "fallback_template"
        model_used = "deterministic-template"
    else:
        model_used = settings.groq_model

    final_ok, final_errors = validate(
        raw, context_texts, settings.allowed_urls, settings.max_answer_sentences
    )
    parsed = parse_answer(raw)
    final_url = parsed.citation or url
    source_lookup = {source.url: source for source in settings.sources}
    final_source = source_lookup.get(final_url)
    final_title = f"{final_source.scheme_name} – Groww" if final_source else title
    final_date = parsed.last_updated or crawled_at

    trace = build_trace(
        retrieval,
        {
            "model": model_used,
            "validation": validation,
            "final_validation": "passed" if final_ok else "failed",
            "attempts": attempts,
            "errors": (errors + final_errors)[:5],
        },
        settings,
        request_id=request_id,
        timings=timings,
    )
    return AnswerOut(
        type="answer",
        answer=raw,
        citation=Citation(title=final_title, url=final_url),
        last_updated=final_date,
        disclaimer=DISCLAIMER,
        trace=trace,
    )
