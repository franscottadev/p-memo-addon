"""Read-only scan of the memo vault (markdown + YAML frontmatter). Never writes to the vault."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, List, Optional

import yaml

SKIP_DIRS = {"archived", "inactive", "graphify-out", ".obsidian", ".git"}
STAGING_TAGS = {"staging", "_uncertain"}
UNSCOPED = "_unscoped"


@dataclass
class Memory:
    id: str
    title: str
    type: str
    tags: List[str]
    created: str
    updated: str
    body: str
    project: str
    path: Path
    extra: dict = field(default_factory=dict)

    @property
    def is_staging(self) -> bool:
        """A note created by memo-bridge: quarantined AND stamped with its source client.
        Only these may ever be edited or deleted by this tool."""
        return "staging" in self.tags and any(t.startswith("src:") for t in self.tags)


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9._-]+", "-", name.strip().lower()).strip("-")
    return s or UNSCOPED


def _split_frontmatter(text: str):
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    try:
        meta = yaml.safe_load(text[3:end]) or {}
    except yaml.YAMLError:
        return {}, text
    body = text[end + 4 :].lstrip("\n")
    return (meta if isinstance(meta, dict) else {}), body


def project_of(tags: List[str], rel_parts: tuple) -> str:
    for t in tags:
        if isinstance(t, str) and t.startswith("project:"):
            return slug(t.split(":", 1)[1])
    if len(rel_parts) > 1:
        return slug(rel_parts[0])
    return UNSCOPED


def load_file(path: Path, root: Path) -> Optional[Memory]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    meta, body = _split_frontmatter(text)
    mid = str(meta.get("id") or "")
    if not mid:
        return None
    tags = [str(t) for t in (meta.get("tags") or [])]
    rel = path.relative_to(root).parts
    return Memory(
        id=mid,
        title=str(meta.get("title") or path.stem),
        type=str(meta.get("type") or "note"),
        tags=tags,
        created=str(meta.get("created") or ""),
        updated=str(meta.get("updated") or ""),
        body=body.strip(),
        project=project_of(tags, rel),
        path=path,
        extra=meta.get("extra") if isinstance(meta.get("extra"), dict) else {},
    )


def iter_memories(root: Path, include_staging: bool = False) -> Iterator[Memory]:
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root).parts
        if any(p in SKIP_DIRS or p.startswith(".") for p in rel[:-1]):
            continue
        mem = load_file(path, root)
        if mem is None:
            continue
        if mem.type == "secret":
            continue
        if not include_staging and (STAGING_TAGS & set(mem.tags)):
            continue
        yield mem
