"""Google Drive for Desktop helpers: detect, offer to install, wait for the folder."""
from __future__ import annotations

import shutil
import subprocess
import webbrowser
from pathlib import Path
from typing import List

from . import config

DOWNLOAD_URL = "https://www.google.com/drive/download/"
CASK = "google-drive"


def roots() -> List[Path]:
    return config.drive_roots()


def account_label(root: Path) -> str:
    # ~/Library/CloudStorage/GoogleDrive-user@gmail.com/My Drive -> user@gmail.com
    return root.parent.name.replace("GoogleDrive-", "")


def have_brew() -> bool:
    return shutil.which("brew") is not None


def brew_install(runner=subprocess.run) -> bool:
    """`brew install --cask google-drive` (streams brew's own output)."""
    res = runner(["brew", "install", "--cask", CASK])
    return res.returncode == 0


def open_download(opener=webbrowser.open) -> None:
    opener(DOWNLOAD_URL)
