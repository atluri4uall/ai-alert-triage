"""Settings come from environment variables so the same image runs in every cluster."""

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    prometheus_url: str = field(
        default_factory=lambda: os.getenv(
            "PROMETHEUS_URL", "http://kube-prometheus-stack-prometheus.monitoring.svc:9090"
        )
    )
    loki_url: str = field(default_factory=lambda: os.getenv("LOKI_URL", "http://loki-gateway.monitoring.svc"))
    slack_webhook_url: str | None = field(default_factory=lambda: os.getenv("SLACK_WEBHOOK_URL"))
    model: str = field(default_factory=lambda: os.getenv("CLAUDE_MODEL", "claude-opus-5-5"))
    effort: str = field(default_factory=lambda: os.getenv("CLAUDE_EFFORT", "medium"))
    lookback_minutes: int = field(default_factory=lambda: int(os.getenv("LOOKBACK_MINUTES", "30")))
    max_log_lines: int = field(default_factory=lambda: int(os.getenv("MAX_LOG_LINES", "200")))
    audit_log_path: str = field(
        default_factory=lambda: os.getenv("AUDIT_LOG_PATH", "/var/log/triage/audit.jsonl")
    )
    # Only alerts with these severities are sent to the model; the rest are acknowledged and skipped
    severities: tuple[str, ...] = field(
        default_factory=lambda: tuple(os.getenv("TRIAGE_SEVERITIES", "page,critical").split(","))
    )
