"""Drive -> Mac: process inbox/requests (share/unshare) and inbox notes (-> quarantined memories)."""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from typing import Dict, List

from . import audit, memo_cli, projects as proj
from .config import MAX_NOTE_BYTES, MAX_NOTES_PER_RUN, Config
from .redact import redact
from .vault import UNSCOPED, iter_memories, slug

CLIENTS = {"chatgpt", "claude", "gemini", "codex"}
_REQ = re.compile(r"^(share|unshare)-(.+)\.md$")


def ensure_dirs(cfg: Config) -> None:
    for d in (cfg.inbox, cfg.requests, cfg.processed, cfg.out):
        d.mkdir(parents=True, exist_ok=True)


def _archive(cfg: Config, f: Path, suffix: str) -> None:
    dest_dir = cfg.processed / ("requests" if f.parent == cfg.requests else "")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{int(time.time())}-{f.stem}{suffix}{f.suffix}"
    shutil.move(str(f), str(dest))


def process_requests(cfg: Config) -> Dict[str, List[str]]:
    result = {"shared": [], "unshared": [], "rejected": []}
    if not cfg.requests.is_dir():
        return result
    known = {m.project for m in iter_memories(cfg.vault)} - {UNSCOPED}
    projects = proj.load(cfg)
    for f in sorted(cfg.requests.glob("*.md")):
        m = _REQ.match(f.name)
        if not m:
            _archive(cfg, f, ".rejected")
            result["rejected"].append(f.name)
            continue
        action, name = m.group(1), slug(m.group(2))
        if name not in known or proj.state_of(projects, name) == proj.HIDDEN:
            _archive(cfg, f, ".rejected")
            result["rejected"].append(name)
            audit.log(cfg, "request_rejected", project=name, action=action)
            continue
        proj.set_state(cfg, name, proj.SHARED if action == "share" else proj.NOT_SHARED)
        projects = proj.load(cfg)
        result["shared" if action == "share" else "unshared"].append(name)
        audit.log(cfg, "request_applied", project=name, action=action)
        _archive(cfg, f, ".ok")
    return result


def _derive(f: Path, text: str):
    prefix = f.stem.split("-", 1)[0].lower()
    client = prefix if prefix in CLIENTS else "unknown"
    lines = [ln for ln in text.splitlines()]
    first = next((ln for ln in lines if ln.strip()), f.stem)
    title = re.sub(r"^#+\s*", "", first).strip()[:120] or f.stem
    idx = lines.index(first) if first in lines else 0
    body = "\n".join(lines[idx + 1 :]).strip() or title
    return client, title, body


def _valid_text(f: Path):
    try:
        if f.stat().st_size > MAX_NOTE_BYTES or f.stat().st_size == 0:
            return None
        data = f.read_bytes()
        if b"\x00" in data:
            return None
        return data.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def process_notes(cfg: Config, runner=memo_cli.default_runner) -> Dict[str, list]:
    result = {"saved": [], "rejected": []}
    if not cfg.inbox.is_dir():
        return result
    files = [f for f in cfg.inbox.iterdir() if f.is_file() and f.suffix.lower() in {".md", ".txt"}]
    files.sort(key=lambda p: p.stat().st_mtime)
    for f in files[:MAX_NOTES_PER_RUN]:
        text = _valid_text(f)
        if text is None:
            _archive(cfg, f, ".rejected")
            result["rejected"].append(f.name)
            audit.log(cfg, "note_rejected", file=f.name)
            continue
        client, title, body = _derive(f, text)
        title, _ = redact(title)
        body, nred = redact(body)
        mid = memo_cli.save_staged(cfg.memo_bin, title, body, client, runner)
        if mid is None:
            result["rejected"].append(f.name)  # leave in place; retried next tick
            audit.log(cfg, "note_save_failed", file=f.name)
            continue
        _archive(cfg, f, f".{mid[:8]}")
        result["saved"].append(mid)
        audit.log(cfg, "note_staged", id=mid, client=client, redactions=nred)
    return result
