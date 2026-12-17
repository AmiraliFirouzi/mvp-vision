"""Artifact retention policy: prune run artifacts older than the configured window."""

from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path


def _newest_mtime(path: Path) -> float:
    try:
        newest = path.lstat().st_mtime
    except OSError:
        return 0.0
    if path.is_dir() and not path.is_symlink():
        for root, dirs, files in os.walk(path, followlinks=False):
            for name in (*dirs, *files):
                try:
                    mtime = (Path(root) / name).lstat().st_mtime
                except OSError:
                    continue
                newest = max(newest, mtime)
    return newest


def prune_old_artifacts(
    artifacts_dir: Path | str,
    retention_days: int,
    *,
    now: datetime | None = None,
) -> list[str]:
    """Delete top-level artifact entries whose newest content is older than the window.

    Returns the removed entry names. A missing directory yields ``[]``.
    """
    if retention_days < 1:
        raise ValueError("retention_days must be >= 1")
    root = Path(artifacts_dir)
    if not root.is_dir():
        return []
    reference = now if now is not None else datetime.now(UTC)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    cutoff = (reference - timedelta(days=retention_days)).timestamp()
    removed: list[str] = []
    for entry in sorted(root.iterdir()):
        if _newest_mtime(entry) >= cutoff:
            continue
        try:
            if entry.is_symlink() or not entry.is_dir():
                entry.unlink(missing_ok=True)
            else:
                shutil.rmtree(entry)
        except OSError:
            continue
        removed.append(entry.name)
    return removed
