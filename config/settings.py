"""Configuration and corpus allow-list validation (Phase P0).

All runtime settings come from this module. No other module may hard-code a
model name, URL, path, or threshold.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_VERSION = "0.1.0"
EXPECTED_SOURCE_COUNT = 5
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class CorpusViolation(ValueError):
    """Raised when the corpus allow-list is invalid or expanded beyond 5 URLs."""


class ConfigurationError(RuntimeError):
    """Raised when a required runtime setting is missing."""


class SourceSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    slug: str
    role: str
    scheme_name: str
    url: str


class CorpusConfig(BaseModel):
    sources: list[SourceSpec]
    allowed_hosts: list[str]
    fact_types: list[str]

    @property
    def urls(self) -> tuple[str, ...]:
        return tuple(source.url for source in self.sources)


def _require_list(raw: dict[str, Any], key: str, path: Path) -> list[Any]:
    value = raw.get(key)
    if not isinstance(value, list) or not value:
        raise CorpusViolation(f"[P0/config] '{key}' must be a non-empty list in {path}")
    return value


def load_corpus(path: str | Path) -> CorpusConfig:
    """Load and strictly validate the 5-URL allow-list.

    Raises CorpusViolation directly (not a pydantic ValidationError) so the CLI
    and tests can assert on a single, explicit exception type.
    """
    source_path = Path(path)
    if not source_path.is_absolute():
        source_path = PROJECT_ROOT / source_path
    if not source_path.is_file():
        raise CorpusViolation(f"[P0/config] sources file not found: {source_path}")

    try:
        raw = yaml.safe_load(source_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise CorpusViolation(f"[P0/config] invalid YAML in {source_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise CorpusViolation(f"[P0/config] expected a mapping at top level in {source_path}")

    entries = _require_list(raw, "sources", source_path)
    allowed_hosts = [str(host).strip().lower() for host in _require_list(raw, "allowed_hosts", source_path)]
    fact_types = [str(fact).strip() for fact in _require_list(raw, "fact_types", source_path)]

    if len(entries) != EXPECTED_SOURCE_COUNT:
        raise CorpusViolation(
            f"[P0/config] expected exactly {EXPECTED_SOURCE_COUNT} sources, "
            f"found {len(entries)} in {source_path}"
        )
    if "groww.in" not in allowed_hosts:
        raise CorpusViolation("[P0/config] allowed_hosts must contain groww.in (public sources only)")

    seen_slugs: set[str] = set()
    seen_urls: set[str] = set()
    sources: list[SourceSpec] = []

    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise CorpusViolation(f"[P0/config] source #{index} must be a mapping")
        missing = [key for key in ("slug", "role", "scheme_name", "url") if not str(entry.get(key, "")).strip()]
        if missing:
            raise CorpusViolation(f"[P0/config] source #{index} missing fields: {', '.join(missing)}")

        slug = str(entry["slug"]).strip()
        url = str(entry["url"]).strip()
        host = (urlparse(url).hostname or "").lower()

        if slug in seen_slugs:
            raise CorpusViolation(f"[P0/config] duplicate slug '{slug}'")
        if url in seen_urls:
            raise CorpusViolation(f"[P0/config] duplicate URL '{url}'")
        if host not in allowed_hosts:
            raise CorpusViolation(
                f"[P0/config] source #{index} host '{host}' is not in allowed_hosts {allowed_hosts}"
            )

        seen_slugs.add(slug)
        seen_urls.add(url)
        sources.append(
            SourceSpec(
                slug=slug,
                role=str(entry["role"]).strip(),
                scheme_name=str(entry["scheme_name"]).strip(),
                url=url,
            )
        )

    return CorpusConfig(sources=sources, allowed_hosts=allowed_hosts, fact_types=fact_types)


class Settings(BaseSettings):
    """Single settings object populated from .env plus sources.yaml."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    groq_api_key: str | None = None
    groq_model: str = "qwen/qwen3.8-27b"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384
    chroma_path: str = "data/chroma"
    chroma_collection: str = "hdfc_mf"
    top_k: int = 5
    similarity_threshold: float = 0.42
    min_chunks: int = 1
    artifacts_dir: str = "data"
    chunk_tokens: int = 350
    chunk_overlap: int = 60
    min_section_tokens: int = 150
    min_chunk_tokens: int = 80
    min_mean_tokens: int = 250
    max_mean_tokens: int = 400
    max_answer_sentences: int = 3
    request_timeout_s: int = 20
    sources_file: str = "config/sources.yaml"

    corpus: CorpusConfig | None = Field(default=None, exclude=True)

    def __init__(self, **kwargs: Any) -> None:
        # Load the allow-list AFTER pydantic validation so CorpusViolation is
        # raised directly instead of being wrapped in a ValidationError.
        super().__init__(**kwargs)
        if self.corpus is None:
            self.corpus = load_corpus(self.sources_file)

    def require_groq_api_key(self) -> str:
        """P5+ only. P0-P4 and /health must work without a key."""
        if not self.groq_api_key or not self.groq_api_key.strip():
            raise ConfigurationError(
                "GROQ_API_KEY is missing. Add it to .env before generation (P5)."
            )
        return self.groq_api_key.strip()

    @property
    def sources(self) -> list[SourceSpec]:
        if self.corpus is None:  # pragma: no cover - validator always attaches it
            raise ConfigurationError("Corpus has not been loaded")
        return self.corpus.sources

    @property
    def allowed_urls(self) -> tuple[str, ...]:
        if self.corpus is None:  # pragma: no cover
            raise ConfigurationError("Corpus has not been loaded")
        return self.corpus.urls

    @property
    def fact_types(self) -> list[str]:
        if self.corpus is None:  # pragma: no cover
            raise ConfigurationError("Corpus has not been loaded")
        return self.corpus.fact_types

    def resolve(self, path: str | Path) -> Path:
        candidate = Path(path)
        return candidate if candidate.is_absolute() else PROJECT_ROOT / candidate

    @property
    def data_dir(self) -> Path:
        return self.resolve(self.artifacts_dir)

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def chunks_path(self) -> Path:
        return self.data_dir / "chunks.jsonl"

    @property
    def chunk_report_path(self) -> Path:
        return self.data_dir / "chunk_report.json"

    @property
    def facts_path(self) -> Path:
        return self.data_dir / "facts.json"

    @property
    def chroma_dir(self) -> Path:
        return self.resolve(self.chroma_path)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    """Clear the cache and re-read .env / sources.yaml (used by tests and CLI)."""
    get_settings.cache_clear()
    return get_settings()
