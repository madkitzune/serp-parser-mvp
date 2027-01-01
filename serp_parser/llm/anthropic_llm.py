"""Claude classifier using structured outputs (JSON schema enforced by the API)."""

from __future__ import annotations

import json

import anthropic

from ..config import Settings
from . import LabelResult, parse_label
from .prompt import OUTPUT_SCHEMA


class AnthropicClassifier:
    provider = "anthropic"

    def __init__(self, settings: Settings, http_client=None):
        if not settings.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is not set")
        # The SDK retries 429/5xx/connection errors with backoff on its own.
        self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=4, timeout=120,
                                          http_client=http_client)
        self.model = settings.anthropic_model

    def classify(self, system: str, user: str) -> LabelResult:
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=4000,
            system=system,
            messages=[{"role": "user", "content": user}],
            # Medium effort: borderline pages (media sites with casino sections, sponsored content)
            # were labeled inconsistently at "low"; the extra cost is about a cent per run.
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
            },
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("model refused to classify the page")
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("model output was truncated (max_tokens)")
        text = next(b.text for b in resp.content if b.type == "text")
        return parse_label(json.loads(text), resp.usage.input_tokens, resp.usage.output_tokens)
