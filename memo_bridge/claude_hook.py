"""Claude Code SessionStart hook -> `memo-bridge tick --background`.
Edits ~/.claude/settings.json surgically: only adds/removes its own entry, backs the file up once,
refuses to touch a file it cannot parse."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Optional

EVENT = "SessionStart"
TICK_ARGS = "tick --background"


def settings_path() -> Path:
    return Path.home() / ".claude" / "settings.json"


def hook_command() -> str:
    exe = shutil.which("memo-bridge")
    base = f'"{exe}"' if exe else f'"{sys.executable}" -m memo_bridge.cli'
    return f"{base} {TICK_ARGS}"


def _ours(hook: dict) -> bool:
    cmd = str(hook.get("command", ""))
    return hook.get("type") == "command" and f" {TICK_ARGS}" in cmd and ("memo-bridge" in cmd or "memo_bridge" in cmd)


def _load(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _save(path: Path, data: dict) -> None:
    backup = path.with_name(path.name + ".memo-bridge.bak")
    if not backup.exists():
        shutil.copy2(path, backup)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def status(path: Optional[Path] = None) -> str:
    path = path or settings_path()
    if not path.exists():
        return "no-claude-code"
    data = _load(path)
    if data is None:
        return "unreadable"
    for group in (data.get("hooks") or {}).get(EVENT, []) or []:
        if any(_ours(h) for h in group.get("hooks", [])):
            return "installed"
    return "absent"


def install(path: Optional[Path] = None, command: Optional[str] = None) -> str:
    """Returns: installed | already | no-claude-code | unreadable."""
    path = path or settings_path()
    st = status(path)
    if st in ("no-claude-code", "unreadable", "installed"):
        return "already" if st == "installed" else st
    data = _load(path)
    hooks = data.setdefault("hooks", {})
    groups = hooks.setdefault(EVENT, [])
    groups.append({"hooks": [{"type": "command", "command": command or hook_command(), "timeout": 10}]})
    _save(path, data)
    return "installed"


def uninstall(path: Optional[Path] = None) -> str:
    """Remove only our entry. Returns: removed | absent | no-claude-code | unreadable."""
    path = path or settings_path()
    st = status(path)
    if st in ("no-claude-code", "unreadable", "absent"):
        return st
    data = _load(path)
    groups = data["hooks"][EVENT]
    kept = []
    for g in groups:
        g["hooks"] = [h for h in g.get("hooks", []) if not _ours(h)]
        if g["hooks"]:
            kept.append(g)
    if kept:
        data["hooks"][EVENT] = kept
    else:
        del data["hooks"][EVENT]
        if not data["hooks"]:
            del data["hooks"]
    _save(path, data)
    return "removed"
