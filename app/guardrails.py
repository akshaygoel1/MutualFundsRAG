"""Rule-first guardrails and safe degradation (P6).

The chain order is significant (architecture §7.2): PII detection runs before
anything else, intent classification and router ambiguity are checked before
retrieval, and every refusal is built locally with zero Groq calls.
"""

from __future__ import annotations

import re
from typing import Literal

from app.trace import build_trace
from config.prompts import (
    ADVICE_REFUSAL,
    CLARIFY_BODY,
    COVERAGE_GAP_BODY,
    DISCLAIMER,
    OUT_OF_SCOPE_REFUSAL,
    PERFORMANCE_REFUSAL,
    PII_BLOCK_MESSAGE,
)
from config.settings import Settings, get_settings
from pipeline.artifacts import AnswerOut
from pipeline.stage4_retrieve import RetrievalResult

Intent = Literal["factual", "advice_or_opinion", "performance", "out_of_scope"]
SafeKind = Literal["pii_block", "advice", "performance", "out_of_scope", "clarify", "coverage_gap"]

# --- PII -------------------------------------------------------------------
# Order matters: specific patterns are replaced before generic digit runs.
PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)),
    ("pan", re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")),
    ("aadhaar", re.compile(r"\b[0-9]{4}(?:[\s-]?[0-9]{4}){2}\b")),
    ("account", re.compile(r"\b[0-9]{11,18}\b")),
    ("phone", re.compile(r"\b(?:\+?91[\s-]?)?[0-9]{10}\b")),
    (
        "otp",
        re.compile(
            r"\b(?:otp|one[\s-]?time|verification|code|pin)\b"
            r"(?:\s+(?:is|number))?[\s:=#-]{0,12}[0-9]{4,8}\b"
            r"|\b[0-9]{4,8}\b[\s:=#-]{0,12}(?:(?:is|number)\s+)?\b(?:otp|code|pin)\b",
            re.IGNORECASE,
        ),
    ),
)

# --- Intent ----------------------------------------------------------------
OUT_OF_SCOPE_RE = re.compile(
    r"\b(sbi|icici|axis|kotak|tata|dsp|idfc|invesco|bandhan|pgim|motilal|quant|"
    r"mirae|nippon|franklin\s+templeton|aditya\s+birla|canara\s+robeco|white\s?oak|"
    r"weather|cricket|recipe|movie|football|president|prime\s+minister|"
    r"tax\s+filing|file\s+my\s+tax|itr\s+filing|tax\s+advisor|"
    r"stock\s+tip|share\s+price)\b",
    re.IGNORECASE,
)
PERFORMANCE_RE = re.compile(
    r"\b(best[\s-]?performing|top[\s-]?performing|outperform(?:ing|s|ed)?|"
    r"underperform(?:ing|s|ed)?|profit\s+estimate|expected\s+(?:return|profit)|"
    r"projected\s+(?:return|profit)|future\s+(?:return|profit)|"
    r"how\s+much\s+(?:profit|return|money)\s+(?:will|can|could|would)|"
    r"will\s+(?:i|we|the\s+fund)\s+(?:make|earn|get|grow|return)|"
    r"(?:expected|projected|future|next)\s+(?:\d+\s*)?(?:year|month|week|day)s?)\b",
    re.IGNORECASE,
)
ADVICE_RE = re.compile(
    r"\b(should\s+i|should\s+we|do\s+you\s+(?:recommend|suggest)|"
    r"can\s+you\s+recommend|recommend(?:ation|ations|ed)?|"
    r"which\s+(?:fund|scheme|one)?\s*is\s+better|better\s+(?:fund|scheme|investment)|"
    r"good\s+investment|worth\s+investing|buy|sell|wise\s+to\s+hold|"
    r"hold\s+(?:it|this|that)\b|my\s+portfolio|"
    r"best\s+(?:fund|scheme)|invest\s+(?:in|now)|buy\s+now|good\s+for|"
    r"best\s+for|suitable\s+for|advice|advise|suggest)\b",
    re.IGNORECASE,
)

BODY_BY_KIND: dict[SafeKind, str] = {
    "pii_block": PII_BLOCK_MESSAGE,
    "advice": ADVICE_REFUSAL,
    "performance": PERFORMANCE_REFUSAL,
    "out_of_scope": OUT_OF_SCOPE_REFUSAL,
    "coverage_gap": COVERAGE_GAP_BODY,
}

TYPE_BY_KIND: dict[SafeKind, str] = {
    "pii_block": "pii_block",
    "advice": "refusal",
    "performance": "refusal",
    "out_of_scope": "out_of_scope",
    "clarify": "clarify",
    "coverage_gap": "coverage_gap",
}


def detect_pii(text: str) -> bool:
    """True when the question contains personal or account identifiers."""
    return any(pattern.search(text) for _, pattern in PII_PATTERNS)


def redact(text: str) -> str:
    """Replace every PII match with ``[REDACTED]``; safe for later logging."""
    result = text
    for _, pattern in PII_PATTERNS:
        result = pattern.sub("[REDACTED]", result)
    return result


def classify(text: str) -> Intent:
    """Return the request intent. Performance is checked before advice."""
    if OUT_OF_SCOPE_RE.search(text):
        return "out_of_scope"
    if PERFORMANCE_RE.search(text):
        return "performance"
    if ADVICE_RE.search(text):
        return "advice_or_opinion"
    return "factual"


def safe_answer(
    kind: SafeKind,
    settings: Settings | None = None,
    request_id: str | None = None,
    candidates: list[str] | None = None,
    retrieval: RetrievalResult | None = None,
    reason: str | None = None,
    body: str | None = None,
) -> AnswerOut:
    """Build a zero-LLM refusal with no source, since no question was answered."""
    settings = settings or get_settings()

    if body is not None:
        answer = body
    elif kind == "clarify":
        names = ", ".join(candidates or []) or "the available HDFC schemes"
        answer = CLARIFY_BODY.format(candidates=names)
    else:
        answer = BODY_BY_KIND[kind]

    trace = build_trace(
        retrieval,
        {},
        settings,
        request_id=request_id,
        guardrail={"reason": reason or kind},
    )
    return AnswerOut(
        type=TYPE_BY_KIND[kind],  # type: ignore[arg-type]
        answer=answer,
        citation=None,
        last_updated=None,
        disclaimer=DISCLAIMER,
        trace=trace,
    )
