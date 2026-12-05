"""Strip secrets from log lines before they leave the cluster.

Logs sometimes carry tokens, passwords or connection strings. Anything matching
these patterns is replaced before the context is sent to the model or Slack.
"""

import re

_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"(?i)(authorization:\s*bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED]"),
    (
        re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)(\s*[=:]\s*)([^\s,;\"']+)"),
        r"\1\2[REDACTED]",
    ),
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)([^:/\s]+):([^@/\s]+)@"), r"\1\2:[REDACTED]@"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), "[REDACTED_JWT]"),
]


def redact(text: str) -> str:
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text
