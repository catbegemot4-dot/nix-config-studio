"""nixpkgs package catalog.

The catalog is built by scanning the local nixpkgs with `nix-env -qaP --json --meta`.
The result is cached in ~/.cache/nixconfig-studio/nixpkgs-packages.json, so the
scan runs once (and again only when the user asks for it).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

CACHE_FILE = (
    Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    / "nixconfig-studio"
    / "nixpkgs-packages.json"
)

_PREFIX_RE = re.compile(r"^(legacyPackages\.[^.]+\.|nixpkgs\.|nixos\.)")


def parse_nix_env_json(data: dict[str, Any]) -> list[dict[str, str]]:
    """Turns the nix-env JSON object into a sorted list of {name, version, description}."""
    packages: list[dict[str, str]] = []
    for attr, info in data.items():
        if not isinstance(info, dict):
            continue
        meta = info.get("meta") or {}
        description = meta.get("description") if isinstance(meta, dict) else ""
        packages.append({
            "name": _PREFIX_RE.sub("", attr),
            "version": str(info.get("version") or ""),
            "description": str(description or ""),
        })
    packages.sort(key=lambda p: p["name"])
    return packages


def load_catalog() -> list[dict[str, str]]:
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return list(data.get("packages", []))
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def scan_nixpkgs(progress: Callable[[str], None] | None = None) -> list[dict[str, str]]:
    """Scans the local nixpkgs, writes the cache and returns the package list."""
    binary = shutil.which("nix-env")
    if binary is None:
        raise RuntimeError("nix-env not found in PATH. Run the app in nix-shell or on NixOS.")
    if progress:
        progress("Scanning nixpkgs. This can take a few minutes...")
    try:
        proc = subprocess.run(
            [binary, "-qaP", "--json", "--meta"],
            capture_output=True,
            text=True,
            timeout=3600,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Scan timed out after one hour.") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-3:]
        raise RuntimeError("nix-env failed:\n" + "\n".join(tail))
    try:
        data = json.loads(proc.stdout)
    except ValueError as exc:
        raise RuntimeError("nix-env returned unexpected output.") from exc

    if progress:
        progress("Processing package list...")
    packages = parse_nix_env_json(data)

    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"packages": packages}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, CACHE_FILE)
    return packages


def search(packages: list[dict[str, str]], query: str, limit: int = 200) -> list[dict[str, str]]:
    """Name-prefix matches first, then matches in name or description."""
    q = query.strip().lower()
    if not q:
        return packages[:limit]
    prefix: list[dict[str, str]] = []
    contains: list[dict[str, str]] = []
    for pkg in packages:
        name = pkg["name"].lower()
        if name.startswith(q):
            prefix.append(pkg)
        elif q in name or q in pkg["description"].lower():
            contains.append(pkg)
        if len(prefix) >= limit:
            break
    return (prefix + contains)[:limit]
