"""LLM classifiers. All providers return the same `LabelResult`."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from ..config import Settings


@dataclass
class LabelResult:
    site_type: str
    relevant: bool
    confidence: float
    reason: str
    brands: list[str] = field(default_factory=list)
    contact_email: str = ""
    contact_url: str = ""
    page_blocked: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


class Classifier(Protocol):
    provider: str
    model: str

    def classify(self, system: str, user: str) -> LabelResult: ...


def parse_label(data: dict, input_tokens: int = 0, output_tokens: int = 0) -> LabelResult:
    from .prompt import RELEVANT_TYPES

    confidence = float(data.get("confidence") or 0)
    site_type = str(data.get("site_type") or "other")
    return LabelResult(
        site_type=site_type,
        # One source of truth: relevance follows the site type, so the two can never contradict.
        relevant=site_type in RELEVANT_TYPES,
        confidence=min(max(confidence, 0.0), 1.0),
        reason=str(data.get("reason") or "").strip(),
        brands=[str(b).strip() for b in data.get("brands") or [] if str(b).strip()],
        contact_email=str(data.get("contact_email") or "").strip(),
        contact_url=str(data.get("contact_url") or "").strip(),
        page_blocked=bool(data.get("page_blocked")),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def build_classifier(settings: Settings) -> Classifier:
    if settings.llm_provider == "anthropic":
        from .anthropic_llm import AnthropicClassifier
        return AnthropicClassifier(settings)
    if settings.llm_provider == "openai":
        from .openai_llm import OpenAIClassifier
        return OpenAIClassifier(settings)
    if settings.llm_provider == "mock":
        from .mock import MockClassifier
        return MockClassifier()
    raise ValueError(f"Unknown LLM_PROVIDER: {settings.llm_provider!r}")
