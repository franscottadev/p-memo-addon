"""Per-project share state: not-shared (default) | shared | hidden. Stored in projects.json."""
from __future__ import annotations

import json
import os
import time
from typing import Dict, List, Optional

from .config import TTL_DAYS, Config
from .vault import slug

NOT_SHARED, SHARED, HIDDEN = "not-shared", "shared", "hidden"


def _now() -> float:
    return time.time()


def load(cfg: Config) -> Dict[str, dict]:
    try:
        data = json.loads(cfg.projects_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data.get("projects", {}) if isinstance(data, dict) else {}


def save(cfg: Config, projects: Dict[str, dict]) -> None:
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    tmp = cfg.projects_file.with_suffix(".tmp")
    tmp.write_text(json.dumps({"projects": projects}, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, cfg.projects_file)


def state_of(projects: Dict[str, dict], name: str) -> str:
    return projects.get(slug(name), {}).get("state", NOT_SHARED)


def set_state(cfg: Config, name: str, state: str) -> None:
    projects = load(cfg)
    name = slug(name)
    entry = projects.get(name, {})
    entry["state"] = state
    if state == SHARED:
        entry["shared_at"] = _now()
    else:
        entry.pop("shared_at", None)
    projects[name] = entry
    save(cfg, projects)


def shared_names(projects: Dict[str, dict]) -> List[str]:
    return sorted(n for n, e in projects.items() if e.get("state") == SHARED)


def expire(cfg: Config, ttl_days: int = TTL_DAYS, now: Optional[float] = None) -> List[str]:
    """Move shared projects older than the TTL back to not-shared. Returns expired names."""
    now = now if now is not None else _now()
    projects = load(cfg)
    expired = []
    for name, entry in projects.items():
        if entry.get("state") == SHARED and now - float(entry.get("shared_at", 0)) > ttl_days * 86400:
            entry["state"] = NOT_SHARED
            entry.pop("shared_at", None)
            expired.append(name)
    if expired:
        save(cfg, projects)
    return expired
