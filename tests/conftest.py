import json
import pathlib

import httpx
import pytest

from triage.config import Settings
from triage.models import AlertmanagerPayload, TriageResult

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def payload_dict():
    return json.loads((EXAMPLES / "alert-crashloop.json").read_text())


@pytest.fixture
def alert(payload_dict):
    return AlertmanagerPayload.model_validate(payload_dict).alerts[0]


@pytest.fixture
def settings(tmp_path):
    return Settings(
        prometheus_url="http://prom", loki_url="http://loki", audit_log_path=str(tmp_path / "audit.jsonl")
    )


def fake_backend(request: httpx.Request) -> httpx.Response:
    """Stands in for Prometheus and Loki."""
    if request.url.host == "prom":
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": [
                        {
                            "metric": {"service": "checkout"},
                            "values": [[i, f"{0.001 * (i + 1):.4f}"] for i in range(30)],
                        }
                    ],
                },
            },
        )
    if request.url.host == "loki":
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "resultType": "streams",
                    "result": [
                        {
                            "stream": {"pod": "checkout-7d9f"},
                            "values": [
                                ["1", "ERROR connection refused to postgres://app:hunter2@db:5432/orders"],
                                ["2", "ERROR timeout calling payments after 5s"],
                            ],
                        }
                    ],
                },
            },
        )
    return httpx.Response(404)


@pytest.fixture
def http_client():
    return httpx.AsyncClient(transport=httpx.MockTransport(fake_backend))


SAMPLE_RESULT = TriageResult.model_validate(
    {
        "summary": "Checkout is returning 5xx because it cannot reach Postgres.",
        "likely_root_cause": "Database connections are being refused.",
        "confidence": "medium",
        "evidence": ["error ratio rose from 0.1% to 3%", "ERROR connection refused to postgres"],
        "suggested_actions": [
            {
                "description": "Check database pod status",
                "command": "kubectl -n shop get pods -l app=postgres",
                "risk": "read_only",
            },
            {
                "description": "Roll back checkout",
                "command": "kubectl -n shop rollout undo deploy/checkout",
                "risk": "high",
            },
        ],
        "missing_information": ["database metrics"],
    }
)


class FakeAnalyzer:
    def __init__(self, result=SAMPLE_RESULT, exc=None):
        self.result, self.exc, self.calls = result, exc, []

    async def analyze(self, alert, context):
        self.calls.append((alert, context))
        if self.exc:
            raise self.exc
        return self.result
