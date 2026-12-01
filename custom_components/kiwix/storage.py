"""List the storage Home Assistant has mounted, for choosing library sources."""

from __future__ import annotations

import shutil
from pathlib import Path

from .const import MOUNT_ROOTS


def list_mounts(roots: tuple[str, ...] = MOUNT_ROOTS) -> list[tuple[str, int]]:
    """Return (path, free_bytes) for each folder directly under the mount roots (blocking)."""
    found: list[tuple[str, int]] = []
    for root in roots:
        base = Path(root)
        if not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            if child.is_dir() and not child.name.startswith("."):
                try:
                    found.append((str(child), shutil.disk_usage(child).free))
                except OSError:
                    continue
    return found


def label(path: str, free: int) -> str:
    return f"{path} ({free / 1e9:.0f} GB free)"
