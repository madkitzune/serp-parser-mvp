"""OpenAI classifier using strict JSON-schema response format."""

from __future__ import annotations

import json

import openai

from ..config import Settings
from . import LabelResult, parse_label
from .prompt import OUTPUT_SCHEMA


class OpenAIClassifier:
    provider = "openai"

    def __init__(self, settings: Settings, http_client=None):
        if not settings.openai_api_key:
            raise ValueError("OPENAI_API_KEY is not set")
        self.client = openai.OpenAI(api_key=settings.openai_api_key, max_retries=4, timeout=120,
                                    http_client=http_client)
        self.model = settings.openai_model

    def classify(self, system: str, user: str) -> LabelResult:
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "page_label", "strict": True, "schema": OUTPUT_SCHEMA},
            },
        )
        choice = resp.choices[0]
        if getattr(choice.message, "refusal", None):
            raise RuntimeError(f"model refused: {choice.message.refusal}")
        usage = resp.usage
        return parse_label(json.loads(choice.message.content),
                           usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0)
