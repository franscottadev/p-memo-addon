"""Append-only local audit log (jsonl). Never logs memory bodies."""
from __future__ import annotations

import json
import time

from .config import Config


def log(cfg: Config, event: str, **fields) -> None:
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, **fields}
    with open(cfg.audit_file, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
