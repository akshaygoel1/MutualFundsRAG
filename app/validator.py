"""Output validator for grounded answers (P5).

Five checks from architecture §7.5. The validator never modifies the answer;
it returns ``(ok, errors)`` so the caller can retry or fall back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from config.prompts import LAST_UPDATED_PREFIX

URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
LAST_UPDATED_RE = re.compile(
    rf"^{re.escape(LAST_UPDATED_PREFIX)}\s+(\d{{4}}-\d{{2}}-\d{{2}})$"
)
SOURCE_LINE_RE = re.compile(r"^Source:\s*(https?://\S+)\s*$", re.IGNORECASE)
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
DECIMAL_RE = re.compile(r"(\d+)\.(\d+)")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
ADVICE_RE = re.compile(
    r"\b(should|buy|sell|hold|recommend|recommended|invest in|better than|best|"
    r"good investment|worth investing|buy now|invest now)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedAnswer:
    body: str
    citation: str | None
    last_updated: str | None
    raw: str


def split_sentences(text: str) -> list[str]:
    """Split on sentence boundaries while protecting decimals like 0.74%."""
    protected = DECIMAL_RE.sub(r"\1<DOT>\2", text)
    parts = SENTENCE_SPLIT_RE.split(protected)
    return [part.replace("<DOT>", ".").strip() for part in parts if part.strip()]


def parse_answer(raw: str) -> ParsedAnswer:
    """Separate the three generated lines; tolerate a URL inline in the body."""
    lines = [line.strip() for line in raw.strip().splitlines() if line.strip()]
    citation: str | None = None
    last_updated: str | None = None
    body_lines: list[str] = []

    for line in lines:
        updated = LAST_UPDATED_RE.match(line)
        source = SOURCE_LINE_RE.match(line)
        if updated:
            last_updated = updated.group(1)
        elif source:
            citation = source.group(1)
        else:
            body_lines.append(line)

    body = " ".join(body_lines).strip()
    if citation is None:
        urls = URL_RE.findall(body)
        if urls:
            citation = urls[0]
            body = URL_RE.sub("", body).strip()
    return ParsedAnswer(body=body, citation=citation, last_updated=last_updated, raw=raw)


def validate(
    raw: str,
    context_texts: list[str],
    allowed_urls: tuple[str, ...],
    max_sentences: int = 3,
) -> tuple[bool, list[str]]:
    """Run all five checks. ``context_texts`` must include retrieved chunk text."""
    parsed = parse_answer(raw)
    errors: list[str] = []

    sentences = split_sentences(parsed.body)
    if not sentences:
        errors.append("the answer body is empty")
    elif len(sentences) > max_sentences:
        errors.append(f"the body has {len(sentences)} sentences (maximum {max_sentences})")

    if parsed.citation is None:
        errors.append("exactly one Source URL is required")
    else:
        urls = URL_RE.findall(raw)
        if len(urls) != 1:
            errors.append(f"expected exactly one URL, found {len(urls)}")
        if parsed.citation not in allowed_urls:
            errors.append("the citation URL is not in the corpus allow-list")
        if parsed.citation not in " ".join(context_texts):
            errors.append("the citation URL was not present in retrieved context")

    if parsed.last_updated is None or not LAST_UPDATED_RE.match(
        f"{LAST_UPDATED_PREFIX} {parsed.last_updated}"
    ):
        errors.append(f"the last line must be '{LAST_UPDATED_PREFIX} YYYY-MM-DD'")

    if ADVICE_RE.search(parsed.body):
        errors.append("the body contains advice or recommendation language")

    context_blob = " ".join(context_texts)
    for number in NUMBER_RE.findall(parsed.body):
        if number not in context_blob:
            errors.append(f"the number '{number}' does not appear in the supplied context")

    return (not errors), errors
