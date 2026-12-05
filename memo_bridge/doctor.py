"""`memo-bridge doctor`: every check returns a fix in one line."""
from __future__ import annotations

import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import List, Optional

from . import claude_hook, config, drive, inbox, launchd

MIN_MEMO = (4, 16, 0)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    fix: str = ""


def memo_version(memo_bin: str = "memo") -> Optional[tuple]:
    try:
        out = subprocess.run([memo_bin, "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", out)
    return tuple(int(x) for x in m.groups()) if m else None


def run_checks(cfg: Optional[config.Config]) -> List[Check]:
    checks: List[Check] = []
    memo_bin = cfg.memo_bin if cfg else "memo"
    ver = memo_version(memo_bin) if shutil.which(memo_bin) or memo_bin != "memo" else None
    if ver is None:
        checks.append(Check("memo", False, "no instalado", "ejecuta el instalador de memo-bridge otra vez"))
    else:
        old = ver < MIN_MEMO
        checks.append(Check("memo", not old, "v" + ".".join(map(str, ver)),
                            "memo < 4.16.0: puede funcionar, no está probado" if old else ""))
    if cfg is None:
        checks.append(Check("configuración", False, "no hay config", "ejecuta: memo-bridge setup"))
        return checks
    checks.append(Check("vault", cfg.vault.is_dir(), str(cfg.vault), "revisa la ruta con: memo-bridge setup"))
    in_drive = "CloudStorage" in str(cfg.share_root)
    checks.append(Check("Google Drive", in_drive, str(cfg.share_root) if in_drive else "carpeta local (no sincroniza)",
                        "instala Google Drive for Desktop y ejecuta: memo-bridge setup"))
    checks.append(Check("carpeta compartida", (cfg.share_root / "CORE.md").exists(), str(cfg.share_root),
                        "ejecuta: memo-bridge export"))
    loaded = launchd.is_loaded()
    checks.append(Check("automático (LaunchAgent)", loaded, "activo" if loaded else "no instalado",
                        "ejecuta: memo-bridge setup"))
    try:
        age = time.time() - float(cfg.last_export_file.read_text())
        checks.append(Check("última sincronización", age < 30 * 3600, f"hace {int(age // 3600)} h {int(age % 3600 // 60)} min", "ejecuta: memo-bridge run"))
    except (OSError, ValueError):
        checks.append(Check("última sincronización", False, "nunca", "ejecuta: memo-bridge run"))
    hs = claude_hook.status()
    if hs != "no-claude-code":
        checks.append(Check("hook de Claude Code", hs == "installed", "instalado" if hs == "installed" else hs,
                            "ejecuta: memo-bridge hooks install"))
    paused = cfg.paused_flag.exists()
    checks.append(Check("pausa", not paused, "pausado" if paused else "no", "ejecuta: memo-bridge pause --resume"))
    pending = len(inbox.list_staging(cfg)) if cfg.vault.is_dir() else 0
    checks.append(Check("notas por revisar", True, str(pending), ""))
    return checks


def render(checks: List[Check]) -> str:
    lines = []
    for c in checks:
        mark = "✓" if c.ok else "✗"
        lines.append(f"  {mark} {c.name}: {c.detail}" + (f"\n      → {c.fix}" if (not c.ok and c.fix) else ""))
    return "\n".join(lines)
