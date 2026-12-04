"""Review quarantined remote notes: list / accept / reject."""
from __future__ import annotations

from typing import List, Optional

from . import audit, memo_cli
from .config import Config
from .vault import STAGING_TAGS, Memory, iter_memories


def list_staging(cfg: Config) -> List[Memory]:
    """Only notes created by memo-bridge (staging + src:<client>)."""
    return [m for m in iter_memories(cfg.vault, include_staging=True) if m.is_staging]


def _find(cfg: Config, prefix: str) -> Optional[Memory]:
    """Resolve an id prefix to exactly one bridge-created note. Anything else is untouchable."""
    if len(prefix) < 6:
        return None
    hits = [m for m in list_staging(cfg) if m.id.startswith(prefix)]
    return hits[0] if len(hits) == 1 else None


def accept(cfg: Config, prefix: str, project: Optional[str] = None, runner=memo_cli.default_runner) -> bool:
    m = _find(cfg, prefix)
    if m is None:
        return False
    tags = [t for t in m.tags if t not in STAGING_TAGS and not t.startswith("project:")]
    if project:
        tags.append(f"project:{project}")
    ok = memo_cli.edit_tags(cfg.memo_bin, m.id, tags, runner)
    audit.log(cfg, "inbox_accept", id=m.id, ok=ok, project=project)
    return ok


def reject(cfg: Config, prefix: str, runner=memo_cli.default_runner) -> bool:
    m = _find(cfg, prefix)
    if m is None:
        return False
    ok = memo_cli.delete(cfg.memo_bin, m.id, runner)
    audit.log(cfg, "inbox_reject", id=m.id, ok=ok)
    return ok
