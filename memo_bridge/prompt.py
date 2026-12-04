"""Tiny terminal prompts (stdlib only). Works under `curl | bash` by reading from /dev/tty.
Non-interactive (no TTY or --yes): every question returns its default."""
from __future__ import annotations

import sys
from typing import List, Optional, Sequence

BOLD, DIM, GREEN, YELLOW, CYAN, RED, RESET = "\033[1m", "\033[2m", "\033[32m", "\033[33m", "\033[36m", "\033[31m", "\033[0m"


class Prompter:
    def __init__(self, yes: bool = False, color: Optional[bool] = None):
        self.yes = yes
        self._tty = None
        if not yes:
            if sys.stdin.isatty():
                self._tty = sys.stdin
            else:
                try:
                    self._tty = open("/dev/tty", "r")
                except OSError:
                    self._tty = None
        self.color = sys.stdout.isatty() if color is None else color

    @property
    def interactive(self) -> bool:
        return self._tty is not None and not self.yes

    # ---- output
    def _c(self, code: str, text: str) -> str:
        return f"{code}{text}{RESET}" if self.color else text

    def step(self, n: int, total: int, title: str) -> None:
        print("\n" + self._c(BOLD + CYAN, f"▶ [{n}/{total}] {title}"))

    def say(self, text: str = "") -> None:
        print(f"  {text}" if text else "")

    def ok(self, text: str) -> None:
        print("  " + self._c(GREEN, "✓") + " " + text)

    def warn(self, text: str) -> None:
        print("  " + self._c(YELLOW, "!") + " " + text)

    def fail(self, text: str) -> None:
        print("  " + self._c(RED, "✗") + " " + text)

    def dim(self, text: str) -> None:
        print("  " + self._c(DIM, text))

    # ---- input
    def _read(self, prompt: str) -> Optional[str]:
        if not self.interactive:
            return None
        try:
            sys.stdout.write(prompt)
            sys.stdout.flush()
            line = self._tty.readline()
        except (OSError, KeyboardInterrupt):
            raise SystemExit("\ncancelado")
        if line == "":
            raise SystemExit("\ncancelado")
        return line.strip()

    def ask(self, question: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        got = self._read(f"  {self._c(YELLOW, '?')} {question}{suffix}: ")
        return default if not got else got

    def confirm(self, question: str, default: bool = True) -> bool:
        hint = "S/n" if default else "s/N"
        got = self._read(f"  {self._c(YELLOW, '?')} {question} [{hint}]: ")
        if not got:
            return default
        return got.lower() in ("s", "si", "sí", "y", "yes")

    def choose(self, question: str, options: Sequence[str], default: int = 0) -> int:
        for i, o in enumerate(options, 1):
            print(f"    {i}) {o}")
        got = self._read(f"  {self._c(YELLOW, '?')} {question} [{default + 1}]: ")
        if not got:
            return default
        try:
            n = int(got) - 1
        except ValueError:
            return default
        return n if 0 <= n < len(options) else default

    def multi(self, question: str, count: int) -> List[int]:
        """Return 0-based indexes from input like '1,3, 5-7'. Empty = none."""
        got = self._read(f"  {self._c(YELLOW, '?')} {question} (ej. 1,3,5-7; Enter = ninguno): ")
        picked: List[int] = []
        if not got:
            return picked
        for part in got.replace(" ", "").split(","):
            if not part:
                continue
            try:
                if "-" in part:
                    a, b = part.split("-", 1)
                    picked += [i - 1 for i in range(int(a), int(b) + 1)]
                else:
                    picked.append(int(part) - 1)
            except ValueError:
                continue
        return sorted({i for i in picked if 0 <= i < count})

    def wait(self, message: str) -> None:
        self._read(f"  {self._c(YELLOW, '↵')} {message} ")
