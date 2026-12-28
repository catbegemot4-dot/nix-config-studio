"""Writes the configuration to /etc/nixos and runs `nixos-rebuild switch`.

Root is needed for both steps. pkexec asks for the password in a graphical
dialog. The previous configuration is kept as configuration.nix.bak.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable

TARGET = "/etc/nixos/configuration.nix"
NIXOS_BIN = "/run/current-system/sw/bin"
STAGE_DIR = (
    Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    / "nixconfig-studio"
    / "staged"
)

# Runs as root. $1 is the staged file. Absolute paths are used because pkexec
# resets PATH.
SCRIPT = (
    "set -e\n"
    f"{NIXOS_BIN}/cp -f {TARGET} {TARGET}.bak 2>/dev/null || true\n"
    f"{NIXOS_BIN}/cp -f \"$1\" {TARGET}\n"
    f"if ! {NIXOS_BIN}/nixos-rebuild switch; then\n"
    "  echo 'Rebuild failed: restoring the previous configuration file.' >&2\n"
    f"  {NIXOS_BIN}/cp -f {TARGET}.bak {TARGET} 2>/dev/null || true\n"
    "  exit 1\n"
    "fi\n"
)

EXIT_MESSAGES = {
    126: "Authorization was cancelled or denied.",
    127: "pkexec or a required program was not found.",
}


def stage_config(text: str) -> Path:
    STAGE_DIR.mkdir(parents=True, exist_ok=True)
    path = STAGE_DIR / "configuration.nix"
    path.write_text(text, encoding="utf-8")
    return path


def build_command(staged: Path) -> list[str]:
    return ["pkexec", "sh", "-c", SCRIPT, "sh", str(staged)]


def run_rebuild(text: str, on_line: Callable[[str], None]) -> int:
    """Runs the rebuild and streams its output line by line. Returns the exit code."""
    if shutil.which("pkexec") is None:
        raise RuntimeError(
            "pkexec not found. Enable polkit (security.polkit.enable = true), or save the "
            "file and run sudo nixos-rebuild switch yourself."
        )
    staged = stage_config(text)
    process = subprocess.Popen(
        build_command(staged),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert process.stdout is not None
    for line in process.stdout:
        on_line(line.rstrip("\n"))
    return process.wait()
