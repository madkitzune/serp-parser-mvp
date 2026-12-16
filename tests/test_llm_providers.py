"""Request/response wiring of the real LLM clients, checked against a fake HTTP transport (no network)."""

import dataclasses
import json

import httpx

from serp_parser.llm.prompt import OUTPUT_SCHEMA

LABEL = {"site_type": "affiliate_review", "relevant": True, "confidence": 0.92, "reason": "Рейтинг казино",
         "brands": ["Betway"], "contact_email": "", "contact_url": ""}


def test_anthropic_request_shape(mock_settings):
    from serp_parser.llm.anthropic_llm import AnthropicClassifier
    seen = {}

    try:  # anthropic>=1.0 ships its own HTTP stack (httpx2); older releases use httpx
        import httpx2 as http
    except ImportError:
        http = httpx

    def handler(request):
        seen["body"] = json.loads(request.content)
        return http.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
            "content": [{"type": "text", "text": json.dumps(LABEL)}], "stop_reason": "end_turn",
            "stop_sequence": None, "usage": {"input_tokens": 1200, "output_tokens": 80}})

    settings = dataclasses.replace(mock_settings, anthropic_api_key="test")
    clf = AnthropicClassifier(settings, http_client=http.Client(transport=http.MockTransport(handler)))
    res = clf.classify("sys", "user")
    assert res.relevant and res.brands == ["Betway"] and res.input_tokens == 1200
    body = seen["body"]
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"]["format"]["schema"] == OUTPUT_SCHEMA
    assert "temperature" not in body


def test_openai_request_shape(mock_settings):
    from serp_parser.llm.openai_llm import OpenAIClassifier
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "id": "c1", "object": "chat.completion", "created": 0, "model": "gpt-5-mini",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": json.dumps(LABEL), "refusal": None}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 70, "total_tokens": 1070}})

    settings = dataclasses.replace(mock_settings, openai_api_key="test")
    clf = OpenAIClassifier(settings, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    res = clf.classify("sys", "user")
    assert res.confidence == 0.92 and res.output_tokens == 70
    assert seen["body"]["response_format"]["json_schema"]["strict"] is True
