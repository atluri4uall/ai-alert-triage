"""Data shapes: the Alertmanager webhook payload in, the triage result out."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


# ---------- Alertmanager webhook (version 4) ----------
class Alert(BaseModel):
    status: str
    labels: dict[str, str]
    annotations: dict[str, str] = {}
    startsAt: datetime
    endsAt: datetime | None = None
    generatorURL: str = ""
    fingerprint: str = ""

    @property
    def name(self) -> str:
        return self.labels.get("alertname", "unknown")

    @property
    def severity(self) -> str:
        return self.labels.get("severity", "none")


class AlertmanagerPayload(BaseModel):
    version: str = "4"
    status: str
    receiver: str = ""
    groupKey: str = ""
    alerts: list[Alert]
    commonLabels: dict[str, str] = {}
    externalURL: str = ""


# ---------- What the model returns (enforced with structured outputs) ----------
class Confidence(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


class Risk(StrEnum):
    read_only = "read_only"  # e.g. kubectl describe, logs
    low = "low"  # e.g. restart one pod
    high = "high"  # e.g. rollback, scale down, delete


class SuggestedAction(BaseModel):
    description: str
    command: str = Field(description="Exact command an engineer would run, or empty if none")
    risk: Risk


class TriageResult(BaseModel):
    summary: str = Field(description="Two or three sentences an on-call engineer can read in 10 seconds")
    likely_root_cause: str
    confidence: Confidence
    evidence: list[str] = Field(description="Specific metric values or log lines that support the cause")
    suggested_actions: list[SuggestedAction]
    missing_information: list[str] = Field(
        description="What the engineer should check that the context did not include"
    )


class TriageRecord(BaseModel):
    """Stored per alert: the result plus who approved which action."""

    id: str
    alert_name: str
    fingerprint: str
    created_at: datetime
    result: TriageResult | None = None
    error: str | None = None
    approvals: list[dict] = []
