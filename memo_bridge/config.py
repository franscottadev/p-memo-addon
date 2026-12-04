"""Paths and settings. Everything lives under ~/.memo-bridge (override: MEMO_BRIDGE_HOME)."""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

SHARE_DIRNAME = "memo-share"
TTL_DAYS = 7
EXPORT_EVERY_SECONDS = 15 * 60
MAX_NOTE_BYTES = 20_000
MAX_NOTES_PER_RUN = 20
MAX_OUT_FILE_BYTES = 100_000


def home() -> Path:
    return Path(os.environ.get("MEMO_BRIDGE_HOME", "~/.memo-bridge")).expanduser()


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@dataclass
class Config:
    vault: Path
    share_root: Path
    memo_bin: str = "memo"

    @property
    def state_dir(self) -> Path:
        return home()

    @property
    def core_file(self) -> Path:
        return home() / "core.json"

    @property
    def projects_file(self) -> Path:
        return home() / "projects.json"

    @property
    def audit_file(self) -> Path:
        return home() / "audit.log"

    @property
    def catalog_confirmed(self) -> Path:
        return home() / "catalog_confirmed"

    @property
    def paused_flag(self) -> Path:
        return home() / "paused"

    @property
    def last_export_file(self) -> Path:
        return home() / "last_export"

    @property
    def inbox(self) -> Path:
        return self.share_root / "inbox"

    @property
    def requests(self) -> Path:
        return self.inbox / "requests"

    @property
    def processed(self) -> Path:
        return self.share_root / "processed"

    @property
    def out(self) -> Path:
        return self.share_root / "out"


def detect_vault(memo_bin: str = "memo") -> Optional[Path]:
    """Ask `memo doctor` where the data dir is (read-only)."""
    try:
        res = subprocess.run([memo_bin, "doctor"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"data_dir:\s*(\S.*)", res.stdout)
    if not m:
        return None
    p = Path(m.group(1).strip()).expanduser()
    return p if p.is_dir() else None


def drive_roots() -> list:
    """All Google Drive for Desktop 'My Drive' folders (one per signed-in account)."""
    base = os.path.expanduser("~/Library/CloudStorage")
    found = []
    for acct in sorted(glob.glob(os.path.join(base, "GoogleDrive-*"))):
        for name in ("My Drive", "Mi unidad", "Mi Unidad"):
            if os.path.isdir(os.path.join(acct, name)):
                found.append(Path(acct) / name)
                break
    return found


def detect_drive_root() -> Optional[Path]:
    roots = drive_roots()
    return roots[0] / SHARE_DIRNAME if roots else None


def load() -> Config:
    raw = _read_json(home() / "config.json")
    memo_bin = raw.get("memo_bin") or os.environ.get("MEMO_BIN", "memo")
    vault = raw.get("vault") or os.environ.get("MEMO_BRIDGE_VAULT")
    vault_p = Path(vault).expanduser() if vault else detect_vault(memo_bin)
    if vault_p is None:
        raise SystemExit("memo vault not found. Run `memo-bridge init --vault PATH`.")
    share = raw.get("share_root") or os.environ.get("MEMO_BRIDGE_SHARE")
    share_p = Path(share).expanduser() if share else (detect_drive_root() or home() / SHARE_DIRNAME)
    return Config(vault=vault_p, share_root=share_p, memo_bin=memo_bin)


def save_config(vault: Optional[str], share_root: Optional[str], memo_bin: Optional[str] = None) -> Path:
    home().mkdir(parents=True, exist_ok=True)
    path = home() / "config.json"
    data = _read_json(path)
    if vault:
        data["vault"] = str(Path(vault).expanduser())
    if share_root:
        data["share_root"] = str(Path(share_root).expanduser())
    if memo_bin:
        data["memo_bin"] = memo_bin
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path
