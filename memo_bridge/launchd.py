"""LaunchAgent for the periodic tick. Paths are generated, never hardcoded."""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path
from typing import Callable, List, Optional

LABEL = "com.memo-bridge.agent"
DAILY_TIMES = ((9, 0), (18, 0))  # also runs at login (RunAtLoad); launchd runs missed jobs on wake


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def build_plist(python: str, memo_bin_dir: str, log_dir: Path) -> dict:
    path = ":".join(dict.fromkeys([memo_bin_dir, str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]))
    return {
        "Label": LABEL,
        "ProgramArguments": [python, "-m", "memo_bridge.cli", "run"],
        "EnvironmentVariables": {"PATH": path},
        "StartCalendarInterval": [{"Hour": h, "Minute": m} for h, m in DAILY_TIMES],
        "RunAtLoad": True,
        "StandardOutPath": str(log_dir / "launchd.out"),
        "StandardErrorPath": str(log_dir / "launchd.err"),
    }


Runner = Callable[[List[str]], int]


def _run(args: List[str]) -> int:
    return subprocess.run(args, capture_output=True, text=True).returncode


def _domain() -> str:
    return f"gui/{os.getuid()}"


def install(log_dir: Path, memo_bin_dir: str, python: Optional[str] = None, runner: Runner = _run,
            target: Optional[Path] = None) -> Path:
    target = target or plist_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(target, "wb") as fh:
        plistlib.dump(build_plist(python or sys.executable, memo_bin_dir, log_dir), fh)
    runner(["launchctl", "bootout", f"{_domain()}/{LABEL}"])  # ignore: may not be loaded
    runner(["launchctl", "bootstrap", _domain(), str(target)])
    return target


def uninstall(runner: Runner = _run, target: Optional[Path] = None) -> bool:
    target = target or plist_path()
    runner(["launchctl", "bootout", f"{_domain()}/{LABEL}"])
    if target.exists():
        target.unlink()
        return True
    return False


def is_loaded(runner: Runner = _run) -> bool:
    return runner(["launchctl", "print", f"{_domain()}/{LABEL}"]) == 0
