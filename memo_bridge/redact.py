"""Best-effort secret redaction applied to everything leaving (export) or entering (ingest)."""
from __future__ import annotations

import re
from typing import List, Tuple

_PATTERNS: List[Tuple[str, "re.Pattern[str]"]] = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("openai-anthropic-key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("bearer", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    ("url-credentials", re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s:/@]+:[^\s@]+@")),
    (
        "assigned-secret",
        re.compile(
            r"(?i)\b([A-Za-z0-9_.-]*(?:password|passwd|secret|token|api[_-]?key|apikey|private[_-]?key)[A-Za-z0-9_.-]*)"
            r"(\s*[:=]\s*)(['\"]?)([^\s'\"]{8,})\3"
        ),
    ),
]

PLACEHOLDER = "[REDACTED]"


def redact(text: str) -> Tuple[str, int]:
    """Return (clean_text, number_of_redactions)."""
    count = 0
    out = text
    for name, pat in _PATTERNS:
        if name == "assigned-secret":
            out, n = pat.subn(lambda m: f"{m.group(1)}{m.group(2)}{PLACEHOLDER}", out)
        elif name == "url-credentials":
            out, n = pat.subn(lambda m: f"{m.group(1)}{PLACEHOLDER}@", out)
        else:
            out, n = pat.subn(PLACEHOLDER, out)
        count += n
    return out, count
