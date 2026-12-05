import json

from fastapi.testclient import TestClient

from tests.conftest import FakeAnalyzer
from triage.app import create_app


def make_client(settings, http_client, analyzer=None):
    app = create_app(settings, analyzer or FakeAnalyzer(), http_client)
    return TestClient(app), app


def test_firing_page_alert_is_triaged_and_audited(settings, http_client, payload_dict):
    analyzer = FakeAnalyzer()
    client, _ = make_client(settings, http_client, analyzer)
    with client:
        r = client.post("/alertmanager", json=payload_dict)
        assert r.status_code == 202
        rid = r.json()["accepted"][0]
        rec = client.get(f"/triage/{rid}").json()
    assert rec["result"]["confidence"] == "medium"
    assert len(analyzer.calls) == 1
    # Context reached the analyzer with secrets already stripped
    assert "hunter2" not in analyzer.calls[0][1]["logs"]
    with open(settings.audit_log_path) as fh:
        events = [json.loads(line)["event"] for line in fh]
    assert events == ["triage"]


def test_duplicate_and_low_severity_alerts_are_skipped(settings, http_client, payload_dict):
    client, _ = make_client(settings, http_client)
    with client:
        first = client.post("/alertmanager", json=payload_dict).json()
        again = client.post("/alertmanager", json=payload_dict).json()
        payload_dict["alerts"][0]["labels"]["severity"] = "ticket"
        payload_dict["alerts"][0]["fingerprint"] = "other"
        low = client.post("/alertmanager", json=payload_dict).json()
    assert len(first["accepted"]) == 1
    assert again["accepted"] == [] and again["skipped"] == ["ErrorBudgetBurnFast"]
    assert low["accepted"] == []


def test_resolved_alerts_are_skipped(settings, http_client, payload_dict):
    payload_dict["alerts"][0]["status"] = "resolved"
    client, _ = make_client(settings, http_client)
    with client:
        assert client.post("/alertmanager", json=payload_dict).json()["accepted"] == []


def test_approval_is_recorded_not_executed(settings, http_client, payload_dict):
    client, _ = make_client(settings, http_client)
    with client:
        rid = client.post("/alertmanager", json=payload_dict).json()["accepted"][0]
        r = client.post(f"/triage/{rid}/approve", json={"action_index": 1, "approved_by": "murali"})
        assert r.status_code == 200
        assert r.json()["command"] == "kubectl -n shop rollout undo deploy/checkout"
        bad = client.post(f"/triage/{rid}/approve", json={"action_index": 9, "approved_by": "murali"})
        assert bad.status_code == 400
        rec = client.get(f"/triage/{rid}").json()
    assert rec["approvals"][0]["approved_by"] == "murali"
    with open(settings.audit_log_path) as fh:
        events = [json.loads(line)["event"] for line in fh]
    assert events == ["triage", "approval"]


def test_analyzer_failure_is_stored_not_raised(settings, http_client, payload_dict):
    client, _ = make_client(settings, http_client, FakeAnalyzer(exc=RuntimeError("model declined")))
    with client:
        rid = client.post("/alertmanager", json=payload_dict).json()["accepted"][0]
        rec = client.get(f"/triage/{rid}").json()
        assert (
            client.post(f"/triage/{rid}/approve", json={"action_index": 0, "approved_by": "x"}).status_code
            == 404
        )
    assert rec["error"] == "model declined" and rec["result"] is None


def test_unknown_id_404(settings, http_client):
    client, _ = make_client(settings, http_client)
    with client:
        assert client.get("/triage/nope").status_code == 404


def test_metrics_endpoint(settings, http_client):
    client, _ = make_client(settings, http_client)
    with client:
        assert "triage_total" in client.get("/metrics/").text
