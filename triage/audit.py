"""Append-only audit trail: every triage and every human approval is one JSON line."""

from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime

_lock = threading.Lock()


def write(path: str, event: str, **fields) -> None:
    record = {"ts": datetime.now(UTC).isoformat(), "event": event, **fields}
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with _lock, open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str) + "\n")
