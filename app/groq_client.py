"""Thin Groq wrapper with env-driven model/key and one retry (P5)."""

from __future__ import annotations

from typing import Any

from config.settings import ConfigurationError, Settings, get_settings
from config.prompts import RETRY_INSTRUCTION

_RETRYABLE = ("ratelimiterror", "apitimeouterror", "apiconnectionerror", "timeout")


class GroqGenerationError(RuntimeError):
    """Raised when Groq cannot produce a usable response."""


class GroqClient:
    """Small, mockable seam around the Groq SDK."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _sdk(self) -> Any:
        try:
            from groq import Groq
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise GroqGenerationError(
                "[P5/generation] missing dependency — run 'python -m pip install -e \".[llm]\"'"
            ) from exc
        return Groq(
            api_key=self.settings.require_groq_api_key(),
            timeout=self.settings.request_timeout_s,
            max_retries=0,
        )

    def generate(self, system: str, user: str) -> str:
        """Return raw assistant text; retry once on rate-limit or timeout."""
        client = self._sdk()
        for attempt in range(2):
            try:
                response = client.chat.completions.create(
                    model=self.settings.groq_model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    temperature=0,
                    max_tokens=300,
                    timeout=self.settings.request_timeout_s,
                )
                text = response.choices[0].message.content
                if not text or not text.strip():
                    raise GroqGenerationError("[P5/generation] Groq returned an empty response")
                return text.strip()
            except ConfigurationError:
                raise
            except Exception as exc:
                retryable = type(exc).__name__.lower() in _RETRYABLE
                if attempt == 0 and retryable:
                    continue
                raise GroqGenerationError(f"[P5/generation] Groq call failed: {exc}") from exc
        raise GroqGenerationError("[P5/generation] Groq retries exhausted")  # pragma: no cover

    def generate_with_retry(
        self, system: str, user: str, errors: list[str]
    ) -> str:
        correction = RETRY_INSTRUCTION.format(errors="; ".join(errors))
        return self.generate(system, f"{user}\n\n{correction}")
