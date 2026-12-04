"""CORE.md selection. Stored in the bridge's own state file, never by tagging vault memories."""
from __future__ import annotations

import json
import os
from typing import List

from .config import Config


def _file(cfg: Config):
    return cfg.state_dir / "core.json"


def load(cfg: Config) -> List[str]:
    try:
        data = json.loads(_file(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ids = data.get("ids", []) if isinstance(data, dict) else []
    return [str(i) for i in ids]


def save(cfg: Config, ids: List[str]) -> None:
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    tmp = _file(cfg).with_suffix(".tmp")
    tmp.write_text(json.dumps({"ids": sorted(set(ids))}, indent=2), encoding="utf-8")
    os.replace(tmp, _file(cfg))


def add(cfg: Config, mem_id: str) -> None:
    save(cfg, load(cfg) + [mem_id])


def remove(cfg: Config, mem_id: str) -> None:
    save(cfg, [i for i in load(cfg) if i != mem_id])
