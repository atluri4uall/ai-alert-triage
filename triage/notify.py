"""Post the triage to Slack so it lands next to the page."""

from __future__ import annotations

import httpx

from .models import TriageRecord

_RISK_ICON = {"read_only": "🔍", "low": "🟡", "high": "🔴"}


def slack_message(record: TriageRecord, base_url: str) -> dict:
    r = record.result
    assert r is not None
    actions = "\n".join(
        f"{_RISK_ICON[a.risk.value]} {i}. {a.description}" + (f"\n    `{a.command}`" if a.command else "")
        for i, a in enumerate(r.suggested_actions, 1)
    )
    evidence = "\n".join(f"• {e}" for e in r.evidence[:5])
    text = (
        f"*{record.alert_name}*: AI triage (confidence: {r.confidence.value})\n"
        f"{r.summary}\n\n*Likely cause:* {r.likely_root_cause}\n\n*Evidence:*\n{evidence}\n\n"
        f"*Suggested actions* (nothing runs without approval):\n{actions}\n\n"
        f"Approve: `POST {base_url}/triage/{record.id}/approve`"
    )
    return {"text": text}


async def post_to_slack(client: httpx.AsyncClient, webhook_url: str, payload: dict) -> None:
    r = await client.post(webhook_url, json=payload, timeout=10)
    r.raise_for_status()
