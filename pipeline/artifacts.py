"""Stage artifact contracts and small I/O helpers (Phase P0).

Field names here are consumed by every later phase; keep them stable.
See PRD §11 and architecture §6.2.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

ResponseType = Literal[
    "answer", "refusal", "coverage_gap", "clarify", "pii_block", "out_of_scope"
]


class RawPage(BaseModel):
    slug: str
    role: str
    scheme_name: str
    url: str
    title: str = ""
    crawled_at: str
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    facts: dict[str, str] = Field(default_factory=dict)
    disclaimer_text: str = ""
    extraction_gaps: list[str] = Field(default_factory=list)
    render_mode: str = "static"


class FactRecord(BaseModel):
    scheme_name: str
    fact_type: str
    value: str
    source_url: str
    crawled_at: str


class Chunk(BaseModel):
    chunk_id: str
    source_url: str
    page_role: str
    scheme_name: str
    section_heading: str
    fact_type: str | None = None
    text: str
    token_count: int
    crawled_at: str


class RetrievedChunk(BaseModel):
    chunk_id: str
    text: str
    source_url: str
    scheme_name: str
    score: float = 0.0
    page_role: str = ""
    section_heading: str = ""
    fact_type: str | None = None


class Citation(BaseModel):
    title: str
    url: str


class TraceOut(BaseModel):
    request_id: str
    stages: dict[str, dict[str, Any]] = Field(default_factory=dict)


class AnswerOut(BaseModel):
    type: ResponseType
    answer: str
    citation: Citation | None = None
    last_updated: str | None = None
    disclaimer: str
    trace: TraceOut


class HealthOut(BaseModel):
    status: str
    version: str
    corpus: dict[str, Any]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")


def write_json(path: str | Path, data: Any) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return target


def write_jsonl(path: str | Path, rows: list[dict[str, Any]]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return target


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"[P0/artifacts] artifact not found: {source}")
    with source.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
