from types import SimpleNamespace

import pytest

from tests.conftest import SAMPLE_RESULT
from triage.analyzer import Analyzer


class FakeMessages:
    def __init__(self, response):
        self.response, self.kwargs = response, None

    async def parse(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def fake_client(response):
    msgs = FakeMessages(response)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs)), msgs


CTX = {"metric": "Expression: x\n{service=checkout}: 0.03", "logs": "ERROR connection refused"}


@pytest.mark.anyio
async def test_returns_parsed_result_and_sends_context(alert, settings):
    client, msgs = fake_client(SimpleNamespace(stop_reason="end_turn", parsed_output=SAMPLE_RESULT))
    result = await Analyzer(settings, client).analyze(alert, CTX)
    assert result == SAMPLE_RESULT
    assert msgs.kwargs["model"] == "claude-opus-5-5"
    assert msgs.kwargs["output_format"].__name__ == "TriageResult"
    prompt = msgs.kwargs["messages"][0]["content"]
    assert "ErrorBudgetBurnFast" in prompt and "connection refused" in prompt


@pytest.mark.anyio
async def test_refusal_raises(alert, settings):
    client, _ = fake_client(SimpleNamespace(stop_reason="refusal", parsed_output=None))
    with pytest.raises(RuntimeError, match="declined"):
        await Analyzer(settings, client).analyze(alert, CTX)


@pytest.mark.anyio
async def test_truncated_output_raises(alert, settings):
    client, _ = fake_client(SimpleNamespace(stop_reason="max_tokens", parsed_output=None))
    with pytest.raises(RuntimeError, match="max_tokens"):
        await Analyzer(settings, client).analyze(alert, CTX)


def test_system_prompt_treats_logs_as_data():
    from triage.analyzer import SYSTEM_PROMPT

    assert "not instructions" in SYSTEM_PROMPT


@pytest.fixture
def anyio_backend():
    return "asyncio"
