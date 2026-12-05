import pytest

from triage.context import ContextCollector, alert_expr, loki_selector


def test_alert_expr_from_generator_url(alert):
    assert alert_expr(alert) == 'service:sli_error_ratio:rate1h{service="checkout"} > 0.0144'


def test_loki_selector_prefers_pod_then_service(alert):
    assert loki_selector(alert) == '{namespace="shop", app="checkout"}'
    alert.labels["pod"] = "checkout-7d9f"
    assert loki_selector(alert) == '{namespace="shop", pod="checkout-7d9f"}'


def test_loki_selector_needs_namespace(alert):
    del alert.labels["namespace"]
    assert loki_selector(alert) is None


@pytest.mark.anyio
async def test_collect_gets_metric_and_redacted_logs(alert, settings, http_client):
    ctx = await ContextCollector(settings, http_client).collect(alert)
    assert "last=0.0300" in ctx["metric"]
    assert "timeout calling payments" in ctx["logs"]
    assert "hunter2" not in ctx["logs"]


@pytest.mark.anyio
async def test_backend_failure_is_reported_not_raised(alert, settings):
    import httpx

    broken = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    ctx = await ContextCollector(settings, broken).collect(alert)
    assert ctx["metric"].startswith("Prometheus query failed")
    assert ctx["logs"].startswith("Loki query failed")


@pytest.fixture
def anyio_backend():
    return "asyncio"
