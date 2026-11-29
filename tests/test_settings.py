"""P0 tests: allow-list integrity, settings behaviour, artifact contracts."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from config.prompts import DISCLAIMER
from config.settings import (
    EXPECTED_SOURCE_COUNT,
    PROJECT_ROOT,
    ConfigurationError,
    CorpusViolation,
    Settings,
    load_corpus,
    reload_settings,
)
from pipeline.__main__ import main as pipeline_main
from pipeline.artifacts import AnswerOut, Citation, TraceOut, slugify, utc_now_iso

SOURCES_FILE = PROJECT_ROOT / "config" / "sources.yaml"


def _write_sources(tmp_path: Path, payload: dict) -> Path:
    target = tmp_path / "sources.yaml"
    target.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return target


def _base_payload() -> dict:
    return yaml.safe_load(SOURCES_FILE.read_text(encoding="utf-8"))


def test_real_corpus_has_exactly_five_allow_listed_urls() -> None:
    corpus = load_corpus(SOURCES_FILE)
    assert len(corpus.sources) == EXPECTED_SOURCE_COUNT
    assert len(set(corpus.urls)) == EXPECTED_SOURCE_COUNT
    assert all(url.startswith("https://groww.in/") for url in corpus.urls)
    assert "expense_ratio" in corpus.fact_types
    assert "nav" in corpus.fact_types
    assert "lock_in" in corpus.fact_types


def test_sixth_url_is_rejected_with_corpus_violation(tmp_path: Path) -> None:
    payload = _base_payload()
    extra = copy.deepcopy(payload["sources"][0])
    extra["slug"] = "sixth-url"
    extra["role"] = "extra"
    extra["url"] = "https://groww.in/mutual-funds/one-too-many"
    payload["sources"].append(extra)

    with pytest.raises(CorpusViolation, match="expected exactly 5 sources"):
        load_corpus(_write_sources(tmp_path, payload))


def test_disallowed_host_is_rejected(tmp_path: Path) -> None:
    payload = _base_payload()
    payload["sources"][1]["url"] = "https://example.com/mutual-funds/hdfc-large-cap"

    with pytest.raises(CorpusViolation, match="not in allowed_hosts"):
        load_corpus(_write_sources(tmp_path, payload))


def test_duplicate_slug_is_rejected(tmp_path: Path) -> None:
    payload = _base_payload()
    payload["sources"][2]["slug"] = payload["sources"][1]["slug"]

    with pytest.raises(CorpusViolation, match="duplicate slug"):
        load_corpus(_write_sources(tmp_path, payload))


def test_missing_required_field_is_rejected(tmp_path: Path) -> None:
    payload = _base_payload()
    del payload["sources"][0]["scheme_name"]

    with pytest.raises(CorpusViolation, match="missing fields"):
        load_corpus(_write_sources(tmp_path, payload))


def test_cli_check_exits_cleanly_on_invalid_corpus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = _base_payload()
    payload["sources"] = payload["sources"][:2]
    invalid_file = _write_sources(tmp_path, payload)
    monkeypatch.setenv("SOURCES_FILE", str(invalid_file))

    exit_code = pipeline_main(["check"])
    captured = capsys.readouterr()

    assert exit_code == 2
    assert "expected exactly 5 sources" in captured.err
    assert "Traceback" not in captured.err


def test_settings_work_without_groq_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("SOURCES_FILE", str(SOURCES_FILE))
    # A real .env may exist locally; this test must also pass without one.
    monkeypatch.setattr(
        Settings,
        "model_config",
        {**Settings.model_config, "env_file": str(tmp_path / "absent.env")},
    )
    settings = reload_settings()

    assert settings.groq_api_key is None
    assert settings.groq_model == "qwen/qwen3.8-27b"
    assert settings.embedding_dim == 384
    assert len(settings.sources) == EXPECTED_SOURCE_COUNT

    with pytest.raises(ConfigurationError, match="GROQ_API_KEY is missing"):
        settings.require_groq_api_key()


def test_settings_read_groq_key_when_present(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("SOURCES_FILE", str(SOURCES_FILE))
    settings = reload_settings()
    assert settings.require_groq_api_key() == "test-key-not-real"


def test_answer_out_contract() -> None:
    answer = AnswerOut(
        type="answer",
        answer="The lock-in is 3 years.",
        citation=Citation(title="HDFC ELSS", url="https://groww.in/mutual-funds/hdfc-elss"),
        last_updated="2026-11-29",
        disclaimer=DISCLAIMER,
        trace=TraceOut(request_id="p0", stages={"retrieval": {"k": 5}}),
    )
    assert answer.type == "answer"
    assert answer.trace.stages["retrieval"]["k"] == 5


def test_helpers() -> None:
    assert slugify("HDFC ELSS Tax Saver!") == "hdfc-elss-tax-saver"
    assert "T" in utc_now_iso()
