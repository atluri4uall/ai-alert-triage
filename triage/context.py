"""Gather the evidence an engineer would look at first: the alert's own metric and recent logs."""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx

from .config import Settings
from .models import Alert
from .redact import redact


def alert_expr(alert: Alert) -> str | None:
    """Alertmanager's generatorURL links to the Prometheus graph page with the rule's expr as g0.expr."""
    if not alert.generatorURL:
        return None
    qs = parse_qs(urlparse(alert.generatorURL).query)
    exprs = qs.get("g0.expr")
    return exprs[0] if exprs else None


def loki_selector(alert: Alert) -> str | None:
    """Build a LogQL stream selector from the alert's labels. No namespace means no safe selector."""
    ns = alert.labels.get("namespace")
    if not ns:
        return None
    parts = [f'namespace="{ns}"']
    if pod := alert.labels.get("pod"):
        parts.append(f'pod="{pod}"')
    elif app := alert.labels.get("service") or alert.labels.get("app"):
        parts.append(f'app="{app}"')
    return "{" + ", ".join(parts) + "}"


class ContextCollector:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.s = settings
        self.http = client

    async def metric_series(self, alert: Alert) -> str:
        expr = alert_expr(alert)
        if not expr:
            return "No PromQL expression found on the alert."
        end = alert.startsAt + timedelta(minutes=5)
        start = alert.startsAt - timedelta(minutes=self.s.lookback_minutes)
        try:
            r = await self.http.get(
                f"{self.s.prometheus_url}/api/v1/query_range",
                params={"query": expr, "start": start.timestamp(), "end": end.timestamp(), "step": "60s"},
            )
            r.raise_for_status()
            result = r.json()["data"]["result"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            return f"Prometheus query failed: {exc}"
        if not result:
            return f"Expression `{expr}` returned no series in the window."
        lines = [f"Expression: {expr}"]
        for series in result[:5]:
            labels = ",".join(f"{k}={v}" for k, v in series["metric"].items())
            values = [v for _, v in series["values"]]
            # Keep every 5th point: enough to see the shape without flooding the prompt
            lines.append(f"{{{labels}}}: {', '.join(values[::5])} (last={values[-1]})")
        return "\n".join(lines)

    async def recent_logs(self, alert: Alert) -> str:
        selector = loki_selector(alert)
        if not selector:
            return "No namespace label on the alert, so logs were not queried."
        query = selector + ' |~ "(?i)(error|exception|fail|fatal|panic|timeout|refused|oom)"'
        end = alert.startsAt + timedelta(minutes=5)
        start = alert.startsAt - timedelta(minutes=self.s.lookback_minutes)
        try:
            r = await self.http.get(
                f"{self.s.loki_url}/loki/api/v1/query_range",
                params={
                    "query": query,
                    "start": int(start.timestamp() * 1e9),
                    "end": int(end.timestamp() * 1e9),
                    "limit": self.s.max_log_lines,
                    "direction": "backward",
                },
            )
            r.raise_for_status()
            streams = r.json()["data"]["result"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            return f"Loki query failed: {exc}"
        lines = [line for s in streams for _, line in s["values"]]
        if not lines:
            return f"No error-like log lines for {selector} in the window."
        return redact("\n".join(lines[: self.s.max_log_lines]))

    async def collect(self, alert: Alert) -> dict[str, str]:
        return {
            "metric": await self.metric_series(alert),
            "logs": await self.recent_logs(alert),
        }
