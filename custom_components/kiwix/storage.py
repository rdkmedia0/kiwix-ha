"""Library source locations: the default folder, mounted storage and path checks."""

from __future__ import annotations

import posixpath
import shutil
from pathlib import Path

from .const import DEFAULT_SOURCE, MOUNT_ROOTS


def default_source() -> str:
    return DEFAULT_SOURCE


def is_allowed(path: str) -> bool:
    """Sources must sit under /media or /share (or be the default). /config is never allowed."""
    clean = posixpath.normpath(path)
    if clean == default_source():
        return True
    return any(clean.startswith(root + "/") for root in MOUNT_ROOTS)


def ensure_default_source() -> bool:
    """Create the default folder if its parent exists (blocking). Never creates other paths.

    Only the default is created automatically: creating a folder for an unplugged
    disk's mount point would silently fill the boot disk.
    """
    path = Path(default_source())
    if path.is_dir():
        return True
    if path.parent.is_dir():
        try:
            path.mkdir()
        except OSError:
            return False
        return True
    return False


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
