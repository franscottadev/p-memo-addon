"""Thin wrapper over the `memo` CLI. All writes to memo go through here (never edit the vault directly)."""
from __future__ import annotations

import json
import subprocess
from typing import Callable, List, Optional, Tuple

Runner = Callable[[List[str], Optional[str]], Tuple[int, str]]


def default_runner(args: List[str], stdin: Optional[str] = None) -> Tuple[int, str]:
    res = subprocess.run(args, input=stdin, capture_output=True, text=True, timeout=120)
    return res.returncode, res.stdout + (res.stderr if res.returncode else "")


def save_staged(
    memo_bin: str, title: str, body: str, client: str, runner: Runner = default_runner
) -> Optional[str]:
    """Save a remote note as quarantined (tags staging + _uncertain: excluded from auto-recall). Returns id."""
    args = [
        memo_bin, "save", "-", "--title", title, "--type", "note",
        "-t", "staging", "-t", "_uncertain", "-t", f"src:{client}",
        "--no-project-tag", "--meta", "origin=memo-bridge", "--json",
    ]
    rc, out = runner(args, body)
    if rc != 0:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        return None
    if isinstance(data, list):
        data = data[0] if data else {}
    return str(data.get("id") or (data.get("ids") or [""])[0] or "") or None


def edit_tags(memo_bin: str, mem_id: str, tags: List[str], runner: Runner = default_runner) -> bool:
    args = [memo_bin, "edit", mem_id]
    for t in tags:
        args += ["-t", t]
    rc, _ = runner(args, None)
    return rc == 0


def delete(memo_bin: str, mem_id: str, runner: Runner = default_runner) -> bool:
    rc, _ = runner([memo_bin, "delete", mem_id, "--yes"], None)
    return rc == 0
