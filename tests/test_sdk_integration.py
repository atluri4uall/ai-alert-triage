"""Runs the real Anthropic SDK against a mocked HTTP transport.

Checks that the request the SDK builds has the fields we expect and that a JSON
response is parsed into TriageResult, without calling the API.
"""

import json

import anthropic
import httpx2
import pytest

from tests.conftest import SAMPLE_RESULT
from triage.analyzer import Analyzer

CTX = {"metric": "m", "logs": "l"}


@pytest.mark.anyio
async def test_real_sdk_request_and_parse(alert, settings):
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["path"] = request.url.path
        seen["beta"] = request.headers.get("anthropic-beta", "")
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200,
            json={
                "id": "msg_test",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": [{"type": "text", "text": SAMPLE_RESULT.model_dump_json()}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 10},
            },
        )

    client = anthropic.AsyncAnthropic(
        api_key="test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )
    result = await Analyzer(settings, client).analyze(alert, CTX)

    assert result == SAMPLE_RESULT
    assert seen["path"] == "/v1/messages"
    assert "server-side-fallback-2026-07-01" in seen["beta"]
    body = seen["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["fallbacks"] == "default"
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"


@pytest.fixture
def anyio_backend():
    return "asyncio"
