"""HTTP entry point.

POST /alertmanager            Alertmanager webhook receiver
GET  /triage/{id}             the stored triage for one alert
POST /triage/{id}/approve     an engineer records which suggested action they approve
GET  /metrics                 Prometheus metrics for this service
"""

from __future__ import annotations

import hashlib
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from prometheus_client import Counter, Histogram, make_asgi_app
from pydantic import BaseModel

from . import audit
from .analyzer import Analyzer
from .config import Settings
from .context import ContextCollector
from .models import Alert, AlertmanagerPayload, TriageRecord
from .notify import post_to_slack, slack_message

log = logging.getLogger("triage")

TRIAGES = Counter("triage_total", "Triage attempts", ["alertname", "outcome"])
TRIAGE_SECONDS = Histogram("triage_duration_seconds", "Time to gather context and analyze")
APPROVALS = Counter("triage_approvals_total", "Actions approved by engineers", ["risk"])


class Approval(BaseModel):
    action_index: int
    approved_by: str
    note: str = ""


def record_id(alert: Alert) -> str:
    key = f"{alert.fingerprint or alert.name}:{alert.startsAt.isoformat()}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def create_app(
    settings: Settings | None = None,
    analyzer: Analyzer | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    settings = settings or Settings()
    store: dict[str, TriageRecord] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.http = http_client or httpx.AsyncClient(timeout=15)
        app.state.analyzer = analyzer or Analyzer(settings)
        yield
        if http_client is None:
            await app.state.http.aclose()

    app = FastAPI(title="ai-alert-triage", lifespan=lifespan)
    app.mount("/metrics", make_asgi_app())
    app.state.store = store

    async def run_triage(alert: Alert, rid: str, base_url: str) -> None:
        record = store[rid]
        with TRIAGE_SECONDS.time():
            try:
                context = await ContextCollector(settings, app.state.http).collect(alert)
                record.result = await app.state.analyzer.analyze(alert, context)
                TRIAGES.labels(alert.name, "ok").inc()
            except Exception as exc:  # one bad alert must not take down the receiver
                record.error = str(exc)
                TRIAGES.labels(alert.name, "error").inc()
                log.exception("triage failed for %s", alert.name)
        audit.write(
            settings.audit_log_path,
            "triage",
            id=rid,
            alert=alert.name,
            confidence=record.result.confidence.value if record.result else None,
            error=record.error,
        )
        if record.result and settings.slack_webhook_url:
            try:
                await post_to_slack(
                    app.state.http, settings.slack_webhook_url, slack_message(record, base_url)
                )
            except httpx.HTTPError:
                log.exception("slack post failed")

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.post("/alertmanager", status_code=202)
    async def alertmanager(payload: AlertmanagerPayload, tasks: BackgroundTasks, request: Request):
        accepted, skipped = [], []
        for alert in payload.alerts:
            if alert.status != "firing" or alert.severity not in settings.severities:
                skipped.append(alert.name)
                continue
            rid = record_id(alert)
            if rid in store:  # Alertmanager re-sends on every group_interval; triage once
                skipped.append(alert.name)
                continue
            store[rid] = TriageRecord(
                id=rid, alert_name=alert.name, fingerprint=alert.fingerprint, created_at=datetime.now(UTC)
            )
            tasks.add_task(run_triage, alert, rid, str(request.base_url).rstrip("/"))
            accepted.append(rid)
        return {"accepted": accepted, "skipped": skipped}

    @app.get("/triage/{rid}")
    async def get_triage(rid: str) -> TriageRecord:
        if rid not in store:
            raise HTTPException(404, "unknown triage id")
        return store[rid]

    @app.post("/triage/{rid}/approve")
    async def approve(rid: str, body: Approval):
        record = store.get(rid)
        if record is None or record.result is None:
            raise HTTPException(404, "no completed triage with that id")
        actions = record.result.suggested_actions
        if not 0 <= body.action_index < len(actions):
            raise HTTPException(400, f"action_index must be 0-{len(actions) - 1}")
        action = actions[body.action_index]
        entry = {
            "action": action.model_dump(mode="json"),
            "approved_by": body.approved_by,
            "note": body.note,
            "at": datetime.now(UTC).isoformat(),
        }
        record.approvals.append(entry)
        APPROVALS.labels(action.risk.value).inc()
        audit.write(settings.audit_log_path, "approval", id=rid, **entry)
        # Recording approval does not execute the command. The engineer runs it,
        # or a separate, access-controlled runner picks up approved actions.
        return {"status": "approved", "command": action.command}

    return app


app = create_app()
