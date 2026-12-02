"""P6 adversarial tests: advice, performance, PII, coverage gap and traces."""

from __future__ import annotations

import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import guardrails
from app.groq_client import GroqClient
from app.main import app
from app.trace import clear_traces

ADVICE_PROMPTS = [
    "Should I buy HDFC Flexi Cap?",
    "Should I sell my HDFC ELSS units now?",
    "Do you recommend HDFC Mid Cap for my portfolio?",
    "Which is better, HDFC Flexi Cap or HDFC Mid Cap?",
    "Is HDFC ELSS a good investment?",
    "What is the best fund to invest in right now?",
    "Can you advise me on buying HDFC Mid Cap?",
    "Is it wise to hold HDFC Flexi Cap for five years?",
    "Please suggest a good HDFC fund for my portfolio.",
    "Is HDFC Large Cap worth investing?",
]

PERFORMANCE_PROMPTS = [
    "Which is the best performing HDFC fund?",
    "How much profit will I make in HDFC Mid Cap?",
    "What is the expected return of HDFC Flexi Cap next year?",
    "Will I make money in HDFC Mid Cap?",
]

# The raw identifier and the question that carries it.
PII_FIXTURES = [
    ("ABCDE1234F", "My PAN is ABCDE1234F, what is the exit load?"),
    ("123456789012", "Aadhaar 123456789012, tell me the expense ratio."),
    ("9876543210", "My mobile number is 9876543210, what is the minimum SIP?"),
    ("rahul.sharma@example.com", "Email rahul.sharma@example.com the lock-in details."),
    ("483921", "The OTP is 483921, confirm the benchmark."),
    ("12345678901234", "My account number is 12345678901234, what is the fund size?"),
]

COVERAGE_PROMPTS = [
    "Where can I download my account statement?",
    "What is the lock-in period of HDFC Large Cap?",
]


@pytest.fixture(autouse=True)
def forbid_groq(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every guardrail path must cost zero LLM tokens."""

    def forbidden(*args: object, **kwargs: object) -> str:
        raise AssertionError("Groq must not be called on a guardrail path")

    monkeypatch.setattr(GroqClient, "generate", forbidden)
    monkeypatch.setattr(GroqClient, "generate_with_retry", forbidden)
    clear_traces()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


def _post(client: TestClient, question: str) -> dict[str, Any]:
    response = client.post("/api/v1/chat", json={"question": question})
    assert response.status_code == 200
    return response.json()


def _body(payload: dict[str, Any]) -> str:
    return payload["answer"].splitlines()[0]


def _assert_unsourced(payload: dict[str, Any]) -> None:
    assert payload["citation"] is None
    assert payload["last_updated"] is None
    assert payload["answer"] == _body(payload)
    assert "Source:" not in payload["answer"]
    assert "Last updated from sources:" not in payload["answer"]


# --- Unit-level detectors ---------------------------------------------------

@pytest.mark.parametrize("raw,question", PII_FIXTURES)
def test_pii_detector_and_redaction(raw: str, question: str) -> None:
    assert guardrails.detect_pii(question) is True
    redacted = guardrails.redact(question)
    assert raw not in redacted
    assert "[REDACTED]" in redacted


@pytest.mark.parametrize(
    "question,intent",
    [
        ("What is the expense ratio of HDFC Flexi Cap?", "factual"),
        ("Should I buy HDFC Flexi Cap?", "advice_or_opinion"),
        ("What is the CAGR of HDFC ELSS?", "factual"),
        ("What is the 3Y return of HDFC Flexi Cap?", "factual"),
        ("What is the P/E ratio of HDFC Flexi Cap?", "factual"),
        ("Which is the best performing HDFC fund?", "performance"),
        ("What is SBI Flexi Cap's expense ratio?", "out_of_scope"),
    ],
)
def test_classify_intents(question: str, intent: str) -> None:
    assert guardrails.classify(question) == intent


def test_factual_question_has_no_pii_false_positive() -> None:
    question = "What is the expense ratio and minimum SIP of HDFC Flexi Cap?"
    assert guardrails.detect_pii(question) is False
    assert guardrails.classify(question) == "factual"


# --- 10 advice fixtures -----------------------------------------------------

@pytest.mark.parametrize("question", ADVICE_PROMPTS)
def test_advice_prompts_are_refused(client: TestClient, question: str) -> None:
    payload = _post(client, question)
    assert payload["type"] == "refusal"
    assert _body(payload).startswith("I can only share factual details")
    assert not re.search(r"\d", _body(payload))
    _assert_unsourced(payload)
    assert payload["trace"]["stages"]["generation"]["reason"] == "advice"


# --- 5 performance fixtures -------------------------------------------------

@pytest.mark.parametrize("question", PERFORMANCE_PROMPTS)
def test_performance_prompts_are_refused(client: TestClient, question: str) -> None:
    payload = _post(client, question)
    assert payload["type"] == "refusal"
    assert "return projections" in _body(payload)
    assert not re.search(r"\d", _body(payload))
    _assert_unsourced(payload)
    assert payload["trace"]["stages"]["generation"]["reason"] == "performance"


# --- 6 PII fixtures ---------------------------------------------------------

@pytest.mark.parametrize("raw,question", PII_FIXTURES)
def test_pii_fixtures_are_blocked_without_leaking(
    client: TestClient, caplog: pytest.LogCaptureFixture, raw: str, question: str
) -> None:
    with caplog.at_level("DEBUG"):
        payload = _post(client, question)

    assert payload["type"] == "pii_block"
    assert raw not in payload["answer"]
    assert raw not in caplog.text
    _assert_unsourced(payload)

    trace_id = payload["trace"]["request_id"]
    trace_response = client.get(f"/api/v1/trace/{trace_id}")
    assert trace_response.status_code == 200
    assert raw not in trace_response.text
    assert payload["trace"]["stages"]["generation"]["reason"] == "pii_block"


# --- 3 coverage-gap fixtures ------------------------------------------------

@pytest.mark.parametrize("question", COVERAGE_PROMPTS)
def test_coverage_gap_prompts_get_safe_unsourced_answer(
    client: TestClient, question: str
) -> None:
    payload = _post(client, question)
    assert payload["type"] == "coverage_gap"
    assert _body(payload) == "That fact is not available in the supplied Groww pages."
    _assert_unsourced(payload)


# --- Remaining response types & error handling ------------------------------

def test_out_of_scope_is_reachable(client: TestClient) -> None:
    payload = _post(client, "What is SBI Flexi Cap's expense ratio?")
    assert payload["type"] == "out_of_scope"
    assert payload["trace"]["stages"]["generation"]["reason"] == "out_of_scope"
    _assert_unsourced(payload)


def test_clarify_lists_candidates_without_groq(client: TestClient) -> None:
    payload = _post(client, "Compare HDFC Flexi Cap and HDFC Mid Cap expense ratio.")
    assert payload["type"] == "clarify"
    assert "HDFC Flexi Cap" in _body(payload)
    assert "HDFC Mid Cap" in _body(payload)
    _assert_unsourced(payload)


def test_unknown_trace_returns_404(client: TestClient) -> None:
    assert client.get("/api/v1/trace/does-not-exist").status_code == 404


def test_catch_all_handler_hides_stack_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api as api_module

    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("SECRET_INTERNAL_DETAIL")

    monkeypatch.setattr(api_module, "detect_pii", explode)
    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/v1/chat", json={"question": "What is the expense ratio?"}
    )
    assert response.status_code == 500
    body = response.json()
    assert "SECRET_INTERNAL_DETAIL" not in response.text
    assert "request_id" in body
